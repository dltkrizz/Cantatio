"""Regression checks for imported sheet notes and canvas mouse scrolling."""
from copy import deepcopy
import gc
import tempfile
import xml.etree.ElementTree as ET
from pathlib import Path
import tkinter as tk
import unittest
from unittest.mock import patch

from sheet_music import load_sheet, draw_sheet
from test import MusicApp
from matching_ui import MatchWorkspace


class SheetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.path = Path(__file__).with_name("score.musicxml")
        cls.sheet = load_sheet(cls.path)

    def setUp(self):
        self.root = tk.Tk()
        self.root.geometry("1100x600")

    def tearDown(self):
        self.root.destroy()
        # Release Tk variables on the UI thread before another sheet worker runs.
        gc.collect()

    def test_sample_notes_render_and_wheel_scrolls_editor(self):
        app = MusicApp(self.root)
        self.assertEqual(self.sheet["note_count"], 4)
        self.assertIn('class="note', self.sheet["pages"][0]["svg"])
        app.sheet = self.sheet
        app.draw_template()
        self.assertEqual(len(app.canvas.find_withtag("score_page")), 1)
        self.root.update()
        before = app.canvas.yview()[0]
        app.canvas.event_generate("<MouseWheel>", delta=-120)
        self.assertGreater(app.canvas.yview()[0], before)
        app.canvas.event_generate("<MouseWheel>", delta=120)
        self.assertAlmostEqual(app.canvas.yview()[0], before, places=2)

    def test_falling_notes_choices_follow_language(self):
        from falling_notes import FallingNotes

        app = MusicApp(self.root)
        with patch("mido.get_input_names", return_value=[]):
            panel = FallingNotes(app.workspace, self.sheet, app.play_piano_sound)
        down, entry, up = panel.tempo_controls
        panel.bpm.set("120")
        up.invoke()
        self.assertEqual(panel.bpm.get(), "125")
        down.invoke()
        self.assertEqual(panel.bpm.get(), "120")
        panel.controls(True)
        self.assertTrue(up.instate(["disabled"]))
        self.assertEqual(entry.cget("state"), "disabled")
        self.assertTrue(panel.tolerance_menu.instate(["disabled"]))
        panel.controls(False)
        self.assertEqual(panel.tolerance_menu.get(), "140 ms")
        panel.tolerance_menu.current(panel.tolerance_menu.cget("values").index("220 ms"))
        panel.tolerance_menu.event_generate("<<ComboboxSelected>>")
        with patch("falling_notes.PracticeSound") as sound:
            sound.return_value.rate = 44100
            self.assertEqual(panel.beat_unit.get(), "Score meter")
            panel.start()
            self.assertEqual(panel.game.good_window, .220)
            panel.stop()
        panel.beat_unit.set("Quarter note")
        for code, beat, device, volume in (
            ("zh-TW", "四分音符一拍", "無 MIDI 輸入", "背景音量"),
            ("id", "Not seperempat", "Tanpa input MIDI", "Volume pengiring"),
            ("en", "Quarter note", "No MIDI input", "Backing volume"),
        ):
            app.appearance.language = code
            app.appearance.apply()
            self.assertEqual(panel.beat_menu.get(), beat)
            self.assertEqual(panel.menu.get(), device)
            labels = {child.cget("text") for row in panel.winfo_children()
                      for child in row.winfo_children() if child.winfo_class() == "TLabel"}
            self.assertIn(volume, labels)

    def test_falling_notes_tolerance_applies_to_both_early_and_late_notes(self):
        from rhythm_game import Performance

        notes = [(1, 1, 60)]
        for offset in (-.18, .18):
            normal = Performance(notes, 3, 60)
            relaxed = Performance(notes, 3, 60, tolerance_ms=220)
            self.assertEqual(normal.press(60, 1 + offset)[-1], (60, "Miss"))
            self.assertEqual(relaxed.press(60, 1 + offset)[-1], (60, "Good"))
        self.assertEqual(Performance(notes, 3, 60, tolerance_ms=220).press(60, 1.03)[-1],
                         (60, "Perfect"))

    def test_long_score_adds_systems_and_keeps_every_note(self):
        app = MusicApp(self.root)
        sheet = deepcopy(self.sheet)
        tree = ET.parse(self.path)
        part = tree.getroot().find("part")
        base = part.find("measure")
        for index in range(1, 160):
            cell = deepcopy(base)
            cell.set("number", str(index + 1))
            for attributes in cell.findall("attributes"):
                cell.remove(attributes)
            part.append(cell)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "long.musicxml"
            tree.write(path, encoding="utf-8", xml_declaration=True)
            sheet = load_sheet(path)
        self.assertEqual(sheet["note_count"], 640)
        self.assertGreater(len(sheet["pages"]), 1)
        draw_sheet(app.canvas, sheet)
        self.assertEqual(len(app.canvas.find_withtag("score_page")), len(sheet["pages"]))
        self.assertGreater(float(app.canvas["scrollregion"].split()[3]), 1200)

    def test_matching_wheel_scrolls_time_and_disables_auto_follow(self):
        with patch.object(MatchWorkspace, "refresh_devices"), patch.object(MatchWorkspace, "load_score"):
            ui = MatchWorkspace(self.root)
        ui.pack(fill="both", expand=True)
        ui.notes = [(0, 1, 21), (100, 1, 108)]
        ui._draw_notes()
        self.root.update()
        before = ui.canvas.xview()[0]
        ui.canvas.event_generate("<MouseWheel>", delta=-120)
        self.assertGreater(ui.canvas.xview()[0], before)
        self.assertFalse(ui.auto_follow.get())
        before = ui.canvas.yview()[0]
        ui.canvas.event_generate("<Shift-MouseWheel>", delta=-120)
        self.assertGreater(ui.canvas.yview()[0], before)

    def test_engraving_preserves_beams_chords_ties_and_rests(self):
        tree = ET.parse(self.path)
        measure = tree.getroot().find("part/measure")
        measure.find("attributes/divisions").text = "2"
        for note in measure.findall("note"):
            measure.remove(note)
        snippets = [
            '<note><pitch><step>C</step><octave>4</octave></pitch><duration>1</duration><type>eighth</type><beam number="1">begin</beam></note>',
            '<note><chord/><pitch><step>E</step><octave>4</octave></pitch><duration>1</duration><type>eighth</type></note>',
            '<note><pitch><step>D</step><octave>4</octave></pitch><duration>1</duration><type>eighth</type><beam number="1">end</beam></note>',
            '<note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><tie type="start"/><type>quarter</type><notations><tied type="start"/></notations></note>',
            '<note><pitch><step>G</step><octave>4</octave></pitch><duration>2</duration><tie type="stop"/><type>quarter</type><notations><tied type="stop"/></notations></note>',
            '<note><rest/><duration>2</duration><type>quarter</type></note>',
        ]
        for snippet in snippets:
            measure.append(ET.fromstring(snippet))
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "notation.musicxml"
            tree.write(path, encoding="utf-8", xml_declaration=True)
            sheet = load_sheet(path)
        self.assertEqual(sheet["note_count"], 5)
        root = ET.fromstring(sheet["pages"][0]["svg"])
        classes = {c for element in root.iter() for c in element.get("class", "").split()}
        for expected in ("beam", "chord", "tie", "rest", "clef", "note"):
            self.assertIn(expected, classes)

    def test_compressed_musicxml(self):
        import zipfile
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.mxl"
            with zipfile.ZipFile(path, "w") as archive:
                archive.writestr("META-INF/container.xml", '<container><rootfiles><rootfile full-path="score.xml"/></rootfiles></container>')
                archive.writestr("score.xml", self.path.read_bytes())
            self.assertEqual(load_sheet(path)["note_count"], 4)

    def test_unicode_path_and_utf16_musicxml(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "\u6a02\u8b5c \u7df4\u7fd2.xml"
            text = self.path.read_text(encoding="utf-8").replace('encoding="UTF-8"', 'encoding="UTF-16"')
            path.write_bytes(text.encode("utf-16"))
            self.assertEqual(load_sheet(path)["note_count"], 4)

    def test_non_musicxml_is_rejected_with_explanation(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "document.xml"
            path.write_text("<document><title>Not a score</title></document>")
            with self.assertRaisesRegex(ValueError, "not a MusicXML score"):
                load_sheet(path)

    def test_clean_pages_have_one_centered_title_and_no_renderer_footer(self):
        tree = ET.parse(self.path)
        work = ET.Element("work")
        ET.SubElement(work, "work-title").text = "Evening Song"
        tree.getroot().insert(0, work)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "different-filename.xml"
            tree.write(path, encoding="utf-8", xml_declaration=True)
            sheet = load_sheet(path)
        self.assertEqual(sheet["title"], "Evening Song")
        svg = ET.fromstring(sheet["pages"][0]["svg"])
        classes = {c for element in svg.iter() for c in element.get("class", "").split()}
        self.assertFalse({"pgHead", "pgFoot", "label", "labelAbbr"} & classes)
        sheet["pages"] = sheet["pages"] * 2
        app = MusicApp(self.root)
        draw_sheet(app.canvas, sheet)
        titles = app.canvas.find_withtag("score_title")
        self.assertEqual(len(titles), 1)
        self.assertEqual(app.canvas.itemcget(titles[0], "text"), "Evening Song")
        self.assertEqual(app.canvas.coords(titles[0])[0], 550)
        self.assertFalse(app.canvas.find_withtag("document_title"))

    def test_vertical_sidebar_and_centered_score_follow_window_size(self):
        import time
        app = MusicApp(self.root)
        app.enter_editor()
        app.sheet = self.sheet
        app.score_name.set("Nocturne in E flat major, Op. 9 No. 2 - " * 4 + ".mxl")
        for width in (960, 1280):
            previous_width = app.render_width
            self.root.geometry(f"{width}x700")
            deadline = time.monotonic() + 2
            while time.monotonic() < deadline:
                self.root.update()
                if (app.render_width != previous_width and app.resize_pending is None
                        and app.pending_raster is None
                        and app.canvas.find_withtag("score_page")):
                    break
                time.sleep(.01)
            page = app.canvas.find_withtag("score_page")[0]
            left = app.canvas.coords(page)[0]
            page_width = app.canvas._score_images[0].width()
            self.assertAlmostEqual(left + page_width / 2, app.canvas.winfo_width() / 2, delta=1)
            self.assertLessEqual(page_width, app.canvas.winfo_width())
            self.assertEqual(app.document_sidebar.pack_info()["side"], "right")
            self.assertGreater(app.document_sidebar.winfo_height(), app.document_sidebar.winfo_width())
            self.assertEqual(app.canvas.xview(), (0., 1.))

    def test_midi_notation_conversion(self):
        import mido
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "score.mid"
            midi = mido.MidiFile()
            track = mido.MidiTrack()
            midi.tracks.append(track)
            for pitch in (60, 62, 64, 67):
                track.append(mido.Message("note_on", note=pitch, velocity=80, time=0))
                track.append(mido.Message("note_off", note=pitch, time=480))
            midi.save(path)
            self.assertEqual(load_sheet(path)["note_count"], 4)

    def test_real_sheet_worker(self):
        from matching_engine import Job
        from test_matching import wait_for
        job = Job("sheet", path=str(self.path))
        try:
            events = wait_for(job)
            self.assertTrue([value for kind, value in events if kind == "progress"])
            self.assertEqual(events[-1][0], "sheet", events)
            self.assertEqual(events[-1][1]["note_count"], 4)
        finally:
            job.close()

    def test_import_fills_template_and_new_sheet_cancels_pending_load(self):
        class FakeJob:
            def __init__(self, kind, **options):
                self.events = []
                self.terminal = False
                self.closed = False

            def poll(self):
                self.terminal = bool(self.events)
                return self.events

            def close(self):
                self.closed = True

        with patch("test.Job", FakeJob):
            app = MusicApp(self.root)
            app.load_score(self.path)
            app.sheet_job.events = [("sheet", self.sheet)]
            self.root.after_cancel(app.sheet_poll)
            app.poll_sheet()
            self.assertEqual(len(app.canvas.find_withtag("score_page")), 1)
            self.assertEqual(app.score_file, str(self.path.resolve()))
            app.load_score(self.path)
            pending = app.sheet_job
            app.new_sheet()
            self.assertTrue(pending.closed)
            self.assertIsNone(app.score_file)
            self.assertFalse(app.canvas.find_withtag("score_page"))


if __name__ == "__main__":
    unittest.main()
