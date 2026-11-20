from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

import mido

from matching_engine import load_notes
from piano import PianoPanel, recording_xml
from sheet_music import load_sheet


class PianoRecordingTests(unittest.TestCase):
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
