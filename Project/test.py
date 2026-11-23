from ui_fonts import UI_FONT
from concurrent.futures import ThreadPoolExecutor
import json
import tkinter as tk
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory, mkdtemp
from time import monotonic
from tkinter import filedialog, messagebox, ttk
from canvas_scroll import bind_mousewheel
from matching_engine import Job, SCORE_SUFFIXES
from file_drop import FileDrop
from score_recognition import SCAN_SUFFIXES
from sheet_music import draw_page_shadow, draw_sheet, live_note_image, prepare_sheet_images, score_display_width
from measure_hover import get_measure_hover
from logo_font import logo_font
from ui_components import LoadingOverlay, ImportErrorBanner, configure_theme, localized_label
from theme_icons import sidebar_icon
from window_chrome import WindowChrome


class MusicApp:
    COLORS = {
        "ink": "#17243a",
        "muted": "#718096",
        "surface": "#ffffff",
        "workspace": "#edf1f7",
        "line": "#748198",
        "border": "#dfe5ed",
    }

    def __init__(self, root):
        self.root = root
        self.root.title("Cantatio | Music Workspace")
        self.root.minsize(820, 620)
        self.root.configure(bg=self.COLORS["workspace"])

        self.appearance = configure_theme(self.root)
        self.status = tk.StringVar(
            value="Open a score, then choose Match music"
        )
        self.score_name = tk.StringVar(value="Untitled score")
        self.document_details = tk.StringVar(value="Blank piano sheet")
        self.document_state = tk.StringVar(value="NO SCORE")
        self.score_file = None
        self.match_window = None
        self.play_piano_sound = tk.BooleanVar(root, value=True)
        self.match_panel = None
        self.open_score_panel = None
        self.score_drop = FileDrop(root, self.receive_score_drop)
        self.piano_panel = None
        self.piano_flyout = None
        self.piano_directory = None
        self.piano_take = 0
        self.live_notes = None
        self.live_note_images = {}
        self.live_systems = 4
        self.live_timer = None
        self.settings_page = None
        self.active_page = "score"
        self.settings_return = "score"
        self.sheet = None
        self.score_zoom = 100
        self.zoom_label = tk.StringVar(value="100%")
        self.sheet_job = None
        self.pending_score = None
        self.pending_recognized_score = None
        self.scan_directory = None
        self.recognized_score = None
        self.resize_pending = None
        self.resize_finish = None
        self.live_resize_active = False
        self.render_width = None
        self.raster_executor = None
        self.pending_raster = None
        self.pending_import = None
        self.entry_animations = {}
        self.sidebar_icon_updates = {}
        self.information_panel = None
        self.falling_panel = None

        self.chrome = WindowChrome(self.root)
        self.chrome.fit_initial_window(1280, 840)
        self.create_title_bar()
        body = tk.Frame(self.root, bg=self.COLORS["workspace"], highlightthickness=0)
        body.pack(fill="both", expand=True)
        self.create_sidebar(body)
        self.page_host = tk.Frame(body, bg=self.COLORS["workspace"], highlightthickness=0)
        self.page_host.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.page_host, bg=self.COLORS["workspace"], highlightthickness=0)
        self.content.pack(fill="both", expand=True)
        self.create_document_sidebar()
        self.create_workspace()
        self.setup_sidebar_resize(body)
        self.document_sidebar.lift()
        self.chrome.clip_workspace_siblings(self.workspace, self.canvas)
        self.sheet_poll = self.root.after(50, self.poll_sheet)
        self.root.bind("<Destroy>", self.close_sheet_loader, add=True)
        self.root.bind("<ButtonPress-1>", self.dismiss_workspace_flyouts, add=True)
        self.root._cantatio_settings_handler = self.open_settings
        self.appearance.apply()
        self.draw_template()
        self.create_library_home(body)

    def create_title_bar(self):
        bar = self.title_bar = tk.Frame(self.root, bg=self.COLORS["ink"], height=56, highlightthickness=0)
        bar.pack(fill="x")
        bar.pack_propagate(False)
        title = tk.Label(bar, text="cantatio.", bg=self.COLORS["ink"], fg="white",
                         font=logo_font(self.root, -44), padx=12, pady=0,
                         borderwidth=0, highlightthickness=0)
        title.pack(side="left", fill="y")

        def apply_title_colors(palette):
            light = self.appearance.name == "Light"
            background = palette["surface" if light else "header"]
            bar.configure(bg=background)
            title.configure(bg=background, fg=palette["text"] if light else "#ffffff")
            for child in bar.winfo_children():
                if isinstance(child, ttk.Button):
                    self.appearance.style_widget(child)

        self.appearance.subscribe(title, apply_title_colors)
        self.chrome.make_draggable(bar)
        self.chrome.make_draggable(title)
        self.close_title_button = self.create_title_button(bar, "×", self.root.destroy, close=True)
        self.title_inset = 5
        self.create_title_button(bar, "□", self.toggle_maximize)
        self.create_title_button(bar, "−", self.chrome.minimize)

        self.root.bind("<Control-o>", lambda _: self.open_score())
        self.root.bind("<Control-comma>", lambda _: self.open_settings())
        self.root.bind("<Escape>", self.escape_loading, add=True)
        self.root.bind("<F11>", self.toggle_fullscreen)
        bar.bind("<Configure>", self.fit_title_controls, add=True)
        self.information_button = ttk.Button(bar, text="Information", style="Compact.TButton",
                                             command=self.show_information)
        self.information_button.pack(side="right", padx=8)
        self.information_button.bind("<Configure>", self.place_information, add=True)
        self.root.bind("<Configure>", self.place_information, add=True)
        ttk.Button(bar, text="Settings", style="Compact.TButton",
                   command=self.open_settings).pack(side="right", padx=4)
        ttk.Button(bar, text="Navigation", style="Compact.TButton",
                   command=self.show_library).pack(side="right", padx=4)

    def create_library_home(self, body):
        self.library_file = Path.home() / ".cantatio-library.json"
        self.library_metadata = None
        try:
            saved = json.loads(self.library_file.read_text(encoding="utf-8"))
            if isinstance(saved, dict):
                self.library_metadata = saved
                saved = saved.get("files", [])
            self.recent_files = [str(Path(p)) for p in saved
                                 if isinstance(p, str) and not self.is_temporary_composition(p)]
        except (OSError, ValueError, TypeError):
            self.recent_files = []
        self.sidebar.pack_forget()
        self.page_host.pack_forget()
        self.document_sidebar.pack_forget()
        self.home = tk.Frame(body, bg=self.COLORS["workspace"])
        self.home.pack(fill="both", expand=True)
        for column in (0, 1):
            self.home.grid_columnconfigure(column, weight=1, uniform="home", minsize=320)
        self.home.grid_rowconfigure(0, weight=1)
        left = tk.Frame(self.home, bg="white", padx=32, pady=28)
        left.grid(row=0, column=0, sticky="nsew")
        tk.Label(left, text="Your library", bg="white", fg=self.COLORS["ink"],
                 font=(UI_FONT, 22, "bold")).pack(anchor="w")
        tk.Label(left, text="Open a score or pick up where you left off.", bg="white",
                 fg=self.COLORS["muted"], font=(UI_FONT, 10)).pack(anchor="w", pady=(6, 16))
        ttk.Button(left, text="Open a file", command=self.open_library_file).pack(anchor="w")
        tk.Label(left, text="RECENTLY OPENED", bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 9, "bold")).pack(anchor="w", pady=(24, 8))
        self.recent_list = tk.Frame(left, bg="white")
        self.recent_list.pack(fill="both", expand=True)
        self.library_status = tk.StringVar(value="")
        localized_label(left, self.library_status, wraplength=420, justify="left").pack(anchor="w", pady=(8, 0))

        right = tk.Frame(self.home, bg=self.COLORS["workspace"], padx=32, pady=28)
        right.grid(row=0, column=1, sticky="nsew")
        tk.Label(right, text="Choose a mode", bg=self.COLORS["workspace"], fg=self.COLORS["ink"],
                 font=(UI_FONT, 22, "bold")).pack(anchor="w")
        tk.Label(right, text="Open a score to practice, or start composing any time.",
                 bg=self.COLORS["workspace"], fg=self.COLORS["muted"]).pack(anchor="w", pady=(6, 18))
        self.home_practice = ttk.Button(right, text="Practice mode", style="PracticeMode.TButton",
                                        command=self.start_practice, state="disabled")
        self.home_practice.pack(fill="x", pady=5)
        self.home_falling = ttk.Button(right, text="Falling notes", style="FallingMode.TButton",
                                       command=self.start_falling, state="disabled")
        self.home_falling.pack(fill="x", pady=5)
        self.home_compose = ttk.Button(right, text="Compose Music", style="ComposeMode.TButton",
                                       command=self.start_compose)
        self.home_compose.pack(fill="x", pady=5)
        self.appearance.style_widget(self.home)
        self.refresh_recent_files()

    @staticmethod
    def is_temporary_composition(path):
        return any(parent.name.startswith("cantatio-piano-") for parent in Path(path).parents)

    def persist_recent_files(self):
        temporary = None
        try:
            with NamedTemporaryFile(mode="w", encoding="utf-8", dir=self.library_file.parent,
                                    delete=False) as output:
                temporary = Path(output.name)
                data = (self.recent_files if self.library_metadata is None
                        else {**self.library_metadata, "files": self.recent_files})
                json.dump(data, output, ensure_ascii=False, indent=2)
            temporary.replace(self.library_file)
            temporary = None
            return True
        except OSError:
            self.library_status.set("Could not save changes to your library.")
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def refresh_recent_files(self):
        for child in self.recent_list.winfo_children():
            child.destroy()
        self.recent_files = list(dict.fromkeys(
            p for p in self.recent_files if Path(p).is_file() and not self.is_temporary_composition(p)
        ))[:20]
        self.recent_list.pack_configure(expand=bool(self.recent_files),
                                        fill="both" if self.recent_files else "x")
        if not self.recent_files:
            tk.Label(self.recent_list, text="Your opened scores will appear here.", bg="white",
                     fg=self.COLORS["muted"]).pack(anchor="w")
        for path in self.recent_files:
            ttk.Button(self.recent_list, text=Path(path).name,
                       command=lambda p=path: self.load_from_library(p)).pack(fill="x", pady=2)
        self.appearance.style_widget(self.recent_list)
        self.home_practice.configure(state="normal" if self.sheet else "disabled")
        practice = (self.sheet or {}).get("practice", {})
        ready = bool(practice.get("notes") and practice.get("systems"))
        self.home_falling.configure(state="normal" if ready else "disabled")

    def remember_score(self, path):
        if not path or self.is_temporary_composition(path):
            return
        resolved = str(Path(path).resolve())
        self.recent_files = [resolved] + [p for p in self.recent_files if p != resolved]
        self.recent_files = self.recent_files[:20]
        self.persist_recent_files()
        self.refresh_recent_files()

    def load_from_library(self, path):
        if Path(path).is_file():
            self.library_status.set(f"Opening {Path(path).name}…")
            self.load_score(path)
        else:
            self.library_status.set("That file is no longer available. Choose another file.")
            self.refresh_recent_files()

    def open_library_file(self):
        path = filedialog.askopenfilename(parent=self.root, title="Choose a score file",
            filetypes=[("Scores, PDFs, and images", " ".join(
                f"*{s}" for s in sorted(SCORE_SUFFIXES | SCAN_SUFFIXES))), ("All files", "*.*")])
        if path:
            self.load_from_library(path)

    def show_library(self):
        if self.active_page == "match" and self.match_window is not None:
            self.match_window.stop()
            self.close_match_panel()
        if self.falling_panel is not None and self.falling_panel.winfo_exists():
            self.falling_panel.destroy()
            self.falling_panel = None
        if self.piano_panel is not None:
            self.close_piano()
        self.home.pack(fill="both", expand=True)
        self.page_host.pack_forget()
        self.document_sidebar.pack_forget()
        self.refresh_recent_files()

    def show_information(self):
        if self.information_panel is not None:
            self.close_information()
            return
        outer = self.information_panel = ttk.Frame(self.root, padding=18, style="Flyout.TFrame")
        ttk.Label(outer, text="How to use Cantatio", font=(UI_FONT, 18, "bold")).pack(anchor="w", pady=(0, 10))
        ttk.Button(outer, text="Close", command=self.close_information).pack(side="bottom", anchor="e", pady=(10, 0))
        scroller = ttk.Frame(outer)
        scroller.pack(fill="both", expand=True)
        canvas = tk.Canvas(scroller, highlightthickness=0)
        scroll = ttk.Scrollbar(scroller, orient="vertical", command=canvas.yview,
                               style="Workspace.Vertical.TScrollbar")
        scroll.pack(side="right", fill="y")
        canvas.pack(side="left", fill="both", expand=True)
        body = tk.Frame(canvas, padx=8, pady=4)
        body.place(x=0, y=0, relwidth=1)

        def sync_scroll(first, last):
            scroll.set(first, last)
            y = -round(canvas.canvasy(0))
            if int(body.place_info()["y"]) != y:
                body.place_configure(y=y)

        def resize_content(event):
            region = (0, 0, canvas.winfo_width(), body.winfo_reqheight())
            if canvas.cget("scrollregion") != " ".join(map(str, region)):
                canvas.configure(scrollregion=region)

        canvas.configure(yscrollcommand=sync_scroll)
        canvas.bind("<Configure>", resize_content)
        body.bind("<Configure>", resize_content)
        bind_mousewheel(canvas)
        cards = []
        for title, detail in (
            ("Library", "Open MusicXML, MIDI, PDF, or score images. Reopen a file from Recently opened."),
            ("Practice mode", "Choose MIDI or audio input, then start live matching or match a performance file. Follow position tracks the score."),
            ("Falling notes", "Choose a tempo and MIDI keyboard, press Start, then play notes as they reach the keyboard."),
            ("Compose Music", "Record notes on a blank sheet. Stop to preview the take; use Save MusicXML to export it."),
            ("Settings", "Choose Light, Dark, or Midnight. The selection is saved for the next session."),
        ):
            card = tk.Frame(body, padx=12, pady=8)
            card.pack(fill="x", pady=(8, 0))
            head = tk.Label(card, text=title, font=(UI_FONT, 11, "bold"))
            head.pack(anchor="w")
            detail_label = tk.Label(card, text=detail, wraplength=460, justify="left")
            detail_label.pack(anchor="w", pady=(2, 0))
            cards.append((card, head, detail_label))
        def theme_info(p):
            canvas.configure(bg=p["workspace"])
            body.configure(bg=p["workspace"])
            for card, head, detail in cards:
                card.configure(bg=p["surface"])
                head.configure(bg=p["surface"], fg=p["text"])
                detail.configure(bg=p["surface"], fg=p["muted"])
        self.appearance.style_widget(outer)
        self.appearance.subscribe(outer, theme_info)
        theme_info(self.appearance.palette)
        def bind_wheel(widget):
            widget.bindtags((*widget.bindtags(), str(canvas)))
            for child in widget.winfo_children():
                bind_wheel(child)
        bind_wheel(body)
        self.place_information()
        outer.lift()

    def place_information(self, event=None):
        if self.information_panel is None or (event is not None and event.widget not in
                                               (self.root, self.information_button)):
            return
        button = self.information_button
        margin = 8
        top = button.winfo_rooty() - self.root.winfo_rooty() + button.winfo_height() + margin
        right = button.winfo_rootx() - self.root.winfo_rootx() + button.winfo_width()
        width = min(560, self.root.winfo_width() - 2 * margin)
        left = max(margin, min(right - width, self.root.winfo_width() - width - margin))
        height = min(520, self.root.winfo_height() - top - margin)
        self.information_panel.place(x=left, y=top, width=max(1, width), height=max(1, height))

    def close_information(self):
        if self.information_panel is not None:
            self.information_panel.destroy()
            self.information_panel = None

    def enter_editor(self):
        self.home.pack_forget()
        self.sidebar.pack_forget()
        self.page_host.pack(side="left", fill="both", expand=True)
        self.document_sidebar.pack(side="right", fill="y")
        if self.falling_panel is None or not self.falling_panel.winfo_exists():
            self.workspace_scrollbar.pack(side="right", fill="y")
            self.workspace_viewport.pack(side="left", fill="both", expand=True)
        self.show_score()

    def start_practice(self):
        if self.sheet is not None:
            if self.falling_panel is not None and self.falling_panel.winfo_exists():
                self.falling_panel.destroy()
                self.falling_panel = None
            self.enter_editor()
            self.open_match_workspace()

    def start_falling(self):
        if self.sheet is not None:
            self.enter_editor()
            self.open_falling_notes()

    def start_compose(self):
        if self.falling_panel is not None and self.falling_panel.winfo_exists():
            self.falling_panel.destroy()
            self.falling_panel = None
        self.enter_editor()
        if self.sheet is not None:
            self.new_sheet()
        self.toggle_piano()

    def create_title_button(self, bar, icon, command, *, close=False):
        button = tk.Button(bar, text=icon, command=command, font=("Segoe UI Symbol", 11),
                           width=2, padx=10, pady=0, borderwidth=0, highlightthickness=0,
                           relief="flat", overrelief="flat")
        button.pack(side="right", fill="y", padx=(0, 5) if close else 0)
        hovered = False

        def apply_colors(palette):
            light = self.appearance.name == "Light"
            hover_bg = "#c42b1c" if close else palette["hover"]
            hover_fg = "#ffffff" if close else palette["text"]
            button.configure(background=hover_bg if hovered else palette["surface" if light else "header"],
                             foreground=hover_fg if hovered else (palette["text"] if light else "#c7cedd"),
                             activebackground=hover_bg, activeforeground=hover_fg)

        def set_hover(value):
            nonlocal hovered
            hovered = value
            apply_colors(self.appearance.palette)

        button.bind("<Enter>", lambda _: set_hover(True), add=True)
        button.bind("<Leave>", lambda _: set_hover(False), add=True)
        self.appearance.subscribe(button, apply_colors)
        apply_colors(self.appearance.palette)
        return button

    def fit_title_controls(self, event=None):
        inset = 5
        if self.chrome.fullscreen:
            left, _, width, _ = self.chrome.work_area(fullscreen=True)
            right = self.root.winfo_rootx() + self.root.winfo_width()
            inset = 14 + max(0, right - (left + width))
        if self.title_inset != inset:
            self.title_inset = inset
            self.close_title_button.pack_configure(padx=(0, inset))

    def toggle_maximize(self):
        self.chrome.toggle_maximize()
        self.root.after_idle(self.fit_title_controls)

    def toggle_fullscreen(self, event=None):
        result = self.chrome.toggle_fullscreen(event)
        self.root.after_idle(self.fit_title_controls)
        return result

    def create_sidebar(self, parent):
        dpi_scale = max(1, float(self.root.tk.call("tk", "scaling")) / (96 / 72))
        sidebar = self.sidebar = tk.Frame(parent, bg="white", width=round(112 * dpi_scale), padx=4, pady=10,
                                          highlightthickness=0)
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="Workspace", bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 9, "bold")).pack(anchor="w", padx=6, pady=(0, 6))

        self.match_button = ttk.Button(sidebar, text="Practice mode", style="Session.Nav.TButton",
                                       command=self.open_match_workspace)
        self.match_button.pack(fill="x", pady=2)
        self.falling_button = ttk.Button(sidebar, text="Falling notes", style="Session.Nav.TButton",
                                         command=self.open_falling_notes, state="disabled")
        self.falling_button.pack(fill="x", pady=2)
        self.piano_button = ttk.Button(sidebar, text="Compose Music", style="Session.Nav.TButton",
                                       command=self.toggle_piano)
        self.piano_button.pack(fill="x", pady=2)
        self.open_button = ttk.Button(sidebar, text="Open score", style="Nav.TButton",
                                      command=self.open_score)
        self.open_button.pack(fill="x", pady=2)
        new_button = ttk.Button(sidebar, text="New sheet", style="Nav.TButton", command=self.new_sheet)
        new_button.pack(fill="x", pady=2)

        self.settings_button = ttk.Button(sidebar, text="Settings", style="Nav.TButton",
                                          command=self.open_settings)
        self.settings_button.pack(side="bottom", fill="x")
        self.page_buttons = {
            "match": self.match_button,
            "settings": self.settings_button,
        }
        for button, icon in ((self.match_button, "match"),
                             (self.falling_button, "falling"),
                             (new_button, "new"), (self.open_button, "open"),
                             (self.piano_button, "piano"), (self.settings_button, "settings")):
            self.add_sidebar_icon(button, icon)

    def add_sidebar_icon(self, button, icon):
        images = {}

        def apply_icon(palette):
            style = getattr(button, "_cantatio_base_button_style", button.cget("style"))
            color = palette["badge_text"] if str(style).startswith("Selected.") else palette["text"]
            if color not in images:
                images[color] = sidebar_icon(self.root, icon, color)
            button.configure(image=images[color], compound="left")

        self.appearance.subscribe(button, apply_icon)
        self.sidebar_icon_updates[button] = apply_icon
        apply_icon(self.appearance.palette)

    def create_document_sidebar(self):
        viewport_scale = max(1, float(self.root.tk.call("tk", "scaling")) / (96 / 72))
        panel = tk.Frame(self.content, bg="white", padx=7, pady=10,
                         width=round(110 * viewport_scale), highlightthickness=0)
        panel.pack(side="right", fill="y")
        panel.pack_propagate(False)
        self.document_sidebar = panel
        wrap = round(110 * viewport_scale) - 14
        tk.Label(panel, textvariable=self.score_name, bg="white", fg=self.COLORS["ink"],
                 font=(UI_FONT, 12, "bold"), anchor="w", wraplength=wrap,
                 justify="left").pack(fill="x")
        tk.Label(panel, textvariable=self.document_details, bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 10), wraplength=wrap, justify="left").pack(anchor="w", pady=(5, 10))
        ttk.Label(panel, textvariable=self.document_state, style="ScoreStatus.TLabel").pack(anchor="w")
        zoom = ttk.Frame(panel)
        zoom.pack(fill="x", pady=(16, 10))
        ttk.Label(zoom, text="Score zoom", style="ScoreZoom.TLabel").pack(anchor="w", pady=(0, 4))
        ttk.Button(zoom, text="+", style="Compact.TButton", command=lambda: self.change_zoom(25)).pack(fill="x")
        ttk.Button(zoom, textvariable=self.zoom_label, style="Compact.TButton",
                   command=lambda: self.set_zoom(100)).pack(fill="x", pady=3)
        ttk.Button(zoom, text="−", style="Compact.TButton", command=lambda: self.change_zoom(-25)).pack(fill="x")
        tk.Label(panel, textvariable=self.status, bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 10), wraplength=wrap, justify="left").pack(anchor="w")
        self.export_recognized_button = ttk.Button(panel, text="Save MusicXML", command=self.save_recognized_score)
        grip = ttk.Sizegrip(panel)
        grip.place(relx=1, rely=1, anchor="se", x=7, y=10)
        self.chrome.bind_resize_grip(grip, self.begin_live_resize, self.finish_live_resize)

    def setup_sidebar_resize(self, body):
        panels = (self.sidebar, self.document_sidebar)
        minimums = tuple(int(panel.cget("width")) for panel in panels)
        preferred = list(minimums)
        handle_width = 5
        center_minimum = max(1, self.root.minsize()[0] - sum(minimums) - 2 * handle_width)
        wrap_labels = [child for child in self.document_sidebar.winfo_children()
                       if isinstance(child, tk.Label)]

        def budget():
            return max(sum(minimums), body.winfo_width() - center_minimum - 2 * handle_width)

        def fit_sidebars(event=None):
            available = budget() - sum(minimums)
            extra = [width - minimum for width, minimum in zip(preferred, minimums)]
            if sum(extra) > available:
                left = round(available * extra[0] / sum(extra))
                extra = [left, available - left]
            for panel, minimum, growth in zip(panels, minimums, extra):
                width = minimum + growth
                if int(panel.cget("width")) != width:
                    panel.configure(width=width)
                    if panel is self.document_sidebar:
                        for label in wrap_labels:
                            label.configure(wraplength=width - 14)

        for index, (panel, before, direction) in enumerate(
            ((self.sidebar, self.page_host, 1), (self.document_sidebar, self.workspace, -1))
        ):
            handle = tk.Frame(panel.master, width=handle_width, cursor="sb_h_double_arrow",
                              highlightthickness=0, borderwidth=0)
            handle.pack(side=panel.pack_info()["side"], fill="y", before=before)
            self.appearance.subscribe(handle, lambda palette, h=handle: h.configure(bg=palette["border"]))
            drag = []

            def start(event, i=index, state=drag):
                preferred[:] = [int(sidebar.cget("width")) for sidebar in panels]
                state[:] = [event.x_root, preferred[i]]

            def move(event, i=index, sign=direction, state=drag):
                if state:
                    x, width = state
                    limit = budget() - preferred[1 - i]
                    preferred[i] = max(minimums[i], min(limit, width + sign * (event.x_root - x)))
                    fit_sidebars()

            def finish(event, state=drag):
                state.clear()

            handle.bind("<ButtonPress-1>", start)
            handle.bind("<B1-Motion>", move)
            handle.bind("<ButtonRelease-1>", finish)
        body.bind("<Configure>", fit_sidebars, add=True)

    def create_workspace(self):
        workspace = tk.Frame(self.content, bg=self.COLORS["workspace"], highlightthickness=0)
        workspace.pack(fill="both", expand=True)
        self.workspace = workspace
        scrollbar = ttk.Scrollbar(
            workspace,
            orient="vertical",
            style="Workspace.Vertical.TScrollbar",
        )
        scrollbar.pack(side="right", fill="y")
        horizontal = ttk.Scrollbar(workspace, orient="horizontal", style="Workspace.Horizontal.TScrollbar")
        viewport = tk.Frame(workspace, bg=self.COLORS["workspace"], highlightthickness=0)
        viewport.pack(side="left", fill="both", expand=True)
        self.workspace_viewport = viewport
        self.workspace_scrollbar = scrollbar
        self.workspace_horizontal = horizontal

        def show_horizontal_scrollbar(first, last):
            horizontal.set(first, last)
            if self.score_zoom <= 100 or (float(first) <= 0 and float(last) >= 1):
                if horizontal.winfo_manager():
                    horizontal.pack_forget()
            elif not horizontal.winfo_manager():
                horizontal.pack(side="bottom", fill="x", before=viewport)

        self.canvas = tk.Canvas(
            viewport,
            bg=self.COLORS["workspace"],
            highlightthickness=0,
            yscrollcommand=scrollbar.set,
            xscrollcommand=show_horizontal_scrollbar,
            yscrollincrement=24,
            xscrollincrement=24,
        )
        self.canvas.place(x=0, y=0, relwidth=1, relheight=1)
        scrollbar.config(command=self.canvas.yview)
        horizontal.config(command=self.pan_score)
        bind_mousewheel(self.canvas, on_scroll=self.pause_score_follow)
        for sequence in ("<Control-MouseWheel>", "<Control-Button-4>", "<Control-Button-5>"):
            self.canvas.bind(sequence, self.zoom_score_wheel)
        self.canvas.bind("<Configure>", self.schedule_center_score, add=True)
        self.canvas.bind("<Configure>", self.reposition_workspace_flyouts, add=True)
        self.import_error = ImportErrorBanner(workspace)
        self.loading_overlay = LoadingOverlay(workspace)

    def pan_score(self, *args):
        self.pause_score_follow()
        self.canvas.xview(*args)

    def zoom_score_wheel(self, event):
        if event.num in (4, 5):
            self.change_zoom(25 if event.num == 4 else -25)
        elif event.delta:
            self.change_zoom(25 if event.delta > 0 else -25)
        return "break"

    def change_zoom(self, step):
        self.set_zoom(self.score_zoom + step)

    def set_zoom(self, value):
        value = max(50, min(200, value))
        if value == self.score_zoom:
            return
        x_view, y_view = self.canvas.xview(), self.canvas.yview()
        self.score_zoom = value
        self.zoom_label.set(f"{value}%")
        if self.live_resize_active:
            self.render_width = None
            return
        if self.resize_pending is not None:
            self.root.after_cancel(self.resize_pending)
            self.resize_pending = None
        self.center_score(keep_center=(sum(x_view) / 2, sum(y_view) / 2))

    def pause_score_follow(self):
        if self.active_page == "match":
            self.match_window.auto_follow.set(False)

    def draw_template(self, prepared=None):
        if self.sheet is not None and self.live_notes is None:
            draw_sheet(self.canvas, self.sheet, self.COLORS["ink"], zoom=self.score_zoom / 100,
                       prepared=prepared)
            if self.active_page == "match":
                self.match_window.redraw_pointer()
            self.canvas.itemconfigure("document_title", fill=self.appearance.palette["text"])
            return
        self.canvas.delete("all")
        self.canvas._score_raster = None
        self.live_note_images.clear()
        self.canvas.score_onsets = []
        self.canvas.score_note_positions = {}
        self.canvas.score_mark_items = {}
        hover = get_measure_hover(self.canvas)
        hover.set_regions([])
        self.canvas._score_images = []
        systems = self.live_systems if self.live_notes is not None else 4
        extra_height = (systems - 4) * 230
        score_title = (
            "Piano recording" if self.live_notes is not None
            else Path(self.score_file).name if self.score_file else "Untitled score"
        )

        page_bottom = 1380 + extra_height
        draw_page_shadow(self.canvas, 70, 22, 1030, page_bottom)
        self.canvas.create_rectangle(
            70, 22, 1030, page_bottom,
            fill="#fdfdfd",
            outline="#e1e6ed",
            width=1,
            tags="blank_score_page",
        )

        self.canvas.create_text(
            550, 76,
            text=score_title,
            font=(UI_FONT, 25, "bold"),
            fill=self.COLORS["ink"],
            tags="blank_score_title",
        )
        self.canvas.create_line(
            125, 145, 975, 145,
            fill="#e8ecf1",
            width=1,
        )

        staff_tops = range(185, 185 + systems * 230, 230)
        for top_y in staff_tops:
            self.draw_piano_system(top_y)
        hover.set_regions([{"bounds": (150 + bar * 202.5, top - 8, 150 + (bar + 1) * 202.5, top + 144)}
                           for top in staff_tops for bar in range(4)])

        self.center_blank_score(page_bottom + 24)
        if self.live_notes is not None:
            for pitch, tick in self.live_notes:
                self.draw_live_note(pitch, tick)

    def center_blank_score(self, page_height):
        width = self.canvas.winfo_width() if self.canvas.winfo_width() > 1 else 1100
        scale = score_display_width(width, self.score_zoom / 100) / 960
        scroll_width = max(width, 960 * scale + 48)
        offset = (scroll_width - 1100 * scale) / 2
        self.blank_scale, self.blank_offset = scale, offset
        self.canvas.scale("all", 0, 0, scale, scale)
        self.canvas.move("all", offset, 0)
        self.canvas.itemconfigure("blank_score_title", font=(UI_FONT, max(8, round(25 * scale)), "bold"))
        hover = get_measure_hover(self.canvas)
        for region in hover.regions:
            x1, y1, x2, y2 = region["bounds"]
            region["bounds"] = (offset + x1 * scale, y1 * scale, offset + x2 * scale, y2 * scale)
        self.canvas.configure(scrollregion=(0, 0, scroll_width, page_height * scale))
        self.canvas.xview_moveto(0)

    def schedule_center_score(self, event):
        if self.live_resize_active:
            if self.resize_finish is not None:
                self.root.after_cancel(self.resize_finish)
                self.resize_finish = self.root.after(120, self.commit_resize_layout)
            return
        if event.width == self.render_width:
            return
        if self.resize_pending is not None:
            self.root.after_cancel(self.resize_pending)
        self.resize_pending = self.root.after(120, self.center_score)

    def begin_live_resize(self, event):
        self.live_resize_active = True
        self.dismiss_workspace_flyouts(event)
        # Keep existing score items while the viewport stretches or clips them.
        if self.resize_finish is not None:
            self.root.after_cancel(self.resize_finish)
            self.resize_finish = None
        if self.resize_pending is not None:
            self.root.after_cancel(self.resize_pending)
            self.resize_pending = None
        if self.pending_raster is not None:
            self.pending_raster[0].cancel()
            self.pending_raster = None
            self.render_width = None

    def finish_live_resize(self):
        self.resize_finish = self.root.after(120, self.commit_resize_layout)

    def commit_resize_layout(self):
        self.resize_finish = None
        self.live_resize_active = False
        if self.canvas.winfo_width() != self.render_width:
            self.center_score()

    def center_score(self, keep_center=None):
        self.resize_pending = None
        self.render_width = self.canvas.winfo_width()
        if self.pending_raster is not None:
            self.pending_raster[0].cancel()
            self.pending_raster = None
        if self.sheet is not None and self.live_notes is None:
            viewport = self.render_width if self.render_width > 1 else 1100
            width = score_display_width(viewport, self.score_zoom / 100)
            cached = getattr(self.canvas, "_score_raster", None)
            if not cached or cached[0] is not self.sheet or cached[1] != width:
                work = self.prepare_score_raster(self.sheet, width)
                self.pending_raster = (work, self.sheet, width, keep_center)
                return
        self.apply_score_layout(keep_center)

    def prepare_score_raster(self, sheet, width):
        if self.raster_executor is None:
            self.raster_executor = ThreadPoolExecutor(max_workers=1)
        return self.raster_executor.submit(prepare_sheet_images, sheet, width)

    def current_score_width(self):
        viewport = self.canvas.winfo_width()
        return score_display_width(viewport if viewport > 1 else 1100, self.score_zoom / 100)

    def apply_score_layout(self, keep_center, prepared=None):
        x, y = self.canvas.xview()[0], self.canvas.yview()[0]
        self.draw_template(prepared)
        if keep_center:
            _, _, extent_x, extent_y = map(float, self.canvas.cget("scrollregion").split())
            x = keep_center[0] - self.canvas.winfo_width() / (2 * extent_x)
            y = keep_center[1] - self.canvas.winfo_height() / (2 * extent_y)
        self.canvas.xview_moveto(x)
        self.canvas.yview_moveto(y)

    def draw_piano_system(self, top_y):
        left = 150
        right = 960
        line_gap = 12

        treble_top = top_y
        bass_top = top_y + 88
        bottom = bass_top + 4 * line_gap

        for staff_top in (treble_top, bass_top):
            for i in range(5):
                y = staff_top + i * line_gap
                self.canvas.create_line(
                    left,
                    y,
                    right,
                    y,
                    fill=self.COLORS["line"],
                    width=1,
                    tags="staff_line",
                )

        if self.live_notes is None:
            for y in (treble_top - line_gap, bottom + line_gap):
                self.canvas.create_line(left + 10, y, left + 32, y, fill="#a9b3c0")

        for i in range(5):
            x = left + i * (right - left) / 4
            self.canvas.create_line(
                x,
                treble_top,
                x,
                bottom,
                fill="#68768a" if i in (0, 4) else "#a9b3c0",
                width=1 if i in (0, 4) else 1,
            )

    def new_sheet(self):
        if self.live_notes is not None:
            self.status.set("Stop recording before starting a new sheet.")
            return
        self.show_score()
        self.close_open_score()
        self.cancel_sheet_load()
        self.import_error.hide()
        self.sheet = None
        self.score_file = None
        self.falling_button.configure(state="disabled")
        self.recognized_score = None
        self.export_recognized_button.pack_forget()
        self.score_name.set("Untitled score")
        self.draw_template()
        self.document_details.set("Blank piano sheet")
        self.document_state.set("NO SCORE")
        self.canvas.yview_moveto(0)
        self.status.set("Open a score, then choose Match music")

    def reset_composition(self):
        if self.live_timer is not None:
            self.root.after_cancel(self.live_timer)
            self.live_timer = None
        self.live_notes = None
        self.live_systems = 4
        self.canvas.delete("score_pointer")
        self.canvas.delete("midi_mark")
        self.new_sheet()

    def open_score(self):
        if self.live_notes is not None:
            self.status.set("Stop recording before opening another score.")
            return
        if self.open_score_panel is not None and self.open_score_panel.winfo_manager():
            self.close_open_score()
            return
        self.show_score()
        if self.piano_panel is not None:
            self.close_piano()
        if self.open_score_panel is None:
            self.open_score_panel = self.create_workspace_flyout("Open score")
            zone = tk.Frame(self.open_score_panel, bg="#edf1f7", padx=24, pady=14,
                            highlightthickness=1, highlightbackground=self.COLORS["border"])
            zone.pack(fill="x", padx=8, pady=(2, 8))
            self.drop_prompt = tk.Label(zone, bg="#edf1f7", fg=self.COLORS["muted"], font=(UI_FONT, 10))
            self.drop_prompt.pack(pady=(0, 6))
            self.add_score_button = ttk.Button(zone, text="Add file", command=self.pick_score_file)
            self.add_score_button.pack()
            self.appearance.style_widget(self.open_score_panel)
        accepts_drop = self.score_drop.enable()
        self.drop_prompt.configure(text="Drop a score, PDF, or image here" if accepts_drop
                                   else "Choose a score, PDF, or image")
        self.show_workspace_flyout(self.open_score_panel)

    def close_open_score(self):
        if self.open_score_panel is not None:
            self.score_drop.disable()
            self.cancel_entry_animation(self.open_score_panel)
            self.open_score_panel.pack_forget()
            self.open_score_panel.place_forget()
            self.update_sidebar_selection()

    def receive_score_drop(self, path):
        if self.open_score_panel is None or not self.open_score_panel.winfo_manager():
            return
        if not path or Path(path).suffix.lower() not in SCORE_SUFFIXES | SCAN_SUFFIXES or not Path(path).is_file():
            self.drop_prompt.configure(text="Drop one score, PDF, or supported image.")
            return
        self.close_open_score()
        self.load_score(path)

    def pick_score_file(self):
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose a score file",
            initialdir=str(Path(__file__).resolve().parent),
            filetypes=[
                ("Scores, PDFs, and images", " ".join(f"*{suffix}" for suffix in sorted(SCORE_SUFFIXES | SCAN_SUFFIXES))),
                ("PDF and image scans", " ".join(f"*{suffix}" for suffix in sorted(SCAN_SUFFIXES))),
                ("All files", "*.*")
            ]
        )

        if path:
            self.close_open_score()
            self.load_score(path)

    def load_score(self, path):
        self.cancel_sheet_load()
        self.import_error.hide()
        self.pending_score = str(Path(path).resolve())
        self.status.set(f"Preparing {Path(path).name}...")
        self.document_state.set("LOADING")
        self.match_button.configure(state="disabled")
        self.falling_button.configure(state="disabled")
        self.loading_overlay.show(path, self.cancel_loading)
        try:
            if Path(path).suffix.lower() in SCAN_SUFFIXES:
                if self.scan_directory is None:
                    self.scan_directory = TemporaryDirectory(prefix="cantatio-scans-")
                output = Path(mkdtemp(dir=self.scan_directory.name)) / "recognized.musicxml"
                self.pending_recognized_score = str(output)
                self.sheet_job = Job("scan", path=self.pending_score, target=self.pending_recognized_score)
            else:
                self.sheet_job = Job("sheet", path=self.pending_score)
        except Exception as error:
            self.fail_score_load(str(error))

    def fail_score_load(self, message):
        filename = Path(self.pending_score).name if self.pending_score else "Selected score"
        self.cancel_sheet_load()
        self.document_state.set("LOAD FAILED")
        self.status.set(f"Could not load score: {message}")
        self.import_error.show(f"{filename}\n\n{message}", self.open_score)

    def cancel_sheet_load(self):
        if self.pending_import is not None:
            self.pending_import[0].cancel()
            self.pending_import = None
        if self.sheet_job is not None:
            self.sheet_job.close()
            self.sheet_job = None
        self.pending_score = None
        self.pending_recognized_score = None
        self.loading_overlay.hide()
        self.match_button.configure(state="normal")
        self.update_falling_button()
        self.document_state.set("READY" if self.sheet else "NO SCORE")

    def cancel_loading(self):
        self.cancel_sheet_load()
        self.status.set("Loading cancelled. Your previous score is unchanged.")

    def escape_loading(self, event=None):
        if self.loading_overlay.active:
            self.cancel_loading()
            return "break"
        if self.information_panel is not None:
            self.close_information()
            return "break"
        if self.match_panel is not None and self.match_panel.winfo_manager():
            self.close_match_panel()
            return "break"
        if self.piano_flyout is not None and self.piano_flyout.winfo_manager():
            self.close_piano()
            return "break"
        if self.open_score_panel is not None and self.open_score_panel.winfo_manager():
            self.close_open_score()
            return "break"

    def poll_sheet(self):
        try:
            if self.pending_import is not None:
                work, sheet, width = self.pending_import
                if work.done() and not self.live_resize_active:
                    current_width = self.current_score_width()
                    if width == current_width:
                        self.finish_score_import(sheet, work.result())
                        self.cancel_sheet_load()
                    else:
                        self.pending_import = (self.prepare_score_raster(sheet, current_width), sheet, current_width)
            elif self.sheet_job is not None:
                for kind, value in self.sheet_job.poll():
                    if kind == "progress":
                        self.loading_overlay.update_progress(value)
                    elif kind == "sheet":
                        if len(value["pages"]) > 1 or self.live_resize_active:
                            width = self.current_score_width()
                            self.pending_import = (self.prepare_score_raster(value, width), value, width)
                        else:
                            self.finish_score_import(value)
                    elif kind == "error":
                        self.fail_score_load(value)
                        break
                if self.sheet_job is not None and self.sheet_job.terminal and self.pending_import is None:
                    self.cancel_sheet_load()
        except Exception as error:
            self.fail_score_load(str(error))
        self.poll_score_raster()
        self.sheet_poll = self.root.after(50, self.poll_sheet)

    def finish_score_import(self, sheet, prepared=None):
        opened_path = self.pending_score
        draw_sheet(self.canvas, sheet, self.COLORS["ink"], zoom=self.score_zoom / 100, prepared=prepared)
        self.canvas.itemconfigure("document_title", fill=self.appearance.palette["text"])
        self.sheet = sheet
        self.recognized_score = self.pending_recognized_score
        self.score_file = self.recognized_score or self.pending_score
        self.remember_score(opened_path)
        self.library_status.set(f"{Path(opened_path).name} is ready. Choose a mode.")
        self.score_name.set(Path(self.pending_score).name)
        pages = len(sheet["pages"])
        self.document_details.set(
            f"{pages} page{'s' if pages != 1 else ''} | {sheet['note_count']} notes | Engraved score")
        if self.recognized_score:
            self.export_recognized_button.pack(fill="x", pady=(8, 0))
            self.status.set("Scan converted. Review the recognized notes before matching.")
        else:
            self.export_recognized_button.pack_forget()
            self.status.set("Score ready. Start matching when you're ready.")

    def poll_score_raster(self):
        if self.live_resize_active or self.pending_raster is None:
            return
        work, sheet, width, keep_center = self.pending_raster
        if not work.done():
            return
        self.pending_raster = None
        if (sheet is not self.sheet or self.live_notes is not None
                or width != self.current_score_width()):
            return
        try:
            self.apply_score_layout(keep_center, work.result())
        except Exception as error:
            self.status.set(f"Could not redraw the score: {error}")

    def close_sheet_loader(self, event):
        if event.widget is self.root:
            self.chrome.cancel_resize()
            if self.resize_finish is not None:
                self.root.after_cancel(self.resize_finish)
            if self.raster_executor is not None:
                self.raster_executor.shutdown(wait=False, cancel_futures=True)
            self.score_drop.disable()
            for job in self.entry_animations.values():
                self.root.after_cancel(job)
            self.entry_animations.clear()
            if self.live_timer is not None:
                self.root.after_cancel(self.live_timer)
            if self.resize_pending is not None:
                self.root.after_cancel(self.resize_pending)
            self.root.after_cancel(self.sheet_poll)
            if self.sheet_job is not None:
                self.sheet_job.close()
                self.sheet_job = None
            if self.piano_directory is not None:
                self.piano_directory.cleanup()
            if self.scan_directory is not None:
                self.scan_directory.cleanup()

    def show_page(self, name):
        if name != "score":
            self.close_open_score()
        if name == "settings" and self.piano_panel is not None:
            self.close_piano()
        if self.active_page == "match" and name != "match" and self.match_window is not None:
            self.match_window.stop()
            self.close_match_panel()
            self.canvas.delete("score_pointer")
            self.canvas.delete("midi_mark")
            self.canvas.score_mark_items = {}
        page = self.settings_page if name == "settings" else self.content
        for other in (self.content, self.settings_page):
            if other is not None and other is not page:
                self.cancel_entry_animation(other)
                other.pack_forget()
        if not page.winfo_manager():
            page.pack(fill="both", expand=True)
            if name == "settings":
                self.animate_entry(page, lambda offset: page.pack_configure(pady=(offset, 0)))
        if name == "match":
            self.match_window.redraw_pointer(follow=True)
        if self.active_page != name:
            self.active_page = name
            self.update_sidebar_selection()

    def update_sidebar_selection(self):
        selected = self.page_buttons.get(self.active_page)
        for panel, anchor, _ in self.workspace_flyouts():
            if panel is not None and panel.winfo_manager():
                selected = anchor
                break
        for button in (self.match_button, self.piano_button, self.open_button, self.settings_button):
            style = "Session.Nav.TButton" if button in (self.match_button, self.piano_button) else "Nav.TButton"
            if button is selected:
                style = f"Selected.{style}"
            if button._cantatio_base_button_style != style:
                button._cantatio_base_button_style = style
                self.appearance.style_widget(button)
                self.sidebar_icon_updates[button](self.appearance.palette)

    def show_score(self):
        self.show_page("score")

    def update_falling_button(self):
        practice = (self.sheet or {}).get("practice", {})
        ready = practice.get("notes") and practice.get("systems") and self.live_notes is None
        self.falling_button.configure(state="normal" if ready else "disabled")

    def open_falling_notes(self):
        from falling_notes import FallingNotes
        self.show_score()
        self.close_open_score()
        if self.piano_panel is not None:
            self.close_piano()
            self.piano_panel.close_midi()
        if self.falling_panel is not None and self.falling_panel.winfo_exists():
            self.falling_panel.destroy()
        self.falling_panel = FallingNotes(self.workspace, self.sheet, self.play_piano_sound)
        self.document_sidebar.pack_forget()
        self.workspace_scrollbar.pack_forget()
        self.workspace_horizontal.pack_forget()
        self.workspace_viewport.pack_forget()
        self.falling_panel.pack(fill="both", expand=True)

    def open_settings(self):
        from_home = self.home.winfo_manager() == "pack"
        if from_home:
            self.settings_return = "home"
            self.home.pack_forget()
            self.page_host.pack(side="left", fill="both", expand=True)
        elif self.active_page != "settings":
            self.settings_return = self.active_page
        if self.settings_page is None or not self.settings_page.winfo_exists():
            self.settings_page = self.appearance.build_settings(
                self.page_host, on_done=self.return_from_settings)
        self.show_page("settings")

    def return_from_settings(self):
        if self.settings_return == "home":
            self.show_library()
        else:
            self.show_page(self.settings_return)

    def open_match_workspace(self):
        if self.sheet_job is not None or self.live_notes is not None:
            return
        if self.match_panel is not None and self.match_panel.winfo_manager():
            self.close_match_panel()
            return
        if self.piano_panel is not None:
            self.close_piano()
            self.piano_panel.close_midi()
        from matching_ui import MatchWorkspace
        if self.match_panel is None:
            self.match_panel = self.create_workspace_flyout("Practice mode")
            self.match_window = MatchWorkspace(self.match_panel, self.score_file, score_canvas=self.canvas,
                                               play_sound=self.play_piano_sound)
            self.match_window.pack(fill="both", expand=True)
            self.appearance.style_widget(self.match_panel)
        elif self.score_file != self.match_window.score_file:
            self.match_window.load_score(self.score_file)
        self.show_page("match")
        self.show_workspace_flyout(self.match_panel)

    def close_match_panel(self):
        self.cancel_entry_animation(self.match_panel)
        self.match_panel.pack_forget()
        self.match_panel.place_forget()
        self.update_sidebar_selection()

    def create_workspace_flyout(self, title):
        panel = ttk.Frame(self.workspace, style="Flyout.TFrame", padding=5)
        panel.bind("<Configure>", self.reposition_workspace_flyouts, add=True)
        header = ttk.Frame(panel)
        panel.header_label = ttk.Label(header, text=title, font=(UI_FONT, 10, "bold"))
        header.configure(height=panel.header_label.winfo_reqheight() + 8)
        header.pack(fill="x")
        panel.header_label.place(x=10, rely=.5, anchor="w")
        panel.lift()
        return panel

    def show_workspace_flyout(self, panel):
        self.cancel_entry_animation(panel)
        panel.place_forget()
        panel.pack(side="left", fill="y", before=self.workspace_viewport)
        panel.configure(width=440)
        panel.pack_propagate(False)
        self.update_sidebar_selection()
        panel.header_label.place_configure(x=10)

    def finish_showing_flyout(self, panel):
        self.entry_animations.pop(panel, None)
        if not panel.winfo_manager():
            return
        self.place_workspace_flyout(panel)
        self.animate_entry(panel, lambda offset: panel.header_label.place_configure(x=10 + offset))

    def cancel_entry_animation(self, widget):
        job = self.entry_animations.pop(widget, None)
        if job is not None:
            self.root.after_cancel(job)

    def animate_entry(self, widget, update_position):
        self.cancel_entry_animation(widget)
        start = monotonic()
        last_offset = None

        def frame():
            nonlocal last_offset
            remaining = max(0, 1 - (monotonic() - start) / 0.12)
            offset = round(9 * remaining ** 3)
            if offset != last_offset:
                update_position(offset)
                last_offset = offset
            if offset:
                self.entry_animations[widget] = self.root.after(15, frame)
            else:
                self.entry_animations.pop(widget, None)

        frame()

    def workspace_flyouts(self):
        return (
            (self.match_panel, self.match_button, self.close_match_panel),
            (self.piano_flyout, self.piano_button, self.close_piano),
            (self.open_score_panel, self.open_button, self.close_open_score),
        )

    def dismiss_workspace_flyouts(self, event):
        if self.information_panel is not None:
            target = event.widget
            while target is not None:
                if target in (self.information_panel, self.information_button):
                    return
                target = target.master
            self.close_information()

    def reposition_workspace_flyouts(self, event):
        return

    def place_workspace_flyout(self, panel):
        margin = 8
        requested_width = panel.winfo_reqwidth()
        available = max(1, self.canvas.winfo_width() - 2 * margin)
        bounds = (margin, margin, available if requested_width > available else "")
        if getattr(panel, "_flyout_bounds", None) != bounds or not panel.winfo_manager():
            panel.place(x=bounds[0], y=bounds[1], width=bounds[2])
            panel._flyout_bounds = bounds

    def toggle_piano(self):
        from piano import PianoPanel

        if self.piano_flyout is not None and self.piano_flyout.winfo_manager():
            self.close_piano()
            return
        self.show_score()
        self.close_open_score()
        first_open = self.piano_panel is None
        if first_open:
            self.piano_flyout = self.create_workspace_flyout("Compose Music")
            self.piano_panel = PianoPanel(self.piano_flyout, self.begin_live_piano, self.add_live_note,
                                          self.load_piano_recording, self.save_sheet,
                                          play_sound=self.play_piano_sound,
                                          on_clean_slate=self.reset_composition)
            self.piano_panel.pack(fill="both", expand=True)
            self.appearance.style_widget(self.piano_flyout)
        if not self.piano_panel.midi_devices_scanned or (
                self.piano_panel.midi_preference and self.piano_panel.midi_port is None):
            self.piano_panel.refresh_midi(auto_connect=not self.piano_panel.midi_devices_scanned)
        if self.piano_panel.midi_port is not None and not self.piano_panel.recording:
            self.piano_panel.auto_record = True
        self.show_workspace_flyout(self.piano_flyout)
        focus = self.root.tk.call("focus")
        if not focus or self.root.tk.call("winfo", "class", focus) in {
                "Entry", "TEntry", "Spinbox", "TSpinbox", "Text", "TCombobox"}:
            self.canvas.focus_set()

    def close_piano(self):
        self.piano_panel.auto_record = False
        self.piano_panel.cancel_midi_scan()
        self.cancel_entry_animation(self.piano_flyout)
        self.piano_flyout.pack_forget()
        self.piano_flyout.place_forget()
        self.update_sidebar_selection()

    def begin_live_piano(self):
        self.show_score()
        self.cancel_sheet_load()
        self.live_notes = []
        self.falling_button.configure(state="disabled")
        self.live_systems = 4
        self.pre_recording_labels = (self.score_name.get(), self.document_details.get(),
                                     self.document_state.get())
        self.score_name.set("Piano recording")
        self.document_details.set(f"{self.piano_panel.take_bpm} BPM")
        self.document_state.set("RECORDING")
        self.draw_template()
        self.canvas.yview_moveto(0)
        self.advance_live_piano()

    def live_position(self, tick):
        from piano import MEASURE

        system, position = divmod(tick, 4 * MEASURE)
        x = 150 + 12 + position * (810 - 16) / (4 * MEASURE)
        return self.blank_offset + x * self.blank_scale, 185 + int(system) * 230

    def ensure_live_system(self, tick):
        from piano import MEASURE

        needed = int(tick // (4 * MEASURE)) + 1
        if needed > self.live_systems:
            self.live_systems = needed
            self.draw_template()

    def add_live_note(self, pitch, tick):
        self.ensure_live_system(tick)
        self.live_notes.append((pitch, tick))
        self.draw_live_note(pitch, tick)

    def draw_live_note(self, pitch, tick):
        from piano import PITCHES

        scale = self.blank_scale
        x, top = self.live_position(tick)
        staff = top + (88 if pitch < 60 else 0)
        step = (0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6)[pitch % 12] + 7 * (pitch // 12)
        y = staff + ((45 if pitch >= 60 else 33) - step) * 6
        ink = self.COLORS["ink"]
        for line in range(-12, int(y - staff) - 1, -12) if y < staff else range(60, int(y - staff) + 1, 12):
            self.canvas.create_line(x - 10 * scale, (staff + line) * scale,
                                    x + 10 * scale, (staff + line) * scale, fill=ink)
        stem_up = y > staff + 24
        sharp = "#" in PITCHES[pitch % 12]
        key = (stem_up, sharp)
        if key not in self.live_note_images:
            from PIL import ImageTk

            self.live_note_images[key] = ImageTk.PhotoImage(
                live_note_image(scale, stem_up=stem_up, sharp=sharp, ink=ink), master=self.canvas)
        self.canvas.create_image(x, y * scale, image=self.live_note_images[key], tags="live_note")
        self.canvas.tag_raise("score_pointer")

    def advance_live_piano(self):
        tick = max(0, monotonic() - self.piano_panel.origin) * self.piano_panel.take_bpm / 15
        self.ensure_live_system(tick)
        x, top = self.live_position(tick)
        scale = self.blank_scale
        self.canvas.delete("score_pointer")
        self.canvas.create_line(x, (top - 10) * scale, x, (top + 146) * scale,
                                width=max(2, round(18 * scale)), fill="#c0cbdf", stipple="gray25",
                                tags="score_pointer")
        if self.canvas.winfo_ismapped():
            _, _, width, height = map(float, self.canvas.cget("scrollregion").split())
            if not self.canvas.canvasx(0) <= x <= self.canvas.canvasx(self.canvas.winfo_width()):
                self.canvas.xview_moveto((x - self.canvas.winfo_width() / 3) / width)
            if not self.canvas.canvasy(0) <= (top + 68) * scale <= self.canvas.canvasy(self.canvas.winfo_height()):
                self.canvas.yview_moveto((top - 32) * scale / height)
        self.live_timer = self.root.after(30, self.advance_live_piano)

    def load_piano_recording(self, data):
        if self.live_timer is not None:
            self.root.after_cancel(self.live_timer)
            self.live_timer = None
        self.live_notes = None
        for label, previous in zip((self.score_name, self.document_details, self.document_state),
                                   self.pre_recording_labels):
            label.set(previous)
        self.update_falling_button()
        self.canvas.delete("score_pointer")
        if data is None:
            self.draw_template()
            return
        try:
            if self.piano_directory is None:
                self.piano_directory = TemporaryDirectory(prefix="cantatio-piano-")
            self.piano_take += 1
            path = Path(self.piano_directory.name) / f"Piano recording {self.piano_take}.musicxml"
            path.write_bytes(data)
        except OSError as error:
            self.status.set(f"Could not preview the recording: {error}")
            return
        self.show_score()
        self.load_score(path)

    def save_recognized_score(self):
        if self.recognized_score is None:
            return
        try:
            data = Path(self.recognized_score).read_bytes()
        except OSError as error:
            messagebox.showerror("Could not read MusicXML", str(error), parent=self.root)
            return
        self.save_sheet(data, f"{Path(self.score_name.get()).stem}.musicxml")

    def save_sheet(self, data, initialfile="Piano recording.musicxml"):
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Save MusicXML", initialfile=initialfile,
            defaultextension=".musicxml", filetypes=[("MusicXML score", "*.musicxml *.xml")],
        )
        if not filename:
            return
        target = Path(filename)
        temporary = None
        try:
            with NamedTemporaryFile(dir=target.parent, delete=False) as output:
                temporary = Path(output.name)
                output.write(data)
            temporary.replace(target)
            temporary = None
            self.status.set(f"Saved {target.name}")
        except OSError as error:
            messagebox.showerror("Could not save MusicXML", str(error), parent=self.root)
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)


if __name__ == "__main__":
    import multiprocessing
    from startup import launch
    multiprocessing.freeze_support()
    launch(MusicApp)
