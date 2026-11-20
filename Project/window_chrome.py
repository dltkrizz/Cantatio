"""Window controls for the editor's custom title bar."""
import sys


class WindowChrome:
    def __init__(self, root):
        self.root = root
        self.drag_origin = None
        self.restored_geometry = None
        self.minimized = False
        self.fullscreen = False
        if sys.platform != "win32":
            root.overrideredirect(True)
        root.bind("<Map>", self.on_map, add=True)

    def make_draggable(self, widget):
        widget.bind("<ButtonPress-1>", self.start_drag)
        widget.bind("<B1-Motion>", self.drag)
        widget.bind("<Double-Button-1>", self.toggle_maximize)

    def fit_initial_window(self, preferred_width, preferred_height):
        x, y, available_width, available_height = self.work_area()
        width = min(preferred_width, available_width - 16)
        height = min(preferred_height, available_height - 16)
        minimum_width, minimum_height = self.root.minsize()
        self.root.minsize(min(minimum_width, width), min(minimum_height, height))
        left = x + (available_width - width) // 2
        top = y + (available_height - height) // 2
        self.root.geometry(f"{width}x{height}+{left}+{top}")

    def start_drag(self, event):
        self.drag_origin = (event.x_root - self.root.winfo_x(), event.y_root - self.root.winfo_y())

    def drag(self, event):
        if self.drag_origin and self.restored_geometry is None and not self.fullscreen:
            x, y = self.drag_origin
            self.root.geometry(f"+{event.x_root - x}+{event.y_root - y}")

    def toggle_maximize(self, event=None):
        if self.fullscreen:
            self.toggle_fullscreen()
        elif self.restored_geometry is not None:
            self.root.geometry(self.restored_geometry)
            self.restored_geometry = None
        else:
            self.restored_geometry = self.root.geometry()
            x, y, width, height = self.work_area()
            self.root.geometry(f"{width}x{height}+{x}+{y}")
        return "break"

    def work_area(self, *, fullscreen=False):
        if sys.platform == "win32":
            from ctypes import POINTER, Structure, byref, sizeof, windll
            from ctypes.wintypes import BOOL, DWORD, HMONITOR, HWND, RECT

            class MonitorInfo(Structure):
                _fields_ = [("size", DWORD), ("monitor", RECT), ("work", RECT), ("flags", DWORD)]

            monitor_from_window = windll.user32.MonitorFromWindow
            monitor_from_window.argtypes = (HWND, DWORD)
            monitor_from_window.restype = HMONITOR
            get_monitor_info = windll.user32.GetMonitorInfoW
            get_monitor_info.argtypes = (HMONITOR, POINTER(MonitorInfo))
            get_monitor_info.restype = BOOL
            monitor = monitor_from_window(self.root.winfo_id(), 2)
            info = MonitorInfo()
            info.size = sizeof(info)
            if get_monitor_info(monitor, byref(info)):
                area = info.monitor if fullscreen else info.work
                return area.left, area.top, area.right - area.left, area.bottom - area.top
        return 0, 0, self.root.winfo_screenwidth(), self.root.winfo_screenheight()

    def minimize(self):
        if self.fullscreen:
            self.toggle_fullscreen()
        if sys.platform != "win32":
            self.minimized = True
            self.root.overrideredirect(False)
        self.root.iconify()

    def on_map(self, event):
        if event.widget is not self.root:
            return
        if self.minimized:
            self.minimized = False
            self.root.overrideredirect(True)
        if sys.platform == "win32":
            self.root.after_idle(self.hide_native_caption)

    def hide_native_caption(self):
        if self.fullscreen or self.root.state() != "normal":
            return
        from ctypes import POINTER, byref, sizeof, windll
        from ctypes.wintypes import BOOL, DWORD, HWND, INT, LONG, LPCVOID, RECT, UINT

        user32 = windll.user32
        get_parent = user32.GetParent
        get_parent.argtypes = (HWND,)
        get_parent.restype = HWND
        get_style = user32.GetWindowLongW
        get_style.argtypes = (HWND, INT)
        get_style.restype = LONG
        set_style = user32.SetWindowLongW
        set_style.argtypes = (HWND, INT, LONG)
        set_style.restype = LONG
        update_frame = user32.SetWindowPos
        update_frame.argtypes = (HWND, HWND, INT, INT, INT, INT, UINT)
        update_frame.restype = BOOL
        get_client_rect = user32.GetClientRect
        get_client_rect.argtypes = (HWND, POINTER(RECT))
        get_client_rect.restype = BOOL

        # Tk wraps its client HWND in a separate top-level window.
        window = get_parent(self.root.winfo_id())
        if not window:
            return
        GWL_STYLE, WS_CAPTION, WS_THICKFRAME = -16, 0x00C00000, 0x00040000
        SWP_NOSIZE, SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_FRAMECHANGED = 1, 2, 4, 16, 32
        style = get_style(window, GWL_STYLE)
        borderless_style = style & ~(WS_CAPTION | WS_THICKFRAME)
        if style != borderless_style:
            client = RECT()
            flags = SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_FRAMECHANGED
            # Preserve the client size when the outer frame is removed.
            if not get_client_rect(window, byref(client)):
                flags |= SWP_NOSIZE
            set_style(window, GWL_STYLE, borderless_style)
            update_frame(window, None, 0, 0, client.right, client.bottom, flags)
        DWMWA_BORDER_COLOR = 34
        no_border = DWORD(0xFFFFFFFE)
        set_attribute = windll.dwmapi.DwmSetWindowAttribute
        set_attribute.argtypes = (HWND, DWORD, LPCVOID, DWORD)
        # Older Windows versions ignore this optional border-color setting.
        set_attribute(window, DWMWA_BORDER_COLOR, byref(no_border), sizeof(no_border))

    def toggle_fullscreen(self, event=None):
        self.fullscreen = not self.fullscreen
        if self.fullscreen and sys.platform != "win32":
            self.root.overrideredirect(False)
        self.root.attributes("-fullscreen", self.fullscreen)
        if not self.fullscreen:
            if sys.platform == "win32":
                self.root.after_idle(self.hide_native_caption)
            else:
                self.root.overrideredirect(True)
        return "break"
