"""Window controls for the editor's custom title bar."""
from math import ceil
import sys
from time import monotonic


class WindowChrome:
    def __init__(self, root):
        self.root = root
        self.drag_origin = None
        self.restored_geometry = None
        self.minimized = False
        self.fullscreen = False
        self.resize_origin = None
        self.resize_request = None
        self.resize_job = None
        self.native_resize = None
        if sys.platform != "win32":
            root.overrideredirect(True)
        root.bind("<Map>", self.on_map, add=True)

    def make_draggable(self, widget):
        widget.bind("<ButtonPress-1>", self.start_drag)
        widget.bind("<B1-Motion>", self.drag)
        widget.bind("<Double-Button-1>", self.toggle_maximize)

    def clip_workspace_siblings(self, *widgets):
        if sys.platform != "win32":
            return
        from ctypes import windll
        from ctypes.wintypes import HWND, INT, LONG

        get_style = windll.user32.GetWindowLongW
        get_style.argtypes = (HWND, INT)
        get_style.restype = LONG
        set_style = windll.user32.SetWindowLongW
        set_style.argtypes = (HWND, INT, LONG)
        set_style.restype = LONG
        GWL_STYLE, WS_CLIPSIBLINGS = -16, 0x04000000
        for widget in widgets:
            window = widget.winfo_id()
            style = get_style(window, GWL_STYLE)
            set_style(window, GWL_STYLE, style | WS_CLIPSIBLINGS)

    def prevent_resize_pixel_copy(self, *chrome_widgets):
        if sys.platform != "win32":
            return
        from ctypes import POINTER, Structure, WINFUNCTYPE, cast, c_size_t, c_ssize_t, c_void_p, windll
        from ctypes.wintypes import BOOL, HWND, INT, LPARAM, UINT, WPARAM

        class WindowPosition(Structure):
            _fields_ = [("window", HWND), ("insert_after", HWND), ("x", INT), ("y", INT),
                        ("width", INT), ("height", INT), ("flags", UINT)]

        callback_type = WINFUNCTYPE(c_ssize_t, HWND, UINT, WPARAM, LPARAM, c_size_t, c_size_t)
        api = windll.comctl32
        install = api.SetWindowSubclass
        install.argtypes = (HWND, callback_type, c_size_t, c_size_t)
        install.restype = BOOL
        remove = api.RemoveWindowSubclass
        remove.argtypes = (HWND, callback_type, c_size_t)
        remove.restype = BOOL
        default = api.DefSubclassProc
        default.argtypes = (HWND, UINT, WPARAM, LPARAM)
        default.restype = c_ssize_t
        WM_WINDOWPOSCHANGING, WM_NCDESTROY, SWP_NOCOPYBITS = 0x46, 0x82, 0x100

        @callback_type
        def window_proc(window, message, wparam, lparam, subclass_id, _):
            if message == WM_WINDOWPOSCHANGING:
                result = default(window, message, wparam, lparam)
                # Moving chrome controls must repaint instead of copying the
                # pixels that the score canvas used to occupy.
                cast(lparam, POINTER(WindowPosition)).contents.flags |= SWP_NOCOPYBITS
                return result
            if message == WM_NCDESTROY:
                remove(window, callback_type(callback_address), subclass_id)
            return default(window, message, wparam, lparam)

        def install_children(widget):
            install(widget.winfo_id(), window_proc, 1, 0)
            for child in widget.winfo_children():
                install_children(child)

        callback_address = cast(window_proc, c_void_p).value
        self._chrome_window_proc = window_proc
        for widget in chrome_widgets:
            install_children(widget)

    def bind_resize_grip(self, grip, on_start, on_end):
        self.on_resize_start = on_start
        self.on_resize_end = on_end
        grip.bind("<ButtonPress-1>", self.start_resize)
        grip.bind("<B1-Motion>", self.resize_motion)
        grip.bind("<ButtonRelease-1>", self.end_resize)

    def start_resize(self, event):
        if self.fullscreen or self.restored_geometry is not None or event.widget.instate(["disabled"]):
            return "break"
        resizable = self.root.resizable()
        if not any(resizable):
            return "break"
        self.cancel_resize()
        self.resize_origin = (event.x_root, event.y_root, self.root.winfo_width(), self.root.winfo_height())
        self.resize_limits = (*self.root.minsize(), *self.root.maxsize())
        self.resize_axes = resizable
        self.resize_applied = self.resize_origin[2:]
        self.resize_applied_at = None
        self.native_resize = self.prepare_native_resize()
        self.on_resize_start(event)
        return "break"

    def resize_motion(self, event):
        if self.resize_origin is not None:
            x, y, width, height = self.resize_origin
            min_width, min_height, max_width, max_height = self.resize_limits
            if self.resize_axes[0]:
                width = max(min_width, min(max_width, width + event.x_root - x))
            if self.resize_axes[1]:
                height = max(min_height, min(max_height, height + event.y_root - y))
            self.resize_request = (width, height)
            if self.resize_job is None and self.resize_request != self.resize_applied:
                elapsed = monotonic() - self.resize_applied_at if self.resize_applied_at is not None else .016
                delay = ceil((.016 - elapsed) * 1000)
                self.resize_job = (self.root.after(delay, self.apply_resize) if delay > 0
                                   else self.root.after_idle(self.apply_resize))
        return "break"

    def apply_resize(self):
        self.resize_job = None
        if self.resize_request is not None and self.resize_request != self.resize_applied:
            self.resize_applied = self.resize_request
            self.resize_applied_at = monotonic()
            width, height = self.resize_applied
            if self.native_resize is not None:
                set_position, window = self.native_resize
                # The native caption and frame have been removed, so these
                # client dimensions are also the desired outer dimensions.
                SWP_NOMOVE, SWP_NOZORDER, SWP_NOACTIVATE, SWP_NOCOPYBITS = 2, 4, 16, 256
                flags = SWP_NOMOVE | SWP_NOZORDER | SWP_NOACTIVATE | SWP_NOCOPYBITS
                if set_position(window, None, 0, 0, width, height, flags):
                    return
            self.root.geometry(f"{width}x{height}")

    def prepare_native_resize(self):
        if sys.platform != "win32":
            return None
        from ctypes import windll
        from ctypes.wintypes import BOOL, HWND, INT, LONG, UINT

        user32 = windll.user32
        get_ancestor = user32.GetAncestor
        get_ancestor.argtypes = (HWND, UINT)
        get_ancestor.restype = HWND
        window = get_ancestor(self.root.winfo_id(), 2)  # GA_ROOT
        if not window:
            return None
        get_style = user32.GetWindowLongW
        get_style.argtypes = (HWND, INT)
        get_style.restype = LONG
        if get_style(window, -16) & 0x00C40000:  # WS_CAPTION | WS_THICKFRAME
            return None
        set_position = user32.SetWindowPos
        set_position.argtypes = (HWND, HWND, INT, INT, INT, INT, UINT)
        set_position.restype = BOOL
        return set_position, window

    def end_resize(self, event):
        if self.resize_origin is not None:
            self.resize_motion(event)
            if self.resize_job is not None:
                self.root.after_cancel(self.resize_job)
            self.apply_resize()
            self.cancel_resize()
            self.on_resize_end()
        return "break"

    def cancel_resize(self):
        if self.resize_job is not None:
            self.root.after_cancel(self.resize_job)
            self.resize_job = None
        self.resize_origin = None
        self.resize_request = None
        self.native_resize = None

    def stop_resize_for_window_state(self):
        if self.resize_origin is not None:
            self.cancel_resize()
            self.on_resize_end()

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
        self.stop_resize_for_window_state()
        if self.fullscreen:
            self.toggle_fullscreen()
        elif self.restored_geometry is not None:
            self.set_window_bounds(*self.restored_geometry)
            self.restored_geometry = None
        else:
            self.restored_geometry = (self.root.winfo_rootx(), self.root.winfo_rooty(),
                                      self.root.winfo_width(), self.root.winfo_height())
            self.set_window_bounds(*self.work_area())
        return "break"

    def set_window_bounds(self, x, y, width, height):
        # Tk can still add the old frame insets to geometry requests after
        # Windows removes the caption. Size the borderless HWND directly.
        native = self.prepare_native_resize()
        if native is not None:
            set_position, window = native
            SWP_NOZORDER, SWP_NOACTIVATE = 4, 16
            if set_position(window, None, x, y, width, height, SWP_NOZORDER | SWP_NOACTIVATE):
                return
        self.root.geometry(f"{width}x{height}+{x}+{y}")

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
        self.stop_resize_for_window_state()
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
        self.stop_resize_for_window_state()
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
