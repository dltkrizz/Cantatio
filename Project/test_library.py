"""Tests for Library first-page thumbnails, rectangular n x m grid, and push-down mode dropdown."""
import gc
import json
from pathlib import Path
import shutil
import tempfile
import time
import tkinter as tk
import unittest
from unittest.mock import patch

from library_thumbnails import (
    THUMB_HEIGHT,
    THUMB_WIDTH,
    load_cached_thumbnail,
    render_first_page_thumbnail,
    thumbnail_cache_path,
)
from test import MusicApp


class FakeJob:
    def __init__(self, kind, **options):
        self.kind = kind
        self.options = options
        self.events = []
        self.terminal = False
        self.closed = False

    def poll(self):
        events, self.events = self.events, []
        self.terminal = any(kind in {"sheet", "score", "error"} for kind, _ in events)
        return events

    def close(self):
        self.closed = True


class LibraryTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(ignore_cleanup_errors=True)
        self.home = Path(self.directory.name)
        self.sample = Path(__file__).with_name("score.musicxml")
        self.score = self.home / "SampleScore.musicxml"
        shutil.copyfile(self.sample, self.score)
        (self.home / ".cantatio-library.json").write_text(
            json.dumps([str(self.score)]), encoding="utf-8"
        )
        self.settings_patch = patch("appearance.SETTINGS_PATH", self.home / "settings.json")
        self.home_patch = patch("test.Path.home", return_value=self.home)
        self.settings_patch.start()
        self.home_patch.start()
        self.root = tk.Tk()
        self.root.geometry("1200x820")
        self.tk_errors = []
        self.root.report_callback_exception = lambda *args: self.tk_errors.append(args)

    def tearDown(self):
        self.root.destroy()
        gc.collect()
        self.home_patch.stop()
        self.settings_patch.stop()
        self.directory.cleanup()
        self.assertFalse(self.tk_errors, self.tk_errors)

    def test_first_page_thumbnail_renders_and_caches_to_disk(self):
        cache_dir = self.home / ".cantatio-thumbnails"
        image = render_first_page_thumbnail(self.score, cache_dir)
        self.assertIsNotNone(image)
        self.assertEqual(image.size, (THUMB_WIDTH, THUMB_HEIGHT))
        pixels = (image.get_flattened_data() if hasattr(image, "get_flattened_data") else image.getdata())
        ink_pixels = sum(1 for r, g, b in pixels if r < 220 and g < 220 and b < 220)
        self.assertGreater(ink_pixels, 100)
        cache_file = thumbnail_cache_path(self.score, cache_dir)
        self.assertTrue(cache_file.is_file())
        cached = load_cached_thumbnail(self.score, cache_dir)
        self.assertIsNotNone(cached)
        self.assertEqual(cached.size, (THUMB_WIDTH, THUMB_HEIGHT))

    def test_library_grid_fills_width_and_dropdown_reuses_bar_on_same_row(self):
        names = (
            "Nocturne in E flat major, Op. 9 No. 2 - Ivory Concerto Edition.musicxml",
            "sample.musicxml",
            "Piece3.musicxml",
            "Piece4.musicxml",
            "Piece5.musicxml",
            "Piece6.musicxml",
        )
        scores = []
        for name in names:
            target = self.home / name
            shutil.copyfile(self.sample, target)
            scores.append(str(target))
        (self.home / ".cantatio-library.json").write_text(json.dumps(scores), encoding="utf-8")

        app = MusicApp(self.root)
        self.root.update()

        # Rounded-square '+' button has no text and uses an image icon.
        self.assertEqual(app.open_library_button.cget("text"), "")
        self.assertTrue(str(app.open_library_button.cget("image")))

        # Cards fill the available row width naturally before wrapping to the next row.
        cols = app.library_columns
        self.assertGreaterEqual(cols, 4)
        positions = [
            (int(app.library_cards[p]["frame"].grid_info()["row"]),
             int(app.library_cards[p]["frame"].grid_info()["column"]))
            for p in scores
        ]
        expected = [((i // cols) * 2, i % cols) for i in range(len(scores))]
        self.assertEqual(positions, expected)
        self.assertEqual(app.library_count_badge.cget("text"), "6 scores")

        # Cards with very long vs short titles must have identical constant height and width, and no chevron.
        heights = {app.library_cards[p]["frame"].winfo_height() for p in scores}
        widths = {app.library_cards[p]["frame"].winfo_width() for p in scores}
        self.assertEqual(len(heights), 1)
        self.assertEqual(len(widths), 1)
        for p in scores:
            self.assertNotIn("chevron", app.library_cards[p])
        self.assertTrue(app.library_cards[scores[0]]["title"].cget("text").endswith("…"))
        self.assertEqual(app.library_cards[scores[1]]["title"].cget("text"), "sample.musicxml")
        self.assertEqual(app.library_cards[scores[1]]["badge"].cget("text"), "XML")

        top_card = app.library_cards[scores[0]]
        sibling_card = app.library_cards[scores[1]]
        below_card = app.library_cards[scores[cols]]
        before_width = top_card["frame"].winfo_width()
        before_y = below_card["frame"].winfo_rooty()

        # Clicking top card opens a full-width horizontal dropdown below its row without widening the card.
        top_card["preview"].event_generate("<ButtonPress-1>", x=10, y=10)
        settled = tk.BooleanVar(self.root)
        self.root.after(200, lambda: settled.set(True))
        self.root.wait_variable(settled)
        self.root.update()

        dropdown = app.library_dropdown
        self.assertIsNotNone(dropdown)
        self.assertIs(dropdown.master, app.recent_grid)
        self.assertEqual(top_card["frame"].winfo_width(), before_width)
        self.assertEqual(top_card["frame"].winfo_width(), sibling_card["frame"].winfo_width())
        self.assertEqual(set(dropdown.mode_buttons), {"practice", "falling"})
        self.assertNotIn("piano", dropdown.mode_buttons)

        # Practice mode and Falling notes sit side-by-side horizontally across the full dropdown bar.
        practice_btn = dropdown.mode_buttons["practice"][0]
        falling_btn = dropdown.mode_buttons["falling"][0]
        self.assertEqual(practice_btn.winfo_rooty(), falling_btn.winfo_rooty())
        self.assertGreater(falling_btn.winfo_rootx(), practice_btn.winfo_rootx())
        self.assertGreater(dropdown.winfo_width(), before_width * 2)

        # Cards in the row below must move downward instead of being covered.
        after_y = below_card["frame"].winfo_rooty()
        self.assertGreater(after_y, before_y + 30)

        # Clicking another card in the same row reuses the exact same dropdown bar and only moves the pointer.
        first_pointer_x = dropdown.pointer_x
        sibling_card["preview"].event_generate("<ButtonPress-1>", x=10, y=10)
        settled2 = tk.BooleanVar(self.root)
        self.root.after(200, lambda: settled2.set(True))
        self.root.wait_variable(settled2)
        self.root.update()
        self.assertIs(app.library_dropdown, dropdown)
        self.assertEqual(app.library_dropdown_path, scores[1])
        self.assertGreater(dropdown.pointer_x, first_pointer_x + before_width * 0.5)

        # Invoking Practice mode now targets the newly selected sibling card.
        with patch.object(app, "choose_library_mode") as choose:
            practice_btn.invoke()
            choose.assert_called_once_with(scores[1], "practice")

        # Collapsing the dropdown by clicking the active card restores the row below.
        sibling_card["title"].event_generate("<ButtonPress-1>", x=4, y=4)
        self.root.update()
        self.assertIsNone(app.library_dropdown)
        self.assertEqual(below_card["frame"].winfo_rooty(), before_y)

        # Hover highlight tracks a single card cleanly and never stays stuck on loaded cards.
        palette = app.appearance.palette
        app.sheet = {"title": "Sample", "pages": [{}], "note_count": 4}
        app.opened_score_path = scores[0]
        app.paint_library_cards()
        self.assertEqual(top_card["frame"].cget("highlightbackground"), palette["border"])
        app.set_hovered_library_card(scores[0])
        self.assertEqual(top_card["frame"].cget("highlightbackground"), palette["accent"])
        app.set_hovered_library_card(scores[1])
        self.assertEqual(top_card["frame"].cget("highlightbackground"), palette["border"])
        self.assertEqual(sibling_card["frame"].cget("highlightbackground"), palette["accent"])
        app.show_library()
        self.assertIsNone(app.hovered_library_card)
        self.assertEqual(sibling_card["frame"].cget("highlightbackground"), palette["border"])

    def test_library_card_shows_real_thumbnail_and_dropdown_dismisses(self):
        app = MusicApp(self.root)
        self.root.update()
        path = str(self.score)
        card = app.library_cards[path]
        self.assertEqual(card["title"].cget("text"), self.score.name)
        self.assertFalse(app.sidebar_resize_handles[app.sidebar].winfo_manager())

        deadline = time.monotonic() + 15
        while path not in app.library_thumbnails and time.monotonic() < deadline:
            app.poll_library_thumbnails()
            self.root.update()
            time.sleep(0.05)
        self.assertIn(path, app.library_thumbnails)
        self.assertIn(path, app.library_thumbnail_images)
        self.assertEqual(str(card["preview"].cget("image")), str(app.library_thumbnail_images[path]))

        # Click preview -> opens inline dropdown with Practice mode & Falling notes only.
        card["preview"].event_generate("<ButtonPress-1>", x=10, y=10)
        self.root.update()
        dropdown = app.library_dropdown
        self.assertIsNotNone(dropdown)
        self.assertEqual(set(dropdown.mode_buttons), {"practice", "falling"})
        self.assertEqual(dropdown.mode_buttons["practice"][0].cget("text"), "Practice mode")
        self.assertEqual(dropdown.mode_buttons["falling"][0].cget("text"), "Falling notes")

        # Dismiss with Escape.
        app.escape_loading()
        self.assertIsNone(app.library_dropdown)

        # Reopen and dismiss by clicking outside.
        card["preview"].event_generate("<ButtonPress-1>", x=4, y=4)
        self.root.update()
        self.assertIsNotNone(app.library_dropdown)
        app.home.event_generate("<ButtonPress-1>", x=4, y=4)
        self.root.update()
        self.assertIsNone(app.library_dropdown)

    def test_dropdown_choices_load_and_launch_practice_and_falling(self):
        fake_sheet = {
            "title": "Sample",
            "pages": [{}],
            "note_count": 4,
            "practice": {"notes": [(0, 1, 60)], "systems": [{"page": 0, "start": 0, "anchors": [], "bounds": (0, 0, 10, 10)}]},
        }
        with patch("test.Job", FakeJob), patch("test.draw_sheet"):
            app = MusicApp(self.root)
            self.root.update()
            path = str(self.score)
            card = app.library_cards[path]

            # 1. Pick Practice mode -> loads score, then opens Practice mode automatically.
            card["preview"].event_generate("<ButtonPress-1>", x=4, y=4)
            self.root.update()
            with patch.object(app, "start_practice") as start_practice:
                app.library_dropdown.mode_buttons["practice"][0].invoke()
                self.assertEqual(app.pending_library_mode, "practice")
                app.sheet_job.events = [("sheet", fake_sheet)]
                self.root.after_cancel(app.sheet_poll)
                app.poll_sheet()
                start_practice.assert_called_once()
                self.assertIsNone(app.pending_library_mode)

            # 2. Return to Library and pick Falling notes -> already loaded, opens immediately.
            app.show_library()
            self.root.update()
            card = app.library_cards[path]
            card["preview"].event_generate("<ButtonPress-1>", x=4, y=4)
            self.root.update()
            with patch.object(app, "load_score") as load_score, patch.object(app, "start_falling") as start_falling:
                app.library_dropdown.mode_buttons["falling"][0].invoke()
                load_score.assert_not_called()
                start_falling.assert_called_once()

    def test_failed_library_load_updates_library_status(self):
        with patch("test.Job", FakeJob):
            app = MusicApp(self.root)
            app.load_from_library(str(self.score))
            app.sheet_job.events = [("error", "Corrupt file")]
            self.root.after_cancel(app.sheet_poll)
            app.poll_sheet()
            self.assertIn("Corrupt file", app.library_status.get())

    def test_composed_music_is_automatically_added_to_library_and_deduplicated_on_save(self):
        from piano import recording_xml

        xml_bytes = recording_xml([(60, 0.0, 0.5), (64, 0.5, 1.0)], 120)
        fake_sheet = {"title": "Piano recording", "pages": [{}], "note_count": 2}
        with patch("test.Job", FakeJob), patch("test.draw_sheet"):
            app = MusicApp(self.root)
            self.root.update()
            self.assertEqual(app.composed_heading.cget("text"), "COMPOSED MUSIC")
            self.assertGreater(app.composed_grid.winfo_rooty(), app.recent_grid.winfo_rooty())

            app.pre_recording_labels = ("Untitled score", "Blank piano sheet", "NO SCORE")
            app.load_piano_recording(xml_bytes)
            composed_path = app.last_composed_path
            self.assertIsNotNone(composed_path)
            self.assertTrue(Path(composed_path).is_file())
            app.sheet_job.events = [("sheet", fake_sheet)]
            self.root.after_cancel(app.sheet_poll)
            app.poll_sheet()

            # Composed file goes to COMPOSED MUSIC section (not RECENTLY OPENED) and persists.
            self.assertEqual(app.composed_files[0], composed_path)
            self.assertNotIn(composed_path, app.recent_files)
            self.assertIs(app.library_cards[composed_path]["grid_frame"], app.composed_grid)
            saved_data = json.loads((self.home / ".cantatio-library.json").read_text(encoding="utf-8"))
            self.assertEqual(saved_data["composed"][0], composed_path)

            # Saving under a custom name replaces the auto-saved entry inside COMPOSED MUSIC.
            exported = self.home / "My Melody.musicxml"
            with patch("test.filedialog.asksaveasfilename", return_value=str(exported)):
                app.save_sheet(xml_bytes)
            resolved_export = str(exported.resolve())
            self.assertTrue(exported.is_file())
            self.assertEqual(app.composed_files[0], resolved_export)
            self.assertNotIn(composed_path, app.composed_files)
            self.assertNotIn(resolved_export, app.recent_files)
            self.assertIs(app.library_cards[resolved_export]["grid_frame"], app.composed_grid)
            self.assertEqual(app.score_name.get(), "My Melody.musicxml")

            # Clicking a composed card opens its dropdown inside composed_grid cleanly.
            app.show_library()
            self.root.update()
            composed_card = app.library_cards[resolved_export]
            composed_card["preview"].event_generate("<ButtonPress-1>", x=10, y=10)
            self.root.update()
            self.assertIsNotNone(app.library_dropdown)
            self.assertIs(app.library_dropdown.master, app.composed_grid)

    def test_delete_button_removes_recent_and_deletes_composed_files(self):
        from piano import recording_xml

        app = MusicApp(self.root)
        self.root.update()
        recent_path = str(self.score)
        card = app.library_cards[recent_path]

        # Open dropdown and verify Delete button sits to the right of Practice & Falling.
        card["preview"].event_generate("<ButtonPress-1>", x=10, y=10)
        self.root.update()
        dropdown = app.library_dropdown
        self.assertIsNotNone(dropdown)
        self.assertEqual(dropdown.delete_button.cget("text"), "Delete")
        falling_btn = dropdown.mode_buttons["falling"][0]
        self.assertGreater(dropdown.delete_button.winfo_rootx(), falling_btn.winfo_rootx())

        # Cancelling confirmation leaves the library entry untouched.
        with patch("test.messagebox.askyesno", return_value=False):
            dropdown.delete_button.invoke()
        self.assertIn(recent_path, app.recent_files)
        self.assertIn(recent_path, app.library_cards)

        # Confirming removes an external file from library & resets loaded state, without deleting on disk.
        app.sheet = {"title": "Sample", "pages": [{}], "note_count": 4}
        app.opened_score_path = str(self.score.resolve())
        app.score_file = app.opened_score_path
        with patch("test.messagebox.askyesno", return_value=True):
            dropdown.delete_button.invoke()
        self.assertNotIn(recent_path, app.recent_files)
        self.assertNotIn(recent_path, app.library_cards)
        self.assertIsNone(app.sheet)
        self.assertTrue(self.score.is_file())
        self.assertIn("Removed", app.library_status.get())

        # Deleting a Cantatio-managed composed file permanently deletes it from disk & Composed Music.
        xml_bytes = recording_xml([(60, 0.0, 0.5)], 120)
        composed_file = app.next_composition_path()
        composed_file.write_bytes(xml_bytes)
        composed_path = str(composed_file.resolve())
        app.remember_score(composed_path, composed=True)
        self.root.update()
        self.assertIn(composed_path, app.composed_files)
        composed_card = app.library_cards[composed_path]
        composed_card["preview"].event_generate("<ButtonPress-1>", x=10, y=10)
        self.root.update()
        with patch("test.messagebox.askyesno", return_value=True):
            app.delete_selected_library_file()
        self.assertFalse(composed_file.exists())
        self.assertNotIn(composed_path, app.composed_files)
        self.assertNotIn(composed_path, app.library_cards)
        self.assertIn("Deleted", app.library_status.get())


if __name__ == "__main__":
    unittest.main()
