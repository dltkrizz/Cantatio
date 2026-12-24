"""Cantatio Web Backend — GPU-accelerated desktop UI powered by Python + Edge/WebView2.

Reuses all Cantatio Python core engines (Verovio, Partitura, PyMatchmaker, Basic Pitch,
Audiveris OMR, Mido, MidiFollower, MusicXML export) while rendering the interface with
native GPU-accelerated vector SVG and HTML5 Canvas.
"""
from __future__ import annotations

from collections import OrderedDict
import ctypes
from ctypes import wintypes
import http.server
from io import BytesIO
import json
import mimetypes
import os
from pathlib import Path
from queue import Empty, Full, Queue
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import urllib.parse
import webbrowser
import xml.etree.ElementTree as ET

PROJECT_DIR = Path(__file__).resolve().parent

if __name__ == "__main__":
    _venv_py = PROJECT_DIR / ".venv312" / "Scripts" / "python.exe"
    if _venv_py.is_file() and Path(sys.executable).resolve() != _venv_py.resolve() and not os.environ.get("CANTATIO_RELAUNCHED"):
        _env = dict(os.environ, CANTATIO_RELAUNCHED="1")
        raise SystemExit(subprocess.call([str(_venv_py), str(Path(__file__).resolve()), *sys.argv[1:]], env=_env))

WEB_DIR = PROJECT_DIR / "web"
ASSETS_DIR = PROJECT_DIR / "assets"
SETTINGS_PATH = PROJECT_DIR / ".cantatio-settings.json"
LIBRARY_PATH = Path.home() / ".cantatio-library.json"
THUMB_CACHE_DIR = Path.home() / ".cantatio-thumbnails"
COMPOSITIONS_DIR = Path.home() / ".cantatio-compositions"
SAMPLE_SCORE = PROJECT_DIR / "score.musicxml"

if str(PROJECT_DIR) not in sys.path:
    sys.path.insert(0, str(PROJECT_DIR))

from matching_engine import (
    Job, SCORE_SUFFIXES, list_devices, error_message, onset_index_for_quarter,
)
from measure_hover import measure_bounds
from midi_follow import MidiFollower, pitch_name
from ornaments import index_ornaments
from piano import recording_xml
from score_recognition import SCAN_SUFFIXES, recognize_score
from sheet_music import PAGE_WIDTH, read_musicxml
from translations import LABELS, LANGUAGES

THEMES = {
    "Light": dict(
        workspace="#eef1f6", surface="#fbfcfe", text="#19243a", muted="#56647b",
        header="#19243a", accent="#4056ca", accent_text="#ffffff", border="#dce2ec",
        button="#edf0f7", hover="#e1e6f5", badge="#e7ebfc", badge_text="#3547ab",
    ),
    "Dark": dict(
        workspace="#191b23", surface="#232631", text="#eef0f7", muted="#adb4c8",
        header="#14161d", accent="#b4bfff", accent_text="#212c61", border="#363b4c",
        button="#303545", hover="#404861", badge="#343d62", badge_text="#d6deff",
    ),
    "Midnight": dict(
        workspace="#0f1323", surface="#171e30", text="#f4f5ff", muted="#8b97c4",
        header="#0c101e", accent="#a9b5ff", accent_text="#1a2350", border="#2b3653",
        button="#222a43", hover="#293452", badge="#333f64", badge_text="#e5eaff",
    ),
}

_VEROVIO_LOCK = threading.Lock()
_SHEET_CACHE: OrderedDict[tuple, dict] = OrderedDict()
_SHEET_CACHE_LOCK = threading.Lock()


# ---------------------------------------------------------------------------
# Fast Vector SVG Score Loader (skips CPU PNG rasterization completely!)
# ---------------------------------------------------------------------------

def _extract_svg_sheet(toolkit, *, title: str, ornaments=None, progress=None) -> dict:
    pages = []
    note_count = 0
    onsets = {}
    pitches = {}
    measure_starts = {}
    practice_notes = []
    systems = []
    tempos = {0.0: 120.0}

    timemap = toolkit.renderToTimemap({"includeMeasures": True})
    for event in timemap:
        if "measureOn" in event:
            measure_starts.setdefault(event["measureOn"], float(event["qstamp"]))
        if event.get("tempo", 0) > 0:
            tempos[float(event["qstamp"])] = float(event["tempo"])
        for note_id in event.get("on", ()):
            onsets.setdefault(note_id, float(event["qstamp"]))

    for note_id, onset in onsets.items():
        pitch = toolkit.getMIDIValuesForElement(note_id).get("pitch")
        if pitch is None:
            continue
        pitch = int(pitch)
        pitches[note_id] = pitch
        timing = toolkit.getTimesForElement(note_id)
        duration, unit = timing["qfracDuration"][0]
        tied, tie_unit = timing["qfracTiedDuration"][0]
        if tied < 0:
            continue
        length = duration / unit + tied / tie_unit
        ornament = ornaments.get(note_id) if ornaments else None
        if ornament and length > 0:
            practice_notes.extend(ornament.attacks(onset, length, pitch))
        else:
            practice_notes.append((onset, length, pitch))

    total_pages = toolkit.getPageCount()
    measure_number = 0
    ET.register_namespace("", "http://www.w3.org/2000/svg")
    ET.register_namespace("xlink", "http://www.w3.org/1999/xlink")

    for number in range(1, total_pages + 1):
        if progress:
            progress({"message": f"Engraving page {number} of {total_pages}...",
                      "completed": number - 1, "total": total_pages})
        raw_svg = toolkit.renderToSVG(number)
        root = ET.fromstring(raw_svg)
        for parent in root.iter():
            for child in list(parent):
                classes = child.get("class", "").split()
                if {"pgHead", "pgFoot", "label", "labelAbbr"}.intersection(classes):
                    parent.remove(child)

        vb_parts = [float(v) for v in root.get("viewBox", "0 0 2100 2970").split()]
        vb_w, vb_h = (vb_parts[2], vb_parts[3]) if len(vb_parts) == 4 and vb_parts[2] > 0 else (2100.0, 2970.0)
        page_w = PAGE_WIDTH
        page_h = max(1, round(vb_h * page_w / vb_w))

        note_count += sum(
            "note" in el.get("class", "").split() and "bounding-box" not in el.get("class", "").split()
            for el in root.iter()
        )

        centers = {}
        measures = measure_bounds(root, page_w, page_h, centers)
        measure_qstamp_map = {}
        for measure in measures:
            measure_number += 1
            measure["number"] = measure_number
            if measure["id"] in measure_starts:
                measure["qstamp"] = measure_starts[measure["id"]]
                measure_qstamp_map[measure["id"]] = measure["qstamp"]

        for el in root.iter():
            el_id = el.get("id")
            if el_id in measure_qstamp_map:
                el.set("data-qstamp", str(measure_qstamp_map[el_id]))

        svg_str = ET.tostring(root, encoding="unicode")

        positions = []
        for note_id, pos in centers.items():
            if note_id not in onsets:
                continue
            positions.append([onsets[note_id], round(pos[0], 2), round(pos[1], 2),
                              round(pos[2], 2), pitches.get(note_id), note_id])

        boxes = {m["id"]: m["bounds"] for m in measures}
        for group in root.iter():
            if group.get("class") != "system":
                continue
            anchors = {}
            bounds = []
            for el in group.iter():
                ident = el.get("id")
                if ident in boxes and ident in measure_starts:
                    bounds.append(boxes[ident])
                    anchors[measure_starts[ident]] = boxes[ident][0]
            if not bounds:
                continue
            first = min(anchors)
            for el in group.iter():
                ident = el.get("id")
                if ident in centers and ident in onsets:
                    anchors[onsets[ident]] = centers[ident][0]
            systems.append({
                "page": number - 1,
                "start": first,
                "anchors": [[round(k, 4), round(v, 2)] for k, v in sorted(anchors.items())],
                "bounds": [
                    min(b[0] for b in bounds), min(b[1] for b in bounds),
                    max(b[2] for b in bounds), max(b[3] for b in bounds),
                ],
            })

        pages.append({
            "svg": svg_str,
            "width": page_w,
            "height": page_h,
            "measures": measures,
            "note_positions": positions,
        })
        if progress:
            progress({"message": f"Ready page {number} of {total_pages}",
                      "completed": number, "total": total_pages})

    practice = {
        "notes": [[round(q, 5), round(d, 5), int(p)] for q, d, p in sorted(practice_notes)],
        "systems": systems,
        "end": float(max((e["qstamp"] for e in timemap), default=0)),
    }
    return {
        "title": title,
        "pages": pages,
        "note_count": note_count,
        "tempos": sorted(tempos.items()),
        "practice": practice,
    }


