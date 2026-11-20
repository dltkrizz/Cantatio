import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from mido import Message
from piano import PianoSound
from test import MusicApp
from matching_ui import MatchWorkspace


class NavigationTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.app = MusicApp(self.root)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_sidebar_dividers_resize_both_panels_and_preserve_the_score(self):
        panels = (self.app.sidebar, self.app.document_sidebar)
        widths = [panel.winfo_width() for panel in panels]
        for panel, delta in zip(panels, (50, -50)):
            handle = next(child for child in panel.master.winfo_children()
                          if isinstance(child, tk.Frame) and child.cget("cursor") == "sb_h_double_arrow")
            x = handle.winfo_rootx() + 2
            handle.event_generate("<ButtonPress-1>", x=2, y=20, rootx=x)
            handle.event_generate("<B1-Motion>", x=2, y=20, rootx=x + delta)
            handle.event_generate("<ButtonRelease-1>", x=2, y=20, rootx=x + delta)
            self.root.update()
        self.assertEqual([panel.winfo_width() for panel in panels], [width + 50 for width in widths])
        self.assertEqual(self.app.title_bar.winfo_height(), 56)
        self.root.geometry(f"{self.root.minsize()[0]}x{self.root.minsize()[1]}")
        self.root.update()
        self.assertLessEqual(sum(panel.winfo_width() for panel in panels), sum(widths) + 32)
        self.assertTrue(self.app.canvas.winfo_ismapped())

    def test_grip_coalesces_motion_and_reflows_score_once_after_release(self):
        grip = next(child for child in self.app.document_sidebar.winfo_children()
                    if child.winfo_class() == "TSizegrip")
        x, y = grip.winfo_rootx() + 2, grip.winfo_rooty() + 2
        start_width = self.root.winfo_width()
        canvas_width = self.app.canvas.winfo_width()

        with patch.object(self.app, "center_score", wraps=self.app.center_score) as reflow:
            grip.event_generate("<ButtonPress-1>", x=2, y=2, rootx=x, rooty=y)
            grip.event_generate("<Motion>", state=256, x=2, y=2, rootx=x - 30, rooty=y)
            pending = self.app.chrome.resize_job
            grip.event_generate("<Motion>", state=256, x=2, y=2, rootx=x - 60, rooty=y)
            self.assertIsNotNone(pending)
            self.assertEqual(self.app.chrome.resize_job, pending)

            self.root.after_cancel(pending)
            self.app.chrome.apply_resize()
            self.root.update()
            self.assertLess(self.root.winfo_width(), start_width)
            self.assertLess(self.app.canvas.winfo_width(), canvas_width)
            self.assertEqual(self.app.sidebar.winfo_height(), self.app.document_sidebar.winfo_height())
            reflow.assert_not_called()

            grip.event_generate("<ButtonRelease-1>", x=2, y=2, rootx=x - 60, rooty=y)
            settled = tk.BooleanVar(self.root)
            self.root.after(300, lambda: settled.set(True))
            self.root.wait_variable(settled)
            self.assertFalse(self.app.live_resize_active)
            self.assertLess(self.app.canvas.winfo_width(), canvas_width)
            reflow.assert_called_once()

    def test_open_score_waits_for_add_file(self):
        with (
            patch("test.filedialog.askopenfilename", return_value="score.musicxml") as choose,
            patch.object(self.app, "load_score") as load,
        ):
            self.app.open_button.invoke()
            choose.assert_not_called()
            self.assertEqual(self.app.open_score_panel.winfo_manager(), "place")
            self.app.add_score_button.invoke()
            choose.assert_called_once()
            load.assert_called_once_with("score.musicxml")
            self.assertFalse(self.app.open_score_panel.winfo_manager())

    def test_playhead_and_midi_note_update_during_recording(self):
        port = Mock()
        port.iter_pending.return_value = []
        with patch("mido.get_input_names", return_value=["Keyboard"]), patch("mido.open_input", return_value=port):
            self.app.toggle_piano()
            ready = tk.BooleanVar(self.root)
            self.root.after(80, lambda: ready.set(True))
            self.root.wait_variable(ready)
        panel = self.app.piano_panel
        self.assertEqual(panel.midi_device.get(), "Keyboard")
        self.assertEqual(self.app.piano_flyout.winfo_manager(), "place")
        panel.after_cancel(panel.midi_poll_job)
        port.iter_pending.return_value = [Message("note_on", note=60, velocity=80)]
        with patch.object(PianoSound, "press"):
            panel.poll_midi()
        self.assertTrue(panel.recording)
        self.assertEqual(self.app.live_notes, [(60, 0)])
        initial_x = self.app.canvas.coords("score_pointer")[0]
        self.root.after_cancel(self.app.live_timer)
        with patch("test.monotonic", return_value=panel.origin + 0.5):
            self.app.advance_live_piano()
        self.assertGreater(self.app.canvas.coords("score_pointer")[0], initial_x)
        self.assertEqual(len(self.app.canvas.find_withtag("live_note")), 1)
        self.app.piano_flyout.header_label.event_generate("<ButtonPress-1>")
        self.assertEqual(self.app.piano_flyout.winfo_manager(), "place")
        self.app.canvas.event_generate("<ButtonPress-1>")
        self.assertFalse(self.app.piano_flyout.winfo_manager())
        self.assertTrue(panel.recording)
        with patch.object(self.app, "load_score") as load:
            panel.finish_recording()
            load.assert_called_once()
        self.assertIsNone(self.app.live_timer)

    def test_open_score_closes_when_clicking_outside(self):
        self.app.open_button.invoke()
        self.root.update()
        self.app.open_button.event_generate("<ButtonPress-1>")
        self.assertEqual(self.app.open_score_panel.winfo_manager(), "place")
        self.app.canvas.event_generate("<ButtonPress-1>")
        self.assertFalse(self.app.open_score_panel.winfo_manager())

    def test_score_zoom_expands_the_scrollable_page(self):
        before = self.app.canvas.coords("blank_score_title")
        self.app.set_zoom(150)
        self.root.update_idletasks()
        self.assertEqual(self.app.zoom_label.get(), "150%")
        self.assertGreater(self.app.canvas.coords("blank_score_title")[1], before[1])
        self.assertLess(self.app.canvas.xview()[1] - self.app.canvas.xview()[0], 1)
        self.app.set_zoom(100)
        self.root.update_idletasks()
        self.assertEqual(self.app.canvas.xview(), (0., 1.))

    def test_settings_is_inline_and_returns_to_score(self):
        if self.app.resize_pending is not None:
            self.root.after_cancel(self.app.resize_pending)
        self.app.center_score()
        self.root.update_idletasks()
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

    def test_matching_panel_is_attached_and_can_be_reopened(self):
        score_height = self.app.canvas.winfo_height()
        with patch.object(MatchWorkspace, "refresh_devices"), patch.object(MatchWorkspace, "load_score"):
            self.app.open_match_workspace()
        match = self.app.match_window
        panel = self.app.match_panel
        self.assertEqual(match.winfo_toplevel(), self.root)
        self.root.update()
        self.assertTrue(self.app.canvas.winfo_ismapped())
        self.assertTrue(match.winfo_ismapped())
        self.assertEqual(panel.winfo_manager(), "place")
        self.assertEqual(panel.winfo_rootx() - self.app.workspace.winfo_rootx(), 8)
        self.assertEqual(panel.winfo_rooty() - self.app.workspace.winfo_rooty(), 8)
        self.assertLessEqual(panel.winfo_rootx() + panel.winfo_width(),
                             self.app.canvas.winfo_rootx() + self.app.canvas.winfo_width())
        self.assertEqual(self.app.canvas.winfo_height(), score_height)
        self.app.canvas.score_onsets = [0, 1]
        self.app.canvas.score_note_positions = {0: [(100, 190)], 1: [(200, 210)]}
        self.app.canvas.score_note_widths = {(100, 190): 10, (200, 210): 12}
        match.redraw_pointer()
        pointer, = self.app.canvas.find_withtag("score_pointer")
        self.assertEqual(self.app.canvas.coords(pointer), [92, 155])
        match.quarter = 1
        match.redraw_pointer()
        pointer, = self.app.canvas.find_withtag("score_pointer")
        self.assertEqual(self.app.canvas.coords(pointer), [190.5, 175])
        self.assertEqual(match.status.get(), "")
        self.assertFalse(any(child.winfo_class() == "TProgressbar" for child in match.winfo_children()))
        self.assertFalse(any(child.winfo_class() == "TButton" for child in panel.winfo_children()[0].winfo_children()))
        self.app.match_button.invoke()
        self.root.update()
        self.assertFalse(panel.winfo_ismapped())
        self.assertTrue(self.app.canvas.find_withtag("score_pointer"))
        self.app.open_match_workspace()
        self.root.update()
        self.assertTrue(panel.winfo_ismapped())
        self.app.appearance.open_settings()
        self.assertEqual(self.app.active_page, "settings")
        self.assertEqual(self.app.settings_return, "match")
        self.app.show_page(self.app.settings_return)
        self.assertEqual(self.app.active_page, "match")
        self.app.show_score()
        self.assertFalse(self.app.canvas.find_withtag("score_pointer"))
        self.app.open_match_workspace()
        self.assertIs(self.app.match_window, match)
        self.assertIs(self.app.match_panel, panel)


if __name__ == "__main__":
    unittest.main()
