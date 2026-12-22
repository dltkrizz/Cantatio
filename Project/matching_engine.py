"""Isolated score following jobs; no Tk or device imports at startup."""
from bisect import bisect_left
from collections import OrderedDict
import math
import multiprocessing as mp
from pathlib import Path
from queue import Empty, SimpleQueue
from threading import Event, Lock, Thread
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


def onset_index_for_quarter(quarters, target_quarter):
    """Map a target quarter-note offset to the first chord index at or after it."""
    if not quarters or target_quarter is None or target_quarter <= 0:
        return 0
    index = bisect_left(quarters, float(target_quarter) - 1e-3)
    return min(max(0, index), len(quarters) - 1)


def drain_seek(control_events):
    """Return the latest queued seek quarter, or None if no seek is pending."""
    if control_events is None:
        return None
    latest = None
    while True:
        try:
            kind, value = control_events.get_nowait()
        except Empty:
            break
        if kind == "seek":
            latest = value
    return latest


def listen_with_piano(port, enabled, connection, match_pitch, on_poll=None):
    """Use one MIDI port for monitoring and alignment. Check mute even while keys are held."""
    from piano import PianoSound

    sound = PianoSound()
    result = None
    try:
        while not port.closed:
            if on_poll is not None and on_poll():
                result = None
            if not enabled.is_set() and sound.stream is not None:
                sound.close()
            for msg in port.iter_pending():
                if msg.type not in ("note_on", "note_off"):
                    continue
                attack = msg.type == "note_on" and msg.velocity > 0
                if enabled.is_set():
                    if attack and result is None:
                        try:
                            sound.press(msg.note)
                        except (ImportError, OSError, ValueError) as error:
                            enabled.clear()
                            sound.close()
                            connection.send(("sound_error", str(error)))
                    elif not attack:
                        sound.release(msg.note)
                if attack and result is None:
                    result = match_pitch(msg.note)
            # Let the final chord ring and respond to key releases before the
            # worker exits. A held key also ends with the synth sample's decay.
            if result is not None and not sound.is_playing():
                break
            time.sleep(.004)
        return result
    finally:
        sound.close()


class KeyboardMidiPort:
    closed = False

    def __init__(self, events):
        self.events = events

    def iter_pending(self):
        while True:
            try:
                yield self.events.get_nowait()
            except Empty:
                return


def check_midi_notes(connection, score_file, performance_file=None, device_name_or_index=None,
                     score_pointer=True, play_sound=None, keyboard_events=None,
                     start_quarter=None, control_events=None):
    import mido
    from midi_follow import MidiFollower, pitch_name

    part = load_score_part(score_file)
    chords = {}
    for note in part.note_array():
        chords.setdefault(float(note["onset_beat"]), set()).add(int(note["pitch"]))
    beats = sorted(chords)
    follower = MidiFollower(chords[b] for b in beats)
    beat_to_time, quarter_map = part.inv_beat_map, part.quarter_map
    origin = quarter_map(part.first_point.t)
    quarters = [float(quarter_map(beat_to_time(b)) - origin) for b in beats]
    positions = quarters if score_pointer else beats
    prompt = ""

    def display_marks(marks):
        return [(positions[i], pitch, kind) for i, pitch, kind in sorted(marks)]

    def seek_to(target_quarter):
        idx = onset_index_for_quarter(quarters, target_quarter)
        follower.seek(idx)
        connection.send(("clear_marks", None))
        connection.send(("wrong_note", False))
        connection.send(("chord_done", False))
        connection.send(("quarter", quarters[idx]))
        connection.send(("beat", beats[idx]))
        if prompt:
            connection.send(("status", prompt))

    def poll_control():
        target = drain_seek(control_events)
        if target is not None:
            seek_to(target)
            return True
        return False

    def match_pitch(pitch):
        step, added, removed, finished = follower.press(pitch)
        if added or removed:
            connection.send(("note_marks", (display_marks(added), display_marks(removed))))
        connection.send(("wrong_note", step.wrong))
        connection.send(("chord_done", follower.next_index > step.onset))
        connection.send(("quarter", quarters[step.onset]))
        connection.send(("beat", beats[step.onset]))
        connection.send(("status", f"Unexpected {pitch_name(pitch)}." if step.wrong else prompt))
        return beats[step.onset] if finished else None

    def follow(messages):
        for msg in messages:
            poll_control()
            if msg.type == "note_on" and msg.velocity > 0:
                result = match_pitch(msg.note)
                if result is not None:
                    return result
        return None

    if performance_file:
        # play() paces the display. The follower receives only ordered key presses.
        prompt = "Matching MIDI file..."
        connection.send(("status", prompt))
        result = follow(mido.MidiFile(performance_file).play())
    elif keyboard_events is not None:
        prompt = "Listening to computer keyboard."
        connection.send(("status", prompt))
        if start_quarter is not None and start_quarter > 0:
            seek_to(start_quarter)
        result = listen_with_piano(
            KeyboardMidiPort(keyboard_events), play_sound, connection, match_pitch, on_poll=poll_control
        )
    else:
        ports = mido.get_input_names()
        if not ports:
            raise ValueError("No MIDI input ports found. Connect a keyboard and click Refresh.")
        with mido.open_input(device_name_or_index or ports[0]) as port:
            prompt = f"Listening to {port.name}."
            connection.send(("status", prompt))
            if start_quarter is not None and start_quarter > 0:
                seek_to(start_quarter)
            result = (listen_with_piano(port, play_sound, connection, match_pitch, on_poll=poll_control)
                      if play_sound is not None else follow(port))
    connection.send(("complete", result))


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