def _create_verovio_toolkit():
    import verovio
    toolkit = verovio.toolkit(False)
    toolkit.setResourcePath(str(Path(verovio.__file__).parent / "data"))
    toolkit.setOptions({
        "pageWidth": 2100,
        "pageHeight": 2970,
        "pageMarginTop": 240,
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
    return toolkit


def load_svg_sheet_from_xml(xml_data: str, fallback_title: str = "Untitled score", progress=None) -> dict:
    root = ET.fromstring(xml_data)
    ornaments = index_ornaments(root)
    if ornaments:
        if root.tag.startswith("{"):
            ET.register_namespace("", root.tag[1:].split("}", 1)[0])
        xml_data = ET.tostring(root, encoding="unicode")
    title = next(
        (el.text.strip() for tag in ("work-title", "movement-title")
         for el in root.iter()
         if el.tag.split("}")[-1] == tag and el.text and el.text.strip()),
        fallback_title,
    )
    with _VEROVIO_LOCK:
        toolkit = _create_verovio_toolkit()
        loaded = toolkit.loadData(xml_data)
        if not loaded or toolkit.getPageCount() < 1:
            raise ValueError("The engraving engine could not read this score. Choose a valid MusicXML or MIDI file.")
        return _extract_svg_sheet(toolkit, title=title, ornaments=ornaments, progress=progress)


def load_svg_sheet(path: str | Path, progress=None) -> dict:
    path = Path(path).resolve()
    if not path.is_file():
        raise FileNotFoundError(f"Score file not found: {path}")
    stat = path.stat()
    cache_key = (str(path), stat.st_mtime_ns, stat.st_size)
    with _SHEET_CACHE_LOCK:
        cached = _SHEET_CACHE.get(cache_key)
        if cached is not None:
            _SHEET_CACHE.move_to_end(cache_key)
            return cached

    if progress:
        progress({"message": f"Opening {path.name}..."})
    if path.suffix.lower() in {".mid", ".midi"}:
        if progress:
            progress({"message": "Converting MIDI into notation..."})
        import partitura
        score = partitura.load_score(str(path))
        with tempfile.TemporaryDirectory() as directory:
            converted = Path(directory) / "score.musicxml"
            partitura.save_musicxml(score, str(converted))
            xml_data = read_musicxml(converted)
    else:
        xml_data = read_musicxml(path)

    sheet = load_svg_sheet_from_xml(xml_data, fallback_title=path.stem, progress=progress)
    sheet["score_file"] = str(path)
    sheet["source_file"] = str(path)
    with _SHEET_CACHE_LOCK:
        _SHEET_CACHE[cache_key] = sheet
        if len(_SHEET_CACHE) > 12:
            _SHEET_CACHE.popitem(last=False)
    return sheet


# ---------------------------------------------------------------------------
# Native Windows File Dialogs (ctypes — zero Tkinter dependency!)
# ---------------------------------------------------------------------------

def _win32_file_dialog(*, save: bool, title: str, filters: list[tuple[str, str]], default_name: str = "") -> str | None:
    if sys.platform != "win32":
        return None
    LPARAM = ctypes.c_ssize_t

    class OPENFILENAMEW(ctypes.Structure):
        _fields_ = [
            ("lStructSize", wintypes.DWORD),
            ("hwndOwner", wintypes.HWND),
            ("hInstance", wintypes.HINSTANCE),
            ("lpstrFilter", wintypes.LPCWSTR),
            ("lpstrCustomFilter", wintypes.LPWSTR),
            ("nMaxCustFilter", wintypes.DWORD),
            ("nFilterIndex", wintypes.DWORD),
            ("lpstrFile", wintypes.LPWSTR),
            ("nMaxFile", wintypes.DWORD),
            ("lpstrFileTitle", wintypes.LPWSTR),
            ("nMaxFileTitle", wintypes.DWORD),
            ("lpstrInitialDir", wintypes.LPCWSTR),
            ("lpstrTitle", wintypes.LPCWSTR),
            ("Flags", wintypes.DWORD),
            ("nFileOffset", wintypes.WORD),
            ("nFileExtension", wintypes.WORD),
            ("lpstrDefExt", wintypes.LPCWSTR),
            ("lCustData", LPARAM),
            ("lpfnHook", ctypes.c_void_p),
            ("lpTemplateName", wintypes.LPCWSTR),
            ("pvReserved", ctypes.c_void_p),
            ("dwReserved", wintypes.DWORD),
            ("FlagsEx", wintypes.DWORD),
        ]

    filter_str = "".join(f"{label}\0{pattern}\0" for label, pattern in filters) + "\0"
    buf = ctypes.create_unicode_buffer(default_name, 4096)
    ofn = OPENFILENAMEW()
    ofn.lStructSize = ctypes.sizeof(OPENFILENAMEW)
    ofn.hwndOwner = ctypes.windll.user32.GetForegroundWindow()
    ofn.lpstrFilter = filter_str
    ofn.nFilterIndex = 1
    ofn.lpstrFile = ctypes.cast(buf, wintypes.LPWSTR)
    ofn.nMaxFile = 4096
    ofn.lpstrTitle = title
    OFN_EXPLORER = 0x00080000
    OFN_FILEMUSTEXIST = 0x00001000
    OFN_OVERWRITEPROMPT = 0x00000002
    OFN_NOCHANGEDIR = 0x00000008
    ofn.Flags = OFN_EXPLORER | OFN_NOCHANGEDIR | (OFN_OVERWRITEPROMPT if save else OFN_FILEMUSTEXIST)
    if save:
        ofn.lpstrDefExt = "musicxml"
        ok = ctypes.windll.comdlg32.GetSaveFileNameW(ctypes.byref(ofn))
    else:
        ok = ctypes.windll.comdlg32.GetOpenFileNameW(ctypes.byref(ofn))
    return buf.value if ok else None


# ---------------------------------------------------------------------------
# SSE Broadcaster, Instant MIDI Practice & Application State
# ---------------------------------------------------------------------------

class EventBroker:
    def __init__(self):
        self._lock = threading.Lock()
        self._clients: list[Queue] = []
        self.ever_connected = False
        self.last_disconnect_at: float | None = None

    def subscribe(self) -> Queue:
        q: Queue = Queue(maxsize=512)
        with self._lock:
            self._clients.append(q)
            self.ever_connected = True
            self.last_disconnect_at = None
        return q

    def unsubscribe(self, q: Queue):
        with self._lock:
            if q in self._clients:
                self._clients.remove(q)
            if not self._clients:
                self.last_disconnect_at = time.monotonic()

    def client_count(self) -> int:
        with self._lock:
            return len(self._clients)

    def publish(self, event_type: str, payload):
        message = f"event: {event_type}\ndata: {json.dumps(payload, separators=(',', ':'))}\n\n".encode("utf-8")
        with self._lock:
            dead = []
            for q in self._clients:
                try:
                    q.put_nowait(message)
                except Full:
                    try:
                        q.get_nowait()
                        q.put_nowait(message)
                    except (Empty, Full):
                        dead.append(q)
            for q in dead:
                self._clients.remove(q)


class InstantMidiPractice:
    """Zero-latency in-process MIDI/keyboard score follower using MidiFollower."""

    def __init__(self, broker: EventBroker, sheet: dict, device: str | None,
                 computer_keyboard: bool, start_quarter: float = 0.0):
        self.broker = broker
        self.lock = threading.Lock()
        self.port = None
        self.closed = False

        chords_by_q: dict[float, set[int]] = {}
        for q, _dur, pitch in sheet.get("practice", {}).get("notes", ()):
            key = round(float(q), 4)
            chords_by_q.setdefault(key, set()).add(int(pitch))
        if not chords_by_q:
            raise ValueError("This score contains no pitched notes to match.")

        self.quarters = sorted(chords_by_q)
        self.follower = MidiFollower(chords_by_q[q] for q in self.quarters)
        self.active_marks: set[tuple[float, int, str]] = set()
        self.prompt = "Listening to computer keyboard." if computer_keyboard else f"Listening to {device or 'MIDI'}."

        if not computer_keyboard:
            import mido
            ports = mido.get_input_names()
            if not ports:
                raise ValueError("No MIDI input ports found. Connect a keyboard or choose Computer keyboard.")
            target = device if device and device != "Default" else ports[0]
            self.prompt = f"Listening to {target}."
            self.port = mido.open_input(target, callback=self._on_midi)

        self.broker.publish("match_event", {"kind": "status", "value": self.prompt})
        if start_quarter > 0:
            self.seek(start_quarter)
        else:
            self.broker.publish("match_event", {"kind": "quarter", "value": self.quarters[0]})

    def _on_midi(self, msg):
        if msg.type in ("note_on", "note_off"):
            is_on = msg.type == "note_on" and msg.velocity > 0
            self.broker.publish("midi_event", {
                "type": "note_on" if is_on else "note_off",
                "note": int(msg.note),
                "velocity": int(msg.velocity),
            })
            if is_on:
                self.press(int(msg.note))

    def seek(self, target_quarter: float):
        with self.lock:
            if self.closed:
                return
            idx = onset_index_for_quarter(self.quarters, target_quarter)
            self.follower.seek(idx)
            self.active_marks.clear()
            self.broker.publish("match_event", {"kind": "clear_marks", "value": None})
            self.broker.publish("match_event", {"kind": "wrong_note", "value": False})
            self.broker.publish("match_event", {"kind": "quarter", "value": self.quarters[idx]})
            self.broker.publish("match_event", {"kind": "status", "value": self.prompt})

    def press(self, pitch: int):
        with self.lock:
            if self.closed:
                return
            step, added, removed, finished = self.follower.press(int(pitch))
            if added or removed:
                for i, p, k in removed:
                    self.active_marks.discard((self.quarters[i], int(p), str(k)))
                for i, p, k in added:
                    self.active_marks.add((self.quarters[i], int(p), str(k)))
                serial = [[q, p, k] for q, p, k in sorted(self.active_marks)]
                self.broker.publish("match_event", {"kind": "midi_marks", "value": serial})
            self.broker.publish("match_event", {"kind": "wrong_note", "value": step.wrong})
            self.broker.publish("match_event", {"kind": "quarter", "value": self.quarters[step.onset]})
            status = f"Unexpected {pitch_name(pitch)}." if step.wrong else self.prompt
            self.broker.publish("match_event", {"kind": "status", "value": status})
            if finished:
                self.closed = True
                self.broker.publish("match_event", {"kind": "complete", "value": self.quarters[step.onset]})

    def close(self):
        with self.lock:
            self.closed = True
            port = self.port
            self.port = None
        if port is not None:
            try:
                port.close()
            except Exception:
                pass


class CantatioState:
    def __init__(self):
        self.broker = EventBroker()
        self.lock = threading.Lock()
        self.match_job: Job | None = None
        self.instant_practice: InstantMidiPractice | None = None
        self.match_thread: threading.Thread | None = None
        self.match_stop_event = threading.Event()
        self.midi_port = None
        self.midi_device_name: str | None = None
        self.scan_cancel: threading.Event | None = None
        self.temp_dir = Path(tempfile.mkdtemp(prefix="cantatio-web-"))
        self.active_score_file: str | None = None
        self.active_sheet: dict | None = None
        self.recognized_xml_path: str | None = None
        self.last_heartbeat = time.monotonic()
        self.native_window = None
        self.native_hwnd: int | None = None
        self.lan_server: http.server.ThreadingHTTPServer | None = None
        self.lan_port: int | None = None
        self.tunnel_proc: subprocess.Popen | None = None
        self.tunnel_url: str | None = None

    def load_settings(self) -> dict:
        defaults = {"theme": "Midnight", "text_size": "Medium", "language": "en"}
        try:
            data = json.loads(SETTINGS_PATH.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                if data.get("theme") in THEMES:
                    defaults["theme"] = data["theme"]
                if data.get("text_size") in ("Small", "Medium", "Big"):
                    defaults["text_size"] = data["text_size"]
                if data.get("language") in LANGUAGES:
                    defaults["language"] = data["language"]
        except (OSError, ValueError):
            pass
        return defaults

    def save_settings(self, updates: dict) -> dict:
        current = self.load_settings()
        if updates.get("theme") in THEMES:
            current["theme"] = updates["theme"]
        if updates.get("text_size") in ("Small", "Medium", "Big"):
            current["text_size"] = updates["text_size"]
        if updates.get("language") in LANGUAGES:
            current["language"] = updates["language"]
        tmp = SETTINGS_PATH.with_suffix(".tmp")
        tmp.write_text(json.dumps(current, indent=2), encoding="utf-8")
        tmp.replace(SETTINGS_PATH)
        if self.native_hwnd:
            _apply_native_titlebar_theme(self.native_hwnd, current["theme"])
        return current

    def _is_composed(self, path_str: str) -> bool:
        try:
            return Path(path_str).resolve().parent == COMPOSITIONS_DIR.resolve()
        except OSError:
            return False

    def load_library_raw(self) -> tuple[list[str], list[str], dict]:
        meta: dict = {}
        recent: list[str] = []
        composed: list[str] = []
        try:
            saved = json.loads(LIBRARY_PATH.read_text(encoding="utf-8"))
            raw_composed = []
            if isinstance(saved, dict):
                meta = dict(saved)
                raw_composed = saved.get("composed", [])
                saved = saved.get("files", [])
            comp_set = set()
            for p in raw_composed:
                if isinstance(p, str):
                    norm = str(Path(p))
                    if norm not in comp_set:
                        comp_set.add(norm)
                        composed.append(norm)
            for p in saved:
                if isinstance(p, str):
                    norm = str(Path(p))
                    if self._is_composed(norm):
                        if norm not in comp_set:
                            comp_set.add(norm)
                            composed.append(norm)
                    elif norm not in comp_set and norm not in recent:
                        recent.append(norm)
        except (OSError, ValueError, TypeError):
            pass
        return recent, composed, meta

    def save_library_raw(self, recent: list[str], composed: list[str], meta: dict | None = None):
        payload = dict(meta or {})
        payload["files"] = recent[:40]
        payload["composed"] = composed[:40]
        try:
            tmp = LIBRARY_PATH.with_suffix(".tmp")
            tmp.write_text(json.dumps(payload, indent=2), encoding="utf-8")
            tmp.replace(LIBRARY_PATH)
        except OSError:
            pass

    def remember_score(self, path_str: str, *, composed: bool = False):
        norm = str(Path(path_str).resolve())
        recent, comp, meta = self.load_library_raw()
        if composed or self._is_composed(norm):
            comp = [norm] + [p for p in comp if p != norm]
            recent = [p for p in recent if p != norm]
        else:
            recent = [norm] + [p for p in recent if p != norm]
        self.save_library_raw(recent, comp, meta)

    def delete_library_entry(self, path_str: str):
        norm = str(Path(path_str))
        recent, comp, meta = self.load_library_raw()
        recent = [p for p in recent if p != norm and str(Path(p)) != norm]
        comp = [p for p in comp if p != norm and str(Path(p)) != norm]
        self.save_library_raw(recent, comp, meta)

    def library_payload(self) -> dict:
        recent, composed, _ = self.load_library_raw()

        def describe(items: list[str], section: str):
            out = []
            for p in items:
                path_obj = Path(p)
                if not path_obj.is_file():
                    continue
                out.append({
                    "path": p,
                    "title": path_obj.stem,
                    "ext": path_obj.suffix.lstrip(".").upper() or "FILE",
                    "exists": True,
                    "section": section,
                })
            return out

        return {
            "recent": describe(recent, "recent"),
            "composed": describe(composed, "composed"),
            "sample": str(SAMPLE_SCORE) if SAMPLE_SCORE.is_file() else None,
        }

    def open_score(self, path_str: str) -> dict:
        path = Path(path_str).resolve()
        if not path.is_file():
            raise FileNotFoundError(f"File not found: {path}")
        suffix = path.suffix.lower()
        if suffix in SCAN_SUFFIXES:
            self.cancel_scan()
            cancel_event = threading.Event()
            self.scan_cancel = cancel_event

            def run_omr():
                try:
                    target = self.temp_dir / f"scan-{int(time.time() * 1000)}.musicxml"

                    def on_progress(info):
                        self.broker.publish("score_progress", info)

                    recognize_score(path, target, on_progress, cancel_event)
                    if cancel_event.is_set():
                        return
                    sheet = load_svg_sheet(target, progress=on_progress)
                    sheet["source_file"] = str(path)
                    sheet["recognized"] = True
                    self.active_score_file = str(target)
                    self.active_sheet = sheet
                    self.recognized_xml_path = str(target)
                    self.remember_score(str(path))
                    self.broker.publish("score_ready", {"sheet": sheet, "library": self.library_payload()})
                except InterruptedError:
                    self.broker.publish("score_cancelled", {})
                except Exception as exc:
                    if not cancel_event.is_set():
                        self.broker.publish("score_error", {"error": error_message(exc)})

            threading.Thread(target=run_omr, daemon=True).start()
            return {"async": True, "message": f"Recognizing {path.name}..."}

        if suffix not in SCORE_SUFFIXES:
            raise ValueError("Unsupported file type. Choose MusicXML, MIDI, PDF, or a sheet image.")

        sheet = load_svg_sheet(path)
        sheet["recognized"] = False
        self.active_score_file = str(path)
        self.active_sheet = sheet
        self.recognized_xml_path = None
        self.remember_score(str(path))
        return {"async": False, "sheet": sheet, "library": self.library_payload()}

    def cancel_scan(self):
        if self.scan_cancel is not None:
            self.scan_cancel.set()
            self.scan_cancel = None

    def start_match(self, options: dict):
        self.stop_match()
        self.close_midi_port()
        score_file = options.get("score_file") or self.active_score_file
        if not score_file or not Path(score_file).is_file():
            raise ValueError("Open a score before starting Practice mode.")
        input_type = str(options.get("input_type", "midi")).lower()
        device = options.get("device")
        computer_keyboard = device == "Computer keyboard"
        performance_file = options.get("performance_file") or None
        play_sound = bool(options.get("play_sound", True))
        start_quarter = float(options.get("start_quarter") or 0.0)

        if input_type == "midi" and not performance_file:
            sheet = self.active_sheet
            if sheet is None or sheet.get("score_file") != str(Path(score_file).resolve()):
                sheet = load_svg_sheet(score_file)
                self.active_sheet = sheet
            session = InstantMidiPractice(
                self.broker, sheet, device, computer_keyboard, start_quarter=start_quarter
            )
            with self.lock:
                self.instant_practice = session
            return

        job_kwargs = {
            "score_file": score_file,
            "input_type": input_type,
            "score_pointer": True,
            "live_seek": not performance_file,
        }
        if performance_file:
            job_kwargs["performance_file"] = performance_file
        else:
            if computer_keyboard:
                job_kwargs["computer_keyboard"] = True
            elif device not in (None, "", "Default"):
                job_kwargs["device_name_or_index"] = int(device) if input_type == "audio" and str(device).isdigit() else device
            if input_type == "midi":
                job_kwargs["play_sound"] = play_sound
            if start_quarter > 0:
                job_kwargs["start_quarter"] = start_quarter

        job = Job("match", **job_kwargs)
        stop_ev = threading.Event()
        with self.lock:
            self.match_job = job
            self.match_stop_event = stop_ev

        def poll_loop():
            active_marks: set[tuple[float, int, str]] = set()
            try:
                while not stop_ev.is_set():
                    events = job.poll()
                    for kind, payload in events:
                        if kind == "note_marks":
                            added, removed = payload
                            active_marks.difference_update((float(q), int(p), str(k)) for q, p, k in removed)
                            active_marks.update((float(q), int(p), str(k)) for q, p, k in added)
                            serial = [[q, p, k] for q, p, k in sorted(active_marks)]
                            self.broker.publish("match_event", {"kind": "midi_marks", "value": serial})
                        elif kind == "clear_marks":
                            active_marks.clear()
                            self.broker.publish("match_event", {"kind": "clear_marks", "value": None})
                        else:
                            self.broker.publish("match_event", {"kind": kind, "value": payload})
                        if kind in ("complete", "error"):
                            stop_ev.set()
                            break
                    if job.terminal:
                        break
                    time.sleep(0.008)
            finally:
                with self.lock:
                    if self.match_job is job:
                        self.match_job = None
                try:
                    job.close()
                except Exception:
                    pass

        t = threading.Thread(target=poll_loop, daemon=True)
        self.match_thread = t
        t.start()

    def stop_match(self):
        with self.lock:
            self.match_stop_event.set()
            instant = self.instant_practice
            self.instant_practice = None
            job = self.match_job
            self.match_job = None
            thread = self.match_thread
            self.match_thread = None
        if instant is not None:
            instant.close()
        if thread is not None and thread.is_alive():
            thread.join(timeout=0.5)
        if job is not None:
            try:
                job.close()
            except Exception:
                pass

    def match_seek(self, quarter: float):
        with self.lock:
            instant = self.instant_practice
            job = self.match_job
        if instant is not None:
            instant.seek(quarter)
        elif job is not None:
            job.seek(quarter)

    def match_set_sound(self, enabled: bool):
        with self.lock:
            job = self.match_job
        if job is not None and job.sound_enabled is not None:
            job.set_sound(bool(enabled))

    def match_send_key(self, msg_type: str, note: int, velocity: int = 80):
        with self.lock:
            instant = self.instant_practice
            job = self.match_job
        if instant is not None:
            if msg_type == "note_on" and int(velocity) > 0:
                instant.press(int(note))
            return
        if job is not None and job.keyboard_events is not None:
            try:
                from mido import Message
                job.keyboard_events.put_nowait(Message(msg_type, note=int(note), velocity=int(velocity)))
            except (OSError, ValueError):
                pass

    def open_midi_port(self, device_name: str):
        self.close_midi_port()
        if not device_name or device_name in ("Off", "No MIDI input", "Computer keyboard"):
            return {"connected": None}
        import mido

        def on_msg(msg):
            if msg.type in ("note_on", "note_off"):
                self.broker.publish("midi_event", {
                    "type": "note_on" if (msg.type == "note_on" and msg.velocity > 0) else "note_off",
                    "note": int(msg.note),
                    "velocity": int(msg.velocity),
                    "channel": int(getattr(msg, "channel", 0)),
                    "ts": time.monotonic(),
                })

        port = mido.open_input(device_name, callback=on_msg)
        with self.lock:
            self.midi_port = port
            self.midi_device_name = device_name
        return {"connected": device_name}

    def close_midi_port(self):
        with self.lock:
            port = self.midi_port
            self.midi_port = None
            self.midi_device_name = None
        if port is not None:
            try:
                port.close()
            except Exception:
                pass

    def engrave_composition(self, notes: list, bpm: float, title: str = "Piano recording") -> dict:
        tuples = [(int(n[0]), float(n[1]), float(n[2])) for n in notes]
        xml_bytes = recording_xml(tuples, round(bpm), title=title or "Piano recording")
        xml_text = xml_bytes.decode("utf-8")
        sheet = load_svg_sheet_from_xml(xml_text, fallback_title=title or "Piano recording")
        temp_file = self.temp_dir / "latest-composition.musicxml"
        temp_file.write_bytes(xml_bytes)
        sheet["score_file"] = str(temp_file)
        sheet["xml_ready"] = True
        self.active_score_file = str(temp_file)
        self.active_sheet = sheet
        return sheet

    def save_composition(self, notes: list, bpm: float, title: str = "Piano recording", *, ask_path: bool = True) -> dict:
        tuples = [(int(n[0]), float(n[1]), float(n[2])) for n in notes]
        xml_bytes = recording_xml(tuples, round(bpm), title=title or "Piano recording")
        safe = re.sub(r'[<>:"/\\|?*]+', "_", (title or "Piano recording").strip()) or "Piano recording"
        if ask_path and sys.platform == "win32":
            chosen = _win32_file_dialog(
                save=True,
                title="Save MusicXML",
                filters=[("MusicXML score (*.musicxml)", "*.musicxml"), ("All files (*.*)", "*.*")],
                default_name=f"{safe}.musicxml",
            )
            if not chosen:
                return {"cancelled": True}
            target_path = Path(chosen)
        else:
            COMPOSITIONS_DIR.mkdir(parents=True, exist_ok=True)
            target_path = COMPOSITIONS_DIR / f"{safe}-{int(time.time())}.musicxml"
        target_path.parent.mkdir(parents=True, exist_ok=True)
        target_path.write_bytes(xml_bytes)
        self.remember_score(str(target_path), composed=True)
        return {"saved": str(target_path), "library": self.library_payload()}

    def save_active_musicxml(self) -> dict:
        source = self.recognized_xml_path or self.active_score_file
        if not source or not Path(source).is_file():
            raise ValueError("No MusicXML score is currently loaded.")
        src_path = Path(source)
        chosen = _win32_file_dialog(
            save=True,
            title="Save MusicXML",
            filters=[("MusicXML score (*.musicxml)", "*.musicxml"), ("All files (*.*)", "*.*")],
            default_name=f"{src_path.stem}.musicxml",
        )
        if not chosen:
            return {"cancelled": True}
        dst = Path(chosen)
        if src_path.suffix.lower() in {".mid", ".midi"}:
            import partitura
            partitura.save_musicxml(partitura.load_score(str(src_path)), str(dst))
        else:
            shutil.copyfile(src_path, dst)
        self.remember_score(str(dst))
        return {"saved": str(dst), "library": self.library_payload()}

    def active_musicxml_bytes(self) -> tuple[bytes, str]:
        source = self.recognized_xml_path or self.active_score_file
        if not source or not Path(source).is_file():
            raise ValueError("No score is currently loaded.")
        src_path = Path(source)
        filename = f"{src_path.stem}.musicxml"
        if src_path.suffix.lower() in {".mid", ".midi"}:
            import partitura
            with tempfile.TemporaryDirectory() as td:
                tmp = Path(td) / filename
                partitura.save_musicxml(partitura.load_score(str(src_path)), str(tmp))
                return tmp.read_bytes(), filename
        return src_path.read_bytes(), filename

    def start_lan_server(self, preferred_port: int = 8765) -> dict:
        with self.lock:
            if self.lan_server is not None and self.lan_port is not None:
                return self.mobile_status()
            handler = _make_handler(self)
            server = None
            for port in (preferred_port, 0):
                try:
                    server = http.server.ThreadingHTTPServer(("0.0.0.0", port), handler)
                    break
                except OSError:
                    continue
            if server is None:
                raise RuntimeError("Could not start LAN mobile server.")
            server.daemon_threads = True
            self.lan_server = server
            self.lan_port = server.server_address[1]
            threading.Thread(target=server.serve_forever, daemon=True).start()
        return self.mobile_status()

    def stop_lan_server(self) -> dict:
        self.stop_https_tunnel()
        with self.lock:
            server = self.lan_server
            self.lan_server = None
            self.lan_port = None
        if server is not None:
            try:
                server.shutdown()
                server.server_close()
            except Exception:
                pass
        return self.mobile_status()

    def start_https_tunnel(self) -> dict:
        exe = _find_cloudflared()
        if not exe:
            raise RuntimeError(
                "Cloudflare Tunnel (cloudflared) is not installed yet. "
                "Install it once in PowerShell with: winget install Cloudflare.cloudflared"
            )
        status = self.start_lan_server()
        port = status.get("port")
        with self.lock:
            if self.tunnel_proc is not None and self.tunnel_proc.poll() is None and self.tunnel_url:
                return self.mobile_status()
        self.stop_https_tunnel()
        flags = subprocess.CREATE_NO_WINDOW if sys.platform == "win32" else 0
        proc = subprocess.Popen(
            [exe, "tunnel", "--url", f"http://127.0.0.1:{port}", "--no-autoupdate"],
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            encoding="utf-8",
            errors="replace",
            creationflags=flags,
        )
        found_url: list[str] = []
        ready = threading.Event()
        url_re = re.compile(r"https://[a-zA-Z0-9-]+\.trycloudflare\.com")

        def read_output():
            try:
                assert proc.stdout is not None
                for line in proc.stdout:
                    m = url_re.search(line)
                    if m and not found_url:
                        found_url.append(m.group(0) + "/")
                        ready.set()
            except Exception:
                pass
            finally:
                ready.set()

        threading.Thread(target=read_output, daemon=True).start()
        ready.wait(timeout=18.0)
        if not found_url:
            try:
                proc.terminate()
            except Exception:
                pass
            raise RuntimeError("Could not obtain an HTTPS link from Cloudflare Tunnel. Check your internet connection.")
        with self.lock:
            self.tunnel_proc = proc
            self.tunnel_url = found_url[0]
        return self.mobile_status()

    def stop_https_tunnel(self) -> dict:
        with self.lock:
            proc = self.tunnel_proc
            self.tunnel_proc = None
            self.tunnel_url = None
        if proc is not None and proc.poll() is None:
            try:
                proc.terminate()
            except Exception:
                pass
        return self.mobile_status()

    def mobile_status(self) -> dict:
        with self.lock:
            port = self.lan_port
            tunnel_url = self.tunnel_url if (self.tunnel_proc is not None and self.tunnel_proc.poll() is None) else None
        apk_file = ASSETS_DIR / "Cantatio.apk"
        apk_ready = apk_file.is_file()
        if port is None:
            return {"active": False, "url": None, "urls": [], "https_url": None, "qr_svg": None,
                    "apk_ready": apk_ready, "apk_url": None, "apk_qr_svg": None}
        ips = _local_lan_ips()
        urls = [f"http://{ip}:{port}/" for ip in ips]
        primary = tunnel_url or (urls[0] if urls else f"http://127.0.0.1:{port}/")
        apk_url = f"{primary.rstrip('/')}/download/Cantatio.apk" if apk_ready else None
        svg = None
        apk_svg = None
        try:
            from qr_svg import qr_svg
            svg = qr_svg(primary)
            if apk_url:
                apk_svg = qr_svg(apk_url)
        except Exception:
            pass
        return {
            "active": True,
            "url": primary,
            "lan_url": urls[0] if urls else f"http://127.0.0.1:{port}/",
            "https_url": tunnel_url,
            "urls": urls,
            "port": port,
            "qr_svg": svg,
            "apk_ready": apk_ready,
            "apk_url": apk_url,
            "apk_qr_svg": apk_svg,
        }

    def shutdown(self):
        self.stop_lan_server()
        self.cancel_scan()
        self.stop_match()
        self.close_midi_port()
        shutil.rmtree(self.temp_dir, ignore_errors=True)


# ---------------------------------------------------------------------------
# HTTP / SSE Request Handler
# ---------------------------------------------------------------------------

def _make_handler(state: CantatioState):
    class CantatioHandler(http.server.BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def log_message(self, format, *args):
            pass

        def _send_bytes(self, status: int, content_type: str, data: bytes, extra_headers: dict | None = None):
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(data)))
            self.send_header("Cache-Control", "no-store")
            if extra_headers:
                for k, v in extra_headers.items():
                    self.send_header(k, v)
            self.end_headers()
            try:
                self.wfile.write(data)
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError):
                pass

        def _send_json(self, status: int, obj):
            self._send_bytes(status, "application/json; charset=utf-8", json.dumps(obj).encode("utf-8"))

        def send_error(self, code, message=None, explain=None):
            self.close_connection = True
            self._send_json(code, {"error": message or f"HTTP {code}"})

        def _read_json(self) -> dict:
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0:
                return {}
            raw = self.rfile.read(length)
            return json.loads(raw.decode("utf-8")) if raw else {}

        def do_GET(self):
            parsed = urllib.parse.urlsplit(self.path)
            route = parsed.path
            query = urllib.parse.parse_qs(parsed.query)
            try:
                if route == "/api/events":
                    self._handle_sse()
                    return
                if route == "/api/bootstrap":
                    self._send_json(200, {
                        "settings": state.load_settings(),
                        "themes": THEMES,
                        "languages": LANGUAGES,
                        "labels": LABELS,
                        "library": state.library_payload(),
                    })
                    return
                if route == "/api/library":
                    self._send_json(200, state.library_payload())
                    return
                if route == "/api/devices":
                    input_type = (query.get("input_type", ["midi"])[0] or "midi").lower()
                    try:
                        devices = list_devices(input_type)
                        self._send_json(200, {"devices": [{"label": str(lbl), "value": val} for lbl, val in devices]})
                    except Exception as exc:
                        self._send_json(200, {"devices": [], "error": error_message(exc)})
                    return
                if route == "/api/thumbnail":
                    self._handle_thumbnail(query.get("path", [""])[0])
                    return
                if route == "/api/mobile/status":
                    self._send_json(200, state.mobile_status())
                    return
                if route == "/download/Cantatio.apk":
                    apk_path = ASSETS_DIR / "Cantatio.apk"
                    if apk_path.is_file():
                        self._send_bytes(
                            200,
                            "application/vnd.android.package-archive",
                            apk_path.read_bytes(),
                            {"Content-Disposition": 'attachment; filename="Cantatio.apk"'},
                        )
                    else:
                        self._send_json(404, {"error": "Cantatio.apk has not been placed in Project/assets/Cantatio.apk yet."})
                    return
                if route == "/api/score/download":
                    data, fname = state.active_musicxml_bytes()
                    safe_fname = re.sub(r'[^A-Za-z0-9._ -]+', "_", fname)
                    self._send_bytes(
                        200,
                        "application/vnd.recordare.musicxml+xml; charset=utf-8",
                        data,
                        {"Content-Disposition": f'attachment; filename="{safe_fname}"'},
                    )
                    return
                if route.startswith("/assets/"):
                    _ensure_app_icon()
                    rel = urllib.parse.unquote(route[len("/assets/"):])
                    target = (ASSETS_DIR / rel).resolve()
                    if target.is_file() and ASSETS_DIR.resolve() in target.parents:
                        ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                        self._send_bytes(200, ctype, target.read_bytes(), {"Cache-Control": "public, max-age=86400"})
                        return
                    self._send_json(404, {"error": "Asset not found"})
                    return

                rel = "index.html" if route in ("/", "") else urllib.parse.unquote(route.lstrip("/"))
                target = (WEB_DIR / rel).resolve()
                if target.is_file() and (target.parent == WEB_DIR.resolve() or WEB_DIR.resolve() in target.parents):
                    ctype = mimetypes.guess_type(str(target))[0] or "application/octet-stream"
                    if rel == "manifest.json":
                        ctype = "application/manifest+json; charset=utf-8"
                    elif ctype.startswith("text/") or ctype in ("application/javascript", "application/json"):
                        ctype += "; charset=utf-8"
                    extra = {"Service-Worker-Allowed": "/"} if rel == "sw.js" else None
                    self._send_bytes(200, ctype, target.read_bytes(), extra)
                    return
                self._send_json(404, {"error": "Not found"})
            except Exception as exc:
                self._send_json(500, {"error": error_message(exc)})

        def do_POST(self):
            parsed = urllib.parse.urlsplit(self.path)
            route = parsed.path
            try:
                if route == "/api/upload":
                    self._handle_upload()
                    return
                body = self._read_json()
                if route == "/api/heartbeat":
                    state.last_heartbeat = time.monotonic()
                    self._send_json(200, {"ok": True})
                    return

                if route == "/api/settings":
                    self._send_json(200, {"settings": state.save_settings(body)})
                elif route == "/api/window/fullscreen":
                    if state.native_window is not None:
                        state.native_window.toggle_fullscreen()
                    self._send_json(200, {"ok": True})
                elif route == "/api/dialog/open":
                    kind = body.get("kind", "score")
                    if kind == "performance":
                        input_type = str(body.get("input_type", "midi")).lower()
                        filters = (
                            [("Audio files (*.wav;*.mp3;*.flac;*.ogg)", "*.wav;*.mp3;*.flac;*.ogg")]
                            if input_type == "audio"
                            else [("MIDI files (*.mid;*.midi)", "*.mid;*.midi")]
                        )
                        chosen = _win32_file_dialog(save=False, title="Choose a performance recording", filters=filters)
                    else:
                        filters = [
                            ("All supported scores", "*.musicxml;*.xml;*.mxl;*.mid;*.midi;*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.tif;*.tiff;*.bmp"),
                            ("MusicXML & MIDI", "*.musicxml;*.xml;*.mxl;*.mid;*.midi"),
                            ("PDF & Score Images", "*.pdf;*.png;*.jpg;*.jpeg;*.webp;*.tif;*.tiff;*.bmp"),
                        ]
                        chosen = _win32_file_dialog(save=False, title="Open score", filters=filters)
                    self._send_json(200, {"path": chosen})
                elif route == "/api/score/open":
                    self._send_json(200, state.open_score(body["path"]))
                elif route == "/api/score/cancel":
                    state.cancel_scan()
                    self._send_json(200, {"ok": True})
                elif route == "/api/score/save":
                    self._send_json(200, state.save_active_musicxml())
                elif route == "/api/library/delete":
                    state.delete_library_entry(body["path"])
                    self._send_json(200, {"library": state.library_payload()})
                elif route == "/api/match/start":
                    state.start_match(body)
                    self._send_json(200, {"ok": True})
                elif route == "/api/match/stop":
                    state.stop_match()
                    self._send_json(200, {"ok": True})
                elif route == "/api/match/seek":
                    state.match_seek(float(body["quarter"]))
                    self._send_json(200, {"ok": True})
                elif route == "/api/match/sound":
                    state.match_set_sound(bool(body.get("enabled", True)))
                    self._send_json(200, {"ok": True})
                elif route == "/api/match/key":
                    state.match_send_key(body["type"], int(body["note"]), int(body.get("velocity", 80)))
                    self._send_json(200, {"ok": True})
                elif route == "/api/midi/open":
                    self._send_json(200, state.open_midi_port(body.get("device", "")))
                elif route == "/api/midi/close":
                    state.close_midi_port()
                    self._send_json(200, {"ok": True})
                elif route == "/api/compose/engrave":
                    sheet = state.engrave_composition(
                        body.get("notes", []), float(body.get("bpm", 100)), body.get("title", "Piano recording")
                    )
                    self._send_json(200, {"sheet": sheet})
                elif route == "/api/compose/save":
                    res = state.save_composition(
                        body.get("notes", []), float(body.get("bpm", 100)),
                        body.get("title", "Piano recording"), ask_path=bool(body.get("ask_path", True)),
                    )
                    self._send_json(200, res)
                elif route == "/api/compose/download":
                    tuples = [(int(n[0]), float(n[1]), float(n[2])) for n in body.get("notes", [])]
                    title = body.get("title", "Piano recording") or "Piano recording"
                    xml_bytes = recording_xml(tuples, round(float(body.get("bpm", 100))), title=title)
                    safe_name = re.sub(r'[^A-Za-z0-9._ -]+', "_", title.strip()) or "composition"
                    self._send_bytes(
                        200,
                        "application/vnd.recordare.musicxml+xml; charset=utf-8",
                        xml_bytes,
                        {"Content-Disposition": f'attachment; filename="{safe_name}.musicxml"'},
                    )
                elif route == "/api/mobile/start":
                    self._send_json(200, state.start_lan_server(int(body.get("port", 8765))))
                elif route == "/api/mobile/stop":
                    self._send_json(200, state.stop_lan_server())
                elif route == "/api/mobile/tunnel/start":
                    self._send_json(200, state.start_https_tunnel())
                elif route == "/api/mobile/tunnel/stop":
                    self._send_json(200, state.stop_https_tunnel())
                else:
                    self._send_json(404, {"error": "Unknown API endpoint"})
            except Exception as exc:
                self._send_json(400, {"error": error_message(exc)})

        def _handle_upload(self):
            filename = urllib.parse.unquote(self.headers.get("X-Filename", "uploaded.musicxml"))
            safe_name = Path(filename).name
            length = int(self.headers.get("Content-Length", "0") or 0)
            if length <= 0 or length > 80 * 1024 * 1024:
                self.close_connection = True
                self._send_json(400, {"error": "Invalid file size."})
                return
            dest = state.temp_dir / f"drop-{int(time.time() * 1000)}-{safe_name}"
            dest.write_bytes(self.rfile.read(length))
            self._send_json(200, state.open_score(str(dest)))

        def _handle_thumbnail(self, raw_path: str):
            from library_thumbnails import placeholder_thumbnail, render_first_page_thumbnail
            path = Path(raw_path)
            img = None
            if path.is_file():
                try:
                    img = render_first_page_thumbnail(path, THUMB_CACHE_DIR)
                except Exception:
                    img = None
            if img is None:
                img = placeholder_thumbnail(suffix=path.suffix)
            buf = BytesIO()
            img.save(buf, format="PNG")
            self._send_bytes(200, "image/png", buf.getvalue(), {"Cache-Control": "public, max-age=300"})

        def _handle_sse(self):
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream; charset=utf-8")
            self.send_header("Cache-Control", "no-cache")
            self.send_header("Connection", "keep-alive")
            self.end_headers()
            q = state.broker.subscribe()
            try:
                self.wfile.write(b": connected\n\n")
                self.wfile.flush()
                while True:
                    try:
                        chunk = q.get(timeout=15)
                        self.wfile.write(chunk)
                        self.wfile.flush()
                    except Empty:
                        self.wfile.write(b": ping\n\n")
                        self.wfile.flush()
            except (BrokenPipeError, ConnectionResetError, ConnectionAbortedError, OSError):
                pass
            finally:
                state.broker.unsubscribe(q)

    return CantatioHandler


# ---------------------------------------------------------------------------
# Desktop Window Launcher (WebView2 / Edge App Mode)
# ---------------------------------------------------------------------------

# ---------------------------------------------------------------------------
# Native Desktop Window Helpers (Icon, Taskbar ID, Windows 11 DWM Title Bar)
# ---------------------------------------------------------------------------

def _find_cloudflared() -> str | None:
    found = shutil.which("cloudflared")
    if found:
        return found
    for candidate in (
        PROJECT_DIR / ".tools" / "cloudflared.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "cloudflared" / "cloudflared.exe",
        Path(os.environ.get("ProgramFiles", "")) / "cloudflared" / "cloudflared.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Microsoft" / "WinGet" / "Links" / "cloudflared.exe",
    ):
        if candidate.is_file():
            return str(candidate)
    return None


def _local_lan_ips() -> list[str]:
    ips: list[str] = []
    # Probe primary outbound interface IP (no packets actually leave the network).
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as sock:
            sock.connect(("8.8.8.8", 80))
            primary = sock.getsockname()[0]
            if primary and not primary.startswith("127."):
                ips.append(primary)
    except OSError:
        pass
    try:
        for info in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET):
            ip = info[4][0]
            if ip and not ip.startswith("127.") and not ip.startswith("169.254.") and ip not in ips:
                ips.append(ip)
    except OSError:
        pass
    return ips


