"""Piano rhythm practice window for an already engraved score."""
from bisect import bisect_right
from io import BytesIO
import math
from queue import Empty, SimpleQueue
from time import monotonic
import tkinter as tk
from tkinter import ttk

from PIL import Image, ImageTk

from midi_follow import pitch_name
from keyboard_midi import COMPUTER_KEYBOARD, KEY_HINT, ComputerKeyboard
from piano import KeyboardPreview
from rhythm_game import Performance, PracticeSound, ScoreGuide
from ui_fonts import UI_FONT

INK = "#121a2b"
LOW, HIGH = "#b095ff", "#51d5c5"
GRADE_COLORS = {"Perfect": "#62ead2", "Good": "#ffd075", "Miss": "#ff859a"}
BLACK = {1, 3, 6, 8, 10}
QUARTERS_PER_BEAT = {"二分音符一拍": 2, "四分音符一拍": 1, "八分音符一拍": .5}


class ScoreStrip(tk.Canvas):
    def __init__(self, parent, sheet):
        super().__init__(parent, background="white", highlightthickness=0, height=145)
        self.sheet = sheet
        self.systems = sheet["practice"]["systems"]
        self.starts = [s["start"] for s in self.systems]
        self.layout = self.page_number = None
        self.quarter = 0
        self.bind("<Configure>", lambda _: self.show(self.quarter))

    def show(self, quarter):
        self.quarter = quarter
        if not self.systems:
            return
        i = max(0, bisect_right(self.starts, quarter) - 1)
        system = self.systems[i]
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 8:
            return
        if self.layout != (i, w, h):
            page = self.sheet["pages"][system["page"]]
            if self.page_number != system["page"]:
                with Image.open(BytesIO(page["png"])) as image:
                    self.source = image.convert("RGB")
                self.page_number = system["page"]
            x1, y1, x2, y2 = system["bounds"]
            left, top = max(0, x1 - 16), max(0, y1 - 24)
            right, bottom = min(page["width"], x2 + 16), min(page["height"], y2 + 24)
            sx, sy = self.source.width / page["width"], self.source.height / page["height"]
            crop = self.source.crop((round(left*sx), round(top*sy), round(right*sx), round(bottom*sy)))
            scale = min((w-6)/(right-left), (h-6)/(bottom-top), 2.2)
            size = (max(1, round((right-left)*scale)), max(1, round((bottom-top)*scale)))
            self.photo = ImageTk.PhotoImage(crop.resize(size, Image.Resampling.LANCZOS), master=self)
            self.delete("all")
            self.create_image(w/2, h/2, image=self.photo)
            self.cursor = self.create_line(0, 0, 0, h, fill="#118878", width=3)
            self.offset = (w-size[0])/2 - left*scale
            self.scale = scale
            points = dict(system["anchors"])
            end = self.starts[i+1] if i+1 < len(self.starts) else self.sheet["practice"]["end"]
            points.setdefault(end, x2)
            self.times = sorted(points)
            self.xs = [points[q] for q in self.times]
            self.layout = i, w, h
        j = max(0, bisect_right(self.times, quarter) - 1)
        x = self.xs[j]
        if j+1 < len(self.times):
            fraction = max(0, (quarter-self.times[j]) / (self.times[j+1]-self.times[j]))
            x += fraction * (self.xs[j+1]-x)
        px = self.offset + x*self.scale
        self.coords(self.cursor, px, 5, px, h-5)


