"""Generate the use-case voicing presets in presets/voicing/.

A voicing is a device-independent tone shape. It can be used on its own, or
stacked after a device correction with an Include line -- see the README.

Every preamp here is computed by running the filter chain through this
project's own analysis engine and cancelling the measured peak, so no preset
can clip. Run: python tools/build_voicings.py
"""

from __future__ import annotations

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis

OUT = os.path.join(
    os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "presets", "voicing"
)

# name -> (summary, [(type, fc, gain, q, why), ...])
VOICINGS: dict[str, tuple[str, list]] = {
    "Reference": (
        "No colouration. Use as the A/B baseline, or on top of a device "
        "correction when you want the correction alone.",
        [],
    ),
    "Cinematic": (
        "Film and TV. Sub-bass weight for LFE, dialogue pushed clear of the "
        "bass, harshness tamed, air for ambience and room tone.",
        [
            ("LSC", 45, 5.5, 0.70, "LFE weight, low enough not to muddy the midbass"),
            ("PK", 30, 2.0, 1.00, "the rumble you feel rather than hear"),
            ("PK", 350, -1.5, 1.00, "stops bass masking dialogue"),
            ("PK", 2500, 2.0, 1.20, "dialogue intelligibility"),
            ("PK", 6500, -2.5, 1.80, "takes the edge off effects and sibilance"),
            ("HSC", 12000, 2.0, 0.70, "ambience, room tone, sense of space"),
        ],
    ),
    "Music - Warm": (
        "Relaxed and non-fatiguing for long listening. Full low end, smooth "
        "upper mids, sparkle from the top octave rather than from presence.",
        [
            ("LSC", 60, 4.0, 0.70, "body and warmth"),
            ("PK", 250, 1.0, 1.00, "chest weight in vocals and strings"),
            ("PK", 1600, -1.0, 1.00, "removes honk"),
            ("PK", 3000, 1.0, 1.50, "just enough presence to stay articulate"),
            ("PK", 6300, -3.0, 1.80, "the fatigue band"),
            ("HSC", 12000, 1.5, 0.70, "air, not glare"),
        ],
    ),
    "Music - Balanced": (
        "A light touch for gear that is already close to neutral. Small "
        "corrections only.",
        [
            ("LSC", 80, 1.5, 0.70, "gentle low-end lift"),
            ("PK", 300, -1.0, 1.20, "clears lower-mid congestion"),
            ("PK", 3000, 1.0, 1.50, "presence"),
            ("HSC", 10000, 1.0, 0.70, "extension"),
        ],
    ),
    "Bass Boost": (
        "Heavy low end for electronic music and action, with a lower-mid cut "
        "so it stays defined instead of turning to mud.",
        [
            ("LSC", 60, 7.0, 0.70, "the main shelf"),
            ("PK", 35, 3.0, 1.00, "sub-bass extension"),
            ("PK", 300, -1.5, 1.00, "keeps the boost from swamping the mids"),
            ("PK", 3000, 1.0, 1.50, "restores clarity lost under the bass"),
        ],
    ),
    "Vocal and Podcast": (
        "Speech intelligibility. Rumble removed, boom cut, presence raised, "
        "sibilance controlled.",
        [
            ("HPQ", 70, 0.0, 0.70, "removes handling noise and room rumble"),
            ("PK", 200, -2.0, 1.00, "cuts boxiness and boom"),
            ("PK", 1000, 1.0, 1.00, "body"),
            ("PK", 3000, 3.0, 1.20, "consonant clarity - the intelligibility band"),
            ("PK", 7000, -2.0, 2.00, "sibilance"),
        ],
    ),
    "Gaming - Positional": (
        "Competitive shooters. Explosions pulled down so they stop masking "
        "footsteps and reloads, positional cues raised.",
        [
            ("LSC", 70, -3.0, 0.70, "stops explosions masking everything"),
            ("PK", 250, -2.0, 1.00, "clears the mud"),
            ("PK", 2000, 2.0, 1.00, "voice comms and reloads"),
            ("PK", 4000, 3.0, 1.20, "footstep band"),
            ("HSC", 9000, 2.0, 0.70, "directional cues and distance"),
        ],
    ),
    "Night - Low Volume": (
        "Loudness compensation. At quiet levels the ear loses bass and treble "
        "first (equal-loudness contours), so both are lifted and the mids "
        "eased back. Turn this off at normal volume.",
        [
            ("LSC", 100, 6.0, 0.70, "restores the bass the ear loses when quiet"),
            ("PK", 1000, -1.5, 0.80, "eases the mids the ear over-weights"),
            ("HSC", 8000, 4.0, 0.70, "restores lost top end"),
        ],
    ),
}


def build(rows) -> tuple[str, float, float]:
    body = [
        f"Filter {i}: ON {t} Fc {f:g} Hz Gain {g:g} dB Q {q:g}"
        if t not in ("HPQ", "LPQ")
        else f"Filter {i}: ON {t} Fc {f:g} Hz Q {q:g}"
        for i, (t, f, g, q, _why) in enumerate(rows, 1)
    ]
    if not body:
        return "", 0.0, 0.0
    freqs = analysis.log_frequencies(10.0, 22000.0, 4096)
    mag = analysis.magnitude_db(
        analysis.compute_response(parse_config("\n".join(body)), freqs, fs=48000.0)["L"]
    )
    peak = float(np.max(mag))
    return "\n".join(body), -(max(peak, 0.0) + 0.3), peak


def main() -> int:
    os.makedirs(OUT, exist_ok=True)
    print(f"{'preset':22} {'peak':>7} {'preamp':>8}  filters")
    for name, (summary, rows) in VOICINGS.items():
        body, preamp, peak = build(rows)
        header = [f"# {name}"]
        header += ["# " + line for line in _wrap(summary)]
        if rows:
            header += ["#", "# Bands:"]
            header += [
                f"#   {f:>6g} Hz  {g:+5g} dB  {why}" for _t, f, g, _q, why in rows
            ]
        header += [
            "#",
            "# Stack it after a device correction with an Include line, e.g.",
            "#   Include: Presets\\MyHeadphone.txt",
            "# then the filters below.",
            "",
            f"Preamp: {preamp:.1f} dB",
        ]
        text = "\n".join(header + ([body] if body else [])) + "\n"
        with open(os.path.join(OUT, f"{name}.txt"), "w", encoding="utf-8",
                  newline="\r\n") as handle:
            handle.write(text)
        print(f"{name:22} {peak:+7.1f} {preamp:+8.1f}  {len(rows)}")
    print(f"\nwritten to {OUT}")
    return 0


def _wrap(text: str, width: int = 72) -> list[str]:
    words, lines, current = text.split(), [], ""
    for word in words:
        if len(current) + len(word) + 1 > width:
            lines.append(current)
            current = word
        else:
            current = f"{current} {word}".strip()
    if current:
        lines.append(current)
    return lines


if __name__ == "__main__":
    sys.exit(main())
