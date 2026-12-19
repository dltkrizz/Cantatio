"""Tests for clicking any bar in Practice mode to jump before or during live matching."""
from copy import deepcopy
import gc
from pathlib import Path
from queue import SimpleQueue
import tempfile
import tkinter as tk
import unittest
from unittest.mock import patch
import xml.etree.ElementTree as ET

from matching_engine import drain_seek, onset_index_for_quarter
from matching_ui import MatchWorkspace
from measure_hover import get_measure_hover
from midi_follow import MidiFollower
from sheet_music import load_sheet
from test import MusicApp


class FakeSeekJob:
    def __init__(self, kind, **options):
        self.kind = kind
        self.options = options
        self.events = []
        self.terminal = False
        self.closed = False
        self.seeks = []

    def poll(self):
        events, self.events = self.events, []
        self.terminal = any(kind in {"score", "devices", "error", "complete"} for kind, _ in events)
        return events

    def seek(self, quarter):
        self.seeks.append(quarter)

    def close(self):
        self.closed = True


class PracticeSeekTests(unittest.TestCase):
    def test_midi_follower_seek_jumps_cleanly_and_clears_marks(self):
        follower = MidiFollower([{60}, {62}, {64}, {67}])
        # Play a wrong note at chord 0 to generate marks.
        step, added, _, _ = follower.press(61)
        self.assertTrue(step.wrong)
        self.assertTrue(added)

        # Jump directly to chord 2 (pitch 64).
        follower.seek(2)
        self.assertEqual(follower.next_index, 2)
        self.assertFalse(follower.fixed_marks)
        self.assertFalse(follower.recent_marks)

        step, added, removed, finished = follower.press(64)
        self.assertEqual(step.onset, 2)
        self.assertFalse(step.wrong)
        self.assertFalse(added)
        self.assertFalse(finished)
        self.assertEqual(follower.next_index, 3)

        # Jump back to chord 0 and verify matching restarts from 0.
        follower.seek(0)
        step, _, _, _ = follower.press(60)
        self.assertEqual(step.onset, 0)
        self.assertFalse(step.wrong)
        self.assertEqual(follower.next_index, 1)

    def test_onset_index_and_drain_seek_helpers(self):
        quarters = [0.0, 2.0, 4.0, 8.0, 12.0]
        self.assertEqual(onset_index_for_quarter(quarters, 0.0), 0)
        self.assertEqual(onset_index_for_quarter(quarters, 4.0), 2)
        # Clicking a bar starting at 5.0 (e.g. rest before 8.0) snaps to 8.0 (index 3).
        self.assertEqual(onset_index_for_quarter(quarters, 5.0), 3)
        self.assertEqual(onset_index_for_quarter(quarters, 99.0), 4)

        q = SimpleQueue()
        q.put(("seek", 4.0))
        q.put(("seek", 12.0))
        self.assertEqual(drain_seek(q), 12.0)
        self.assertIsNone(drain_seek(q))

    def test_clicking_bars_in_practice_mode_seeks_before_and_during_live_match(self):
        sample = Path(__file__).with_name("score.musicxml")
        tree = ET.parse(sample)
        part = tree.getroot().find("part")
        base = part.find("measure")
        for number in range(2, 5):
            measure = deepcopy(base)
            measure.set("number", str(number))
            for attr in measure.findall("attributes"):
                measure.remove(attr)
            part.append(measure)

        with tempfile.TemporaryDirectory() as directory:
            home = Path(directory)
            score_path = home / "four_bars.musicxml"
            tree.write(score_path, encoding="utf-8", xml_declaration=True)
            sheet = load_sheet(score_path)

            measures = sheet["pages"][0]["measures"]
            self.assertEqual(len(measures), 4)
            self.assertEqual([m["number"] for m in measures], [1, 2, 3, 4])
            self.assertEqual([m["qstamp"] for m in measures], [0.0, 4.0, 8.0, 12.0])

            root = tk.Tk()
            root.geometry("1200x820")
            try:
                with (
                    patch("appearance.SETTINGS_PATH", home / "settings.json"),
                    patch("test.Path.home", return_value=home),
                    patch("matching_ui.Job", FakeSeekJob),
                    patch.object(MatchWorkspace, "refresh_devices"),
                ):
                    app = MusicApp(root)
                    app.sheet = sheet
                    app.score_file = str(score_path)
                    app.draw_template()
                    app.start_practice()
                    root.update()

                    match = app.match_window
                    match.notes = [(float(i), 1.0, 60) for i in range(16)]
                    match._controls()
                    hover = get_measure_hover(app.canvas)
                    self.assertEqual(hover.click_cursor, "hand2")
                    self.assertEqual(len(hover.regions), 4)

                    def click_bar(bar_index):
                        x1, y1, x2, y2 = hover.regions[bar_index]["bounds"]
                        cx = round((x1 + x2) / 2 - app.canvas.canvasx(0))
                        cy = round((y1 + y2) / 2 - app.canvas.canvasy(0))
                        app.canvas.event_generate("<ButtonPress-1>", x=cx, y=cy)
                        root.update()

                    # 1. Click bar 3 before Start live -> sets start position to bar 3 (quarter 8.0).
                    click_bar(2)
                    self.assertAlmostEqual(match.start_quarter, 8.0)
                    self.assertAlmostEqual(match.quarter, 8.0)
                    self.assertIn("bar 3", match.status.get())
                    bar3_pointer_x = app.canvas.coords("score_pointer")[0]

                    # 2. Start live -> passes start_quarter=8.0 and live_seek=True to worker.
                    match.start_live()
                    job = match.jobs["match"]
                    self.assertEqual(job.options.get("start_quarter"), 8.0)
                    self.assertTrue(job.options.get("live_seek"))

                    # Simulate an active wrong mark, then click bar 2 during live session.
                    match.note_marks.add((8.0, 60, "missing"))
                    click_bar(1)
                    self.assertEqual(job.seeks, [4.0])
                    self.assertAlmostEqual(match.quarter, 4.0)
                    self.assertFalse(match.note_marks)
                    self.assertIn("bar 2", match.status.get())
                    bar2_pointer_x = app.canvas.coords("score_pointer")[0]
                    self.assertLess(bar2_pointer_x, bar3_pointer_x)

                    # 3. Click bar 4 during live session -> jumps forward and sends seek(12.0).
                    click_bar(3)
                    self.assertEqual(job.seeks, [4.0, 12.0])
                    self.assertAlmostEqual(match.quarter, 12.0)
                    self.assertIn("bar 4", match.status.get())
                    bar4_pointer_x = app.canvas.coords("score_pointer")[0]
                    self.assertGreater(bar4_pointer_x, bar3_pointer_x)

                    # 4. Worker clear_marks event clears marks cleanly.
                    match.note_marks.add((12.0, 60, "missing"))
                    job.events = [("clear_marks", None)]
                    match.after_cancel(match.after_id)
                    match._poll()
                    self.assertFalse(match.note_marks)

                    # 5. Leaving Practice mode disables clickable bar cursor.
                    app.show_library()
                    self.assertEqual(hover.click_cursor, "")
            finally:
                root.destroy()
                gc.collect()


if __name__ == "__main__":
    unittest.main()
