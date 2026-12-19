"""Online alignment of MIDI attacks to ordered score chords, independent of tempo."""
from dataclasses import dataclass


def pitch_name(pitch):
    names = ("C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B")
    return f"{names[pitch % 12]}{pitch // 12 - 1}"


@dataclass(frozen=True)
class Step:
    onset: int
    marks: tuple = ()  # (onset index, MIDI pitch, "missing" or "extra")
    pending: tuple = ()  # provisional notehead while an extra key is unresolved
    wrong: bool = False


@dataclass(frozen=True)
class Path:
    cost: int
    index: int
    remaining: frozenset
    steps: tuple


class MidiFollower:
    """Keep nearby edit paths until subsequent attacks distinguish a slip from a skip."""

    beam_width = 16
    history = 12

    def __init__(self, chords):
        self.chords = tuple(map(frozenset, chords))
        if not self.chords or not all(self.chords):
            raise ValueError("MIDI tracking requires nonempty score chords.")
        self.paths = [Path(0, 0, self.chords[0], ())]
        self.fixed_marks = set()
        self.recent_marks = set()

    def seek(self, index):
        """Reset alignment to start expecting notes from the given chord index."""
        index = max(0, min(int(index), len(self.chords) - 1))
        self.paths = [Path(0, index, self.chords[index], ())]
        self.fixed_marks.clear()
        self.recent_marks.clear()

    def _consume(self, path, index, remaining, expected, cost, step):
        remaining = remaining - {expected}
        if not remaining:
            index += 1
            if index < len(self.chords):
                remaining = self.chords[index]
        return Path(path.cost + cost, index, remaining, path.steps + (step,))

    def _candidates(self, path, pitch):
        index, remaining = path.index, path.remaining
        last = min(index, len(self.chords) - 1)
        if pitch not in remaining:
            pending = tuple((index, p, "missing") for p in remaining) if len(remaining) == 1 else ()
            extra = Step(last, ((last, pitch, "extra"),), pending, wrong=True)
            yield Path(path.cost + 10, index, remaining, path.steps + (extra,))
        if index == len(self.chords):
            return
        if pitch in remaining:
            yield self._consume(path, index, remaining, pitch, 0, Step(index))
        else:
            # Keep alternative substitutions in a chord. Later correct keys
            # identify which written note was actually replaced.
            for p in sorted(remaining, key=lambda p: (abs(p - pitch), p)):
                wrong = Step(index, ((index, p, "missing"),), wrong=True)
                yield self._consume(path, index, remaining, p, 13, wrong)

        skipped = []
        cost = 0
        for target in range(index + 1, min(index + 3, len(self.chords))):
            skipped.extend((target - 1, p, "missing") for p in sorted(remaining))
            cost += 15 + 4 * (len(remaining) - 1)
            remaining = self.chords[target]
            if pitch in remaining:
                yield self._consume(path, target, remaining, pitch, cost, Step(target, tuple(skipped)))

    def press(self, pitch):
        """Return the best played onset, annotation changes, and completion flag."""
        by_state = {}
        for path in self.paths:
            for option in self._candidates(path, pitch):
                state = (option.index, option.remaining)
                if state not in by_state or option.cost < by_state[state].cost:
                    by_state[state] = option
        paths = sorted(by_state.values(), key=lambda p: (p.cost, p.index))[:self.beam_width]
        best = paths[0]
        latest = best.steps[-1]
        visible = {mark for step in best.steps for mark in step.marks}
        visible.update(latest.pending)
        added = visible - self.recent_marks - self.fixed_marks
        removed = self.recent_marks - visible - self.fixed_marks

        if len(best.steps) >= self.history:
            # Commit the oldest decision, bounding memory and preventing distant
            # passages from rewriting an already established alignment.
            first = best.steps[0]
            self.fixed_marks.update(first.marks)
            paths = [Path(p.cost - best.cost, p.index, p.remaining, p.steps[1:])
                     for p in paths if p.steps[0] == first]
        self.paths = paths
        self.recent_marks = visible - self.fixed_marks
        return latest, added, removed, best.index == len(self.chords)

    @property
    def next_index(self):
        return self.paths[0].index
