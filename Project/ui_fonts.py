"""Bundled slab-serif typography for interface text; the logo is separate."""
from pathlib import Path
import sys
from tkinter import font as tkfont

UI_FONT = "Roboto Slab"
FONT_FOLDER = Path(__file__).parent / "assets" / "ui-fonts"


def enable_high_dpi():
    """Let Tk render text at the monitor's native DPI rather than bitmap scaling."""
    if sys.platform == "win32":
        import ctypes
        try:
            if ctypes.windll.user32.SetProcessDpiAwarenessContext(ctypes.c_void_p(-4)):
                return
        except (AttributeError, OSError):
            pass
        try:
            ctypes.windll.shcore.SetProcessDpiAwareness(1)
        except (AttributeError, OSError):
            pass


def ensure_ui_fonts(widget):
    root = widget._root()
    if getattr(root, "_cantatio_ui_fonts_loaded", False):
        return
    if sys.platform == "win32":
        import ctypes
        for path in FONT_FOLDER.glob("*.ttf"):
            if not ctypes.windll.gdi32.AddFontResourceExW(str(path.resolve()), 0x10, 0):
                # GDI may not see a sandboxed workspace path. Register the
                # same font bytes privately so the editor can still open.
                data = path.read_bytes()
                count = ctypes.c_uint()
                if not ctypes.windll.gdi32.AddFontMemResourceEx(data, len(data), None, ctypes.byref(count)):
                    raise RuntimeError(f"Could not load the interface font: {path.name}")
    for name in tkfont.names(root):
        if name.startswith("Tk"):
            tkfont.nametofont(name, root=root).configure(family=UI_FONT)
    root._cantatio_ui_fonts_loaded = True
