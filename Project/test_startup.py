import time
import tkinter as tk
import unittest

from startup import StartupScreen


class StartupTests(unittest.TestCase):
    def setUp(self):
        self.root = tk.Tk()

    def tearDown(self):
        try:
            self.root.destroy()
        except tk.TclError:
            pass

    def wait(self, condition):
        deadline = time.monotonic() + 3
        while not condition() and time.monotonic() < deadline:
            self.root.update()
            time.sleep(.01)
        self.assertTrue(condition())

    def test_splash_precedes_editor_and_reveals_when_ready(self):
        from test import MusicApp
        splash = StartupScreen(self.root, MusicApp, minimum_ms=150)
        self.assertEqual(self.root.state(), "withdrawn")
        self.root.update()
        self.assertTrue(splash.window.winfo_ismapped())
        self.wait(lambda: not splash.window.winfo_exists())
        self.assertIsInstance(splash.app, MusicApp)
        self.assertEqual(self.root.state(), "normal")

    def test_initialization_error_stays_visible(self):
        def fail(root):
            raise RuntimeError("Test startup error")
        splash = StartupScreen(self.root, fail, minimum_ms=0)
        self.wait(lambda: "Test startup error" in splash.message.get())
        self.assertEqual(self.root.state(), "withdrawn")
        self.assertTrue(splash.window.winfo_exists())
        splash.close()

    def test_close_cancels_initialization(self):
        calls = []
        splash = StartupScreen(self.root, lambda root: calls.append(True))
        splash.close()
        self.assertFalse(calls)
        self.assertIsNone(splash.pending)


if __name__ == "__main__":
    unittest.main()
