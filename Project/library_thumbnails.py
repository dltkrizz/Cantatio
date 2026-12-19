"""First-page score thumbnail generation and disk caching for the Library view."""
import atexit
import base64
import hashlib
from io import BytesIO
import os
from pathlib import Path
import re
import tempfile
import threading
import xml.etree.ElementTree as ET

from PIL import Image, ImageDraw

from matching_engine import SCORE_SUFFIXES
from score_recognition import SCAN_SUFFIXES
from sheet_music import read_musicxml

THUMB_WIDTH = 160
THUMB_HEIGHT = 216
IMAGE_SUFFIXES = SCAN_SUFFIXES - {".pdf"}
MUSICXML_SUFFIXES = SCORE_SUFFIXES - {".mid", ".midi"}
_VEROVIO_LOCK = threading.Lock()
_FONT_CACHE_DIR = None
_FONT_CACHE = {}


def thumbnail_cache_path(score_path, cache_dir, width=THUMB_WIDTH, height=THUMB_HEIGHT):
    """Return a stable cache file path keyed by resolved path, mtime, size, and dimensions."""
    resolved = Path(score_path).resolve()
    stat = resolved.stat()
    token = f"{resolved}\0{stat.st_mtime_ns}\0{stat.st_size}\0{width}x{height}".encode("utf-8", errors="replace")
    digest = hashlib.sha256(token).hexdigest()[:24]
    return Path(cache_dir) / f"{digest}.png"


