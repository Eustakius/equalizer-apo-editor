"""Foreign EQ text -> editor lines.

Each importer returns (lines, warnings). Warnings name anything that could not
be carried over, so nothing is dropped silently.
"""

from __future__ import annotations

import configparser
import re

from ..config.model import CommentLine, FilterLine, PreampLine
from ..config.parser import parse_config, parse_number, renumber_filters

#: Peace filter type codes, inferred from Peace's own shipped presets:
#: "Bass boost using a low shelf filter" uses 14, and "... a low and a high
#: shelf filter" uses 14 and 15, each with a Q. A missing code is a peak.
PEACE_TYPES = {14: "LSC", 15: "HSC"}

_REW_FILTER = re.compile(r"^\s*Filter\s+\d+\s*:", re.IGNORECASE)


def import_apo(text: str):
    """APO text, including AutoEQ's ParametricEQ.txt and FixedBandEQ.txt."""
    return parse_config(text), []


def import_wavelet(text: str):
    """A `GraphicEQ:` line, as Wavelet and AutoEQ write it."""
    lines = [line for line in parse_config(text) if line.key in ("graphiceq", "preamp")]
    if not lines:
        return [], ["No GraphicEQ line found."]
    return lines, []


def import_rew(text: str):
    """REW's 'Filter Settings file' export: a header, then APO-like rows.

    The filter rows are kept; the first header lines (REW version, date,
    equaliser model) become comments. Rows REW marks as None are dropped.
    """
    lines: list = []
    warnings: list[str] = []
    header: list[str] = []
    for raw in text.splitlines():
        if _REW_FILTER.match(raw):
            row = re.sub(r"\s+", " ", raw.strip())
            if re.search(r":\s*(ON|OFF)\s+None\b", row, re.IGNORECASE):
                continue
            parsed = parse_config(row)
            if parsed and parsed[0].key == "filter":
                lines.extend(parsed)
            else:
                warnings.append(f"Skipped row: {raw.strip()}")
        elif raw.strip() and not lines:
            header.append(raw.strip())
    if not lines:
        return [], ["No filter rows found."]
    renumber_filters(lines)
    comments = [CommentLine(f"REW: {h}") for h in header[:4]]
    return comments + lines, warnings


def _numbered(parser: configparser.ConfigParser, name: str) -> dict[int, str]:
    """{N: value} for the `KeyN=value` options of one section."""
    if not parser.has_section(name):
        return {}
    out = {}
    for key, value in parser.items(name):
        number = re.search(r"(\d+)$", key)
        if number:
            out[int(number.group(1))] = value
    return out


def import_peace(text: str):
    """A Peace preset (.peace, INI).

    Two layouts exist. Peace's own presets keep parallel [Frequencies],
    [Gains], [Qualities], [Filters] and [Disabled] sections, where the
    unnumbered sections are the "All" speaker and numbered ones are other
    speaker targets. Some saved presets instead carry an [Equalizer] section
    of `FilterN=TYPE fc gain q` rows. Only the "All" target is imported.
    """
    parser = configparser.ConfigParser(strict=False, interpolation=None)
    parser.optionxform = str  # keep "Frequency1" as written
    try:
        parser.read_string(text)
    except configparser.Error as error:
        return [], [f"Not a Peace preset: {error}"]
    lines: list = []
    warnings: list[str] = []

    preamp = None
    for section in ("General", "Equalizer"):
        if parser.has_option(section, "PreAmp"):
            preamp = parse_number(parser.get(section, "PreAmp"))
    if preamp is not None:
        lines.append(PreampLine(preamp))

    if parser.has_section("Equalizer") and _numbered(parser, "Equalizer"):
        for number, value in sorted(_numbered(parser, "Equalizer").items()):
            parts = value.split()
            if len(parts) != 4:
                warnings.append(f"Skipped Filter{number}={value}")
                continue
            kind, fc, gain, q = parts
            lines.append(
                FilterLine(number, kind.upper(), parse_number(fc),
                           parse_number(gain), parse_number(q, 1.0))
            )
    elif parser.has_section("Frequencies"):
        freqs = _numbered(parser, "Frequencies")
        gains = _numbered(parser, "Gains")
        qualities = _numbered(parser, "Qualities")
        codes = _numbered(parser, "Filters")
        disabled = _numbered(parser, "Disabled")
        for number in sorted(freqs):
            code = int(parse_number(codes.get(number, "0")))
            if code and code not in PEACE_TYPES:
                warnings.append(
                    f"Band {number} uses Peace filter type {code}, which is not "
                    "supported; it was skipped."
                )
                continue
            line = FilterLine(
                number,
                PEACE_TYPES.get(code, "PK"),
                parse_number(freqs[number]),
                parse_number(gains.get(number, "0")),
                parse_number(qualities.get(number, "1"), 1.0),
            )
            line.enabled = disabled.get(number, "0").strip() != "1"
            lines.append(line)
        if any(re.match(r"Frequencies\d+$", name) for name in parser.sections()):
            warnings.append("Only the 'All' speaker target was imported.")
    else:
        return [], ["No equalizer bands found."]

    renumber_filters(lines)
    if parser.has_option("General", "Description"):
        lines.insert(0, CommentLine(parser.get("General", "Description")))
    return lines, warnings
