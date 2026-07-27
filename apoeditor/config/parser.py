"""Parse Equalizer APO configuration text into the line model, and back again.

The parser is deliberately forgiving: anything it cannot interpret becomes an
UnknownLine holding the original text, so opening and saving a file never
destroys content it did not understand.
"""

from __future__ import annotations

import re

from .model import (
    BlankLine,
    ChannelLine,
    CommentLine,
    ConfigLine,
    ConvolutionLine,
    CopyLine,
    DelayLine,
    DeviceLine,
    ElseIfLine,
    ElseLine,
    EndIfLine,
    EvalLine,
    FILTER_TYPES,
    FilterLine,
    GraphicEqLine,
    IfLine,
    IncludeLine,
    PreampLine,
    StageLine,
    UnknownLine,
)

_NUMBER = r"[-+]?[0-9]*[.,]?[0-9]+(?:[eE][-+]?[0-9]+)?"

# Filter type codes, longest first so "LS 6dB" wins over "LS".
_FILTER_CODES = sorted(FILTER_TYPES, key=len, reverse=True)


def parse_number(text: str, default: float = 0.0) -> float:
    """Accept both '1.5' and the comma decimal separator some tools emit."""
    try:
        return float(text.strip().replace(",", "."))
    except (ValueError, AttributeError):
        return default


def _find(pattern: str, text: str) -> str | None:
    match = re.search(pattern, text, re.IGNORECASE)
    return match.group(1) if match else None


def _parse_filter(number_text: str, rest: str) -> ConfigLine:
    match = re.match(r"\s*(ON|OFF)\b\s*(.*)$", rest, re.IGNORECASE)
    if not match:
        return UnknownLine(f"Filter {number_text}: {rest}".replace("  ", " ").strip())

    state, body = match.group(1).upper(), match.group(2).strip()
    line = FilterLine(index=int(number_text) if number_text.strip() else 1)
    line.enabled = state == "ON"

    # Custom IIR coefficients take a completely different form.
    iir = re.match(
        r"IIR\s+Order\s+(\d+)\s+Coefficients\s+(.*)$", body, re.IGNORECASE
    )
    if iir:
        line.filter_type = "IIR"
        line.order = int(iir.group(1))
        line.coeffs = [parse_number(tok) for tok in iir.group(2).split()]
        return line

    code = next(
        (
            c
            for c in _FILTER_CODES
            if re.match(re.escape(c) + r"(?![A-Za-z0-9])", body, re.IGNORECASE)
        ),
        None,
    )
    if code is None:
        return UnknownLine(f"Filter {number_text}: {state} {body}".strip())

    line.filter_type = code
    tail = body[len(code):]

    fc = _find(r"Fc\s+(" + _NUMBER + r")", tail)
    if fc is not None:
        line.fc = parse_number(fc)
    gain = _find(r"Gain\s+(" + _NUMBER + r")", tail)
    if gain is not None:
        line.gain = parse_number(gain)

    bw = _find(r"BW\s+Oct\s+(" + _NUMBER + r")", tail)
    if bw is not None:
        line.bw_oct = parse_number(bw)
    else:
        q = _find(r"\bQ\s+(" + _NUMBER + r")", tail)
        if q is not None:
            line.q = parse_number(q)

    return line


def _parse_graphic_eq(rest: str) -> ConfigLine:
    points: list[tuple[float, float]] = []
    for chunk in rest.split(";"):
        tokens = chunk.split()
        if len(tokens) >= 2:
            points.append((parse_number(tokens[0]), parse_number(tokens[1])))
    if not points:
        return UnknownLine(f"GraphicEQ: {rest}")
    return GraphicEqLine(points)


def _parse_delay(rest: str) -> ConfigLine:
    match = re.match(
        r"\s*(" + _NUMBER + r")\s*(ms|samples)?\s*$", rest, re.IGNORECASE
    )
    if not match:
        return UnknownLine(f"Delay: {rest}")
    unit = (match.group(2) or "ms").lower()
    return DelayLine(parse_number(match.group(1)), unit)


def parse_line(text: str) -> ConfigLine:
    """Turn one physical line of config text into a ConfigLine."""
    stripped = text.strip()
    if not stripped:
        return BlankLine()

    if stripped.startswith("#"):
        inner = stripped.lstrip("#").strip()
        # The editor disables non-filter directives by commenting them out, so a
        # commented line that parses as a directive is restored as a disabled one.
        if inner:
            candidate = _parse_directive(inner)
            if candidate is not None and not isinstance(candidate, UnknownLine):
                candidate.enabled = False
                return candidate
        return CommentLine(inner)

    parsed = _parse_directive(stripped)
    return parsed if parsed is not None else UnknownLine(stripped)


def _parse_directive(text: str) -> ConfigLine | None:
    filter_match = re.match(r"Filter\s*(\d*)\s*:\s*(.*)$", text, re.IGNORECASE)
    if filter_match:
        return _parse_filter(filter_match.group(1), filter_match.group(2))

    match = re.match(r"([A-Za-z]+)\s*:\s*(.*)$", text)
    if not match:
        return None

    keyword, rest = match.group(1).lower(), match.group(2).strip()

    if keyword == "preamp":
        gain = _find(r"(" + _NUMBER + r")", rest)
        return PreampLine(parse_number(gain) if gain else 0.0)
    if keyword == "graphiceq":
        return _parse_graphic_eq(rest)
    if keyword == "convolution":
        return ConvolutionLine(rest)
    if keyword == "copy":
        return CopyLine(rest)
    if keyword == "delay":
        return _parse_delay(rest)
    if keyword == "device":
        return DeviceLine(rest)
    if keyword == "channel":
        return ChannelLine(rest)
    if keyword == "include":
        return IncludeLine(rest)
    if keyword == "stage":
        return StageLine(rest)
    if keyword == "if":
        return IfLine(rest)
    if keyword == "elseif":
        return ElseIfLine(rest)
    if keyword == "else":
        return ElseLine()
    if keyword == "endif":
        return EndIfLine()
    if keyword == "eval":
        return EvalLine(rest)
    return None


def parse_config(text: str) -> list[ConfigLine]:
    lines = [parse_line(raw) for raw in text.splitlines()]
    # A trailing blank line is an artefact of the file ending in a newline.
    while lines and isinstance(lines[-1], BlankLine):
        lines.pop()
    return lines


def serialize_config(lines: list[ConfigLine]) -> str:
    return "\n".join(line.to_text() for line in lines) + "\n"


def renumber_filters(lines: list[ConfigLine]) -> None:
    """Give filter lines consecutive numbers, as the stock editor does on save."""
    index = 1
    for line in lines:
        if isinstance(line, FilterLine):
            line.index = index
            index += 1
