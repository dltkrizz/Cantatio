"""Run with .venv312/Scripts/python.exe -m unittest test_matching -v."""
from pathlib import Path
from queue import Queue
import tempfile
import time
import unittest
from unittest.mock import MagicMock, Mock, patch

from matching_engine import AudioPitchProcessor, Job, check_audio_notes, list_devices, load_notes, validate_match

FOLDER = Path(__file__).resolve().parent


def wait_for(job, timeout=90):
    events = []
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        events.extend(job.poll())
        if job.terminal:
            return events
        time.sleep(0.03)
    raise AssertionError("Worker did not finish in time")


class MatchingTests(unittest.TestCase):
    def test_live_audio_checks_pitches_and_advances_after_correct_notes(self):
        import numpy as np
        from matchmaker.io.stream import STREAM_END

        path = FOLDER / "score.musicxml"
        score = load_notes(path)
        processor = AudioPitchProcessor(44100)
        samples = np.arange(processor.n_fft) / processor.sample_rate
        stream = MagicMock()
        stream.queue = Queue()
        for pitch in [score[0][2] + 1, *(note[2] for note in score)]:
            phase = 2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * samples
            sound = .2 * np.sin(phase) + .1 * np.sin(phase * 2)
            for frame in (sound, sound, sound, np.zeros_like(sound), np.zeros_like(sound)):
                stream.queue.put(processor((frame, 0)))
        stream.queue.put(STREAM_END)
        connection = Mock()
        with patch("matchmaker.io.audio.AudioStream", return_value=stream):
            check_audio_notes(connection, path)
        events = [call.args[0] for call in connection.send.call_args_list]
        self.assertEqual([value for kind, value in events if kind == "wrong_note"],
                         [True, *([False] * len(score))])
        self.assertEqual([value for kind, value in events if kind == "beat"],
                         sorted({onset for onset, _, _ in score}))
        self.assertEqual(events[-1], ("complete", score[-1][0]))

    def test_real_audio_file_or_dependency_message(self):
        import numpy as np
        import wave
        notes = load_notes(FOLDER / "score.musicxml")
        rate = 22050
        length = max(onset + duration for onset, duration, _ in notes) * 0.6 + 0.5
        samples = np.zeros(int(length * rate))
        for onset, duration, pitch in notes:
            start = round(onset * 0.6 * rate)
            count = round(duration * 0.6 * rate)
            t = np.arange(count) / rate
            envelope = np.minimum(1, t * 100) * np.minimum(1, (count / rate - t) * 40)
            samples[start:start + count] += 0.25 * np.sin(2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t) * envelope
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "performance.wav"
            with wave.open(str(path), "wb") as output:
                output.setparams((1, 2, rate, 0, "NONE", "not compressed"))
                output.writeframes((samples * 32767).astype("<i2").tobytes())
            job = Job("match", score_file=str(FOLDER / "score.musicxml"), input_type="audio", performance_file=str(path))
            try:
                events = wait_for(job, timeout=120)
                errors = [value for kind, value in events if kind == "error"]
                if errors and "Audio matching needs FluidSynth" in errors[-1]:
                    self.skipTest(errors[-1])
                self.assertFalse(errors, errors)
                self.assertEqual(events[-1][0], "complete", events)
                self.assertTrue([value for kind, value in events if kind == "beat"], events)
            finally:
                job.close()

    def test_invalid_files_and_input(self):
        score = FOLDER / "score.musicxml"
        validate_match(score, "midi")
        for args in [(None, "audio"), (score, "other"), (score, "audio", score)]:
            with self.assertRaises(ValueError):
                validate_match(*args)

    def test_midi_devices_keep_real_names(self):
        with patch("mido.get_input_names", return_value=["Keyboard 1", "USB MIDI"]):
            self.assertEqual(list_devices("midi"), [("Keyboard 1", "Keyboard 1"), ("USB MIDI", "USB MIDI")])

    def test_audio_devices_filter_outputs_and_use_indices(self):
        from types import SimpleNamespace
        devices = [SimpleNamespace(device_index=2, name="Mic", input_channels=1),
                   SimpleNamespace(device_index=5, name="Speaker", input_channels=0)]
        with patch("matchmaker.utils.audio.get_audio_devices", return_value=devices):
            self.assertEqual(list_devices("audio"), [("2: Mic", 2)])

    def test_score_worker_and_invalid_score(self):
        for path, expected in [(FOLDER / "score.musicxml", "score"), (FOLDER / "missing.musicxml", "error")]:
            job = Job("score", path=str(path))
            try:
                events = wait_for(job)
                self.assertEqual(events[-1][0], expected, events)
                if expected == "score":
                    self.assertTrue(events[-1][1])
            finally:
                job.close()

    def test_real_midi_matching_and_restart(self):
        import mido
        notes = load_notes(FOLDER / "score.musicxml")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "performance.mid"
            midi = mido.MidiFile(ticks_per_beat=480)
            track = mido.MidiTrack()
            midi.tracks.append(track)
            messages = [
                (0, mido.Message("note_on", note=61, velocity=80)),
                (60, mido.Message("note_off", note=61)),
            ]
            offset = min(0, notes[0][0])
            for onset, duration, pitch in notes:
                messages.append((120 + round((onset - offset) * 480), mido.Message("note_on", note=pitch, velocity=80)))
                messages.append((120 + round((onset + max(0.1, duration) - offset) * 480), mido.Message("note_off", note=pitch)))
            previous = 0
            for tick, message in sorted(messages, key=lambda pair: pair[0]):
                track.append(message.copy(time=tick - previous))
                previous = tick
            midi.save(path)
            # Cancel a worker during preparation, then run a fresh session.
            job = Job("match", score_file=str(FOLDER / "score.musicxml"), input_type="midi", performance_file=str(path))
            job.close()
            job = Job("match", score_file=str(FOLDER / "score.musicxml"), input_type="midi",
                      performance_file=str(path), score_pointer=True)
            try:
                events = wait_for(job)
                self.assertFalse([e for e in events if e[0] == "error"], events)
                beats = [value for kind, value in events if kind == "beat"]
                self.assertTrue(beats, events)
                self.assertEqual(events[-1][0], "complete")
                self.assertGreaterEqual(max(beats), notes[-1][0])
                quarters = [value for kind, value in events if kind == "quarter"]
                self.assertEqual(len(quarters), len(beats))
                self.assertAlmostEqual(quarters[-1], notes[-1][0])
                self.assertGreater(len(set(quarters)), 2)
                checks = [value for kind, value in events if kind == "wrong_note"]
                self.assertEqual(checks, [True] + [False] * len(notes))
                self.assertEqual(quarters[:2], [0, 0])
            finally:
                job.close()