def check_audio_notes(connection, score_file, device_name_or_index=None,
                      start_quarter=None, control_events=None):
    from matchmaker.io.audio import AudioStream

    sample_rate = 44100
    stream = AudioStream(processor=AudioPitchProcessor(sample_rate), sample_rate=sample_rate,
                         hop_length=1024, device_name_or_index=device_name_or_index)
    check_score_notes(connection, score_file, stream, "audio",
                      start_quarter=start_quarter, control_events=control_events)


def check_score_notes(connection, score_file, stream, input_label, performance_file=None,
                      start_quarter=None, control_events=None):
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
    quarters = [float(quarter_map(beat_to_time(b)) - origin) for b in onsets]
    prompt = ("Play one note at a time for audio tracking." if input_label == "audio"
              else "Listening for MIDI input.")
    connection.send(("status", "Matching file..." if performance_file else prompt))

    def point_at(beat):
        connection.send(("quarter", float(quarter_map(beat_to_time(beat)) - origin)))
        connection.send(("beat", beat))

    index = onset_index_for_quarter(quarters, start_quarter) if not performance_file else 0
    heard = set()
    playback_start = last_beat = None
    with stream:
        if not performance_file:
            point_at(onsets[index])
        while index < len(onsets):
            target = drain_seek(control_events)
            if target is not None and not performance_file:
                index = onset_index_for_quarter(quarters, target)
                heard.clear()
                connection.send(("clear_marks", None))
                connection.send(("wrong_note", False))
                point_at(onsets[index])
                connection.send(("status", prompt))
                continue
            try:
                event = stream.queue.get(timeout=0.05 if control_events is not None else 1)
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
            if options["input_type"] == "midi":
                midi_options = {key: value for key, value in options.items() if key != "input_type"}
                check_midi_notes(connection, **midi_options, score_pointer=score_pointer)
                return
            if score_pointer and options["input_type"] == "audio" and not options.get("performance_file"):
                check_audio_notes(
                    connection,
                    options["score_file"],
                    options.get("device_name_or_index"),
                    start_quarter=options.get("start_quarter"),
                    control_events=options.get("control_events"),
                )
                return
            options.pop("start_quarter", None)
            options.pop("control_events", None)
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


_SHEET_CACHE: OrderedDict = OrderedDict()
_SCORE_NOTES_CACHE: OrderedDict = OrderedDict()
_CACHE_LOCK = Lock()


def _file_cache_key(path):
    resolved = Path(path).resolve()
    stat = resolved.stat()
    return str(resolved), stat.st_mtime_ns, stat.st_size


def load_notes_cached(path):
    try:
        key = _file_cache_key(path)
    except OSError:
        return load_notes(path)
    with _CACHE_LOCK:
        cached = _SCORE_NOTES_CACHE.get(key)
        if cached is not None:
            _SCORE_NOTES_CACHE.move_to_end(key)
            return list(cached)
    notes = load_notes(path)
    with _CACHE_LOCK:
        _SCORE_NOTES_CACHE[key] = list(notes)
        if len(_SCORE_NOTES_CACHE) > 24:
            _SCORE_NOTES_CACHE.popitem(last=False)
    return notes


