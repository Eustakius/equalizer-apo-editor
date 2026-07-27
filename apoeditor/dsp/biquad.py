"""Digital filter coefficients for every Equalizer APO filter type.

Second-order sections follow the Audio EQ Cookbook; the 6 dB/oct shelves are
first-order sections derived by bilinear transform of the analog prototype.
Each function returns (b, a) coefficient lists, already normalised by a0.
"""

from __future__ import annotations

import math

BUTTERWORTH_Q = 1.0 / math.sqrt(2.0)


def bandwidth_to_q(bw_oct: float) -> float:
    """Convert a bandwidth in octaves to the equivalent Q."""
    if bw_oct <= 0:
        return BUTTERWORTH_Q
    return 1.0 / (2.0 * math.sinh(math.log(2.0) / 2.0 * bw_oct))


def _normalise(b: list[float], a: list[float]) -> tuple[list[float], list[float]]:
    a0 = a[0]
    return [x / a0 for x in b], [x / a0 for x in a]


def peaking(fc: float, fs: float, gain_db: float, q: float):
    a_gain = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * fc / fs
    alpha = math.sin(w0) / (2.0 * max(q, 1e-6))
    cos_w0 = math.cos(w0)
    b = [1.0 + alpha * a_gain, -2.0 * cos_w0, 1.0 - alpha * a_gain]
    a = [1.0 + alpha / a_gain, -2.0 * cos_w0, 1.0 - alpha / a_gain]
    return _normalise(b, a)


def lowpass(fc: float, fs: float, q: float = BUTTERWORTH_Q):
    w0 = 2.0 * math.pi * fc / fs
    alpha = math.sin(w0) / (2.0 * max(q, 1e-6))
    cos_w0 = math.cos(w0)
    b = [(1.0 - cos_w0) / 2.0, 1.0 - cos_w0, (1.0 - cos_w0) / 2.0]
    a = [1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha]
    return _normalise(b, a)


def highpass(fc: float, fs: float, q: float = BUTTERWORTH_Q):
    w0 = 2.0 * math.pi * fc / fs
    alpha = math.sin(w0) / (2.0 * max(q, 1e-6))
    cos_w0 = math.cos(w0)
    b = [(1.0 + cos_w0) / 2.0, -(1.0 + cos_w0), (1.0 + cos_w0) / 2.0]
    a = [1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha]
    return _normalise(b, a)


def bandpass(fc: float, fs: float, q: float):
    w0 = 2.0 * math.pi * fc / fs
    alpha = math.sin(w0) / (2.0 * max(q, 1e-6))
    cos_w0 = math.cos(w0)
    b = [alpha, 0.0, -alpha]
    a = [1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha]
    return _normalise(b, a)


def notch(fc: float, fs: float, q: float):
    w0 = 2.0 * math.pi * fc / fs
    alpha = math.sin(w0) / (2.0 * max(q, 1e-6))
    cos_w0 = math.cos(w0)
    b = [1.0, -2.0 * cos_w0, 1.0]
    a = [1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha]
    return _normalise(b, a)


def allpass(fc: float, fs: float, q: float):
    w0 = 2.0 * math.pi * fc / fs
    alpha = math.sin(w0) / (2.0 * max(q, 1e-6))
    cos_w0 = math.cos(w0)
    b = [1.0 - alpha, -2.0 * cos_w0, 1.0 + alpha]
    a = [1.0 + alpha, -2.0 * cos_w0, 1.0 - alpha]
    return _normalise(b, a)


