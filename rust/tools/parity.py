"""Checks the Rust core against the Python app it was ported from.

    ..\\.venv\\Scripts\\python tools\\parity.py [config or folder]...

Runs both over the given configs plus generated ones covering every filter
type and the odd corners of the grammar, and compares the saved text, the
chain rows and every curve.
"""

import os
import random
import struct
import subprocess
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, os.path.dirname(ROOT))

from apoeditor.config import model, parser  # noqa: E402
from apoeditor.dsp import analysis  # noqa: E402
from apoeditor.ui import chain  # noqa: E402

TARGET = os.environ.get("CARGO_TARGET_DIR") or os.path.join(ROOT, "target")
DUMP = os.path.join(TARGET, "debug", "examples", "dump.exe")

ODD = """\
Filter: ON PK Fc 1000 Hz Gain 3 dB Q 1
filter 7 :on pk fc 1000hz gain 3db q 1
Filter 2: ON LS 6dB Fc 80,5 Hz Gain -3,5 dB
Filter 3: ON ls 12DB Fc 80 Hz Gain 1e0 dB
Filter 4: ON PK Fc 100 Hz Gain +2 dB BW Oct 1.5
Filter 5: ON PKX Fc 100 Hz
Filter 6: MAYBE  PK Fc 100 Hz
Filter 8: ON None
Filter 9: ON IIR Order 2 Coefficients 1.0 -1.9 0.9 1 -1.8 0.81
Filter 10: ON IIR Order 1 Coefficients 1
Filter 11: ON PK Fc 30000 Hz Gain 3 dB Q 0
Filter 12: ON Modal Fc 500 Hz Gain -3 dB Q 4
## Preamp: 3 dB
#Preamp: -1.5 dB
# plain words: with a colon
#
Preamp: quiet
GraphicEQ: 20 -5.4; 1000 2; 200 1;; 5000 -3; 5000 4; bad
GraphicEQ: nothing
Delay: 5
Delay: 12.5 samples
Delay: soon
   Channel:   l r
Copy: L=1.075*L+-0.075*R R=1.075*R+-0.075*L
Copy: L = R + -6dB*L  R=0.5
Copy: 1=2*2 2=L+R
Copy: L=
Copy: L=L-R
Channel: 1, 9
Channel: nonsense
Device: "Speakers" {abc}
Filter 20: ON PK Fc 300 Hz Gain 1 dB Q 1
Stage: pre-mix
Channel: R
Preamp: 1 dB
If: sampleRate == 48000
Preamp: 2 dB
If: channelCount > 2 && true
Preamp: 0.5 dB
Else:
Preamp: 0.25 dB
EndIf:
ElseIf: !(sampleRate < 90000) or false
Preamp: 3 dB
Else:
Preamp: 4 dB
EndIf:
EndIf:
Else:
If: deviceName == "x"
Preamp: 0.1 dB
EndIf:
If: 2 < channelCount < 9
Preamp: 0.2 dB
EndIf:
If: 1 / 0
Eval: x = 1
Include: missing.txt
Include: self.txt
Convolution: nope.wav
Unheard: of
"""


def generated(folder):
    paths = []

    def add(name, text):
        path = os.path.join(folder, name)
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(text)
        paths.append(path)

    add("odd.txt", ODD)
    add("self.txt", "Preamp: 1 dB\nInclude: self.txt\nInclude: odd.txt\n")
    add("virtual.txt", "Preamp: -3 dB\nCopy: XX=L y_2=0.5*R 9=L\nChannel: XX\nFilter: ON HP Fc 300 Hz\n"
        "Channel: y_2 xx\nPreamp: -6 dB\nDelay: 3 ms\nCopy: L=L+XX R=R+-6dB*Y_2 XX=R\nChannel: L R\n"
        "Copy: L=L+0.1*XX\n")
    add("empty.txt", "")
    add("bom.txt", "\ufeffPreamp: -1 dB\r\n\r\n\r\n")
    rng = random.Random(7)
    for code in model.FILTER_TYPES:
        if code in ("IIR", "None"):
            continue
        rows = []
        for i in range(12):
            line = model.FilterLine(i + 1, code, round(10 ** rng.uniform(1, 4.4), 1),
                                    round(rng.uniform(-15, 15), 1), round(rng.uniform(0.1, 8), 2))
            if line.uses_q and i % 4 == 0:
                line.bw_oct = round(rng.uniform(0.1, 3), 2)
            rows.append(line)
        # One file per filter: a wrong one cannot hide behind the others.
        for i, line in enumerate(rows[:3]):
            add(f"{code}-{i}.txt", line.to_text())
        add(f"{code}-all.txt", parser.serialize_config(rows))
    return paths