def fit_page_thumbnail(source, width=THUMB_WIDTH, height=THUMB_HEIGHT, *, enhance_ink=False):
    """Fit a rendered first page onto a crisp white portrait thumbnail without distortion."""
    image = source.convert("RGB")
    scale = min(width / max(1, image.width), height / max(1, image.height))
    target_w = max(1, round(image.width * scale))
    target_h = max(1, round(image.height * scale))
    resized = image.resize((target_w, target_h), Image.Resampling.LANCZOS, reducing_gap=2.0)
    if enhance_ink:
        # Preserve pure white paper while keeping thin downscaled staff lines legible.
        resized = resized.point(lambda v: max(0, round(255 - (255 - v) * 2.2)))
    page = Image.new("RGB", (width, height), "#ffffff")
    left = max(0, (width - target_w) // 2)
    top = max(0, min(8, (height - target_h) // 2))
    page.paste(resized, (left, top))
    return page


def placeholder_thumbnail(width=THUMB_WIDTH, height=THUMB_HEIGHT, *, suffix=""):
    """Create a clean miniature blank-sheet thumbnail shown while real previews load."""
    image = Image.new("RGB", (width, height), "#ffffff")
    draw = ImageDraw.Draw(image)
    margin_x = round(width * 0.13)
    right_x = width - margin_x
    # Subtle title placeholder bar.
    title_y = round(height * 0.11)
    draw.rounded_rectangle(
        (round(width * 0.28), title_y, round(width * 0.72), title_y + 5),
        radius=2,
        fill="#cbd5e1",
    )
    # Three miniature 5-line staves with barlines.
    staff_gap = max(3, round(height * 0.018))
    system_spacing = round(height * 0.22)
    start_y = round(height * 0.24)
    for system in range(3):
        top = start_y + system * system_spacing
        bottom = top + 4 * staff_gap
        if bottom > height - 18:
            break
        for line in range(5):
            y = top + line * staff_gap
            draw.line((margin_x, y, right_x, y), fill="#d5dce6", width=1)
        for bar in range(4):
            bx = round(margin_x + bar * (right_x - margin_x) / 3)
            draw.line((bx, top, bx, bottom), fill="#c2ccd9" if bar in (0, 3) else "#dfe5ee", width=1)
        # Tiny decorative noteheads so the preview reads immediately as sheet music.
        for offset, step in ((0.14, 3), (0.28, 2), (0.44, 1), (0.62, 2), (0.78, 0)):
            nx = round(margin_x + (right_x - margin_x) * offset)
            ny = top + round(step * staff_gap * 0.9)
            draw.ellipse((nx - 2, ny - 2, nx + 2, ny + 1), fill="#b8c4d4")
            draw.line((nx + 2, ny - 1, nx + 2, ny - staff_gap * 2), fill="#b8c4d4", width=1)
    if suffix:
        tag = suffix.lstrip(".").upper()[:5]
        badge_w = max(32, len(tag) * 7 + 12)
        bx2, by2 = width - 8, height - 8
        bx1, by1 = bx2 - badge_w, by2 - 16
        draw.rounded_rectangle((bx1, by1, bx2, by2), radius=4, fill="#edf1f7", outline="#d5dce6")
        draw.text((bx1 + 6, by1 + 3), tag, fill="#64748b")
    return image


def load_cached_thumbnail(score_path, cache_dir, width=THUMB_WIDTH, height=THUMB_HEIGHT):
    """Return a cached PIL Image if present and fresh, else None."""
    try:
        cache_file = thumbnail_cache_path(score_path, cache_dir, width, height)
        if cache_file.is_file():
            with Image.open(cache_file) as image:
                return image.copy()
    except OSError:
        return None
    return None


def _write_cache(image, cache_file):
    temp_path = None
    try:
        cache_file.parent.mkdir(parents=True, exist_ok=True)
        temp_path = cache_file.with_name(
            f".{cache_file.stem}-{os.getpid()}-{threading.get_ident()}.tmp.png"
        )
        image.save(temp_path, format="PNG", optimize=True)
        temp_path.replace(cache_file)
        temp_path = None
    except OSError:
        pass
    finally:
        if temp_path is not None:
            temp_path.unlink(missing_ok=True)


def save_thumbnail_from_png(score_path, png_bytes, cache_dir, width=THUMB_WIDTH, height=THUMB_HEIGHT):
    """Create and persist a first-page thumbnail directly from an already rendered page PNG."""
    with Image.open(BytesIO(png_bytes)) as source:
        thumb = fit_page_thumbnail(source, width, height, enhance_ink=True)
    try:
        cache_file = thumbnail_cache_path(score_path, cache_dir, width, height)
        _write_cache(thumb, cache_file)
    except OSError:
        pass
    return thumb


def _extract_embedded_fonts(svg):
    global _FONT_CACHE_DIR
    paths = []
    for encoded in re.findall(r"url\(data:[^,]+;base64,([A-Za-z0-9+/=\s]+)\)", svg):
        key = hashlib.sha256(encoded.encode("ascii", errors="ignore")).hexdigest()[:16]
        with _VEROVIO_LOCK:
            cached = _FONT_CACHE.get(key)
            if cached is None or not Path(cached).is_file():
                from fontTools.ttLib import TTFont

                if _FONT_CACHE_DIR is None:
                    _FONT_CACHE_DIR = tempfile.TemporaryDirectory(prefix="cantatio-thumb-fonts-")
                    atexit.register(_FONT_CACHE_DIR.cleanup)
                font_path = Path(_FONT_CACHE_DIR.name) / f"music-{key}.ttf"
                with TTFont(BytesIO(base64.b64decode(encoded))) as font:
                    font.flavor = None
                    font.save(font_path)
                cached = str(font_path)
                _FONT_CACHE[key] = cached
        if cached not in paths:
            paths.append(cached)
    return paths


def _render_musicxml_first_page(xml_data, width, height):
    import resvg_py
    import verovio

    # Verovio stores its default resource path per-thread and is not safe for
    # concurrent C++ calls across threads; serialize and initialize explicitly.
    with _VEROVIO_LOCK:
        toolkit = verovio.toolkit(False)
        toolkit.setResourcePath(str(Path(verovio.__file__).parent / "data"))
        toolkit.setOptions({
            "pageWidth": 2100,
            "pageHeight": 2970,
            "pageMarginTop": 180,
            "pageMarginBottom": 80,
            "pageMarginLeft": 80,
            "pageMarginRight": 80,
            "breaks": "auto",
            "svgViewBox": True,
            "svgHtml5": False,
            "svgBoundingBoxes": False,
            "expandNever": True,
            "header": "none",
            "footer": "none",
        })
        if not toolkit.loadData(xml_data) or toolkit.getPageCount() < 1:
            return None
        svg = toolkit.renderToSVG(1)
    root = ET.fromstring(svg)
    for parent in root.iter():
        for child in list(parent):
            if {"pgHead", "pgFoot", "label", "labelAbbr"}.intersection(child.get("class", "").split()):
                parent.remove(child)
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")
    svg = ET.tostring(root, encoding="unicode")
    fonts = _extract_embedded_fonts(svg)
    png = resvg_py.svg_to_bytes(
        svg_string=svg,
        width=width * 4,
        background="white",
        font_files=fonts,
    )
    with Image.open(BytesIO(png)) as source:
        return fit_page_thumbnail(source, width, height, enhance_ink=True)


def render_first_page_thumbnail(score_path, cache_dir, width=THUMB_WIDTH, height=THUMB_HEIGHT):
    """Return a PIL Image of the score's first page, using or populating the disk cache."""
    path = Path(score_path)
    if not path.is_file():
        return None
    cached = load_cached_thumbnail(path, cache_dir, width, height)
    if cached is not None:
        return cached

    suffix = path.suffix.lower()
    thumb = None
    try:
        if suffix in IMAGE_SUFFIXES:
            with Image.open(path) as source:
                thumb = fit_page_thumbnail(source, width, height)
        elif suffix in MUSICXML_SUFFIXES:
            xml_data = read_musicxml(path)
            thumb = _render_musicxml_first_page(xml_data, width, height)
        elif suffix in {".mid", ".midi"}:
            import partitura
            score = partitura.load_score(str(path))
            with tempfile.TemporaryDirectory() as directory:
                converted = Path(directory) / "score.musicxml"
                partitura.save_musicxml(score, str(converted))
                xml_data = read_musicxml(converted)
            thumb = _render_musicxml_first_page(xml_data, width, height)
    except Exception:
        thumb = None

    if thumb is not None:
        try:
            _write_cache(thumb, thumbnail_cache_path(path, cache_dir, width, height))
        except OSError:
            pass
    return thumb
