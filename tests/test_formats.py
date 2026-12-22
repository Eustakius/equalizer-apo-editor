"""Import/export formats, AutoEQ catalogue, backups and health checks.

Run with: python tests/test_formats.py
"""

import os
import sys
import tempfile
import time

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from apoeditor import autoeq, backup, formats, health
from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis

FAILURES = []


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


REW = """Filter Settings file

Room EQ V5.31.3
Dated: 8 Dec 2026 14:02:11

Notes:

Equaliser: Generic
Average 1
Filter  1: ON  PK       Fc     55.0 Hz  Gain  -8.0 dB  Q  4.000
Filter  2: ON  LS       Fc    100.0 Hz  Gain   3.0 dB
Filter  3: OFF None
Filter  4: ON  PK       Fc   1200 Hz  Gain  -2.5 dB  Q  1.200
"""

PEACE = """[General]
Description=Bass boost using a low shelf filter
PreAmp=-4
[Frequencies]
Frequency1=10
Frequency2=166
Frequency3=1000
[Qualities]
Quality1=1.41
Quality2=0.4
Quality3=1
[Gains]
Gain2=10
Gain3=-2
[Filters]
Filter2=14
Filter3=99
[Disabled]
Disabled1=1
[Frequencies1]
Frequency1=10
"""

PEACE_EQUALIZER = """[Equalizer]
PreAmp=-4.0
Filter1=LS 45 2.3 0.70
Filter2=PK 120 1.2 0.90
"""


def test_imports():
    lines, warnings = formats.import_text(REW)
    filters = [line for line in lines if line.key == "filter"]
    check("REW detected and filters kept, None dropped",
          [(f.filter_type, f.fc, f.gain) for f in filters]
          == [("PK", 55.0, -8.0), ("LS", 100.0, 3.0), ("PK", 1200.0, -2.5)],
          str([(f.filter_type, f.fc, f.gain) for f in filters]))
    check("REW filters renumbered", [f.index for f in filters] == [1, 2, 3])

    lines, warnings = formats.import_text(PEACE, "Bass Boost.peace")
    filters = [line for line in lines if line.key == "filter"]
    check("Peace preamp", any(l.key == "preamp" and l.gain == -4 for l in lines))
    check("Peace code 14 is a low shelf with Q",
          any(f.filter_type == "LSC" and f.fc == 166 and f.gain == 10 and f.q == 0.4
              for f in filters))
    check("Peace unknown code is skipped with a warning",
          not any(f.fc == 1000 for f in filters) and any("99" in w for w in warnings),
          str(warnings))
    check("Peace disabled band is OFF", any(f.fc == 10 and not f.enabled for f in filters))
    check("Peace extra speaker targets are reported",
          any("All" in w for w in warnings))

    lines, _ = formats.import_text(PEACE_EQUALIZER, "x.peace")
    check("Peace [Equalizer] layout",
          [(l.filter_type, l.fc) for l in lines if l.key == "filter"] == [("LS", 45.0), ("PK", 120.0)])

    lines, _ = formats.import_text("GraphicEQ: 20 -1; 1000 0; 20000 2")
    check("Wavelet GraphicEQ detected", len(lines) == 1 and lines[0].key == "graphiceq")


def test_exports():
    lines = parse_config(
        "Preamp: 2 dB\nFilter 4: ON PK Fc 1000 Hz Gain 6 dB Q 1\n"
        "Filter 9: OFF PK Fc 200 Hz Gain 3 dB Q 1\nCopy: L=L R=R\n"
    )
    text = formats.exporter("parametric").function(lines)
    rows = text.strip().splitlines()
    check("ParametricEQ keeps only enabled filters, renumbered",
          rows[1:] == ["Filter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1"], str(rows))
    check("ParametricEQ preamp recomputed", rows[0] == "Preamp: -6.3 dB", rows[0])

    wavelet = formats.exporter("wavelet").function(lines)
    points = parse_config(wavelet)[0].points
    check("Wavelet export has 127 points from 20 Hz", len(points) == 127 and points[0][0] == 20,
          f"{len(points)} from {points[0][0]}")
    check("Wavelet export peaks at 0 dB", abs(max(g for _, g in points)) < 0.11)

    # An echo of the bass alone, 20 dB down: it must stay that quiet.
    echo = parse_config("Preamp: -6 dB\nCopy: L2=L\nChannel: L2\nPreamp: -20 dB\n"
                        "Filter 1: ON LP Fc 100 Hz\nCopy: L=L+L2\n")
    points = parse_config(formats.exporter("wavelet").function(echo))[0].points
    spread = max(g for _, g in points) - min(g for _, g in points)
    check("Wavelet export keeps an echo quiet", 0.5 < spread < 1.6, f"{spread:.2f} dB")

    with tempfile.TemporaryDirectory() as folder:
        with open(os.path.join(folder, "inner.txt"), "w", encoding="utf-8") as handle:
            handle.write("Preamp: -4 dB\n")
        flat = formats.exporter("apo").function(parse_config("Include: inner.txt\n"), folder)
        check("APO export inlines Includes", flat.strip() == "Preamp: -4 dB", flat)


