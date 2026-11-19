from ui_fonts import UI_FONT
"""Engrave original score notation with Verovio and display complete pages."""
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


def rasterize_pages(toolkit, progress=None):
    import resvg_py
    from PIL import Image
    from fontTools.ttLib import TTFont

    pages = []
    note_count = 0
    onsets = {}
    for event in toolkit.renderToTimemap():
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
            measures = measure_bounds(svg, PAGE_WIDTH, height, centers)
            pages.append({"png": png, "svg": svg, "width": PAGE_WIDTH, "height": height,
                          "measures": measures,
                          "note_positions": [(onsets[note], x, y)
                                             for note, (x, y) in centers.items() if note in onsets]})
            if progress:
                progress({"message": f"Rendered page {number} of {toolkit.getPageCount()}",
                          "completed": number, "total": toolkit.getPageCount()})
    return pages, note_count


def load_sheet(path, progress=None):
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
    pages, note_count = rasterize_pages(toolkit, progress)
    return {"title": title, "pages": pages, "note_count": note_count}


def draw_sheet(canvas, sheet, ink="#17243a"):
    from PIL import Image, ImageTk

    # Keep PhotoImage references for the lifetime of the displayed pages.
    images = []
    page_images = []
    viewport = canvas.winfo_width() if canvas.winfo_width() > 1 else 1100
    display_width = min(PAGE_WIDTH, max(160, viewport - 48))
    for page in sheet["pages"]:
        with Image.open(BytesIO(page["png"])) as source:
            ratio = display_width / page["width"]
            image = source.resize((display_width, round(page["height"] * ratio)), Image.Resampling.LANCZOS)
            images.append(ImageTk.PhotoImage(image, master=canvas))
            page_images.append(image.copy())
    from measure_hover import get_measure_hover
    hover = get_measure_hover(canvas)
    hover.set_regions([])
    canvas.delete("all")
    canvas._score_images = images
    y = 28
    regions = []
    note_positions = {}
    for number, (page, image) in enumerate(zip(sheet["pages"], images), 1):
        width, height = page_images[number - 1].size
        ratio = width / page["width"]
        left = (viewport - width) // 2
        canvas.create_rectangle(left + 5, y + 5, left + width + 5, y + height + 5, fill="#dbe2eb", outline="")
        canvas.create_image(left, y, anchor="nw", image=image, tags=("score_page", f"page_{number}"))
        if number == 1:
            canvas.create_text(left + width / 2, y + 58 * ratio, text=sheet["title"],
                               width=max(100, width - 120 * ratio), justify="center", font=(UI_FONT, max(12, round(26 * ratio)), "bold"),
                               fill="#17243a", tags="score_title")
        for measure in page.get("measures", []):
            x1, y1, x2, y2 = (round(value * ratio) for value in measure["bounds"])
            regions.append({"bounds": (left + x1, y + y1, left + x2, y + y2),
                            "image": page_images[number - 1], "origin": (left, y)})
        for quarter, x, note_y in page.get("note_positions", ()):
            note_positions.setdefault(quarter, []).append((left + x * ratio, y + note_y * ratio))
        y += height + 44
    canvas.configure(scrollregion=(0, 0, viewport, y + 20))
    canvas.xview_moveto(0)
    canvas.yview_moveto(0)
    hover.set_regions(regions)
    canvas.score_note_positions = note_positions
    canvas.score_onsets = sorted(note_positions)


def draw_score_pointer(canvas, quarter, color, follow=False):
    from bisect import bisect_left

    canvas.delete("score_pointer")
    onsets = getattr(canvas, "score_onsets", ())
    if quarter is None or not onsets:
        return
    # Partitura and Verovio round some tuplets at different precisions.
    index = bisect_left(onsets, quarter)
    if index == len(onsets) or onsets[index] - quarter > 0.001:
        index -= 1
    if index < 0:
        return
    positions = canvas.score_note_positions[onsets[index]]
    for x, y in positions:
        canvas.create_polygon(x - 5, y - 17, x + 5, y - 17, x, y - 8,
                              fill=color, tags="score_pointer")
    if follow:
        y = min(y for _, y in positions)
        top = canvas.canvasy(0)
        if y - 24 < top or y + 24 > top + canvas.winfo_height():
            _, start, _, end = map(float, canvas.cget("scrollregion").split())
            canvas.yview_moveto(max(0, (y - start - canvas.winfo_height() / 3) / (end - start)))