def _ensure_app_icon() -> str | None:
    icon_path = ASSETS_DIR / "cantatio.ico"
    png_192 = ASSETS_DIR / "icon-192.png"
    png_512 = ASSETS_DIR / "icon-512.png"
    if icon_path.is_file() and png_192.is_file() and png_512.is_file():
        return str(icon_path)
    try:
        from PIL import Image, ImageDraw, ImageFont

        size = 512
        img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        draw = ImageDraw.Draw(img)
        draw.rounded_rectangle((20, 20, size - 20, size - 20), radius=108,
                               fill="#141a2e", outline="#a9b5ff", width=20)
        font_file = ASSETS_DIR / "fonts" / "Gakys.ttf"
        if font_file.is_file():
            font = ImageFont.truetype(str(font_file), 328)
        else:
            font = ImageFont.load_default()
        draw.text((size // 2 + 8, size // 2 - 12), "c.", fill="#f4f5ff", font=font, anchor="mm")
        if not png_512.is_file():
            img.save(png_512, format="PNG")
        if not png_192.is_file():
            img.resize((192, 192), Image.Resampling.LANCZOS).save(png_192, format="PNG")
        if not icon_path.is_file():
            img.resize((256, 256), Image.Resampling.LANCZOS).save(
                icon_path, format="ICO", sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (256, 256)]
            )
        return str(icon_path)
    except Exception:
        return None


def _hex_to_colorref(hex_color: str) -> int:
    h = hex_color.lstrip("#")
    r, g, b = int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16)
    return r | (g << 8) | (b << 16)


