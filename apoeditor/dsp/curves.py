"""Measured or target curves loaded from text, for graph overlays.

Accepts the two-column exports of REW, AutoEQ (frequency,raw,...), Squiglink
and most measurement tools: one point per line, separated by comma, semicolon,
tab or spaces, with any header lines skipped.
"""

from __future__ import annotations

import re

from .analysis import _interpolate_db

_NUMBER = r"[-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?"
_ROW = re.compile(rf"^\s*({_NUMBER})\s*[,;\t ]\s*({_NUMBER})")


def parse_curve(text: str) -> list[tuple[float, float]]:
    """(frequency, dB) points, sorted, positive frequencies only."""
    points = []
    for raw in text.splitlines():
        match = _ROW.match(raw)
        if not match:
            continue
        freq, value = float(match.group(1)), float(match.group(2))
        if freq > 0:
            points.append((freq, value))
    points.sort()
    return points


def sample(points: list[tuple[float, float]], freqs) -> list[float]:
    """The curve's values at `freqs`, interpolated on a log axis."""
    if not points:
        return [0.0] * len(freqs)
    return _interpolate_db(points, freqs)


def align(values: list[float], freqs, reference: list[float], at_hz: float = 1000.0) -> list[float]:
    """Shift `values` so they meet `reference` at `at_hz`.

    Measurements are absolute SPL (~80 dB) while the EQ curve is relative,
    so overlays are lined up at 1 kHz to be comparable by shape.
    """
    if not values or not reference:
        return values
    nearest = min(range(len(freqs)), key=lambda i: abs(freqs[i] - at_hz))
    offset = reference[nearest] - values[nearest]
    return [v + offset for v in values]
