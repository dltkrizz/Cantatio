"""Piano rhythm practice window for an already engraved score."""
from bisect import bisect_right
from concurrent.futures import ThreadPoolExecutor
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
from ui_components import LocalizedChoices, TempoStepper, localized_label
from appearance import get_appearance

INK = "#121a2b"
LOW, HIGH = "#b095ff", "#51d5c5"
GRADE_COLORS = {"Perfect": "#62ead2", "Good": "#ffd075", "Miss": "#ff859a"}
BLACK = {1, 3, 6, 8, 10}
QUARTERS_PER_BEAT = {"Score meter": None, "Half note": 2, "Quarter note": 1, "Eighth note": .5}


class ScoreStrip(tk.Canvas):
    def __init__(self, parent, sheet):
        super().__init__(parent, background="white", highlightthickness=0, height=340)
        self.sheet = sheet
        self.systems = sheet["practice"]["systems"]
        self.starts = [s["start"] for s in self.systems]
        self.layout = None
        self.sources = {}
        self._prepared = {}
        self._prefetch = None
        self._executor = ThreadPoolExecutor(max_workers=1)
        self.quarter = 0
        self.bind("<Configure>", lambda _: self.show(self.quarter))
        self.bind("<Destroy>", self._on_destroy, add=True)

    def _on_destroy(self, event):
        if event.widget is self and self._executor is not None:
            self._executor.shutdown(wait=False, cancel_futures=True)
            self._executor = None

    def _source_image(self, page_index):
        source = self.sources.get(page_index)
        if source is None:
            page = self.sheet["pages"][page_index]
            cached_pil = page.get("_pil")
            if cached_pil is not None:
                source = cached_pil
            else:
                with Image.open(BytesIO(page["png"])) as image:
                    source = image.convert("RGB")
                page["_pil"] = source
            self.sources[page_index] = source
        return source

    def _build_strip_data(self, i, w, h):
        crops = []
        for system in self.systems[i:i+2]:
            page = self.sheet["pages"][system["page"]]
            source = self._source_image(system["page"])
            x1, y1, x2, y2 = system["bounds"]
            left, top = max(0, x1-18), max(0, y1-28)
            right, bottom = min(page["width"], x2+18), min(page["height"], y2+28)
            sx, sy = source.width/page["width"], source.height/page["height"]
            crop = source.crop((round(left*sx), round(top*sy), round(right*sx), round(bottom*sy)))
            crops.append((system, crop, left, top, right-left, bottom-top))
        total_h = sum(row[5] for row in crops)
        widest = max(row[4] for row in crops)
        scale = min((w-20)/widest, (h-18)/total_h, 2.2)
        resized = []
        for system, crop, left, top, crop_w, crop_h in crops:
            size = max(1, round(crop_w*scale)), max(1, round(crop_h*scale))
            img = crop.resize(size, Image.Resampling.BILINEAR, reducing_gap=2.0)
            resized.append((system, img, left, top, crop_h, size))
        return total_h, scale, resized

    def _schedule_prefetch(self, next_i, w, h):
        if self._executor is None or next_i >= len(self.systems):
            return
        key = (next_i, w, h)
        if key in self._prepared:
            return
        if self._prefetch is not None and self._prefetch[0] == key:
            return
        try:
            future = self._executor.submit(self._build_strip_data, next_i, w, h)
            self._prefetch = (key, future)
        except RuntimeError:
            pass

    def show(self, quarter):
        self.quarter = quarter
        if not self.systems:
            return
        i = max(0, bisect_right(self.starts, quarter) - 1)
        w, h = self.winfo_width(), self.winfo_height()
        if min(w, h) < 8:
            return
        key = (i, w, h)
        if self.layout != key:
            data = self._prepared.get(key)
            if data is None and self._prefetch is not None and self._prefetch[0] == key:
                try:
                    data = self._prefetch[1].result(timeout=0.05)
                except Exception:
                    data = None
            if data is None:
                data = self._build_strip_data(i, w, h)
            if len(self._prepared) > 6:
                self._prepared.clear()
            self._prepared[key] = data
            total_h, scale, resized = data
            self.delete("all")
            self.photos = []
            y = (h-total_h*scale)/2
            for index, (system, img, left, top, crop_h, size) in enumerate(resized):
                photo = ImageTk.PhotoImage(img, master=self)
                self.photos.append(photo)
                x = (w-size[0])/2
                self.create_image(x, y, image=photo, anchor="nw")
                if index == 0:
                    x1, y1, x2, y2 = system["bounds"]
                    points = dict(system["anchors"])
                    end = self.starts[i+1] if i+1 < len(self.starts) else self.sheet["practice"]["written_end"]
                    points.setdefault(end, x2)
                    times = sorted(points)
                    xs = [points[t] for t in times]
                    cursor_top = y + max(0, y1-top)*scale
                    cursor_bottom = min(h, y + min(crop_h, y2-top)*scale)
                    self.cursor_layout = (times, xs, left, scale, x, cursor_top, cursor_bottom)
                y += size[1]
            self.cursor = self.create_line(0, 0, 0, h, fill="#118878", width=3)
            self._last_cursor_x = None
            self.layout = key
            self._schedule_prefetch(i + 1, w, h)
        times, xs, left, scale, offset_x, cursor_top, cursor_bottom = self.cursor_layout
        j = max(0, bisect_right(times, quarter)-1)
        x = xs[j]
        if j+1 < len(times):
            q0, q1 = times[j], times[j+1]
            x += (xs[j+1]-x) * max(0, min(1, (quarter-q0)/max(.001, q1-q0)))
        px = offset_x + (x-left)*scale
        if self._last_cursor_x is None or abs(px - self._last_cursor_x) >= 0.5:
            self._last_cursor_x = px
            self.coords(self.cursor, px, cursor_top, px, cursor_bottom)


