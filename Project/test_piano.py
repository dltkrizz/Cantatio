from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import sys
import unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET

import mido

from matching_engine import load_notes
from keyboard_midi import ComputerKeyboard
from piano import PianoPanel, recording_tick, recording_xml
from sheet_music import load_sheet


class PianoRecordingTests(unittest.TestCase):
    def test_overlapping_voices_share_only_the_actual_gap_on_each_staff(self):
        for held, short, last, other, staff in ((64, 60, 67, 48, "1"), (52, 48, 55, 60, "2")):
            with self.subTest(staff=staff):
                take = [(short, 0, .5), (held, .25, 1.5), (last, 1.75, 2), (other, 0, 2)]
                measure = ET.fromstring(recording_xml(take, 120)).find("part/measure")
                position = 0
                rests = []
                for event in measure:
                    duration = int(event.findtext("duration", "0"))
                    if event.tag == "backup":
                        position -= duration
                    elif event.tag in ("forward", "note") and event.find("chord") is None:
                        if event.find("rest") is not None:
                            rests.append((event.findtext("staff"), position, duration))
                        position += duration
                self.assertEqual(rests, [(staff, 12, 2)])
                self.assertEqual(position, 16)

    def test_cross_bar_sustain_covers_other_voices_without_rests(self):
        take = [(60, 0, 1), (64, 0, 4), (67, 2.5, 3)]
        measures = ET.fromstring(recording_xml(take, 120)).findall("part/measure")
        self.assertEqual(len(measures), 2)
        for measure in measures:
            rests = measure.findall("note[rest]")
            self.assertEqual(len(rests), 1)
            self.assertEqual(rests[0].findtext("staff"), "2")
            self.assertEqual(rests[0].find("rest").get("measure"), "yes")

    def test_grand_staff_keeps_simultaneous_hands_and_silent_bars_aligned(self):
        take = [(48, 0, .5), (55, 0, .5), (60, 0, .5), (64, 0, .5),
                (59, 1.75, 2.5), (72, 4.25, 4.5)]
        xml = recording_xml(take, 120)
        measures = ET.fromstring(xml).findall("part/measure")
        self.assertEqual(len(measures), 3)
        self.assertEqual(measures[0].findtext("attributes/staves"), "2")
        self.assertEqual([(c.get("number"), c.findtext("sign"), c.findtext("line"))
                          for c in measures[0].findall("attributes/clef")],
                         [("1", "G", "2"), ("2", "F", "4")])
        for m in measures:
            self.assertEqual(m.findtext("backup/duration"), "16")
            for staff in ("1", "2"):
                notes = m.findall(f"note[staff='{staff}']")
                self.assertEqual(sum(int(n.findtext("duration")) for n in notes if n.find("chord") is None), 16)
        self.assertEqual([n.findtext("staff") for n in measures[0].findall("note[chord]")], ["1", "2"])
        self.assertIsNotNone(measures[1].find("note[staff='1']/rest"))
        self.assertIsNotNone(measures[2].find("note[staff='2']/rest"))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "two-hands.musicxml"
            path.write_bytes(xml)
            notes = load_sheet(path)["practice"]["notes"]
            self.assertEqual(notes, [(0, 1, 48), (0, 1, 55), (0, 1, 60), (0, 1, 64),
                                     (3.5, 1.5, 59), (8.5, .5, 72)])

    def test_sixteenth_grid_rounds_both_endpoints_and_retains_short_taps(self):
        self.assertEqual([recording_tick(s, 120) for s in (.061, .0625, .187, .188)], [0, 1, 1, 2])
        xml = recording_xml([(59, .026, .028), (60, .024, .124), (64, .105, .276)], 300)
        root = ET.fromstring(xml)
        self.assertEqual(root.findtext("part/measure/attributes/divisions"), "4")
        self.assertTrue(all(int(n.findtext("duration")) >= 1 for n in root.iter("note")))
        with TemporaryDirectory() as directory:
            path = Path(directory) / "fast.musicxml"
            path.write_bytes(xml)
            self.assertEqual(load_sheet(path)["practice"]["notes"],
                             [(0, .5, 60), (.25, .25, 59), (.5, 1, 64)])

    @unittest.skipUnless(sys.platform == "win32", "Tk modifier flags on Windows")
    def test_num_lock_allows_notes_but_ctrl_and_alt_shortcuts_do_not(self):
        window = Mock()
        window.winfo_class.return_value = "Frame"
        send = Mock()
        keyboard = ComputerKeyboard(window, send, focus=False)
        event = SimpleNamespace(widget=window, keysym="a", keycode=65, state=0x0008)
        keyboard.press(event)
        keyboard.release(event)
        callback, key = window.winfo_toplevel.return_value.after_idle.call_args.args
        callback(key)
        for shortcut in (0x0004, 0x20000):
            event.state = 0x0008 | shortcut
            keyboard.press(event)
        self.assertEqual([(call.args[0].type, call.args[0].note) for call in send.call_args_list],
                         [("note_on", 60), ("note_off", 60)])
        keyboard.close()

    def test_midi_routes_all_pitches_and_zero_velocity_releases(self):
        panel = SimpleNamespace(press=Mock(), release=Mock(), auto_record=False)
        PianoPanel.handle_midi_message(panel, mido.Message("note_on", channel=2, note=37, velocity=90))
        PianoPanel.handle_midi_message(panel, mido.Message("note_on", channel=2, note=37, velocity=0))
        PianoPanel.handle_midi_message(panel, mido.Message("note_off", channel=5, note=96))
        panel.press.assert_called_once_with(("midi", 2, 37), 37)
        self.assertEqual([call.args[0] for call in panel.release.call_args_list],
                         [("midi", 2, 37), ("midi", 5, 96)])

    def test_recording_round_trips_chords_overlaps_and_barline_ties(self):
        take = [(60, 0, 0.5), (64, 0, 0.5), (67, 0.25, 0.75),
                (73, 1.75, 2.5), (72, 4.25, 4.5)]
        with TemporaryDirectory() as directory:
            path = Path(directory) / "Piano recording.musicxml"
            path.write_bytes(recording_xml(take, 120))
            self.assertEqual(load_notes(path), [(0, 1, 60), (0, 1, 64), (0.5, 1, 67),
                                                (3.5, 1.5, 73), (8.5, 0.5, 72)])
            sheet = load_sheet(path)
            self.assertTrue(sheet["pages"])
            self.assertEqual(sheet["tempos"][0], (0, 120))