def load_sheet_cached(path, progress=None):
    from sheet_music import load_sheet

    try:
        key = _file_cache_key(path)
    except OSError:
        return load_sheet(path, include_svg=False, progress=progress)
    with _CACHE_LOCK:
        cached = _SHEET_CACHE.get(key)
        if cached is not None:
            _SHEET_CACHE.move_to_end(key)
            if progress:
                total = max(1, len(cached.get("pages", ())))
                progress({"message": "Loaded from cache", "completed": total, "total": total})
            return cached
    sheet = load_sheet(path, include_svg=False, progress=progress)
    with _CACHE_LOCK:
        _SHEET_CACHE[key] = sheet
        if len(_SHEET_CACHE) > 10:
            _SHEET_CACHE.popitem(last=False)
    return sheet


class _QueueConnection:
    """In-process Pipe stand-in for zero-latency background thread workers."""
    def __init__(self, queue, cancelled):
        self._queue = queue
        self._cancelled = cancelled

    def send(self, event):
        if not self._cancelled.is_set():
            self._queue.put(event)

    def close(self):
        pass


class _StoppablePort:
    """Wrap a mido/keyboard port so thread workers exit promptly on close()."""
    def __init__(self, inner, cancelled):
        self._inner = inner
        self._cancelled = cancelled

    @property
    def closed(self):
        return self._cancelled.is_set() or getattr(self._inner, "closed", False)

    @property
    def name(self):
        return getattr(self._inner, "name", "")

    def iter_pending(self):
        if self.closed:
            return ()
        return self._inner.iter_pending()

    def __enter__(self):
        if hasattr(self._inner, "__enter__"):
            self._inner.__enter__()
        return self

    def __exit__(self, *args):
        if hasattr(self._inner, "__exit__"):
            return self._inner.__exit__(*args)
        return False


