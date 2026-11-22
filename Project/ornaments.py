"""Resolve MusicXML ornament signs into playable attacks in written pitch context."""
from collections import defaultdict
from dataclasses import dataclass
from fractions import Fraction
from itertools import count


STEPS = "CDEFGAB"
NATURAL = (0, 2, 4, 5, 7, 9, 11)
SIGNS = {"turn", "inverted-turn", "delayed-turn", "delayed-inverted-turn",
         "mordent", "inverted-mordent", "trill-mark"}
ALTERATIONS = {"natural": 0, "flat": -1, "sharp": 1, "double-sharp": 2,
               "sharp-sharp": 2, "flat-flat": -2, "double-flat": -2}


@dataclass(frozen=True)
class Ornament:
    kind: str
    upper: int  # semitone offsets from the principal, including accidentals
    lower: int
    attributes: dict

    def attacks(self, start, duration, pitch):
        up, down = pitch + self.upper, pitch + self.lower
        kind = self.kind
        step = {"unison": 0, "half": 1, "whole": 2}.get(self.attributes.get("trill-step"))
        if step is not None and kind in {"trill-mark", "mordent", "inverted-mordent"}:
            up, down = pitch + step, pitch - step
        if "turn" in kind:
            pattern = [down, pitch, up, pitch] if "inverted" in kind else [up, pitch, down, pitch]
        elif "mordent" in kind:
            neighbor = up if kind == "inverted-mordent" else down
            pattern = [pitch, neighbor, pitch]
            if self.attributes.get("long") == "yes":
                pattern = [pitch, neighbor] + pattern
        else:
            # A Romantic-style trill starts on the written note by default.
            # At least one alternation fits even on a sixteenth note.
            size = max(3, 2 * round(duration * 4) + 1)
            if "beats" in self.attributes:
                size = max(2, round(float(self.attributes["beats"])))
            first = self.attributes.get("start-note", "main")
            cycle = (pitch, up) if first == "main" else (up, pitch)
            pattern = [cycle[i % 2] for i in range(size)]
            if first == "below":
                pattern[0] = down

        end = start + duration
        if kind.startswith("delayed"):
            yield start, duration / 2, pitch
            start += duration / 2
        spacing = (end - start) / len(pattern)
        if kind != "trill-mark":
            spacing = min(spacing, 1 / 8)  # finish the figure, then sustain its resolution
        for i, key in enumerate(pattern):
            onset = start + i * spacing
            length = end - onset if i == len(pattern) - 1 else spacing
            yield onset, length, max(0, min(127, key))


def _key_alterations(key):
    fifths = int(key.findtext("{*}fifths", "0"))
    result = defaultdict(int)
    order = "FCGDAEB" if fifths >= 0 else "BEADGCF"
    for i in range(abs(fifths)):
        result[order[i % 7]] += 1 if fifths > 0 else -1
    for step, alter in zip(key.findall("{*}key-step"), key.findall("{*}key-alter")):
        result[step.text] = round(float(alter.text))
    return result


def _measure_events(measure, divisions):
    """Put voices into score order before resolving accidentals on a shared staff."""
    offset = previous = Fraction(0)
    events = []
    for child in measure:
        kind = child.tag.rsplit("}", 1)[-1]
        if kind == "attributes":
            divisions = Fraction(child.findtext("{*}divisions", str(divisions)))
            events.extend((offset, 0, key) for key in child.findall("{*}key"))
        elif kind in {"note", "backup", "forward"}:
            length = Fraction(child.findtext("{*}duration", "0")) / divisions
            if kind == "note":
                chord = child.find("{*}chord") is not None
                onset = previous if chord else offset
                events.append((onset, 1, child))
                previous = onset
                if not chord:
                    offset += length
            else:
                offset += length if kind == "forward" else -length
    return sorted(events, key=lambda entry: entry[:2]), divisions


def index_ornaments(root):
    """Link signs to Verovio note IDs in the in-memory score used for engraving."""
    if root.find(".//{*}ornaments") is None:
        return {}
    used = {e.get("id") for e in root.iter()}
    ids = (f"cantatio-orn-{i}" for i in count() if f"cantatio-orn-{i}" not in used)
    parts = defaultdict(list)
    if root.tag.rsplit("}", 1)[-1] == "score-timewise":
        for measure in root.findall("{*}measure"):
            for part in measure.findall("{*}part"):
                parts[part.get("id")].append(part)
    else:
        for part in root.findall("{*}part"):
            parts[part.get("id")] = part.findall("{*}measure")

    result = {}
    for measures in parts.values():
        divisions, signatures = 1, {}
        waves = set()
        for measure in measures:
            local = {}
            events, divisions = _measure_events(measure, divisions)
            for _, priority, note in events:
                if priority == 0:
                    staff = note.get("number")
                    if staff is None:
                        signatures.clear()
                        local.clear()
                    else:
                        local = {k: v for k, v in local.items() if k[0] != staff}
                    signatures[staff] = _key_alterations(note)
                    continue
                step = note.findtext("{*}pitch/{*}step")
                if not step:
                    continue
                staff = note.findtext("{*}staff", "1")
                octave = int(note.findtext("{*}pitch/{*}octave"))
                degree = STEPS.index(step)
                alter = round(float(note.findtext("{*}pitch/{*}alter", "0")))
                local[staff, octave, step] = alter
                lane = staff, note.findtext("{*}voice", "1")
                ornaments = note.findall("{*}notations/{*}ornaments/*")
                sign = next((e for e in ornaments if e.tag.rsplit("}", 1)[-1] in SIGNS), None)
                lines = [e for e in ornaments if e.tag.rsplit("}", 1)[-1] == "wavy-line"]
                continuing = note.find("{*}chord") is None and any(key[:2] == lane for key in waves)
                if sign is None and (lines or continuing):
                    # Some exports contain only a stop on the decorated note.
                    # Realize that note locally without inventing a preceding span.
                    kind = "trill-mark"
                    attrs = lines[0].attrib if lines else {}
                elif sign is not None:
                    kind, attrs = sign.tag.rsplit("}", 1)[-1], sign.attrib
                else:
                    continue
                for line in lines:
                    key = (*lane, line.get("number", "1"))
                    if line.get("type") == "stop":
                        waves.discard(key)
                    elif line.get("type") in {"start", "continue"}:
                        waves.add(key)

                signature = signatures.get(staff, signatures.get(None, {}))
                overrides = {}
                for mark in ornaments:
                    if mark.tag.rsplit("}", 1)[-1] == "accidental-mark" and mark.text in ALTERATIONS:
                        side = mark.get("placement", "below" if kind == "mordent" else "above")
                        overrides[side] = ALTERATIONS[mark.text]
                offsets = []
                for direction, side in ((1, "above"), (-1, "below")):
                    shift, index = divmod(degree + direction, 7)
                    name = STEPS[index]
                    adjustment = local.get((staff, octave + shift, name), signature.get(name, 0))
                    offsets.append(12 * shift + NATURAL[index] + overrides.get(side, adjustment)
                                   - NATURAL[degree] - alter)
                ident = note.get("id")
                if not ident:
                    ident = next(ids)
                    note.set("id", ident)
                result[ident] = Ornament(kind, *offsets, dict(attrs))
    return result
