"""Parser and serializer tests. Run with: python -m tests.test_config"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor.config.model import FilterLine, UnknownLine
from apoeditor.config.parser import parse_config, renumber_filters, serialize_config

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


SAMPLE = """\
# A configuration exercising every directive
Preamp: -6.5 dB
Filter 1: ON PK Fc 105 Hz Gain 5.6 dB Q 3.46
Filter 2: OFF LSC Fc 100 Hz Gain 3 dB Q 0.7
Filter 3: ON LS 6dB Fc 50 Hz Gain 7.2 dB
Filter 4: ON HS 12dB Fc 8000 Hz Gain -3 dB
Filter 5: ON LP Fc 12000 Hz
Filter 6: ON HPQ Fc 30 Hz Q 0.5
Filter 7: ON BP Fc 1000 Hz Q 2
Filter 8: ON NO Fc 800 Hz Q 10
Filter 9: ON AP Fc 900 Hz Q 0.707
Filter 10: ON PK Fc 2000 Hz Gain -4 dB BW Oct 1.5
Filter 11: ON IIR Order 2 Coefficients 1 0 0 1 0 0
Filter 12: ON None
GraphicEQ: 20 -5.4; 100 -2; 1000 0; 10000 3.5
Channel: L R
Copy: L=0.5*L+0.5*R R=0.5*L+0.5*R
Delay: 5 ms
Convolution: irs\\room.wav
Device: Speakers Realtek*; Headphones*
Stage: post-mix
Include: Presets\\bass.txt
If: stringEqual(deviceName, "Speakers")
Eval: x = 3
ElseIf: 1 == 1
Else:
EndIf:
SomeFutureDirective: whatever 42
"""


def main():
    lines = parse_config(SAMPLE)
    first = serialize_config(lines)
    second = serialize_config(parse_config(first))
    check("round trip is stable", first == second)

    unknown = [l.raw for l in lines if isinstance(l, UnknownLine)]
    check(
        "unknown directives are preserved verbatim",
        unknown == ["SomeFutureDirective: whatever 42"],
        str(unknown),
    )

    disabled = [l for l in lines if isinstance(l, FilterLine) and not l.enabled]
    check("OFF filters stay disabled", len(disabled) == 1 and disabled[0].fc == 100.0)

    bw = [l for l in lines if isinstance(l, FilterLine) and l.bw_oct is not None]
    check("bandwidth in octaves survives", bw and bw[0].bw_oct == 1.5)

    iir = [l for l in lines if isinstance(l, FilterLine) and l.filter_type == "IIR"]
    check("custom IIR coefficients parse", iir and len(iir[0].coeffs) == 6)

    # The single most important case: AutoEQ exports must survive untouched,
    # because that is what most users paste in.
    autoeq = (
        "Preamp: -6.5 dB\n"
        "Filter 1: ON LSC Fc 105 Hz Gain -2.7 dB Q 0.7\n"
        "Filter 2: ON PK Fc 5731 Hz Gain 5.7 dB Q 0.98\n"
        "Filter 3: ON HSC Fc 10000 Hz Gain 1 dB Q 0.7\n"
    )
    check(
        "AutoEQ export round-trips byte for byte",
        serialize_config(parse_config(autoeq)) == autoeq,
    )

    # A commented-out directive comes back as a disabled row, not a comment.
    revived = parse_config("# Preamp: -3 dB")[0]
    check(
        "commented directives reload as disabled rows",
        revived.key == "preamp" and not revived.enabled,
        revived.key,
    )

    shuffled = parse_config(
        "Filter 7: ON PK Fc 100 Hz Gain 1 dB Q 1\n"
        "Filter 3: ON PK Fc 200 Hz Gain 1 dB Q 1\n"
    )
    renumber_filters(shuffled)
    check(
        "filters renumber consecutively",
        [l.index for l in shuffled if isinstance(l, FilterLine)] == [1, 2],
    )

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