class Job:
    """Fast in-process threads for sheet/score/live-MIDI, subprocesses for scan/audio."""
    def __init__(self, kind, **options):
        self.terminal = False
        self._thread = None
        self._queue = None
        self._thread_cancel = None
        self.process = None
        self.connection = None
        self.cancelled = None
        self.sound_enabled = None
        self.keyboard_events = None
        self.control_events = None

        use_thread = (
            kind in {"sheet", "score"}
            or (kind == "match" and options.get("input_type") == "midi"
                and not options.get("performance_file"))
        )
        if use_thread:
            self._init_thread_job(kind, options)
            return

        context = mp.get_context("spawn")
        if "play_sound" in options:
            self.sound_enabled = context.Event()
            self.set_sound(options["play_sound"])
            options["play_sound"] = self.sound_enabled
        self.connection, sender = context.Pipe(duplex=False)
        self.cancelled = context.Event() if kind == "scan" else None
        if options.pop("computer_keyboard", False):
            self.keyboard_events = context.Queue()
            options["keyboard_events"] = self.keyboard_events
        if options.pop("live_seek", False):
            self.control_events = context.Queue()
            options["control_events"] = self.control_events
        self.process = context.Process(target=run_job, args=(sender, kind, options, self.cancelled), daemon=True)
        try:
            self.process.start()
        except Exception:
            self.connection.close()
            if self.keyboard_events is not None:
                self.keyboard_events.close()
            if self.control_events is not None:
                self.control_events.close()
            raise
        finally:
            sender.close()

    def _init_thread_job(self, kind, options):
        self._queue = SimpleQueue()
        self._thread_cancel = Event()
        if "play_sound" in options:
            self.sound_enabled = Event()
            self.set_sound(options["play_sound"])
            options["play_sound"] = self.sound_enabled
        if options.pop("computer_keyboard", False):
            self.keyboard_events = SimpleQueue()
            options["keyboard_events"] = self.keyboard_events
        if options.pop("live_seek", False):
            self.control_events = SimpleQueue()
            options["control_events"] = self.control_events
        conn = _QueueConnection(self._queue, self._thread_cancel)

        def target():
            try:
                if kind == "sheet":
                    def progress(value):
                        conn.send(("progress", value))
                    conn.send(("sheet", load_sheet_cached(options["path"], progress=progress)))
                elif kind == "score":
                    conn.send(("score", load_notes_cached(options["path"])))
                else:
                    validate_match(options["score_file"], options["input_type"], options.get("performance_file"))
                    score_pointer = options.pop("score_pointer", False)
                    midi_options = {k: v for k, v in options.items() if k != "input_type"}
                    self._run_live_midi(conn, score_pointer=score_pointer, **midi_options)
            except Exception as error:
                if not self._thread_cancel.is_set():
                    conn.send(("error", error_message(error)))

        self._thread = Thread(target=target, daemon=True)
        self._thread.start()

    def _run_live_midi(self, connection, score_file, device_name_or_index=None,
                       score_pointer=True, play_sound=None, keyboard_events=None,
                       start_quarter=None, control_events=None):
        import mido
        from midi_follow import MidiFollower, pitch_name

        # Reuse cached Verovio/Partitura notes when available; fallback to load_score_part.
        part = load_score_part(score_file)
        chords = {}
        for note in part.note_array():
            chords.setdefault(float(note["onset_beat"]), set()).add(int(note["pitch"]))
        if not chords:
            raise ValueError("This score contains no pitched notes to match.")
        beats = sorted(chords)
        follower = MidiFollower(chords[b] for b in beats)
        beat_to_time, quarter_map = part.inv_beat_map, part.quarter_map
        origin = quarter_map(part.first_point.t)
        quarters = [float(quarter_map(beat_to_time(b)) - origin) for b in beats]
        positions = quarters if score_pointer else beats
        prompt = ""

        def display_marks(marks):
            return [(positions[i], pitch, kind) for i, pitch, kind in sorted(marks)]

        def seek_to(target_quarter):
            idx = onset_index_for_quarter(quarters, target_quarter)
            follower.seek(idx)
            connection.send(("clear_marks", None))
            connection.send(("wrong_note", False))
            connection.send(("chord_done", False))
            connection.send(("quarter", quarters[idx]))
            connection.send(("beat", beats[idx]))
            if prompt:
                connection.send(("status", prompt))

        def poll_control():
            target = drain_seek(control_events)
            if target is not None:
                seek_to(target)
                return True
            return False

        def match_pitch(pitch):
            step, added, removed, finished = follower.press(pitch)
            if added or removed:
                connection.send(("note_marks", (display_marks(added), display_marks(removed))))
            connection.send(("wrong_note", step.wrong))
            connection.send(("chord_done", follower.next_index > step.onset))
            connection.send(("quarter", quarters[step.onset]))
            connection.send(("beat", beats[step.onset]))
            connection.send(("status", f"Unexpected {pitch_name(pitch)}." if step.wrong else prompt))
            return beats[step.onset] if finished else None

        if keyboard_events is not None:
            prompt = "Listening to computer keyboard."
            connection.send(("status", prompt))
            if start_quarter is not None and start_quarter > 0:
                seek_to(start_quarter)
            port = _StoppablePort(KeyboardMidiPort(keyboard_events), self._thread_cancel)
            result = listen_with_piano(port, play_sound, connection, match_pitch, on_poll=poll_control)
        else:
            ports = mido.get_input_names()
            if not ports:
                raise ValueError("No MIDI input ports found. Connect a keyboard and click Refresh.")
            with mido.open_input(device_name_or_index or ports[0]) as raw_port:
                prompt = f"Listening to {raw_port.name}."
                connection.send(("status", prompt))
                if start_quarter is not None and start_quarter > 0:
                    seek_to(start_quarter)
                port = _StoppablePort(raw_port, self._thread_cancel)
                result = listen_with_piano(
                    port, play_sound if play_sound is not None else Event(),
                    connection, match_pitch, on_poll=poll_control,
                )
        if not self._thread_cancel.is_set():
            connection.send(("complete", result))

    def set_sound(self, enabled):
        if self.sound_enabled is None:
            return
        if enabled:
            self.sound_enabled.set()
        else:
            self.sound_enabled.clear()

    def seek(self, quarter):
        if self.control_events is not None and not self.terminal:
            try:
                self.control_events.put_nowait(("seek", float(quarter)))
            except (OSError, ValueError):
                pass

    def poll(self):
        if self._queue is not None:
            events = []
            for _ in range(200):
                try:
                    event = self._queue.get_nowait()
                except Empty:
                    break
                events.append(event)
                if event[0] in {"sheet", "score", "devices", "complete", "error"}:
                    self.terminal = True
            return events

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
        if self._thread is not None:
            self._thread_cancel.set()
            self.terminal = True
            return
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
        if self.keyboard_events is not None:
            self.keyboard_events.cancel_join_thread()
            self.keyboard_events.close()
        if self.control_events is not None:
            self.control_events.cancel_join_thread()
            self.control_events.close()
        if not self.process.is_alive():
            self.process.close()
