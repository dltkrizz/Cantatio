"""Playable keyboard, note recording, and MusicXML export."""
from collections import defaultdict
from threading import Lock
import time
import tkinter as tk
from tkinter import ttk
import xml.etree.ElementTree as ET

from ui_fonts import UI_FONT


KEYS = dict(zip("awsedftgyhujk", range(60, 73)))
MEASURE = 16  # Four quarter-note beats, four ticks per beat.
LENGTHS = ((16, "whole", False), (12, "half", True), (8, "half", False),
           (6, "quarter", True), (4, "quarter", False), (3, "eighth", True),
           (2, "eighth", False), (1, "16th", False))
PITCHES = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")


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
    ticks_per_second = bpm / 15
    chords = defaultdict(set)
    for pitch, start, end in notes:
        onset = round(start * ticks_per_second)
        release = max(onset + 1, round(end * ticks_per_second))
        chords[onset, release].add(pitch)

    measures = defaultdict(lambda: defaultdict(list))
    voice_ends = []
    for (onset, release), pitches in sorted(chords.items()):
        voice = next((i for i, end in enumerate(voice_ends) if end <= onset), len(voice_ends))
        if voice == len(voice_ends):
            voice_ends.append(release)
        else:
            voice_ends[voice] = release
        tick = onset
        while tick < release:
            available = min(release - tick, MEASURE - tick % MEASURE)
            length, kind, dotted = next(item for item in LENGTHS if item[0] <= available)
            measures[tick // MEASURE][voice].append(
                (tick % MEASURE, length, kind, dotted, sorted(pitches), tick > onset, tick + length < release)
            )
            tick += length

    for index in range(max(measures, default=0) + 1):
        measure = add(part, "measure", number=str(index + 1))
        if index == 0:
            attributes = add(measure, "attributes")
            add(attributes, "divisions", 4)
            meter = add(attributes, "time")
            add(meter, "beats", 4)
            add(meter, "beat-type", 4)
            clef = add(attributes, "clef")
            add(clef, "sign", "G")
            add(clef, "line", 2)
            direction = add(measure, "direction")
            metronome = add(add(direction, "direction-type"), "metronome")
            add(metronome, "beat-unit", "quarter")
            add(metronome, "per-minute", bpm)
            add(direction, "sound", tempo=str(bpm))

        def rests(duration, voice):
            while duration:
                length, kind, dotted = next(item for item in LENGTHS if item[0] <= duration)
                element = add(measure, "note")
                add(element, "rest")
                add(element, "duration", length)
                add(element, "voice", voice + 1)
                add(element, "type", kind)
                if dotted:
                    add(element, "dot")
                duration -= length

        for line, (voice, events) in enumerate(sorted((measures[index] or {0: []}).items())):
            if line:
                add(add(measure, "backup"), "duration", MEASURE)
            position = 0
            for offset, length, kind, dotted, pitches, tie_in, tie_out in events:
                rests(offset - position, voice)
                for chord_index, midi in enumerate(pitches):
                    note = add(measure, "note")
                    if chord_index:
                        add(note, "chord")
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
                    add(note, "voice", voice + 1)
                    add(note, "type", kind)
                    if dotted:
                        add(note, "dot")
                    if ties:
                        notations = add(note, "notations")
                        for tie in ties:
                            add(notations, "tied", type=tie)
                position = offset + length
            rests(MEASURE - position, voice)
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
        import pyaudio

        if pitch not in self.samples:
            t = np.arange(self.rate * 2, dtype=np.float32) / self.rate
            phase = 2 * np.pi * 440 * 2 ** ((pitch - 69) / 12) * t
            tone = np.sin(phase) + 0.35 * np.sin(2 * phase) + 0.16 * np.sin(3 * phase)
            self.samples[pitch] = (0.28 * tone * np.minimum(t / 0.008, 1) * np.exp(-2.5 * t)).astype(np.float32)
        if self.stream is None:
            self.audio = pyaudio.PyAudio()
            try:
                self.stream = self.audio.open(format=pyaudio.paFloat32, channels=1, rate=self.rate,
                                              output=True, stream_callback=self.mix)
            except Exception:
                self.audio.terminate()
                self.audio = None
                raise
        with self.lock:
            self.voices[pitch] = (0, None)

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


