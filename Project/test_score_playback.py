"""Falling notes regression tests using short, generated MusicXML measures."""
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import Mock
import xml.etree.ElementTree as ET

from cantatio_web import InstantMidiPractice, load_svg_sheet_from_xml
from rhythm_game import Performance, PracticeSound
from score_playback import build_playback
from sheet_music import load_sheet


FORWARD = '<barline location="left"><repeat direction="forward"/></barline>'
BACKWARD = '<barline location="right"><repeat direction="backward"/></barline>'


def score(*measures):
    body = "".join(f'<measure number="{i}">{m}</measure>' for i, m in enumerate(measures, 1))
    return ('<score-partwise version="4.0"><part-list><score-part id="P1">'
            '<part-name>Piano</part-name></score-part></part-list>'
            f'<part id="P1">{body}</part></score-partwise>')


def bar(beats, unit):
    rest = '<note><rest/><duration>1</duration><type>eighth</type></note>'
    return (f'<attributes><divisions>2</divisions><time><beats>{beats}</beats>'
            f'<beat-type>{unit}</beat-type></time></attributes>'
            '<note><pitch><step>C</step><octave>4</octave></pitch>'
            '<duration>2</duration><type>quarter</type></note>' + rest * (beats * 8 // unit - 2))


class PlaybackTests(unittest.TestCase):
    def test_meter_changes_endings_and_score_cursor_in_both_views(self):
        xml = score(
            FORWARD + bar(3, 4),
            '<barline location="left"><ending number="1" type="start"/></barline>' + bar(2, 4)
            + '<barline location="right"><ending number="1" type="stop"/>'
              '<repeat direction="backward"/></barline>',
            '<barline location="left"><ending number="2" type="start"/></barline>' + bar(6, 8)
            + '<barline location="right"><ending number="2" type="discontinue"/></barline>',
        )
        web = load_svg_sheet_from_xml(xml)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "meter.musicxml"
            path.write_text(xml, encoding="utf-8")
            raster = load_sheet(path)
        for sheet in (web, raster):
            practice = sheet["practice"]
            self.assertEqual(sheet["note_count"], 3)
            self.assertEqual(practice["written_end"], 8)
            self.assertEqual(practice["end"], 11)
            self.assertEqual([n[0] for n in practice["notes"]], [0, 3, 5, 8])
            self.assertEqual([m["qstamp"] for m in sheet["pages"][0]["measures"]], [0, 3, 5])
            game = Performance(practice["notes"], practice["end"], 60, bars=practice["bars"])
            self.assertEqual(game.count_in, 3)
            self.assertEqual([game.written_quarter(t) for t in (4, 5, 6.5, 8)], [4, 0, 1.5, 5])
            self.assertEqual([t for t, accent in game.clicks() if accent], [-3, 0, 3, 5, 8])
            self.assertEqual([t for t, _ in game.clicks()], [*range(-3, 9), 8.5, 9, 9.5, 10, 10.5])
            for time in (0, 3, 5, 8):
                game.press(60, time)
            self.assertEqual(game.counts["Perfect"], 4)
            sound = PracticeSound(.4)
            sound.start_performance(0, game)
            self.assertEqual(sound._clicks_in_buffer(5 * sound.rate - 40, 256, 1, 11),
                             [(5 * sound.rate, True)])
        follower = InstantMidiPractice(Mock(), web, None, True)
        self.assertEqual(follower.quarters, [0, 3, 5])

    def test_explicit_times_and_implicit_repeat_start(self):
        xml = score(bar(2, 4) + BACKWARD,
                    bar(3, 4) + BACKWARD.replace('direction="backward"', 'direction="backward" times="3"'))
        practice = load_svg_sheet_from_xml(xml)["practice"]
        self.assertEqual([n[0] for n in practice["notes"]], [0, 2, 4, 7, 10])
        self.assertEqual(practice["end"], 13)

    def test_nested_repeats_and_inherited_meter(self):
        root = ET.fromstring(score(FORWARD + bar(3, 4), FORWARD, BACKWARD, BACKWARD))
        data = build_playback(root, [0, 3, 6, 9], 12, [(0, 1, 60)])
        self.assertEqual([m["written"] for m in data["bars"]], [0, 3, 6, 3, 6, 9] * 2)
        self.assertTrue(all(m["beats"] == 3 for m in data["bars"]))

    def test_da_capo_al_fine_and_dal_segno_al_coda(self):
        for measures, expected in (
            (['', '<sound fine="yes"/>', '<sound dacapo="yes"/>'], [0, 1, 2, 0, 1]),
            (['', '<sound segno="S"/>', '<sound tocoda="C"/>', '<sound dalsegno="S"/>',
              '<sound coda="C"/>', ''], [0, 1, 2, 3, 1, 2, 4, 5]),
        ):
            root = ET.fromstring(score(*measures))
            count = len(measures)
            data = build_playback(root, list(range(count)), count, [(1, 1, 60)])
            self.assertEqual([m["written"] for m in data["bars"]], expected)

    def test_alternate_endings_can_span_multiple_measures_and_passes(self):
        root = ET.fromstring(score(
            FORWARD, '<barline location="left"><ending number="1,2" type="start"/></barline>',
            '<barline location="right"><ending number="1,2" type="stop"/>'
            '<repeat direction="backward" times="3"/></barline>',
            '<barline location="left"><ending number="3" type="start"/></barline>',
            '<barline location="right"><ending number="3" type="discontinue"/></barline>', '',
        ))
        data = build_playback(root, list(range(6)), 6, [(0, 1, 60)])
        self.assertEqual([m["written"] for m in data["bars"]], [0, 1, 2, 0, 1, 2, 0, 3, 4, 5])

    def test_pickup_and_manual_click_unit(self):
        xml = score(bar(3, 4), "").replace('number="1"', 'number="0" implicit="yes"')
        data = build_playback(ET.fromstring(xml), [0, 1], 4, [(0, 1, 60)])
        game = Performance(data["notes"], 4, 120, .5, bars=data["bars"])
        self.assertEqual(game.count_in, 6)
        self.assertEqual([t for t, accent in game.clicks() if accent], [-1.5, .5])
        self.assertIn((0, False), list(game.clicks()))

    def test_tied_duration_cut_at_jump_only(self):
        data = build_playback(ET.fromstring(score(FORWARD, BACKWARD, "")),
                              [0, 4, 8], 12, [(3, 6, 60)])
        self.assertEqual(data["notes"], [(3, 5, 60), (11, 6, 60)])
