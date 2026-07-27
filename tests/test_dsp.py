"""Filter maths tests. Run with: python -m tests.test_dsp

Each check asserts a property the filter type is defined by, so a wrong
coefficient formula fails here rather than in someone's ears.
"""

import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

import numpy as np

from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis

FAILURES = []
FREQS = analysis.log_frequencies()


def magnitude(config):
    response = analysis.compute_response(parse_config(config), FREQS)
    return analysis.magnitude_db(response["L"])


def at(mag, hz):
    return mag[np.argmin(np.abs(FREQS - hz))]


def close(label, value, expected, tolerance=0.05):
    ok = abs(value - expected) <= tolerance
    if not ok:
        FAILURES.append(label)
    print(
        f"{'PASS' if ok else 'FAIL'}  {label}: {value:+.3f} dB "
        f"(expected {expected:+.2f} +/- {tolerance})"
    )


def main():
    close(
        "peaking filter hits its gain at centre",
        at(magnitude("Filter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1"), 1000),
        6.0,
    )
    close(
        "Butterworth low-pass is -3 dB at Fc",
        at(magnitude("Filter 1: ON LP Fc 1000 Hz"), 1000),
        -3.0,
        0.1,
    )
    close(
        "6 dB/oct low shelf reaches full gain at DC",
        at(magnitude("Filter 1: ON LS 6dB Fc 1000 Hz Gain 6 dB"), 20),
        6.0,
        0.1,
    )
    close(
        "6 dB/oct high shelf reaches full gain at Nyquist end",
        at(magnitude("Filter 1: ON HS 6dB Fc 100 Hz Gain 6 dB"), 20000),
        6.0,
        0.1,
    )
    close(
        "low shelf reaches full gain",
        at(magnitude("Filter 1: ON LS Fc 1000 Hz Gain -8 dB"), 20),
        -8.0,
    )
    close(
        "all-pass is flat in magnitude",
        at(magnitude("Filter 1: ON AP Fc 900 Hz Q 0.707"), 900),
        0.0,
    )
    close(
        "notch cuts hard at centre",
        at(magnitude("Filter 1: ON NO Fc 1000 Hz Q 10"), 1000),
        -60.0,
        40.0,
    )
    close(
        "preamp applies a flat offset",
        at(magnitude("Preamp: -6 dB"), 1000),
        -6.0,
    )
    close(
        "GraphicEQ interpolates between its points",
        at(magnitude("GraphicEQ: 100 0; 1000 6; 10000 0"), 1000),
        6.0,
        0.1,
    )

    # A Q=0.707 shelf must not overshoot; a high-Q one must.
    flat = magnitude("Filter 1: ON LSC Fc 200 Hz Gain 6 dB Q 0.7")
    peaky = magnitude("Filter 1: ON LSC Fc 200 Hz Gain 6 dB Q 2")
    close("Q 0.7 shelf does not overshoot", float(np.max(flat)), 6.0, 0.1)
    overshoots = float(np.max(peaky)) > 8.0
    if not overshoots:
        FAILURES.append("high-Q shelf overshoots")
    print(
        f"{'PASS' if overshoots else 'FAIL'}  high-Q shelf overshoots: "
        f"{float(np.max(peaky)):+.2f} dB"
    )

    # Disabled filters must contribute nothing at all.
    silent = magnitude("Filter 1: OFF PK Fc 1000 Hz Gain 12 dB Q 1")
    close("disabled filters are ignored", at(silent, 1000), 0.0)

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
