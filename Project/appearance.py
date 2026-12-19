from ui_fonts import UI_FONT, ensure_ui_fonts
"""Persistent appearance settings shared by all Cantatio windows."""
import json
from pathlib import Path
import tkinter as tk
from tkinter import ttk
from canvas_scroll import bind_mousewheel
from translations import LABELS, LANGUAGES

SETTINGS_PATH = Path(__file__).with_name(".cantatio-settings.json")
TEXT_SIZES = {"Small": -2, "Medium": 0, "Big": 2}
THEMES = {
    "Light": dict(workspace="#eef1f6", surface="#fbfcfe", text="#19243a", muted="#56647b",
                  header="#19243a", accent="#4056ca", accent_text="#ffffff", border="#dce2ec",
                  button="#edf0f7", hover="#e1e6f5", badge="#e7ebfc", badge_text="#3547ab", note="#4056ca"),
    "Dark": dict(workspace="#191b23", surface="#232631", text="#eef0f7", muted="#adb4c8",
                 header="#14161d", accent="#b4bfff", accent_text="#212c61", border="#363b4c",
                 button="#303545", hover="#404861", badge="#343d62", badge_text="#d6deff", note="#b4bfff"),
    "Midnight": dict(workspace="#0f1323", surface="#171e30", text="#f4f5ff", muted="#8b97c4",
                     header="#0c101e", accent="#a9b5ff", accent_text="#1a2350", border="#2b3653",
                     button="#222a43", hover="#293452", badge="#333f64", badge_text="#e5eaff", note="#a9b5ff"),
}


