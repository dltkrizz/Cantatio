from ui_fonts import UI_FONT
"""Engrave original score notation with Verovio and display complete pages."""
from bisect import bisect_left, bisect_right
from io import BytesIO
import base64
from pathlib import Path
import re
import tempfile
import xml.etree.ElementTree as ET
from xml.dom import minidom
import zipfile

PAGE_WIDTH = 960


def read_musicxml(path):
    """Read with Python so Windows paths and XML encodings work reliably."""
    path = Path(path)
    if path.suffix.lower() == ".mxl":
        with zipfile.ZipFile(path) as archive:
            container = ET.fromstring(archive.read("META-INF/container.xml"))
            rootfile = next((element.get("full-path") for element in container.iter()
                             if element.tag.split("}")[-1] == "rootfile"), None)
            if not rootfile:
                raise ValueError("The compressed score does not identify a MusicXML document.")
            data = archive.read(rootfile)
    else:
        data = path.read_bytes()
    root = ET.fromstring(data)
    kind = root.tag.split("}")[-1]
    if kind not in {"score-partwise", "score-timewise"}:
        raise ValueError(f"This XML contains '{kind}', not a MusicXML score. Export the sheet as MusicXML (.musicxml or .xml) from your notation app.")
    # minidom detects the source encoding and preserves qualified element names.
    document = minidom.parseString(data)
    try:
        return document.documentElement.toxml()
    finally:
        document.unlink()


def rasterize_pages(toolkit, progress=None, *, include_svg=True):
    import resvg_py
    from PIL import Image
    from fontTools.ttLib import TTFont

    pages = []
    note_count = 0
    onsets = {}
    tempos = {0: 120}
    for event in toolkit.renderToTimemap():
        if event.get("tempo", 0) > 0:
            tempos[event["qstamp"]] = event["tempo"]
        for note in event.get("on", ()):
            onsets.setdefault(note, event["qstamp"])
    with tempfile.TemporaryDirectory() as directory:
        fonts = {}
        for number in range(1, toolkit.getPageCount() + 1):
            if progress:
                progress({"message": f"Engraving page {number} of {toolkit.getPageCount()}...",
                          "completed": number - 1, "total": toolkit.getPageCount()})
            svg = toolkit.renderToSVG(number)
            root = ET.fromstring(svg)
            # Keep the musical notation, without page furniture or part labels.
            for parent in root.iter():
                for child in list(parent):
                    if {"pgHead", "pgFoot", "label", "labelAbbr"}.intersection(child.get("class", "").split()):
                        parent.remove(child)
            ET.register_namespace("", "http://www.w3.org/2000/svg")
            ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
            svg = ET.tostring(root, encoding="unicode")
            note_count += sum("note" in element.get("class", "").split()
                              and "bounding-box" not in element.get("class", "").split()
                              for element in root.iter())
            # resvg doesn't read CSS web fonts. Supply the embedded music font
            # explicitly, otherwise private-use tempo glyphs use system fallback.
            for encoded in re.findall(r"url\(data:[^,]+;base64,([A-Za-z0-9+/=\s]+)\)", svg):
                if encoded not in fonts:
                    path = Path(directory) / f"music-{len(fonts)}.ttf"
                    with TTFont(BytesIO(base64.b64decode(encoded))) as font:
                        font.flavor = None
                        font.save(path)
                    fonts[encoded] = str(path)
            png = resvg_py.svg_to_bytes(svg_string=svg, width=PAGE_WIDTH * 2,
                                        background="white", font_files=list(fonts.values()))
            with Image.open(BytesIO(png)) as image:
                height = round(image.height * PAGE_WIDTH / image.width)
            from measure_hover import measure_bounds
            centers = {}
            measures = measure_bounds(root, PAGE_WIDTH, height, centers)
            page = {"png": png, "width": PAGE_WIDTH, "height": height, "measures": measures,
                    "note_positions": [(onsets[note], *position)
                                       for note, position in centers.items() if note in onsets]}
            if include_svg:
                page["svg"] = svg
            pages.append(page)
            if progress:
                progress({"message": f"Rendered page {number} of {toolkit.getPageCount()}",
                          "completed": number, "total": toolkit.getPageCount()})
    return pages, note_count, sorted(tempos.items())


