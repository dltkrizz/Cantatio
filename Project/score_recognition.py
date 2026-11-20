"""Local optical music recognition for PDFs and photographs."""
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
import xml.etree.ElementTree as ET

from sheet_music import read_musicxml


SCAN_SUFFIXES = {".pdf", ".png", ".jpg", ".jpeg", ".tif", ".tiff", ".bmp", ".webp"}


def find_recognizer():
    override = os.environ.get("CANTATIO_AUDIVERIS")
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file():
            return str(candidate.resolve())
        raise ValueError("CANTATIO_AUDIVERIS does not point to an Audiveris executable.")
    windows = sys.platform == "win32"
    if windows:
        local = Path(__file__).with_name(".tools") / "audiveris"
        for candidate in local.rglob("Audiveris.exe"):
            return str(candidate)
    executable = shutil.which("Audiveris.exe" if windows else "audiveris")
    if executable:
        return executable
    if windows:
        for variable in ("ProgramFiles", "ProgramFiles(x86)", "LOCALAPPDATA"):
            base = os.environ.get(variable)
            if base:
                for relative in ("Audiveris/Audiveris.exe", "Programs/Audiveris/Audiveris.exe"):
                    candidate = Path(base) / relative
                    if candidate.is_file():
                        return str(candidate)
    raise ValueError("PDF and image recognition needs Audiveris. Install it from the Audiveris releases page, then try again.")


def prepare_scan(source, target, progress, cancelled):
    from PIL import Image, ImageOps, TiffImagePlugin

    def write_page(writer, image, number, total):
        if cancelled.is_set():
            raise InterruptedError
        progress({"message": f"Preparing page {number} of {total} for recognition…"})
        oriented = ImageOps.exif_transpose(image).convert("RGBA")
        white = Image.new("RGBA", oriented.size, "white")
        white.alpha_composite(oriented)
        white.convert("L").save(writer, format="TIFF", compression="tiff_lzw")
        writer.newFrame()

    with TiffImagePlugin.AppendingTiffWriter(target, new=True) as writer:
        if source.suffix.lower() == ".pdf":
            import pypdfium2 as pdfium

            with pdfium.PdfDocument(source) as document:
                for index in range(len(document)):
                    page = document[index]
                    try:
                        scale = min(300 / 72, 6000 / max(page.get_size()))
                        bitmap = page.render(scale=scale)
                        try:
                            write_page(writer, bitmap.to_pil(), index + 1, len(document))
                        finally:
                            bitmap.close()
                    finally:
                        page.close()
        else:
            with Image.open(source) as image:
                total = image.n_frames if image.format == "TIFF" else 1
                for index in range(total):
                    image.seek(index)
                    write_page(writer, image, index + 1, total)


def recognize_score(source, target, progress, cancelled):
    executable = find_recognizer()
    source, target = Path(source), Path(target)
    if source.suffix.lower() not in SCAN_SUFFIXES:
        raise ValueError("Choose a PDF or a supported sheet-music image.")
    with TemporaryDirectory(dir=target.parent, prefix="recognition-") as temporary:
        workspace = Path(temporary)
        scan = workspace / "scan.tiff"
        prepare_scan(source, scan, progress, cancelled)
        results = workspace / "results"
        results.mkdir()
        progress({"message": "Recognizing notes, rhythms, and staves…"})
        args = [executable, "-batch", "-transcribe", "-export", "-output", str(results), "--", str(scan)]
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        with (workspace / "recognition.log").open("wb") as log:
            process = subprocess.Popen(args, stdout=log, stderr=subprocess.STDOUT,
                                       creationflags=flags, cwd=workspace)
            try:
                while process.poll() is None:
                    if cancelled.wait(0.05):
                        raise InterruptedError
            finally:
                if process.poll() is None:
                    process.kill()
                    process.wait()
        exports = sorted((file for file in results.rglob("*")
                          if file.suffix.lower() in {".mxl", ".musicxml", ".xml"} and file.is_file()),
                         key=lambda file: [int(s) if s.isdecimal() else s
                                           for s in re.split(r"(\d+)", file.name.casefold())])
        if not exports:
            raise ValueError("No music was recognized. Try a clearer, straight-on image of printed notation.")
        root = combine_movements([ET.fromstring(read_musicxml(file)) for file in exports])
        if not any(node.tag.rsplit("}", 1)[-1] == "pitch" for node in root.iter()):
            raise ValueError("No pitched notes were recognized in the scan.")
        title = root.find("./work/work-title")
        if title is None or not title.text or title.text.strip().lower() == "scan":
            work = root.find("work")
            if work is None:
                work = ET.Element("work")
                root.insert(0, work)
            if title is None:
                title = ET.SubElement(work, "work-title")
            title.text = source.stem
        ET.ElementTree(root).write(target, encoding="utf-8", xml_declaration=True)


def combine_movements(scores):
    """Keep all pages when recognition splits a score with the same instrumentation."""
    score = scores[0]
    if len(scores) == 1:
        return score

    def parts_signature(root):
        return [(part.get("id"), part.findtext("part-name"))
                for part in root.findall("./part-list/score-part")]

    signature = parts_signature(score)
    for movement in scores[1:]:
        if score.tag != "score-partwise" or movement.tag != score.tag or parts_signature(movement) != signature:
            raise ValueError("The scan contains separate scores with different parts. Import each piece separately.")
        for current, continuation in zip(score.findall("part"), movement.findall("part"), strict=True):
            measures = continuation.findall("measure")
            if not measures:
                continue
            layout = measures[0].find("print")
            if layout is None:
                layout = ET.Element("print")
                measures[0].insert(0, layout)
            layout.set("new-system", "yes")
            start = len(current.findall("measure"))
            for number, measure in enumerate(measures, start + 1):
                measure.set("number", str(number))
                measure.attrib.pop("id", None)
                for note in measure.findall("note"):
                    note.attrib.pop("id", None)
                current.append(measure)
    return score
