import tkinter as tk
import unittest
from unittest.mock import patch

from test import MusicApp
from matching_ui import MatchWorkspace


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.app = MusicApp(self.root)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_settings_is_inline_and_returns_to_score(self):
        self.app.canvas.yview_moveto(.2)
        position = self.app.canvas.yview()[0]
        self.app.settings_button.invoke()
        self.root.update()
        self.assertEqual(self.app.active_page, "settings")
        self.assertTrue(self.app.settings_page.winfo_ismapped())
        self.assertFalse(self.app.content.winfo_ismapped())
        self.assertFalse([child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel)])
        self.app.show_score()
        self.root.update()
        self.assertTrue(self.app.canvas.winfo_ismapped())
        self.assertAlmostEqual(self.app.canvas.yview()[0], position, places=2)

    def test_matching_and_settings_share_window_and_reuse_pages(self):
        with patch.object(MatchWorkspace, "refresh_devices"), patch.object(MatchWorkspace, "load_score"):
            self.app.open_match_workspace()
        match = self.app.match_window
        self.assertEqual(match.winfo_toplevel(), self.root)
        self.root.update()
        self.assertTrue(self.app.canvas.winfo_ismapped())
        self.assertTrue(match.winfo_ismapped())
        self.app.canvas.score_onsets = [0, 1]
        self.app.canvas.score_note_positions = {0: [(100, 190)], 1: [(200, 210)]}
        match.quarter = 1
        match.redraw_pointer()
        pointer, = self.app.canvas.find_withtag("score_pointer")
        self.assertEqual(self.app.canvas.coords(pointer)[-2:], [200, 202])
        self.app.appearance.open_settings()
        self.assertEqual(self.app.active_page, "settings")
        self.assertEqual(self.app.settings_return, "match")
        self.app.show_page(self.app.settings_return)
        self.assertEqual(self.app.active_page, "match")
        self.app.show_score()
        self.assertFalse(self.app.canvas.find_withtag("score_pointer"))
        self.app.open_match_workspace()
        self.assertIs(self.app.match_window, match)
        self.assertFalse([child for child in self.root.winfo_children() if isinstance(child, tk.Toplevel)])


if __name__ == "__main__":
    unittest.main()
