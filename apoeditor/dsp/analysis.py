"""Compute the combined frequency response of a configuration, per channel.

Deliberately pure Python: the whole calculation is a few thousand complex
multiplications, which is far cheaper than carrying a numerical library into
the packaged build. Curves are plain lists of floats.

Beyond the filters themselves the chain models `Copy` (as a channel mix,
assuming the same test signal on every input, creating channels it is the
first to name), `Include` (inline, relative to
the including file), `If`/`ElseIf`/`Else`/`EndIf` (with the variables the
analysis knows) and `Convolution` (once its IR has been transformed, see
`convolution`). Anything the calculation had to approximate is reported
through the optional `notes` list.
"""

from __future__ import annotations

import ast
import cmath
import math
import os
import re

from ..config.model import (
    ChannelLine,
    ConvolutionLine,
    CopyLine,
    DelayLine,
    DeviceLine,
    ElseIfLine,
    ElseLine,
    EndIfLine,
    FilterLine,
    GraphicEqLine,
    IfLine,
    IncludeLine,
    PreampLine,
    StageLine,
)
from . import convolution
from .biquad import coefficients_for

DEFAULT_CHANNELS = ["L", "R"]

#: Channel identifiers Equalizer APO understands, in WAVEFORMATEXTENSIBLE order.
CHANNEL_NAMES = ["L", "R", "C", "LFE", "RL", "RR", "SL", "SR"]

#: How deep Include may nest before it is treated as a loop.
MAX_INCLUDE_DEPTH = 16

# Note kinds reported through compute_response(notes=...).
NOTE_PENDING_IR = "pending-convolution"
NOTE_MISSING_FILE = "missing-file"
NOTE_BAD_FILE = "unreadable-file"
NOTE_INCLUDE_LOOP = "include-loop"
NOTE_UNDETERMINED_IF = "undetermined-if"

#: Section responses keyed by line parameters, so dragging one filter only
#: recomputes that filter. Bounded; cleared wholesale when full.
_section_cache: dict = {}
_SECTION_CACHE_LIMIT = 1024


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
    """The channels a `Channel` line selects, in the device's order.

    Unknown names are skipped, and a line with nothing else selects nothing,
    as in Equalizer APO: the lines after it then change nothing.
    """
    tokens = text.replace(",", " ").split()
    if any(token.lower() == "all" for token in tokens):
        return list(available)
    selected = {_channel_name(token, available) for token in tokens}
    return [name for name in available if name in selected]


# ---------------------------------------------------------------------------
# Single-line sections
# ---------------------------------------------------------------------------
def _cache_key(line, freqs, fs: float):
    if isinstance(line, FilterLine):
        # The filter number is left out so renumbering keeps the cache warm.
        params = (
            line.filter_type, line.fc, line.gain, line.q,
            line.bw_oct, line.order, tuple(line.coeffs),
        )
    else:
        params = line.body()
    return line.key, params, fs, len(freqs), freqs[0], freqs[-1]


def line_response(line, freqs, fs: float = 48000.0) -> list[complex] | None:
    """Complex response of one processing line on its own, or None.

    Covers the lines that act identically on every selected channel:
    Preamp, Filter, GraphicEQ and Delay. Results are cached by parameters.
    """
    if not isinstance(line, (PreampLine, FilterLine, GraphicEqLine, DelayLine)):
        return None
    key = _cache_key(line, freqs, fs)
    hit = _section_cache.get(key)
    if hit is not None:
        return hit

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
        seconds = line.value / 1000.0 if line.unit == "ms" else line.value / max(fs, 1.0)
        section = [cmath.exp(-2j * math.pi * freq * seconds) for freq in freqs]

    if section is not None:
        if len(_section_cache) >= _SECTION_CACHE_LIMIT:
            _section_cache.clear()
        _section_cache[key] = section
    return section


# ---------------------------------------------------------------------------
# Copy
# ---------------------------------------------------------------------------
_ASSIGNMENT = re.compile(r"(\w+)\s*=\s*(.+?)(?=\s+\w+\s*=|$)")
_TERM = re.compile(
    r"^(?:(?P<factor>[-+]?(?:\d+\.?\d*|\.\d+)(?:e[-+]?\d+)?)\s*(?P<db>dB)?\s*\*\s*)?"
    r"(?P<source>[A-Za-z]\w*|\d+)$",
    re.IGNORECASE,
)