class PianoPanel(ttk.Frame):
    def __init__(self, parent, on_recorded, on_save, on_close):
        super().__init__(parent, padding=(10, 6))
        self.on_recorded, self.on_save = on_recorded, on_save
        self.sound = PianoSound()
        self.recording = False
        self.recording_xml = None
        self.bpm = tk.StringVar(value="100")
        self.message = tk.StringVar(value="Play with A–K and W, E, T, Y, U.")
        self.held = {}
        self.release_jobs = {}
        self.starts = {}
        self.notes = []
        self.origin = None
        self.buttons = {}
        self.midi_port = None
        self.midi_poll_job = None
        self.midi_device = tk.StringVar(value="Off")
        self.midi_status = tk.StringVar()
        controls = ttk.Frame(self)
        controls.pack(fill="x")
        ttk.Button(controls, text="×", width=3, command=on_close).pack(side="right")
        ttk.Label(controls, text="Tempo").pack(side="left")
        self.tempo = ttk.Spinbox(controls, from_=30, to=240, width=4, textvariable=self.bpm)
        self.tempo.pack(side="left", padx=(5, 10))
        self.record_button = ttk.Button(controls, text="Record", command=self.toggle_recording)
        self.record_button.pack(side="left")
        self.save_button = ttk.Button(controls, text="Save MusicXML", state="disabled",
                                      command=lambda: self.on_save(self.recording_xml))
        self.save_button.pack(side="left", padx=5)
        midi = ttk.Frame(self)
        midi.pack(fill="x", pady=(4, 0))
        ttk.Label(midi, text="MIDI input").pack(side="left")
        ttk.Button(midi, text="Refresh", command=self.refresh_midi).pack(side="right")
        self.midi_menu = ttk.Combobox(midi, textvariable=self.midi_device, values=("Off",),
                                     state="readonly", width=14)
        self.midi_menu.pack(side="left", fill="x", expand=True, padx=5)
        self.midi_menu.bind("<<ComboboxSelected>>", self.connect_midi)
        ttk.Label(self, textvariable=self.midi_status, wraplength=320).pack(anchor="w")
        keyboard = tk.Frame(self, bg="#17243a", height=90, width=300)
        keyboard.pack(fill="x", pady=(5, 2))
        for key, pitch in KEYS.items():
            sharp = "#" in PITCHES[pitch % 12]
            button = tk.Label(keyboard, text=key.upper(), takefocus=False, font=(UI_FONT, 10, "bold"),
                              anchor="s", pady=4, relief="ridge", borderwidth=1)
            self.buttons[pitch] = button
            self.paint_key(pitch)
            white_before = sum("#" not in PITCHES[value % 12] for value in range(60, pitch))
            width = 1 / 8
            button.place(relx=(white_before - 0.29 * sharp) * width, rely=0,
                         relwidth=width * (0.58 if sharp else 1), relheight=0.61 if sharp else 1)
            button.bind("<ButtonPress-1>", lambda _, p=pitch: self.press(("mouse", p), p))
            button.bind("<ButtonRelease-1>", lambda _, p=pitch: self.release(("mouse", p)))
        for pitch, button in self.buttons.items():
            if "#" in PITCHES[pitch % 12]:
                button.lift()
        ttk.Label(self, textvariable=self.message, wraplength=520).pack(anchor="w")
        root = self.winfo_toplevel()
        root.bind("<KeyPress>", self.key_press, add=True)
        root.bind("<KeyRelease>", self.key_release, add=True)
        root.bind("<FocusOut>", self.check_focus, add=True)
        self.bind("<Destroy>", self.destroy_panel, add=True)

    def paint_key(self, pitch, active=False):
        if pitch not in self.buttons:
            return
        sharp = "#" in PITCHES[pitch % 12]
        self.buttons[pitch].configure(bg="#729cf7" if active else "#161e30" if sharp else "#fffffe",
                                      fg="#fffffe" if sharp and not active else "#172439")

    def key_press(self, event):
        key = event.keysym.lower()
        if not self.winfo_ismapped() or key not in KEYS or event.state & 0x000C:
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

    def refresh_midi(self):
        try:
            import mido

            ports = mido.get_input_names()
        except (ImportError, OSError, RuntimeError) as error:
            self.close_midi()
            self.midi_menu.configure(values=("Off",))
            self.midi_status.set(f"MIDI unavailable: {error}")
            return
        self.midi_menu.configure(values=("Off", *ports))
        if self.midi_device.get() != "Off" and self.midi_device.get() not in ports:
            self.close_midi()
        self.midi_status.set("" if ports else "No MIDI input devices found.")

    def connect_midi(self, event=None):
        name = self.midi_device.get()
        self.close_midi()
        if name == "Off":
            self.midi_status.set("")
            return
        try:
            import mido

            self.midi_port = mido.open_input(name)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            self.midi_status.set(f"Could not open MIDI input: {error}")
            return
        self.midi_device.set(name)
        self.midi_status.set("")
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

    def handle_midi_message(self, message):
        if message.type == "note_on" and message.velocity:
            self.press(("midi", message.channel, message.note), message.note)
        elif message.type in ("note_on", "note_off"):
            self.release(("midi", message.channel, message.note))

    def close_midi(self):
        if self.midi_poll_job is not None:
            self.after_cancel(self.midi_poll_job)
            self.midi_poll_job = None
        if self.midi_port is not None:
            self.midi_port.close()
            self.midi_port = None
        for source in list(self.held):
            if source[0] == "midi":
                self.release(source)
        self.midi_device.set("Off")

    def press(self, source, pitch):
        if source in self.held:
            return
        already_playing = pitch in self.held.values()
        self.held[source] = pitch
        if already_playing:
            return
        now = time.monotonic()
        if self.recording:
            if self.origin is None:
                self.origin = now
            self.starts[pitch] = now - self.origin
        self.paint_key(pitch, active=True)
        try:
            self.sound.press(pitch)
        except (OSError, ImportError) as error:
            self.message.set(f"Audio output unavailable. Recording still works. {error}")

    def release(self, source):
        pitch = self.held.pop(source, None)
        if pitch is None or pitch in self.held.values():
            return
        self.paint_key(pitch)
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
            return
        try:
            bpm = int(self.bpm.get())
            if not 30 <= bpm <= 240:
                raise ValueError
        except ValueError:
            self.message.set("Enter a tempo between 30 and 240 BPM.")
            return
        self.take_bpm = bpm
        self.release_all()
        self.recording = True
        self.notes.clear()
        self.origin = None
        self.tempo.configure(state="disabled")
        self.focus_set()
        self.record_button.configure(text="Stop recording")
        self.message.set("Recording. Play the piano, then press Stop recording.")

    def finish_recording(self):
        self.release_all()
        self.recording = False
        self.tempo.configure(state="normal")
        self.record_button.configure(text="Record")
        if not self.notes:
            self.message.set("No notes were recorded.")
            return
        self.recording_xml = recording_xml(self.notes, self.take_bpm)
        self.save_button.configure(state="normal")
        self.message.set(f"Recorded {len(self.notes)} notes.")
        self.on_recorded(self.recording_xml)

    def destroy_panel(self, event):
        if event.widget is self:
            # The key widgets have already been destroyed at this point.
            self.held.clear()
            self.close_midi()
            self.sound.close()