def _apply_native_titlebar_theme(hwnd: int, theme_name: str):
    if sys.platform != "win32" or not hwnd:
        return
    try:
        dwm = ctypes.windll.dwmapi
        is_dark = 0 if theme_name == "Light" else 1
        dark_val = ctypes.c_int(is_dark)
        # DWMWA_USE_IMMERSIVE_DARK_MODE (20 on Win10 2004+/Win11, 19 on older Win10)
        for attr in (20, 19):
            dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), attr, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        palette = THEMES.get(theme_name, THEMES["Midnight"])
        caption_hex = "#ffffff" if theme_name == "Light" else palette["header"]
        text_hex = palette["text"] if theme_name == "Light" else "#f4f5ff"
        cap_val = ctypes.c_uint32(_hex_to_colorref(caption_hex))
        txt_val = ctypes.c_uint32(_hex_to_colorref(text_hex))
        # DWMWA_CAPTION_COLOR = 35, DWMWA_TEXT_COLOR = 36 (Windows 11)
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 35, ctypes.byref(cap_val), ctypes.sizeof(cap_val))
        dwm.DwmSetWindowAttribute(wintypes.HWND(hwnd), 36, ctypes.byref(txt_val), ctypes.sizeof(txt_val))
    except Exception:
        pass


def _apply_native_window_icon(hwnd: int, icon_path: str | None):
    if sys.platform != "win32" or not hwnd or not icon_path:
        return
    try:
        user32 = ctypes.windll.user32
        IMAGE_ICON, LR_LOADFROMFILE, WM_SETICON = 1, 0x0010, 0x0080
        user32.LoadImageW.restype = wintypes.HANDLE
        big = user32.LoadImageW(None, icon_path, IMAGE_ICON, 48, 48, LR_LOADFROMFILE)
        small = user32.LoadImageW(None, icon_path, IMAGE_ICON, 16, 16, LR_LOADFROMFILE)
        if big:
            user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, 1, big)
        if small:
            user32.SendMessageW(wintypes.HWND(hwnd), WM_SETICON, 0, small)
    except Exception:
        pass