def load_sheet(path, progress=None, *, include_svg=True):
    if progress:
        progress({"message": "Opening the score..."})
    import verovio

    path = Path(path)
    toolkit = verovio.toolkit()
    toolkit.setOptions({
        "pageWidth": 2100,
        "pageHeight": 2970,
        "pageMarginTop": 260,
        "pageMarginBottom": 80,
        "pageMarginLeft": 80,
        "pageMarginRight": 80,
        "breaks": "auto",
        "svgViewBox": True,
        "svgHtml5": False,
        "svgBoundingBoxes": True,
        "expandNever": True,
        "header": "none",
        "footer": "none",
    })
    if path.suffix.lower() in {".mid", ".midi"}:
        if progress:
            progress({"message": "Converting MIDI into notation..."})
        # MIDI has performance events rather than written notation. Partitura
        # supplies quantization/spelling before the engraving step.
        import partitura
        score = partitura.load_score(str(path))
        with tempfile.TemporaryDirectory() as directory:
            converted = Path(directory) / "score.musicxml"
            partitura.save_musicxml(score, str(converted))
            xml_data = read_musicxml(converted)
    else:
        # Native filename handling can fail on non-ASCII Windows paths.
        xml_data = read_musicxml(path)
    root = ET.fromstring(xml_data)
    title = next((element.text.strip() for tag in ("work-title", "movement-title")
                  for element in root.iter() if element.tag.split("}")[-1] == tag and element.text and element.text.strip()), path.stem)
    loaded = toolkit.loadData(xml_data)
    if not loaded or toolkit.getPageCount() < 1:
        raise ValueError("The engraving engine could not read this score. Choose a valid MusicXML or MIDI file.")
    pages, note_count, tempos = rasterize_pages(toolkit, progress, include_svg=include_svg)
    return {"title": title, "pages": pages, "note_count": note_count, "tempos": tempos}


def score_display_width(viewport, zoom):
    return round(min(PAGE_WIDTH, max(160, viewport - 48)) * zoom)


def page_shadow_color(canvas, depth):
    rgb = canvas.winfo_rgb(canvas.cget("background"))
    opacity = (8 - depth) * .04
    return "#" + "".join(f"{round(channel / 257 * (1 - opacity)):02x}" for channel in rgb)


def draw_page_shadow(canvas, left, top, right, bottom):
    for depth in range(7, 0, -1):
        canvas.create_rectangle(left + 2, top + 2, right + depth, bottom + depth,
                                fill=page_shadow_color(canvas, depth), outline="",
                                tags=("page_shadow", f"page_shadow_{depth}"))


def prepare_sheet_images(sheet, width):
    from PIL import Image

    images = []
    for page in sheet["pages"]:
        with Image.open(BytesIO(page["png"])) as source:
            height = max(1, round(page["height"] * width / page["width"]))
            images.append(source.resize((width, height), Image.Resampling.LANCZOS, reducing_gap=2.0))
    return images


