"""Per-piano harmonic templates. Profiles contain spectral measurements only."""
from contextlib import closing
import json
import os
from pathlib import Path
import sqlite3

ANCHORS = (21, 36, 48, 60, 72, 84, 96, 108)
GENERIC = "Generic piano"
PARTIALS = 12


def note_name(key):
    names = ("C", "C#", "D", "Eb", "E", "F", "F#", "G", "Ab", "A", "Bb", "B")
    return f"{names[key % 12]}{key // 12 - 1}"


def profile_db():
    return Path(os.environ.get("LOCALAPPDATA") or Path.home()) / "Cantatio" / "pianos.sqlite3"


def profile_names():
    path = profile_db()
    if not path.is_file():
        return []
    with closing(sqlite3.connect(path)) as db, db:
        return [row[0] for row in db.execute("SELECT name FROM pianos ORDER BY name COLLATE NOCASE")]


def save_profile(name, rows):
    name = name.strip()
    if not name or name.casefold() == GENERIC.casefold() or len(rows) != len(ANCHORS):
        raise ValueError("Choose a piano name and record all prompted keys.")
    if all(row is None for row in rows):
        raise ValueError("Record at least one key before saving.")
    path = profile_db()
    path.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(path)) as db, db:
        db.execute("CREATE TABLE IF NOT EXISTS pianos (name TEXT PRIMARY KEY COLLATE NOCASE, partials TEXT NOT NULL)")
        try:
            db.execute("INSERT INTO pianos VALUES (?, ?)", (name, json.dumps(rows, allow_nan=False)))
        except sqlite3.IntegrityError as error:
            raise ValueError("This piano name is already in use.") from error


def load_profile(name):
    with closing(sqlite3.connect(profile_db())) as db:
        row = db.execute("SELECT partials FROM pianos WHERE name = ?", (name,)).fetchone()
    if row is None:
        raise ValueError("The selected piano profile is unavailable.")
    return json.loads(row[0])


def _bass_partials(spectrum, fundamental, key):
    """Identify a low note from its partial spacing when its fundamental is weak."""
    import numpy as np
    peaks = np.flatnonzero((spectrum[1:-1] > spectrum[:-2]) &
                           (spectrum[1:-1] >= spectrum[2:])) + 1
    peaks = peaks[spectrum[peaks] > spectrum.max() * 0.07]
    left, mid, right = spectrum[peaks-1], spectrum[peaks], spectrum[peaks+1]
    offsets = 0.5 * (right-left) / np.maximum(2*mid-left-right, 1e-10)
    ratios = (peaks + offsets.clip(-0.5, 0.5)) / fundamental
    numbers = np.rint(ratios).astype(int)
    aligned = (numbers >= 1) & (numbers <= 24) & (np.abs(ratios-numbers) <= np.minimum(0.35, 0.028*numbers))
    usable = aligned & (numbers <= PARTIALS)
    supported = numbers[usable]
    if (not len(supported) or np.linalg.norm(mid[aligned]) < 0.8 * np.linalg.norm(mid)
            or np.gcd.reduce(supported) != 1
            or (1 not in supported and len(np.unique(supported)) < 2)):
        hz = 440 * 2 ** ((key - 69) / 12)
        strongest = ratios[np.argsort(mid)[::-1][:3]] * hz
        detail = ", ".join(f"{value:.1f}" for value in strongest)
        limit = PARTIALS * hz
        hint = (f" The strongest peaks are above the template range (up to {limit:.0f} Hz)."
                if len(strongest) and min(strongest) > limit * 1.028 else "")
        hint += f" Retry or select Skip {note_name(key)}."
        raise ValueError(f"Could not confirm {note_name(key)} ({hz:.1f} Hz). "
                         f"Strongest peaks (Hz): {detail or 'none'}.{hint}")
    partials = np.zeros(PARTIALS)
    np.maximum.at(partials, numbers[usable] - 1, mid[usable])
    if not partials.any():
        raise ValueError(f"Too little low-frequency sound to save a {note_name(key)} template.")
    return (partials / partials.max()).tolist()