def _channel_name(token: str, available: list[str]) -> str | None:
    if token.isdigit():
        index = int(token) - 1
        return available[index] if 0 <= index < len(available) else None
    for name in available:
        if name.lower() == token.lower():
            return name
    return None


def parse_copy(expression: str, available: list[str]) -> list[tuple[str, list[tuple[float, str]]]]:
    """`L=1.075*L+-0.075*R R=R` -> [(dest, [(factor, source), ...]), ...].

    A dB factor is a gain (`-6dB*C` is half of C). Constant terms, which only
    add a DC offset, are dropped. An unknown source is skipped; an unknown
    destination is a channel this line creates.
    """
    assignments = []
    for dest_token, rhs in _ASSIGNMENT.findall(expression.strip()):
        dest = _channel_name(dest_token, available)
        if dest is None:
            if dest_token[0].isdigit():
                continue
            dest = dest_token
        terms: list[tuple[float, str]] = []
        for part in rhs.replace(" ", "").split("+"):
            if not part:
                continue
            match = _TERM.match(part)
            if not match:
                continue
            source = _channel_name(match.group("source"), available)
            if source is None:
                continue
            factor_text = match.group("factor")
            factor = float(factor_text) if factor_text else 1.0
            if match.group("db"):
                factor = 10.0 ** (factor / 20.0)
            terms.append((factor, source))
        assignments.append((dest, terms))
    return assignments


def _apply_copy(line: CopyLine, state: dict[str, list[complex]], channels: list[str], count: int) -> None:
    updates = {}
    for dest, terms in parse_copy(line.expression, channels):
        mixed = [0j] * count
        for factor, source in terms:
            mixed = [m + factor * v for m, v in zip(mixed, state[source])]
        updates[dest] = mixed
    # Every right-hand side reads the state from before this line.
    state.update(updates)
    channels += [name for name in updates if name not in channels]


# ---------------------------------------------------------------------------
# If expressions
# ---------------------------------------------------------------------------
class _Undetermined(Exception):
    pass


_ALLOWED_NODES = (
    ast.Expression, ast.BoolOp, ast.And, ast.Or, ast.UnaryOp, ast.Not,
    ast.USub, ast.UAdd, ast.Compare, ast.Eq, ast.NotEq, ast.Lt, ast.LtE,
    ast.Gt, ast.GtE, ast.Constant, ast.Name, ast.Load, ast.BinOp, ast.Add,
    ast.Sub, ast.Mult, ast.Div, ast.Mod,
)


def evaluate_condition(expression: str, variables: dict) -> bool | None:
    """Evaluate an `If:` expression, or None when it depends on the unknown.

    Only a safe arithmetic/comparison subset is evaluated; function calls
    and variables the analysis does not know make the result undetermined.
    """
    text = expression.strip()
    if not text:
        return None
    text = text.replace("&&", " and ").replace("||", " or ")
    text = re.sub(r"!(?!=)", " not ", text)
    text = re.sub(r"\btrue\b", "True", text, flags=re.IGNORECASE)
    text = re.sub(r"\bfalse\b", "False", text, flags=re.IGNORECASE)
    try:
        tree = ast.parse(text, mode="eval")
    except SyntaxError:
        return None
    for node in ast.walk(tree):
        if not isinstance(node, _ALLOWED_NODES):
            return None
    try:
        return bool(_eval_node(tree.body, variables))
    except (_Undetermined, ZeroDivisionError, TypeError):
        return None


