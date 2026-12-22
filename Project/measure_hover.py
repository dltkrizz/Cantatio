"""Measure hit testing and a subtle, notation-preserving hover tint."""
from collections import OrderedDict
import math
import re
import xml.etree.ElementTree as ET

_HOVER_DIM_LUT = tuple(round(v * 0.94) for v in range(256)) * 3


def measure_bounds(svg, width, height, note_centers=None):
    root = svg if isinstance(svg, ET.Element) else ET.fromstring(svg)
    regions = []

    def visit(element, sx, sy, tx, ty, viewport, measure=None):
        tag = element.tag.split("}")[-1]
        if tag == "svg":
            box = [float(v) for v in element.get("viewBox", "").split()]
            if len(box) == 4:
                x, y, w, h = box
                sx, sy = sx * viewport[0] / w, sy * viewport[1] / h
                tx, ty = tx - x * sx, ty - y * sy
                viewport = (w, h)
        for operation, args in re.findall(r"(translate|scale)\(([^)]+)\)", element.get("transform", "")):
            values = [float(v) for v in re.split(r"[ ,]+", args.strip())]
            if operation == "translate":
                tx += sx * values[0]
                ty += sy * (values[1] if len(values) > 1 else 0)
            else:
                sx *= values[0]
                sy *= values[1] if len(values) > 1 else values[0]
        classes = element.get("class", "").split()
        if note_centers is not None and "note" in classes and "bounding-box" not in classes:
            for child in element:
                if {"note", "bounding-box"}.issubset(child.get("class", "").split()):
                    rect = next(iter(child), None)
                    if rect is not None:
                        note_width = float(rect.get("width"))
                        x = float(rect.get("x")) + note_width / 2
                        y = float(rect.get("y")) + float(rect.get("height")) / 2
                        note_centers[element.get("id")] = (tx + x * sx, ty + y * sy, note_width * sx)
                    break
        if "measure" in classes and "bounding-box" not in classes:
            measure = {"id": element.get("id"), "rects": []}
            regions.append(measure)
        if measure is not None and "staff" in classes and "bounding-box" in classes:
            for rect in element:
                if rect.tag.split("}")[-1] == "rect":
                    x, y = float(rect.get("x", 0)), float(rect.get("y", 0))
                    w, h = float(rect.get("width", 0)), float(rect.get("height", 0))
                    if w > 0 and h > 0:
                        measure["rects"].append((tx + x * sx, ty + y * sy, tx + (x + w) * sx, ty + (y + h) * sy))
        for child in element:
            visit(child, sx, sy, tx, ty, viewport, measure)

    visit(root, 1, 1, 0, 0, (width, height))
    result = []
    for region in regions:
        rects = region["rects"]
        if rects:
            bounds = (max(0, math.floor(min(r[0] for r in rects))),
                      max(0, math.floor(min(r[1] for r in rects) - 4)),
                      min(width, math.ceil(max(r[2] for r in rects))),
                      min(height, math.ceil(max(r[3] for r in rects) + 4)))
            result.append({"id": region["id"], "bounds": bounds})
    return result


class MeasureHover:
    def __init__(self, canvas):
        self.canvas = canvas
        self.regions = []
        self.active = None
        self.photo = None
        self.pointer = None
        self.pending = None
        self.photos = OrderedDict()
        self.click_cursor = ""
        self._cursor_active = False
        canvas.bind("<Motion>", self.motion, add=True)
        canvas.bind("<Leave>", self.leave, add=True)
        canvas.bind("<Destroy>", self.destroy, add=True)
        for option in ("xscrollcommand", "yscrollcommand"):
            previous = canvas.cget(option)
            def scrolled(first, last, original=previous):
                if original:
                    canvas.tk.call(*canvas.tk.splitlist(original), first, last)
                self.schedule_refresh()
            canvas.configure(**{option: scrolled})

    def set_regions(self, regions):
        self.clear()
        self.photos.clear()
        self.regions = regions

    def set_clickable(self, enabled):
        self.click_cursor = "hand2" if enabled else ""
        self._sync_cursor(self.active is not None)

    def _sync_cursor(self, over_measure):
        want = bool(self.click_cursor and over_measure)
        if want != self._cursor_active:
            self._cursor_active = want
            self.canvas.configure(cursor=self.click_cursor if want else "")

    def region_at(self, canvas_x, canvas_y):
        if self.active is not None and self.active < len(self.regions):
            region = self.regions[self.active]
            x1, y1, x2, y2 = region["bounds"]
            if x1 <= canvas_x < x2 and y1 <= canvas_y < y2:
                return self.active, region
        for index, region in enumerate(self.regions):
            x1, y1, x2, y2 = region["bounds"]
            if y1 <= canvas_y < y2 and x1 <= canvas_x < x2:
                return index, region
        return None, None

    def clear(self):
        self.canvas.delete("measure_hover")
        self.active = None
        self.photo = None
        self._sync_cursor(False)

    def motion(self, event):
        self.pointer = (event.x, event.y)
        self.schedule_refresh()

    def schedule_refresh(self):
        if self.pending is None:
            self.pending = self.canvas.after_idle(self.refresh)

    def leave(self, event=None):
        self.pointer = None
        self.clear()

    def refresh(self):
        self.pending = None
        if self.pointer is None:
            return
        x, y = self.canvas.canvasx(self.pointer[0]), self.canvas.canvasy(self.pointer[1])
        match, region = self.region_at(x, y)
        if match == self.active:
            self._sync_cursor(match is not None)
            return
        self.clear()
        if match is None:
            return
        x1, y1, x2, y2 = region["bounds"]
        if "image" in region:
            if match not in self.photos:
                from PIL import ImageTk
                ox, oy = region["origin"]
                crop = region["image"].crop((x1 - ox, y1 - oy, x2 - ox, y2 - oy))
                if crop.mode != "RGB":
                    crop = crop.convert("RGB")
                self.photos[match] = ImageTk.PhotoImage(
                    crop.point(_HOVER_DIM_LUT), master=self.canvas)
                if len(self.photos) > 64:
                    self.photos.popitem(last=False)
            self.photos.move_to_end(match)
            self.photo = self.photos[match]
            self.canvas.create_image(x1, y1, image=self.photo, anchor="nw", tags="measure_hover")
        else:
            item = self.canvas.create_rectangle(x1, y1, x2, y2, fill="#e8edf3", outline="", tags="measure_hover")
            self.canvas.tag_lower(item, "staff_line")
        self.active = match
        self._sync_cursor(True)
        if self.canvas.find_withtag("midi_mark"):
            self.canvas.tag_raise("midi_mark")
        if self.canvas.find_withtag("score_pointer"):
            self.canvas.tag_raise("score_pointer")

    def destroy(self, event):
        if event.widget is self.canvas and self.pending is not None:
            self.canvas.after_cancel(self.pending)
            self.pending = None


def get_measure_hover(canvas):
    if not hasattr(canvas, "measure_hover"):
        canvas.measure_hover = MeasureHover(canvas)
    return canvas.measure_hover
