"""Native Explorer file drops for the score-import flyout on Windows."""
import sys


class FileDrop:
    def __init__(self, root, on_drop):
        self.root = root
        self.on_drop = on_drop
        self.window = None

    def enable(self):
        if sys.platform != "win32":
            return False
        if self.window is not None:
            return True

        from ctypes import WINFUNCTYPE, c_size_t, c_ssize_t, windll
        from ctypes.wintypes import BOOL, HWND, LPARAM, LPWSTR, UINT, WPARAM

        find_window = windll.user32.GetAncestor
        find_window.argtypes = (HWND, UINT)
        find_window.restype = HWND
        window = find_window(self.root.winfo_id(), 2)  # GA_ROOT, the top-level Tk wrapper
        if not window:
            return False

        self.shell = windll.shell32
        self.shell.DragAcceptFiles.argtypes = (HWND, BOOL)
        self.shell.DragAcceptFiles.restype = None
        self.shell.DragQueryFileW.argtypes = (HWND, UINT, LPWSTR, UINT)
        self.shell.DragQueryFileW.restype = UINT
        self.shell.DragFinish.argtypes = (HWND,)
        self.shell.DragFinish.restype = None

        subclass = WINFUNCTYPE(c_ssize_t, HWND, UINT, WPARAM, LPARAM, c_size_t, c_size_t)
        controls = windll.comctl32
        controls.SetWindowSubclass.argtypes = (HWND, subclass, c_size_t, c_size_t)
        controls.SetWindowSubclass.restype = BOOL
        self.remove_subclass = controls.RemoveWindowSubclass
        self.remove_subclass.argtypes = (HWND, subclass, c_size_t)
        self.remove_subclass.restype = BOOL
        self.default_proc = controls.DefSubclassProc
        self.default_proc.argtypes = (HWND, UINT, WPARAM, LPARAM)
        self.default_proc.restype = c_ssize_t
        self.callback = subclass(self.handle_message)
        if not controls.SetWindowSubclass(window, self.callback, 1, 0):
            return False
        self.window = window
        self.shell.DragAcceptFiles(window, True)
        return True

    def disable(self):
        if self.window is not None:
            self.shell.DragAcceptFiles(self.window, False)
            self.remove_subclass(self.window, self.callback, 1)
            self.window = None

    def handle_message(self, window, message, wparam, lparam, subclass_id, data):
        if message == 0x0233:  # WM_DROPFILES
            from ctypes import create_unicode_buffer

            try:
                count = self.shell.DragQueryFileW(wparam, 0xFFFFFFFF, None, 0)
                path = None
                if count == 1:
                    length = self.shell.DragQueryFileW(wparam, 0, None, 0)
                    buffer = create_unicode_buffer(length + 1)
                    if self.shell.DragQueryFileW(wparam, 0, buffer, len(buffer)):
                        path = buffer.value
                self.root.after_idle(self.on_drop, path)
            finally:
                self.shell.DragFinish(wparam)
            return 0
        if message == 0x0082:  # WM_NCDESTROY
            self.disable()
        return self.default_proc(window, message, wparam, lparam)
