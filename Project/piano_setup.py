"""Guided microphone sampling for a named piano."""
import sqlite3
import tkinter as tk
from tkinter import ttk

from matching_engine import Job
from piano_profiles import ANCHORS, GENERIC, note_name, save_profile


class PianoSetup(tk.Toplevel):
    def __init__(self, parent, device, saved):
        super().__init__(parent)
        self.title("Set up piano")
        self.transient(parent.winfo_toplevel())
        self.device = device
        self.saved = saved
        self.rows = []
        self.recording = None
        self.replaying = False
        self.job = self.timer = None
        body = ttk.Frame(self, padding=16)
        body.pack(fill="both", expand=True)
        ttk.Label(body, text="Piano name").pack(anchor="w")
        self.name = ttk.Entry(body, width=38)
        self.name.pack(fill="x")
        self.prompt = ttk.Label(body)
        self.prompt.pack(anchor="w", pady=(12, 4))
        self.status = ttk.Label(body, text="Click Record, then wait for the cue. Use one key at a time.",
                                wraplength=360)
        self.status.pack(anchor="w", fill="x")
        self.listen = ttk.Button(body, text="Listen to last recording", command=self.replay, state="disabled")
        self.listen.pack(anchor="w", pady=(8, 0))
        bar = ttk.Frame(body)
        bar.pack(fill="x", pady=(12, 0))
        self.action = ttk.Button(bar, command=self.advance)
        self.action.pack(side="left")
        self.skip_button = ttk.Button(bar, text="Skip A0", command=self.skip_key)
        self.skip_button.pack(side="left", padx=3)
        self.back = ttk.Button(bar, text="Redo previous key", command=self.redo)
        self.back.pack(side="left", padx=6)
        ttk.Button(bar, text="Cancel", command=self.destroy).pack(side="right")
        self.bind("<Destroy>", self.cleanup, add=True)
        self.update_prompt()
        self.grab_set()
        self.name.focus_set()

    def update_prompt(self):
        count = len(self.rows)
        done = count == len(ANCHORS)
        self.prompt.configure(text="Ready to save" if done else
                              f"Key {count + 1} of {len(ANCHORS)}: {note_name(ANCHORS[count])}")
        action = "Record"
        if done:
            action = "Save piano" if any(row is not None for row in self.rows) else "Use generic piano"
        self.action.configure(text=action, state="normal")
        if done and action == "Use generic piano":
            self.prompt.configure(text="All keys skipped")
        self.back.configure(state="normal" if count else "disabled")
        if self.recording is not None:
            self.listen.configure(state="normal", text=f"Listen to last recording ({note_name(self.recording[0])})")
        if not done:
            self.skip_button.pack(side="left", before=self.back, padx=3)
            self.skip_button.configure(text=f"Skip {note_name(ANCHORS[count])}", state="normal")
        else:
            self.skip_button.pack_forget()

    def skip_key(self):
        key = ANCHORS[len(self.rows)]
        self.rows.append(None)
        message = f"{note_name(key)} skipped."
        if len(self.rows) == len(ANCHORS) and all(row is None for row in self.rows):
            message += " Use the generic piano or redo a key to record a sample."
        self.status.configure(text=message)
        self.update_prompt()

    def redo(self):
        self.rows.pop()
        self.status.configure(text="Click Record to replace this sample.")
        self.update_prompt()

    def replay(self):
        if self.job is not None or self.recording is None:
            return
        key, rate, samples = self.recording
        try:
            self.job = Job("replay", rate=rate, samples=samples)
        except (OSError, RuntimeError) as error:
            self.status.configure(text=str(error))
            return
        self.replaying = True
        self.listen.configure(text=f"Playing {note_name(key)}...")
        self.wait_for_job()

    def advance(self):
        if len(self.rows) == len(ANCHORS) and all(row is None for row in self.rows):
            self.saved(GENERIC)
            self.destroy()
            return
        name = self.name.get().strip()
        if not name:
            self.status.configure(text="Enter a name for this piano.")
            return
        try:
            if len(self.rows) == len(ANCHORS):
                save_profile(name, self.rows)
                self.saved(name)
                self.destroy()
                return
            self.job = Job("template", key=ANCHORS[len(self.rows)], device=self.device)
        except (OSError, ValueError, sqlite3.Error, RuntimeError) as error:
            self.status.configure(text=str(error))
            return
        self.status.configure(text="Opening microphone. Please wait...")
        self.wait_for_job()

    def wait_for_job(self):
        self.listen.configure(state="disabled")
        self.action.configure(state="disabled")
        self.skip_button.configure(state="disabled")
        self.back.configure(state="disabled")
        self.timer = self.after(40, self.poll)

    def poll(self):
        self.timer = None
        for kind, value in self.job.poll():
            if kind == "recording":
                self.recording = value
            elif kind == "complete" and not self.replaying:
                self.rows.append(value)
                self.status.configure(text="Sample accepted.")
            elif kind in ("error", "status"):
                self.status.configure(text=value)
        if self.job.terminal:
            self.job.close()
            self.job = None
            self.replaying = False
            self.update_prompt()
        else:
            self.timer = self.after(40, self.poll)

    def cleanup(self, event):
        if event.widget is self:
            if self.timer is not None:
                self.after_cancel(self.timer)
            if self.job is not None:
                self.job.close()
