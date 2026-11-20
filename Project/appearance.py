from ui_fonts import UI_FONT, ensure_ui_fonts
"""Persistent appearance settings shared by all Cantatio windows."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import ttk

SETTINGS_PATH = Path(__file__).with_name(".cantatio-settings.json")
THEMES = {
    "Light": dict(workspace="#eef1f6", surface="#fbfcfe", text="#19243a", muted="#56647b",
                  header="#19243a", accent="#4056ca", accent_text="#ffffff", border="#dce2ec",
                  button="#edf0f7", hover="#e1e6f5", badge="#e7ebfc", badge_text="#3547ab", note="#4056ca"),
    "Dark": dict(workspace="#191b23", surface="#232631", text="#eef0f7", muted="#adb4c8",
                 header="#14161d", accent="#b4bfff", accent_text="#212c61", border="#363b4c",
                 button="#303545", hover="#404861", badge="#343d62", badge_text="#d6deff", note="#b4bfff"),
    "Midnight": dict(workspace="#101525", surface="#181f32", text="#edf0ff", muted="#a6b2d0",
                     header="#0d1120", accent="#a9b5ff", accent_text="#1a2350", border="#2b3653",
                     button="#232d47", hover="#334166", badge="#2d3964", badge_text="#d2dbff", note="#a9b5ff"),
}


class Appearance:
    def __init__(self, root, path=None):
        self.root = root
        self.path = Path(path) if path else SETTINGS_PATH
        self.listeners = []
        self.configured = False
        self.settings_window = None
        self.theme_buttons = {}
        try:
            settings = json.loads(self.path.read_text(encoding="utf-8"))
            name = settings.get("theme", "Light") if isinstance(settings, dict) else "Light"
        except (OSError, ValueError):
            name = "Light"
        self.name = name if name in THEMES else "Light"
        self.palette = THEMES[self.name]
        self.selection = tk.StringVar(master=root, value=self.name)

    def apply(self, name=None, persist=False):
        ensure_ui_fonts(self.root)
        if name is not None:
            if name not in THEMES:
                raise ValueError("Unknown theme")
            self.name = name
            self.palette = THEMES[name]
            self.selection.set(name)
        p = self.palette
        style = ttk.Style(self.root)
        if style.theme_use() != "clam":
            style.theme_use("clam")
        style.configure(".", background=p["surface"], foreground=p["text"], font=(UI_FONT, 10))
        style.configure("TLabel", background=p["surface"], foreground=p["muted"])
        for key in ("TButton", "Action.TButton"):
            style.configure(key, background=p["button"], foreground=p["text"], borderwidth=0,
                            padding=(14, 8), font=(UI_FONT, 10))
            style.map(key, background=[("disabled", p["button"]), ("active", p["hover"])],
                      foreground=[("disabled", p["muted"])])
        style.configure("Primary.TButton", background=p["accent"], foreground=p["accent_text"],
                        borderwidth=0, padding=(18, 8), font=(UI_FONT, 10, "bold"))
        style.map("Primary.TButton", background=[("disabled", p["button"]), ("active", p["accent"])],
                  foreground=[("disabled", p["muted"])])
        for key, background in (("Nav.TButton", p["surface"]), ("Selected.Nav.TButton", p["badge"])):
            selected = key == "Selected.Nav.TButton"
            style.configure(key, background=background, foreground=p["badge_text"] if selected else p["text"],
                            anchor="w", borderwidth=0, padding=(12, 10),
                            font=(UI_FONT, 10, "bold" if selected else "normal"))
            style.map(key, background=[("active", p["hover"])])
        style.configure("Session.Nav.TButton", background=p["button"])
        style.configure("Selected.Session.Nav.TButton", background=p["badge"],
                        foreground=p["badge_text"], font=(UI_FONT, 10, "bold"))
        for key, background in (("Theme.TButton", p["button"]), ("Selected.Theme.TButton", p["badge"])):
            style.configure(key, background=background, foreground=p["text"], padding=(12, 20),
                            anchor="center", justify="center", font=(UI_FONT, 11), compound="top")
        style.configure("TCombobox", fieldbackground=p["surface"], background=p["button"],
                        foreground=p["text"], arrowcolor=p["text"], padding=6)
        style.map("TCombobox", fieldbackground=[("readonly", p["surface"])],
                  foreground=[("readonly", p["text"])], selectbackground=[("readonly", p["button"])],
                  selectforeground=[("readonly", p["text"])])
        style.configure("Device.TCombobox", bordercolor=p["border"], lightcolor=p["surface"],
                        darkcolor=p["surface"], arrowsize=12)
        style.map("Device.TCombobox", bordercolor=[("focus", p["muted"])])
        for key in ("TProgressbar", "Load.Horizontal.TProgressbar"):
            style.configure(key, background=p["accent"], troughcolor=p["button"], borderwidth=0,
                            lightcolor=p["accent"], darkcolor=p["accent"])
        for key in ("TScrollbar", "Workspace.Vertical.TScrollbar"):
            style.configure(key, background=p["button"], troughcolor=p["workspace"],
                            arrowcolor=p["muted"], bordercolor=p["workspace"])
        for axis in ("Vertical", "Horizontal"):
            key = f"Workspace.{axis}.TScrollbar"
            style.layout(key, [(f"{axis}.Scrollbar.trough", {
                "sticky": "nswe", "children": [(f"{axis}.Scrollbar.thumb", {"sticky": "nswe"})],
            })])
            style.configure(key, background=p["muted"], troughcolor=p["workspace"],
                            lightcolor=p["muted"], darkcolor=p["muted"],
                            bordercolor=p["workspace"], borderwidth=0, arrowsize=9, gripcount=0)
        for key in ("TCheckbutton", "TRadiobutton"):
            style.configure(key, background=p["surface"], foreground=p["text"], padding=4)
            style.map(key, background=[("active", p["surface"])], foreground=[("active", p["text"])])
        style.layout("InputMode.TRadiobutton", [
            ("Button.border", {"sticky": "nswe", "children": [
                ("Radiobutton.padding", {"sticky": "nswe", "children": [
                    ("Radiobutton.focus", {"sticky": "nswe", "children": [
                        ("Radiobutton.label", {"sticky": "nswe"})]})]})]})])
        style.configure("InputMode.TRadiobutton", background=p["surface"], foreground=p["muted"],
                        padding=(9, 5), borderwidth=0)
        style.map("InputMode.TRadiobutton",
                  background=[("disabled", p["surface"]), ("selected", p["button"]), ("active", p["hover"])],
                  foreground=[("disabled", p["muted"]), ("selected", p["text"]), ("active", p["text"])])
        style.configure("Tempo.TFrame", background=p["button"])
        style.configure("TempoUnit.TLabel", background=p["button"], foreground=p["muted"], font=(UI_FONT, 8))
        style.configure("TempoStep.TButton", background=p["button"], foreground=p["text"],
                        padding=(5, 3), borderwidth=0)
        style.map("TempoStep.TButton", background=[("active", "!disabled", p["hover"])],
                  foreground=[("disabled", p["muted"])])
        self.root.option_add("*TCombobox*Listbox.background", p["surface"])
        self.root.option_add("*TCombobox*Listbox.foreground", p["text"])
        self.update_theme_cards()
        self._paint(self.root)
        for callback in list(self.listeners):
            callback(p)
        self.configured = True
        if persist:
            # Replace atomically so a partial write cannot corrupt preferences.
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"theme": self.name}, indent=2), encoding="utf-8")
            temporary.replace(self.path)

    def style_widget(self, widget):
        self._paint(widget)

    def _paint(self, widget):
        p = self.palette
        if isinstance(widget, ttk.Button) and str(widget.cget("style")) != "TempoStep.TButton":
            from rounded_buttons import configure_rounded_buttons
            if not hasattr(widget, "_cantatio_base_button_style"):
                widget._cantatio_base_button_style = str(widget.cget("style")) or "TButton"
            parent = widget.master
            style = ttk.Style(self.root)
            if "background" in parent.keys():
                parent_color = str(parent.cget("background"))
            else:
                parent_style = str(parent.cget("style")) if "style" in parent.keys() else "TFrame"
                parent_color = style.lookup(parent_style or "TFrame", "background") or p["surface"]
            rounded_style = configure_rounded_buttons(self.root, style, p, self.name,
                                                      parent_color, widget._cantatio_base_button_style)
            widget.configure(style=rounded_style)
        background = {"white": p["surface"], "#ffffff": p["surface"], "#edf1f7": p["workspace"],
                      "#17243a": p["header"], "#e8f5ef": p["badge"], "#e7f0ed": p["button"],
                      "#fff5f3": "#fff5f3" if self.name == "Light" else "#412c35"}
        foreground = {"white": p["text"], "#ffffff": p["text"], "#17243a": p["text"],
                      "#52647b": p["muted"], "#718096": p["muted"], "#a7b5c8": p["muted"],
                      "#a0aabb": p["muted"], "#8a98aa": p["muted"], "#55c8a4": p["accent"],
                      "#209b7b": p["accent"], "#208369": p["badge_text"],
                      "#703e37": "#703e37" if self.name == "Light" else "#ffc3b9",
                      "#963e32": "#963e32" if self.name == "Light" else "#ffc3b9"}
        if not isinstance(widget, ttk.Widget):
            if not hasattr(widget, "_appearance_original"):
                widget._appearance_original = {key: str(widget.cget(key)) for key in
                    ("background", "foreground", "highlightbackground") if key in widget.keys()}
            changes = {}
            for key, original in widget._appearance_original.items():
                if key == "highlightbackground":
                    changes[key] = p["border"]
                elif original.lower() in (background if key == "background" else foreground):
                    changes[key] = (background if key == "background" else foreground)[original.lower()]
                if key == "foreground" and widget._appearance_original.get("background", "").lower() == "#17243a":
                    changes[key] = "#ffffff" if original.lower() in {"white", "#ffffff"} else "#c0d6ee"
            if changes:
                widget.configure(**changes)
            if isinstance(widget, tk.Canvas):
                widget.itemconfigure("document_title", fill=p["text"])
        for child in widget.winfo_children():
            self._paint(child)

    def subscribe(self, widget, callback):
        self.listeners.append(callback)
        widget.bind("<Destroy>", lambda event: self.listeners.remove(callback)
                    if event.widget is widget and callback in self.listeners else None, add=True)

    def update_theme_cards(self):
        from theme_icons import theme_preview
        for name, button in self.theme_buttons.items():
            if not button.winfo_exists():
                continue
            selected = self.name == name
            button._cantatio_base_button_style = "Selected.Theme.TButton" if selected else "Theme.TButton"
            if not hasattr(button, "_theme_icon"):
                button._theme_icon = theme_preview(self.root, THEMES[name])
            button.configure(text=f"\n{name} mode\n{'Selected' if selected else ' '}",
                             image=button._theme_icon, compound="top")

    def open_settings(self, parent=None):
        navigate = getattr(self.root, "_cantatio_settings_handler", None)
        if navigate is not None:
            navigate()
            return
        if self.settings_window is not None and self.settings_window.winfo_exists():
            self.settings_window.lift()
            return
        frame = self.build_settings(self.root)
        frame.place(x=0, y=0, relwidth=1, relheight=1)
        frame.lift()

    def build_settings(self, parent, on_done=None):
        window = tk.Frame(parent, bg="white")
        self.settings_window = window
        body = tk.Frame(window, bg="white", padx=30, pady=26)
        body.pack(fill="both", expand=True)
        tk.Label(body, text="Appearance", bg="white", fg="#17243a", font=(UI_FONT, 21, "bold")).pack(anchor="w")
        tk.Label(body, text="Pick what feels comfortable to you.", bg="white", fg="#718096",
                 font=(UI_FONT, 11)).pack(anchor="w", pady=(8, 24))
        feedback = tk.StringVar(master=window, value="Changes apply instantly and are saved automatically.")
        def choose(name):
            if name == self.name:
                return
            try:
                self.apply(name, persist=True)
                feedback.set(f"{name} theme saved.")
            except OSError:
                feedback.set("Theme applied, but settings could not be saved to disk.")
        self.theme_buttons = {}
        cards = ttk.Frame(body)
        cards.pack(fill="x", pady=(0, 4))
        for column, name in enumerate(THEMES):
            cards.columnconfigure(column, weight=1, uniform="theme-cards")
            button = ttk.Button(cards, style="Theme.TButton", command=lambda value=name: choose(value))
            button.grid(row=0, column=column, sticky="nsew", padx=(0, 10) if column < 2 else 0)
            self.theme_buttons[name] = button
        tk.Label(body, textvariable=feedback, bg="white", fg="#718096", wraplength=460,
                 justify="left", font=(UI_FONT, 10)).pack(anchor="w", pady=(24, 14))
        ttk.Button(body, text="Done", style="Primary.TButton", command=on_done or window.destroy).pack(anchor="e")
        self.update_theme_cards()
        self.style_widget(window)
        return window


def get_appearance(widget):
    root = widget._root()
    if not hasattr(root, "_cantatio_appearance"):
        root._cantatio_appearance = Appearance(root)
    return root._cantatio_appearance
