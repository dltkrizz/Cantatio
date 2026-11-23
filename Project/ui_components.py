from ui_fonts import UI_FONT
"""Shared Cantatio styling and a cancellable score-loading surface."""
from pathlib import Path
import tkinter as tk
from tkinter import ttk


def configure_theme(root):
    from appearance import get_appearance
    appearance = get_appearance(root)
    if not appearance.configured:
        appearance.apply()
    return appearance


class TempoStepper(ttk.Frame):
    def __init__(self, parent, variable, on_step):
        from appearance import get_appearance
        super().__init__(parent)
        ttk.Label(self, text="Tempo").pack(side="left", padx=(0, 6))
        tempo_group = ttk.Frame(self, style="Tempo.TFrame", padding=(2, 1))
        tempo_group.pack(side="left")
        down = ttk.Button(tempo_group, text="−", width=2, style="TempoStep.TButton",
                          command=lambda: on_step(-5))
        down.pack(side="left")
        self.entry = tk.Entry(tempo_group, width=3, justify="center", relief="flat", borderwidth=0,
                              highlightthickness=0, font=(UI_FONT, 11, "bold"), textvariable=variable)
        self.entry.pack(side="left")
        appearance = get_appearance(self)

        def theme_tempo(palette):
            self.entry.configure(background=palette["button"], foreground=palette["text"],
                                 insertbackground=palette["text"], disabledbackground=palette["button"],
                                 disabledforeground=palette["muted"], selectbackground=palette["hover"],
                                 selectforeground=palette["text"])

        appearance.subscribe(self.entry, theme_tempo)
        theme_tempo(appearance.palette)
        ttk.Label(tempo_group, text="BPM", style="TempoUnit.TLabel").pack(side="left", padx=(2, 4))
        up = ttk.Button(tempo_group, text="+", width=2, style="TempoStep.TButton",
                        command=lambda: on_step(5))
        up.pack(side="left")
        self.controls = (down, self.entry, up)

class LocalizedChoices(ttk.Combobox):
    """Translate displayed choices while keeping the selected device or value stable."""

    def __init__(self, parent, variable, values=(), **options):
        from appearance import get_appearance
        self.appearance = get_appearance(parent)
        self.variable = variable
        self.choices = tuple(values)
        super().__init__(parent, **options)
        trace = variable.trace_add("write", self.refresh_translation)
        self.bind("<Destroy>", lambda _: variable.trace_remove("write", trace), add=True)
        self.bind("<<ComboboxSelected>>", self.select_value, add=True)
        self.appearance.subscribe(self, self.refresh_translation)
        self.refresh_translation()

    def set_choices(self, choices):
        self.choices = tuple(choices)
        self.refresh_translation()

    def refresh_translation(self, *_):
        selected = self.variable.get()
        self.configure(values=tuple(map(self.appearance.translate, self.choices)))
        if selected in self.choices:
            self.current(self.choices.index(selected))
        else:
            self.set(self.appearance.translate(selected))

    def select_value(self, event):
        index = self.current()
        if index >= 0:
            self.variable.set(self.choices[index])


def localized_label(parent, source, **options):
    from appearance import get_appearance
    appearance = get_appearance(parent)
    display = tk.StringVar(master=parent)
    label = ttk.Label(parent, textvariable=display, **options)

    def refresh(*_):
        display.set(appearance.translate(source.get()))

    trace = source.trace_add("write", refresh)
    label.bind("<Destroy>", lambda _: source.trace_remove("write", trace), add=True)
    appearance.subscribe(label, refresh)
    refresh()
    return label


def pack_status_label(parent, variable, wraplength):
    label = localized_label(parent, variable, wraplength=wraplength)

    def update(*_):
        if variable.get():
            label.pack(anchor="w", pady=(4, 0))
        else:
            label.pack_forget()

    trace = variable.trace_add("write", update)
    label.bind("<Destroy>", lambda _: variable.trace_remove("write", trace), add=True)
    update()