def _shelf(fc: float, fs: float, gain_db: float, q: float, high: bool):
    """Second-order shelving section.

    Q sets the steepness; Q = 1/sqrt(2) gives the maximally flat shelf that
    Equalizer APO's plain LS/HS types use, and LSC/HSC pass their own Q here.
    """
    a_gain = 10.0 ** (gain_db / 40.0)
    w0 = 2.0 * math.pi * fc / fs
    cos_w0 = math.cos(w0)
    alpha = math.sin(w0) / (2.0 * max(q, 1e-6))
    two_sqrt_a_alpha = 2.0 * math.sqrt(a_gain) * alpha

    if high:
        b = [
            a_gain * ((a_gain + 1.0) + (a_gain - 1.0) * cos_w0 + two_sqrt_a_alpha),
            -2.0 * a_gain * ((a_gain - 1.0) + (a_gain + 1.0) * cos_w0),
            a_gain * ((a_gain + 1.0) + (a_gain - 1.0) * cos_w0 - two_sqrt_a_alpha),
        ]
        a = [
            (a_gain + 1.0) - (a_gain - 1.0) * cos_w0 + two_sqrt_a_alpha,
            2.0 * ((a_gain - 1.0) - (a_gain + 1.0) * cos_w0),
            (a_gain + 1.0) - (a_gain - 1.0) * cos_w0 - two_sqrt_a_alpha,
        ]
    else:
        b = [
            a_gain * ((a_gain + 1.0) - (a_gain - 1.0) * cos_w0 + two_sqrt_a_alpha),
            2.0 * a_gain * ((a_gain - 1.0) - (a_gain + 1.0) * cos_w0),
            a_gain * ((a_gain + 1.0) - (a_gain - 1.0) * cos_w0 - two_sqrt_a_alpha),
        ]
        a = [
            (a_gain + 1.0) + (a_gain - 1.0) * cos_w0 + two_sqrt_a_alpha,
            -2.0 * ((a_gain - 1.0) + (a_gain + 1.0) * cos_w0),
            (a_gain + 1.0) + (a_gain - 1.0) * cos_w0 - two_sqrt_a_alpha,
        ]
    return _normalise(b, a)


def _shelf_first_order(fc: float, fs: float, gain_db: float, high: bool):
    """6 dB/oct shelf: bilinear transform of the first-order analog prototype."""
    a_gain = 10.0 ** (gain_db / 40.0)
    k = math.tan(math.pi * fc / fs)
    if high:
        b = [a_gain * (a_gain + k), a_gain * (k - a_gain)]
        a = [1.0 + a_gain * k, a_gain * k - 1.0]
    else:
        b = [a_gain * (1.0 + a_gain * k), a_gain * (a_gain * k - 1.0)]
        a = [a_gain + k, k - a_gain]
    return _normalise(b, a)


def coefficients_for(line, fs: float):
    """Return (b, a) for a FilterLine, or None if it has no frequency response."""
    from ..config.model import FilterLine

    if not isinstance(line, FilterLine) or not line.enabled:
        return None

    kind = line.filter_type
    if kind == "None":
        return None
    if kind == "IIR":
        if len(line.coeffs) < 2:
            return None
        half = len(line.coeffs) // 2
        b, a = line.coeffs[:half], line.coeffs[half:]
        if not a or a[0] == 0:
            return None
        return _normalise(list(b), list(a))

    fc = min(max(line.fc, 0.1), fs / 2.0 - 1.0)
    q = bandwidth_to_q(line.bw_oct) if line.bw_oct is not None else line.q
    gain = line.gain

    if kind in ("PK", "Modal"):
        return peaking(fc, fs, gain, q)
    if kind == "LP":
        return lowpass(fc, fs)
    if kind == "LPQ":
        return lowpass(fc, fs, q)
    if kind == "HP":
        return highpass(fc, fs)
    if kind == "HPQ":
        return highpass(fc, fs, q)
    if kind == "BP":
        return bandpass(fc, fs, q)
    if kind == "NO":
        return notch(fc, fs, q)
    if kind == "AP":
        return allpass(fc, fs, q)
    if kind in ("LS", "LS 12dB"):
        return _shelf(fc, fs, gain, BUTTERWORTH_Q, high=False)
    if kind in ("HS", "HS 12dB"):
        return _shelf(fc, fs, gain, BUTTERWORTH_Q, high=True)
    if kind == "LS 6dB":
        return _shelf_first_order(fc, fs, gain, high=False)
    if kind == "HS 6dB":
        return _shelf_first_order(fc, fs, gain, high=True)
    if kind == "LSC":
        return _shelf(fc, fs, gain, q, high=False)
    if kind == "HSC":
        return _shelf(fc, fs, gain, q, high=True)
    return None
