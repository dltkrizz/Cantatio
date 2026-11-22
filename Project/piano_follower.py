"""Acoustic piano observations and online score alignment for live microphone input."""
import math
from collections import deque


class ChordFollower:
    """Online alignment with substitution, insertion, and skipped-onset costs."""

    def __init__(self, chords):
        self.chords = [frozenset(chord) for chord in chords]
        self.costs = [0.0] + [2.4] * (len(chords) - 1)
        self.position = None

    def observe(self, pitches):
        heard = set(pitches)
        if not heard:
            return self.position
        costs = []
        matches = []
        for i, chord in enumerate(self.chords):
            similarity = 2 * len(chord & heard) / (len(chord) + len(heard))
            matches.append(similarity)
            previous = self.costs[i]
            # Ignore an extra attack, or consume it at this score onset.
            arrival = min(previous + 0.6, 2.4)
            if i:
                arrival = min(arrival, self.costs[i - 1])
            if i >= 2:
                arrival = min(arrival, self.costs[i - 2] + 0.6)
            if i >= 3:
                arrival = min(arrival, self.costs[i - 3] + 1.0)
            if self.position is None and i == 0:
                arrival = 0.0
            costs.append(min(previous + 0.85, arrival + 1.7 * (1 - similarity)))
        best = min(range(len(costs)), key=costs.__getitem__)
        minimum = costs[best]
        self.costs = [cost - minimum for cost in costs]
        if matches[best] >= 0.45:
            self.position = best
        return self.position


