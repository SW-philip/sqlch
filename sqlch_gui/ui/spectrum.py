"""Spectrum math for the visualizer: log-spaced band levels from raw samples,
and the rise/fall smoothing that makes them read as bars. No GTK."""

import numpy as np

FMIN, FMAX = 40.0, 16000.0
FLOOR_DB, CEIL_DB = -72.0, -12.0
# Music falls off ~3 dB/octave; tilting it back keeps the treble bars alive.
TILT_DB_PER_OCT = 3.0


def band_edges(n_bands: int, rate: int, nfft: int,
               fmin: float = FMIN, fmax: float = FMAX) -> np.ndarray:
    """FFT bin index bounds for n_bands log-spaced bands: band i covers bins
    edges[i]:edges[i+1], never empty, even where bands are narrower than a bin."""
    fmax = min(fmax, rate / 2)
    edges = np.geomspace(fmin, fmax, n_bands + 1) * nfft / rate
    edges = np.round(edges).astype(int)
    edges[0] = max(edges[0], 1)   # skip DC
    for i in range(1, len(edges)):
        edges[i] = max(edges[i], edges[i - 1] + 1)
    return edges


def band_levels(samples: np.ndarray, rate: int, n_bands: int,
                gain_db: float = 0.0) -> np.ndarray:
    """0..1 level per band: Hann-windowed FFT, per-band peak magnitude in dB,
    tilted for music's falloff and mapped FLOOR_DB..CEIL_DB onto 0..1."""
    n = len(samples)
    if n < 2:
        return np.zeros(n_bands)
    window = np.hanning(n)
    mag = np.abs(np.fft.rfft(samples * window)) * 2.0 / window.sum()
    edges = band_edges(n_bands, rate, n)
    edges = np.minimum(edges, len(mag) - 1)
    peaks = np.array([mag[lo:max(hi, lo + 1)].max() for lo, hi in zip(edges[:-1], edges[1:])])
    centers = np.sqrt(np.maximum(edges[:-1], 1) * np.maximum(edges[1:], 1)) * rate / n
    db = 20.0 * np.log10(peaks + 1e-12)
    db += TILT_DB_PER_OCT * np.log2(centers / 1000.0) + gain_db
    return np.clip((db - FLOOR_DB) / (CEIL_DB - FLOOR_DB), 0.0, 1.0)


class Smoother:
    """Fast attack, eased release, and falling peak caps per band."""

    ATTACK = 0.6
    PEAK_HOLD = 18     # frames a peak cap waits before it falls
    PEAK_FALL = 0.012  # per frame, accelerating

    def __init__(self, n: int, smoothing: float = 0.7):
        self.smoothing = smoothing
        self.resize(n)

    def resize(self, n: int):
        self.levels = np.zeros(n)
        self.peaks = np.zeros(n)
        self._hold = np.zeros(n)
        self._fall = np.zeros(n)

    def update(self, target: np.ndarray) -> np.ndarray:
        if len(target) != len(self.levels):
            self.resize(len(target))
        rising = target > self.levels
        rate = np.where(rising, self.ATTACK, 1.0 - self.smoothing)
        self.levels += (target - self.levels) * rate
        bumped = self.levels >= self.peaks
        self.peaks = np.where(bumped, self.levels, self.peaks)
        self._hold = np.where(bumped, self.PEAK_HOLD, self._hold - 1)
        self._fall = np.where(bumped | (self._hold > 0), 0.0, self._fall + self.PEAK_FALL)
        self.peaks = np.maximum(self.levels, self.peaks - self._fall)
        return self.levels

    def quiet(self, eps: float = 1e-3) -> bool:
        """Nothing left to animate."""
        return bool(self.peaks.max(initial=0.0) < eps)