def _eval_node(node, variables):
    if isinstance(node, ast.Constant):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in ("True", "False"):
            return node.id == "True"
        if node.id not in variables:
            raise _Undetermined(node.id)
        return variables[node.id]
    if isinstance(node, ast.BoolOp):
        values = [_eval_node(v, variables) for v in node.values]
        return all(values) if isinstance(node.op, ast.And) else any(values)
    if isinstance(node, ast.UnaryOp):
        value = _eval_node(node.operand, variables)
        if isinstance(node.op, ast.Not):
            return not value
        return -value if isinstance(node.op, ast.USub) else +value
    if isinstance(node, ast.BinOp):
        left, right = _eval_node(node.left, variables), _eval_node(node.right, variables)
        op = node.op
        if isinstance(op, ast.Add):
            return left + right
        if isinstance(op, ast.Sub):
            return left - right
        if isinstance(op, ast.Mult):
            return left * right
        if isinstance(op, ast.Div):
            return left / right
        return left % right
    if isinstance(node, ast.Compare):
        left = _eval_node(node.left, variables)
        for op, comparator in zip(node.ops, node.comparators):
            right = _eval_node(comparator, variables)
            ok = {
                ast.Eq: left == right, ast.NotEq: left != right,
                ast.Lt: left < right, ast.LtE: left <= right,
                ast.Gt: left > right, ast.GtE: left >= right,
            }[type(op)]
            if not ok:
                return False
            left = right
        return True
    raise _Undetermined(type(node).__name__)


class _Branch:
    """One open If block: whether its current arm runs, and whether one did."""

    def __init__(self, taking: bool) -> None:
        self.taking = taking
        self.done = taking


# ---------------------------------------------------------------------------
# The whole chain
# ---------------------------------------------------------------------------
def _resolve(path: str, base_dir: str | None) -> str:
    path = path.strip().strip('"')
    if os.path.isabs(path) or not base_dir:
        return path
    return os.path.join(base_dir, path)


class _Context:
    def __init__(self, freqs, fs, channels, notes, compute_ir) -> None:
        self.freqs = freqs
        self.fs = fs
        #: The device's channels, then those that Copy lines have created.
        self.channels = channels
        self.notes = notes
        self.compute_ir = compute_ir
        self.variables = {"sampleRate": fs, "channelCount": len(channels)}
        self.including: list[str] = []

    def note(self, kind: str, detail: str) -> None:
        if self.notes is not None and (kind, detail) not in self.notes:
            self.notes.append((kind, detail))


def _condition(ctx: _Context, line) -> bool:
    value = evaluate_condition(line.expression, ctx.variables)
    if value is None:
        ctx.note(NOTE_UNDETERMINED_IF, line.expression)
        return True
    return value


def _apply_lines(lines, state, active, ctx: _Context, base_dir, stop_index=None) -> None:
    """Run `lines` over `state` in place, starting with `active` selected."""
    count = len(ctx.freqs)
    branches: list[_Branch] = []

    for index, line in enumerate(lines):
        if stop_index is not None and index > stop_index:
            break
        if not line.enabled:
            continue

        # Conditionals are evaluated even inside skipped arms, to keep nesting.
        if isinstance(line, ElseIfLine):
            if branches:
                top = branches[-1]
                top.taking = (not top.done) and _condition(ctx, line)
                top.done = top.done or top.taking
            continue
        if isinstance(line, IfLine):
            outer = all(b.taking for b in branches)
            branches.append(_Branch(outer and _condition(ctx, line)))
            if not outer:
                branches[-1].done = True
            continue
        if isinstance(line, ElseLine):
            if branches:
                top = branches[-1]
                top.taking = not top.done
                top.done = True
            continue
        if isinstance(line, EndIfLine):
            if branches:
                branches.pop()
            continue
        if not all(b.taking for b in branches):
            continue

        if isinstance(line, ChannelLine):
            active = _parse_channels(line.channels, ctx.channels)
            continue
        if isinstance(line, CopyLine):
            _apply_copy(line, state, ctx.channels, count)
            continue
        if isinstance(line, IncludeLine):
            # A Channel line in there does not reach beyond its own file.
            _apply_include(line, state, active, ctx, base_dir)
            continue
        if isinstance(line, ConvolutionLine):
            _apply_convolution(line, state, active, ctx, base_dir)
            continue

        section = line_response(line, ctx.freqs, ctx.fs)
        if section is None:
            continue
        for name in active:
            channel = state[name]
            state[name] = [channel[i] * section[i] for i in range(count)]