def _find_window_hwnd(window) -> int | None:
    if sys.platform != "win32":
        return None
    try:
        native = getattr(window, "native", None)
        if native is not None and hasattr(native, "Handle"):
            return int(native.Handle.ToInt64())
    except Exception:
        pass
    try:
        hwnd = ctypes.windll.user32.FindWindowW(None, "Cantatio")
        return int(hwnd) if hwnd else None
    except Exception:
        return None


def _find_chromium_app_browser() -> str | None:
    candidates = [
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Microsoft/Edge/Application/msedge.exe",
        Path(os.environ.get("ProgramFiles", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("ProgramFiles(x86)", "")) / "Google/Chrome/Application/chrome.exe",
        Path(os.environ.get("LOCALAPPDATA", "")) / "Google/Chrome/Application/chrome.exe",
    ]
    for path in candidates:
        if path.is_file():
            return str(path)
    return shutil.which("msedge") or shutil.which("chrome")


def start_server(port: int = 0) -> tuple[http.server.ThreadingHTTPServer, CantatioState, int]:
    state = CantatioState()
    handler = _make_handler(state)
    server = http.server.ThreadingHTTPServer(("127.0.0.1", port), handler)
    server.daemon_threads = True
    actual_port = server.server_address[1]
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, state, actual_port


def launch(port: int = 0, *, open_browser: bool = True):
    if sys.platform == "win32":
        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("Cantatio.MusicWorkspace")
        except Exception:
            pass

    server, state, actual_port = start_server(port)
    url = f"http://127.0.0.1:{actual_port}/"

    if not open_browser:
        print(f"Cantatio server running at {url}", flush=True)
        try:
            while True:
                time.sleep(0.5)
        except KeyboardInterrupt:
            pass
        finally:
            state.shutdown()
            server.shutdown()
        return

    # Native Windows Desktop Window via pywebview (Edge WebView2 C++ engine, zero browser UI!)
    try:
        import webview  # type: ignore

        icon_path = _ensure_app_icon()
        settings = state.load_settings()
        theme_name = settings.get("theme", "Midnight")
        bg_hex = THEMES.get(theme_name, THEMES["Midnight"])["workspace"]

        window = webview.create_window(
            "Cantatio",
            url,
            width=1280,
            height=840,
            min_size=(860, 620),
            background_color=bg_hex,
            text_select=False,
        )
        state.native_window = window

        def on_shown():
            hwnd = _find_window_hwnd(window)
            if hwnd:
                state.native_hwnd = hwnd
                _apply_native_titlebar_theme(hwnd, state.load_settings().get("theme", "Midnight"))
                _apply_native_window_icon(hwnd, icon_path)

        window.events.shown += on_shown
        start_kwargs = {"gui": "edgechromium", "debug": False}
        if icon_path:
            start_kwargs["icon"] = icon_path
        webview.start(**start_kwargs)
        state.shutdown()
        server.shutdown()
        return
    except ImportError:
        pass
    except Exception as exc:
        print(f"Native WebView2 fallback: {exc}", file=sys.stderr, flush=True)

    browser = _find_chromium_app_browser()
    profile_dir = tempfile.mkdtemp(prefix="cantatio-app-profile-")
    fallback_opened = False
    try:
        if browser:
            subprocess.Popen([
                browser,
                f"--app={url}",
                "--window-size=1280,840",
                f"--user-data-dir={profile_dir}",
                "--no-first-run",
                "--no-default-browser-check",
                "--disable-features=Translate",
            ])
        else:
            webbrowser.open(url)
            fallback_opened = True

        started_at = time.monotonic()
        while True:
            time.sleep(0.35)
            now = time.monotonic()
            if state.broker.ever_connected:
                if state.broker.client_count() == 0:
                    disconnected = state.broker.last_disconnect_at or now
                    if now - disconnected >= 3.5:
                        break
            elif not fallback_opened and now - started_at >= 6.0:
                webbrowser.open(url)
                fallback_opened = True
            elif now - started_at >= 60.0:
                break
    except KeyboardInterrupt:
        pass
    finally:
        state.shutdown()
        server.shutdown()
        shutil.rmtree(profile_dir, ignore_errors=True)


def launch_mobile_server(port: int = 8765):
    _ensure_app_icon()
    state = CantatioState()
    status = state.start_lan_server(port)
    print("\nCantatio Mobile Server is running!", flush=True)
    for u in status.get("urls") or [status.get("url")]:
        print(f"  Open on your phone/tablet (same Wi-Fi): {u}", flush=True)
    print("  Tip: Use 'Add to Home Screen' in Chrome/Safari for full-screen mobile app mode.", flush=True)
    print("  Press Ctrl+C to stop.\n", flush=True)
    try:
        while True:
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        state.shutdown()


if __name__ == "__main__":
    if "--mobile" in sys.argv:
        cli_port = 8765
        if "--port" in sys.argv:
            idx = sys.argv.index("--port")
            if idx + 1 < len(sys.argv):
                cli_port = int(sys.argv[idx + 1])
        launch_mobile_server(port=cli_port)
        raise SystemExit(0)
    no_browser = "--no-browser" in sys.argv
    cli_port = 0
    if "--port" in sys.argv:
        idx = sys.argv.index("--port")
        if idx + 1 < len(sys.argv):
            cli_port = int(sys.argv[idx + 1])
    launch(port=cli_port, open_browser=not no_browser)