def measure_note(audio, quiet, rate, key):
    import numpy as np
    size = 2 ** round(np.log2(rate * (0.35 if key <= 48 else 0.18)))
    window = np.hanning(size)
    def spectra(samples):
        frames = np.lib.stride_tricks.sliding_window_view(samples, size)[::size // 4]
        return np.abs(np.fft.rfft(frames * window))
    background = np.percentile(spectra(quiet), 80, axis=0)
    frames = np.maximum(0, spectra(audio) - 2 * background)
    loudness = np.linalg.norm(frames, axis=1)
    selected = frames[loudness > max(0.3, loudness.max() * 0.3, np.linalg.norm(background) * 2)]
    if len(selected) < 3:
        raise ValueError("Too little piano sound. Record again and hold the key.")
    spectrum = np.median(selected, axis=0)
    fundamental = 440 * 2 ** ((key - 69) / 12) * size / rate
    if key <= 48:
        return _bass_partials(spectrum, fundamental, key)
    centers = fundamental * np.arange(1, PARTIALS + 1)
    partials = []
    explained = np.zeros_like(spectrum, dtype=bool)
    for center in centers:
        radius = max(2, round(center * 0.012))
        lo, hi = max(1, round(center) - radius), min(len(spectrum), round(center) + radius + 1)
        partials.append(float(spectrum[lo:hi].max()) if lo < hi else 0.)
        explained[lo:hi] = True
    # Verify that the main peak is on a harmonic of the requested key and
    # that its fundamental is present (reject silence and an octave above).
    peak = int(np.argmax(spectrum))
    harmonic = max(1, round(peak / fundamental))
    left, mid, right = spectrum[max(0, peak-1)], spectrum[peak], spectrum[min(len(spectrum)-1, peak+1)]
    offset = np.clip(0.5*(right-left) / max(2*mid-left-right, 1e-10), -0.5, 0.5)
    if (abs((peak+offset)/(harmonic*fundamental)-1) > 0.027 or
            partials[0] < 0.06 * mid or np.linalg.norm(spectrum[explained]) < 0.78 * np.linalg.norm(spectrum)):
        raise ValueError(f"Could not confirm {note_name(key)}. Play only that key and try again.")
    return (np.array(partials) / max(partials)).tolist()


def record_template(connection, key, device):
    import numpy as np
    import pyaudio
    from piano_follower import open_microphone, mono_samples
    audio = pyaudio.PyAudio()
    try:
        info = audio.get_default_input_device_info() if device is None else audio.get_device_info_by_index(device)
        stream, rate, hop, channels, fmt = open_microphone(audio, info)
        try:
            def capture(seconds):
                return np.concatenate([mono_samples(stream.read(hop, exception_on_overflow=False), channels, fmt)
                                       for _ in range(int(np.ceil(seconds * rate / hop)))])
            connection.send(("status", "Measuring background. Keep the piano quiet..."))
            quiet = capture(0.65)
            connection.send(("status", f"Play {note_name(key)} now and hold it for one second."))
            take = capture(3.2)
            connection.send(("recording", (key, rate, take.astype("float32", copy=False).tobytes())))
            result = measure_note(take, quiet, rate, key)
            connection.send(("complete", result))
        finally:
            stream.close()
    finally:
        audio.terminate()


def replay_recording(rate, samples):
    import numpy as np
    import pyaudio
    audio = pyaudio.PyAudio()
    try:
        device = audio.get_default_output_device_info()
        output_rate = int(device["defaultSampleRate"])
        signal = np.frombuffer(samples, dtype=np.float32)
        if rate != output_rate:
            positions = np.arange(round(len(signal) * output_rate / rate)) * rate / output_rate
            signal = np.interp(positions, np.arange(len(signal)), signal)
        pcm = np.rint(np.clip(signal, -1, 1) * 32767).astype(np.int16)
        channels = min(2, int(device["maxOutputChannels"]))
        stream = audio.open(format=pyaudio.paInt16, channels=channels, rate=output_rate,
                            output=True, output_device_index=device["index"])
        try:
            stream.write(np.repeat(pcm, channels).tobytes())
            stream.stop_stream()
        finally:
            stream.close()
    finally:
        audio.terminate()


class TemplateBank:
    """Greedy nonnegative fit of up to ten keys to a magnitude spectrum."""
    def __init__(self, rows, bins, size):
        import numpy as np
        measured = [(key, row) for key, row in zip(ANCHORS, rows) if row is not None]
        if not measured:
            raise ValueError("This piano profile contains no recorded keys.")
        anchors, rows = zip(*measured)
        rows = np.asarray(rows)
        self.bass_partials = {key - 21: np.flatnonzero(row >= 0.07)
                              for key, row in zip(anchors, rows) if key <= 48 and row[0] < 0.07}
        amplitudes = np.stack([np.interp(np.arange(21, 109), anchors, column)
                               for column in rows.T], axis=1)
        centers = np.rint(bins).astype(int)
        indices = centers[:, :, None] + np.arange(-2, 3)
        self.indices = np.clip(indices, 0, size // 2)
        distance = indices - bins[:, :, None]
        weights = amplitudes[:, :, None] * np.exp(-0.5 * (distance / 0.86)**2)
        weights[indices != self.indices] = 0
        self.weights = weights / np.maximum(1e-9, np.linalg.norm(weights, axis=(1, 2))[:, None, None])

    def bass_level(self, spectrum, index):
        import numpy as np
        partials = self.bass_partials[index]
        if len(partials) < 2:
            return 0.
        levels = spectrum[self.indices[index, partials, 2]]
        supported = partials[levels >= max(0.02, levels.max() * 0.10)]
        if len(supported) < 2 or np.gcd.reduce(supported + 1) != 1:
            return 0.
        return float(np.partition(levels, -2)[-2])

    def match(self, spectrum, pitched, threshold, fundamentals):
        import numpy as np
        residual = spectrum.copy()
        keys = set()
        available = pitched.copy()
        for _ in range(10):
            fit = (residual[self.indices] * self.weights).sum(axis=(1, 2))
            eligible = available & (residual[fundamentals] >= threshold)
            for index in self.bass_partials:
                if index + 21 not in keys and self.bass_level(residual, index) >= threshold:
                    eligible[index] = True
            fit[~eligible] = 0
            best = int(fit.argmax())
            if fit[best] < threshold:
                break
            keys.add(best + 21)
            available[best] = False
            np.subtract.at(residual, self.indices[best], fit[best] * self.weights[best])
            np.maximum(residual, 0, out=residual)
        return frozenset(keys)
