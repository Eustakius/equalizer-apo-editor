"""Editor lines -> text other tools read."""

from __future__ import annotations

import copy
import os

from ..config.model import FilterLine, IncludeLine, PreampLine, fmt_num
from ..config.parser import parse_config, serialize_config
from ..dsp import analysis

#: 127 points, 20 Hz to ~20 kHz, about 1/18 octave apart: the density
#: AutoEQ uses for its Wavelet GraphicEQ exports.
WAVELET_POINTS = 127


def wavelet_frequencies() -> list[int]:
    ratio = (19871.0 / 20.0) ** (1.0 / (WAVELET_POINTS - 1))
    out: list[int] = []
    for i in range(WAVELET_POINTS):
        freq = int(round(20.0 * ratio ** i))
        if not out or freq > out[-1]:
            out.append(freq)
    return out


def flatten(lines, base_dir: str | None = None, _seen: frozenset = frozenset()) -> list:
    """Inline every enabled Include so the export stands alone. Loops are cut."""
    out = []
    for line in lines:
        if not (isinstance(line, IncludeLine) and line.enabled):
            out.append(line)
            continue
        path = line.path.strip().strip('"')
        if base_dir and not os.path.isabs(path):
            path = os.path.join(base_dir, path)
        key = os.path.normcase(os.path.abspath(path))
        if key in _seen:
            continue
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                included = parse_config(handle.read())
        except OSError:
            out.append(line)
            continue
        out.extend(flatten(included, os.path.dirname(path), _seen | {key}))
    return out


def export_apo(lines, base_dir: str | None = None, fs: float = 48000.0) -> str:
    return serialize_config(flatten(lines, base_dir))


def export_parametric(lines, base_dir: str | None = None, fs: float = 48000.0) -> str:
    """Preamp plus enabled filters, in AutoEQ's ParametricEQ.txt form.

    Anything that is not a plain filter (GraphicEQ, Copy, conditionals...)
    cannot be expressed there, so the preamp is recomputed for just the
    filters that are written.
    """
    filters = [
        line for line in flatten(lines, base_dir)
        if isinstance(line, FilterLine) and line.enabled and line.filter_type != "None"
    ]
    preamp, _peak = analysis.auto_preamp(filters, fs=fs)
    out = [f"Preamp: {fmt_num(round(preamp, 1))} dB"]
    for number, line in enumerate(filters, 1):
        clone = copy.copy(line)
        clone.index = number
        out.append(clone.to_text())
    return "\n".join(out) + "\n"


def export_wavelet(lines, base_dir: str | None = None, fs: float = 48000.0) -> str:
    """The chain's magnitude sampled as one `GraphicEQ:` line (left channel).

    Normalised so the loudest point is 0 dB: Wavelet applies no preamp of
    its own, and a positive peak would clip.
    """
    freqs = [float(f) for f in wavelet_frequencies()]
    response = analysis.compute_response(
        [line for line in lines if not isinstance(line, PreampLine)],
        freqs, fs=fs, base_dir=base_dir, compute_ir=True,
    )["L"]
    gains = analysis.magnitude_db(response)
    peak = max(gains)
    if peak > 0:
        gains = [g - peak for g in gains]
    body = "; ".join(f"{int(f)} {round(g, 1):g}" for f, g in zip(freqs, gains))
    return f"GraphicEQ: {body}\n"
