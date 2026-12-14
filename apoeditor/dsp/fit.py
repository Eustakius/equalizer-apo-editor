"""Fit peaking filters that move a measurement towards a target, within limits.

The same controls squig.link's AutoEQ offers: a frequency range the filters
may sit in (and the error is judged over), a gain range, a Q range and a
filter count. Pure Python, using the editor's own biquad maths, so the
proposed filters behave exactly as Equalizer APO runs them and the lean
build needs no numerical library.

Greedy with refinement: each round places a filter at the largest remaining
error inside the range, sized to that error and its width, then nudges every
filter's frequency, gain and Q to lower the RMS error. Each filter's response
is cached by its parameters, so a nudge recomputes one filter, not the chain.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from ..config.model import FilterLine
from . import analysis


@dataclass
class FitLimits:
    f_low: float = 20.0
    f_high: float = 16000.0
    gain_min: float = -12.0
    gain_max: float = 12.0
    q_min: float = 0.5
    q_max: float = 2.0
    filters: int = 10
    #: Fractional-octave smoothing of the error before fitting (0 = none).
    smoothing: float = 6.0

#: Boosts fill this share of a dip. Narrow measured dips are often coupler
#: resonances rather than audible holes, and filling them fully costs headroom.
BOOST_SHARE = 0.8
#: A new filter may not sit closer than this (octaves) to one already placed.
MIN_SPACING = 1.0 / 6.0


def smooth(values, grid, fraction: float) -> list[float]:
    """Mean over a 1/`fraction`-octave window around each point."""
    if fraction <= 0:
        return list(values)
    half = 1.0 / (2.0 * fraction)
    logs = [math.log2(f) for f in grid]
    out = []
    lo = 0
    hi = 0
    total = 0.0
    for i, centre in enumerate(logs):
        while hi < len(logs) and logs[hi] <= centre + half:
            total += values[hi]
            hi += 1
        while logs[lo] < centre - half:
            total -= values[lo]
            lo += 1
        out.append(total / (hi - lo))
    return out


def resample(freqs, values, grid) -> list[float]:
    """Values on another frequency grid, interpolated on a log axis."""
    return analysis._interpolate_db(sorted(zip(freqs, values)), grid)


def normalise(error, grid, low: float = 200.0, high: float = 2000.0) -> list[float]:
    """Shift so the error averages zero across the midrange.

    Measurements and targets sit at arbitrary absolute levels; only the
    shape matters, and the midrange is where they are most comparable.
    """
    band = [e for f, e in zip(grid, error) if low <= f <= high] or error
    offset = sum(band) / len(band)
    return [e - offset for e in error]


class _Responses:
    """dB response per filter, memoised by its parameters."""

    def __init__(self, grid, fs) -> None:
        self.grid = grid
        self.fs = fs
        self.memo: dict = {}

    def db(self, line: FilterLine) -> list[float]:
        key = (line.filter_type, line.fc, line.gain, line.q)
        hit = self.memo.get(key)
        if hit is None:
            hit = analysis.magnitude_db(analysis.line_response(line, self.grid, self.fs))
            if len(self.memo) > 4000:
                self.memo.clear()
            self.memo[key] = hit
        return hit


def fit(
    freqs,
    measured_db,
    target_db,
    limits: FitLimits | None = None,
    fs: float = 48000.0,
    points: int = 240,
    progress=None,
) -> tuple[list[FilterLine], list[float], list[float]]:
    """(filters, grid, remaining error on the grid) for measured -> target.

    `progress(done, total)` is called after each filter is placed.
    """
    limits = limits or FitLimits()
    grid = analysis.log_frequencies(20.0, 20000.0, points)
    measured = resample(freqs, measured_db, grid)
    target = resample(freqs, target_db, grid)
    error = smooth(normalise([t - m for t, m in zip(target, measured)], grid), grid, limits.smoothing)
    inside = [limits.f_low <= f <= limits.f_high for f in grid]
    in_band = [i for i, flag in enumerate(inside) if flag]
    if not in_band:
        return [], grid, error
    log_f = [math.log2(f) for f in grid]
    cache = _Responses(grid, fs)
    filters: list[FilterLine] = []

    def total_eq() -> list[float]:
        out = [0.0] * len(grid)
        for line in filters:
            for i, v in enumerate(cache.db(line)):
                out[i] += v
        return out

    def rms() -> float:
        """Error inside the range; outside it the EQ should stay flat (half
        weight), so a wide filter cannot leak past the limit for free; and the
        summed EQ must stay within the gain range, not just each filter."""
        eq = total_eq()
        total = 0.0
        for i in range(len(grid)):
            if inside[i]:
                total += (error[i] - eq[i]) ** 2
            else:
                total += 0.5 * eq[i] ** 2
            if eq[i] > limits.gain_max:
                total += (3.0 * (eq[i] - limits.gain_max)) ** 2
            elif eq[i] < limits.gain_min:
                total += (3.0 * (limits.gain_min - eq[i])) ** 2
        return math.sqrt(total / len(grid))

    for count in range(limits.filters):
        eq = total_eq()
        remaining = [error[i] - eq[i] if inside[i] else 0.0 for i in range(len(grid))]
        taken = [math.log2(line.fc) for line in filters]
        free = [i for i in in_band if all(abs(log_f[i] - t) >= MIN_SPACING for t in taken)]
        if not free:
            break
        index = max(free, key=lambda i: abs(remaining[i]))
        peak = remaining[index]
        if abs(peak) < 0.3:
            break
        if peak > 0:
            peak *= BOOST_SHARE
        # Width: where the error keeps more than half its size, on the same side.
        lo = hi = index
        while lo - 1 in in_band and abs(remaining[lo - 1]) > abs(peak) / 2 and remaining[lo - 1] * peak > 0:
            lo -= 1
        while hi + 1 in in_band and abs(remaining[hi + 1]) > abs(peak) / 2 and remaining[hi + 1] * peak > 0:
            hi += 1
        octaves = max(log_f[hi] - log_f[lo], 0.1)
        q = math.sqrt(2 ** octaves) / (2 ** octaves - 1)
        filters.append(FilterLine(
            count + 1, "PK", _round_fc(grid[index]),
            round(_clamp(peak, limits.gain_min, limits.gain_max), 1),
            round(_clamp(q, limits.q_min, limits.q_max), 2),
        ))
        _refine(filters, rms, limits)
        if progress is not None:
            progress(count + 1, limits.filters)

    eq = total_eq()
    return filters, grid, [error[i] - eq[i] for i in range(len(grid))]


def _refine(filters, rms, limits: FitLimits, rounds: int = 2) -> None:
    """Coordinate descent on every filter's Fc, gain and Q, within the limits."""
    best = rms()
    for _ in range(rounds):
        improved = False
        for line in filters:
            for name, steps in (("fc", (0.93, 1.07)), ("gain", (-0.5, 0.5)), ("q", (0.85, 1.18))):
                for step in steps:
                    old = getattr(line, name)
                    if name == "gain":
                        new = round(_clamp(old + step, limits.gain_min, limits.gain_max), 1)
                    elif name == "q":
                        new = round(_clamp(old * step, limits.q_min, limits.q_max), 2)
                    else:
                        new = _round_fc(_clamp(old * step, limits.f_low, limits.f_high))
                    if new == old:
                        continue
                    setattr(line, name, new)
                    candidate = rms()
                    if candidate < best - 1e-4:
                        best = candidate
                        improved = True
                    else:
                        setattr(line, name, old)
        if not improved:
            break


def _clamp(value: float, low: float, high: float) -> float:
    return max(low, min(high, value))


def _round_fc(fc: float) -> float:
    return float(round(fc)) if fc >= 100 else round(fc, 1)


def preset_text(title: str, filters: list[FilterLine], limits: FitLimits, source: str) -> str:
    """An Equalizer APO preset for the fitted filters, with a safe preamp."""
    preamp, peak = analysis.auto_preamp(filters)
    lines = [
        f"# {title}",
        f"# AutoEQ fit from {source}",
        f"# Range {limits.f_low:g}-{limits.f_high:g} Hz, gain {limits.gain_min:g}..{limits.gain_max:g} dB, "
        f"Q {limits.q_min:g}-{limits.q_max:g}, {len(filters)} filters",
        "",
        f"Preamp: {preamp:.1f} dB",
    ]
    for number, line in enumerate(filters, 1):
        line.index = number
        lines.append(line.to_text())
    return "\n".join(lines) + "\n"