class FallingRoll(tk.Canvas):
    def __init__(self, parent, notes):
        super().__init__(parent, bg=INK, highlightthickness=0)
        low = min(21, min(p for _, _, p in notes))
        high = max(108, max(p for _, _, p in notes))
        self.pitches = range(low - int(low % 12 in BLACK), high + int(high % 12 in BLACK) + 1)
        self.keys = {}
        self.active = set()
        self.bind("<Configure>", lambda _: self.layout_keys())

    def layout_keys(self):
        self.delete("all")
        self.keys.clear()
        w, h = self.winfo_width(), self.winfo_height()
        self.line = h - min(88, max(40, h * .20))
        width = w / sum(p % 12 not in BLACK for p in self.pitches)
        self.bar_width = max(2, width * .46)
        x = 0
        for p in self.pitches:
            dark = p % 12 in BLACK
            left, right = (x-width*.31, x+width*.31) if dark else (x, x+width)
            bottom = self.line + (h-self.line)*.62 if dark else h
            color = "#29344a" if dark else "#f1f3f6"
            key = self.create_rectangle(left, self.line, right, bottom, fill=color,
                                        outline=INK, tags="black" if dark else "white")
            self.keys[p] = (left, right, key, color)
            if not dark:
                if p % 12 == 0:
                    self.create_line(left, 0, left, self.line, fill="#34405a")
                    self.create_text(x+width/2, h-8, text=pitch_name(p), fill="#445069",
                                     font=(UI_FONT, 7))
                x += width
        self.tag_raise("black")
        self.create_line(0, self.line, w, self.line, fill=HIGH, width=2)
        self.active.clear()

    def reset(self):
        self.next_note = 0
        self.visible = []
        self.delete("moving")
        for p in self.active:
            self.itemconfigure(self.keys[p][2], fill=self.keys[p][3])
        self.active.clear()

    def show(self, game, now, held, feedback):
        if not self.keys:
            return
        for p in self.active ^ held:
            if p in self.keys:
                _, _, key, base = self.keys[p]
                self.itemconfigure(key, fill=(HIGH if p >= 60 else LOW) if p in held else base)
        self.active = self.keys.keys() & held
        self.delete("moving")
        look = 4 * game.seconds_per_quarter
        while self.next_note < len(game.notes) and game.starts[self.next_note] <= now + look:
            self.visible.append(self.next_note)
            self.next_note += 1
        self.visible = [i for i in self.visible if game.notes[i][1] >= now]
        for i in self.visible:
            start, end, p = game.notes[i]
            left, right, _, _ = self.keys[p]
            bottom = min(self.line-2, self.line*(1-(start-now)/look))
            if bottom <= 0:
                continue
            top = max(0, min(bottom-4, self.line*(1-(end-now)/look) + 1))
            color = GRADE_COLORS.get(game.grades[i], HIGH if p >= 60 else LOW)
            center = (left+right)/2
            self.create_rectangle(center-self.bar_width/2, top, center+self.bar_width/2, bottom,
                                  fill=color, outline="", tags="moving")
        for index, (at, p, grade) in enumerate(feedback):
            if p in self.keys:
                a, b = self.keys[p][:2]
                x = min(max(32, (a+b)/2), self.winfo_width()-32)
                self.create_text(x, self.line-16-(now-at)*30-(index%3)*15, text=grade,
                                 fill=GRADE_COLORS[grade], font=(UI_FONT, 10, "bold"), tags="moving")


