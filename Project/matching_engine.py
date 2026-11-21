"""Isolated score following jobs; no Tk or device imports at startup."""
import math
import multiprocessing as mp
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Thread
import time

SCORE_SUFFIXES = {".musicxml", ".xml", ".mxl", ".mid", ".midi"}
PERFORMANCE_SUFFIXES = {
    "audio": {".wav", ".flac", ".ogg", ".mp3"},
    "midi": {".mid", ".midi"},
}


def validate_match(score, input_type, performance=None):
    if input_type not in PERFORMANCE_SUFFIXES:
        raise ValueError("Choose Audio or MIDI input.")
    if not score or not Path(score).is_file():
        raise ValueError("Open an existing score first.")
    if Path(score).suffix.lower() not in SCORE_SUFFIXES:
        raise ValueError("Choose a MusicXML or MIDI score.")
    if performance:
        if not Path(performance).is_file():
            raise ValueError("The performance file no longer exists.")
        if Path(performance).suffix.lower() not in PERFORMANCE_SUFFIXES[input_type]:
            raise ValueError(f"Choose a supported {input_type.upper()} performance file.")


def load_score_part(path):
    import partitura
    from partitura.score import merge_parts

    if Path(path).suffix.lower() in {".musicxml", ".xml", ".mxl"}:
        score = partitura.load_musicxml(str(path), ignore_invisible_objects=True, force_note_ids="keep")
    else:
        score = partitura.load_score(str(path))
    return merge_parts(score.parts)


def load_notes(path):
    notes = load_score_part(path).note_array()
    result = sorted((float(n["onset_beat"]), float(n["duration_beat"]), int(n["pitch"])) for n in notes)
    if not result:
        raise ValueError("This score contains no pitched notes to match.")
    return result


def check_midi_notes(connection, score_file, performance_file=None, device_name_or_index=None):
    from matchmaker.features.midi import PitchProcessor
    from matchmaker.io.midi import MidiStream
    stream = MidiStream(processor=PitchProcessor(return_pitch_list=True, piano_range=False),
                        file_path=performance_file, port=device_name_or_index)
    check_score_notes(connection, score_file, stream, "MIDI", performance_file)


class AudioPitchProcessor:
    """Detect stable single-note attacks from a rolling microphone window."""

    n_fft = 4096

    def __init__(self, sample_rate):
        self.sample_rate = sample_rate
        self.previous = self.held = None

    def __call__(self, frame):
        samples, timestamp = frame
        pitch = self.detect_pitch(samples)
        if pitch != self.previous:
            self.previous = pitch
            return None
        if pitch == self.held:
            return None
        self.held = pitch
        return None if pitch is None else ([pitch], timestamp)

    def detect_pitch(self, samples):
        import numpy as np

        signal = samples - np.mean(samples)
        if np.mean(signal * signal) < .002 ** 2:
            return None
        spectrum = np.fft.rfft(signal, n=2 * len(signal))
        correlation = np.fft.irfft(abs(spectrum) ** 2)[:len(signal)]
        lo = max(2, int(self.sample_rate / 4350))
        hi = min(len(signal) - 2, round(self.sample_rate / 26))
        energy = np.r_[0, np.cumsum(signal * signal, dtype=float)]
        lags = np.arange(lo - 1, hi + 2)
        normalizer = np.sqrt(energy[-1 - lags] * (energy[-1] - energy[lags]))
        strength = correlation[lags] / np.maximum(normalizer, 1e-12)
        peaks = np.flatnonzero((strength[1:-1] > strength[:-2]) &
                               (strength[1:-1] >= strength[2:])) + 1
        if len(peaks) == 0:
            return None
        reliable = peaks[strength[peaks] >= max(.8, .92 * strength[peaks].max())]
        if len(reliable) == 0:
            return None
        peak = reliable[0]
        left, center, right = strength[peak - 1:peak + 2]
        period = lags[peak] + .5 * (left - right) / (left - 2 * center + right)
        pitch = round(69 + 12 * math.log2(self.sample_rate / (440 * period)))
        return pitch if 21 <= pitch <= 108 else None


