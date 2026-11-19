from ui_fonts import UI_FONT
"""A themed splash that initializes the app before revealing its main window."""
import time
import tkinter as tk
from tkinter import ttk

from ui_components import configure_theme
from logo_font import logo_font


class StartupScreen:
    def __init__(self, root, build_app, minimum_ms=1000):
        self.root = root
        self.build_app = build_app
        self.minimum_ms = minimum_ms
        self.started = time.monotonic()
        self.pending = None
        self.app = None
        self.root.withdraw()
        appearance = configure_theme(root)
        p = appearance.palette
        self.window = tk.Toplevel(root)
        self.window.overrideredirect(True)
        self.window.configure(bg=p["border"])
        width, height = 440, 240
        x = max(0, (root.winfo_screenwidth() - width) // 2)
        y = max(0, (root.winfo_screenheight() - height) // 2)
        self.window.geometry(f"{width}x{height}+{x}+{y}")
        body = tk.Frame(self.window, bg=p["surface"], padx=36, pady=30)
        body.pack(fill="both", expand=True, padx=1, pady=1)
        tk.Label(body, text="cantatio.", font=logo_font(root, 29),
                 bg=p["surface"], fg=p["text"]).pack(pady=(7, 0))
        tk.Label(body, text="your music space", font=(UI_FONT, 10),
                 bg=p["surface"], fg=p["muted"]).pack(pady=(5, 26))
        self.progress = ttk.Progressbar(body, mode="indeterminate", style="Load.Horizontal.TProgressbar")
        self.progress.pack(fill="x")
        self.message = tk.StringVar(master=root, value="Preparing your workspace...")
        tk.Label(body, textvariable=self.message, bg=p["surface"], fg=p["muted"],
                 font=(UI_FONT, 10), wraplength=420).pack(pady=(12, 0))
        self.progress.start(12)
        self.window.bind("<Escape>", lambda _: self.close())
        self.window.bind("<Destroy>", self._destroy, add=True)
        self.window.protocol("WM_DELETE_WINDOW", self.close)
        self.pending = self.root.after(80, self.prepare)

    def prepare(self):
        self.pending = None
        try:
            self.app = self.build_app(self.root)
            self.message.set("Your workspace is ready")
            remaining = max(0, self.minimum_ms - int((time.monotonic() - self.started) * 1000))
            self.pending = self.root.after(remaining, self.reveal)
        except Exception as error:
            self.progress.stop()
            self.message.set(f"Could not open Cantatio: {error}")
            ttk.Button(self.progress.master, text="Close", command=self.close).pack(pady=(10, 0))

    def reveal(self):
        self.pending = None
        self.progress.stop()
        self.root.deiconify()
        self.root.lift()
        self.window.destroy()

    def close(self):
        if self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None
        self.progress.stop()
        self.root.destroy()

    def _destroy(self, event):
        if event.widget is self.window and self.pending is not None:
            self.root.after_cancel(self.pending)
            self.pending = None


def launch(build_app):
    from ui_fonts import enable_high_dpi
    enable_high_dpi()
    root = tk.Tk()
    startup = StartupScreen(root, build_app)
    root.mainloop()
    return startup
