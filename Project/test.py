from ui_fonts import UI_FONT
import tkinter as tk
from pathlib import Path
from tempfile import NamedTemporaryFile, TemporaryDirectory
from tkinter import filedialog, messagebox, ttk
from canvas_scroll import bind_mousewheel
from matching_engine import Job
from sheet_music import draw_sheet
from measure_hover import get_measure_hover
from logo_font import logo_font
from ui_components import LoadingOverlay, ImportErrorBanner, configure_theme
from window_chrome import WindowChrome


class MusicApp:
    COLORS = {
        "ink": "#17243a",
        "muted": "#718096",
        "surface": "#ffffff",
        "workspace": "#edf1f7",
        "line": "#35445b",
        "border": "#dfe5ed",
    }

    def __init__(self, root):
        self.root = root
        self.root.title("Cantatio | Music Workspace")
        self.root.geometry("1280x840")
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
        self.match_panel = None
        self.piano_panel = None
        self.piano_directory = None
        self.piano_take = 0
        self.settings_page = None
        self.active_page = "score"
        self.settings_return = "score"
        self.sheet = None
        self.score_zoom = 100
        self.zoom_label = tk.StringVar(value="100%")
        self.sheet_job = None
        self.pending_score = None
        self.resize_pending = None
        self.render_width = None

        self.chrome = WindowChrome(self.root)
        self.create_title_bar()
        self.create_toolbar()
        body = self.body = tk.Frame(self.root, bg=self.COLORS["workspace"])
        body.pack(fill="both", expand=True)
        body.bind("<Configure>", self.reposition_match_panel, add=True)
        self.create_sidebar(body)
        self.page_host = tk.Frame(body, bg=self.COLORS["workspace"])
        self.page_host.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.page_host, bg=self.COLORS["workspace"])
        self.content.pack(fill="both", expand=True)
        self.create_document_sidebar()
        self.create_workspace()
        self.draw_template()
        self.sheet_poll = self.root.after(50, self.poll_sheet)
        self.root.bind("<Destroy>", self.close_sheet_loader, add=True)
        self.root._cantatio_settings_handler = self.open_settings
        self.appearance.apply()

    def create_title_bar(self):
        bar = tk.Frame(self.root, bg=self.COLORS["ink"], padx=8)
        bar.pack(fill="x")
        title = tk.Label(bar, text=self.root.title(), bg=self.COLORS["ink"], fg="white",
                         font=(UI_FONT, 10), padx=8, pady=5)
        title.pack(side="left")
        self.chrome.make_draggable(bar)
        self.chrome.make_draggable(title)
        ttk.Button(bar, text="×", width=3, command=self.root.destroy).pack(side="right")
        ttk.Button(bar, text="□", width=3, command=self.chrome.toggle_maximize).pack(side="right")
        ttk.Button(bar, text="–", width=3, command=self.chrome.minimize).pack(side="right")

    def create_toolbar(self):
        toolbar = tk.Frame(self.root, bg=self.COLORS["ink"], padx=24, pady=12)
        toolbar.pack(side="top", fill="x")
        tk.Label(toolbar, text="cantatio.", font=logo_font(self.root, 23),
                 fg="white", bg=self.COLORS["ink"]).pack(side="left")
        self.open_button = ttk.Button(
            toolbar, text="Open score", style="Primary.TButton", command=self.open_score
        )
        self.open_button.pack(side="right")
        ttk.Button(toolbar, text="Piano", command=self.toggle_piano).pack(side="right", padx=8)
        self.root.bind("<Control-o>", lambda _: self.open_score())
        self.root.bind("<Control-comma>", lambda _: self.open_settings())
        self.root.bind("<Escape>", self.escape_loading, add=True)
        self.root.bind("<F11>", self.toggle_fullscreen)

    def toggle_fullscreen(self, event=None):
        return self.chrome.toggle_fullscreen(event)

    def create_sidebar(self, parent):
        dpi_scale = max(1, float(self.root.tk.call("tk", "scaling")) / (96 / 72))
        sidebar = tk.Frame(parent, bg="white", width=round(190 * dpi_scale), padx=14, pady=18,
                           highlightthickness=1, highlightbackground=self.COLORS["border"])
        sidebar.pack(side="left", fill="y")
        sidebar.pack_propagate(False)
        tk.Label(sidebar, text="Workspace", bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 10, "bold")).pack(anchor="w", padx=12, pady=(0, 9))

        self.score_button = ttk.Button(sidebar, text="Score view", style="Selected.Nav.TButton",
                                       command=self.show_score)
        self.score_button.pack(fill="x", pady=2)
        self.match_button = ttk.Button(sidebar, text="Match music", style="Nav.TButton",
                                       command=self.open_match_workspace)
        self.match_button.pack(fill="x", pady=2)
        ttk.Button(sidebar, text="New sheet", style="Nav.TButton",
                   command=self.new_sheet).pack(fill="x", pady=(10, 2))

        self.settings_button = ttk.Button(sidebar, text="Settings", style="Nav.TButton",
                                          command=self.open_settings)
        self.settings_button.pack(side="bottom", fill="x")
        self.page_buttons = {
            "score": self.score_button,
            "match": self.match_button,
            "settings": self.settings_button,
        }

    def create_document_sidebar(self):
        viewport_scale = max(1, float(self.root.tk.call("tk", "scaling")) / (96 / 72))
        panel = tk.Frame(self.content, bg="white", padx=12, pady=12,
                         width=round(190 * viewport_scale),
                         highlightthickness=1, highlightbackground=self.COLORS["border"])
        panel.pack(side="right", fill="y")
        panel.pack_propagate(False)
        self.document_sidebar = panel
        wrap = round(152 * viewport_scale)
        tk.Label(panel, textvariable=self.score_name, bg="white", fg=self.COLORS["ink"],
                 font=(UI_FONT, 16, "bold"), anchor="w", wraplength=wrap,
                 justify="left").pack(fill="x")
        tk.Label(panel, textvariable=self.document_details, bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 10), wraplength=wrap, justify="left").pack(anchor="w", pady=(5, 10))
        tk.Label(panel, textvariable=self.document_state, bg="#e8f5ef", fg="#208369",
                 font=(UI_FONT, 9, "bold"), padx=10, pady=4).pack(anchor="w")
        zoom = ttk.Frame(panel)
        zoom.pack(fill="x", pady=(16, 10))
        ttk.Label(zoom, text="Score zoom").pack(anchor="w", pady=(0, 4))
        ttk.Button(zoom, text="+", command=lambda: self.change_zoom(25)).pack(fill="x")
        ttk.Button(zoom, textvariable=self.zoom_label,
                   command=lambda: self.set_zoom(100)).pack(fill="x", pady=3)
        ttk.Button(zoom, text="−", command=lambda: self.change_zoom(-25)).pack(fill="x")
        tk.Label(panel, textvariable=self.status, bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 10), wraplength=wrap, justify="left").pack(anchor="w")
        grip = ttk.Sizegrip(panel)
        grip.pack(side="bottom", anchor="se")
        grip.bind("<ButtonPress-1>", lambda _: "break"
                  if self.chrome.fullscreen or self.chrome.restored_geometry is not None else None)

    def create_workspace(self):
        workspace = tk.Frame(self.content, bg=self.COLORS["workspace"])
        workspace.pack(fill="both", expand=True)
        self.workspace = workspace
        scrollbar = ttk.Scrollbar(
            workspace,
            orient="vertical",
            style="Workspace.Vertical.TScrollbar",
        )
        scrollbar.pack(side="right", fill="y")
        horizontal = ttk.Scrollbar(workspace, orient="horizontal")
        horizontal.pack(side="bottom", fill="x")

        self.canvas = tk.Canvas(
            workspace,
            bg=self.COLORS["workspace"],
            highlightthickness=0,
            yscrollcommand=scrollbar.set,
            xscrollcommand=horizontal.set,
            yscrollincrement=24,
            xscrollincrement=24,
        )
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=self.canvas.yview)
        horizontal.config(command=self.pan_score)
        bind_mousewheel(self.canvas, on_scroll=self.pause_score_follow)
        for sequence in ("<Control-MouseWheel>", "<Control-Button-4>", "<Control-Button-5>"):
            self.canvas.bind(sequence, self.zoom_score_wheel)
        self.canvas.bind("<Configure>", self.schedule_center_score, add=True)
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
        if self.resize_pending is not None:
            self.root.after_cancel(self.resize_pending)
            self.resize_pending = None
        self.center_score(keep_center=(sum(x_view) / 2, sum(y_view) / 2))

    def pause_score_follow(self):
        if self.active_page == "match":
            self.match_window.auto_follow.set(False)

    def draw_template(self):
        if self.sheet is not None:
            draw_sheet(self.canvas, self.sheet, self.COLORS["ink"], zoom=self.score_zoom / 100)
            if self.active_page == "match":
                self.match_window.redraw_pointer()
            self.canvas.itemconfigure("document_title", fill=self.appearance.palette["text"])
            return
        self.canvas.delete("all")
        self.canvas.score_onsets = []
        self.canvas.score_note_positions = {}
        hover = get_measure_hover(self.canvas)
        hover.set_regions([])
        self.canvas._score_images = []
        score_title = (
            Path(self.score_file).name if self.score_file else "Untitled score"
        )

        # A subtle offset rectangle gives the page depth against the workspace.
        self.canvas.create_rectangle(
            78, 30, 1038, 1150,
            fill="#dbe2eb",
            outline="",
        )
        self.canvas.create_rectangle(
            70, 22, 1030, 1142,
            fill=self.COLORS["surface"],
            outline="#e1e6ed",
            width=1,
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

        for top_y in (185, 415, 645, 875):
            self.draw_piano_system(top_y)
        hover.set_regions([{"bounds": (150 + bar * 202.5, top - 8, 150 + (bar + 1) * 202.5, top + 144)}
                           for top in (185, 415, 645, 875) for bar in range(4)])

        self.canvas.configure(scrollregion=(0, 0, 1100, 1180))
        self.center_blank_score()

    def center_blank_score(self):
        width = self.canvas.winfo_width() if self.canvas.winfo_width() > 1 else 1100
        scale = min(1, max(0.2, (width - 32) / 1100))
        scale *= self.score_zoom / 100
        scroll_width = max(width, 1100 * scale + 32)
        offset = (scroll_width - 1100 * scale) / 2
        self.canvas.scale("all", 0, 0, scale, scale)
        self.canvas.move("all", offset, 0)
        self.canvas.itemconfigure("blank_score_title", font=(UI_FONT, max(8, round(25 * scale)), "bold"))
        hover = get_measure_hover(self.canvas)
        for region in hover.regions:
            x1, y1, x2, y2 = region["bounds"]
            region["bounds"] = (offset + x1 * scale, y1 * scale, offset + x2 * scale, y2 * scale)
        self.canvas.configure(scrollregion=(0, 0, scroll_width, 1180 * scale))
        self.canvas.xview_moveto(0)

    def schedule_center_score(self, event):
        if event.width == self.render_width:
            return
        if self.resize_pending is not None:
            self.root.after_cancel(self.resize_pending)
        self.resize_pending = self.root.after(120, self.center_score)

    def center_score(self, keep_center=None):
        self.resize_pending = None
        self.render_width = self.canvas.winfo_width()
        x, y = self.canvas.xview()[0], self.canvas.yview()[0]
        self.draw_template()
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
        self.show_score()
        self.cancel_sheet_load()
        self.import_error.hide()
        self.sheet = None
        self.score_file = None
        self.score_name.set("Untitled score")
        self.draw_template()
        self.document_details.set("Blank piano sheet")
        self.document_state.set("NO SCORE")
        self.canvas.yview_moveto(0)
        self.status.set("Open a score to bring your sheet music into the workspace")

    def open_score(self):
        self.show_score()
        path = filedialog.askopenfilename(
            parent=self.root,
            title="Choose a score file",
            initialdir=str(Path(__file__).resolve().parent),
            filetypes=[
                ("Score files", "*.musicxml *.mxl *.xml *.mid *.midi"),
                ("All files", "*.*")
            ]
        )

        if path:
            self.load_score(path)

    def load_score(self, path):
        self.cancel_sheet_load()
        self.import_error.hide()
        self.pending_score = str(Path(path).resolve())
        self.status.set(f"Preparing {Path(path).name}...")
        self.document_state.set("LOADING")
        self.match_button.configure(state="disabled")
        self.loading_overlay.show(path, self.cancel_loading)
        self.appearance.apply()
        try:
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
        if self.sheet_job is not None:
            self.sheet_job.close()
            self.sheet_job = None
        self.pending_score = None
        self.loading_overlay.hide()
        self.match_button.configure(state="normal")
        self.document_state.set("READY" if self.sheet else "NO SCORE")

    def cancel_loading(self):
        self.cancel_sheet_load()
        self.status.set("Loading cancelled. Your previous score is unchanged.")

    def escape_loading(self, event=None):
        if self.loading_overlay.active:
            self.cancel_loading()
            return "break"
        if self.match_panel is not None and self.match_panel.winfo_manager():
            self.close_match_panel()
            return "break"

    def poll_sheet(self):
        try:
            if self.sheet_job is not None:
                for kind, value in self.sheet_job.poll():
                    if kind == "progress":
                        self.loading_overlay.update_progress(value)
                    elif kind == "sheet":
                        # Commit only after the display images were created.
                        draw_sheet(self.canvas, value, self.COLORS["ink"], zoom=self.score_zoom / 100)
                        self.canvas.itemconfigure("document_title", fill=self.appearance.palette["text"])
                        self.sheet = value
                        self.score_file = self.pending_score
                        self.score_name.set(Path(self.score_file).name)
                        count = len(value["pages"])
                        self.document_details.set(f"{count} page{'s' if count != 1 else ''} | {value['note_count']} notes | Engraved score")
                        self.status.set("Score ready. Start matching when you're ready.")
                    elif kind == "error":
                        self.fail_score_load(value)
                        break
                if self.sheet_job is not None and self.sheet_job.terminal:
                    self.cancel_sheet_load()
        except Exception as error:
            self.fail_score_load(str(error))
        self.sheet_poll = self.root.after(50, self.poll_sheet)

    def close_sheet_loader(self, event):
        if event.widget is self.root:
            if self.resize_pending is not None:
                self.root.after_cancel(self.resize_pending)
            self.root.after_cancel(self.sheet_poll)
            if self.sheet_job is not None:
                self.sheet_job.close()
                self.sheet_job = None
            if self.piano_directory is not None:
                self.piano_directory.cleanup()

    def show_page(self, name):
        if name == "settings" and self.piano_panel is not None:
            self.piano_panel.close_midi()
            self.piano_panel.release_all()
        if self.active_page == "match" and name != "match" and self.match_window is not None:
            self.match_window.stop()
            self.close_match_panel()
            self.canvas.delete("score_pointer")
        page = self.settings_page if name == "settings" else self.content
        for other in (self.content, self.settings_page):
            if other is not None and other is not page:
                other.pack_forget()
        if not page.winfo_manager():
            page.pack(fill="both", expand=True)
        if name == "match":
            self.match_window.redraw_pointer(follow=True)
        if self.active_page != name:
            self.active_page = name
            for page_name, button in self.page_buttons.items():
                button._cantatio_base_button_style = (
                    "Selected.Nav.TButton" if page_name == name else "Nav.TButton"
                )
            self.appearance.apply()

    def show_score(self):
        self.show_page("score")

    def open_settings(self):
        if self.active_page != "settings":
            self.settings_return = self.active_page
        if self.settings_page is None or not self.settings_page.winfo_exists():
            self.settings_page = self.appearance.build_settings(
                self.page_host, on_done=lambda: self.show_page(self.settings_return))
        self.show_page("settings")

    def open_match_workspace(self):
        if self.sheet_job is not None:
            return
        if self.match_panel is not None and self.match_panel.winfo_manager():
            self.close_match_panel()
            return
        if self.piano_panel is not None and self.piano_panel.midi_port is not None:
            self.piano_panel.close_midi()
        from matching_ui import MatchWorkspace
        if self.match_panel is None:
            self.match_panel = tk.Frame(self.body, bg=self.COLORS["surface"],
                                        highlightthickness=1, highlightbackground=self.COLORS["border"])
            header = ttk.Frame(self.match_panel, padding=(10, 4))
            header.pack(fill="x")
            ttk.Label(header, text="Match music", font=(UI_FONT, 10, "bold")).pack(side="left")
            self.match_close_button = ttk.Button(header, text="×", width=3, command=self.close_match_panel)
            self.match_close_button.pack(side="right")
            self.match_window = MatchWorkspace(self.match_panel, self.score_file, score_canvas=self.canvas)
            self.match_window.pack(fill="both", expand=True)
        elif self.score_file != self.match_window.score_file:
            self.match_window.load_score(self.score_file)
        self.show_page("match")
        self.body.update_idletasks()
        self.place_match_panel()
        self.match_panel.lift()

    def close_match_panel(self):
        self.match_panel.place_forget()

    def reposition_match_panel(self, event):
        if self.match_panel is not None and self.match_panel.winfo_manager():
            self.place_match_panel()

    def place_match_panel(self):
        margin = 8
        button_right = self.match_button.winfo_rootx() + self.match_button.winfo_width()
        x = button_right - self.body.winfo_rootx() - margin
        y = self.match_button.winfo_rooty() - self.body.winfo_rooty() + 4
        width = min(self.match_panel.winfo_reqwidth(), max(1, self.body.winfo_width() - 2 * margin))
        x = max(margin, min(x, self.body.winfo_width() - width - margin))
        y = max(margin, min(y, self.body.winfo_height() - self.match_panel.winfo_reqheight() - margin))
        self.match_panel.place(x=x, y=y, width=width)

    def toggle_piano(self):
        from piano import PianoPanel

        if self.piano_panel is not None and self.piano_panel.winfo_ismapped():
            self.close_piano()
            return
        self.show_score()
        if self.piano_panel is None:
            self.piano_panel = PianoPanel(self.content, self.load_piano_recording,
                                          self.save_sheet, self.close_piano)
            self.appearance.apply()
        self.piano_panel.pack(side="bottom", fill="x", before=self.workspace)
        self.piano_panel.refresh_midi()
        self.canvas.focus_set()

    def close_piano(self):
        if self.piano_panel.recording:
            self.piano_panel.finish_recording()
        self.piano_panel.close_midi()
        self.piano_panel.release_all()
        self.piano_panel.sound.close()
        self.piano_panel.pack_forget()

    def load_piano_recording(self, data):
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

    def save_sheet(self, data):
        filename = filedialog.asksaveasfilename(
            parent=self.root, title="Save piano recording", initialfile="Piano recording.musicxml",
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