class ImportErrorBanner(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg="#fff5f3", padx=22, pady=18,
                         highlightbackground="#ecc5bc", highlightthickness=1)
        tk.Label(self, text="Your score could not be opened", bg="#fff5f3", fg="#963e32",
                 font=(UI_FONT, 13, "bold")).pack(anchor="w")
        self.message = tk.StringVar(master=self)
        tk.Label(self, textvariable=self.message, bg="#fff5f3", fg="#703e37",
                 justify="left", wraplength=550, font=(UI_FONT, 10)).pack(anchor="w", pady=10)
        buttons = tk.Frame(self, bg="#fff5f3")
        buttons.pack(anchor="w")
        self.retry = ttk.Button(buttons, text="Choose another score")
        self.retry.pack(side="left", padx=(0, 8))
        ttk.Button(buttons, text="Dismiss", command=self.hide).pack(side="left")

    def show(self, message, retry):
        self.message.set(message)
        self.retry.configure(command=retry)
        self.place(relx=.5, rely=.08, anchor="n", width=610)
        self.lift()

    def hide(self):
        self.place_forget()


class LoadingOverlay(tk.Frame):
    def __init__(self, parent):
        super().__init__(parent, bg="#edf1f7", cursor="watch")
        self.active = False
        self.cancel_action = None
        card = tk.Frame(self, bg="white", padx=34, pady=30,
                        highlightthickness=1, highlightbackground="#dfe7ee")
        card.place(relx=.5, rely=.45, anchor="center", width=450)
        tk.Label(card, text="Preparing your score", font=(UI_FONT, 18, "bold"),
                 bg="white", fg="#17243a").pack(pady=(12, 8))
        self.filename = tk.StringVar(master=self)
        tk.Label(card, textvariable=self.filename, font=(UI_FONT, 10), bg="white",
                 fg="#52647b", wraplength=370).pack()
        self.progress = ttk.Progressbar(card, style="Load.Horizontal.TProgressbar", mode="indeterminate")
        self.progress.bind("<Destroy>", self._stop_destroyed_progress, add=True)
        self.progress.pack(fill="x", pady=(24, 14))
        self.message = tk.StringVar(master=self, value="Reading the score...")
        tk.Label(card, textvariable=self.message, bg="white", fg="#718096",
                 font=(UI_FONT, 10), wraplength=370).pack()
        self.cancel_button = ttk.Button(card, text="Cancel loading", command=self.cancel)
        self.cancel_button.pack(pady=(24, 0))
        self.bind("<Destroy>", self._destroy, add=True)

    def show(self, filename, cancel):
        self.active = True
        self.cancel_action = cancel
        self.filename.set(Path(filename).name)
        self.message.set("Reading the score...")
        self.progress.stop()
        self.progress.configure(mode="indeterminate", value=0)
        self.progress.start(12)
        self.place(x=0, y=0, relwidth=1, relheight=1)
        self.lift()
        self.previous_focus = self.focus_get()
        self.cancel_button.focus_set()

    def update_progress(self, value):
        self.message.set(value.get("message", "Preparing your score..."))
        total = value.get("total", 0)
        if total:
            self.progress.stop()
            self.progress.configure(mode="determinate", maximum=total, value=value.get("completed", 0))

    def hide(self):
        was_active = self.active
        self.active = False
        self.progress.stop()
        self.place_forget()
        previous = getattr(self, "previous_focus", None)
        if was_active and previous is not None and previous.winfo_exists():
            previous.focus_set()

    def cancel(self):
        if self.active and self.cancel_action:
            self.cancel_action()

    def _destroy(self, event):
        if event.widget is self and self.progress.winfo_exists():
            self.progress.stop()

    def _stop_destroyed_progress(self, event):
        try:
            # Tcl cancels the timer first, then tries to reset the widget's
            # value. During Destroy that final reset may no longer be valid.
            self.tk.call("ttk::progressbar::stop", str(self.progress))
        except tk.TclError:
            pass
