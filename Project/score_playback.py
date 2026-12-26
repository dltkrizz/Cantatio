"""Keep printed score coordinates separate from the order played in Falling notes."""
from bisect import bisect_left
from dataclasses import dataclass, field
from itertools import zip_longest
import re


@dataclass
class Bar:
    beats: int = 4
    beat_type: int = 4
    forward: bool = False
    backward: int = 0
    endings: frozenset[int] = frozenset()
    pickup: bool = False
    after_jump: bool = False
    navigation: dict[str, str] = field(default_factory=dict)


def _ending_numbers(text):
    numbers = set()
    for first, last in re.findall(r"(\d+)(?:\s*[-–]\s*(\d+))?", text):
        numbers.update(range(int(first), min(1024, int(last or first)) + 1))
    return frozenset(numbers)


def _read_bars(root, count):
    # Align parts by position. Printed measure numbers may be non-numeric or
    # repeated, and some exporters put the repeat signs on only one part.
    timewise = root.findall("{*}measure")
    if timewise:
        rows = (m.findall("{*}part") for m in timewise)
    else:
        rows = zip_longest(*(p.findall("{*}measure") for p in root.findall("{*}part")))
    bars = [Bar() for _ in range(count)]
    beats, unit = 4, 4
    endings = frozenset()
    for i, row in zip(range(count), rows):
        measures = [m for m in row if m is not None]
        meter = next((t for m in measures for t in m.findall("{*}attributes/{*}time")
                      if t.find("{*}beats") is not None), None)
        if meter is not None:
            try:
                n = sum(int(x) for x in meter.findtext("{*}beats").split("+"))
                d = int(meter.findtext("{*}beat-type", "4"))
                if n > 0 and d > 0:
                    beats, unit = n, d
            except ValueError:
                pass  # Retain the preceding signature for unreadable markings.
        bar = bars[i]
        bar.beats, bar.beat_type = beats, unit
        bar.pickup = i == 0 and any(m.get("implicit") == "yes" or m.get("number") == "0"
                                    for m in (timewise[:1] or measures))
        end_here = False
        for measure in measures:
            for sound in measure.iterfind(".//{*}sound"):
                for symbol in ("segno", "coda", "dacapo", "dalsegno", "tocoda", "fine"):
                    if sound.get(symbol):
                        bar.navigation[symbol] = sound.get(symbol)
            for line in measure.findall("{*}barline"):
                location = line.get("location")
                for repeat in line.findall("{*}repeat"):
                    if repeat.get("direction") == "forward":
                        start = i + (location == "right")
                        if start < count:
                            bars[start].forward = True
                    elif repeat.get("direction") == "backward":
                        end = i - (location == "left")
                        times = repeat.get("times", "")
                        if end >= 0:
                            bars[end].backward = (int(times) if times.isdecimal() else 0) or 2
                            bars[end].after_jump = repeat.get("after-jump") == "yes"
                for ending in line.findall("{*}ending"):
                    if ending.get("type") == "start":
                        endings = _ending_numbers(ending.get("number", ""))
                    elif ending.get("type") in {"stop", "discontinue"}:
                        end_here = True
        bar.endings = endings
        if end_here:
            endings = frozenset()
    return bars


def _play_order(bars, *, after_jump=False):
    """Unfold inner repeats first, consuming their ending numbers only once."""
    order, starts = [], []
    implicit = i = 0
    limit = max(4096, 64 * len(bars))
    while i < len(bars):
        bar = bars[i]
        if bar.forward:
            starts.append(len(order))
        order.append((i, bar.endings))
        i += 1
        if not bar.backward:
            continue
        start = starts.pop() if starts else implicit
        times = bar.backward
        # A first ending normally carries the backward sign. Collect the
        # following alternatives before selecting the measures for each pass.
        if bar.endings:
            while i < len(bars) and bars[i].endings and not bars[i].forward:
                order.append((i, bars[i].endings))
                times = max(times, bars[i].backward, max(bars[i].endings))
                i += 1
        section = order[start:]
        if start + len(section) * times > limit:
            raise ValueError("The score contains too many nested repeats.")
        first_turn = times if after_jump and not bar.after_jump else 1
        order[start:] = [(index, ()) for turn in range(first_turn, times + 1)
                         for index, endings in section if not endings or turn in endings]
        implicit = len(order)
    return [index for index, _ in order]


