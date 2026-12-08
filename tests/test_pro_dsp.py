"""Pro DSP (numpy). Run with: python tests/test_pro_dsp.py

Skipped, and passing, when the optional Pro packages are not installed.
"""

import math
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor import pro

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def main():
    if not pro.available():
        print(f"SKIP  Pro packages missing: {pro.missing()}")
        return 0

    import numpy as np

    from apoeditor.config.parser import parse_config
    from apoeditor.dsp import analysis
    from apoeditor.pro import dsp

    rate = 48000
    freqs = analysis.log_frequencies(20, 20000, 256)

    t = np.arange(8192) / rate
    sine = np.sin(2 * math.pi * 1000 * t)
    spectrum = dsp.spectrum_db(sine[:, None], rate, freqs, fraction=24)
    at_1k = spectrum[int(np.argmin(np.abs(np.asarray(freqs) - 1000)))]
    check("full-scale sine reads about 0 dBFS at its frequency", -4 < at_1k < 1, f"{at_1k:+.2f}")

    # A sweep through a known filter must measure as that filter.
    sweep, inverse = dsp.log_sweep(20, 20000, 2.0, rate)
    line = parse_config("Filter 1: ON PK Fc 1000 Hz Gain 6 dB Q 2")[0]
    from apoeditor.dsp.biquad import coefficients_for

    b, a = coefficients_for(line, rate)
    filtered = np.zeros_like(sweep)
    x1 = x2 = y1 = y2 = 0.0
    b0, b1, b2 = (c / a[0] for c in b)
    a1, a2 = a[1] / a[0], a[2] / a[0]
    for i, x in enumerate(sweep):  # direct-form biquad, plain Python
        y = b0 * x + b1 * x1 + b2 * x2 - a1 * y1 - a2 * y2
        x2, x1, y2, y1 = x1, x, y1, y
        filtered[i] = y
    ir = dsp.deconvolve(filtered, inverse)
    measured = dsp.response_db(ir, rate, freqs, fraction=48)
    expected = np.asarray(analysis.magnitude_db(analysis.line_response(line, freqs, rate)))
    expected -= np.interp(1000.0, freqs, expected)
    band = (np.asarray(freqs) > 100) & (np.asarray(freqs) < 10000)
    worst = float(np.max(np.abs(measured[band] - expected[band])))
    check("sweep measurement recovers a known filter", worst < 1.0, f"max error {worst:.2f} dB")

    # Fitting: a measured bump must be cut back towards a flat target.
    bump = np.asarray(analysis.magnitude_db(analysis.line_response(
        parse_config("Filter 1: ON PK Fc 3000 Hz Gain 8 dB Q 1.5")[0], freqs, rate)))
    filters = dsp.fit_peq(freqs, bump, np.zeros(len(freqs)), max_filters=4)
    residual = bump + dsp._filters_db(filters, freqs, rate)
    rms_before = float(np.sqrt(np.mean(bump ** 2)))
    rms_after = float(np.sqrt(np.mean(residual ** 2)))
    check("fit proposes a cut near the bump",
          filters and filters[0].gain < 0 and 2000 < filters[0].fc < 4500,
          f"{[(f.fc, f.gain, f.q) for f in filters]}")
    check("fit reduces the error a lot", rms_after < rms_before * 0.25,
          f"{rms_before:.2f} -> {rms_after:.2f} dB RMS")

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