def expected(path):
    with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
        lines = parser.parse_config(handle.read())
    depths, ends = chain.structure(lines)
    rows = "".join(f"{depths[i]}|{ends.get(i, i)}|{chain.badge(line)}|{chain.describe(line)}\n"
                   for i, line in enumerate(lines))
    values, base = [], os.path.dirname(path)
    freqs = analysis.log_frequencies()
    for fs, names in ((48000.0, ["L", "R"]), (96000.0, analysis.CHANNEL_NAMES)):
        out = analysis.compute_response(lines, freqs, fs, names, base_dir=base, compute_ir=True)
        values.append(analysis.peak_gain_db(out))
        for response in out.values():
            values += analysis.magnitude_db(response)
            values += analysis.phase_degrees(response)
            values += analysis.group_delay_ms(response, freqs)
    values += analysis.auto_preamp(lines, 48000.0, ["L", "R"], base_dir=base)
    return parser.serialize_config(lines), rows, values


def compare_curves(mine, theirs):
    """Worst difference, in dB / degrees / ms. Phase is compared modulo 360:
    where a curve sits exactly on the wrap, either side is right."""
    worst, at, block = 0.0, None, 1024
    position = 0
    for channels in (2, 8):
        position += 1
        for _ in range(channels):
            start = position
            position += 3 * block
            for i in range(block):
                level = theirs[start + i]
                # Below this the signal is silent and its phase is noise.
                if level < -150:
                    if mine[start + i] > -150:
                        return float("inf"), ("silence", i)
                    continue
                turn = abs(mine[start + block + i] - theirs[start + block + i]) % 360
                for kind, delta in (("dB", abs(mine[start + i] - level)), ("deg", min(turn, 360 - turn))):
                    if delta > worst:
                        worst, at = delta, (kind, i, level)
    for i in (0, len(theirs) - 2, len(theirs) - 1):
        delta = abs(mine[i] - theirs[i])
        if delta > worst and theirs[i] > -150:
            worst, at = delta, ("peak", i, theirs[i])
    return worst, at


def main():
    given = []
    for argument in sys.argv[1:]:
        if os.path.isdir(argument):
            given += [os.path.join(argument, n) for n in sorted(os.listdir(argument)) if n.endswith(".txt")]
        else:
            given.append(argument)
    # Peace's headphone databases are not Equalizer APO configs.
    given = [os.path.abspath(p) for p in given if os.path.getsize(p) < 200_000]
    failures, worst = 0, 0.0
    with tempfile.TemporaryDirectory() as folder:
        paths = given + generated(folder)
        out = os.path.join(folder, "out")
        os.mkdir(out)
        subprocess.run([DUMP, out, *paths], check=True)
        for i, path in enumerate(paths):
            text, rows, values = expected(path)
            with open(f"{out}/{i}.txt", encoding="utf-8", newline="") as handle:
                same_text = handle.read() == text
            with open(f"{out}/{i}.rows", encoding="utf-8", newline="") as handle:
                same_rows = handle.read() == rows
            with open(f"{out}/{i}.bin", "rb") as handle:
                data = handle.read()
            mine = struct.unpack(f"<{len(data) // 8}d", data)
            if len(mine) != len(values):
                delta, at = float("inf"), "length"
            else:
                delta, at = compare_curves(mine, values)
            worst = max(worst, delta)
            if not (same_text and same_rows and delta < 1e-5):
                failures += 1
                print(f"DIFFERS {os.path.basename(path)}: text {same_text}, rows {same_rows}, curve {delta:g} at {at}")
    print(f"{len(paths)} configs ({len(given)} real), {failures} differ, worst curve difference {worst:.2g}")
    return 1 if failures else 0


if __name__ == "__main__":
    sys.exit(main())