def test_autoeq():
    catalogue = autoeq.Catalogue({
        name: autoeq.Model(name, "test.txt", "A-6.5M105G-2.7Q0.7P5731G5.7Q0.98")
        for name in ("Sennheiser HD 600", "Sennheiser HD 650", "HD 600 Clone", "Koss Porta Pro")
    }, 1)
    check("search: every word must match", catalogue.search("hd 600") == ["HD 600 Clone", "Sennheiser HD 600"]
          or catalogue.search("hd 600")[0] == "HD 600 Clone", str(catalogue.search("hd 600")))
    check("search: exact name ranks first", catalogue.search("sennheiser hd 600")[0] == "Sennheiser HD 600")
    preamp, bands = catalogue.get("Koss Porta Pro").decode()
    check("decode bands", bands == [("LSC", 105.0, -2.7, 0.7), ("PK", 5731.0, 5.7, 0.98)], str(bands))
    title, text = autoeq.build_preset(catalogue.get("Koss Porta Pro"))
    lines = parse_config(text)
    peak = analysis.peak_gain_db(analysis.compute_response(lines, analysis.log_frequencies()))
    check("built preset never exceeds 0 dB", peak <= 0.0, f"{peak:+.2f}")
    check("voicings are found", "Cinematic" in autoeq.voicing_names(), str(autoeq.voicing_names()))


def test_backup():
    with tempfile.TemporaryDirectory() as folder:
        config = os.path.join(folder, "config.txt")
        root = os.path.join(folder, "backups")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write("Preamp: 0 dB\n")
        first = backup.create_backup(config, root, keep=3)
        again = backup.create_backup(config, root, keep=3)
        check("unchanged file is not backed up twice", first == again)
        for i in range(5):
            with open(config, "w", encoding="utf-8") as handle:
                handle.write(f"Preamp: -{i + 1} dB\n")
            backup.create_backup(config, root, keep=3)
        kept = backup.list_backups(config, root)
        check("rotation keeps the newest 3", len(kept) == 3, str(len(kept)))
        with open(kept[0], encoding="utf-8") as handle:
            check("newest backup holds the latest content", handle.read() == "Preamp: -5 dB\n")


def test_health():
    with tempfile.TemporaryDirectory() as folder:
        found = health.check_installation({"InstallPath": os.path.join(folder, "gone")})
        check("missing install folder is an error",
              found[0].level == health.ERROR and "rename" in found[0].fix)

        os.makedirs(os.path.join(folder, "apo", "config"))
        open(os.path.join(folder, "apo", "EqualizerAPO.dll"), "w").close()
        found = health.check_installation({
            "InstallPath": os.path.join(folder, "apo"),
            "ConfigPath": os.path.join(folder, "apo", "config"),
        })
        check("healthy install", all(f.level == health.OK for f in found))

        config = os.path.join(folder, "config.txt")
        with open(config, "w", encoding="utf-8") as handle:
            handle.write("Filter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1\nInclude: nope.txt\nBogus line\n")
        found = health.check_config(config)
        titles = " | ".join(f.title for f in found)
        check("config: clipping, missing Include and unknown line reported",
              "Peak gain" in titles and "Include file not found" in titles
              and "may not understand" in titles, titles)

        check("no active devices is a warning",
              health.check_devices([])[0].level == health.WARNING)


def main():
    test_imports()
    test_exports()
    test_autoeq()
    test_backup()
    test_health()
    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
