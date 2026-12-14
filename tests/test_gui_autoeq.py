"""AutoEQ page: online library and custom AutoEQ, offscreen, network faked.

Run with: python tests/test_gui_autoeq.py
"""

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APOEDITOR_SETTINGS_ORG"] = "ApoEditorTests"
os.environ.setdefault("APOEDITOR_DATA_DIR", tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock import patch

from PySide6.QtCore import QThreadPool
from PySide6.QtWidgets import QApplication

from apoeditor import autoeq_online
from apoeditor.config.parser import parse_config
from apoeditor.dsp import analysis
from apoeditor.ui.mainwindow import MainWindow

app = QApplication.instance() or QApplication(sys.argv)
FAILURES = []

PROFILE = autoeq_online.Profile("Kinera Celest Wyvern", "Harpo", "", "Harpo/in-ear/Kinera%20Celest%20Wyvern")
PRESET = "Preamp: -6.5 dB\nFilter 1: ON LSC Fc 105 Hz Gain -2.7 dB Q 0.70\nFilter 2: ON PK Fc 5731 Hz Gain 5.7 dB Q 0.98\n"


def fake_curves(_profile):
    grid = analysis.log_frequencies(20, 20000, 200)
    bump = parse_config("Filter 1: ON PK Fc 3000 Hz Gain 7 dB Q 1.5")[0]
    dip = parse_config("Filter 1: ON PK Fc 11000 Hz Gain -9 dB Q 2")[0]
    raw = [a + b for a, b in zip(analysis.magnitude_db(analysis.line_response(bump, grid)),
                                 analysis.magnitude_db(analysis.line_response(dip, grid)))]
    return grid, raw, [0.0] * len(grid)


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def settle():
    QThreadPool.globalInstance().waitForDone(30000)
    for _ in range(5):
        app.processEvents()


def main():
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "config.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("Preamp: 0 dB\n")
        with patch.object(autoeq_online, "load_index", return_value=[PROFILE]), \
             patch.object(autoeq_online, "parametric_eq", return_value=PRESET), \
             patch.object(autoeq_online, "curves", side_effect=fake_curves):
            win = MainWindow(path)
            win.instant_action.setChecked(False)
            page = win.autoeq_page
            win.show_page("autoeq")
            settle()
            check("online index loads into the list", page.results.count() == 1, page.count.text())

            page.results.setCurrentRow(0)
            settle()
            check("selecting fetches the profile's preset", page.result is not None
                  and "Fc 5731 Hz" in page.result[1], str(page.result)[:80])
            check("its measurement is ready for a custom fit", page.measurement is not None)

            page.f_high.setValue(8000)
            page.target_combo.setCurrentIndex(page.target_combo.findData("flat"))
            page.run_custom()
            settle()
            filters = [l for l in parse_config(page.result[1]) if l.key == "filter"]
            check("custom AutoEQ cuts the 3 kHz bump",
                  any(2200 < f.fc < 4000 and f.gain < -3 for f in filters),
                  str([(f.fc, f.gain) for f in filters]))
            check("custom AutoEQ respects the 8 kHz limit", all(f.fc <= 8000 for f in filters))
            check("the result is labelled with its limits", "20-8000 Hz" in page.result[0], page.result[0])

            page.save()
            saved = os.path.join(folder, "Presets")
            names = os.listdir(saved) if os.path.isdir(saved) else []
            check("save writes the custom preset", any("custom 20-8000" in n for n in names), str(names))

            page.apply()
            check("apply puts it in the editor with a preamp",
                  any(l.key == "preamp" for l in win.lines)
                  and sum(1 for l in win.lines if l.key == "filter") == len(filters))
            win.dirty = False
            win.quit()

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
