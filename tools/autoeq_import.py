"""Generate an Equalizer APO preset for any headphone in the AutoEQ database.

Peace ships compressed AutoEQ and OPRA databases in Equalizer APO's config
directory -- thousands of measured models with ready parametric corrections.
This decodes them into normal APO preset files.

    python tools/autoeq_import.py --search "wyvern"
    python tools/autoeq_import.py --model "Kinera Celest Wyvern"
    python tools/autoeq_import.py --model "HD 600" --voicing Cinematic

Database format, for reference:

    A<preamp> then repeated <M|I|P><freq>G<gain>Q<q>
        M = low shelf (LSC)   I = high shelf (HSC)   P = peaking (PK)
"""

from __future__ import annotations

import argparse
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis
from apoeditor.paths import find_config_dir

BAND_TYPES = {"M": "LSC", "I": "HSC", "P": "PK"}
BAND_RE = re.compile(r"([MIP])(-?[\d.]+)G(-?[\d.]+)Q(-?[\d.]+)")
PREAMP_RE = re.compile(r"^A(-?[\d.]+)")

DATABASES = [
    "AutoEQCompressedHarman5.txt",
    "AutoEQCompressedIEF5.txt",
    "AutoEQCompressedIEFBass5.txt",
    "OPRAEQCompressed5.txt",
]


def database_paths(config_dir: str) -> list[str]:
    return [
        os.path.join(config_dir, name)
        for name in DATABASES
        if os.path.isfile(os.path.join(config_dir, name))
    ]


def iter_models(path: str):
    """Yield (model name, compressed entry) pairs from one database file."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()
    current = None
    for line in lines:
        if line.startswith("D") and len(line) > 1:
            current = line[1:].strip()
        elif line.startswith("A") and "G" in line and current:
            yield current, line
            current = None


def decode(entry: str):
    """Compressed entry -> (database preamp, [(type, fc, gain, q), ...])."""
    match = PREAMP_RE.match(entry)
    preamp = float(match.group(1)) if match else 0.0
    bands = [
        (BAND_TYPES[code], float(fc), float(gain), float(q))
        for code, fc, gain, q in BAND_RE.findall(entry)
    ]
    return preamp, bands


def safe_preamp(bands, extra=None) -> tuple[float, float]:
    """Preamp that cancels the measured peak of the whole chain."""
    rows = list(bands) + list(extra or [])
    text = "\n".join(
        f"Filter {i}: ON {t} Fc {f:g} Hz Gain {g:g} dB Q {q:g}"
        for i, (t, f, g, q) in enumerate(rows, 1)
    )
    freqs = analysis.log_frequencies(10.0, 22000.0, 4096)
    mag = analysis.magnitude_db(
        analysis.compute_response(parse_config(text), freqs, fs=48000.0)["L"]
    )
    peak = float(np.max(mag))
    return -(max(peak, 0.0) + 0.3), peak


def load_voicing(name: str):
    """Read a voicing preset's filters so they can be merged into the output."""
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    path = os.path.join(root, "presets", "voicing", f"{name}.txt")
    if not os.path.isfile(path):
        available = sorted(
            f[:-4]
            for f in os.listdir(os.path.join(root, "presets", "voicing"))
            if f.endswith(".txt")
        )
        raise SystemExit(f"No voicing '{name}'. Available: {', '.join(available)}")
    rows = []
    for line in parse_config(open(path, encoding="utf-8").read()):
        if line.key == "filter" and line.enabled:
            rows.append((line.filter_type, line.fc, line.gain, line.q))
    return rows


def sanitise(name: str) -> str:
    return re.sub(r'[<>:"/\\|?*]', "-", name).strip()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--search", help="list models matching this text")
    parser.add_argument("--model", help="exact model name to export")
    parser.add_argument("--voicing", help="stack a voicing preset on top")
    parser.add_argument("--config-dir", default=None, help="Equalizer APO config dir")
    parser.add_argument("--out", default=None, help="output directory")
    args = parser.parse_args()

    config_dir = args.config_dir or find_config_dir()
    paths = database_paths(config_dir)
    if not paths:
        raise SystemExit(
            f"No AutoEQ databases found in {config_dir}.\n"
            "They ship with Peace - install it, or pass --config-dir."
        )

    catalogue: dict[str, tuple[str, str]] = {}
    for path in paths:
        for model, entry in iter_models(path):
            catalogue.setdefault(model, (entry, os.path.basename(path)))
    print(f"{len(catalogue):,} models across {len(paths)} database(s)\n")

    if args.search:
        needle = args.search.lower()
        hits = sorted(m for m in catalogue if needle in m.lower())
        if not hits:
            print(f"No model matching '{args.search}'.")
            return 1
        for model in hits:
            print(f"  {model}   [{catalogue[model][1]}]")
        print(f"\n{len(hits)} match(es). Export one with --model \"<name>\".")
        return 0

    if not args.model:
        parser.print_help()
        return 1

    if args.model not in catalogue:
        close = [m for m in catalogue if args.model.lower() in m.lower()]
        raise SystemExit(
            f"'{args.model}' not found."
            + (f" Did you mean: {'; '.join(close[:5])}" if close else "")
        )

    entry, source = catalogue[args.model]
    db_preamp, bands = decode(entry)
    extra = load_voicing(args.voicing) if args.voicing else []
    preamp, peak = safe_preamp(bands, extra)

    title = args.model + (f" - {args.voicing}" if args.voicing else "")
    out_lines = [
        f"# {title}",
        f"# AutoEQ correction decoded from {source}.",
        f"# Database preamp {db_preamp:g} dB; recomputed here as {preamp:.1f} dB",
        f"# by cancelling the measured chain peak of {peak:+.1f} dB.",
    ]
    if extra:
        out_lines.append(f"# Filters {len(bands) + 1}+ are the {args.voicing} voicing.")
    out_lines += ["", f"Preamp: {preamp:.1f} dB"]
    out_lines += [
        f"Filter {i}: ON {t} Fc {f:g} Hz Gain {g:g} dB Q {q:g}"
        for i, (t, f, g, q) in enumerate(list(bands) + list(extra), 1)
    ]
    text = "\n".join(out_lines) + "\n"

    out_dir = args.out or os.path.join(config_dir, "Presets")
    os.makedirs(out_dir, exist_ok=True)
    out_path = os.path.join(out_dir, f"{sanitise(title)}.txt")
    with open(out_path, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write(text)

    print(text)
    print(f"written to {out_path}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
