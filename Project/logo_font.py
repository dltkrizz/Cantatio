"""Optional logo typeface, loaded privately for this application on Windows."""
from pathlib import Path
import sys

FONT_FOLDER = Path(__file__).parent / "assets" / "fonts"


def logo_font(widget, size):
    root = widget._root()
    if not hasattr(root, "_cantatio_logo_family"):
        root._cantatio_logo_family = None
        files = sorted(path for path in FONT_FOLDER.glob("*") if path.suffix.lower() in {".ttf", ".otf"})
        for path in files:
            try:
                from fontTools.ttLib import TTFont
                with TTFont(path) as font:
                    family = font["name"].getDebugName(1)
                if not family:
                    continue
                if sys.platform == "win32":
                    import ctypes
                    if not ctypes.windll.gdi32.AddFontResourceExW(str(path.resolve()), 0x10, 0):
                        continue
                else:
                    continue
                root._cantatio_logo_family = family
                break
            except (OSError, ValueError):
                continue
    family = root._cantatio_logo_family
    return (family, size) if family else ("Segoe UI", size, "bold")
