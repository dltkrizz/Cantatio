"""Translate computer key events in one Tk window into MIDI messages."""
import sys

from mido import Message


COMPUTER_KEYBOARD = "Computer keyboard"
KEYS = dict(zip("awsedftgyhujk", range(60, 73)))
KEY_HINT = "A S D F G H J K: white keys | W E T Y U: black keys | Z / X: octave down / up"
# Tk on Windows uses Mod1 (0x0008) for Num Lock and 0x20000 for Alt.
SHORTCUT_MASK = 0x0004 | (0x20000 if sys.platform == "win32" else 0x0008)

def piano_key(event):
    if sys.platform == "win32" and 65 <= event.keycode <= 90:
        return chr(event.keycode).lower()
    return event.keysym.lower()


class ComputerKeyboard:
    def __init__(self, owner, send, *, focus=True):
        self.window = owner.winfo_toplevel()
        self.send = send
        self.transpose = 0
        self.held = {}
        self.releases = {}
        self.bindings = [(event, self.window.bind(event, callback, add=True))
                         for event, callback in (("<KeyPress>", self.press),
                                                 ("<KeyRelease>", self.release),
                                                 ("<FocusOut>", self.focus_out))]
        if focus:
            owner.focus_set()

    def press(self, event):
        key = piano_key(event)
        if key not in KEYS and key not in ("z", "x"):
            return
        widget = event.widget
        if event.state & SHORTCUT_MASK or widget.winfo_class() in {
                "Entry", "TEntry", "Text", "Spinbox", "TSpinbox"}:
            return
        if widget.winfo_class() == "TCombobox" and not {"disabled", "readonly"}.intersection(widget.state()):
            return
        pending = self.releases.pop(key, None)
        if pending is not None:
            self.window.after_cancel(pending)
        if key not in self.held:
            if key in ("z", "x"):
                self.transpose = max(-60, min(48, self.transpose + (12 if key == "x" else -12)))
                self.held[key] = None
            else:
                note = KEYS[key] + self.transpose
                already_held = note in self.held.values()
                self.held[key] = note
                if not already_held:
                    self.send(Message("note_on", note=note, velocity=80))
        return "break"

    def release(self, event):
        key = piano_key(event)
        if key in self.held:
            if key not in self.releases:
                self.releases[key] = self.window.after_idle(self.finish_release, key)
            return "break"

    def finish_release(self, key):
        self.releases.pop(key, None)
        note = self.held.pop(key)
        if note is not None and note not in self.held.values():
            self.send(Message("note_off", note=note, velocity=0))

    def release_all(self):
        for pending in self.releases.values():
            self.window.after_cancel(pending)
        for key in tuple(self.held):
            self.finish_release(key)

    def focus_out(self, event):
        if event.widget is self.window:
            self.release_all()

    def close(self):
        self.release_all()
        for event, binding in self.bindings:
            self.window.unbind(event, binding)
        self.bindings.clear()