def check_audio_notes(connection, score_file, device_name_or_index=None):
    from matchmaker.io.audio import AudioStream

    sample_rate = 44100
    stream = AudioStream(processor=AudioPitchProcessor(sample_rate), sample_rate=sample_rate,
                         hop_length=1024, device_name_or_index=device_name_or_index)
    check_score_notes(connection, score_file, stream, "audio")


def check_score_notes(connection, score_file, stream, input_label, performance_file=None):
    from matchmaker.io.stream import STREAM_END

    part = load_score_part(score_file)
    chords = {}
    for note in part.note_array():
        chords.setdefault(float(note["onset_beat"]), set()).add(int(note["pitch"]))
    if not chords:
        raise ValueError("This score contains no pitched notes to match.")
    onsets = sorted(chords)
    beat_to_time, quarter_map = part.inv_beat_map, part.quarter_map
    origin = quarter_map(part.first_point.t)
    prompt = ("Play one note at a time for audio tracking." if input_label == "audio"
              else "Listening for MIDI input.")
    connection.send(("status", "Matching file..." if performance_file else prompt))

    def point_at(beat):
        connection.send(("quarter", float(quarter_map(beat_to_time(beat)) - origin)))
        connection.send(("beat", beat))

    index, heard = 0, set()
    playback_start = last_beat = None
    with stream:
        if not performance_file:
            point_at(onsets[0])
        while index < len(onsets):
            try:
                event = stream.queue.get(timeout=1)
            except Empty:
                if not stream.is_alive():
                    raise ValueError(f"The {input_label} input stopped unexpectedly.")
                continue
            if event is STREAM_END:
                break
            if event is None:
                continue
            pitches, performance_time = event
            if performance_file:
                now = time.monotonic()
                if playback_start is None:
                    playback_start = now - performance_time
                time.sleep(max(0, playback_start + performance_time - now))
            last_beat = onsets[index]
            played = {int(pitch) for pitch in pitches}
            if not played:
                continue
            expected = chords[last_beat]
            wrong = bool(played - expected)
            connection.send(("wrong_note", wrong))
            if performance_file:
                point_at(last_beat)
            else:
                connection.send(("status", "Wrong note. Try the highlighted notes." if wrong else prompt))
            if not wrong:
                heard.update(played)
                if heard == expected:
                    index += 1
                    heard.clear()
                    if not performance_file and index < len(onsets):
                        point_at(onsets[index])
    connection.send(("complete", last_beat if index == len(onsets) else None))


def list_devices(input_type):
    if input_type == "midi":
        import mido
        return [(name, name) for name in mido.get_input_names()]
    from matchmaker.utils.audio import get_audio_devices
    return [(f"{d.device_index}: {d.name}", d.device_index)
            for d in get_audio_devices() if d.input_channels > 0]


def error_message(error):
    if isinstance(error, ModuleNotFoundError):
        return f"Missing dependency: {error.name}. Install Project/requirements.txt in this Python environment."
    message = str(error)
    if "fluidsynth" in message.lower() or "soundfont" in message.lower():
        return f"Audio matching needs FluidSynth and a usable SoundFont. {message}"
    return message or type(error).__name__