class FallingNotes(tk.Toplevel):
    def __init__(self, parent, sheet, play_sound):
        super().__init__(parent)
        self.title("Cantatio | Falling notes")
        self.transient(parent)
        self.geometry(f"{min(1080, self.winfo_screenwidth()-64)}x{min(720, self.winfo_screenheight()-96)}")
        self.minsize(660, 470)
        self.sheet = sheet
        self.play_sound = play_sound
        self.port = self.sound = self.game = self.timer = self.result = None
        self.bpm = tk.StringVar(self, str(round(sheet["tempos"][0][1])))
        self.beat_unit = tk.StringVar(self, "四分音符一拍")
        self.device = tk.StringVar(self)
        self.volume = tk.DoubleVar(self, .45)
        self.background = tk.BooleanVar(self, False)
        self.background_volume = tk.DoubleVar(self, 1.)
        self.status = tk.StringVar(self, "Choose a BPM and MIDI input to begin.")
        self.preview = KeyboardPreview(self, self.play_sound, self.status.set)
        toolbar = ttk.Frame(self, padding=(14, 8))
        toolbar.pack(fill="x")
        self.start_button = ttk.Button(toolbar, text="Start", command=self.start)
        self.start_button.pack(side="right")
        self.stop_button = ttk.Button(toolbar, text="Stop", command=self.stop, state="disabled")
        self.stop_button.pack(side="right", padx=6)
        ttk.Label(toolbar, text=sheet["title"], font=(UI_FONT, 15, "bold")).pack(side="left", fill="x", expand=True)
        controls = ttk.Frame(self, padding=(14, 3))
        controls.pack(fill="x")
        ttk.Label(controls, text="BPM").pack(side="left")
        self.entry = ttk.Entry(controls, textvariable=self.bpm, width=6)
        self.entry.pack(side="left", padx=(5, 14))
        self.beat_menu = ttk.Combobox(controls, textvariable=self.beat_unit,
                                      values=tuple(QUARTERS_PER_BEAT), state="readonly", width=12)
        self.beat_menu.pack(side="left", padx=(0, 14))
        ttk.Label(controls, text="MIDI input").pack(side="left")
        self.menu = ttk.Combobox(controls, textvariable=self.device, state="readonly", width=24)
        self.menu.pack(side="left", padx=5)
        self.menu.bind("<<ComboboxSelected>>", self.show_input_hint)
        self.refresh = ttk.Button(controls, text="Refresh", command=self.scan)
        self.refresh.pack(side="left")
        mixer = ttk.Frame(self, padding=(14, 4))
        mixer.pack(fill="x")
        ttk.Label(mixer, text="Metronome volume").pack(side="left")
        ttk.Scale(mixer, from_=0, to=1, variable=self.volume, length=145,
                  command=self.set_volume).pack(side="left", padx=8)
        ttk.Checkbutton(mixer, text="Play piano sound", variable=play_sound,
                        command=self.toggle_piano).pack(side="left", padx=8)
        guide_controls = ttk.Frame(self, padding=(14, 2))
        guide_controls.pack(fill="x")
        ttk.Checkbutton(guide_controls, text="開啟背景音", variable=self.background,
                        command=self.toggle_background).pack(side="left", padx=8)
        ttk.Label(guide_controls, text="背景音量").pack(side="left")
        ttk.Scale(guide_controls, from_=0, to=1, variable=self.background_volume, length=145,
                  command=self.set_background_volume).pack(side="left", padx=8)
        self.score = ScoreStrip(self, sheet)
        self.score.pack(fill="x")
        ttk.Label(self, textvariable=self.status, padding=(14, 4)).pack(fill="x")
        self.roll = FallingRoll(self, sheet["practice"]["notes"])
        self.roll.pack(fill="both", expand=True)
        self.protocol("WM_DELETE_WINDOW", self.destroy)
        self.bind("<Configure>", self.resize_score, add=True)
        self.bind("<Destroy>", self.on_destroy, add=True)
        self.entry.bind("<Return>", lambda _: self.start())
        self.scan()
        self.grab_set()
        self.entry.focus_set()
        self.entry.selection_range(0, "end")

    def resize_score(self, event):
        if event.widget is self:
            height = max(110, min(285, round(event.height * .27)))
            if height != int(self.score.cget("height")):
                self.score.configure(height=height)

    def scan(self):
        try:
            import mido
            ports = mido.get_input_names()
        except (ImportError, OSError, RuntimeError) as error:
            ports = []
            self.status.set(f"MIDI unavailable: {error}")
        choices = (*ports, COMPUTER_KEYBOARD, "No MIDI input")
        self.menu.configure(values=choices)
        if self.device.get() not in choices:
            self.device.set(ports[0] if ports else "No MIDI input")
        self.show_input_hint()

    def show_input_hint(self, event=None):
        self.preview.enable(self.device.get() == COMPUTER_KEYBOARD and self.game is None,
                            focus=event is not None)
        if self.device.get() == COMPUTER_KEYBOARD:
            self.status.set(f"{KEY_HINT} | Press Start to begin practice.")
        elif self.device.get() == "No MIDI input":
            self.status.set("Start to watch the score, or choose 電腦鍵盤 to play.")
        else:
            self.status.set("Press Start to play.")

    def set_volume(self, value):
        if self.sound:
            self.sound.volume = float(value)

    def toggle_piano(self):
        if not self.play_sound.get():
            self.preview.sound.close()
        if self.sound and not self.play_sound.get():
            with self.sound.lock:
                self.sound.voices.clear()

    def toggle_background(self):
        if self.sound is not None:
            self.sound.guide_enabled = self.background.get()

    def set_background_volume(self, value):
        if self.sound is not None:
            self.sound.guide_volume = float(value)

    def start(self):
        if self.game is not None:
            return
        try:
            bpm = float(self.bpm.get())
            if not 20 <= bpm <= 400:
                raise ValueError
        except ValueError:
            self.status.set("Enter a BPM from 20 to 400.")
            return
        events = SimpleQueue()
        self.preview.close()
        try:
            self.sound = PracticeSound(self.volume.get())
            self.sound.open_output()
            def receive(msg):
                events.put((monotonic(), msg))

            if self.device.get() == COMPUTER_KEYBOARD:
                self.port = ComputerKeyboard(self, receive)
            elif self.device.get() != "No MIDI input":
                import mido
                self.port = mido.open_input(self.device.get(), callback=receive)
        except (ImportError, OSError, RuntimeError, ValueError) as error:
            self.release_devices()
            self.show_input_hint()
            self.status.set(f"Could not open MIDI or audio output: {error}")
            return
        if self.result:
            self.result.destroy()
            self.result = None
        self.events = events
        practice = self.sheet["practice"]
        self.game = Performance(practice["notes"], practice["end"], bpm,
                                QUARTERS_PER_BEAT[self.beat_unit.get()])
        self.sound.guide = ScoreGuide(self.game.notes, self.sound.rate)
        self.set_background_volume(self.background_volume.get())
        self.toggle_background()
        self.origin = monotonic() + 4*self.game.period + .10
        self.sound.clock = self.origin, self.game.period, self.game.end
        self.held = set()
        self.feedback = []
        self.roll.reset()
        self.controls(True)
        self.tick()

    def controls(self, running):
        for widget in (self.entry, self.refresh, self.start_button):
            widget.configure(state="disabled" if running else "normal")
        self.menu.configure(state="disabled" if running else "readonly")
        self.beat_menu.configure(state="disabled" if running else "readonly")
        self.stop_button.configure(state="normal" if running else "disabled")

    def tick(self):
        self.timer = None
        now = monotonic() - self.origin
        game = self.game
        while True:
            try:
                at, msg = self.events.get_nowait()
            except Empty:
                break
            if msg.type not in ("note_on", "note_off"):
                continue
            key = msg.channel, msg.note
            if msg.type == "note_on" and msg.velocity:
                self.held.add(key)
                if self.play_sound.get():
                    self.sound.press(msg.note)
                for pitch, grade in game.press(msg.note, at-self.origin):
                    self.feedback.append((now, pitch, grade))
            else:
                self.held.discard(key)
                if not any(p == msg.note for _, p in self.held):
                    self.sound.release(msg.note)
        for pitch, grade in game.expire(now):
            self.feedback.append((now, pitch, grade))
        self.feedback = [item for item in self.feedback if now-item[0] < .55]
        self.roll.show(game, now, {p for _, p in self.held}, self.feedback)
        self.score.show(max(0, now/game.seconds_per_quarter))
        if now < 0:
            self.status.set(f"Count in   {min(4, math.ceil(-now/game.period))}")
        else:
            self.status.set("     ".join(f"{name}  {count}" for name, count in game.counts.items()))
        if now > game.end:
            self.finish()
        else:
            self.timer = self.after(12, self.tick)

    def release_devices(self):
        if self.port is not None:
            self.port.close()
            self.port = None
        if self.sound is not None:
            self.sound.close()
            self.sound = None

    def stop(self):
        if self.timer is not None:
            self.after_cancel(self.timer)
            self.timer = None
        self.release_devices()
        self.game = None
        self.controls(False)
        self.show_input_hint()
        self.roll.reset()
        self.status.set("Stopped. Press Start to play from the beginning.")

    def finish(self):
        counts = self.game.counts
        self.stop()
        self.status.set("Performance complete")
        self.result = ttk.Frame(self.roll, padding=(32, 20))
        self.result.place(relx=.5, rely=.45, anchor="center")
        ttk.Label(self.result, text="Results", font=(UI_FONT, 18, "bold")).grid(
            row=0, column=0, columnspan=3, pady=(0, 12))
        for col, (grade, count) in enumerate(counts.items()):
            ttk.Label(self.result, text=str(count), font=(UI_FONT, 20, "bold")).grid(row=1, column=col, padx=16)
            ttk.Label(self.result, text=grade).grid(row=2, column=col, padx=16)
        ttk.Button(self.result, text="Play again", command=self.start).grid(row=3, column=0, columnspan=3, pady=(14, 0))

    def on_destroy(self, event):
        if event.widget is self:
            self.preview.close()
            if self.timer is not None:
                self.after_cancel(self.timer)
            self.release_devices()
