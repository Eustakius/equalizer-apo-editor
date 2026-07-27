"""Compute the combined frequency response of a configuration, per channel.

Deliberately pure Python: the whole calculation is a few thousand complex
multiplications, which is far cheaper than carrying a numerical library into
the packaged build. Curves are plain lists of floats.
"""

from __future__ import annotations

import cmath
import math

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


def log_frequencies(
    f_min: float = 20.0, f_max: float = 20000.0, count: int = 1024
) -> list[float]:
    """Frequencies spaced evenly on a log axis, as the ear and the plot want."""
    if count < 2:
        return [f_min]
    start, stop = math.log10(f_min), math.log10(f_max)
    step = (stop - start) / (count - 1)
    return [10.0 ** (start + i * step) for i in range(count)]


def _section_response(b, a, freqs, fs: float) -> list[complex]:
    """Evaluate a filter section on the unit circle at each frequency."""
    out = []
    for freq in freqs:
        z = cmath.exp(-2j * math.pi * freq / fs)
        num = den = 0j
        power = 1 + 0j
        for coeff in b:
            num += coeff * power
            power *= z
        power = 1 + 0j
        for coeff in a:
            den += coeff * power
            power *= z
        out.append(num / den if den != 0 else 0j)
    return out


def _interpolate_db(points, freqs) -> list[float]:
    """Interpolate gains between GraphicEQ points on a log frequency axis."""
    xs = [math.log10(max(f, 1e-6)) for f, _ in points]
    ys = [g for _, g in points]
    result = []
    for freq in freqs:
        x = math.log10(max(freq, 1e-6))
        if x <= xs[0]:
            result.append(ys[0])
            continue
        if x >= xs[-1]:
            result.append(ys[-1])
            continue
        # Points are sorted, so walk to the bracketing pair.
        index = 0
        while index < len(xs) - 2 and xs[index + 1] < x:
            index += 1
        x0, x1 = xs[index], xs[index + 1]
        y0, y1 = ys[index], ys[index + 1]
        span = x1 - x0
        result.append(y0 if span == 0 else y0 + (y1 - y0) * (x - x0) / span)
    return result


def _graphic_eq_response(line: GraphicEqLine, freqs) -> list[complex]:
    points = sorted(line.points)
    if not points:
        return [1 + 0j] * len(freqs)
    # Equalizer APO realises this as a linear-phase filter, so magnitude only.
    return [complex(10.0 ** (db / 20.0), 0.0) for db in _interpolate_db(points, freqs)]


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
    freqs,
    fs: float = 48000.0,
    channels: list[str] | None = None,
    stop_index: int | None = None,
) -> dict[str, list[complex]]:
    """Return channel name -> complex frequency response of the whole chain."""
    channels = list(channels or DEFAULT_CHANNELS)
    result = {name: [1 + 0j] * len(freqs) for name in channels}
    active = list(channels)

    for index, line in enumerate(lines):
        if stop_index is not None and index > stop_index:
            break
        if not line.enabled:
            continue

        if isinstance(line, ChannelLine):
            active = _parse_channels(line.channels, channels)
            continue

        section: list[complex] | None = None

        if isinstance(line, PreampLine):
            gain = 10.0 ** (line.gain / 20.0)
            section = [complex(gain, 0.0)] * len(freqs)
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
            section = [
                cmath.exp(-2j * math.pi * freq * seconds) for freq in freqs
            ]

        if section is None:
            continue
        for name in active:
            channel = result[name]
            result[name] = [channel[i] * section[i] for i in range(len(freqs))]

    return result


def magnitude_db(response) -> list[float]:
    return [20.0 * math.log10(max(abs(h), 1e-12)) for h in response]


def _unwrap(phases: list[float]) -> list[float]:
    """Remove 2*pi jumps so the phase curve is continuous."""
    if not phases:
        return []
    out = [phases[0]]
    offset = 0.0
    for i in range(1, len(phases)):
        delta = phases[i] - phases[i - 1]
        if delta > math.pi:
            offset -= 2.0 * math.pi
        elif delta < -math.pi:
            offset += 2.0 * math.pi
        out.append(phases[i] + offset)
    return out


def phase_degrees(response) -> list[float]:
    return [math.degrees(p) for p in _unwrap([cmath.phase(h) for h in response])]


def group_delay_ms(response, freqs) -> list[float]:
    """Negative derivative of phase with respect to angular frequency."""
    phase = _unwrap([cmath.phase(h) for h in response])
    omega = [2.0 * math.pi * f for f in freqs]
    count = len(phase)
    if count < 2:
        return [0.0] * count

    delay = []
    for i in range(count):
        if i == 0:
            span = omega[1] - omega[0]
            slope = (phase[1] - phase[0]) / span if span else 0.0
        elif i == count - 1:
            span = omega[-1] - omega[-2]
            slope = (phase[-1] - phase[-2]) / span if span else 0.0
        else:
            # Central difference, correct for the uneven log spacing.
            span = omega[i + 1] - omega[i - 1]
            slope = (phase[i + 1] - phase[i - 1]) / span if span else 0.0
        delay.append(-slope * 1000.0)
    return delay
