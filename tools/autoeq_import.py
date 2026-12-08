"""Generate an Equalizer APO preset for any headphone in the AutoEQ database.

Peace ships compressed AutoEQ and OPRA databases in Equalizer APO's config
directory -- thousands of measured models with ready parametric corrections.
This decodes them into normal APO preset files.

    python tools/autoeq_import.py --search "wyvern"
    python tools/autoeq_import.py --model "Kinera Celest Wyvern"
    python tools/autoeq_import.py --model "HD 600" --voicing Cinematic

The decoding lives in apoeditor/autoeq.py, shared with the editor's AutoEQ page.
"""

from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor.autoeq import Catalogue, build_preset, sanitise, voicing_names
from apoeditor.paths import find_config_dir


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--search", help="list models matching this text")
    parser.add_argument("--model", help="exact model name to export")
    parser.add_argument("--voicing", help="stack a voicing preset on top")
    parser.add_argument("--config-dir", default=None, help="Equalizer APO config dir")
    parser.add_argument("--out", default=None, help="output directory")
    args = parser.parse_args()

    config_dir = args.config_dir or find_config_dir()
    catalogue = Catalogue.load(config_dir)
    if not catalogue.sources:
        raise SystemExit(
            f"No AutoEQ databases found in {config_dir}.\n"
            "They ship with Peace - install it, or pass --config-dir."
        )
    print(f"{len(catalogue):,} models across {catalogue.sources} database(s)\n")

    if args.search:
        hits = catalogue.search(args.search, limit=10_000)
        if not hits:
            print(f"No model matching '{args.search}'.")
            return 1
        for name in hits:
            print(f"  {name}   [{catalogue.get(name).source}]")
        print(f"\n{len(hits)} match(es). Export one with --model \"<name>\".")
        return 0

    if not args.model:
        parser.print_help()
        return 1

    model = catalogue.get(args.model)
    if model is None:
        close = catalogue.search(args.model, limit=5)
        raise SystemExit(
            f"'{args.model}' not found."
            + (f" Did you mean: {'; '.join(close)}" if close else "")
        )
    if args.voicing and args.voicing not in voicing_names():
        raise SystemExit(
            f"No voicing '{args.voicing}'. Available: {', '.join(voicing_names())}"
        )

    title, text = build_preset(model, args.voicing)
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