def run_job(connection, kind, options, cancelled=None):
    """Child owns the stream, so Stop also releases idle device listeners."""
    try:
        if kind in {"sheet", "scan"}:
            from sheet_music import load_sheet

            def progress(value):
                connection.send(("progress", value))

            path = options["path"]
            if kind == "scan":
                from score_recognition import recognize_score

                source, path = path, options["target"]
                recognize_score(source, path, progress, cancelled)
                if cancelled.is_set():
                    return
            connection.send(("sheet", load_sheet(path, include_svg=False, progress=progress)))
        elif kind == "score":
            connection.send(("score", load_notes(options["path"])))
        elif kind == "devices":
            connection.send(("devices", list_devices(options["input_type"])))
        else:
            validate_match(options["score_file"], options["input_type"], options.get("performance_file"))
            connection.send(("status", "Preparing reference and input stream..."))
            score_pointer = options.pop("score_pointer", False)
            if score_pointer and options["input_type"] == "midi":
                midi_options = {key: value for key, value in options.items() if key != "input_type"}
                check_midi_notes(connection, **midi_options)
                return
            if score_pointer and options["input_type"] == "audio" and not options.get("performance_file"):
                check_audio_notes(connection, options["score_file"], options.get("device_name_or_index"))
                return
            from matchmaker import Matchmaker
            tracker = Matchmaker(**options, unfold_score=False)
            pace_file = score_pointer and bool(options.get("performance_file"))
            if score_pointer:
                quarter_map = tracker.score_part.quarter_map
                beat_to_time = tracker.score_part.inv_beat_map
                origin = quarter_map(tracker.score_part.first_point.t)
            connection.send(("status", "Matching file..." if options.get("performance_file") else "Listening for input..."))
            last_send = 0.0
            last_beat = None
            playback_start = None
            for position in tracker.run(verbose=False):
                beat = float(position)
                if not math.isfinite(beat):
                    continue
                last_beat = beat
                now = time.monotonic()
                if pace_file:
                    performance_time = tracker.score_follower.current_perf_time
                    if playback_start is None:
                        playback_start = now - performance_time
                    delay = playback_start + performance_time - now
                    if delay > 0:
                        time.sleep(delay)
                        now = time.monotonic()
                if now - last_send >= 1 / 30:
                    if score_pointer:
                        connection.send(("quarter", float(quarter_map(beat_to_time(beat)) - origin)))
                    connection.send(("beat", beat))
                    last_send = now
            if last_beat is not None:
                if score_pointer:
                    connection.send(("quarter", float(quarter_map(beat_to_time(last_beat)) - origin)))
                connection.send(("beat", last_beat))
            connection.send(("complete", last_beat))
    except Exception as error:
        if cancelled is None or not cancelled.is_set():
            connection.send(("error", error_message(error)))
    finally:
        connection.close()


class MidiDeviceScan:
    """List MIDI inputs without starting a Windows process on the UI thread."""
    def __init__(self):
        self.results = SimpleQueue()
        self.terminal = False
        Thread(target=self.scan, daemon=True).start()

    def scan(self):
        try:
            self.results.put(("devices", list_devices("midi")))
        except Exception as error:
            self.results.put(("error", error_message(error)))

    def poll(self):
        try:
            event = self.results.get_nowait()
        except Empty:
            return []
        self.terminal = True
        return [event]

    def close(self):
        # A superseded scan has a private queue, so its late result is ignored.
        self.terminal = True


class Job:
    """A fresh pipe per run avoids stale updates after restart."""
    def __init__(self, kind, **options):
        context = mp.get_context("spawn")
        self.connection, sender = context.Pipe(duplex=False)
        self.cancelled = context.Event() if kind == "scan" else None
        self.process = context.Process(target=run_job, args=(sender, kind, options, self.cancelled), daemon=True)
        try:
            self.process.start()
        except Exception:
            self.connection.close()
            raise
        finally:
            sender.close()
        self.terminal = False

    def poll(self):
        events = []
        try:
            for _ in range(200):
                if not self.connection.poll():
                    break
                event = self.connection.recv()
                events.append(event)
                if event[0] in {"sheet", "score", "devices", "complete", "error"}:
                    self.terminal = True
        except (EOFError, OSError):
            pass
        if not self.process.is_alive() and not self.terminal:
            # The child can send its final message between the last poll and
            # is_alive(). Drain again before reporting an unexpected exit.
            try:
                while self.connection.poll():
                    event = self.connection.recv()
                    events.append(event)
                    if event[0] in {"sheet", "score", "devices", "complete", "error"}:
                        self.terminal = True
            except (EOFError, OSError):
                pass
            if not self.terminal:
                self.terminal = True
                events.append(("error", f"Worker exited unexpectedly (code {self.process.exitcode})."))
        return events

    def close(self):
        if self.cancelled is not None and self.process.is_alive():
            self.cancelled.set()
            self.process.join(timeout=0.2)
        if self.process.is_alive():
            self.process.terminate()
        self.process.join(timeout=0.2)
        if self.process.is_alive():
            self.process.kill()
            self.process.join(timeout=0.2)
        self.connection.close()
        if not self.process.is_alive():
            self.process.close()
