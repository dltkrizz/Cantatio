if __name__ == "__main__":
    import os as _os
    import subprocess as _subprocess
    import sys as _sys
    from pathlib import Path as _Path
    _base = _Path(__file__).resolve().parent
    for _venv in (".venv312", ".venv-midi"):
        _py = _base / _venv / "Scripts" / "python.exe"
        if _py.is_file():
            if _Path(_sys.executable).resolve() != _py.resolve() and not _os.environ.get("CANTATIO_RELAUNCHED"):
                _env = dict(_os.environ, CANTATIO_RELAUNCHED="1")
                raise SystemExit(_subprocess.call([str(_py), str(_Path(__file__).resolve()), *_sys.argv[1:]], env=_env))
            break
    if "--tkinter" not in _sys.argv:
        import multiprocessing as _mp
        _mp.freeze_support()
        if str(_base) not in _sys.path:
            _sys.path.insert(0, str(_base))
        if "--mobile" in _sys.argv:
            from cantatio_web import launch_mobile_server as _launch_mobile
            _launch_mobile()
        else:
            from cantatio_web import launch as _launch_web
            _launch_web()
        raise SystemExit(0)

from ui_fonts import UI_FONT
from bisect import bisect_left
from concurrent.futures import ThreadPoolExecutor
import json
import os
from queue import Empty, SimpleQueue
import threading
import tkinter as tk
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory, mkdtemp
from time import monotonic
from tkinter import filedialog, font as tkfont, messagebox, ttk
from canvas_scroll import bind_mousewheel
from library_thumbnails import (
    THUMB_HEIGHT,
    THUMB_WIDTH,
    load_cached_thumbnail,
    placeholder_thumbnail,
    render_first_page_thumbnail,
    save_thumbnail_from_png,
    thumbnail_cache_path,
)
from matching_engine import Job, SCORE_SUFFIXES
from file_drop import FileDrop
from score_recognition import SCAN_SUFFIXES
from sheet_music import draw_page_shadow, draw_sheet, live_note_image, prepare_sheet_images, score_display_width
from measure_hover import get_measure_hover
from logo_font import logo_font
from ui_components import LoadingOverlay, ImportErrorBanner, configure_theme, localized_label
from theme_icons import compose_preview, rounded_plus_button, sidebar_icon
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
        self.last_composed_path = None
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
        self.library_dropdown = None
        self.library_dropdown_path = None
        self.library_dropdown_anchor = None
        self.library_dropdown_row = None
        self.library_dropdown_section = None
        self.library_dropdown_icons = {}
        self.library_dropdown_job = None
        self.library_pointer_job = None
        self.hovered_library_card = None
        self.composed_files = []
        self.library_home_icons = {}
        self.library_cards = {}
        self.library_thumbnails = {}
        self.library_thumbnail_images = {}
        self.placeholder_thumbnails = {}
        self.thumbnail_queue = None
        self.thumbnail_results = SimpleQueue()
        self.thumbnail_stop = threading.Event()
        self.thumbnail_worker = None
        self.pending_thumbnails = set()
        self.pending_library_mode = None
        self.opened_score_path = None
        self.library_columns = 0
        self._library_canvas_width = None
        self._card_font_cache = {}
        self._card_title_cache = {}
        self.sidebar_resize_handles = {}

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
        title = self.logo_label = tk.Label(
            bar, text="cantatio.", bg=self.COLORS["ink"], fg="white",
            font=logo_font(self.root, -44), padx=12, pady=0,
            borderwidth=0, highlightthickness=0, cursor="hand2",
        )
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
        title.bind("<ButtonPress-1>", lambda _: self.show_library(), add=True)
        self.close_title_button = self.create_title_button(bar, "×", self.root.destroy, close=True)
        self.title_inset = 5
        self.create_title_button(bar, "□", self.toggle_maximize)
        self.create_title_button(bar, "−", self.chrome.minimize)

        self.root.bind("<Control-o>", lambda _: self.open_library_file() if self.home.winfo_manager() else self.open_score())
        self.root.bind("<Control-comma>", lambda _: self.open_settings())
        self.root.bind("<Escape>", self.escape_loading, add=True)
        self.root.bind("<Delete>", self.delete_selected_library_file, add=True)
        self.root.bind("<F11>", self.toggle_fullscreen)
        bar.bind("<Configure>", self.fit_title_controls, add=True)
        self.information_button = ttk.Button(bar, text="Information", style="Compact.TButton",
                                             command=self.show_information)
        self.information_button.pack(side="right", padx=8)
        self.information_button.bind("<Configure>", self.place_information, add=True)
        self.root.bind("<Configure>", self.place_information, add=True)
        self.root.bind("<Configure>", self.on_root_configure, add=True)
        ttk.Button(bar, text="Settings", style="Compact.TButton",
                   command=self.open_settings).pack(side="right", padx=4)
        self.home_button = ttk.Button(bar, text="Home", style="Compact.TButton",
                                      command=self.show_library)
        self.home_button.pack(side="right", padx=4)

    def on_root_configure(self, event=None):
        return

    def create_library_home(self, body):
        self.library_file = Path.home() / ".cantatio-library.json"
        self.thumbnail_cache_dir = self.library_file.parent / ".cantatio-thumbnails"
        self.compositions_dir = self.library_file.parent / ".cantatio-compositions"
        self.library_metadata = None
        self.composed_files = []
        try:
            saved = json.loads(self.library_file.read_text(encoding="utf-8"))
            raw_composed = []
            if isinstance(saved, dict):
                self.library_metadata = saved
                raw_composed = saved.get("composed", [])
                saved = saved.get("files", [])
            composed_set = set()
            for p in raw_composed:
                if isinstance(p, str) and not self.is_temporary_composition(p):
                    norm = str(Path(p))
                    if norm not in composed_set:
                        composed_set.add(norm)
                        self.composed_files.append(norm)
            self.recent_files = []
            for p in saved:
                if not isinstance(p, str) or self.is_temporary_composition(p):
                    continue
                norm = str(Path(p))
                if self.is_composed_file(norm):
                    if norm not in composed_set:
                        composed_set.add(norm)
                        self.composed_files.append(norm)
                elif norm not in composed_set:
                    self.recent_files.append(norm)
        except (OSError, ValueError, TypeError):
            self.recent_files = []
            self.composed_files = []
        self.sidebar.pack_forget()
        if self.sidebar in self.sidebar_resize_handles:
            self.sidebar_resize_handles[self.sidebar].pack_forget()
        self.page_host.pack_forget()
        self.document_sidebar.pack_forget()
        self.home = tk.Frame(body, bg=self.COLORS["workspace"])
        self.home.pack(fill="both", expand=True)
        self.home.grid_columnconfigure(0, weight=3, minsize=460)
        self.home.grid_columnconfigure(1, weight=1, minsize=260)
        self.home.grid_rowconfigure(0, weight=1)

        left = tk.Frame(self.home, bg="white", padx=28, pady=24)
        left.grid(row=0, column=0, sticky="nsew")
        header_row = tk.Frame(left, bg="white")
        header_row.pack(fill="x")
        title_box = tk.Frame(header_row, bg="white")
        title_box.pack(side="left", fill="x", expand=True)
        title_line = tk.Frame(title_box, bg="white")
        title_line.pack(anchor="w")
        tk.Label(title_line, text="Your library", bg="white", fg=self.COLORS["ink"],
                 font=(UI_FONT, 22, "bold")).pack(side="left")
        self.library_count_badge = tk.Label(
            title_line, text="", bg="#e8f5ef", fg="#208369",
            font=(UI_FONT, 8, "bold"), padx=8, pady=2,
        )
        tk.Label(title_box, text="Click a score preview to choose Practice mode or Falling notes.",
                 bg="white", fg=self.COLORS["muted"], font=(UI_FONT, 10),
                 wraplength=540, justify="left").pack(anchor="w", pady=(4, 0))
        self.open_library_hovered = False
        self.open_library_button = tk.Button(
            header_row,
            text="",
            command=self.open_library_file,
            borderwidth=0,
            highlightthickness=0,
            relief="flat",
            overrelief="flat",
            cursor="hand2",
            padx=0,
            pady=0,
        )
        self.open_library_button.pack(side="right", anchor="n", padx=(12, 0), pady=2)

        def set_open_hover(value):
            if self.open_library_hovered != value:
                self.open_library_hovered = value
                self.paint_open_library_button(self.appearance.palette)

        self.open_library_button.bind("<Enter>", lambda _: set_open_hover(True), add=True)
        self.open_library_button.bind("<Leave>", lambda _: set_open_hover(False), add=True)

        self.library_header_divider = tk.Frame(left, height=1, bg=self.COLORS["border"], highlightthickness=0)
        self.library_header_divider.pack(fill="x", pady=(16, 12))

        scroller = tk.Frame(left, bg="white", highlightthickness=0)
        scroller.pack(fill="both", expand=True)
        self.library_scrollbar = ttk.Scrollbar(scroller, orient="vertical",
                                               style="Workspace.Vertical.TScrollbar")
        self.library_canvas = tk.Canvas(scroller, bg="white", highlightthickness=0, yscrollincrement=24)
        self.library_canvas.pack(side="left", fill="both", expand=True)
        self.library_scrollbar.configure(command=self.library_canvas.yview)
        self.recent_list = tk.Frame(self.library_canvas, bg="white")
        self.recent_list_window = self.library_canvas.create_window(
            (0, 0), window=self.recent_list, anchor="nw"
        )
        self.recent_heading = tk.Label(
            self.recent_list, text="RECENTLY OPENED", bg="white", fg=self.COLORS["muted"],
            font=(UI_FONT, 9, "bold"),
        )
        self.recent_heading.pack(anchor="w", pady=(0, 12))
        self.recent_grid = tk.Frame(self.recent_list, bg="white")
        self.recent_grid.pack(fill="x")

        self.composed_divider = tk.Frame(self.recent_list, height=1, bg=self.COLORS["border"], highlightthickness=0)
        self.composed_divider.pack(fill="x", pady=(10, 14))
        self.composed_heading = tk.Label(
            self.recent_list, text="COMPOSED MUSIC", bg="white", fg=self.COLORS["muted"],
            font=(UI_FONT, 9, "bold"),
        )
        self.composed_heading.pack(anchor="w", pady=(0, 12))
        self.composed_grid = tk.Frame(self.recent_list, bg="white")
        self.composed_grid.pack(fill="x")

        def sync_library_scroll(first, last):
            self.library_scrollbar.set(first, last)
            if float(first) <= 0 and float(last) >= 1:
                if self.library_scrollbar.winfo_manager():
                    self.library_scrollbar.pack_forget()
            elif not self.library_scrollbar.winfo_manager():
                self.library_scrollbar.pack(side="right", fill="y", before=self.library_canvas)

        def on_library_canvas_configure(event):
            if event.widget is not self.library_canvas:
                return
            width = max(1, event.width)
            if width != self._library_canvas_width:
                self._library_canvas_width = width
                self.library_canvas.itemconfigure(self.recent_list_window, width=width)
                self.layout_library_cards(width)
                self.update_library_scrollregion()

        self.library_canvas.configure(yscrollcommand=sync_library_scroll)
        self.library_canvas.bind("<Configure>", on_library_canvas_configure, add=True)
        self.library_canvas.bind("<Leave>", self.on_library_canvas_leave, add=True)
        self.recent_list.bind("<Configure>", lambda _: self.update_library_scrollregion(), add=True)
        bind_mousewheel(self.library_canvas, on_scroll=lambda: self.set_hovered_library_card(None))
        self.bind_library_wheel(self.recent_list)

        self.library_status = tk.StringVar(value="")
        localized_label(left, self.library_status, wraplength=540, justify="left").pack(anchor="w", pady=(10, 0))

        right = tk.Frame(self.home, bg=self.COLORS["workspace"], padx=24, pady=24)
        right.grid(row=0, column=1, sticky="nsew")
        tk.Label(right, text="Compose mode", bg=self.COLORS["workspace"], fg=self.COLORS["ink"],
                 font=(UI_FONT, 20, "bold")).pack(anchor="w")
        tk.Label(right, text="Record piano notes on a blank sheet and export them to MusicXML.",
                 bg=self.COLORS["workspace"], fg=self.COLORS["muted"],
                 wraplength=240, justify="left").pack(anchor="w", pady=(4, 16))

        self.home_compose_card = tk.Frame(
            right, bg="white", padx=16, pady=16,
            highlightthickness=1, highlightbackground=self.COLORS["border"],
            cursor="hand2",
        )
        self.home_compose_card.pack(fill="both", expand=True)

        self.home_compose_art = tk.Label(self.home_compose_card, bg="white", borderwidth=0,
                                         highlightthickness=0, cursor="hand2")
        self.home_compose_art.pack(pady=(2, 14))

        tk.Label(self.home_compose_card, text="Start from a blank piano sheet", bg="white",
                 fg=self.COLORS["ink"], font=(UI_FONT, 11, "bold"),
                 wraplength=220, justify="left").pack(anchor="w", pady=(0, 8))

        highlights = (
            "Play with a MIDI or computer keyboard",
            "Live notation on a 4/4 piano sheet",
            "Save and export your take as MusicXML",
        )
        for line in highlights:
            tk.Label(self.home_compose_card, text=f"•  {line}", bg="white",
                     fg=self.COLORS["muted"], font=(UI_FONT, 9),
                     wraplength=220, justify="left").pack(anchor="w", pady=2)

        self.home_compose = ttk.Button(self.home_compose_card, text="Compose Music", style="ComposeMode.TButton",
                                       command=self.start_compose)
        self.home_compose.pack(side="bottom", fill="x", pady=(16, 0))

        self.home_compose_art.bind("<ButtonPress-1>", lambda _: self.start_compose(), add=True)

        self.appearance.subscribe(self.home, self.paint_library_chrome)
        self.appearance.style_widget(self.home)
        self.paint_library_chrome(self.appearance.palette)
        self.refresh_recent_files()

    def paint_open_library_button(self, palette):
        if not hasattr(self, "open_library_button") or not self.open_library_button.winfo_exists():
            return
        outer = palette["surface"]
        base_fill = palette["accent"]
        fg = palette["accent_text"]
        if self.open_library_hovered:
            rgb = tuple(int(base_fill[i:i + 2], 16) for i in (1, 3, 5))
            mix = 255 if self.appearance.name != "Light" else 255
            delta = 0.16 if self.appearance.name == "Light" else 0.18
            fill = "#" + "".join(f"{min(255, round(c + (mix - c) * delta)):02x}" for c in rgb)
        else:
            fill = base_fill
        key = ("plus_square", outer, fill, fg)
        if key not in self.library_home_icons:
            self.library_home_icons[key] = rounded_plus_button(self.root, outer, fill, fg, size=42, radius=10)
        icon = self.library_home_icons[key]
        self.open_library_button.configure(
            image=icon,
            bg=outer,
            activebackground=outer,
        )

    def paint_library_chrome(self, palette):
        if not hasattr(self, "home") or not self.home.winfo_exists():
            return
        self.library_header_divider.configure(bg=palette["border"])
        self.composed_divider.configure(bg=palette["border"])
        self.library_count_badge.configure(bg=palette["badge"], fg=palette["badge_text"])
        self.home_compose_card.configure(bg=palette["surface"], highlightbackground=palette["border"])
        self.home_compose_art.configure(bg=palette["surface"])
        art_key = ("compose_art", self.appearance.name)
        if art_key not in self.library_home_icons:
            self.library_home_icons[art_key] = compose_preview(self.root, palette)
        self.home_compose_art.configure(image=self.library_home_icons[art_key])
        self.paint_open_library_button(palette)
        style = ttk.Style(self.root)
        compose_fg = style.lookup("ComposeMode.TButton", "foreground") or palette["text"]
        icon_key = ("piano", compose_fg)
        if icon_key not in self.library_home_icons:
            self.library_home_icons[icon_key] = sidebar_icon(self.root, "piano", compose_fg)
        self.home_compose.configure(image=self.library_home_icons[icon_key], compound="left")
        self.paint_library_cards(palette)

    def update_library_scrollregion(self):
        if not hasattr(self, "library_canvas"):
            return
        width = max(1, self.library_canvas.winfo_width())
        height = max(1, self.recent_list.winfo_reqheight())
        region = (0, 0, width, height)
        if self.library_canvas.cget("scrollregion") != " ".join(map(str, region)):
            self.library_canvas.configure(scrollregion=region)

    def bind_library_wheel(self, widget):
        tags = widget.bindtags()
        canvas_tag = str(self.library_canvas)
        if canvas_tag not in tags:
            widget.bindtags((*tags, canvas_tag))
        for child in widget.winfo_children():
            self.bind_library_wheel(child)

    @staticmethod
    def is_temporary_composition(path):
        return any(parent.name.startswith("cantatio-piano-") for parent in Path(path).parents)

    def is_composed_file(self, path):
        if not path:
            return False
        resolved = str(Path(path).resolve())
        if resolved in self.composed_files or path in self.composed_files:
            return True
        try:
            return self.compositions_dir.resolve() in Path(resolved).parents
        except OSError:
            return False

    def persist_recent_files(self):
        temporary = None
        try:
            temporary = self.library_file.with_name(f".{self.library_file.name}.{os.getpid()}.tmp")
            if self.library_metadata is None and not self.composed_files:
                data = self.recent_files
            else:
                data = {**(self.library_metadata or {}), "files": self.recent_files}
                if self.composed_files or (self.library_metadata and "composed" in self.library_metadata):
                    data["composed"] = self.composed_files
            temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2), encoding="utf-8")
            temporary.replace(self.library_file)
            temporary = None
            return True
        except OSError:
            self.library_status.set("Could not save changes to your library.")
            return False
        finally:
            if temporary is not None:
                temporary.unlink(missing_ok=True)

    def library_placeholder_image(self, suffix):
        key = suffix.lower()
        if key not in self.placeholder_thumbnails:
            from PIL import ImageTk

            image = placeholder_thumbnail(THUMB_WIDTH, THUMB_HEIGHT, suffix=key)
            self.placeholder_thumbnails[key] = ImageTk.PhotoImage(image, master=self.root)
        return self.placeholder_thumbnails[key]

    def library_thumbnail_photo(self, path):
        if path in self.library_thumbnail_images:
            return self.library_thumbnail_images[path]
        image = self.library_thumbnails.get(path)
        if image is None:
            image = load_cached_thumbnail(path, self.thumbnail_cache_dir)
            if image is not None:
                self.library_thumbnails[path] = image
        if image is not None:
            from PIL import ImageTk

            photo = ImageTk.PhotoImage(image, master=self.root)
            self.library_thumbnail_images[path] = photo
            return photo
        self.request_library_thumbnail(path)
        return self.library_placeholder_image(Path(path).suffix)

    def request_library_thumbnail(self, path):
        if path in self.pending_thumbnails or path in self.library_thumbnails:
            return
        self.pending_thumbnails.add(path)
        if self.thumbnail_worker is None:
            self.thumbnail_queue = SimpleQueue()
            queue = self.thumbnail_queue
            results = self.thumbnail_results
            stop = self.thumbnail_stop

            def run_thumbnails():
                while not stop.is_set():
                    item = queue.get()
                    if item is None or stop.is_set():
                        break
                    target_path, cache_dir = item
                    try:
                        image = render_first_page_thumbnail(target_path, cache_dir, THUMB_WIDTH, THUMB_HEIGHT)
                    except Exception:
                        image = None
                    if not stop.is_set():
                        results.put((target_path, image))

            self.thumbnail_worker = threading.Thread(target=run_thumbnails, daemon=True)
            self.thumbnail_worker.start()
        self.thumbnail_queue.put((path, self.thumbnail_cache_dir))

    def set_library_thumbnail(self, path, image):
        from PIL import ImageTk

        self.library_thumbnails[path] = image
        photo = ImageTk.PhotoImage(image, master=self.root)
        self.library_thumbnail_images[path] = photo
        card = self.library_cards.get(path)
        if card is not None and card["preview"].winfo_exists():
            card["preview"].configure(image=photo)

    def poll_library_thumbnails(self):
        while True:
            try:
                path, image = self.thumbnail_results.get_nowait()
            except Empty:
                break
            self.pending_thumbnails.discard(path)
            if image is not None:
                self.set_library_thumbnail(path, image)

    @staticmethod
    def fit_card_title(text, font_obj, max_width, max_lines=2):
        """Wrap text into at most max_lines within max_width, adding an ellipsis if truncated."""
        if font_obj.measure(text) <= max_width:
            return text
        lines = []
        remaining = text.strip()
        while remaining and len(lines) < max_lines:
            if len(lines) == max_lines - 1:
                if font_obj.measure(remaining) <= max_width:
                    lines.append(remaining)
                else:
                    cut = remaining
                    while cut and font_obj.measure(cut.rstrip() + "…") > max_width:
                        cut = cut[:-1]
                    lines.append((cut.rstrip() or remaining[:1]) + "…")
                remaining = ""
                break
            if font_obj.measure(remaining) <= max_width:
                lines.append(remaining)
                remaining = ""
                break
            # Find the longest prefix that fits on this line, preferring a space break.
            end = len(remaining)
            while end > 1 and font_obj.measure(remaining[:end]) > max_width:
                end -= 1
            split = remaining.rfind(" ", 1, end + 1)
            if split > 0:
                lines.append(remaining[:split].rstrip())
                remaining = remaining[split:].lstrip()
            else:
                lines.append(remaining[:end])
                remaining = remaining[end:].lstrip()
        return "\n".join(lines)

    def _card_font_metrics(self, font_spec):
        cached = self._card_font_cache.get(font_spec)
        if cached is None:
            font_obj = tkfont.Font(root=self.root, font=font_spec)
            cached = (font_obj, font_obj.metrics("linespace") * 2 + 2)
            self._card_font_cache[font_spec] = cached
        return cached

    def set_hovered_library_card(self, path):
        if self.hovered_library_card == path:
            return
        previous_path = self.hovered_library_card
        self.hovered_library_card = path
        for target_path in (previous_path, path):
            if target_path is None:
                continue
            card = self.library_cards.get(target_path)
            if card is not None and card["frame"].winfo_exists():
                self.paint_library_card(card)

    def _pointer_inside_widget(self, widget):
        if not widget.winfo_exists() or not widget.winfo_ismapped():
            return False
        px, py = self.root.winfo_pointerxy()
        x1, y1 = widget.winfo_rootx(), widget.winfo_rooty()
        return x1 <= px < x1 + widget.winfo_width() and y1 <= py < y1 + widget.winfo_height()

    def on_library_canvas_leave(self, event=None):
        if self.hovered_library_card is None:
            return
        card = self.library_cards.get(self.hovered_library_card)
        if card is None or not self._pointer_inside_widget(card["frame"]):
            self.set_hovered_library_card(None)

    def paint_library_card(self, card, palette=None):
        p = palette or self.appearance.palette
        active = self.library_dropdown_path == card["path"]
        hovered = self.hovered_library_card == card["path"]
        font_spec = str(card["title"].cget("font"))
        bg = p["hover"] if (hovered or active) else (p["workspace"] if self.appearance.name == "Light" else p["button"])
        border = p["accent"] if (active or hovered) else p["border"]
        shadow = p["border"] if self.appearance.name == "Light" else p["header"]
        state = (self.appearance.name, bg, border, shadow, active, font_spec)
        if card.get("_visual_state") == state:
            return
        prev_font = card.get("_visual_state", (None,) * 6)[5]
        card["_visual_state"] = state
        card["frame"].configure(bg=bg, highlightbackground=border, highlightcolor=border)
        card["paper_shadow"].configure(bg=shadow)
        card["paper"].configure(bg="#ffffff", highlightbackground=p["border"])
        card["preview"].configure(bg="#ffffff")
        card["footer"].configure(bg=bg)
        card["title_slot"].configure(bg=bg)
        if prev_font != font_spec:
            font_obj, fixed_height = self._card_font_metrics(font_spec)
            if int(card["title_slot"].cget("height")) != fixed_height:
                card["title_slot"].configure(height=fixed_height)
            title_key = (font_spec, card["raw_title"])
            fitted = self._card_title_cache.get(title_key)
            if fitted is None:
                fitted = self.fit_card_title(card["raw_title"], font_obj, THUMB_WIDTH, max_lines=2)
                self._card_title_cache[title_key] = fitted
            if card["title"].cget("text") != fitted:
                card["title"].configure(text=fitted)
        card["title"].configure(bg=bg, fg=p["text"])
        card["meta"].configure(bg=bg)
        card["badge"].configure(bg=p["badge"] if active else p["surface"],
                                fg=p["badge_text"] if active else p["muted"])

    def paint_library_cards(self, palette=None):
        p = palette or self.appearance.palette
        for card in self.library_cards.values():
            if card["frame"].winfo_exists():
                self.paint_library_card(card, p)

    def library_grid_columns(self, count, available):
        card_step = THUMB_WIDTH + 42
        return max(1, (available + 16) // card_step)

    def _layout_section_grid(self, grid_frame, paths, columns, section_name):
        for col in range(max(columns + 2, 7)):
            grid_frame.grid_columnconfigure(col, weight=0, minsize=0)
        grid_frame.grid_columnconfigure(columns, weight=1, minsize=0)
        for index, path in enumerate(paths):
            card = self.library_cards.get(path)
            if card is None:
                continue
            row, col = divmod(index, columns)
            card["grid_row"] = row * 2
            card["grid_col"] = col
            pad_bottom = (
                4 if (self.library_dropdown_section == section_name and self.library_dropdown_row == row * 2)
                else 16
            )
            card["frame"].grid(row=row * 2, column=col, padx=(0, 16), pady=(0, pad_bottom), sticky="n")

    def layout_library_cards(self, width=None):
        if not self.library_cards:
            self.library_columns = 0
            return
        available = width if width and width > 1 else self.library_canvas.winfo_width()
        if available <= 1:
            available = 680
        columns = self.library_grid_columns(len(self.library_cards), available)
        if columns == self.library_columns and all(card["frame"].grid_info() for card in self.library_cards.values()):
            return
        self.library_columns = columns
        self._layout_section_grid(self.recent_grid, self.recent_files, columns, "recent")
        self._layout_section_grid(self.composed_grid, self.composed_files, columns, "composed")
        if self.library_dropdown is not None and self.library_dropdown_path in self.library_cards:
            active_card = self.library_cards[self.library_dropdown_path]
            self.library_dropdown_row = active_card["grid_row"]
            self.library_dropdown_section = active_card["section"]
            for c in self.library_cards.values():
                if c["section"] == self.library_dropdown_section:
                    c["frame"].grid_configure(pady=(0, 4 if c["grid_row"] == self.library_dropdown_row else 16))
            self.library_dropdown.grid(
                row=self.library_dropdown_row + 1,
                column=0,
                columnspan=columns + 1,
                sticky="ew",
                padx=(0, 16),
                pady=(0, 16),
            )
            if hasattr(self.library_dropdown, "redraw_pointer"):
                self.root.after_idle(self.library_dropdown.redraw_pointer)

    def create_library_card(self, path, parent_grid, section):
        photo = self.library_thumbnail_photo(path)
        frame = tk.Frame(parent_grid, cursor="hand2", padx=10, pady=10, highlightthickness=1)
        paper_shadow = tk.Frame(frame, padx=0, pady=0, highlightthickness=0, cursor="hand2")
        paper_shadow.pack()
        paper = tk.Frame(paper_shadow, bg="#ffffff", highlightthickness=1)
        paper.pack(padx=(0, 2), pady=(0, 2))
        preview = tk.Label(paper, image=photo, bg="#ffffff", borderwidth=0, highlightthickness=0, cursor="hand2")
        preview.pack()

        footer = tk.Frame(frame, cursor="hand2")
        footer.pack(fill="x", pady=(9, 0))
        raw_title = Path(path).name
        title_slot = tk.Frame(footer, height=34, cursor="hand2")
        title_slot.pack(fill="x")
        title_slot.pack_propagate(False)
        title = tk.Label(title_slot, text=raw_title, font=(UI_FONT, 9, "bold"),
                         anchor="nw", justify="left", cursor="hand2")
        title.pack(fill="both", expand=True)

        meta = tk.Frame(footer, cursor="hand2")
        meta.pack(fill="x", pady=(6, 0))
        suffix = Path(path).suffix.lower()
        ext = {".musicxml": "XML", ".xml": "XML", ".mxl": "MXL", ".mid": "MIDI", ".midi": "MIDI"}.get(
            suffix, suffix.lstrip(".").upper()[:5] or "SCORE"
        )
        badge = tk.Label(meta, text=ext, font=(UI_FONT, 7, "bold"), padx=6, pady=1, cursor="hand2")
        badge.pack(side="left")

        card = {
            "path": path,
            "section": section,
            "grid_frame": parent_grid,
            "raw_title": raw_title,
            "frame": frame,
            "paper_shadow": paper_shadow,
            "paper": paper,
            "preview": preview,
            "footer": footer,
            "title_slot": title_slot,
            "title": title,
            "meta": meta,
            "badge": badge,
        }
        frame._score_path = path

        def on_enter(event=None):
            self.set_hovered_library_card(path)

        def on_leave(event=None):
            if self.hovered_library_card == path and not self._pointer_inside_widget(frame):
                self.set_hovered_library_card(None)

        def on_click(event=None):
            self.open_library_dropdown(path, frame)

        frame.bind("<Leave>", on_leave, add=True)
        for widget in (frame, paper_shadow, paper, preview, footer, title_slot, title, meta, badge):
            widget.bind("<Enter>", on_enter, add=True)
            widget.bind("<ButtonPress-1>", on_click, add=True)
        self.bind_library_wheel(frame)
        self.paint_library_card(card)
        return card

    def refresh_recent_files(self):
        self.close_library_dropdown()
        self.set_hovered_library_card(None)
        composed = list(dict.fromkeys(
            p for p in self.composed_files if Path(p).is_file() and not self.is_temporary_composition(p)
        ))[:20]
        composed_set = set(composed)
        recent = list(dict.fromkeys(
            p for p in self.recent_files
            if Path(p).is_file() and not self.is_temporary_composition(p) and p not in composed_set
        ))[:20]
        self.recent_files = recent
        self.composed_files = composed
        all_files = [*recent, *composed]
        valid = set(all_files)
        for stale in list(self.library_thumbnail_images):
            if stale not in valid:
                del self.library_thumbnail_images[stale]
        if hasattr(self, "library_count_badge"):
            count = len(all_files)
            if count:
                label = f"{count} score{'s' if count != 1 else ''}"
                if self.library_count_badge.cget("text") != label:
                    self.library_count_badge.configure(text=label)
                if not self.library_count_badge.winfo_manager():
                    self.library_count_badge.pack(side="left", padx=(10, 0), pady=(4, 0))
            elif self.library_count_badge.winfo_manager():
                self.library_count_badge.pack_forget()
        same_cards = (
            bool(all_files)
            and list(self.library_cards) == all_files
            and all(
                card["frame"].winfo_exists()
                and card["section"] == ("composed" if path in composed_set else "recent")
                for path, card in self.library_cards.items()
            )
        )
        if same_cards:
            self.paint_library_cards()
        else:
            for grid_frame in (self.recent_grid, self.composed_grid):
                for child in grid_frame.winfo_children():
                    child.destroy()
            self.library_cards.clear()
            self.library_columns = 0
            if not recent:
                empty = tk.Frame(self.recent_grid, bg="white", pady=14)
                empty.grid(row=0, column=0, sticky="w")
                tk.Label(empty, text="Your opened scores will appear here.", bg="white",
                         fg=self.COLORS["muted"], font=(UI_FONT, 10)).pack(anchor="w")
            else:
                for path in recent:
                    self.library_cards[path] = self.create_library_card(path, self.recent_grid, "recent")
            if not composed:
                empty_c = tk.Frame(self.composed_grid, bg="white", pady=14)
                empty_c.grid(row=0, column=0, sticky="w")
                tk.Label(empty_c, text="Your composed pieces will appear here.", bg="white",
                         fg=self.COLORS["muted"], font=(UI_FONT, 10)).pack(anchor="w")
            else:
                for path in composed:
                    self.library_cards[path] = self.create_library_card(path, self.composed_grid, "composed")
            if self.library_cards:
                self.layout_library_cards()
            self.appearance.style_widget(self.recent_list)
            self.paint_library_cards()
            self.update_library_scrollregion()

    def open_library_dropdown(self, path, anchor):
        if self.library_dropdown is not None and self.library_dropdown_path == path:
            self.close_library_dropdown()
            return
        card = self.library_cards.get(path)
        if card is None or not card["frame"].winfo_exists():
            return
        # Clicking another card in the same section & row keeps the existing dropdown bar
        # and smoothly slides only the pointer arrow and active card highlight.
        if (self.library_dropdown is not None and self.library_dropdown.winfo_exists()
                and card.get("section") == self.library_dropdown_section
                and card.get("grid_row") == self.library_dropdown_row):
            previous = self.library_cards.get(self.library_dropdown_path)
            self.library_dropdown_path = path
            self.library_dropdown_anchor = card["frame"]
            if previous is not None and previous["frame"].winfo_exists():
                self.paint_library_card(previous)
            self.paint_library_card(card)
            self.library_dropdown.move_pointer_to(card["frame"], animate=True)
            return

        self.close_library_dropdown()
        self.library_dropdown_path = path
        self.library_dropdown_anchor = card["frame"]
        self.library_dropdown_row = card.get("grid_row", 0)
        self.library_dropdown_section = card["section"]
        target_grid = card["grid_frame"]
        p = self.appearance.palette

        # Tighten bottom gap on the active card row so the arrow sits right under the clicked card.
        for c in self.library_cards.values():
            if (c["frame"].winfo_exists() and c["section"] == self.library_dropdown_section
                    and c.get("grid_row") == self.library_dropdown_row):
                c["frame"].grid_configure(pady=(0, 4))

        menu = self.library_dropdown = tk.Frame(
            target_grid,
            bg=p["surface"],
            padx=0,
            pady=0,
            highlightthickness=0,
        )
        pointer = tk.Canvas(menu, height=10, bg=p["surface"], highlightthickness=0, borderwidth=0)
        pointer.pack(fill="x")
        bar = tk.Frame(
            menu,
            bg=p["hover"],
            padx=10,
            pady=10,
            highlightthickness=1,
            highlightbackground=p["accent"],
            highlightcolor=p["accent"],
        )
        bar.pack(fill="x")
        bar.grid_columnconfigure(0, weight=1, uniform="library_drop_mode")
        bar.grid_columnconfigure(1, weight=1, uniform="library_drop_mode")
        bar.grid_columnconfigure(2, weight=0)

        menu.mode_buttons = {}
        options = (
            (0, "practice", "Practice mode", "match", "CardPractice.TButton"),
            (1, "falling", "Falling notes", "falling", "CardFalling.TButton"),
        )
        for col, mode, label, icon_name, style_name in options:
            button = ttk.Button(
                bar,
                text=label,
                style=style_name,
                command=lambda m=mode: self.choose_library_mode(self.library_dropdown_path, m),
            )
            button.grid(row=0, column=col, sticky="ew", padx=(0, 6) if col == 0 else (6, 6))
            menu.mode_buttons[mode] = (button, icon_name, style_name)

        delete_button = ttk.Button(
            bar,
            text="Delete",
            style="CardDelete.TButton",
            command=lambda: self.delete_library_file(self.library_dropdown_path),
        )
        delete_button.grid(row=0, column=2, sticky="e", padx=(6, 0))
        menu.delete_button = delete_button
        menu.icon_buttons = (*menu.mode_buttons.values(), (delete_button, "trash", "CardDelete.TButton"))

        menu.pointer_x = None
        pointer_fill = pointer.create_polygon(0, 10, 9, 1, 18, 10, fill=p["hover"], outline="")
        pointer_edge = pointer.create_line(0, 10, 9, 1, 18, 10, fill=p["accent"], width=1)
        pointer_state = [p["surface"], p["hover"], p["accent"]]

        def target_pointer_x(target_frame):
            cx = target_frame.winfo_x() + target_frame.winfo_width() / 2
            width = pointer.winfo_width()
            if width > 32:
                cx = max(16, min(width - 16, cx))
            return cx

        def draw_pointer_at(cx, palette=None):
            if not pointer.winfo_exists():
                return
            pal = palette or self.appearance.palette
            menu.pointer_x = cx
            colors = [pal["surface"], pal["hover"], pal["accent"]]
            if colors != pointer_state:
                pointer_state[:] = colors
                pointer.configure(bg=colors[0])
                pointer.itemconfigure(pointer_fill, fill=colors[1])
                pointer.itemconfigure(pointer_edge, fill=colors[2])
            coords = (cx - 9, 10, cx, 1, cx + 9, 10)
            pointer.coords(pointer_fill, *coords)
            pointer.coords(pointer_edge, *coords)

        def redraw_pointer(palette=None):
            target = self.library_dropdown_anchor
            if target is None or not target.winfo_exists() or not pointer.winfo_exists():
                return
            draw_pointer_at(target_pointer_x(target), palette)

        def move_pointer_to(target_frame, animate=True):
            if self.library_pointer_job is not None:
                self.root.after_cancel(self.library_pointer_job)
                self.library_pointer_job = None
            if not pointer.winfo_exists() or not target_frame.winfo_exists():
                return
            end_x = target_pointer_x(target_frame)
            start_x = menu.pointer_x if menu.pointer_x is not None else end_x
            if not animate or abs(end_x - start_x) < 1:
                draw_pointer_at(end_x)
                return
            start_t = monotonic()

            def step_pointer():
                self.library_pointer_job = None
                if self.library_dropdown is not menu or not pointer.winfo_exists():
                    return
                progress = min(1.0, (monotonic() - start_t) / 0.09)
                eased = 1.0 - (1.0 - progress) ** 3
                draw_pointer_at(start_x + (end_x - start_x) * eased)
                if progress < 1.0:
                    self.library_pointer_job = self.root.after(16, step_pointer)

            step_pointer()

        menu.redraw_pointer = redraw_pointer
        menu.move_pointer_to = move_pointer_to
        pointer.bind("<Configure>", lambda _: redraw_pointer(), add=True)

        def paint_dropdown(palette):
            if not menu.winfo_exists():
                return
            menu.configure(bg=palette["surface"])
            bar.configure(bg=palette["hover"], highlightbackground=palette["accent"],
                          highlightcolor=palette["accent"])
            style = ttk.Style(self.root)
            for button, icon_name, style_name in menu.icon_buttons:
                icon_color = style.lookup(style_name, "foreground") or palette["text"]
                key = (icon_name, icon_color)
                if key not in self.library_dropdown_icons:
                    self.library_dropdown_icons[key] = sidebar_icon(self.root, icon_name, icon_color)
                button.configure(image=self.library_dropdown_icons[key], compound="left")
            redraw_pointer(palette)

        self.appearance.style_widget(menu)
        self.appearance.subscribe(menu, paint_dropdown)
        paint_dropdown(p)
        self.bind_library_wheel(menu)
        self.paint_library_card(card)

        # Place full-width dropdown bar cleanly in one layout pass (no grid-reflow stutter).
        span = max(1, self.library_columns) + 1
        menu.grid(
            row=self.library_dropdown_row + 1,
            column=0,
            columnspan=span,
            sticky="ew",
            padx=(0, 16),
            pady=(0, 16),
        )
        self.root.update_idletasks()
        redraw_pointer(p)
        self.update_library_scrollregion()
        self.ensure_library_card_visible(menu)

    def ensure_library_card_visible(self, target_widget):
        if not hasattr(self, "library_canvas") or not target_widget.winfo_exists():
            return
        region = self.library_canvas.cget("scrollregion").split()
        if len(region) != 4:
            return
        total_h = float(region[3])
        view_h = self.library_canvas.winfo_height()
        if total_h <= view_h or view_h <= 1:
            return
        widget_bottom = (
            target_widget.winfo_rooty() - self.recent_list.winfo_rooty()
            + target_widget.winfo_height() + 12
        )
        visible_bottom = self.library_canvas.canvasy(view_h)
        if widget_bottom > visible_bottom:
            new_top = max(0.0, widget_bottom - view_h)
            self.library_canvas.yview_moveto(new_top / total_h)

    def close_library_dropdown(self):
        if self.library_dropdown_job is not None:
            self.root.after_cancel(self.library_dropdown_job)
            self.library_dropdown_job = None
        if self.library_pointer_job is not None:
            self.root.after_cancel(self.library_pointer_job)
            self.library_pointer_job = None
        if self.library_dropdown is not None:
            previous_row = self.library_dropdown_row
            previous_section = self.library_dropdown_section
            previous_card = self.library_cards.get(self.library_dropdown_path)
            if self.library_dropdown.winfo_exists():
                self.library_dropdown.destroy()
            self.library_dropdown = None
            self.library_dropdown_path = None
            self.library_dropdown_anchor = None
            self.library_dropdown_row = None
            self.library_dropdown_section = None
            if previous_row is not None:
                for c in self.library_cards.values():
                    if (c["frame"].winfo_exists() and c["section"] == previous_section
                            and c.get("grid_row") == previous_row):
                        c["frame"].grid_configure(pady=(0, 16))
            if previous_card is not None and previous_card["frame"].winfo_exists():
                self.paint_library_card(previous_card)
            self.update_library_scrollregion()

    def is_managed_composition(self, path):
        if not path:
            return False
        try:
            return self.compositions_dir.resolve() in Path(path).resolve().parents
        except OSError:
            return False

    def delete_selected_library_file(self, event=None):
        if (self.home.winfo_manager() and self.library_dropdown is not None
                and self.library_dropdown_path is not None):
            self.delete_library_file(self.library_dropdown_path)
            return "break"

    def delete_library_file(self, path):
        if not path:
            return False
        target = Path(path)
        name = target.name
        managed = self.is_managed_composition(path)
        if managed:
            prompt = (
                f"Delete '{name}'?\n\n"
                "This will permanently delete this composed file from your library and disk."
            )
            title = "Delete file"
        else:
            prompt = (
                f"Remove '{name}' from your library?\n\n"
                "The original file on your computer will not be deleted."
            )
            title = "Remove from library"
        if not messagebox.askyesno(title, prompt, parent=self.root):
            return False

        self.close_library_dropdown()
        self.set_hovered_library_card(None)
        resolved = str(target.resolve()) if target.exists() else str(target)
        matches = {path, str(target), resolved}

        # Remove cached thumbnail while the file's stat info is still available.
        try:
            if target.is_file():
                thumbnail_cache_path(target, self.thumbnail_cache_dir).unlink(missing_ok=True)
        except OSError:
            pass

        if managed:
            try:
                target.unlink(missing_ok=True)
            except OSError as error:
                messagebox.showerror("Could not delete file", str(error), parent=self.root)
                return False

        self.recent_files = [p for p in self.recent_files if p not in matches]
        self.composed_files = [p for p in self.composed_files if p not in matches]
        for key in matches:
            self.library_thumbnails.pop(key, None)
            self.library_thumbnail_images.pop(key, None)
            self.pending_thumbnails.discard(key)
        if self.last_composed_path in matches:
            self.last_composed_path = None

        if self.opened_score_path in matches or self.score_file in matches:
            self.cancel_sheet_load()
            self.sheet = None
            self.score_file = None
            self.opened_score_path = None
            self.recognized_score = None
            self.pending_library_mode = None
            self.falling_button.configure(state="disabled")
            self.export_recognized_button.pack_forget()
            self.score_name.set("Untitled score")
            self.document_details.set("Blank piano sheet")
            self.document_state.set("NO SCORE")
            self.draw_template()

        saved = self.persist_recent_files()
        self.refresh_recent_files()
        if saved:
            self.library_status.set(
                f"Deleted {name}." if managed else f"Removed {name} from your library."
            )
        return True

    def choose_library_mode(self, path, mode):
        self.close_library_dropdown()
        if not Path(path).is_file():
            self.library_status.set("That file is no longer available. Choose another file.")
            self.refresh_recent_files()
            return
        resolved = str(Path(path).resolve())
        if self.sheet is not None and self.opened_score_path == resolved and self.sheet_job is None:
            self.launch_library_mode(mode)
            return
        self.library_status.set(f"Opening {Path(path).name}…")
        self.enter_editor()
        self.load_score(resolved)
        if self.sheet_job is not None:
            self.pending_library_mode = mode

    def launch_library_mode(self, mode):
        if self.sheet is None:
            return
        if mode == "practice":
            self.start_practice()
        elif mode == "falling":
            practice = (self.sheet or {}).get("practice", {})
            if practice.get("notes") and practice.get("systems"):
                self.start_falling()
            else:
                self.enter_editor()
                self.status.set("This score has no playable notes for Falling notes.")
        elif mode == "piano":
            self.start_piano_with_score()

    def remember_score(self, path, *, composed=None):
        if not path or self.is_temporary_composition(path):
            return True
        resolved = str(Path(path).resolve())
        is_composed = self.is_composed_file(resolved) if composed is None else bool(composed)
        if is_composed:
            self.recent_files = [p for p in self.recent_files if p != resolved]
            self.composed_files = [resolved] + [p for p in self.composed_files if p != resolved]
            self.composed_files = self.composed_files[:20]
        else:
            self.composed_files = [p for p in self.composed_files if p != resolved]
            self.recent_files = [resolved] + [p for p in self.recent_files if p != resolved]
            self.recent_files = self.recent_files[:20]
        saved = self.persist_recent_files()
        self.refresh_recent_files()
        return saved

    def load_from_library(self, path):
        self.close_library_dropdown()
        if Path(path).is_file():
            self.library_status.set(f"Opening {Path(path).name}…")
            self.load_score(path)
        else:
            self.library_status.set("That file is no longer available. Choose another file.")
            self.refresh_recent_files()

    def open_library_file(self):
        self.close_library_dropdown()
        path = filedialog.askopenfilename(parent=self.root, title="Choose a score file",
            filetypes=[("Scores, PDFs, and images", " ".join(
                f"*{s}" for s in sorted(SCORE_SUFFIXES | SCAN_SUFFIXES))), ("All files", "*.*")])
        if path:
            self.load_from_library(path)

    def show_library(self):
        self.close_library_dropdown()
        self.set_hovered_library_card(None)
        self.pending_library_mode = None
        get_measure_hover(self.canvas).set_clickable(False)
        if self.active_page == "match" and self.match_window is not None:
            self.match_window.stop()
            self.close_match_panel()
        if self.falling_panel is not None and self.falling_panel.winfo_exists():
            self.falling_panel.destroy()
            self.falling_panel = None
        if self.piano_panel is not None:
            if self.piano_panel.recording:
                self.piano_panel.finish_recording()
            self.close_piano()
            self.piano_panel.close_midi()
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
        self.close_library_dropdown()
        self.set_hovered_library_card(None)
        self.home.pack_forget()
        self.sidebar.pack_forget()
        if self.sidebar in self.sidebar_resize_handles:
            self.sidebar_resize_handles[self.sidebar].pack_forget()
        self.page_host.pack(side="left", fill="both", expand=True)
        self.document_sidebar.pack(side="right", fill="y", before=self.workspace)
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

    def start_piano_with_score(self):
        if self.falling_panel is not None and self.falling_panel.winfo_exists():
            self.falling_panel.destroy()
            self.falling_panel = None
        self.enter_editor()
        if self.piano_flyout is None or not self.piano_flyout.winfo_manager():
            self.toggle_piano()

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
            self.sidebar_resize_handles[panel] = handle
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
        self.canvas.bind("<ButtonPress-1>", self.on_score_canvas_click, add=True)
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

    def measure_start_quarter(self, region):
        onsets = getattr(self.canvas, "score_onsets", ())
        qstamp = region.get("qstamp")
        if qstamp is not None:
            if not onsets:
                return float(qstamp)
            idx = bisect_left(onsets, float(qstamp) - 1e-3)
            return float(onsets[min(max(0, idx), len(onsets) - 1)])
        x1, y1, x2, y2 = region["bounds"]
        positions = getattr(self.canvas, "score_note_positions", {})
        in_bar = [
            onset for onset, coords in positions.items()
            if any(x1 <= nx <= x2 and y1 - 12 <= ny <= y2 + 12 for nx, ny in coords)
        ]
        if in_bar:
            return float(min(in_bar))
        return float(onsets[0]) if onsets else None

    def on_score_canvas_click(self, event):
        if (self.active_page != "match" or self.match_window is None
                or self.sheet is None or self.live_notes is not None):
            return
        hover = get_measure_hover(self.canvas)
        x, y = self.canvas.canvasx(event.x), self.canvas.canvasy(event.y)
        index, region = hover.region_at(x, y)
        if region is None:
            return
        quarter = self.measure_start_quarter(region)
        if quarter is not None:
            measure_number = region.get("number", index + 1)
            self.match_window.seek_to_quarter(quarter, measure_number=measure_number)

    def pause_score_follow(self):
        if self.active_page == "match":
            self.match_window.auto_follow.set(False)

    def draw_template(self, prepared=None):
        if self.sheet is not None and self.live_notes is None:
            draw_sheet(self.canvas, self.sheet, self.COLORS["ink"], zoom=self.score_zoom / 100,
                       prepared=prepared)
            get_measure_hover(self.canvas).set_clickable(self.active_page == "match")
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
                self.resize_finish = self.root.after(65, self.commit_resize_layout)
            return
        if event.width == self.render_width:
            return
        if self.resize_pending is not None:
            self.root.after_cancel(self.resize_pending)
        self.resize_pending = self.root.after(65, self.center_score)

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
        self.resize_finish = self.root.after(65, self.commit_resize_layout)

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
        self.opened_score_path = None
        self.pending_library_mode = None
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
        self.pending_library_mode = None
        self.cancel_sheet_load()
        self.document_state.set("LOAD FAILED")
        self.status.set(f"Could not load score: {message}")
        self.library_status.set(f"Could not load {filename}: {message}")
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
        self.pending_library_mode = None
        self.cancel_sheet_load()
        self.status.set("Loading cancelled. Your previous score is unchanged.")
        self.library_status.set("Loading cancelled.")

    def escape_loading(self, event=None):
        if self.loading_overlay.active:
            self.cancel_loading()
            return "break"
        if self.library_dropdown is not None:
            self.close_library_dropdown()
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
        launch_mode = None
        try:
            if self.pending_import is not None:
                work, sheet, width = self.pending_import
                if work.done() and not self.live_resize_active:
                    current_width = self.current_score_width()
                    if width == current_width:
                        self.finish_score_import(sheet, work.result())
                        self.cancel_sheet_load()
                        launch_mode = self.pending_library_mode
                        self.pending_library_mode = None
                    else:
                        self.pending_import = (self.prepare_score_raster(sheet, current_width), sheet, current_width)
            elif self.sheet_job is not None:
                completed = False
                for kind, value in self.sheet_job.poll():
                    if kind == "progress":
                        self.loading_overlay.update_progress(value)
                    elif kind == "sheet":
                        if len(value["pages"]) > 1 or self.live_resize_active:
                            width = self.current_score_width()
                            self.pending_import = (self.prepare_score_raster(value, width), value, width)
                        else:
                            self.finish_score_import(value)
                            completed = True
                    elif kind == "error":
                        self.fail_score_load(value)
                        break
                if self.sheet_job is not None and self.sheet_job.terminal and self.pending_import is None:
                    self.cancel_sheet_load()
                    if completed:
                        launch_mode = self.pending_library_mode
                        self.pending_library_mode = None
        except Exception as error:
            self.fail_score_load(str(error))
        if launch_mode is not None:
            self.launch_library_mode(launch_mode)
        self.poll_score_raster()
        self.poll_library_thumbnails()
        busy = (
            self.pending_import is not None
            or self.sheet_job is not None
            or self.pending_raster is not None
            or bool(self.pending_thumbnails)
        )
        self.sheet_poll = self.root.after(16 if busy else 200, self.poll_sheet)

    def finish_score_import(self, sheet, prepared=None):
        opened_path = self.pending_score
        draw_sheet(self.canvas, sheet, self.COLORS["ink"], zoom=self.score_zoom / 100, prepared=prepared)
        self.canvas.itemconfigure("document_title", fill=self.appearance.palette["text"])
        self.sheet = sheet
        self.recognized_score = self.pending_recognized_score
        self.score_file = self.recognized_score or self.pending_score
        self.opened_score_path = str(Path(opened_path).resolve()) if opened_path else None
        if (self.opened_score_path and not self.is_temporary_composition(self.opened_score_path)
                and sheet.get("pages") and "png" in sheet["pages"][0]):
            try:
                thumb = save_thumbnail_from_png(
                    self.opened_score_path, sheet["pages"][0]["png"], self.thumbnail_cache_dir
                )
                self.set_library_thumbnail(self.opened_score_path, thumb)
            except Exception:
                pass
        saved = self.remember_score(opened_path)
        if saved and opened_path:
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
            self.thumbnail_stop.set()
            if self.thumbnail_queue is not None:
                self.thumbnail_queue.put(None)
            self.score_drop.disable()
            for job in self.entry_animations.values():
                self.root.after_cancel(job)
            self.entry_animations.clear()
            if self.live_timer is not None:
                self.root.after_cancel(self.live_timer)
            if self.resize_pending is not None:
                self.root.after_cancel(self.resize_pending)
            if self.library_dropdown_job is not None:
                self.root.after_cancel(self.library_dropdown_job)
            if self.library_pointer_job is not None:
                self.root.after_cancel(self.library_pointer_job)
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
        get_measure_hover(self.canvas).set_clickable(
            name == "match" and self.sheet is not None and self.live_notes is None
        )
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
        self.close_library_dropdown()
        self.set_hovered_library_card(None)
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
        if self.library_dropdown is not None:
            target = event.widget
            inside = False
            while target is not None:
                if target in (self.library_dropdown, self.library_dropdown_anchor):
                    inside = True
                    break
                target = target.master
            if not inside:
                self.close_library_dropdown()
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
        from piano import MIDDLE_C, PITCHES

        scale = self.blank_scale
        x, top = self.live_position(tick)
        staff = top + (88 if pitch < MIDDLE_C else 0)
        step = (0, 0, 1, 1, 2, 3, 3, 4, 4, 5, 5, 6)[pitch % 12] + 7 * (pitch // 12)
        y = staff + ((45 if pitch >= MIDDLE_C else 33) - step) * 6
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
        from piano import TICKS_PER_QUARTER

        elapsed = max(0, monotonic() - self.piano_panel.origin)
        tick = elapsed * self.piano_panel.take_bpm * TICKS_PER_QUARTER / 60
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

    def next_composition_path(self):
        """Return a fresh persistent MusicXML path under ~/.cantatio-compositions."""
        self.compositions_dir.mkdir(parents=True, exist_ok=True)
        index = max(1, self.piano_take + 1)
        while True:
            candidate = self.compositions_dir / f"Composition {index}.musicxml"
            if not candidate.exists():
                self.piano_take = index
                return candidate
            index += 1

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
            try:
                path = self.next_composition_path()
                path.write_bytes(data)
                self.last_composed_path = str(path.resolve())
            except OSError:
                if self.piano_directory is None:
                    self.piano_directory = TemporaryDirectory(prefix="cantatio-piano-")
                self.piano_take += 1
                path = Path(self.piano_directory.name) / f"Piano recording {self.piano_take}.musicxml"
                path.write_bytes(data)
                self.last_composed_path = None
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
        self.save_sheet(data, f"{Path(self.score_name.get()).stem}.musicxml", composed=False)

    def save_sheet(self, data, initialfile="Piano recording.musicxml", *, composed=None):
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Save MusicXML", initialfile=initialfile,
            defaultextension=".musicxml", filetypes=[("MusicXML score", "*.musicxml *.xml")],
        )
        if not filename:
            return
        target = Path(filename)
        temporary = None
        try:
            temporary = target.with_name(f".{target.name}.{os.getpid()}.tmp")
            temporary.write_bytes(data)
            temporary.replace(target)
            temporary = None
            resolved = str(target.resolve())
            if composed is None:
                composed = bool(
                    self.last_composed_path
                    or (self.piano_panel is not None and self.piano_panel.recording_xml is data)
                )
            # If saving the just-composed take under a custom name, replace the
            # auto-saved entry in Composed Music so there is no duplicate card.
            if self.last_composed_path and self.last_composed_path != resolved:
                self.recent_files = [p for p in self.recent_files if p != self.last_composed_path]
                self.composed_files = [p for p in self.composed_files if p != self.last_composed_path]
                if self.last_composed_path in self.library_thumbnails:
                    thumb = self.library_thumbnails.pop(self.last_composed_path)
                    self.library_thumbnails[resolved] = thumb
                self.last_composed_path = None
            if self.sheet is not None and self.sheet.get("pages") and "png" in self.sheet["pages"][0]:
                try:
                    thumb = save_thumbnail_from_png(resolved, self.sheet["pages"][0]["png"], self.thumbnail_cache_dir)
                    self.set_library_thumbnail(resolved, thumb)
                except Exception:
                    pass
            self.score_file = resolved
            self.opened_score_path = resolved
            self.score_name.set(target.name)
            self.remember_score(resolved, composed=composed)
            self.status.set(f"Saved {target.name} and added to your library.")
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
