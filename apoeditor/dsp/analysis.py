"""Compute the combined frequency response of a configuration, per channel."""

from __future__ import annotations

import numpy as np

from ..config.model import (
    ChannelLine,
    DelayLine,
    FilterLine,
    GraphicEqLine,
    PreampLine,
)
from .biquad import coefficients_for

DEFAULT_CHANNELS = ["L", "R"]

#: Channel identifiers Equalizer APO understands, in WAVEFORMATEXTENSIBLE order.
CHANNEL_NAMES = ["L", "R", "C", "LFE", "RL", "RR", "SL", "SR"]


def log_frequencies(f_min: float = 20.0, f_max: float = 20000.0, count: int = 1024):
    return np.logspace(np.log10(f_min), np.log10(f_max), count)


def _section_response(b, a, freqs: np.ndarray, fs: float) -> np.ndarray:
    z = np.exp(-2j * np.pi * freqs / fs)
    num = np.zeros_like(z)
    den = np.zeros_like(z)
    for i, coeff in enumerate(b):
        num += coeff * z**i
    for i, coeff in enumerate(a):
        den += coeff * z**i
    return np.divide(num, den, out=np.zeros_like(num), where=den != 0)


def _graphic_eq_response(line: GraphicEqLine, freqs: np.ndarray) -> np.ndarray:
    points = sorted(line.points)
    if not points:
        return np.ones_like(freqs, dtype=complex)
    xs = np.log10([max(f, 1e-6) for f, _ in points])
    ys = np.array([g for _, g in points], dtype=float)
    gains_db = np.interp(np.log10(freqs), xs, ys, left=ys[0], right=ys[-1])
    # Equalizer APO realises this as a linear-phase filter, so magnitude only.
    return (10.0 ** (gains_db / 20.0)).astype(complex)


def _parse_channels(text: str, available: list[str]) -> list[str]:
    text = text.strip().lower()
    if not text or text == "all":
        return list(available)
    selected: list[str] = []
    for token in text.replace(",", " ").split():
        if token.isdigit():
            index = int(token) - 1
            if 0 <= index < len(available):
                selected.append(available[index])
        else:
            for name in available:
                if name.lower() == token:
                    selected.append(name)
    return selected or list(available)


def compute_response(
    lines,
    freqs: np.ndarray,
    fs: float = 48000.0,
    channels: list[str] | None = None,
    stop_index: int | None = None,
) -> dict[str, np.ndarray]:
    """Return channel name -> complex frequency response of the whole chain."""
    channels = list(channels or DEFAULT_CHANNELS)
    result = {name: np.ones_like(freqs, dtype=complex) for name in channels}
    active = list(channels)

    for index, line in enumerate(lines):
        if stop_index is not None and index > stop_index:
            break
        if not line.enabled:
            continue

        if isinstance(line, ChannelLine):
            active = _parse_channels(line.channels, channels)
            continue

        section: np.ndarray | None = None

        if isinstance(line, PreampLine):
            section = np.full_like(freqs, 10.0 ** (line.gain / 20.0), dtype=complex)
        elif isinstance(line, FilterLine):
            coeffs = coefficients_for(line, fs)
            if coeffs is not None:
                section = _section_response(coeffs[0], coeffs[1], freqs, fs)
        elif isinstance(line, GraphicEqLine):
            section = _graphic_eq_response(line, freqs)
        elif isinstance(line, DelayLine):
            seconds = (
                line.value / 1000.0 if line.unit == "ms" else line.value / max(fs, 1.0)
            )
            section = np.exp(-2j * np.pi * freqs * seconds)

        if section is None:
            continue
        for name in active:
            result[name] = result[name] * section

    return result


def magnitude_db(response: np.ndarray) -> np.ndarray:
    return 20.0 * np.log10(np.maximum(np.abs(response), 1e-12))


def phase_degrees(response: np.ndarray) -> np.ndarray:
    return np.degrees(np.unwrap(np.angle(response)))


def group_delay_ms(response: np.ndarray, freqs: np.ndarray) -> np.ndarray:
    """Negative derivative of phase with respect to angular frequency."""
    phase = np.unwrap(np.angle(response))
    omega = 2.0 * np.pi * freqs
    delay = -np.gradient(phase, omega)
    return delay * 1000.0