class Appearance:
    def __init__(self, root, path=None):
        self.root = root
        self.path = Path(path) if path else SETTINGS_PATH
        self.listeners = []
        self.configured = False
        self.settings_window = None
        self.theme_buttons = {}
        self.text_size_buttons = {}
        self.language_buttons = {}
        self._class_options = {}
        settings = {}
        try:
            settings = json.loads(self.path.read_text(encoding="utf-8"))
            name = settings.get("theme", "Light") if isinstance(settings, dict) else "Light"
        except FileNotFoundError:
            name = "Midnight"
        except (OSError, ValueError):
            name = "Light"
        self.name = name if name in THEMES else "Light"
        self.palette = THEMES[self.name]
        self.selection = tk.StringVar(master=root, value=self.name)
        size = settings.get("text_size") if isinstance(settings, dict) else None
        self.text_size = tk.StringVar(master=root,
                                      value=size if isinstance(size, str) and size in TEXT_SIZES else "Medium")
        language = settings.get("language") if isinstance(settings, dict) else None
        self.language = language if isinstance(language, str) and language in LANGUAGES else "en"

    def translate(self, text):
        labels = LABELS.get(text)
        if labels and self.language != "en":
            return labels[0 if self.language == "zh-TW" else 1]
        return text

    def ui_font(self, size, *modifiers):
        return (UI_FONT, size + 1 + TEXT_SIZES[self.text_size.get()], *modifiers)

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
        style.configure(".", background=p["surface"], foreground=p["text"], font=self.ui_font(10))
        style.configure("TLabel", background=p["surface"], foreground=p["muted"])
        for key in ("TButton", "Action.TButton"):
            style.configure(key, background=p["button"], foreground=p["text"], borderwidth=0,
                            padding=(15, 9), font=self.ui_font(10))
            style.map(key, background=[("disabled", p["button"]), ("active", p["hover"])],
                      foreground=[("disabled", p["muted"])])
        mode_colors = {
            "Light": (("#dce7ff", "#253d83", "#cfddfc"), ("#d9f4e6", "#1b6044", "#cbeedb"),
                      ("#ffead0", "#80501c", "#ffdfb9")),
            "Dark": (("#2c3d5e", "#bfdaff", "#374e76"), ("#25473e", "#b6ebd5", "#305a4f"),
                     ("#513b2c", "#ffdbad", "#654b37")),
            "Midnight": (("#243760", "#c2d9ff", "#2d4576"), ("#1d403a", "#b4efdc", "#26534b"),
                         ("#493526", "#ffdbaf", "#5b432e")),
        }
        mode_styles = ("PracticeMode.TButton", "FallingMode.TButton", "ComposeMode.TButton")
        for key, (bg, fg, hover) in zip(mode_styles, mode_colors[self.name]):
            style.configure(key, background=bg, foreground=fg, borderwidth=0,
                            padding=(16, 12), anchor="w", font=self.ui_font(10, "bold"))
            style.map(key, background=[("disabled", bg), ("active", hover)],
                      foreground=[("disabled", fg)])
        card_mode_styles = ("CardPractice.TButton", "CardFalling.TButton")
        for key, (bg, fg, hover) in zip(card_mode_styles, mode_colors[self.name][:2]):
            style.configure(key, background=bg, foreground=fg, borderwidth=0,
                            padding=(14, 10), anchor="center", font=self.ui_font(10, "bold"))
            style.map(key, background=[("disabled", bg), ("active", hover)],
                      foreground=[("disabled", fg)])
        delete_colors = {
            "Light": ("#fde8e8", "#9b2c2c", "#fbd5d5"),
            "Dark": ("#4a252d", "#ffb8c2", "#5d2f39"),
            "Midnight": ("#421f2b", "#ffb8c2", "#552837"),
        }[self.name]
        style.configure("CardDelete.TButton", background=delete_colors[0], foreground=delete_colors[1],
                        borderwidth=0, padding=(14, 10), anchor="center", font=self.ui_font(10, "bold"))
        style.map("CardDelete.TButton", background=[("disabled", delete_colors[0]), ("active", delete_colors[2])],
                  foreground=[("disabled", delete_colors[1])])
        style.configure("Primary.TButton", background=p["accent"], foreground=p["accent_text"],
                        borderwidth=0, padding=(19, 9), font=self.ui_font(10, "bold"))
        style.map("Primary.TButton", background=[("disabled", p["button"]), ("active", p["accent"])],
                  foreground=[("disabled", p["muted"])])
        for key in ("Compact.TButton", "Compact.Primary.TButton"):
            style.configure(key, padding=(9, 8), font=self.ui_font(9))
        style.configure("ScoreZoom.TLabel", font=self.ui_font(9))
        style.configure("ScoreStatus.TLabel", foreground=p["badge_text"], font=self.ui_font(8, "bold"),
                        padding=(7, 3))
        for key, background in (("Nav.TButton", p["surface"]), ("Selected.Nav.TButton", p["badge"])):
            selected = key == "Selected.Nav.TButton"
            style.configure(key, background=background, foreground=p["badge_text"] if selected else p["text"],
                            anchor="w", borderwidth=0,
                            padding=(2 if self.text_size.get() == "Big" else 5, 9),
                            font=self.ui_font(8 if self.text_size.get() == "Big" else 9))
            style.map(key, background=[("active", p["hover"])])
        style.configure("Session.Nav.TButton", background=p["surface"])
        style.configure("Selected.Session.Nav.TButton", background=p["badge"],
                        foreground=p["badge_text"])
        from rounded_buttons import configure_workspace_surfaces
        configure_workspace_surfaces(self.root, style, p, self.name)
        for key, background in (("Theme.TButton", p["button"]), ("Selected.Theme.TButton", p["badge"])):
            style.configure(key, background=background, foreground=p["text"], padding=(12, 16),
                            anchor="center", justify="center", font=self.ui_font(11), compound="top")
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
        style.configure("TempoUnit.TLabel", background=p["button"], foreground=p["muted"], font=self.ui_font(8))
        style.configure("TempoStep.TButton", background=p["button"], foreground=p["text"],
                        padding=(5, 3), borderwidth=0)
        style.map("TempoStep.TButton", background=[("active", "!disabled", p["hover"])],
                  foreground=[("disabled", p["muted"])])
        self.root.option_add("*TCombobox*Listbox.background", p["surface"])
        self.root.option_add("*TCombobox*Listbox.foreground", p["text"])
        self.update_theme_cards()
        self.update_text_size_cards()
        self.update_language_cards()
        self._paint(self.root)
        for callback in list(self.listeners):
            callback(p)
        self.configured = True
        if persist:
            # Replace atomically so a partial write cannot corrupt preferences.
            temporary = self.path.with_suffix(".tmp")
            temporary.write_text(json.dumps({"theme": self.name, "text_size": self.text_size.get(),
                                             "language": self.language},
                                            indent=2), encoding="utf-8")
            temporary.replace(self.path)

    def _widget_options(self, widget):
        key = type(widget)
        options = self._class_options.get(key)
        if options is None:
            options = frozenset(widget.keys())
            self._class_options[key] = options
        return options

    def _color_maps(self):
        p = self.palette
        light = self.name == "Light"
        background = {
            "white": p["surface"], "#ffffff": p["surface"], "#edf1f7": p["workspace"],
            "#17243a": p["header"], "#e8f5ef": p["badge"], "#e7f0ed": p["button"],
            "#fff5f3": "#fff5f3" if light else "#412c35",
        }
        foreground = {
            "white": p["text"], "#ffffff": p["text"], "#17243a": p["text"],
            "#52647b": p["muted"], "#718096": p["muted"], "#a7b5c8": p["muted"],
            "#a0aabb": p["muted"], "#8a98aa": p["muted"], "#55c8a4": p["accent"],
            "#209b7b": p["accent"], "#208369": p["badge_text"],
            "#703e37": "#703e37" if light else "#ffc3b9",
            "#963e32": "#963e32" if light else "#ffc3b9",
        }
        return background, foreground

    def style_widget(self, widget):
        self._paint(widget)

    def _paint(self, widget, *, maps=None, style=None):
        p = self.palette
        if maps is None:
            maps = self._color_maps()
        background, foreground = maps
        options = self._widget_options(widget)
        if "text" in options and ("textvariable" not in options or not widget.cget("textvariable")):
            current = str(widget.cget("text"))
            original, rendered = getattr(widget, "_appearance_text", (current, current))
            if current != rendered:
                original = current
            translated = self.translate(original)
            if original in LABELS:
                widget._appearance_text = (original, translated)
                if current != translated:
                    widget.configure(text=translated)
        if "font" in options:
            if not hasattr(widget, "_appearance_font"):
                parts = self.root.tk.splitlist(str(widget.cget("font")))
                widget._appearance_font = parts[1:] if len(parts) >= 2 and parts[0] == UI_FONT else ()
            if widget._appearance_font:
                size, *modifiers = widget._appearance_font
                font = self.ui_font(int(size), *modifiers)
                if getattr(widget, "_appearance_applied_font", None) != font:
                    if self.root.tk.splitlist(str(widget.cget("font"))) != tuple(map(str, font)):
                        widget.configure(font=font)
                    widget._appearance_applied_font = font
        current_style = str(widget.cget("style")) if isinstance(widget, ttk.Button) else None
        if current_style is not None and current_style != "TempoStep.TButton" and current_style not in {
                "PracticeMode.TButton", "FallingMode.TButton", "ComposeMode.TButton",
                "CardPractice.TButton", "CardFalling.TButton", "CardDelete.TButton"}:
            from rounded_buttons import configure_rounded_buttons
            if not hasattr(widget, "_cantatio_base_button_style"):
                widget._cantatio_base_button_style = current_style or "TButton"
            parent = widget.master
            if style is None:
                style = ttk.Style(self.root)
            parent_options = self._widget_options(parent)
            if "background" in parent_options:
                parent_color = str(parent.cget("background"))
            else:
                parent_style = str(parent.cget("style")) if "style" in parent_options else "TFrame"
                parent_color = style.lookup(parent_style or "TFrame", "background") or p["surface"]
            rounded_style = configure_rounded_buttons(self.root, style, p, self.name,
                                                      parent_color, widget._cantatio_base_button_style)
            if current_style != rounded_style:
                widget.configure(style=rounded_style)
        if not isinstance(widget, ttk.Widget):
            if not hasattr(widget, "_appearance_original"):
                widget._appearance_original = {key: str(widget.cget(key)) for key in
                    ("background", "foreground", "highlightbackground") if key in options}
            changes = {}
            for key, original in widget._appearance_original.items():
                if key == "highlightbackground":
                    changes[key] = p["border"]
                elif original.lower() in (background if key == "background" else foreground):
                    changes[key] = (background if key == "background" else foreground)[original.lower()]
                if key == "foreground" and widget._appearance_original.get("background", "").lower() == "#17243a":
                    changes[key] = "#ffffff" if original.lower() in {"white", "#ffffff"} else "#c0d6ee"
            if changes and getattr(widget, "_appearance_applied_colors", None) != changes:
                widget.configure(**changes)
                widget._appearance_applied_colors = changes
            if isinstance(widget, tk.Canvas):
                if widget.find_withtag("document_title"):
                    widget.itemconfigure("document_title", fill=p["text"])
                if widget.find_withtag("page_shadow"):
                    from sheet_music import page_shadow_color
                    for depth in range(1, 8):
                        widget.itemconfigure(f"page_shadow_{depth}", fill=page_shadow_color(widget, depth))
        for child in widget.winfo_children():
            self._paint(child, maps=maps, style=style)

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
            button.configure(text=f"{name} mode",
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

    def update_text_size_cards(self):
        from theme_icons import text_size_preview
        for index, (size, button) in enumerate(self.text_size_buttons.items()):
            if not button.winfo_exists():
                continue
            selected = size == self.text_size.get()
            button._cantatio_base_button_style = "Selected.Theme.TButton" if selected else "Theme.TButton"
            if getattr(button, "_preview_theme", None) != self.name:
                button._size_preview = text_size_preview(self.root, index, self.palette)
                button._preview_theme = self.name
            button.configure(image=button._size_preview, text=size)

    def update_language_cards(self):
        for code, card in self.language_buttons.items():
            if card.winfo_exists():
                card._cantatio_base_button_style = (
                    "Selected.Theme.TButton" if code == self.language else "Theme.TButton"
                )

    def build_settings(self, parent, on_done=None):
        from theme_icons import language_flag

        window = tk.Frame(parent, bg="white")
        self.settings_window = window
        footer = ttk.Frame(window, padding=(30, 4, 30, 12))
        footer.pack(side="bottom", fill="x")
        ttk.Button(footer, text="Done", style="Primary.TButton",
                   command=on_done or window.destroy).pack(side="right")
        scrollbar = ttk.Scrollbar(window, style="Workspace.Vertical.TScrollbar")
        scrollbar.pack(side="right", fill="y")
        canvas = tk.Canvas(window, bg="white", highlightthickness=0, yscrollincrement=16)
        canvas.pack(fill="both", expand=True)
        scrollbar.configure(command=canvas.yview)
        body = tk.Frame(canvas, bg="white", padx=30, pady=16)
        body.place(x=0, y=0, relwidth=1)

        def move_body(first, last):
            scrollbar.set(first, last)
            body.place_configure(y=-round(canvas.canvasy(0)))

        def update_scroll_region(event):
            region = (0, 0, canvas.winfo_width(), body.winfo_reqheight())
            if canvas.cget("scrollregion") != " ".join(map(str, region)):
                canvas.configure(scrollregion=region)

        canvas.configure(yscrollcommand=move_body)
        canvas.bind("<Configure>", update_scroll_region)
        body.bind("<Configure>", update_scroll_region)
        bind_mousewheel(canvas)
        tk.Label(body, text="Appearance", bg="white", fg="#17243a", font=(UI_FONT, 21, "bold")).pack(anchor="w", pady=(0, 12))
        feedback = tk.Label(body, bg="white", fg="#718096", wraplength=460, justify="left")

        def apply_setting(name=None):
            try:
                self.apply(name, persist=True)
                feedback.pack_forget()
            except OSError:
                feedback.configure(text=self.translate("Settings could not be saved to disk."))
                feedback.pack(anchor="w", pady=(6, 0))
                canvas.yview_moveto(1)

        def choose(name):
            if name != self.name:
                apply_setting(name)
        self.theme_buttons = {}
        cards = ttk.Frame(body)
        cards.pack(fill="x", pady=(0, 4))
        for column, name in enumerate(THEMES):
            cards.columnconfigure(column, weight=1, uniform="theme-cards")
            button = ttk.Button(cards, style="Theme.TButton", command=lambda value=name: choose(value))
            button.grid(row=0, column=column, sticky="nsew", padx=(0, 10) if column < 2 else 0)
            self.theme_buttons[name] = button
        tk.Label(body, text="Text size", bg="white", fg="#17243a",
                 font=(UI_FONT, 21, "bold")).pack(anchor="w", pady=(12, 12))
        sizes = ttk.Frame(body)
        sizes.pack(fill="x")
        self.text_size_buttons = {}

        def choose_size(size):
            if size != self.text_size.get():
                self.text_size.set(size)
                apply_setting()

        for column, size in enumerate(TEXT_SIZES):
            sizes.columnconfigure(column, weight=1, uniform="text-size-cards")
            button = ttk.Button(sizes, style="Theme.TButton", compound="top",
                                command=lambda value=size: choose_size(value))
            button.grid(row=0, column=column, sticky="nsew", padx=(0, 10) if column < 2 else 0)
            self.text_size_buttons[size] = button
        tk.Label(body, text="Language", bg="white", fg="#17243a",
                 font=(UI_FONT, 21, "bold")).pack(anchor="w", pady=(12, 12))
        languages = ttk.Frame(body)
        languages.pack(fill="x")
        self.language_buttons = {}

        def choose_language(code):
            if code != self.language:
                self.language = code
                apply_setting()

        for column, (code, name) in enumerate(LANGUAGES.items()):
            languages.columnconfigure(column, weight=1, uniform="language-cards")
            image = language_flag(self.root, code)
            card = ttk.Button(languages, text=name, image=image, compound="top", style="Theme.TButton",
                              command=lambda value=code: choose_language(value))
            card.flag_image = image
            card.grid(row=0, column=column, sticky="nsew", padx=(0, 10) if column < 2 else 0)
            self.language_buttons[code] = card

        def route_wheel(widget):
            widget.bindtags((*widget.bindtags(), str(canvas)))
            for child in widget.winfo_children():
                route_wheel(child)

        route_wheel(body)
        self.update_theme_cards()
        self.update_text_size_cards()
        self.update_language_cards()
        self.style_widget(window)
        return window


def get_appearance(widget):
    root = widget._root()
    if not hasattr(root, "_cantatio_appearance"):
        root._cantatio_appearance = Appearance(root)
    return root._cantatio_appearance
