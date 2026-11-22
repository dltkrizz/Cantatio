"""Streaming Basic Pitch detector, using overlapping microphone windows."""
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from math import gcd
import os
import tempfile

import numpy as np


def checked_pitch(signal, key, start, end, solo):
    """Verify the model pitch; refine nearby solo notes with a clear fundamental."""
    samples = signal[max(0, int(start * 22050)):min(len(signal), int(end * 22050))]
    if len(samples) < 128:
        return None
    samples = samples[:4096]
    spectrum = np.abs(np.fft.rfft(samples * np.hanning(len(samples))))
    if solo:
        peak = int(np.argmax(spectrum))
        if 2 <= peak < len(spectrum) - 1:
            left, mid, right = np.log(np.maximum(spectrum[peak-1:peak+2], 1e-12))
            offset = 0.5 * (right-left) / max(2*mid-left-right, 1e-12)
            bin_position = peak + np.clip(offset, -0.5, 0.5)
            hz = bin_position * 22050 / len(samples)
            pitch = 69 + 12 * np.log2(hz / 440)
            nearest = round(pitch)
            if (21 <= nearest <= 108 and abs(nearest-key) <= 2 and abs(pitch-nearest) <= 0.35
                    and bin_position >= 8):
                # Check that this fundamental and its harmonics explain the take.
                # Unrelated peaks in a chord should prevent a single-note correction.
                bins = np.arange(len(spectrum))
                harmonic = np.rint(bins / bin_position)
                aligned = (harmonic >= 1) & (abs(bins-harmonic*bin_position) <= 2)
                if np.sum(spectrum[aligned]**2) >= 0.92 * np.sum(spectrum**2):
                    return int(nearest)
    fundamental = 440 * 2 ** ((key - 69) / 12) * len(samples) / 22050
    for harmonic in range(1, 6):
        center = round(harmonic * fundamental)
        radius = max(1, round(center * 0.012))
        if center <= radius or center + radius >= len(spectrum):
            continue
        band = spectrum[center-radius:center+radius+1]
        local = spectrum[max(1, center-radius-10):center+radius+11]
        if band.max() > 6 * max(1e-9, np.median(local)):
            # Check the actual peak position as well as the band's energy.
            peak = center - radius + int(band.argmax())
            if peak == len(spectrum)-1 or spectrum[peak] < max(spectrum[peak-1], spectrum[peak+1]):
                continue
            left, mid, right = np.log(np.maximum(spectrum[peak-1:peak+2], 1e-12))
            offset = 0.5 * (right-left) / max(2*mid-left-right, 1e-12)
            if abs((peak+offset) / (harmonic * fundamental) - 1) < 0.029:
                return key
    return None