def _follow_navigation(bars, order):
    """Follow a marked D.C. or D.S. once, observing Fine and To Coda on return."""
    targets = {(name, bar.navigation[name]): i for i, bar in enumerate(bars)
               for name in ("segno", "coda") if name in bar.navigation}
    for pos, index in enumerate(order):
        nav = bars[index].navigation
        target = 0 if nav.get("dacapo") == "yes" else targets.get(("segno", nav.get("dalsegno")))
        if target is None or index in order[pos + 1:]:
            continue
        result = order[:pos + 1]
        for i in _play_order(bars, after_jump=True):
            if i < target:
                continue
            result.append(i)
            nav = bars[i].navigation
            if "fine" in nav:
                break
            coda = targets.get(("coda", nav.get("tocoda")))
            if coda is not None and coda > i:
                target = coda
        return result
    return order


def build_playback(root, starts, end, notes):
    """Map each performed measure back to the original staff in quarter notes."""
    notes = sorted(notes)
    practice = {"notes": notes, "end": end, "written_end": end, "bars": []}
    if not starts:
        starts = [0]
    bars = _read_bars(root, len(starts))
    order = _follow_navigation(bars, _play_order(bars))
    boundaries = [*starts, end]
    played = 0
    for i in order:
        bar = bars[i]
        entry = {"start": played, "written": starts[i], "beats": bar.beats, "beat_type": bar.beat_type}
        length = boundaries[i + 1] - starts[i]
        if bar.pickup and length < bar.beats * 4 / bar.beat_type:
            entry["pickup"] = True
        practice["bars"].append(entry)
        played = round(played + length, 9)
    if order == list(range(len(bars))):
        return practice

    # Copy whole continuous stretches so sustained notes and ornaments cross
    # normal barlines, but release at a jump to a different printed measure.
    expanded = []
    first = 0
    for last, index in enumerate(order):
        if last + 1 < len(order) and order[last + 1] == index + 1:
            continue
        left, right = starts[order[first]], boundaries[index + 1]
        shift = practice["bars"][first]["start"] - left
        for q, duration, pitch in notes[bisect_left(notes, (left,)):bisect_left(notes, (right,))]:
            expanded.append((round(q + shift, 9), min(duration, right - q), pitch))
        first = last + 1
    practice.update(notes=expanded, end=played, written_notes=notes)
    return practice


def score_timing(toolkit, root, ornaments):
    """Extract the same playback events for SVG and rasterized sheet views."""
    onsets, pitches, measure_starts = {}, {}, {}
    tempos = {0: 120}
    timemap = toolkit.renderToTimemap({"includeMeasures": True})
    for event in timemap:
        q = event["qstamp"]
        if "measureOn" in event:
            measure_starts.setdefault(event["measureOn"], q)
        if event.get("tempo", 0) > 0:
            tempos[q] = event["tempo"]
        for note in event.get("on", ()):
            onsets.setdefault(note, q)

    # Grace attacks can have playback timing without visible cursor anchors.
    notes = []
    for note, onset in onsets.items():
        pitch = toolkit.getMIDIValuesForElement(note).get("pitch")
        if pitch is None:
            continue
        pitches[note] = pitch
        timing = toolkit.getTimesForElement(note)
        duration, unit = timing["qfracDuration"][0]
        tied, tie_unit = timing["qfracTiedDuration"][0]
        if tied < 0:
            continue
        length = duration / unit + tied / tie_unit
        ornament = ornaments.get(note) if ornaments else None
        if ornament and length > 0:
            notes.extend(ornament.attacks(onset, length, pitch))
        else:
            notes.append((onset, length, pitch))
    end = max((e["qstamp"] for e in timemap), default=0)
    practice = build_playback(root, list(measure_starts.values()), end, notes)
    return onsets, pitches, measure_starts, sorted(tempos.items()), practice
