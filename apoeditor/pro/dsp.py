"""numpy signal processing for the Pro features.

- `spectrum_db`: windowed FFT of a captured block, smoothed onto the graph's
  log-spaced frequencies.
- `log_sweep` / `deconvolve`: exponential sine sweep (Farina) measurement,
  which separates harmonic distortion from the linear response.
- `fit_peq`: greedy peaking-filter fit that brings a measurement towards a
  target, using the editor's own biquad maths so the filters it proposes
  behave exactly as Equalizer APO will run them.
"""

from __future__ import annotations

import math

import numpy as np

from ..config.model import FilterLine
from ..dsp import analysis


def octave_smooth(freqs_in, values, freqs_out, fraction: float = 6.0, total: bool = False):
    """Mean (or sum, with `total`) of linear values in a 1/`fraction`-octave
    window around each output frequency.

    Smoothing is done on power, not dB: averaging dB would drag a narrow
    peak down towards the empty bins around it.
    """
    freqs_in = np.asarray(freqs_in, dtype=float)
    values = np.asarray(values, dtype=float)
    half = 2.0 ** (1.0 / (2.0 * fraction))
    # Cumulative sums make every window an O(1) lookup.
    cumulative = np.concatenate(([0.0], np.cumsum(values)))
    out = np.empty(len(freqs_out))
    for i, f in enumerate(freqs_out):
        lo = np.searchsorted(freqs_in, f / half)
        hi = np.searchsorted(freqs_in, f * half, side="right")
        if hi <= lo:
            out[i] = np.interp(f, freqs_in, values)
        else:
            band = cumulative[hi] - cumulative[lo]
            out[i] = band if total else band / (hi - lo)
    return out


def spectrum_db(block, rate: float, freqs_out, fraction: float = 6.0):
    """dBFS spectrum of one (frames, channels) block, mixed to mono."""
    data = np.asarray(block, dtype=float)
    if data.ndim == 2:
        data = data.mean(axis=1)
    if len(data) < 16:
        return np.full(len(freqs_out), -120.0)
    window = np.hanning(len(data))
    spectrum = np.fft.rfft(data * window)
    # Amplitude scaled so a full-scale sine peaks at 1, then band power summed
    # and divided by the Hann window's noise bandwidth (1.5 bins), so a
    # full-scale sine reads 0 dBFS whatever the smoothing width.
    power = (np.abs(spectrum) * 2.0 / window.sum()) ** 2
    bins = np.fft.rfftfreq(len(data), 1.0 / rate)
    band = octave_smooth(bins[1:], power[1:], freqs_out, fraction, total=True) / 1.5
    return 10.0 * np.log10(np.maximum(band, 1e-12))