class FallingRoll(tk.Canvas):
    def __init__(self, parent, notes):
        super().__init__(parent, bg=INK, highlightthickness=0)
        low = min(21, min(p for _, _, p in notes))
        high = max(108, max(p for _, _, p in notes))
        self.pitches = range(low - int(low % 12 in BLACK), high + int(high % 12 in BLACK) + 1)
        self.piano_keys = {}
        self.active = set()
        self.bar_items = {}
        self._had_feedback = False
        self.bind("<Configure>", lambda _: self.layout_keys())

    def layout_keys(self):
        self.delete("all")
        self.piano_keys.clear()
        self.bar_items.clear()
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
            self.piano_keys[p] = (left, right, key, color)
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
        self.bar_items.clear()
        self.delete("moving")
        if self._had_feedback:
            self.delete("feedback")
            self._had_feedback = False
        for p in self.active:
            self.itemconfigure(self.piano_keys[p][2], fill=self.piano_keys[p][3])
        self.active.clear()

    def show(self, game, now, held, feedback):
        if not self.piano_keys:
            return
        for p in self.active ^ held:
            if p in self.piano_keys:
                _, _, key, base = self.piano_keys[p]
                self.itemconfigure(key, fill=(HIGH if p >= 60 else LOW) if p in held else base)
        self.active = self.piano_keys.keys() & held
        look = 4 * game.seconds_per_quarter
        while self.next_note < len(game.notes) and game.starts[self.next_note] <= now + look:
            self.visible.append(self.next_note)
            self.next_note += 1
        still_visible = []
        for i in self.visible:
            if game.notes[i][1] >= now:
                still_visible.append(i)
            elif i in self.bar_items:
                self.delete(self.bar_items.pop(i)[0])
        self.visible = still_visible
        half_bar = self.bar_width / 2
        line = self.line
        for i in self.visible:
            start, end, p = game.notes[i]
            left, right, _, _ = self.piano_keys[p]
            bottom = min(line-2, line*(1-(start-now)/look))
            if bottom <= 0:
                if i in self.bar_items:
                    self.delete(self.bar_items.pop(i)[0])
                continue
            top = max(0, min(bottom-4, line*(1-(end-now)/look) + 1))
            color = GRADE_COLORS.get(game.grades[i], HIGH if p >= 60 else LOW)
            center = (left+right)/2
            x1, x2 = center - half_bar, center + half_bar
            existing = self.bar_items.get(i)
            if existing is None:
                item = self.create_rectangle(x1, top, x2, bottom, fill=color, outline="", tags="moving")
                self.bar_items[i] = (item, color)
            else:
                item, prev_color = existing
                self.coords(item, x1, top, x2, bottom)
                if prev_color != color:
                    self.itemconfigure(item, fill=color)
                    self.bar_items[i] = (item, color)
        if self._had_feedback:
            self.delete("feedback")
            self._had_feedback = False
        if feedback:
            canvas_w = self.winfo_width()
            for index, (at, p, grade) in enumerate(feedback):
                if p in self.piano_keys:
                    a, b = self.piano_keys[p][:2]
                    x = min(max(32, (a+b)/2), canvas_w-32)
                    self.create_text(x, line-16-(now-at)*30-(index%3)*15, text=grade,
                                     fill=GRADE_COLORS[grade], font=(UI_FONT, 10, "bold"), tags="feedback")
            self._had_feedback = True