def _apply_include(line: IncludeLine, state, active, ctx: _Context, base_dir) -> None:
    from ..config.parser import parse_config

    path = _resolve(line.path, base_dir)
    key = os.path.normcase(os.path.abspath(path))
    if key in ctx.including or len(ctx.including) >= MAX_INCLUDE_DEPTH:
        ctx.note(NOTE_INCLUDE_LOOP, line.path)
        return
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            text = handle.read()
    except OSError:
        ctx.note(NOTE_MISSING_FILE, line.path)
        return
    ctx.including.append(key)
    try:
        _apply_lines(parse_config(text), state, active, ctx, os.path.dirname(path))
    finally:
        ctx.including.pop()


def _apply_convolution(line: ConvolutionLine, state, active, ctx: _Context, base_dir):
    path = _resolve(line.path, base_dir)
    if not os.path.isfile(path):
        ctx.note(NOTE_MISSING_FILE, line.path)
        return
    spectra = convolution.cached(path)
    if spectra is None and ctx.compute_ir:
        try:
            spectra = convolution.load(path)
        except (OSError, ValueError):
            ctx.note(NOTE_BAD_FILE, line.path)
            return
    if spectra is None:
        ctx.note(NOTE_PENDING_IR, path)
        return
    count = len(ctx.freqs)
    # The first selected channel gets the file's first channel, and so on.
    for position, name in enumerate(active):
        section = spectra.response(position, ctx.freqs)
        channel = state[name]
        state[name] = [channel[i] * section[i] for i in range(count)]


def compute_response(
    lines,
    freqs,
    fs: float = 48000.0,
    channels: list[str] | None = None,
    stop_index: int | None = None,
    base_dir: str | None = None,
    notes: list | None = None,
    compute_ir: bool = False,
) -> dict[str, list[complex]]:
    """Return channel name -> complex frequency response of the whole chain.

    `base_dir` resolves relative Include/Convolution paths. Convolution IRs
    that have not been transformed yet are skipped (and noted) unless
    `compute_ir` is set, which transforms them synchronously.
    """
    channels = list(channels or DEFAULT_CHANNELS)
    state = {name: [1 + 0j] * len(freqs) for name in channels}
    ctx = _Context(freqs, fs, list(channels), notes, compute_ir)
    _apply_lines(lines, state, list(channels), ctx, base_dir, stop_index)
    # Channels that Copy created are heard only where they are mixed back.
    return {name: state[name] for name in channels}


def magnitude_db(response) -> list[float]:
    return [20.0 * math.log10(max(abs(h), 1e-12)) for h in response]


def peak_gain_db(responses: dict[str, list[complex]]) -> float:
    """Highest gain across all channels and frequencies."""
    peak = -240.0
    for response in responses.values():
        if response:
            peak = max(peak, max(magnitude_db(response)))
    return peak


def main_preamp(lines) -> int | None:
    """Row of the Preamp that sets the level of everything, if there is one.

    That is the first one, unless a line before it splits the signal up. A
    later one belongs to its own channel or device, such as the -15 dB that
    keeps an echo quiet, and is part of the sound.
    """
    splits = (ChannelLine, CopyLine, DeviceLine, StageLine, IfLine, IncludeLine)
    for row, line in enumerate(lines):
        if not line.enabled:
            continue
        if isinstance(line, PreampLine):
            return row
        if isinstance(line, splits):
            return None
    return None


def without_main_preamp(lines) -> list:
    row = main_preamp(lines)
    return [line for index, line in enumerate(lines) if index != row]


def auto_preamp(
    lines,
    fs: float = 48000.0,
    channels: list[str] | None = None,
    base_dir: str | None = None,
    headroom: float = 0.3,
) -> tuple[float, float]:
    """(preamp that keeps the chain at or below 0 dB, peak without it).

    The main Preamp is ignored, so the result replaces it; every other one
    stays as it is. The chain is sampled densely from 10 Hz to 22 kHz to
    catch narrow peaks.
    """
    freqs = log_frequencies(10.0, 22000.0, 4096)
    responses = compute_response(
        without_main_preamp(lines), freqs, fs=fs, channels=channels, base_dir=base_dir, compute_ir=True
    )
    peak = peak_gain_db(responses)
    return -(max(peak, 0.0) + headroom), peak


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