def log_sweep(f1: float, f2: float, seconds: float, rate: int, level: float = 0.5):
    """(sweep, inverse filter) for an exponential sine sweep."""
    count = int(seconds * rate)
    t = np.arange(count) / rate
    ratio = math.log(f2 / f1)
    sweep = np.sin(2 * math.pi * f1 * seconds / ratio * (np.exp(t * ratio / seconds) - 1.0))
    fade = min(int(0.01 * rate), count // 10)
    if fade:
        ramp = np.linspace(0.0, 1.0, fade)
        sweep[:fade] *= ramp
        sweep[-fade:] *= ramp[::-1]
    # Time-reversed sweep with a -6 dB/octave envelope undoes the pink tilt.
    inverse = sweep[::-1] * np.exp(-t * ratio / seconds)
    return level * sweep, inverse


def deconvolve(recorded, inverse):
    """Linear impulse response from a recorded sweep (mono)."""
    recorded = np.asarray(recorded, dtype=float)
    if recorded.ndim == 2:
        recorded = recorded.mean(axis=1)
    size = 1 << int(math.ceil(math.log2(len(recorded) + len(inverse))))
    product = np.fft.rfft(recorded, size) * np.fft.rfft(inverse, size)
    full = np.fft.irfft(product, size)
    # The linear response starts at the peak; distortion products lie before it.
    peak = int(np.argmax(np.abs(full)))
    return full[peak:peak + size // 4]


def response_db(ir, rate: float, freqs_out, fraction: float = 12.0):
    """Smoothed magnitude of an impulse response, normalised to 0 dB at 1 kHz."""
    ir = np.asarray(ir, dtype=float)
    spectrum = np.fft.rfft(ir)
    bins = np.fft.rfftfreq(len(ir), 1.0 / rate)
    power = np.abs(spectrum) ** 2
    smoothed = 10.0 * np.log10(np.maximum(octave_smooth(bins[1:], power[1:], freqs_out, fraction), 1e-24))
    reference = np.interp(1000.0, freqs_out, smoothed)
    return smoothed - reference


# ---------------------------------------------------------------------------
# Filter fitting
# ---------------------------------------------------------------------------
def _filters_db(filters, freqs, fs):
    total = np.zeros(len(freqs))
    for line in filters:
        total += np.asarray(analysis.magnitude_db(analysis.line_response(line, freqs, fs)))
    return total


def fit_peq(
    freqs,
    measured_db,
    target_db,
    max_filters: int = 10,
    fs: float = 48000.0,
    f_low: float = 20.0,
    f_high: float = 12000.0,
    max_gain: float = 12.0,
) -> list[FilterLine]:
    """Peaking filters that move `measured_db` towards `target_db`.

    Greedy: each round adds a filter at the largest remaining error inside
    [f_low, f_high], sized to that error and its width, then nudges every
    filter's frequency, gain and Q to lower the RMS error. Boosts are capped
    harder than cuts, since boosting a measured dip rarely fills it.
    """
    freqs = list(map(float, freqs))
    measured = np.asarray(measured_db, dtype=float)
    target = np.asarray(target_db, dtype=float)
    band = np.array([f_low <= f <= f_high for f in freqs])
    log_f = np.log2(np.asarray(freqs))
    filters: list[FilterLine] = []

    def error(current):
        diff = (target - measured - _filters_db(current, freqs, fs))[band]
        return float(np.sqrt(np.mean(diff ** 2)))

    for _ in range(max_filters):
        remaining = target - measured - _filters_db(filters, freqs, fs)
        masked = np.where(band, remaining, 0.0)
        index = int(np.argmax(np.abs(masked)))
        peak = masked[index]
        if abs(peak) < 0.5:
            break
        # Width: span around the peak where the error keeps over half its size.
        lo = hi = index
        while lo > 0 and abs(masked[lo - 1]) > abs(peak) / 2 and np.sign(masked[lo - 1]) == np.sign(peak):
            lo -= 1
        while hi < len(freqs) - 1 and abs(masked[hi + 1]) > abs(peak) / 2 and np.sign(masked[hi + 1]) == np.sign(peak):
            hi += 1
        octaves = max(float(log_f[hi] - log_f[lo]), 0.1)
        q = min(max(math.sqrt(2 ** octaves) / (2 ** octaves - 1), 0.3), 8.0)
        gain = float(np.clip(peak, -max_gain, max_gain / 2))
        filters.append(FilterLine(len(filters) + 1, "PK", round(freqs[index], 1), round(gain, 1), round(q, 2)))
        _refine(filters, error)
    return filters


def _refine(filters, error, rounds: int = 2) -> None:
    """Coordinate descent on every filter's Fc, gain and Q."""
    best = error(filters)
    for _ in range(rounds):
        for line in filters:
            for name, steps in (("fc", (0.94, 1.06)), ("gain", (-0.5, 0.5)), ("q", (0.85, 1.18))):
                for step in steps:
                    old = getattr(line, name)
                    new = old + step if name == "gain" else old * step
                    if name == "q":
                        new = min(max(new, 0.2), 10.0)
                    setattr(line, name, round(new, 2 if name == "q" else 1))
                    candidate = error(filters)
                    if candidate < best - 1e-4:
                        best = candidate
                    else:
                        setattr(line, name, old)
