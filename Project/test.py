from ui_fonts import UI_FONT
import tkinter as tk
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from canvas_scroll import bind_mousewheel
from matching_engine import Job
from sheet_music import draw_sheet
from measure_hover import get_measure_hover
from logo_font import logo_font
from ui_components import LoadingOverlay, ImportErrorBanner, configure_theme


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
        self.settings_page = None
        self.active_page = "score"
        self.settings_return = "score"
        self.sheet = None
        self.sheet_job = None
        self.pending_score = None
        self.resize_pending = None
        self.render_width = None

        self.create_toolbar()
        self.create_status_bar()
        body = tk.Frame(self.root, bg=self.COLORS["workspace"])
        body.pack(fill="both", expand=True)
        self.create_sidebar(body)
        self.page_host = tk.Frame(body, bg=self.COLORS["workspace"])
        self.page_host.pack(side="left", fill="both", expand=True)
        self.content = tk.Frame(self.page_host, bg=self.COLORS["workspace"])
        self.content.pack(fill="both", expand=True)
        self.create_document_header()
        self.create_workspace()
        self.draw_template()
        self.sheet_poll = self.root.after(50, self.poll_sheet)
        self.root.bind("<Destroy>", self.close_sheet_loader, add=True)
        self.root._cantatio_settings_handler = self.open_settings
        self.appearance.apply()

    def create_toolbar(self):
        toolbar = tk.Frame(self.root, bg=self.COLORS["ink"], padx=24, pady=12)
        toolbar.pack(side="top", fill="x")
        tk.Label(toolbar, text="cantatio.", font=logo_font(self.root, 23),
                 fg="white", bg=self.COLORS["ink"]).pack(side="left")
        self.open_button = ttk.Button(
            toolbar, text="Open score", style="Primary.TButton", command=self.open_score
        )
        self.open_button.pack(side="right")
        self.root.bind("<Control-o>", lambda _: self.open_score())
        self.root.bind("<Control-comma>", lambda _: self.open_settings())
        self.root.bind("<Escape>", self.escape_loading, add=True)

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

    def create_document_header(self):
        panel = tk.Frame(self.content, bg="white", padx=24, pady=9,
                         highlightthickness=1, highlightbackground=self.COLORS["border"])
        panel.pack(side="top", fill="x")
        self.document_header = panel
        tk.Label(panel, textvariable=self.document_state, bg="#e8f5ef", fg="#208369",
                 font=(UI_FONT, 9, "bold"), padx=10, pady=4).pack(side="right", padx=(12, 0))
        details = tk.Frame(panel, bg="white")
        details.pack(side="left", fill="x", expand=True)
        tk.Label(details, textvariable=self.score_name, bg="white", fg=self.COLORS["ink"],
                 font=(UI_FONT, 17, "bold"), anchor="w").pack(fill="x", pady=(0, 2))
        tk.Label(details, textvariable=self.document_details, bg="white", fg=self.COLORS["muted"],
                 font=(UI_FONT, 10)).pack(anchor="w")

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

        self.canvas = tk.Canvas(
            workspace,
            bg=self.COLORS["workspace"],
            highlightthickness=0,
            yscrollcommand=scrollbar.set,
            yscrollincrement=24,
            xscrollincrement=24,
        )
        self.canvas.pack(side="left", fill="both", expand=True)
        scrollbar.config(command=self.canvas.yview)
        bind_mousewheel(self.canvas, on_scroll=self.pause_score_follow)
        self.canvas.bind("<Configure>", self.schedule_center_score, add=True)
        self.import_error = ImportErrorBanner(workspace)
        self.loading_overlay = LoadingOverlay(workspace)

    def pause_score_follow(self):
        if self.active_page == "match":
            self.match_window.auto_follow.set(False)

    def create_status_bar(self):
        status_bar = tk.Frame(
            self.root,
            bg=self.COLORS["surface"],
            padx=28,
            pady=9,
            highlightthickness=1,
            highlightbackground=self.COLORS["border"],
        )
        status_bar.pack(side="bottom", fill="x")

        tk.Label(
            status_bar,
            textvariable=self.status,
            font=(UI_FONT, 10),
            fg=self.COLORS["muted"],
            bg=self.COLORS["surface"],
            anchor="w",
        ).pack(side="left")

    def draw_template(self):
        if self.sheet is not None:
            draw_sheet(self.canvas, self.sheet, self.COLORS["ink"])
            if self.active_page == "match":
                self.match_window.redraw_pointer()
            self.canvas.itemconfigure("document_title", fill=self.appearance.palette["text"])
            return
        self.canvas.delete("all")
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
        offset = (width - 1100 * scale) / 2
        self.canvas.scale("all", 0, 0, scale, scale)
        self.canvas.move("all", offset, 0)
        hover = get_measure_hover(self.canvas)
        for region in hover.regions:
            x1, y1, x2, y2 = region["bounds"]
            region["bounds"] = (offset + x1 * scale, y1 * scale, offset + x2 * scale, y2 * scale)
        self.canvas.configure(scrollregion=(0, 0, width, 1180 * scale))
        self.canvas.xview_moveto(0)

    def schedule_center_score(self, event):
        if event.width == self.render_width:
            return
        if self.resize_pending is not None:
            self.root.after_cancel(self.resize_pending)
        self.resize_pending = self.root.after(120, self.center_score)

    def center_score(self):
        self.resize_pending = None
        self.render_width = self.canvas.winfo_width()
        position = self.canvas.yview()[0]
        self.draw_template()
        self.canvas.yview_moveto(position)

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

    def poll_sheet(self):
        try:
            if self.sheet_job is not None:
                for kind, value in self.sheet_job.poll():
                    if kind == "progress":
                        self.loading_overlay.update_progress(value)
                    elif kind == "sheet":
                        # Commit only after the display images were created.
                        draw_sheet(self.canvas, value, self.COLORS["ink"])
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

    def show_page(self, name):
        if self.active_page == "match" and name != "match" and self.match_window is not None:
            self.match_window.stop()
            self.match_window.pack_forget()
            self.canvas.delete("score_pointer")
        for page in (self.content, self.settings_page):
            if page is not None and page.winfo_exists():
                page.pack_forget()
        page = self.settings_page if name == "settings" else self.content
        page.pack(fill="both", expand=True)
        if name == "match":
            self.match_window.pack(fill="x", before=self.workspace)
            self.match_window.redraw_pointer()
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
        from matching_ui import MatchWorkspace
        if self.match_window is None or not self.match_window.winfo_exists():
            self.match_window = MatchWorkspace(self.content, self.score_file, score_canvas=self.canvas)
        elif self.score_file != self.match_window.score_file:
            self.match_window.load_score(self.score_file)
        self.show_page("match")

    def save_sheet(self):
        messagebox.showinfo(
            "Save",
            "Saving will be added after we create the note data."
        )


if __name__ == "__main__":
    import multiprocessing
    from startup import launch
    multiprocessing.freeze_support()
    launch(MusicApp)
