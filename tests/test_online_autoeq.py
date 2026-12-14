"""AutoEQ online index parsing and the ranged AutoEQ fitter (offline).

Run with: python tests/test_online_autoeq.py
"""

import math
import os
import sys
import tempfile

os.environ.setdefault("APOEDITOR_DATA_DIR", tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor import autoeq_online as ao
from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis, fit

FAILURES = []

INDEX = """# Index
This is a list of all equalization profiles.

- [1MORE Aero (ANC Off)](./HypetheSonics/GRAS%20RA0045%20in-ear/1MORE%20Aero%20(ANC%20Off)) by HypetheSonics on GRAS RA0045
- [Kinera Celest Wyvern](./Harpo/in-ear/Kinera%20Celest%20Wyvern) by Harpo
- [Sennheiser HD 600](./oratory1990/over-ear/Sennheiser%20HD%20600) by oratory1990
- [Sennheiser HD 6000 Fake](./Someone/over-ear/Sennheiser%20HD%206000%20Fake) by Someone
"""

CSV = "frequency,raw,smoothed,error,error_smoothed,equalization,parametric_eq,fixed_band_eq,equalized_raw,equalized_smoothed,target\n" + "\n".join(
    f"{f:.2f},{r:.2f},0,0,0,0,0,0,0,0,{t:.2f}"
    for f, r, t in ((20, 5, 0), (1000, 0, 0), (20000, -3, -3))
)


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def bump_db(grid, fc, gain, q):
    line = parse_config(f"Filter 1: ON PK Fc {fc} Hz Gain {gain} dB Q {q}")[0]
    return analysis.magnitude_db(analysis.line_response(line, grid))


def main():
    profiles = ao.parse_index(INDEX)
    check("index entries parsed", len(profiles) == 4, str(len(profiles)))
    aero = profiles[0]
    check("parentheses in names and paths survive",
          aero.name == "1MORE Aero (ANC Off)" and aero.path.endswith("(ANC%20Off)") and aero.rig == "GRAS RA0045",
          repr(aero))
    check("file URLs are encoded",
          profiles[1].url(" ParametricEQ.txt").endswith(
              "results/Harpo/in-ear/Kinera%20Celest%20Wyvern/Kinera%20Celest%20Wyvern%20ParametricEQ.txt"))
    check("search ranks whole words first",
          [p.name for p in ao.search(profiles, "hd 600")][:1] == ["Sennheiser HD 600"])

    freqs, raw, target = ao.parse_curves(CSV)
    check("CSV curves parsed", freqs == [20.0, 1000.0, 20000.0] and raw[0] == 5.0 and target[2] == -3.0)

    # A measurement with a 6 dB bump at 3 kHz and a dip at 10 kHz, flat target.
    grid = analysis.log_frequencies(20, 20000, 300)
    measured = [a + b for a, b in zip(bump_db(grid, 3000, 6, 1.5), bump_db(grid, 10000, -8, 2))]
    flat = [0.0] * len(grid)

    filters, fgrid, rest = fit.fit(grid, measured, flat, fit.FitLimits(f_high=8000, smoothing=0))
    check("fit cuts the bump", any(2200 < f.fc < 4000 and f.gain < -3 for f in filters),
          str([(f.fc, f.gain) for f in filters]))
    check("no filter outside the frequency range", all(20 <= f.fc <= 8000 for f in filters))
    band = [r for g, r in zip(fgrid, rest) if g <= 8000]
    check("error inside the range is small", math.sqrt(sum(x * x for x in band) / len(band)) < 0.6)

    limits = fit.FitLimits(gain_min=-3, gain_max=3, q_min=0.7, q_max=1.0, filters=4, smoothing=0)
    filters, _g, _r = fit.fit(grid, measured, flat, limits)
    check("gain and Q stay inside their ranges",
          all(-3 <= f.gain <= 3 and 0.7 <= f.q <= 1.0 for f in filters) and len(filters) <= 4,
          str([(f.gain, f.q) for f in filters]))

    text = fit.preset_text("Test", filters, limits, "unit test")
    lines = parse_config(text)
    peak = analysis.peak_gain_db(analysis.compute_response(lines, analysis.log_frequencies()))
    check("preset text has a safe preamp", peak <= 0.0, f"{peak:+.2f}")

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
