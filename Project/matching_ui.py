from ui_fonts import UI_FONT
"""Shared matching controls and beat/pitch preview for Cantatio."""
from pathlib import Path
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from matching_engine import Job, MidiDeviceScan, validate_match
from keyboard_midi import COMPUTER_KEYBOARD, KEY_HINT, ComputerKeyboard
from piano import KeyboardPreview
from canvas_scroll import bind_mousewheel
from sheet_music import advance_score_pointer, draw_midi_marks, draw_score_pointer
from midi_follow import pitch_name
from ui_components import LoadingOverlay, LocalizedChoices, configure_theme, localized_label, pack_status_label


class MatchWorkspace(tk.Frame):
    def __init__(self, master, score_file=None, *, score_canvas=None, play_sound=None):
        inset = 8 if score_canvas is not None else 18
        super().__init__(master, bg="#edf1f7", padx=inset, pady=inset)
        self.appearance = configure_theme(master)
        self.jobs = {}
        self.notes = []
        self.score_file = None
        self.devices = {"Default": None}
        self.started = None
        self.beat = None
        self.quarter = None
        self.quarter_time = None
        self.start_quarter = 0.0
        self.selected_start = False
        self.wrong_note = False
        self.live_note_check = False
        self.midi_tracking = False
        self.chord_done = False
        self.note_marks = set()
        self.score_canvas = score_canvas
        self.input_type = tk.StringVar(value="MIDI")
        self.play_sound = play_sound if play_sound is not None else tk.BooleanVar(self, value=True)
        self.live_midi = False
        self.keyboard = None
        self.device = tk.StringVar(value="Default")
        self.score_name = tk.StringVar(value="Open a score to begin")
        self.status = tk.StringVar(value="" if score_canvas is not None else "Ready")
        self.device_status = tk.StringVar(value="Scanning devices...")
        self.preview = KeyboardPreview(self, self.play_sound, self.device_status.set)
        self.bind("<Map>", self.sync_preview, add=True)
        self.bind("<Unmap>", lambda _: self.preview.close(), add=True)
        self.position = tk.StringVar(value="Beat — | Elapsed 00:00")
        self._last_position = "Beat — | Elapsed 00:00"
        self.auto_follow = tk.BooleanVar(value=True)
        self._build()
        self.loading_overlay = LoadingOverlay(self if score_canvas is not None else self.canvas.master)
        self.bind("<Destroy>", self._destroy, add=True)
        self.after_id = self.after(50, self._poll)
        self.refresh_devices()
        default = Path(__file__).with_name("score.musicxml")
        if score_file or (score_canvas is None and default.is_file()):
            self.load_score(score_file or default)
        self._controls()
        self.appearance.subscribe(self, self._apply_plot_theme)
        self.appearance.style_widget(self)

    def _build(self):
        embedded = self.score_canvas is not None
        if not embedded:
            header = tk.Frame(self, bg="#17243a", padx=18, pady=16)
            header.pack(fill="x")
            tk.Label(header, text="cantatio.  /  live session", bg="#17243a", fg="white",
                     font=(UI_FONT, 18, "bold")).pack(side="left")
            ttk.Button(header, text="Settings", command=lambda: self.appearance.open_settings(self.winfo_toplevel())).pack(side="right")
        controls = ttk.Frame(self, padding=0 if embedded else 12)
        controls.pack(fill="x", pady=0 if embedded else (12, 0))
        if not embedded:
            self.open_button = ttk.Button(controls, text="Open score", command=self.open_score)
            self.open_button.grid(row=0, column=0, padx=(0, 10))
            ttk.Label(controls, textvariable=self.score_name).grid(row=0, column=1, columnspan=5, sticky="w")
        ttk.Label(controls, text="Input").grid(row=1, column=0, sticky="w", pady=(0 if embedded else 14, 4))
        ttk.Label(controls, text="Live input device").grid(row=1, column=1, sticky="w")
        methods = tk.Frame(controls, bg="white", highlightthickness=0)
        methods.grid(row=2, column=0, sticky="w", padx=(0, 10))
        self.input_buttons = {}
        for method in ("MIDI", "Audio"):
            button = ttk.Radiobutton(methods, text=method, value=method, variable=self.input_type,
                                     style="InputMode.TRadiobutton", command=self.refresh_devices)
            button.pack(side="left")
            self.input_buttons[method] = button
        self.device_menu = LocalizedChoices(controls, self.device, values=("Default",),
                                       state="readonly", width=14 if embedded else 27, style="Device.TCombobox")
        self.device_menu.grid(row=2, column=1, sticky="ew")
        self.device_menu.bind("<<ComboboxSelected>>", self.show_device_status, add=True)
        button_style = "Compact.TButton" if embedded else "TButton"
        primary_style = "Compact.Primary.TButton" if embedded else "Primary.TButton"
        self.refresh_button = ttk.Button(controls, text="Refresh", command=self.refresh_and_reset, style=button_style)
        self.refresh_button.grid(row=2, column=2, padx=6)
        self.sound_button = ttk.Checkbutton(controls, text="Play piano sound", variable=self.play_sound,
                                            command=self.update_sound)
        self.sound_button.grid(row=5, column=0, columnspan=3, sticky="w")
        actions = ttk.Frame(controls)
        actions.grid(row=4, column=0, columnspan=3, sticky="ew" if embedded else "w",
                     pady=(4 if embedded else 12, 0))
        self.live_button = ttk.Button(actions, text="Start live", command=self.start_live, style=primary_style)
        self.live_button.pack(side="left", padx=(0, 8))
        self.file_button = ttk.Button(actions, text="Match file", command=self.match_file, style=button_style)
        self.file_button.pack(side="left", padx=(0, 8))
        self.stop_button = ttk.Button(actions, text="Stop", command=self.stop, state="disabled", style=button_style)
        self.stop_button.pack(side="left")
        localized_label(controls, self.device_status, wraplength=395 if embedded else 750).grid(
            row=3, column=0, columnspan=6, sticky="w", pady=(2 if embedded else 8, 0))
        controls.columnconfigure(1, weight=1)
        if embedded:
            ttk.Checkbutton(actions, text="Follow position", variable=self.auto_follow,
                            command=self.resume_follow).pack(side="right")
            pack_status_label(self, self.status, 395)
            return
        bar = ttk.Frame(self, padding=(8, 10))
        bar.pack(fill="x")
        ttk.Label(bar, textvariable=self.position).pack(side="left")
        ttk.Checkbutton(bar, text="Follow position", variable=self.auto_follow,
                        command=self.resume_follow).pack(side="right")
        self.progress = ttk.Progressbar(self, maximum=100)
        self.progress.pack(fill="x", pady=(0, 8))
        viewer = ttk.Frame(self)
        viewer.pack(fill="both", expand=True)
        self.canvas = tk.Canvas(viewer, bg="white", highlightthickness=0,
                                xscrollincrement=24, yscrollincrement=24)
        vertical = ttk.Scrollbar(viewer, orient="vertical", command=self.canvas.yview)
        horizontal = ttk.Scrollbar(viewer, orient="horizontal", command=self.canvas.xview)
        self.canvas.configure(yscrollcommand=vertical.set, xscrollcommand=horizontal.set)
        vertical.pack(side="right", fill="y")
        horizontal.pack(side="bottom", fill="x")
        self.canvas.pack(fill="both", expand=True)
        bind_mousewheel(self.canvas, horizontal=True, on_scroll=lambda: self.auto_follow.set(False))
        ttk.Label(self, text="Wheel: scroll time · Shift+wheel: scroll pitch · Position is an estimate, not an accuracy score").pack(anchor="w", pady=(8, 2))
        ttk.Label(self, textvariable=self.status, wraplength=900).pack(anchor="w")

    def _job(self, name, **options):
        self._close_job(name)
        try:
            if name == "devices" and options["input_type"] == "midi":
                self.jobs[name] = MidiDeviceScan()
            else:
                self.jobs[name] = Job(name, **options)
            return True
        except Exception as error:
            self.status.set(f"Could not start worker: {error}")
            return False

    def _close_job(self, name):
        if name == "match" and self.keyboard is not None:
            self.keyboard.close()
            self.keyboard = None
        job = self.jobs.pop(name, None)
        if job:
            job.close()

    def refresh_devices(self):
        self.sound_button.configure(state="normal" if self.input_type.get() == "MIDI" else "disabled")
        self.devices = {"Default": None}
        if self.input_type.get() == "MIDI":
            self.devices[COMPUTER_KEYBOARD] = COMPUTER_KEYBOARD
        if self.device.get() != COMPUTER_KEYBOARD or COMPUTER_KEYBOARD not in self.devices:
            self.device.set("Default")
        self.device_menu.set_choices(self.devices)
        self.sync_preview()
        self.device_status.set("Scanning input devices...")
        self._job("devices", input_type=self.input_type.get().lower())

    def refresh_and_reset(self):
        self.stop(silent=True)
        self.start_quarter = 0.0
        self.selected_start = False
        self._reset_position()
        self.status.set("")
        self.refresh_devices()

    def show_device_status(self, event=None):
        self.sync_preview(event)
        if self.device.get() == COMPUTER_KEYBOARD:
            self.device_status.set(f"{KEY_HINT} | Start live to follow the score.")
            return
        count = len(self.devices) - 1 - int(COMPUTER_KEYBOARD in self.devices)
        if count:
            self.device_status.set(f"{count} input device(s) found")
        elif self.input_type.get() == "MIDI":
            self.device_status.set("No hardware input detected. Choose Computer keyboard or match a file.")
        else:
            self.device_status.set("No input devices detected. You can still match a performance file.")

    def sync_preview(self, event=None):
        self.preview.enable(self.device.get() == COMPUTER_KEYBOARD and "match" not in self.jobs,
                            focus=event is not None and event.widget is self.device_menu)

    def open_score(self):
        path = filedialog.askopenfilename(parent=self, title="Choose a score", filetypes=[
            ("MusicXML / MIDI score", "*.musicxml *.mxl *.xml *.mid *.midi")])
        if path:
            self.load_score(path)

    def load_score(self, path):
        self.stop(silent=True)
        self._close_job("score")
        self.loading_overlay.hide()
        self.score_file = str(Path(path).resolve()) if path else None
        self.notes = []
        self.start_quarter = 0.0
        self.selected_start = False
        self._reset_position()
        if not path:
            self.status.set("")
            self._controls()
            return
        self.score_name.set(Path(path).name)
        if self.score_canvas is None:
            self.canvas.delete("all")
        self.status.set("Loading score notes...")
        self._job("score", path=self.score_file)
        if "score" in self.jobs:
            self.loading_overlay.show(path, self.cancel_score_load)
        self._controls()

    def cancel_score_load(self):
        self._close_job("score")
        self.loading_overlay.hide()
        self.status.set("Score loading cancelled. Open a score to try again.")
        self._controls()

    def _controls(self):
        running = "match" in self.jobs
        self.sync_preview()
        available = self.input_type.get() == "MIDI" and (not running or self.live_midi)
        self.sound_button.configure(state="normal" if available else "disabled")
        self.refresh_button.configure(state="disabled" if running else "normal")
        if self.score_canvas is None:
            self.open_button.configure(state="disabled" if running else "normal")
        self.device_menu.configure(state="disabled" if running else "readonly")
        for button in self.input_buttons.values():
            button.configure(state="disabled" if running else "normal")
        for widget in (self.live_button, self.file_button):
            widget.configure(state="normal" if self.notes and not running and "score" not in self.jobs else "disabled")
        self.stop_button.configure(state="normal" if running else "disabled")

    def start_live(self):
        self.start_match()

    def update_sound(self):
        if not self.play_sound.get():
            self.preview.sound.close()
        if self.live_midi and "match" in self.jobs:
            self.jobs["match"].set_sound(self.play_sound.get())

    def match_file(self):
        input_type = self.input_type.get().lower()
        suffixes = "*.mid *.midi" if input_type == "midi" else "*.wav *.flac *.ogg *.mp3"
        path = filedialog.askopenfilename(parent=self, title=f"Choose {input_type.upper()} performance", filetypes=[("Performance", suffixes)])
        if path:
            self.start_match(path)

    def start_match(self, performance=None):
        if "match" in self.jobs or not self.notes:
            return
        input_type = self.input_type.get().lower()
        try:
            validate_match(self.score_file, input_type, performance)
        except ValueError as error:
            messagebox.showerror("Cannot start match", str(error), parent=self)
            return
        options = {"score_file": self.score_file, "input_type": input_type}
        if self.score_canvas is not None:
            options["score_pointer"] = True
        if performance:
            options["performance_file"] = str(performance)
            self.start_quarter = 0.0
            self.selected_start = False
        else:
            options["device_name_or_index"] = self.devices.get(self.device.get())
            options["live_seek"] = True
            if self.start_quarter:
                options["start_quarter"] = self.start_quarter
        self.midi_tracking = input_type == "midi"
        self.live_midi = self.midi_tracking and not performance
        if self.live_midi:
            options["play_sound"] = self.play_sound.get()
            if self.device.get() == COMPUTER_KEYBOARD:
                options.pop("device_name_or_index")
                options["computer_keyboard"] = True
        self.live_note_check = self.score_canvas is not None and (self.midi_tracking or not performance)
        self._reset_position(keep_start=not performance)
        self.status.set("Starting matching worker...")
        self.preview.close()
        if self._job("match", **options):
            self.started = time.monotonic()
            if options.get("computer_keyboard"):
                self.keyboard = ComputerKeyboard(self, self.send_keyboard_note)
        self._controls()

    def send_keyboard_note(self, message):
        self.jobs["match"].keyboard_events.put_nowait(message)
        if message.type == "note_on":
            self.device_status.set(f"Last key: {pitch_name(message.note)}")

    def seek_to_quarter(self, quarter, measure_number=None):
        """Jump the Practice cursor (and live follower, if active) to the clicked bar."""
        if quarter is None:
            return
        if "match" in self.jobs and not self.live_note_check:
            return
        quarter = max(0.0, float(quarter))
        self.start_quarter = quarter
        self.selected_start = True
        self.quarter = quarter
        self.quarter_time = time.monotonic()
        self.wrong_note = False
        self.chord_done = False
        self.note_marks.clear()
        if self.score_canvas is not None:
            self.redraw_pointer(follow=False)
        if "match" in self.jobs:
            job = self.jobs["match"]
            if hasattr(job, "seek"):
                job.seek(quarter)
            if measure_number is not None:
                self.status.set(f"Jumped to bar {measure_number}.")
        elif measure_number is not None:
            self.status.set(f"Starting from bar {measure_number}. Press Start live to play from here.")

    def _reset_position(self, keep_start=False):
        self.beat = None
        self.quarter = self.start_quarter if (keep_start and self.selected_start) else None
        self.quarter_time = None
        self.wrong_note = False
        self.chord_done = False
        self.note_marks.clear()
        self._update_position()
        if self.score_canvas is not None:
            self.redraw_pointer()
        else:
            self.progress["value"] = 0
            self.canvas.delete("cursor")
            self.canvas.delete("midi_mark")
            self.canvas.itemconfigure("note", fill=self.appearance.palette["note"])

    def redraw_pointer(self, follow=False):
        quarter = self.quarter
        if (not self.live_note_check and quarter is not None and self.quarter_time is not None
                and not self.wrong_note and "match" in self.jobs):
            quarter = advance_score_pointer(self.score_canvas, quarter, time.monotonic() - self.quarter_time)
        draw_midi_marks(self.score_canvas, self.note_marks)
        show_line = (self.midi_tracking or (self.selected_start and "match" not in self.jobs)) and quarter is not None
        draw_score_pointer(self.score_canvas, quarter, follow=follow and self.auto_follow.get(),
                           wrong=self.wrong_note, midi=show_line,
                           chord_done=self.chord_done)

    def resume_follow(self):
        if self.score_canvas is not None and self.auto_follow.get():
            self.redraw_pointer(follow=True)

    def stop(self, silent=False):
        if "match" not in self.jobs:
            return
        self._update_position()
        self._close_job("match")
        self.started = None
        if not silent:
            self.status.set("Stopped. Start again to match from the beginning.")
        self._controls()

    def _draw_notes(self):
        palette = self.appearance.palette
        c = self.canvas
        c.delete("all")
        self.first_beat = min(0.0, self.notes[0][0])
        self.end_beat = max(onset + duration for onset, duration, _ in self.notes)
        self.low_pitch = min(pitch for _, _, pitch in self.notes) - 2
        high = max(pitch for _, _, pitch in self.notes) + 2
        self.roll_height = max(240, (high - self.low_pitch + 1) * 12)
        width = max(760, 90 + (self.end_beat - self.first_beat) * 48)
        for pitch in range(self.low_pitch, high + 1):
            y = self._y(pitch)
            c.create_line(65, y, width, y, fill=palette["border"])
            if pitch % 12 == 0:
                c.create_text(30, y, text=f"C{pitch // 12 - 1}", fill=palette["muted"])
        for beat in range(int(self.first_beat), int(self.end_beat) + 2):
            x = self._x(beat)
            c.create_line(x, 30, x, self.roll_height, fill=palette["border"])
            c.create_text(x, 16, text=str(beat), fill=palette["muted"])
        self.note_items = []
        for onset, duration, pitch in self.notes:
            x, y = self._x(onset), self._y(pitch)
            item = c.create_rectangle(x, y - 4, x + max(5, duration * 48), y + 4,
                                      fill=palette["note"], outline="", tags="note")
            self.note_items.append((item, onset, duration, pitch))
        self.roll_width = width
        c.configure(scrollregion=(0, 0, width, self.roll_height + 30))
        c.xview_moveto(0)
        c.yview_moveto(0)

    def _x(self, beat):
        return 75 + (beat - self.first_beat) * 48

    def _y(self, pitch):
        return self.roll_height - 15 - (pitch - self.low_pitch) * 12

    def _show_beat(self, beat):
        self.beat = beat
        if self.score_canvas is not None:
            return
        span = self.end_beat - self.first_beat
        self.progress["value"] = max(0, min(100, 100 * (beat - self.first_beat) / max(span, 0.001)))
        self.canvas.delete("cursor")
        x = self._x(beat)
        self.canvas.create_line(x, 28, x, self.roll_height, fill=self.appearance.palette["accent"], width=3, tags="cursor")
        for item, onset, duration, pitch in self.note_items:
            active = onset <= beat < onset + max(duration, 0.15)
            color = self.appearance.palette["accent"] if active else self.appearance.palette["note"]
            if (onset, pitch, "missing") in self.note_marks:
                color = "#c22532"
            self.canvas.itemconfigure(item, fill=color)
        self.canvas.delete("midi_mark")
        for onset, pitch, kind in self.note_marks:
            if kind == "extra":
                self.canvas.create_text(self._x(onset), max(32, min(self.roll_height, self._y(pitch))),
                                        text="+" + pitch_name(pitch), anchor="sw", fill="#c22532",
                                        tags="midi_mark")
        if self.auto_follow.get():
            left, right = self.canvas.canvasx(0), self.canvas.canvasx(self.canvas.winfo_width())
            if x < left + 40 or x > right - 60:
                self.canvas.xview_moveto(max(0, (x - 100) / self.roll_width))

    def _apply_plot_theme(self, palette):
        if self.score_canvas is not None:
            if self.winfo_ismapped():
                self.redraw_pointer()
            return
        if not self.notes:
            return
        x, y = self.canvas.xview()[0], self.canvas.yview()[0]
        follow = self.auto_follow.get()
        self.auto_follow.set(False)
        self._draw_notes()
        if self.beat is not None:
            self._show_beat(self.beat)
        self.auto_follow.set(follow)
        self.canvas.xview_moveto(x)
        self.canvas.yview_moveto(y)

    def _poll(self):
        for name, job in list(self.jobs.items()):
            for kind, value in job.poll():
                if kind == "score":
                    self.notes = value
                    if self.score_canvas is None:
                        self._draw_notes()
                    else:
                        self.first_beat = min(0.0, self.notes[0][0])
                        self.end_beat = max(onset + duration for onset, duration, _ in self.notes)
                    self.status.set(f"Ready · {len(value)} notes loaded")
                elif kind == "devices":
                    self.devices.update(value)
                    self.device_menu.set_choices(self.devices)
                    self.show_device_status()
                elif kind == "beat":
                    self._show_beat(value)
                elif kind == "note_marks":
                    added, removed = value
                    self.note_marks.difference_update(removed)
                    self.note_marks.update(added)
                elif kind == "clear_marks":
                    self.note_marks.clear()
                elif kind == "chord_done":
                    self.chord_done = value
                elif kind == "wrong_note":
                    self.wrong_note = value
                    self.quarter_time = time.monotonic()
                    if self.live_note_check and not self.midi_tracking:
                        self.redraw_pointer(follow=True)
                elif kind == "quarter":
                    if value != self.quarter:
                        self.quarter = value
                        self.quarter_time = time.monotonic()
                    if self.score_canvas is not None:
                        self.redraw_pointer(follow=True)
                elif kind == "status":
                    self.status.set(value)
                elif kind == "sound_error":
                    self.play_sound.set(False)
                    self.device_status.set(f"Piano sound unavailable: {value}")
                elif kind == "complete":
                    if value is not None:
                        self.status.set("Matching complete")
                    elif self.input_type.get() == "MIDI":
                        self.status.set("MIDI ended before all score notes were matched.")
                    else:
                        self.status.set("Finished without position estimates. Check the performance input.")
                elif kind == "error":
                    prefix = "Device scan" if name == "devices" else "Matching" if name == "match" else "Score load"
                    target = self.device_status if name == "devices" else self.status
                    target.set(f"{prefix}: {value}")
            if job.terminal:
                self._close_job(name)
                if name == "score":
                    self.loading_overlay.hide()
                if name == "match":
                    self._update_position()
                    self.started = None
                self._controls()
        if self.started is not None:
            self._update_position()
            if self.score_canvas is not None and self.quarter_time is not None and not self.live_note_check:
                self.redraw_pointer(follow=True)
        interval = 16 if self.jobs else 120
        self.after_id = self.after(interval, self._poll)

    def _update_position(self):
        elapsed = int(time.monotonic() - self.started) if self.started is not None else 0
        beat = f"{self.beat:.2f}" if self.beat is not None else "—"
        text = f"Beat {beat} | Elapsed {elapsed // 60:02d}:{elapsed % 60:02d}"
        if text != self._last_position:
            self._last_position = text
            self.position.set(text)

    def _destroy(self, event):
        if event.widget is self:
            self.preview.close()
            self.after_cancel(self.after_id)
            for name in list(self.jobs):
                self._close_job(name)
