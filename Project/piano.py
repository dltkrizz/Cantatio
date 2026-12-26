"""Playable keyboard, note recording, and MusicXML export."""
from collections import defaultdict
from math import floor
from queue import Empty, SimpleQueue
from threading import Lock, Thread
import time
import tkinter as tk
from tkinter import ttk
import xml.etree.ElementTree as ET

from ui_components import LocalizedChoices, TempoStepper, pack_status_label
from keyboard_midi import COMPUTER_KEYBOARD, KEYS, KEY_HINT, SHORTCUT_MASK, ComputerKeyboard
from midi_follow import pitch_name

TICKS_PER_QUARTER = 4  # One tick is a sixteenth note.
MEASURE = 4 * TICKS_PER_QUARTER
MIDDLE_C = 60
LENGTHS = ((16, "whole", False), (12, "half", True), (8, "half", False),
           (6, "quarter", True), (4, "quarter", False), (3, "eighth", True),
           (2, "eighth", False), (1, "16th", False))
PITCHES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


def recording_tick(seconds, bpm):
    """Snap to the nearest sixteenth, rounding a half-tick forward."""
    return max(0, floor(seconds * bpm * TICKS_PER_QUARTER / 60 + .5))


def _add_staff_rests(voices):
    """Write each silent span once, in the first active voice of its staff."""
    for staff in (1, 2):
        lanes = [key for key in voices if key[0] == staff]
        spans = sorted((offset, offset + length) for key in lanes
                       for offset, length, *_ in voices[key])
        primary = voices[min(lanes, default=(staff, 0))]
        covered = 0
        for start, end in spans + [(MEASURE, MEASURE)]:
            while covered < start:
                length, kind, dotted = next(item for item in LENGTHS if item[0] <= start - covered)
                primary.append((covered, length, kind, dotted, (), False, False))
                covered += length
            covered = max(covered, end)
        primary.sort()