class FallingNotes(tk.Frame):
    def __init__(self, parent, sheet, play_sound):
        super().__init__(parent, padx=6, pady=6)
        self.sheet = sheet
        self.play_sound = play_sound
        self.port = self.sound = self.game = self.timer = self.result = None
        self.bpm = tk.StringVar(self, str(round(sheet["tempos"][0][1])))
        self.beat_unit = tk.StringVar(self, "Score meter")
        self.tolerance = tk.StringVar(self, f"{Performance.default_tolerance_ms} ms")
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
        tempo = TempoStepper(controls, self.bpm, self.adjust_tempo)
        tempo.pack(side="left", padx=(0, 10))
        self.entry = tempo.entry
        self.tempo_controls = tempo.controls
        self.beat_menu = LocalizedChoices(controls, self.beat_unit,
                                      values=tuple(QUARTERS_PER_BEAT), state="readonly", width=12)
        self.beat_menu.pack(side="left", padx=(0, 14))
        ttk.Label(controls, text="MIDI input").pack(side="left")
        self.menu = LocalizedChoices(controls, self.device, state="readonly", width=11)
        self.menu.bind("<<ComboboxSelected>>", self.show_input_hint, add=True)
        self.refresh = ttk.Button(controls, text="Refresh", style="Compact.TButton", command=self.scan)
        self.refresh.pack(side="right")
        self.menu.pack(side="left", fill="x", expand=True, padx=5)
        mixer = ttk.Frame(self, padding=(14, 4))
        mixer.pack(fill="x")
        ttk.Label(mixer, text="Metronome volume").pack(side="left")
        ttk.Scale(mixer, from_=0, to=1, variable=self.volume, length=145,
                  command=self.set_volume).pack(side="left", padx=8)
        ttk.Checkbutton(mixer, text="Play piano sound", variable=play_sound,
                        command=self.toggle_piano).pack(side="left", padx=8)
        guide_controls = ttk.Frame(self, padding=(14, 2))
        guide_controls.pack(fill="x")
        ttk.Checkbutton(guide_controls, text="Enable backing track", variable=self.background,
                        command=self.toggle_background).pack(side="left", padx=8)
        ttk.Label(guide_controls, text="Backing volume").pack(side="left")
        ttk.Scale(guide_controls, from_=0, to=1, variable=self.background_volume, length=145,
                  command=self.set_background_volume).pack(side="left", padx=8)
        timing = ttk.Frame(self, padding=(14, 2))
        timing.pack(fill="x")
        ttk.Label(timing, text="Timing tolerance").pack(side="left", padx=(0, 8))
        self.tolerance_menu = LocalizedChoices(
            timing, self.tolerance, values=tuple(f"{ms} ms" for ms in Performance.timing_tolerances_ms),
            state="readonly", width=8, style="Device.TCombobox",
        )
        self.tolerance_menu.pack(side="left")
        self.score = ScoreStrip(self, sheet)
        self.score.pack(fill="x")
        localized_label(self, self.status, padding=(14, 4)).pack(fill="x")
        self.roll = FallingRoll(self, sheet["practice"]["notes"])
        self.roll.pack(fill="both", expand=True)
        self.bind("<Configure>", self.resize_score, add=True)
        self.bind("<Destroy>", self.on_destroy, add=True)
        self.entry.bind("<Return>", lambda _: self.start())
        self.scan()
        get_appearance(self).style_widget(self)
        self.entry.focus_set()
        self.entry.selection_range(0, "end")

    def resize_score(self, event):
        if event.widget is self:
            height = max(280, min(520, round(event.height * .46)))
            if height != int(self.score.cget("height")):
                self.score.configure(height=height)

    def scan(self):
        if self.game is not None:
            self.stop()
        if self.result is not None:
            self.result.destroy()
            self.result = None
        self.feedback = []
        self.held = set()
        self.roll.reset()
        self.score.show(0)
        try:
            import mido
            ports = mido.get_input_names()
        except (ImportError, OSError, RuntimeError) as error:
            ports = []
            self.status.set(f"MIDI unavailable: {error}")
        choices = (*ports, COMPUTER_KEYBOARD, "No MIDI input")
        self.menu.set_choices(choices)
        if self.device.get() not in choices:
            self.device.set(ports[0] if ports else "No MIDI input")
        self.show_input_hint()

    def show_input_hint(self, event=None):
        self.preview.enable(self.device.get() == COMPUTER_KEYBOARD and self.game is None,
                            focus=event is not None)
        if self.device.get() == COMPUTER_KEYBOARD:
            self.status.set(f"{KEY_HINT} | Press Start to begin practice.")
        elif self.device.get() == "No MIDI input":
            self.status.set("Start to watch the score, or choose Computer keyboard to play.")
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

    def adjust_tempo(self, change):
        try:
            bpm = float(self.bpm.get())
        except ValueError:
            bpm = 100
        if not math.isfinite(bpm):
            bpm = 100
        self.bpm.set(f"{max(20, min(400, bpm + change)):g}")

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
                                QUARTERS_PER_BEAT[self.beat_unit.get()],
                                bars=practice["bars"],
                                tolerance_ms=int(self.tolerance.get().split()[0]))
        self.sound.guide = ScoreGuide(self.game.notes, self.sound.rate)
        self.set_background_volume(self.background_volume.get())
        self.toggle_background()
        self.origin = monotonic() + self.game.count_in * self.game.period + .10
        self.sound.start_performance(self.origin, self.game)
        self.held = set()
        self.feedback = []
        self.roll.reset()
        self._last_tick_status = None
        self._next_frame = monotonic()
        self.controls(True)
        self.tick()

    def controls(self, running):
        for widget in (*self.tempo_controls, self.start_button):
            widget.configure(state="disabled" if running else "normal")
        self.refresh.configure(state="normal")
        self.menu.configure(state="disabled" if running else "readonly")
        self.beat_menu.configure(state="disabled" if running else "readonly")
        self.tolerance_menu.configure(state="disabled" if running else "readonly")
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
        self.score.show(game.written_quarter(now))
        if now < 0:
            status_text = f"Count in   {min(game.count_in, math.ceil(-now/game.period))}"
        else:
            status_text = "     ".join(f"{name}  {count}" for name, count in game.counts.items())
        if status_text != getattr(self, "_last_tick_status", None):
            self._last_tick_status = status_text
            self.status.set(status_text)
        if now > game.end:
            self.finish()
        else:
            step = 1 / 60
            current = monotonic()
            self._next_frame = max(current, self._next_frame + step)
            delay = max(1, round((self._next_frame - current) * 1000))
            self.timer = self.after(delay, self.tick)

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
        total = sum(counts.values())
        accuracy = round(((counts["Perfect"] + counts["Good"] * 0.7) / total) * 100) if total else 100
        self.result = ttk.Frame(self.roll, padding=(32, 20))
        self.result.place(relx=.5, rely=.45, anchor="center")
        ttk.Label(self.result, text="Results", font=(UI_FONT, 18, "bold")).grid(
            row=0, column=0, columnspan=3, pady=(0, 8))
        ttk.Label(self.result, text=f"Accuracy {accuracy}%", font=(UI_FONT, 11, "bold")).grid(
            row=1, column=0, columnspan=3, pady=(0, 12))
        for col, (grade, count) in enumerate(counts.items()):
            ttk.Label(self.result, text=str(count), font=(UI_FONT, 20, "bold")).grid(row=2, column=col, padx=16)
            ttk.Label(self.result, text=grade).grid(row=3, column=col, padx=16)
        ttk.Button(self.result, text="Play again", style="Primary.TButton", command=self.start).grid(
            row=4, column=0, columnspan=3, pady=(14, 0))

    def on_destroy(self, event):
        if event.widget is self:
            self.preview.close()
            if self.timer is not None:
                self.after_cancel(self.timer)
            self.release_devices()
