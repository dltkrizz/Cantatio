from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from appearance import Appearance, THEMES
from test import MusicApp
from matching_ui import MatchWorkspace


class AppearanceTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory()
        self.path = Path(self.directory.name) / "settings.json"
        self.patch = patch("appearance.SETTINGS_PATH", self.path)
        self.patch.start()
        self.root = tk.Tk()
        self.root.geometry("1000x700")

    def tearDown(self):
        self.root.destroy()
        self.patch.stop()
        self.directory.cleanup()

    def test_theme_persists_and_corrupt_preferences_fall_back(self):
        theme = Appearance(self.root, self.path)
        theme.apply("Midnight", persist=True)
        self.assertEqual(Appearance(self.root, self.path).name, "Midnight")
        self.path.write_text("invalid json")
        self.assertEqual(Appearance(self.root, self.path).name, "Light")

    def test_settings_text_size_updates_labels_and_persists_with_theme(self):
        app = MusicApp(self.root)
        label = app.sidebar.winfo_children()[0]
        medium = int(self.root.tk.splitlist(label.cget("font"))[1])
        app.appearance.apply("Dark", persist=True)
        app.open_settings()
        choices = app.appearance.text_size_buttons
        for choice, expected_size in (("Big", medium + 2), ("Small", medium - 2), ("Medium", medium)):
            choices[choice].invoke()
            self.assertTrue(choices[choice].cget("image"))
            self.assertEqual(choices[choice].cget("text").strip(), choice)
            self.assertEqual(choices[choice]._cantatio_base_button_style, "Selected.Theme.TButton")
            self.assertEqual(int(self.root.tk.splitlist(label.cget("font"))[1]), expected_size)
            saved = Appearance(self.root, self.path)
            self.assertEqual(saved.text_size.get(), choice)
            self.assertEqual(saved.name, "Dark")

    def test_reusing_a_rounded_variant_does_not_reconfigure_the_theme(self):
        from tkinter import ttk
        from rounded_buttons import configure_rounded_buttons

        theme = Appearance(self.root, self.path)
        theme.apply("Midnight")
        style = ttk.Style(self.root)
        style.layout = Mock(wraps=style.layout)
        style.configure = Mock(wraps=style.configure)
        style.map = Mock(wraps=style.map)
        first = configure_rounded_buttons(self.root, style, theme.palette, theme.name, base_style="Session.Nav.TButton")
        second = configure_rounded_buttons(self.root, style, theme.palette, theme.name, base_style="Session.Nav.TButton")
        self.assertEqual(first, second)
        style.layout.assert_called_once()
        style.configure.assert_called_once()
        style.map.assert_called_once()

    def test_settings_selection_saves_and_updates_existing_editor(self):
        from tkinter import ttk
        app = MusicApp(self.root)
        app.settings_button.invoke()
        window = app.appearance.settings_window
        choice = app.appearance.theme_buttons["Midnight"]
        choice.invoke()
        self.assertEqual(app.appearance.name, "Midnight")
        self.assertEqual(app.canvas["bg"], THEMES["Midnight"]["workspace"])
        self.assertEqual(Appearance(self.root, self.path).name, "Midnight")

    def test_theme_buttons_replace_header_toggle_and_persist_selection(self):
        app = MusicApp(self.root)
        self.assertFalse(hasattr(app, "mode_button"))
        self.assertFalse(hasattr(app.appearance, "transition"))
        app.settings_button.invoke()
        buttons = app.appearance.theme_buttons
        self.assertEqual(set(buttons), {"Light", "Dark", "Midnight"})
        self.assertTrue(all(str(button["image"]) for button in buttons.values()))
        self.assertEqual([int(button.grid_info()["column"]) for button in buttons.values()], [0, 1, 2])
        self.assertTrue(all(str(button["compound"]) == "top" for button in buttons.values()))
        buttons["Dark"].invoke()
        self.assertEqual(app.appearance.name, "Dark")
        self.assertEqual(buttons["Dark"]._cantatio_base_button_style, "Selected.Theme.TButton")
        self.assertEqual(buttons["Light"]._cantatio_base_button_style, "Theme.TButton")
        self.assertEqual(Appearance(self.root, self.path).name, "Dark")
        buttons["Light"].invoke()
        self.assertEqual(app.appearance.name, "Light")

    def test_editor_and_loading_screen_change_without_losing_document(self):
        app = MusicApp(self.root)
        original_items = app.canvas.find_all()
        app.loading_overlay.show("sample.xml", lambda: None)
        for name, palette in THEMES.items():
            app.appearance.apply(name)
            self.assertEqual(app.canvas.cget("bg"), palette["workspace"])
            self.assertEqual(app.loading_overlay.cget("bg"), palette["workspace"])
            self.assertEqual(app.canvas.find_all(), original_items)
            self.assertTrue(app.loading_overlay.active)
        app.loading_overlay.hide()

    def test_live_plot_recolors_and_keeps_position_and_settings_singleton(self):
        with patch.object(MatchWorkspace, "refresh_devices"), patch.object(MatchWorkspace, "load_score"):
            ui = MatchWorkspace(self.root)
        ui.pack(fill="both", expand=True)
        ui.notes = [(0., 1., 60), (100., 1., 72)]
        ui._draw_notes()
        self.root.update()
        ui.auto_follow.set(False)
        ui._show_beat(50.)
        ui.canvas.xview_moveto(.4)
        position = ui.canvas.xview()[0]
        ui.appearance.apply("Dark")
        self.assertEqual(ui.canvas.cget("bg"), THEMES["Dark"]["surface"])
        self.assertAlmostEqual(ui.canvas.xview()[0], position, places=2)
        self.assertEqual(ui.beat, 50.)
        self.assertFalse(ui.auto_follow.get())
        ui.appearance.open_settings()
        first = ui.appearance.settings_window
        ui.appearance.open_settings()
        self.assertIs(first, ui.appearance.settings_window)
        first.destroy()
        ui.destroy()
        self.assertFalse(ui.appearance.listeners)


if __name__ == "__main__":
    unittest.main()