class WorkspaceTests(unittest.TestCase):
    def test_controls_cursor_stop_and_editor_entry(self):
        import tkinter as tk
        from matching_ui import MatchWorkspace
        from test import MusicApp

        class FakeJob:
            def __init__(self, kind, **options):
                self.kind, self.options = kind, options
                self.terminal = False
                self.events = []
                self.closed = False

            def poll(self):
                events, self.events = self.events, []
                self.terminal = any(kind in {"score", "devices", "error", "complete"} for kind, _ in events)
                return events

            def close(self):
                self.closed = True

        root = tk.Tk()
        root.withdraw()
        try:
            with patch("matching_ui.Job", FakeJob):
                ui = MatchWorkspace(root)
                ui.pack()
                self.assertEqual(str(ui.live_button["state"]), "disabled")
                ui.jobs["score"].events = [("score", [(0., 1., 60), (1., 1., 64)])]
                ui.after_cancel(ui.after_id)
                ui._poll()
                self.assertEqual(str(ui.live_button["state"]), "normal")
                ui.start_live()
                job = ui.jobs["match"]
                ui.start_live()
                self.assertIs(ui.jobs["match"], job)
                self.assertEqual(str(ui.open_button["state"]), "disabled")
                job.events = [("beat", 1.0)]
                ui.after_cancel(ui.after_id)
                ui._poll()
                self.assertEqual(len(ui.canvas.find_withtag("cursor")), 1)
                self.assertEqual(float(ui.progress["value"]), 50.)
                ui.stop()
                self.assertTrue(job.closed)
                self.assertEqual(str(ui.stop_button["state"]), "disabled")
                ui.start_live()
                ui.jobs["match"].events = [("error", "No MIDI input ports available")]
                ui.after_cancel(ui.after_id)
                ui._poll()
                self.assertIn("No MIDI", ui.status.get())
                self.assertEqual(str(ui.live_button["state"]), "normal")
                ui.destroy()
                app = MusicApp(root)
                app.open_match_workspace()
                self.assertNotIsInstance(app.match_window, tk.Toplevel)
                first = app.match_window
                app.open_match_workspace()
                self.assertIs(app.match_window, first)
                first.destroy()
        finally:
            root.destroy()


if __name__ == "__main__":
    unittest.main()
