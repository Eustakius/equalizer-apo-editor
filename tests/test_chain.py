"""Whole-chain analysis: Copy, Include, If, auto preamp, the section cache.

Run with: python tests/test_chain.py
"""

import math
import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis

FAILURES = []
FREQS = analysis.log_frequencies(20.0, 20000.0, 256)


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def gains(config, channels=None, **kwargs):
    response = analysis.compute_response(
        parse_config(config), FREQS, channels=channels, **kwargs
    )
    return {name: analysis.magnitude_db(values) for name, values in response.items()}


def flat(values, expected, tolerance=0.01):
    return all(abs(v - expected) <= tolerance for v in values)


def test_copy():
    widen = "Copy: L=1.075*L+-0.075*R R=1.075*R+-0.075*L"
    result = gains(widen)
    # Same signal on both inputs: 1.075 - 0.075 = 1, so unity gain.
    check("widener is unity for a centred signal", flat(result["L"], 0.0), f"{result['L'][0]:+.3f}")

    swap = gains("Filter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1\nChannel: L\n"
                 "Filter 2: ON PK Fc 100 Hz Gain -6 dB Q 1\nChannel: all\nCopy: L=R R=L")
    nearest = min(range(len(FREQS)), key=lambda i: abs(FREQS[i] - 100))
    check("Copy L=R R=L swaps the processed channels",
          abs(swap["R"][nearest] + 6) < 0.1 and abs(swap["L"][nearest]) < 0.1,
          f"L {swap['L'][nearest]:+.2f} R {swap['R'][nearest]:+.2f}")

    db = gains("Copy: L=-6dB*L R=R")
    check("dB factor is a gain", flat(db["L"], -6.0, 0.05), f"{db['L'][0]:+.3f}")

    silent = gains("Copy: L=C R=R")
    check("missing source channel is silent", max(silent["L"]) < -200)

    parsed = analysis.parse_copy("L=0.5*L+0.5*R R=R", ["L", "R"])
    check("parse_copy", parsed == [("L", [(0.5, "L"), (0.5, "R")]), ("R", [(1.0, "R")])],
          str(parsed))


#: An echo on channels of its own: -6 dB direct, the echo 20 dB below it.
ECHO = ("Preamp: -6 dB\nCopy: L2=R R2=L\nChannel: L2 R2\nPreamp: -20 dB\n"
        "Copy: L=L+L2 R=R+R2\nChannel: L R\n")
#: 0 dB plus -20 dB, in phase.
ECHO_SUM = 20 * math.log10(1.1)


def test_created_channels():
    result = gains("Copy: L2=R\nChannel: L2\nPreamp: -20 dB")
    check("lines for a channel made by Copy leave L and R alone",
          flat(result["L"], 0.0) and flat(result["R"], 0.0), f"{result['L'][0]:+.2f}")
    check("only the device's channels are returned", list(result) == ["L", "R"], str(list(result)))

    result = gains(ECHO)
    check("a created channel keeps its processing when mixed back",
          flat(result["L"], ECHO_SUM - 6) and flat(result["R"], ECHO_SUM - 6),
          f"{result['L'][0]:+.2f}")

    result = gains("Copy: Echo_1=0.1*L\nChannel: all\nPreamp: -20 dB\nCopy: L=L+echo_1")
    check("Channel: all includes created channels",
          flat(result["L"], ECHO_SUM - 20), f"{result['L'][0]:+.2f}")

    result = gains("Channel: C\nPreamp: -20 dB")
    check("an unknown channel selects nothing", flat(result["L"], 0.0), f"{result['L'][0]:+.2f}")

    with tempfile.TemporaryDirectory() as folder:
        with open(os.path.join(folder, "left.txt"), "w", encoding="utf-8") as handle:
            handle.write("Channel: L\nPreamp: -4 dB\n")
        result = gains("Include: left.txt\nPreamp: -2 dB", base_dir=folder)
        check("the selection made in an Include ends with it",
              flat(result["L"], -6.0) and flat(result["R"], -2.0),
              f"L {result['L'][0]:+.2f} R {result['R'][0]:+.2f}")


