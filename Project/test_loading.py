"""Verify loading lifecycle, cancellation, errors, and document state."""
from concurrent.futures import Future
from pathlib import Path
import tkinter as tk
import unittest
from unittest.mock import patch

from test import MusicApp
from matching_ui import MatchWorkspace


class FakeJob:
    def __init__(self, kind, **options):
        self.kind, self.options = kind, options
        self.events = []
        self.terminal = False
        self.closed = False

    def poll(self):
        events, self.events = self.events, []
        self.terminal = any(kind in {"sheet", "score", "error"} for kind, _ in events)
        return events

    def close(self):
        self.closed = True


class LoadingTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("1200x840")
        self.patch = patch("test.Job", FakeJob)
        self.patch.start()
        self.app = MusicApp(self.root)
        self.path = Path(__file__).with_name("score.musicxml")

    def tearDown(self):
        self.root.destroy()
        self.patch.stop()

    def poll(self, events):
        self.app.sheet_job.events = events
        self.root.after_cancel(self.app.sheet_poll)
        self.app.poll_sheet()

    def test_loading_progress_and_cancel_preserves_current_score(self):
        previous = {"title": "Previous", "pages": [], "note_count": 5}
        self.app.sheet = previous
        self.app.score_file = "previous.musicxml"
        self.app.load_score(self.path)
        self.root.update()
        overlay = self.app.loading_overlay
        self.assertTrue(overlay.winfo_ismapped())
        self.assertEqual(str(self.app.match_button["state"]), "disabled")
        self.poll([("progress", {"message": "Engraving page 2 of 4...", "total": 4, "completed": 1})])
        self.assertEqual(str(overlay.progress["mode"]), "determinate")
        self.assertEqual(float(overlay.progress["value"]), 1)
        job = self.app.sheet_job
        overlay.cancel_button.invoke()
        self.assertTrue(job.closed)
        self.assertFalse(overlay.active)
        self.assertIs(self.app.sheet, previous)
        self.assertEqual(self.app.score_file, "previous.musicxml")
        self.assertEqual(str(self.app.match_button["state"]), "normal")

    def test_error_and_start_failure_dismiss_overlay(self):
        self.app.load_score(self.path)
        self.poll([("error", "Invalid MusicXML")])
        self.assertFalse(self.app.loading_overlay.active)
        self.assertIn("Invalid MusicXML", self.app.status.get())
        self.root.update()
        self.assertTrue(self.app.import_error.winfo_ismapped())
        self.assertIn("Invalid MusicXML", self.app.import_error.message.get())
        with patch("test.Job", side_effect=RuntimeError("Cannot start")):
            self.app.load_score(self.path)
        self.assertFalse(self.app.loading_overlay.active)
        self.assertIn("Cannot start", self.app.status.get())

    def test_success_dismisses_overlay_and_updates_summary(self):
        self.app.load_score(self.path)
        sheet = {"title": "Sample", "pages": [{}], "note_count": 12}
        with patch("test.draw_sheet"):
            self.poll([("sheet", sheet)])
        self.assertFalse(self.app.loading_overlay.active)
        self.assertEqual(self.app.document_state.get(), "READY")
        self.assertIn("1 page", self.app.document_details.get())
        self.assertEqual(self.app.score_name.get(), self.path.name)

    def test_multipage_import_waits_for_background_image_preparation(self):
        self.app.load_score(self.path)
        sheet = {"title": "Sample", "pages": [{}, {}], "note_count": 12}
        prepared = Future()
        with patch.object(self.app, "prepare_score_raster", return_value=prepared), patch("test.draw_sheet") as draw:
            self.poll([("sheet", sheet)])
            draw.assert_not_called()
            self.assertTrue(self.app.loading_overlay.active)
            self.assertIsNone(self.app.sheet)
            prepared.set_result([])
            self.poll([])
        self.assertIs(self.app.sheet, sheet)
        self.assertIn("2 pages", self.app.document_details.get())
        self.assertFalse(self.app.loading_overlay.active)

    def test_scan_uses_recognized_musicxml_for_matching_and_export(self):
        self.app.load_score(self.path.with_suffix(".pdf"))
        job = self.app.sheet_job
        self.assertEqual(job.kind, "scan")
        output = Path(job.options["target"])
        data = self.path.read_bytes()
        output.write_bytes(data)
        with patch("test.draw_sheet"):
            self.poll([("sheet", {"title": "Scan", "pages": [{}], "note_count": 4})])
        self.assertEqual(self.app.score_name.get(), "score.pdf")
        self.assertEqual(self.app.score_file, str(output))
        self.assertEqual(self.app.export_recognized_button.winfo_manager(), "pack")
        with patch.object(self.app, "save_sheet") as save:
            self.app.export_recognized_button.invoke()
            save.assert_called_once_with(data, "score.musicxml")

    def test_new_sheet_cancels_and_closing_releases_worker(self):
        self.app.load_score(self.path)
        first = self.app.sheet_job
        self.app.new_sheet()
        self.assertTrue(first.closed)
        self.assertFalse(self.app.loading_overlay.active)
        self.app.load_score(self.path)
        second = self.app.sheet_job
        self.app.load_score(self.path)
        self.assertTrue(second.closed)
        last = self.app.sheet_job
        self.root.destroy()
        self.assertTrue(last.closed)
        self.root = tk.Tk()
        self.root.withdraw()

    def test_matching_overlay_cancel(self):
        with patch("matching_ui.Job", FakeJob):
            top = tk.Toplevel(self.root)
            ui = MatchWorkspace(top, self.path)
            ui.pack(fill="both", expand=True)
            self.assertTrue(ui.loading_overlay.active)
            job = ui.jobs["score"]
            ui.loading_overlay.cancel_button.invoke()
            self.assertTrue(job.closed)
            self.assertFalse(ui.loading_overlay.active)
            self.assertNotIn("score", ui.jobs)
            top.destroy()


class RealScoreImportTests(unittest.TestCase):
    def test_real_editor_import_completes_with_visible_page(self):
        import time
        root = tk.Tk()
        root.geometry("1200x840")
        errors = []
        root.report_callback_exception = lambda *args: errors.append(args)
        app = MusicApp(root)
        try:
            with patch("test.filedialog.askopenfilename", return_value=str(Path(__file__).with_name("score.musicxml"))):
                app.open_button.invoke()
                app.add_score_button.invoke()
            deadline = time.monotonic() + 60
            while app.sheet_job is not None and time.monotonic() < deadline:
                root.update()
                time.sleep(.02)
            self.assertFalse(errors, errors)
            self.assertIsNone(app.sheet_job, app.status.get())
            self.assertIsNotNone(app.sheet, app.status.get())
            self.assertFalse(app.loading_overlay.active)
            self.assertTrue(app.canvas.find_withtag("score_page"), app.status.get())
            self.assertTrue(app.canvas._score_images)
            self.assertTrue(app.canvas.winfo_ismapped())
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