class BasicPitchDetector:
    def __init__(self, rate):
        # Leave CPU time for microphone capture and the score window.
        os.environ.setdefault("TF_NUM_INTRAOP_THREADS", "2")
        os.environ.setdefault("TF_NUM_INTEROP_THREADS", "1")
        os.environ.setdefault("NUMBA_CACHE_DIR", os.path.join(tempfile.gettempdir(), "basic-pitch-numba"))
        from basic_pitch import ICASSP_2022_MODEL_PATH
        from basic_pitch.inference import Model
        self.model = Model(ICASSP_2022_MODEL_PATH)
        self.rate = rate
        self.window = round(rate * 2.5)
        self.blocks = deque()
        self.buffered = self.samples = 0
        self.next_window = round(rate * 0.5)
        self.executor = ThreadPoolExecutor(max_workers=1)
        self.pending = None
        self.history = deque(maxlen=3)
        self.active = set()
        self.last_heard = frozenset()
        self.hearing_status = "Collecting microphone audio..."
        self.latest_note_end = -1.0
        self.last_onsets = {}

    def close(self):
        self.executor.shutdown(wait=True)

    def predict(self, audio):
        from scipy.signal import resample_poly
        from basic_pitch.constants import AUDIO_N_SAMPLES, FFT_HOP
        from basic_pitch.inference import window_audio_file, unwrap_output
        from basic_pitch.note_creation import model_output_to_notes
        # A short note can finish between two predictions. Check the loudest
        # 40 ms of the window so trailing silence cannot discard the note.
        block = round(self.rate * 0.04)
        padded_audio = np.pad(audio, (0, (-len(audio)) % block))
        rms = float(np.sqrt(np.max(np.mean(padded_audio.reshape(-1, block) ** 2, axis=1))))
        if rms < 0.00025:
            return [], "Input too quiet"
        audio = audio * max(1.0, min(24.0, 0.025 / rms, 0.95 / max(abs(audio).max(), 1e-9)))
        divisor = gcd(self.rate, 22050)
        signal = resample_poly(audio, 22050 // divisor, self.rate // divisor)
        # Same overlap, padding and decoding as basic_pitch.inference.predict.
        overlap = 30 * FFT_HOP
        padded = np.pad(signal, (overlap // 2, 0))
        outputs = [self.model.predict(window[None, ...])
                   for window, _ in window_audio_file(padded, AUDIO_N_SAMPLES - overlap)]
        frames = {key: unwrap_output(np.concatenate([v[key] for v in outputs]), len(signal), 30)
                  for key in outputs[0]}
        duration = len(signal) / 22050
        # Try the original settings first. For quiet or short notes, require
        # an onset in the second pass instead of filling in a melody from noise.
        for onset, frame, seconds, melody in ((0.55, 0.35, 0.130, True),
                                               (0.35, 0.22, 0.065, False)):
            _, events = model_output_to_notes(frames, onset_thresh=onset, frame_thresh=frame,
                min_note_len=round(seconds * 22050 / FFT_HOP), include_pitch_bends=False,
                melodia_trick=melody)
            candidates = [(int(key), float(start), min(float(end), duration))
                          for start, end, key, amplitude, _ in events if amplitude >= 0.10 and start < duration]
            notes = []
            for key, start, end in candidates:
                solo = not any(other != key and a < end and b > start for other, a, b in candidates)
                verified = checked_pitch(signal, key, start, end, solo)
                if verified is not None:
                    notes.append((verified, start, end))
            if notes:
                return notes, ""
        from piano_profiles import note_name
        scores = frames["note"].max(axis=0)
        best = int(scores.argmax())
        level = 20 * np.log10(rms)
        return [], (f"No note confirmed | Input {level:.0f} dBFS | "
                    f"Top model score: {note_name(21 + best)} {scores[best]:.2f}")

    def observe(self, block):
        self.blocks.append(block)
        self.buffered += len(block)
        self.samples += len(block)
        while self.buffered - len(self.blocks[0]) >= self.window:
            self.buffered -= len(self.blocks.popleft())
        attacks = None
        if self.pending is not None and self.pending.done():
            onsets = {}
            notes, self.hearing_status = self.pending.result()
            if notes:
                end = max(end for _, _, end in notes)
                if self.window_start + end >= self.latest_note_end - 0.04:
                    self.latest_note_end = max(self.latest_note_end, self.window_start + end)
                    self.last_heard = frozenset(key for key, _, stop in notes if stop >= end - 0.05)
            for key, start, end in notes:
                if self.window_start + end >= self.window_end - 0.30:
                    onsets[key] = max(onsets.get(key, -1), self.window_start + start)
            self.history.append(onsets)
            stable = {key for frame in self.history for key in frame
                      if sum(key in other for other in self.history) >= 2}
            attacks = stable - self.active
            # A held note clipped at the left window edge has no new attack.
            for key in stable & onsets.keys():
                onset = onsets[key]
                if onset > self.window_start + 0.10 and onset > self.last_onsets.get(key, onset) + 0.15:
                    attacks.add(key)
                if key in attacks:
                    self.last_onsets[key] = onset
            self.active = stable
            self.pending = None
        if self.pending is None and self.samples >= self.next_window:
            audio = np.concatenate(self.blocks)[-self.window:]
            self.window_end = self.samples / self.rate
            self.window_start = (self.samples - len(audio)) / self.rate
            if not self.last_heard and self.hearing_status == "Collecting microphone audio...":
                self.hearing_status = "Analyzing microphone audio..."
            self.pending = self.executor.submit(self.predict, audio)
            self.next_window = self.samples + round(self.rate * 0.5)
        return attacks or None