def test_if():
    text = (
        "If: sampleRate == 44100\nPreamp: -10 dB\n"
        "ElseIf: sampleRate == 48000\nPreamp: -3 dB\n"
        "Else:\nPreamp: -20 dB\nEndIf:\n"
    )
    check("If picks the 48 kHz arm", flat(gains(text, fs=48000.0)["L"], -3.0))
    check("If picks the 44.1 kHz arm", flat(gains(text, fs=44100.0)["L"], -10.0))
    check("Else runs when nothing matched", flat(gains(text, fs=96000.0)["L"], -20.0))

    nested = "If: false\nIf: true\nPreamp: -5 dB\nEndIf:\nEndIf:\nPreamp: -1 dB"
    check("nested If inside a skipped arm stays skipped", flat(gains(nested)["L"], -1.0))

    notes = []
    gains("If: stringContains(deviceName, \"USB\")\nPreamp: -4 dB\nEndIf:", notes=notes)
    check("unknown expression is noted and taken",
          any(kind == analysis.NOTE_UNDETERMINED_IF for kind, _ in notes), str(notes))

    check("&& and ! are understood",
          analysis.evaluate_condition("sampleRate >= 44100 && !(channelCount == 1)",
                                      {"sampleRate": 48000, "channelCount": 2}) is True)
    check("calls are not executed",
          analysis.evaluate_condition("__import__('os')", {}) is None)


def test_include():
    with tempfile.TemporaryDirectory() as folder:
        with open(os.path.join(folder, "inner.txt"), "w", encoding="utf-8") as handle:
            handle.write("Preamp: -4 dB\n")
        with open(os.path.join(folder, "loop.txt"), "w", encoding="utf-8") as handle:
            handle.write("Preamp: -1 dB\nInclude: loop.txt\n")

        result = gains("Include: inner.txt\nPreamp: -2 dB", base_dir=folder)
        check("Include is applied inline", flat(result["L"], -6.0), f"{result['L'][0]:+.2f}")

        notes = []
        result = gains("Include: loop.txt", base_dir=folder, notes=notes)
        check("Include loop stops and is noted",
              flat(result["L"], -1.0) and any(k == analysis.NOTE_INCLUDE_LOOP for k, _ in notes),
              f"{result['L'][0]:+.2f} {notes}")

        notes = []
        gains("Include: missing.txt", base_dir=folder, notes=notes)
        check("missing Include is noted",
              any(k == analysis.NOTE_MISSING_FILE for k, _ in notes))


def test_preamp_and_cache():
    lines = parse_config("Preamp: 3 dB\nFilter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1")
    preamp, peak = analysis.auto_preamp(lines)
    check("auto preamp ignores the existing preamp", abs(peak - 6.0) < 0.05, f"{peak:+.2f}")
    check("auto preamp cancels the peak with headroom", abs(preamp + 6.3) < 0.05, f"{preamp:+.2f}")

    preamp, peak = analysis.auto_preamp(parse_config(ECHO))
    check("auto preamp keeps the echo's own preamp",
          abs(peak - ECHO_SUM) < 0.01 and abs(preamp + ECHO_SUM + 0.3) < 0.01, f"{peak:+.2f}")
    for text, row in ((ECHO, 0), ("# note\nPreamp: -1 dB\nPreamp: -2 dB", 1),
                      ("Channel: L2\nPreamp: -15 dB", None), ("# Preamp: -3 dB", None),
                      ("If: false\nPreamp: -3 dB\nEndIf:", None)):
        found = analysis.main_preamp(parse_config(text))
        check(f"main preamp of {text.splitlines()[0]!r}", found == row, str(found))

    filt = lines[1]
    first = analysis.line_response(filt, FREQS)
    filt.index = 7
    check("renumbering keeps the cached section", analysis.line_response(filt, FREQS) is first)
    filt.gain = 3.0
    check("changing a parameter recomputes", analysis.line_response(filt, FREQS) is not first)


def main():
    test_copy()
    test_created_channels()
    test_if()
    test_include()
    test_preamp_and_cache()
    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
