from pathlib import Path
from types import SimpleNamespace
import tkinter as tk
import unittest
from PIL import ImageTk

from sheet_music import load_sheet
from test import MusicApp


class MeasureHoverTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.sheet = load_sheet(Path(__file__).with_name("score.musicxml"))

    def setUp(self):
        self.root = tk.Tk()
        self.app = MusicApp(self.root)
        self.root.update()

    def tearDown(self):
        self.root.destroy()

    def test_engraved_measure_darkens_and_clears_when_leaving(self):
        self.assertEqual(self.sheet["note_count"], 4)
        self.app.sheet = self.sheet
        self.app.draw_template()
        self.root.update()
        hover = self.app.canvas.measure_hover
        self.assertEqual(len(hover.regions), 1)
        x1, y1, x2, y2 = hover.regions[0]["bounds"]
        hover.motion(SimpleNamespace(x=(x1 + x2) / 2 - self.app.canvas.canvasx(0),
                                     y=(y1 + y2) / 2 - self.app.canvas.canvasy(0)))
        self.root.update_idletasks()
        self.assertEqual(hover.active, 0)
        self.assertEqual(len(self.app.canvas.find_withtag("measure_hover")), 1)
        highlighted = ImageTk.getimage(hover.photo).convert("RGB")
        self.assertLess(max(highlighted.getpixel((0, 0))), 255)
        self.assertTrue(self.app.canvas.find_withtag("score_page"))
        hover.leave()
        self.assertFalse(self.app.canvas.find_withtag("measure_hover"))
        self.assertIsNone(hover.photo)

    def test_blank_template_switches_bars_and_tracks_scrolling(self):
        hover = self.app.canvas.measure_hover
        self.assertEqual(len(hover.regions), 16)
        hover.motion(SimpleNamespace(x=200, y=220))
        self.root.update_idletasks()
        self.assertEqual(hover.active, 0)
        hover.motion(SimpleNamespace(x=400, y=220))
        self.root.update_idletasks()
        self.assertEqual(hover.active, 1)
        self.app.canvas.yview_scroll(8, "units")
        self.root.update()
        self.assertNotEqual(hover.active, 1)
        self.app.new_sheet()
        self.assertFalse(self.app.canvas.find_withtag("measure_hover"))

    def test_imported_score_switches_between_adjacent_measures(self):
        from copy import deepcopy
        import tempfile
        import xml.etree.ElementTree as ET
        tree = ET.parse(Path(__file__).with_name("score.musicxml"))
        part = tree.getroot().find("part")
        base = part.find("measure")
        for index in range(1, 8):
            measure = deepcopy(base)
            measure.set("number", str(index + 1))
            for attributes in measure.findall("attributes"):
                measure.remove(attributes)
            part.append(measure)
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "bars.musicxml"
            tree.write(path, encoding="utf-8", xml_declaration=True)
            self.app.sheet = load_sheet(path)
        self.app.draw_template()
        self.root.update()
        hover = self.app.canvas.measure_hover
        self.assertEqual(len(hover.regions), 8)
        for index in (0, 1):
            x1, y1, x2, y2 = hover.regions[index]["bounds"]
            hover.motion(SimpleNamespace(x=(x1 + x2) / 2 - self.app.canvas.canvasx(0),
                                         y=(y1 + y2) / 2 - self.app.canvas.canvasy(0)))
            self.root.update_idletasks()
            self.assertEqual(hover.active, index)
            self.assertEqual(len(self.app.canvas.find_withtag("measure_hover")), 1)


if __name__ == "__main__":
    unittest.main()