def recording_xml(notes, bpm, title="Piano recording"):
    """Quantize (pitch, start, end) events to sixteenth notes and engrave in 4/4."""
    def add(parent, name, value=None, **attributes):
        element = ET.SubElement(parent, name, attributes)
        if value is not None:
            element.text = str(value)
        return element

    root = ET.Element("score-partwise", version="4.0")
    add(add(root, "work"), "work-title", title)
    add(add(add(root, "part-list"), "score-part", id="P1"), "part-name", "Piano")
    part = add(root, "part", id="P1")
    # Quantize both endpoints on the same grid before grouping chords.
    releases = {}
    for pitch, start, end in notes:
        onset = recording_tick(start, bpm)
        key = onset, pitch
        releases[key] = max(releases.get(key, onset + 1), recording_tick(end, bpm))
    chords = defaultdict(set)
    for (onset, pitch), release in releases.items():
        staff = 1 if pitch >= MIDDLE_C else 2
        chords[staff, onset, release].add(pitch)

    measures = defaultdict(lambda: defaultdict(list))
    staff_voices = {1: [], 2: []}
    for (staff, onset, release), pitches in sorted(chords.items()):
        voice_ends = staff_voices[staff]
        voice = next((i for i, end in enumerate(voice_ends) if end <= onset), len(voice_ends))
        if voice == len(voice_ends):
            voice_ends.append(release)
        else:
            voice_ends[voice] = release
        tick = onset
        while tick < release:
            available = min(release - tick, MEASURE - tick % MEASURE)
            length, kind, dotted = next(item for item in LENGTHS if item[0] <= available)
            measures[tick // MEASURE][staff, voice].append(
                (tick % MEASURE, length, kind, dotted, sorted(pitches), tick > onset, tick + length < release)
            )
            tick += length

    bass_offset = max(1, len(staff_voices[1]))
    for index in range(max(measures, default=0) + 1):
        measure = add(part, "measure", number=str(index + 1))
        if index == 0:
            attributes = add(measure, "attributes")
            add(attributes, "divisions", TICKS_PER_QUARTER)
            meter = add(attributes, "time")
            add(meter, "beats", 4)
            add(meter, "beat-type", 4)
            add(attributes, "staves", 2)
            for staff, sign, line in ((1, "G", 2), (2, "F", 4)):
                clef = add(attributes, "clef", number=str(staff))
                add(clef, "sign", sign)
                add(clef, "line", line)
            direction = add(measure, "direction")
            metronome = add(add(direction, "direction-type"), "metronome")
            add(metronome, "beat-unit", "quarter")
            add(metronome, "per-minute", bpm)
            add(direction, "staff", 1)
            add(direction, "sound", tempo=str(bpm))

        def advance(duration, voice, staff):
            # Another voice already accounts for this time on the staff.
            if duration:
                forward = add(measure, "forward")
                add(forward, "duration", duration)
                add(forward, "voice", voice)
                add(forward, "staff", staff)

        voices = measures[index]
        _add_staff_rests(voices)
        for line, ((staff, lane), events) in enumerate(sorted(voices.items())):
            voice = lane + 1 + (bass_offset if staff == 2 else 0)
            if line:
                add(add(measure, "backup"), "duration", MEASURE)
            position = 0
            for offset, length, kind, dotted, pitches, tie_in, tie_out in events:
                advance(offset - position, voice, staff)
                for chord_index, midi in enumerate(pitches or (None,)):
                    note = add(measure, "note")
                    if chord_index:
                        add(note, "chord")
                    if midi is None:
                        rest = add(note, "rest")
                        if length == MEASURE:
                            rest.set("measure", "yes")
                    else:
                        pitch = add(note, "pitch")
                        name = PITCHES[midi % 12]
                        add(pitch, "step", name[0])
                        if "#" in name:
                            add(pitch, "alter", 1)
                        add(pitch, "octave", midi // 12 - 1)
                    add(note, "duration", length)
                    ties = (["stop"] if tie_in else []) + (["start"] if tie_out else [])
                    for tie in ties:
                        add(note, "tie", type=tie)
                    add(note, "voice", voice)
                    add(note, "type", kind)
                    if dotted:
                        add(note, "dot")
                    add(note, "staff", staff)
                    if ties:
                        notations = add(note, "notations")
                        for tie in ties:
                            add(notations, "tied", type=tie)
                position = offset + length
            advance(MEASURE - position, voice, staff)
    ET.indent(root)
    return ET.tostring(root, encoding="utf-8", xml_declaration=True)


class PianoSound:
    """Mix short synthesized piano tones through the existing PyAudio dependency."""
    rate = 44100

    def __init__(self):
        self.audio = self.stream = None
        self.samples = {}
        self.voices = {}
        self.lock = Lock()

    def press(self, pitch):
        import numpy as np

        if pitch not in self.samples:
            t = np.arange(self.rate * 2, dtype=np.float32) / self.rate
            phase = 2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t
            tone = np.sin(phase) + 0.35 * np.sin(2 * phase) + 0.16 * np.sin(3 * phase)
            self.samples[pitch] = (0.28 * tone * np.minimum(t / 0.008, 1) * np.exp(-2.5 * t)).astype(np.float32)
        self.open_output()
        with self.lock:
            self.voices[pitch] = (0, None)

    def open_output(self):
        if self.stream is None:
            import pyaudio
            self.audio = pyaudio.PyAudio()
            try:
                self.stream = self.audio.open(format=pyaudio.paFloat32, channels=1, rate=self.rate,
                                              output=True, frames_per_buffer=256, stream_callback=self.mix)
            except Exception:
                self.audio.terminate()
                self.audio = None
                raise

    def release(self, pitch):
        with self.lock:
            if pitch in self.voices:
                cursor, _ = self.voices[pitch]
                self.voices[pitch] = (cursor, cursor)

    def mix(self, data, frames, time_info, status):
        import numpy as np
        import pyaudio

        output = np.zeros(frames, dtype=np.float32)
        fade = self.rate // 12
        with self.lock:
            for pitch, (cursor, released) in list(self.voices.items()):
                samples = self.samples[pitch]
                end = min(len(samples), cursor + frames)
                if released is not None:
                    end = min(end, released + fade)
                    output[:end - cursor] += samples[cursor:end] * (1 - (np.arange(cursor, end) - released) / fade)
                else:
                    output[:end - cursor] += samples[cursor:end]
                if end == cursor + frames and end < len(samples) and (released is None or end < released + fade):
                    self.voices[pitch] = (end, released)
                else:
                    del self.voices[pitch]
        return np.clip(output, -1, 1).tobytes(), pyaudio.paContinue

    def close(self):
        if self.stream is not None:
            self.stream.close()
            self.audio.terminate()
            self.stream = self.audio = None
        with self.lock:
            self.voices.clear()

    def is_playing(self):
        with self.lock:
            return bool(self.voices)


class KeyboardPreview:
    """Let the player try the selected keyboard before starting a session."""
    def __init__(self, owner, play_sound, show_note):
        self.owner = owner
        self.play_sound = play_sound
        self.show_note = show_note
        self.sound = PianoSound()
        self.keyboard = None

    def enable(self, active, *, focus=False):
        if active and self.owner.winfo_viewable():
            if self.keyboard is None:
                self.keyboard = ComputerKeyboard(self.owner, self.receive, focus=focus)
        else:
            self.close()

    def receive(self, message):
        if message.type == "note_off":
            self.sound.release(message.note)
            return
        self.show_note(f"Last key: {pitch_name(message.note)}")
        if self.play_sound.get():
            try:
                self.sound.press(message.note)
            except (ImportError, OSError, ValueError) as error:
                self.play_sound.set(False)
                self.sound.close()
                self.show_note(f"Last key: {pitch_name(message.note)} | Audio unavailable: {error}")

    def close(self):
        if self.keyboard is not None:
            self.keyboard.close()
            self.keyboard = None
            self.sound.close()


class PianoPanel(ttk.Frame):
    def __init__(self, parent, on_start, on_note, on_recorded, on_save, *, play_sound=None,
                 on_clean_slate=None):
        super().__init__(parent, padding=(10, 6))
        self.on_recorded, self.on_save = on_recorded, on_save
        self.on_clean_slate = on_clean_slate
        self.on_start, self.on_note = on_start, on_note
        from rhythm_game import PracticeSound
        self.metronome = tk.BooleanVar(self, False)
        self.metronome_volume = tk.DoubleVar(self, .45)
        self.sound = PracticeSound(self.metronome_volume.get())
        self.play_sound = play_sound if play_sound is not None else tk.BooleanVar(self, value=True)
        self.recording = False
        self.auto_record = False
        self.recording_xml = None
        self.bpm = tk.StringVar(value="100")
        self.message = tk.StringVar()
        self.held = {}
        self.release_jobs = {}
        self.starts = {}
        self.notes = []
        self.origin = None
        self.midi_port = None
        self.midi_preference = None
        self.midi_poll_job = None
        self.midi_scan_job = None
        self.midi_devices_scanned = False
        self.midi_device = tk.StringVar(value="Off")
        self.midi_status = tk.StringVar()
        controls = ttk.Frame(self)
        controls.pack(fill="x")
        tempo = TempoStepper(controls, self.bpm, self.adjust_tempo)
        tempo.pack(side="left", padx=(0, 10))
        self.tempo = tempo.entry
        self.tempo_controls = tempo.controls
        self.record_button = ttk.Button(controls, text="Record", command=self.toggle_recording,
                                        style="Compact.TButton")
        self.record_button.pack(side="left")
        save_row = ttk.Frame(self)
        save_row.pack(fill="x", pady=(6, 0))
        self.save_button = ttk.Button(save_row, text="Save MusicXML", command=self.save_take,
                                      style="Compact.Primary.TButton")
        self.save_button.pack(fill="x")
        midi = ttk.Frame(self)
        midi.pack(fill="x", pady=(4, 0))
        ttk.Label(midi, text="MIDI input").pack(side="left")
        ttk.Button(midi, text="Refresh", command=self.refresh_and_reset,
                   style="Compact.TButton").pack(side="right")
        self.midi_menu = LocalizedChoices(midi, self.midi_device, values=("Off", COMPUTER_KEYBOARD),
                                     state="readonly", width=14, style="Device.TCombobox")
        self.midi_menu.pack(side="left", fill="x", expand=True, padx=5)
        self.midi_menu.bind("<<ComboboxSelected>>", self.connect_midi, add=True)
        ttk.Checkbutton(self, text="Play piano sound", variable=self.play_sound,
                        command=self.update_sound).pack(anchor="w")
        mixer = ttk.Frame(self)
        mixer.pack(fill="x")
        ttk.Checkbutton(mixer, text="Enable metronome", variable=self.metronome,
                        command=self.update_metronome).pack(anchor="w")
        ttk.Label(mixer, text="Metronome volume").pack(anchor="w", pady=(4, 2))
        ttk.Scale(mixer, from_=0, to=1, variable=self.metronome_volume, length=105,
                  command=self.set_metronome_volume).pack(anchor="w", pady=(0, 4))
        self.bpm.trace_add("write", self.update_metronome)
        pack_status_label(self, self.midi_status, 320)
        pack_status_label(self, self.message, 395)
        self.key_window = self.winfo_toplevel()
        self.root_bindings = [(event, self.key_window.bind(event, callback, add=True))
                              for event, callback in (("<KeyPress>", self.key_press),
                                                      ("<KeyRelease>", self.key_release),
                                                      ("<FocusOut>", self.check_focus))]
        self.bind("<Unmap>", self.hide_keyboard, add=True)
        self.bind("<Destroy>", self.destroy_panel, add=True)

    def hide_keyboard(self, event):
        if event.widget is self and not self.recording:
            self.stop_metronome()
        if event.widget is self and self.midi_device.get() == COMPUTER_KEYBOARD:
            self.close_midi()

    def key_press(self, event):
        key = event.keysym.lower()
        if (self.midi_device.get() == COMPUTER_KEYBOARD or not self.winfo_ismapped()
                or key not in KEYS or event.state & SHORTCUT_MASK):
            return
        if event.widget.winfo_class() in {"Entry", "TEntry", "Spinbox", "TSpinbox", "Text", "TCombobox"}:
            return
        source = ("key", key)
        pending = self.release_jobs.pop(source, None)
        if pending:
            self.after_cancel(pending)
        self.press(source, KEYS[key])
        return "break"

    def key_release(self, event):
        source = ("key", event.keysym.lower())
        if source in self.held and source not in self.release_jobs:
            self.release_jobs[source] = self.after_idle(lambda: self.finish_key_release(source))
            return "break"

    def finish_key_release(self, source):
        self.release_jobs.pop(source, None)
        self.release(source)

    def check_focus(self, event):
        if event.widget is self.winfo_toplevel():
            for source in list(self.held):
                if source[0] != "midi":
                    self.release(source)

    def refresh_midi(self, *, auto_connect=False):
        self.cancel_midi_scan()
        result = SimpleQueue()

        def scan():
            try:
                import mido

                result.put((mido.get_input_names(), None))
            except (ImportError, OSError, RuntimeError) as error:
                result.put(((), error))

        Thread(target=scan, daemon=True).start()
        self.midi_scan_job = self.after(15, self.receive_midi_devices, result, auto_connect)

    def refresh_and_reset(self):
        self.auto_record = False
        self.stop_metronome()
        self.release_all()
        self.recording = False
        self.recording_xml = None
        self.notes.clear()
        self.origin = None
        for control in self.tempo_controls:
            control.configure(state="normal")
        self.record_button.configure(text="Record")
        self.message.set("Composition cleared. Select an input or start a new take.")
        if self.on_clean_slate is not None:
            self.on_clean_slate()
        self.refresh_midi()

    def cancel_midi_scan(self):
        if self.midi_scan_job is not None:
            self.after_cancel(self.midi_scan_job)
            self.midi_scan_job = None

    def receive_midi_devices(self, result, auto_connect):
        try:
            ports, error = result.get_nowait()
        except Empty:
            self.midi_scan_job = self.after(15, self.receive_midi_devices, result, auto_connect)
            return
        self.midi_scan_job = None
        self.midi_devices_scanned = True
        choices = ("Off", COMPUTER_KEYBOARD, *ports)
        self.midi_menu.set_choices(choices)
        if self.midi_device.get() not in choices:
            self.close_midi()
        if self.midi_device.get() == COMPUTER_KEYBOARD:
            self.midi_status.set(KEY_HINT)
        else:
            self.midi_status.set(f"MIDI unavailable: {error}" if error else
                                 "" if ports else "No hardware MIDI input found.")
        preferred = self.midi_preference if self.midi_preference in choices else None
        if auto_connect and preferred is None and len(ports) == 1:
            preferred = ports[0]
        if preferred is not None and self.midi_port is None:
            self.midi_device.set(preferred)
            self.connect_midi()

    def connect_midi(self, event=None):
        name = self.midi_device.get()
        self.close_midi()
        if name == "Off":
            self.midi_preference = None
            self.midi_status.set("")
            return
        try:
            if name == COMPUTER_KEYBOARD:
                self.release_all()
                self.midi_port = ComputerKeyboard(self, self.handle_keyboard_message)
            else:
                import mido
                self.midi_port = mido.open_input(name)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            self.midi_status.set(f"Could not open MIDI input: {error}")
            return
        self.midi_device.set(name)
        self.midi_preference = name
        self.auto_record = not self.recording
        self.midi_status.set(KEY_HINT if name == COMPUTER_KEYBOARD else "")
        if name != COMPUTER_KEYBOARD:
            self.midi_poll_job = self.after(10, self.poll_midi)

    def poll_midi(self):
        self.midi_poll_job = None
        try:
            for message in self.midi_port.iter_pending():
                self.handle_midi_message(message)
        except (OSError, RuntimeError) as error:
            self.close_midi()
            self.midi_status.set(f"MIDI disconnected: {error}")
            return
        self.midi_poll_job = self.after(10, self.poll_midi)

    def handle_keyboard_message(self, message):
        self.handle_midi_message(message)
        if message.type == "note_on":
            self.midi_status.set(f"Last key: {pitch_name(message.note)}")

    def handle_midi_message(self, message):
        if message.type == "note_on" and message.velocity:
            source = ("midi", message.channel, message.note)
            if self.auto_record and not self.recording:
                now = time.monotonic()
                if self.start_recording(now):
                    self.press(source, message.note, at=now)
                    return
            self.press(source, message.note)
        elif message.type in ("note_on", "note_off"):
            self.release(("midi", message.channel, message.note))

    def close_midi(self):
        self.auto_record = False
        if self.midi_poll_job is not None:
            self.after_cancel(self.midi_poll_job)
            self.midi_poll_job = None
        if self.midi_port is not None:
            self.midi_port.close()
            self.midi_port = None
        for source in list(self.held):
            if source[0] == "midi":
                self.release(source)
        if self.midi_device.get() != "Off":
            self.midi_device.set("Off")

    def press(self, source, pitch, *, at=None):
        if source in self.held:
            return
        already_playing = pitch in self.held.values()
        self.held[source] = pitch
        if already_playing:
            return
        now = time.monotonic() if at is None else at
        if self.recording:
            self.starts[pitch] = now - self.origin
            self.on_note(pitch, recording_tick(self.starts[pitch], self.take_bpm))
        if not self.play_sound.get():
            return
        try:
            self.sound.press(pitch)
        except (OSError, ImportError, ValueError) as error:
            self.play_sound.set(False)
            self.sound.close()
            self.message.set(f"Audio output unavailable. Recording still works. {error}")

    def update_sound(self):
        if not self.play_sound.get():
            with self.sound.lock:
                self.sound.voices.clear()
            if self.sound.clock is None:
                self.sound.close()

    def set_metronome_volume(self, value):
        self.sound.volume = float(value)

    def update_metronome(self, *_):
        if not self.metronome.get():
            self.sound.clock = None
            return
        try:
            bpm = self.take_bpm if self.recording else int(self.bpm.get())
            if not 30 <= bpm <= 240:
                raise ValueError
        except ValueError:
            self.sound.clock = None
            return
        try:
            self.sound.open_output()
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            self.stop_metronome()
            self.message.set(f"Metronome unavailable: {error}")
            return
        origin = self.origin if self.recording else time.monotonic() + .05
        self.sound.clock = (origin, 60 / bpm, float("inf"))

    def stop_metronome(self):
        self.sound.clock = None
        self.metronome.set(False)

    def release(self, source):
        pitch = self.held.pop(source, None)
        if pitch is None or pitch in self.held.values():
            return
        self.sound.release(pitch)
        if pitch in self.starts:
            self.notes.append((pitch, self.starts.pop(pitch), time.monotonic() - self.origin))

    def release_all(self):
        for source, job in self.release_jobs.items():
            self.after_cancel(job)
        self.release_jobs.clear()
        for source in list(self.held):
            self.release(source)

    def toggle_recording(self):
        if self.recording:
            self.finish_recording()
        else:
            self.start_recording(time.monotonic())

    def adjust_tempo(self, change):
        try:
            bpm = int(self.bpm.get())
        except ValueError:
            bpm = 100
        self.bpm.set(str(max(30, min(240, bpm + change))))

    def start_recording(self, now):
        try:
            bpm = int(self.bpm.get())
            if not 30 <= bpm <= 240:
                raise ValueError
        except ValueError:
            self.message.set("Enter a tempo between 30 and 240 BPM.")
            return False
        self.take_bpm = bpm
        self.recording_xml = None
        self.release_all()
        self.recording = True
        self.auto_record = False
        self.midi_status.set("")
        self.notes.clear()
        for control in self.tempo_controls:
            control.configure(state="disabled")
        self.focus_set()
        self.record_button.configure(text="Stop recording")
        self.message.set("Recording. Play along with the moving bar.")
        self.origin = now
        self.update_metronome()
        self.on_start()
        return True

    def finish_recording(self):
        self.stop_metronome()
        self.release_all()
        self.recording = False
        for control in self.tempo_controls:
            control.configure(state="normal")
        self.record_button.configure(text="Record")
        if not self.notes:
            self.message.set("No notes were recorded.")
            self.on_recorded(None)
            return
        self.recording_xml = recording_xml(self.notes, self.take_bpm)
        self.save_button.configure(state="normal")
        self.message.set(f"Recorded {len(self.notes)} notes. Press Record to start another take.")
        self.on_recorded(self.recording_xml)

    def save_take(self):
        if self.recording_xml is None:
            self.message.set("Record a take before saving.")
            return
        self.on_save(self.recording_xml)

    def destroy_panel(self, event):
        if event.widget is self:
            self.cancel_midi_scan()
            for sequence, binding in self.root_bindings:
                self.key_window.unbind(sequence, binding)
            self.close_midi()
            self.release_all()
            self.sound.close()
