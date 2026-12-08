"""Measure page (Pro), offscreen, without playing or recording audio.

Run with: python tests/test_gui_measure.py
Skipped, and passing, when the optional Pro packages are not installed.
"""

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APOEDITOR_SETTINGS_ORG"] = "ApoEditorTests"
os.environ.setdefault("APOEDITOR_DATA_DIR", tempfile.mkdtemp(prefix="apoeditor-test-"))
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
    from PySide6.QtWidgets import QApplication

    from apoeditor.ui.mainwindow import MainWindow

    app = QApplication.instance() or QApplication(sys.argv)
    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "config.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write("Preamp: 0 dB\n")
        win = MainWindow(path)
        win.instant_action.setChecked(False)
        page = win.measure_page
        check("Measure page is registered", page is not None and "measure" in win.pages)

        # A synthetic measurement: an impulse through a +6 dB bump at 2 kHz.
        from apoeditor.config.parser import parse_config
        from apoeditor.dsp.biquad import coefficients_for

        line = parse_config("Filter 1: ON PK Fc 2000 Hz Gain 6 dB Q 1.4")[0]
        b, a = coefficients_for(line, 48000)
        impulse = np.zeros(16384)
        impulse[0] = 1.0
        ir = np.zeros_like(impulse)
        x1 = x2 = y1 = y2 = 0.0
        for i, x in enumerate(impulse):
            y = (b[0] * x + b[1] * x1 + b[2] * x2 - a[1] * y1 - a[2] * y2) / a[0]
            x2, x1, y2, y1 = x1, x, y1, y
            ir[i] = y
        page._on_measured(ir)
        check("measurement shown and overlaid on the editor graph",
              page.measured is not None and any(o[0] == "Measurement" for o in win.analysis._overlay_sources))
        page.filter_count.setValue(3)
        page.fit()
        check("fit proposes a cut at the bump",
              page.fitted and page.fitted[0].gain < 0 and 1500 < page.fitted[0].fc < 2700,
              str([(f.fc, f.gain) for f in page.fitted]))
        page.apply()
        check("fitted filters become the chain",
              win.lines[0].key == "preamp" and any(l.key == "filter" for l in win.lines))

        page._on_spectrum([-40.0] * len(win.analysis.graph.freqs))
        check("live spectrum reaches the editor graph", win.analysis.graph.live is not None)
        page.stop_live()
        check("stopping the analyzer clears it", win.analysis.graph.live is None)

        win.dirty = False
        win.quit()

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
