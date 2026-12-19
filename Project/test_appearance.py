import json
from pathlib import Path
import tempfile
import tkinter as tk
import unittest
from unittest.mock import Mock, patch

from appearance import Appearance, THEMES
from test import MusicApp
from matching_ui import MatchWorkspace


class AppearanceTests(unittest.TestCase):
    def test_information_opens_below_its_button_inside_the_main_window(self):
        app = MusicApp(self.root)
        self.root.update()
        app.information_button.invoke()
        self.root.update()
        panel = app.information_panel
        button = app.information_button
        self.assertIs(panel.winfo_toplevel(), self.root)
        self.assertEqual(panel.winfo_rooty(), button.winfo_rooty() + button.winfo_height() + 8)
        self.assertEqual(panel.winfo_rootx() + panel.winfo_width(), button.winfo_rootx() + button.winfo_width())
        panel.event_generate("<ButtonPress-1>", x=4, y=4)
        self.assertIs(app.information_panel, panel)
        app.home.event_generate("<ButtonPress-1>", x=4, y=4)
        self.assertIsNone(app.information_panel)
        button.invoke()
        button.invoke()
        self.assertIsNone(app.information_panel)

    def test_library_background_matches_and_light_title_bar_restores(self):
        with patch("test.Path.home", return_value=Path(self.directory.name)):
            app = MusicApp(self.root)
        logo = app.title_bar.winfo_children()[0]
        for name in ("Midnight", "Light", "Dark", "Light"):
            app.appearance.apply(name)
            palette = app.appearance.palette
            self.assertEqual(app.recent_list.cget("bg"), app.recent_list.master.cget("bg"))
            self.assertEqual(app.recent_list.winfo_manager(), "canvas")
            expected = palette["surface" if name == "Light" else "header"]
            self.assertEqual(app.title_bar.cget("bg"), expected)
            self.assertEqual(logo.cget("fg"), palette["text"] if name == "Light" else "#ffffff")
            self.assertEqual(app.close_title_button.cget("bg"), expected)

    def test_library_opens_by_filename_with_previous_library_data(self):
        directory = Path(self.directory.name)
        score = directory / "Original.musicxml"
        score.write_text("fixture", encoding="utf-8")
        library = directory / ".cantatio-library.json"
        saved = {"files": [str(score)], "names": {str(score): "Practice take"}}
        library.write_text(json.dumps(saved), encoding="utf-8")
        with patch("test.Path.home", return_value=directory):
            app = MusicApp(self.root)
        self.root.update()
        card = app.library_cards[str(score)]
        self.assertEqual(card["title"].cget("text"), score.name)
        self.assertTrue(str(card["preview"].cget("image")))
        card["preview"].event_generate("<ButtonPress-1>", x=4, y=4)
        self.root.update()
        self.assertIsNotNone(app.library_dropdown)
        practice_button = app.library_dropdown.mode_buttons["practice"][0]
        with patch.object(app, "load_score") as load:
            practice_button.invoke()
            load.assert_called_once_with(str(score.resolve()))
        self.assertIsNone(app.library_dropdown)
        self.assertEqual(json.loads(library.read_text(encoding="utf-8")), saved)
        self.assertTrue(score.is_file())

    def test_device_choice_changes_language_without_changing_its_value(self):
        from keyboard_midi import COMPUTER_KEYBOARD
        from ui_components import LocalizedChoices

        app = MusicApp(self.root)
        device = tk.StringVar(self.root, "Default")
        menu = LocalizedChoices(self.root, device, ("Default", COMPUTER_KEYBOARD, "USB Piano"))
        menu.current(1)
        menu.event_generate("<<ComboboxSelected>>")
        for code, label in (("zh-TW", "電腦鍵盤"), ("id", "Keyboard komputer"),
                            ("en", "Computer keyboard")):
            app.appearance.language = code
            app.appearance.apply()
            self.assertEqual(menu.get(), label)
            self.assertEqual(device.get(), COMPUTER_KEYBOARD)
            self.assertEqual(menu.cget("values")[-1], "USB Piano")

    def test_title_actions_fit_and_language_cards_save(self):
        app = MusicApp(self.root)
        self.root.geometry("820x620")
        app.appearance.text_size.set("Big")
        app.appearance.apply()
        self.root.update()
        buttons = {child.cget("text"): child for child in app.title_bar.winfo_children()
                   if child.winfo_class() == "TButton"}
        for key in ("Home", "Settings", "Information"):
            button = buttons[key]
            self.assertGreaterEqual(button.winfo_height(), button.winfo_reqheight())
            self.assertGreaterEqual(button.winfo_width(), button.winfo_reqwidth())
        app.open_settings()
        self.root.update()
        footer, _, canvas = app.settings_page.winfo_children()
        self.assertFalse(any(widget.cget("text") == "Language" for widget in footer.winfo_children()))
        canvas.yview_moveto(1)
        self.assertAlmostEqual(canvas.yview()[1], 1)
        for code, label in (("zh-TW", "首頁"), ("id", "Beranda"), ("en", "Home")):
            app.appearance.language_buttons[code].invoke()
            self.assertEqual(buttons["Home"].cget("text"), label)
            self.assertEqual(Appearance(self.root, self.path).language, code)
        # Clicking the cantatio. logo returns to Home just like the Home button.
        self.assertFalse(app.home.winfo_manager())
        app.logo_label.event_generate("<ButtonPress-1>", x=10, y=10)
        self.root.update()
        self.assertEqual(app.home.winfo_manager(), "pack")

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