class PianoDetector:
    """Estimate piano keys by matching and removing harmonic peaks in each FFT."""

    def __init__(self, rate, hop, profile=None):
        import numpy as np
        self.np = np
        self.size = 2 ** round(math.log2(rate * 0.16))
        self.buffer = np.zeros(self.size)
        self.window = np.hanning(self.size)
        self.noise_floor = np.zeros(self.size // 2 + 1)
        self.harmonics = np.arange(1, 13)
        self.weights = self.harmonics ** -1.0
        keys = np.arange(21, 109)
        bins = 440 * 2 ** ((keys - 69) / 12) * self.size / rate
        self.bins = bins[:, None] * self.harmonics
        self.indices = np.rint(self.bins).astype(int).clip(1, self.size // 2 - 1)
        self.valid = self.bins < self.size // 2 - 1
        from piano_profiles import TemplateBank
        self.templates = TemplateBank(profile, self.bins, self.size) if profile is not None else None
        self.history = deque(maxlen=3)
        self.key_envelope = np.zeros(len(keys))
        self.onset_frames = np.zeros(len(keys), dtype=int)
        self.envelope_decay = 0.5 ** (hop / (0.45 * rate))
        self.quiet_samples = 0
        self.release_samples = round(0.065 * rate)
        self.cooldown = 0
        self.last_attack_indices = []
        self.voiced_samples = 0
        self.refractory = max(2, round(0.09 * rate / hop))

    def calibrate(self, room_audio):
        frames = self.np.lib.stride_tricks.sliding_window_view(room_audio, self.size)[::self.size // 4]
        spectra = self.np.abs(self.np.fft.rfft(frames * self.window))
        self.noise_floor = 2 * self.np.percentile(spectra, 75, axis=0)

    def observe(self, samples):
        np = self.np
        n = len(samples)
        self.buffer[:-n] = self.buffer[n:]
        self.buffer[-n:] = samples
        if np.sqrt(np.mean(samples ** 2)) < 0.00012:
            self.quiet_samples += n
            if self.quiet_samples < self.release_samples:
                return None
            self.history.clear()
            self.key_envelope.fill(0)
            self.onset_frames.fill(0)
            self.buffer.fill(0)
            self.cooldown = 0
            self.voiced_samples = 0
            return None
        self.quiet_samples = 0
        self.voiced_samples += n
        if self.voiced_samples < self.size * 0.65:
            return None
        spectrum = np.abs(np.fft.rfft(self.buffer * self.window))
        broadband_floor = np.median(spectrum)
        spectrum = np.maximum(0, spectrum - self.noise_floor)
        # Measure growth before subtracting harmonics: a partial newly exposed
        # by a fading fundamental can be strong in the residual while shrinking
        # in the actual recording.
        key_levels = spectrum[self.indices[:, 0]]
        if self.templates is not None:
            for index in self.templates.bass_partials:
                key_levels[index] = max(key_levels[index], self.templates.bass_level(spectrum, index))
        rising = key_levels > 1.45 * self.key_envelope + max(0.015, 5 * broadband_floor)
        if self.cooldown:
            rising[self.last_attack_indices] = False
        self.onset_frames = np.maximum(0, self.onset_frames - 1)
        self.onset_frames[rising] = self.refractory + 2
        self.key_envelope = np.maximum(key_levels, self.key_envelope * self.envelope_decay)
        self.cooldown = max(0, self.cooldown - 1)
        threshold = max(0.02, spectrum.max() * 0.065, broadband_floor * 12)
        # Require a measured spectral peak near the key's fundamental. The
        # shoulder of a broad peak can otherwise vote for several adjacent keys.
        centers = self.indices[:, 0]
        peaks = centers + np.argmax(np.stack((spectrum[centers - 1], spectrum[centers],
                                               spectrum[centers + 1])), axis=0) - 1
        peaks = peaks.clip(1, len(spectrum) - 2)
        left, mid, right = spectrum[peaks - 1], spectrum[peaks], spectrum[peaks + 1]
        offset = 0.5 * (right - left) / np.maximum(2 * mid - left - right, 1e-9)
        frequencies = peaks + offset.clip(-0.5, 0.5)
        pitched = (mid >= left) & (mid >= right) & (
            np.abs(frequencies - self.bins[:, 0]) <= np.maximum(0.18, self.bins[:, 0] * 0.025))
        if self.templates is None:
            chord = self._generic_chord(spectrum, pitched, threshold)
        else:
            chord = self.templates.match(spectrum, pitched, threshold, centers)
        self.history.append(chord)
        stable = frozenset.intersection(*self.history) if len(self.history) == self.history.maxlen else frozenset()
        if stable and self.cooldown == 0:
            attacks = frozenset(k for k in stable if self.onset_frames[k - 21] > 0)
            if attacks:
                self.last_attack_indices = [k - 21 for k in attacks]
                self.onset_frames.fill(0)
                self.cooldown = self.refractory
                return attacks
        return None


    def _generic_chord(self, spectrum, pitched, threshold):
        np = self.np
        residual = spectrum.copy()
        detected = set()
        for _ in range(10):
            # Sample local peaks, attenuating bins whose peak is off pitch.
            idx = self.indices
            left, mid, right = residual[idx - 1], residual[idx], residual[idx + 1]
            curvature = np.maximum(2 * mid - left - right, 1e-9)
            offset = (0.5 * (right - left) / curvature).clip(-1, 1)
            distance = np.abs(idx + offset - self.bins)
            tolerance = np.maximum(0.42, self.bins * 0.012)
            levels = mid * np.exp(-0.5 * (distance / tolerance)**2) * self.valid
            # A bright piano can have much louder second and third partials
            # than its fundamental. Odd partials help identify their shared root.
            odd_support = np.minimum(levels[:, 2], 3 * levels[:, 4])
            strength = (levels * self.weights).sum(axis=1) + odd_support
            strength[(levels[:, 0] < threshold) | ~pitched] = 0
            key = int(strength.argmax())
            if strength[key] <= 0:
                break
            detected.add(key + 21)
            fundamental = levels[key, 0]
            # Estimate brightness from odd partials, which are independent of
            # a simultaneously played octave. Leave excess energy for other keys.
            bright = odd_support[key] if levels[key, 1] > 1.65 * fundamental else 0
            for h, center in enumerate(self.bins[key], start=1):
                if center >= len(residual):
                    break
                radius = max(3, math.ceil(center * 0.012))
                lo = max(0, round(center) - radius)
                hi = min(len(residual), round(center) + radius + 1)
                peak = residual[lo:hi].max()
                budget = max(fundamental * 1.5 / math.sqrt(h), 5 * bright / h)
                amplitude = peak if h == 1 else min(peak, budget)
                residual[lo:hi] = np.maximum(0, residual[lo:hi] - amplitude)
        return frozenset(detected)


def open_microphone(audio, info, *, start=True):
    import pyaudio

    last_error = None
    for rate in dict.fromkeys((int(info["defaultSampleRate"]), 48000, 44100)):
        hop = max(1, round(rate * 0.023))
        for channels in dict.fromkeys((1, min(2, int(info["maxInputChannels"])))):
            for sample_format in (pyaudio.paFloat32, pyaudio.paInt16):
                try:
                    stream = audio.open(format=sample_format, channels=channels, rate=rate, input=True,
                                        input_device_index=info["index"], frames_per_buffer=hop, start=start)
                except OSError as error:
                    last_error = error
                    continue
                return stream, rate, hop, channels, sample_format
    raise ValueError(f"Cannot open microphone {info['name']} (#{info['index']}): {last_error}. "
                     "Check Windows microphone access or choose another input and retry.") from last_error


def mono_samples(data, channels, sample_format):
    import numpy as np
    import pyaudio
    if sample_format == pyaudio.paInt16:
        samples = np.frombuffer(data, dtype=np.int16).astype(np.float32) / 32768
    else:
        samples = np.frombuffer(data, dtype=np.float32)
    return samples.reshape(-1, channels).mean(axis=1) if channels > 1 else samples


def follow_microphone(connection, score_file, device_name_or_index=None, piano_name=None):
    import numpy as np
    import pyaudio
    from matching_engine import load_score_part

    part = load_score_part(score_file)
    origin = part.quarter_map(part.first_point.t)
    events = {}
    for note in part.note_array():
        beat = float(note["onset_beat"])
        if beat not in events:
            quarter = float(part.quarter_map(int(note["onset_div"])) - origin)
            events[beat] = (quarter, set())
        events[beat][1].add(int(note["pitch"]))
    beats = sorted(events)
    if not beats:
        raise ValueError("This score contains no pitched notes to match.")
    follower = ChordFollower([events[beat][1] for beat in beats])
    audio = pyaudio.PyAudio()
    try:
        try:
            info = (audio.get_default_input_device_info() if device_name_or_index is None
                    else audio.get_device_info_by_index(device_name_or_index))
        except OSError as error:
            raise ValueError(f"Microphone unavailable: {error}. Refresh the device list and select an input.") from error
        use_ai = piano_name is None
        detector = None
        stream, rate, hop, channels, sample_format = open_microphone(audio, info, start=not use_ai)
        try:
            from piano_profiles import GENERIC, load_profile
            if use_ai:
                connection.send(("status", "Loading Basic Pitch model..."))
                try:
                    from basic_pitch_live import BasicPitchDetector
                    detector = BasicPitchDetector(rate)
                except ImportError as error:
                    import sys
                    raise ValueError(f"Cannot load Basic Pitch in {sys.executable}. {error}. "
                                     "Start the app with the Python 3.11 environment containing Basic Pitch.") from error
                stream.start_stream()
                connection.send(("status", f"Basic Pitch ready on {info['name']}. Play now."))
            else:
                detector = PianoDetector(rate, hop, None if piano_name == GENERIC else load_profile(piano_name))
                connection.send(("status", "Measuring room noise. Please wait one second before playing."))
            room_samples = []
            room_frames = 0
            peak = 0.0
            meter_frames = 0
            displayed_notes = frozenset()
            hearing_status = None
            while True:
                try:
                    data = stream.read(hop, exception_on_overflow=False)
                except OSError as error:
                    raise ValueError(f"Cannot read microphone {info['name']} (#{info['index']}): {error}. "
                                     "Refresh the device list and restart live matching.") from error
                samples = mono_samples(data, channels, sample_format)
                peak = max(peak, float(np.max(np.abs(samples))))
                meter_frames += len(samples)
                if meter_frames >= rate / 8:
                    connection.send(("mic_level", 20 * math.log10(max(peak, 1e-6))))
                    peak = 0.0
                    meter_frames = 0
                if not use_ai and room_frames < rate:
                    room_samples.append(samples)
                    room_frames += len(samples)
                    if room_frames >= rate:
                        detector.calibrate(np.concatenate(room_samples))
                        room_samples.clear()
                        connection.send(("status", f"Ready to play on {info['name']} ({rate} Hz, {channels} ch)"))
                    continue
                chord = detector.observe(samples)
                if use_ai and not detector.last_heard and detector.hearing_status != hearing_status:
                    hearing_status = detector.hearing_status
                    connection.send(("hearing_status", hearing_status))
                if use_ai and detector.last_heard != displayed_notes:
                    displayed_notes = detector.last_heard
                    connection.send(("heard_notes", sorted(displayed_notes)))
                if chord is None:
                    continue
                if not use_ai:
                    connection.send(("heard_notes", sorted(chord)))
                index = follower.observe(chord)
                if index is not None:
                    beat = beats[index]
                    connection.send(("quarter", events[beat][0]))
                    connection.send(("beat", beat))
        finally:
            stream.close()
            if use_ai and detector is not None:
                detector.close()
    finally:
        audio.terminate()