def draw_sheet(canvas, sheet, ink="#17243a", *, zoom=1, prepared=None):
    from PIL import ImageTk

    # Keep PhotoImage references for the lifetime of the displayed pages.
    viewport = canvas.winfo_width() if canvas.winfo_width() > 1 else 1100
    display_width = score_display_width(viewport, zoom)
    scroll_width = max(viewport, display_width + 48)
    cached = getattr(canvas, "_score_raster", None)
    if cached and cached[0] is sheet and cached[1] == display_width:
        _, _, page_images, images = cached
    else:
        page_images = prepared if prepared is not None else prepare_sheet_images(sheet, display_width)
        images = [ImageTk.PhotoImage(image, master=canvas) for image in page_images]
        canvas._score_raster = (sheet, display_width, page_images, images)
    from measure_hover import get_measure_hover
    hover = get_measure_hover(canvas)
    hover.set_regions([])
    canvas.delete("all")
    canvas._score_images = images
    y = 28
    regions = []
    note_positions = {}
    note_widths = {}
    note_images = {}
    for number, (page, image) in enumerate(zip(sheet["pages"], images), 1):
        width, height = page_images[number - 1].size
        ratio = width / page["width"]
        left = (scroll_width - width) // 2
        draw_page_shadow(canvas, left, y, left + width, y + height)
        canvas.create_image(left, y, anchor="nw", image=image, tags=("score_page", f"page_{number}"))
        if number == 1:
            canvas.create_text(left + width / 2, y + 58 * ratio, text=sheet["title"],
                               width=max(100, width - 120 * ratio), justify="center", font=(UI_FONT, max(12, round(26 * ratio)), "bold"),
                               fill="#17243a", tags="score_title")
        for measure in page.get("measures", []):
            x1, y1, x2, y2 = (round(value * ratio) for value in measure["bounds"])
            regions.append({"bounds": (left + x1, y + y1, left + x2, y + y2),
                            "image": page_images[number - 1], "origin": (left, y)})
        for quarter, x, note_y, *dimensions in page.get("note_positions", ()):
            px, py = round(x * ratio), round(note_y * ratio)
            position = (left + x * ratio, y + note_y * ratio)
            note_positions.setdefault(quarter, []).append(position)
            if dimensions:
                note_widths[position] = max(1, round(dimensions[0] * ratio))
            half_width, half_height = max(3, round(7 * ratio)), max(2, round(5 * ratio))
            box = (max(0, px - half_width), max(0, py - half_height),
                   min(width, px + half_width), min(height, py + half_height))
            note_images.setdefault(quarter, []).append((page_images[number - 1], box, left, y))
        y += height + 44
    canvas.configure(scrollregion=(0, 0, scroll_width, y + 20))
    canvas.xview_moveto(0)
    canvas.yview_moveto(0)
    hover.set_regions(regions)
    canvas.score_note_positions = note_positions
    canvas.score_note_widths = note_widths
    canvas.score_note_images = note_images
    canvas.score_red_notes = (None, [])
    canvas.score_onsets = sorted(note_positions)
    canvas.score_tempos = sheet.get("tempos", [(0, 120)])
    canvas.score_staff_bounds = [region["bounds"] for region in regions]


