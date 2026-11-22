"""Fixed-tempo piano practice. Score time is measured in quarter notes."""
from bisect import bisect_left, bisect_right
from collections import Counter
import math
from time import monotonic

from piano import PianoSound


class Performance:
    perfect_window = .050
    good_window = .140

    def __init__(self, notes, end_quarter, bpm, quarters_per_beat=1):
        self.seconds_per_quarter = 60 / bpm
        self.period = self.seconds_per_quarter * quarters_per_beat
        # Two voices written in unison can be played with one physical key.
        durations = {}
        for quarter, duration, pitch in notes:
            key = quarter, pitch
            durations[key] = max(durations.get(key, 0), duration)
        self.notes = [(q * self.seconds_per_quarter, (q + d) * self.seconds_per_quarter, p)
                      for (q, p), d in sorted(durations.items())]
        self.starts = [start for start, end, pitch in self.notes]
        self.end = max(end_quarter * self.seconds_per_quarter, max(end for _, end, _ in self.notes),
                       self.starts[-1] + self.good_window)
        self.grades = [None] * len(self.notes)
        self.counts = dict.fromkeys(("Perfect", "Good", "Miss"), 0)
        self.wrong_at = Counter()
        self.expired = 0

    def expire(self, now):
        feedback = []
        while self.expired < len(self.notes) and self.starts[self.expired] + self.good_window < now:
            i = self.expired
            self.expired += 1
            if self.grades[i] is not None:
                continue
            start, _, pitch = self.notes[i]
            self.grades[i] = "Miss"
            if self.wrong_at[start]:
                self.wrong_at[start] -= 1
            else:
                self.counts["Miss"] += 1
                feedback.append((pitch, "Miss"))
        return feedback

    def press(self, pitch, when):
        if when < -self.good_window or when > self.end:
            return []
        feedback = self.expire(when)
        epsilon = 1e-9
        lo = bisect_left(self.starts, when - self.good_window - epsilon, self.expired)
        hi = bisect_right(self.starts, when + self.good_window + epsilon, lo)
        pending = [i for i in range(lo, hi) if self.grades[i] is None]
        matches = [i for i in pending if self.notes[i][2] == pitch]
        if matches:
            i = min(matches, key=lambda i: abs(self.starts[i] - when))
            grade = "Perfect" if abs(self.starts[i] - when) <= self.perfect_window + epsilon else "Good"
            self.grades[i] = grade
        else:
            grade = "Miss"
            if pending:
                # A wrong key can replace a missing chord member. Wait until
                # its window closes to know which members were actually hit.
                nearest = min(pending, key=lambda i: abs(self.starts[i] - when))
                self.wrong_at[self.starts[nearest]] += 1
        self.counts[grade] += 1
        return feedback + [(pitch, grade)]


class PracticeSound(PianoSound):
    """Mix the metronome at its scheduled sample positions, independently of Tk redraws."""

    def __init__(self, volume):
        super().__init__()
        import numpy as np
        t = np.arange(round(.035 * self.rate)) / self.rate
        self.click = (.42 * np.sin(2 * np.pi * 1550 * t) * np.exp(-110 * t)).astype(np.float32)
        self.volume = volume
        self.clock = None

    def mix(self, data, frames, time_info, status):
        import numpy as np
        audio, flag = super().mix(data, frames, time_info, status)
        if self.clock is None or not self.volume:
            return audio, flag
        origin, period, end = self.clock
        latency = max(0, time_info["output_buffer_dac_time"] - time_info["current_time"])
        start = monotonic() + latency - origin
        beat = max(-4, math.floor((start - len(self.click) / self.rate) / period) + 1)
        offset = round((beat * period - start) * self.rate)
        if offset >= frames or beat * period >= end:
            return audio, flag
        skip = max(0, -offset)
        first = max(0, offset)
        length = min(frames - first, len(self.click) - skip)
        if length > 0:
            mixed = np.frombuffer(audio, dtype=np.float32).copy()
            mixed[first:first + length] += self.click[skip:skip + length] * self.volume
            audio = np.clip(mixed, -1, 1).tobytes()
        return audio, flag
