"""Interactive graph, offscreen. Run with: python tests/test_gui_graph.py

Drives the graph with real mouse events on a temporary config file.
"""

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APOEDITOR_SETTINGS_ORG"] = "ApoEditorTests"
import tempfile as _tempfile
os.environ.setdefault("APOEDITOR_DATA_DIR", _tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QCoreApplication, QPoint, Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication

from apoeditor.dsp import analysis, curves
from apoeditor.ui.mainwindow import MainWindow

app = QApplication.instance() or QApplication(sys.argv)
QCoreApplication.setOrganizationName("ApoEditorTests")

FAILURES = []

CONFIG = """Preamp: -4 dB
Filter 1: ON PK Fc 1000 Hz Gain 6 dB Q 1
Filter 2: ON LP Fc 15000 Hz
Filter 3: ON HSC Fc 8000 Hz Gain 2 dB Q 0.7
"""

REW_EXPORT = """* Measurement data measured by REW V5.31
* Freq(Hz) SPL(dB) Phase(degrees)
20.000, 75.0, 0
1000.000, 80.0, 0
20000.000, 70.0, 0
"""


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def node_point(graph, row):
    node = next(n for n in graph.nodes if n.row == row)
    rect = graph._plot_rect()
    low, high, _ = graph._value_range()
    return QPoint(round(graph._x_for(node.fc, rect)),
                  round(graph._y_for(node.value, low, high, rect)))


ECHO = """Preamp: -10 dB
Filter 1: ON PK Fc 1000 Hz Gain 9 dB Q 1
Copy: L2=R R2=L
Channel: L2 R2
Preamp: -15 dB
Filter 2: ON PK Fc 300 Hz Gain 3 dB Q 1
Copy: L=L+L2 R=R+R2
Channel: L R
"""


def test_echo(folder):
    """A config with channels of its own, as the cinema presets have."""
    path = os.path.join(folder, "echo.txt")
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(ECHO)
    win = MainWindow(path)
    win.instant_action.setChecked(False)
    win.resize(1200, 800)
    win.show()
    win._refresh_analysis()
    app.processEvents()
    graph = win.analysis.graph

    check("echo filters sit at the echo's level", [n.value for n in graph.nodes] == [-1.0, -22.0],
          str([n.value for n in graph.nodes]))
    start = node_point(graph, 5)
    QTest.mousePress(graph, Qt.LeftButton, Qt.NoModifier, start)
    QTest.mouseMove(graph, start + QPoint(30, 0))
    QTest.mouseMove(graph, start + QPoint(60, 0))
    QTest.mouseRelease(graph, Qt.LeftButton, Qt.NoModifier, start + QPoint(60, 0))
    line = win.lines[5]
    check("dragging an echo filter sideways keeps its gain",
          line.fc > 300 and abs(line.gain - 3) < 0.6, f"{line.fc} Hz {line.gain} dB")
    win.undo()

    win.auto_preamp()
    gains = [l.gain for l in win.lines if l.key == "preamp"]
    check("auto preamp leaves the echo's preamp alone", len(gains) == 2 and gains[1] == -15.0, str(gains))
    peak = analysis.peak_gain_db(analysis.compute_response(win.lines, analysis.log_frequencies()))
    check("and the echo config peaks just below 0 dB", -1.0 < peak <= 0.0, f"{peak:+.2f}")
    win.undo()
    check("one undo takes auto preamp back",
          [l.gain for l in win.lines if l.key == "preamp"] == [-10.0, -15.0])

    win.dirty = False
    win.close()


def main():
    points = curves.parse_curve(REW_EXPORT)
    check("curve parser skips headers", points == [(20.0, 75.0), (1000.0, 80.0), (20000.0, 70.0)],
          str(points))
    freqs = analysis.log_frequencies(20, 20000, 64)
    aligned = curves.align(curves.sample(points, freqs), freqs, [0.0] * 64)
    nearest = min(range(64), key=lambda i: abs(freqs[i] - 1000))
    check("overlay aligned at 1 kHz", abs(aligned[nearest]) < 0.5, f"{aligned[nearest]:+.2f}")

    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "config.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(CONFIG)
        win = MainWindow(path)
        win.instant_action.setChecked(False)
        win.resize(1200, 800)
        win.show()
        win._refresh_analysis()
        app.processEvents()
        graph = win.analysis.graph

        check("one node per filter with a frequency", [n.row for n in graph.nodes] == [1, 2, 3])
        check("nodes sit at gain + preamp", graph.nodes[0].value == 2.0, str(graph.nodes[0].value))
        check("gainless filters sit on the preamp line", graph.nodes[1].value == -4.0)

        start = node_point(graph, 1)
        undo_before = len(win._undo_stack)
        QTest.mousePress(graph, Qt.LeftButton, Qt.NoModifier, start)
        check("pressing a node selects its line", win.selected_index == 1)
        QTest.mouseMove(graph, start + QPoint(60, -30))
        QTest.mouseMove(graph, start + QPoint(120, -40))
        QTest.mouseRelease(graph, Qt.LeftButton, Qt.NoModifier, start + QPoint(120, -40))
        line = win.lines[1]
        check("drag raises frequency", line.fc > 1000, f"{line.fc}")
        check("drag raises gain", line.gain > 6, f"{line.gain}")
        check("one drag is one undo step", len(win._undo_stack) == undo_before + 1)
        win.undo()
        check("undo restores the dragged filter", win.lines[1].fc == 1000 and win.lines[1].gain == 6)

        q_before = win.lines[1].q
        win._on_node_wheel(1, 2)
        win._finish_live_edit()
        check("wheel raises Q", win.lines[1].q > q_before, f"{win.lines[1].q}")

        win._on_node_wheel(2, 3)
        check("wheel leaves Q-less filters alone", win.lines[2].filter_type == "LP")

        count = sum(1 for l in win.lines if l.key == "filter")
        win._on_add_requested(250.0, -3.0)
        filters = [l for l in win.lines if l.key == "filter"]
        check("double-click adds a peaking filter",
              len(filters) == count + 1 and any(f.fc == 250 and f.gain == -3 for f in filters))
        check("new filter is numbered", sorted(f.index for f in filters) == [1, 2, 3, 4])

        win.auto_preamp()
        peak = analysis.peak_gain_db(analysis.compute_response(win.lines, analysis.log_frequencies()))
        check("auto preamp brings the peak below 0 dB", -1.0 < peak <= 0.0, f"{peak:+.2f}")

        win.analysis.add_curve("measurement", points)
        win.snapshot_curve()
        check("overlays drawn", len(graph.overlays) == 2, str(len(graph.overlays)))
        win._clear_overlays()
        check("overlays cleared", not graph.overlays)

        win.chain_view.select_source_row(1)
        win._refresh_analysis()
        check("selected filter's contribution is shaded", graph.contribution is not None)

        win.dirty = False  # skip the unsaved-changes prompt
        win.close()
        test_echo(folder)

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