def live_note_image(scale, *, stem_up, sharp, ink):
    """Render a smooth notehead, stem, and optional sharp on transparent paper."""
    from PIL import Image, ImageDraw

    width, height = max(1, round(42 * scale)), max(1, round(70 * scale))
    factor = 4 * scale
    image = Image.new("RGBA", (width * 4, height * 4))
    cx, cy = image.width // 2, image.height // 2
    draw = ImageDraw.Draw(image)

    def line(x1, y1, x2, y2, thickness):
        draw.line((cx + x1 * factor, cy + y1 * factor,
                   cx + x2 * factor, cy + y2 * factor),
                  fill=ink, width=max(1, round(thickness * factor)))

    side = 1 if stem_up else -1
    line(side * 5.6, 0, side * 5.6, -side * 29, 1.6)
    if sharp:
        for x in (-15, -11):
            line(x, -10, x, 10, 1.1)
        for y in (-3, 3):
            line(-17.5, y + 1, -8.5, y - 1, 1.7)

    size = max(3, round(20 * factor))
    head = Image.new("RGBA", (size, size))
    middle = size / 2
    ImageDraw.Draw(head).ellipse((middle - 6.6 * factor, middle - 4 * factor,
                                  middle + 6.6 * factor, middle + 4 * factor), fill=ink)
    head = head.rotate(19, resample=Image.Resampling.BICUBIC)
    image.alpha_composite(head, (cx - size // 2, cy - size // 2))
    return image.resize((width, height), Image.Resampling.LANCZOS)


def advance_score_pointer(canvas, quarter, elapsed):
    onsets = canvas.score_onsets
    next_index = bisect_right(onsets, quarter + 0.001)
    if next_index == len(onsets):
        return quarter
    # Let the tracker confirm the next note before advancing to it.
    limit = onsets[next_index] - 0.0011
    tempos = canvas.score_tempos
    index = max(0, bisect_right(tempos, (quarter, float("inf"))) - 1)
    for next_quarter, _ in tempos[index + 1:]:
        if next_quarter >= limit:
            break
        seconds = (next_quarter - quarter) * 60 / tempos[index][1]
        if elapsed < seconds:
            break
        quarter, elapsed = next_quarter, elapsed - seconds
        index += 1
    return max(quarter, min(limit, quarter + elapsed * tempos[index][1] / 60))


def _pointer_span(canvas, onset):
    notes = canvas.score_note_positions[onset]
    x, y = min(notes)
    bounds = [box for box in getattr(canvas, "score_staff_bounds", ())
              if box[0] <= x <= box[2] and box[1] - 24 <= y <= box[3] + 24]
    if bounds:
        _, top, _, bottom = min(bounds, key=lambda box: abs((box[1] + box[3]) / 2 - y))
        return x, top - 12, bottom + 12
    return x, min(y for _, y in notes) - 35, max(y for _, y in notes) + 35


def _red_note_images(canvas, onset):
    from PIL import Image, ImageOps, ImageTk

    if getattr(canvas, "score_red_notes", (None, []))[0] != onset:
        images = []
        for page, box, left, top in getattr(canvas, "score_note_images", {}).get(onset, ()):
            ink = ImageOps.invert(page.crop(box).convert("L"))
            colored = Image.new("RGBA", ink.size, (220, 28, 28))
            colored.putalpha(ink)
            images.append((left + box[0], top + box[1], ImageTk.PhotoImage(colored, master=canvas)))
        canvas.score_red_notes = (onset, images)
    return canvas.score_red_notes[1]


def draw_score_pointer(canvas, quarter, follow=False, wrong=False):
    from PIL import Image, ImageTk

    canvas.delete("score_pointer")
    onsets = getattr(canvas, "score_onsets", ())
    if not onsets:
        return
    if quarter is None:
        quarter = onsets[0]
    # Partitura and Verovio round some tuplets at different precisions.
    index = bisect_left(onsets, quarter)
    if index == len(onsets) or onsets[index] - quarter > 0.001:
        index -= 1
    index = max(0, index)
    onset = onsets[index]
    x, top, bottom = _pointer_span(canvas, onset)
    note = min(canvas.score_note_positions[onset])
    note_width = getattr(canvas, "score_note_widths", {}).get(note, 8)
    width = max(note_width + 2, round(note_width * 1.6))
    if index + 1 < len(onsets) and quarter > onset:
        next_onset = onsets[index + 1]
        next_x, next_top, next_bottom = _pointer_span(canvas, next_onset)
        if next_x > x and next_top < bottom and next_bottom > top:
            fraction = (quarter - onset) / (next_onset - onset)
            x += fraction * (next_x - x)
    color = (220, 28, 28, 13) if wrong else (0, 0, 0, 13)
    size = (width, max(1, round(bottom - top)))
    key = (size, color)
    cached = getattr(canvas, "score_bar_image", (None, None))
    if cached[0] != key:
        photo = ImageTk.PhotoImage(Image.new("RGBA", size, color), master=canvas)
        canvas.score_bar_image = (key, photo)
    canvas.create_image(x - size[0] / 2, top, image=canvas.score_bar_image[1],
                        anchor="nw", tags="score_pointer")
    if wrong:
        for note_x, note_y, photo in _red_note_images(canvas, onset):
            canvas.create_image(note_x, note_y, image=photo, anchor="nw", tags="score_pointer")
    if follow:
        y = (top + bottom) / 2
        start_x, start, end_x, end = map(float, canvas.cget("scrollregion").split())
        view_left = canvas.canvasx(0)
        if x < view_left or x > view_left + canvas.winfo_width():
            canvas.xview_moveto(max(0, (x - start_x - canvas.winfo_width() / 3) / (end_x - start_x)))
        view_top = canvas.canvasy(0)
        if y - 24 < view_top or y + 24 > view_top + canvas.winfo_height():
            canvas.yview_moveto(max(0, (y - start - canvas.winfo_height() / 3) / (end - start)))
