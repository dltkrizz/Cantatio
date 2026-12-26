"""Fixed-tempo piano practice. Score time is measured in quarter notes."""
from bisect import bisect_left, bisect_right
from collections import Counter
from functools import cached_property
import math
from time import monotonic

from piano import PianoSound


class Performance:
    perfect_window = .050
    default_tolerance_ms = 140
    timing_tolerances_ms = (60, 80, 100, 140, 180, 220, 260, 300)

    def __init__(self, notes, end_quarter, bpm, quarters_per_beat=None, *,
                 bars=None, tolerance_ms=default_tolerance_ms):
        self.good_window = tolerance_ms / 1000
        self.seconds_per_quarter = 60 / bpm
        self.bars = bars or [{"start": 0, "written": 0, "beats": 4, "beat_type": 4}]
        self.bar_starts = [bar["start"] for bar in self.bars]
        self.end_quarter = end_quarter
        self.beat_unit = quarters_per_beat
        first = self.bars[0]
        unit = quarters_per_beat or 4 / first["beat_type"]
        self.period = self.seconds_per_quarter * unit
        self.count_in = math.ceil(first["beats"] * 4 / first["beat_type"] / unit)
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

    def written_quarter(self, now):
        quarter = max(0, now / self.seconds_per_quarter)
        bar = self.bars[bisect_right(self.bar_starts, quarter + 1e-9) - 1]
        return bar["written"] + quarter - bar["start"]

    def clicks(self):
        for beat in range(-self.count_in, 0):
            yield beat * self.period, beat == -self.count_in
        for bar, end in zip(self.bars, self.bar_starts[1:] + [self.end_quarter]):
            step = self.beat_unit or 4 / bar["beat_type"]
            start = bar["start"]
            if bar.get("pickup"):
                start += (end - start) % step
            for beat in range(math.ceil((end - start - 1e-9) / step)):
                yield (start + beat * step) * self.seconds_per_quarter, beat == 0 and not bar.get("pickup")

    def expire(self, now):
        feedback = []
        while self.expired < len(self.notes) and self.starts[self.expired] + self.good_window + 1e-9 < now:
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


class ScoreGuide:
    """Render a soft reed tone for each score note, including overlapping voices."""

    def __init__(self, notes, rate):
        self.rate = rate
        self.notes = [(round(start * rate), round(end * rate), pitch)
                      for start, end, pitch in notes]
        self.starts = [start for start, _, _ in self.notes]
        self.ends = []
        last_end = 0
        for _, end, _ in self.notes:
            last_end = max(last_end, end)
            self.ends.append(last_end)
        self.gain = 0.

    def mix_into(self, output, frame, target_gain):
        import numpy as np
        size = len(output)
        signal = np.zeros(size, dtype=np.float32)
        # Prefix maxima also find sustained notes when enabled mid-phrase.
        first = bisect_right(self.ends, frame)
        stop = bisect_left(self.starts, frame + size)
        for start, end, pitch in self.notes[first:stop]:
            left, right = max(frame, start), min(frame + size, end)
            if left >= right:
                continue
            age = np.arange(left - start, right - start) / self.rate
            remaining = (end - start) / self.rate - age
            envelope = np.minimum(1, np.minimum(age / .012, remaining / .022))
            frequency = 440 * 2 ** ((pitch - 69) / 12)
            phase = 2 * np.pi * frequency * age
            tone = np.sin(phase)
            if 3 * frequency < self.rate / 2:
                tone += .32 * np.sin(3 * phase)
            signal[left-frame:right-frame] += .10 * envelope * tone
        # Fade the switch over 8 ms, including when toggled during a chord.
        if self.gain != target_gain:
            steps = np.arange(1, size + 1) / (.008 * self.rate)
            change = target_gain - self.gain
            gains = self.gain + np.clip(change, -steps, steps)
            signal *= gains
            self.gain = target_gain if steps[-1] >= abs(change) else gains[-1]
        else:
            signal *= target_gain
        output += signal


class PracticeSound(PianoSound):
    """Mix score audio and metronome on the output stream's sample clock."""

    def __init__(self, volume):
        super().__init__()
        self.volume = volume
        self.clock = None
        self.active_clock = None
        self.guide = None
        self.guide_enabled = False
        self.guide_volume = 1.
        self.next_frame = None
        self.click_track = None

    def start_performance(self, origin, game):
        self.click_track = [(round(t * self.rate), accent) for t, accent in game.clicks()]
        self.clock = origin, game.period, game.end

    def _click_tone(self, frequency):
        import numpy as np
        t = np.arange(round(.035 * self.rate)) / self.rate
        return (.42 * np.sin(2 * np.pi * frequency * t) * np.exp(-110 * t)).astype(np.float32)

    @cached_property
    def click(self):
        return self._click_tone(1320)

    @cached_property
    def accent(self):
        return self._click_tone(1760)

    def _clicks_in_buffer(self, frame, frames, period, end):
        left = frame - len(self.click) + 1
        if self.click_track is not None:
            first = bisect_left(self.click_track, (left,))
            stop = bisect_left(self.click_track, (frame + frames,), first)
            return self.click_track[first:stop]
        # The Compose metronome can run indefinitely without a score.
        beat = max(0, math.ceil(left / self.rate / period))
        return [(round(beat * period * self.rate), beat % 4 == 0)] if beat * period < end else []

    def mix(self, data, frames, time_info, status):
        import numpy as np
        audio, flag = super().mix(data, frames, time_info, status)
        clock = self.clock
        if clock is None:
            return audio, flag
        origin, period, end = clock
        if self.active_clock is not clock or status:
            self.active_clock = clock
            latency = max(0, time_info["output_buffer_dac_time"] - time_info["current_time"])
            self.next_frame = round((monotonic() + latency - origin) * self.rate)
        frame = self.next_frame
        self.next_frame += frames
        guide_gain = self.guide_volume if self.guide_enabled else 0.
        guide_active = self.guide is not None and (guide_gain or self.guide.gain)
        if not guide_active and not self.volume:
            return audio, flag
        mixed = np.frombuffer(audio, dtype=np.float32).copy()
        if guide_active:
            self.guide.mix_into(mixed, frame, guide_gain)
        if self.volume:
            for at, accent in self._clicks_in_buffer(frame, frames, period, end):
                tone = self.accent if accent else self.click
                skip, first = max(0, frame - at), max(0, at - frame)
                length = min(frames - first, len(tone) - skip)
                if length > 0:
                    mixed[first:first + length] += tone[skip:skip + length] * self.volume
        return np.clip(mixed, -1, 1).tobytes(), flag
