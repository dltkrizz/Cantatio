import tkinter as tk
from tkinter import font
import unittest

from logo_font import logo_font


class LogoFontTests(unittest.TestCase):
    def test_gakys_is_used_by_tk(self):
        root = tk.Tk()
        root.withdraw()
        try:
            selected = logo_font(root, 25)
            self.assertEqual(selected[0], "Gakys")
            actual = font.Font(root=root, font=selected)
            self.assertEqual(actual.actual("family").lower(), "gakys")
        finally:
            root.destroy()

    def test_interface_uses_slab_serif_and_preserves_logo(self):
        from test import MusicApp
        from ui_fonts import UI_FONT
        root = tk.Tk()
        root.withdraw()
        try:
            app = MusicApp(root)
            for weight in ("normal", "bold"):
                actual = font.Font(root=root, family=UI_FONT, size=12, weight=weight)
                self.assertEqual(actual.actual("family"), UI_FONT)
            self.assertEqual(font.nametofont("TkDefaultFont", root=root).actual("family"), UI_FONT)
            self.assertEqual(logo_font(root, 25)[0], "Gakys")
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
