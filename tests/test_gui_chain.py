"""Main window chain editing, offscreen. Run with: python tests/test_gui_chain.py

Works on a temporary file, never on the live config.txt.
"""

import os
import sys
import tempfile

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APOEDITOR_SETTINGS_ORG"] = "ApoEditorTests"
import tempfile as _tempfile
os.environ.setdefault("APOEDITOR_DATA_DIR", _tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QCoreApplication
from PySide6.QtWidgets import QApplication

from apoeditor.ui.chain import structure
from apoeditor.ui.mainwindow import MainWindow
from apoeditor.config.parser import parse_config

app = QApplication.instance() or QApplication(sys.argv)
QCoreApplication.setOrganizationName("ApoEditorTests")

FAILURES = []

CONFIG = """Preamp: -3 dB
Device: Headphones
If: sampleRate == 48000
Filter 1: ON PK Fc 1000 Hz Gain 2 dB Q 1
EndIf:
Filter 2: ON LS Fc 100 Hz Gain 3 dB
Device: Speakers
Filter 3: ON HS Fc 8000 Hz Gain -2 dB
"""


def check(label, condition, detail=""):
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def keys(win):
    return [line.key for line in win.lines]


def main():
    depths, ends = structure(parse_config(CONFIG))
    check("structure: depths", depths == [0, 0, 1, 2, 1, 1, 0, 1], str(depths))
    check("structure: block ends", ends == {1: 5, 2: 4, 6: 7}, str(ends))

    with tempfile.TemporaryDirectory() as folder:
        path = os.path.join(folder, "config.txt")
        with open(path, "w", encoding="utf-8") as handle:
            handle.write(CONFIG)
        win = MainWindow(path)
        win.instant_action.setChecked(False)

        check("all lines in the chain model", win.chain_model.rowCount() == 8)

        win.chain_view.select_source_row(3)
        check("selecting a row shows it in the inspector",
              win.inspector.line_widget is not None
              and win.inspector.line_widget.line is win.lines[3])

        win._toggle_row(3)
        check("toggle disables the line", not win.lines[3].enabled)
        win.undo()
        check("undo restores it", win.lines[3].enabled)

        win.chain_model.toggle_collapsed(1)
        check("collapsing a Device hides its block", win.chain_filter.rowCount() == 4,
              str(win.chain_filter.rowCount()))
        win.chain_model.toggle_collapsed(1)

        win.chain_filter.set_text("hs")
        check("search filters rows", win.chain_filter.rowCount() == 1)
        win.chain_filter.set_text("")

        before = [line.to_text() for line in win.lines]
        win._move_rows([7], 0)
        check("drag moves a row", win.lines[0].to_text() == before[7] and win.selected_index == 0)
        win.undo()

        win._chain_command("duplicate", 0)
        check("duplicate inserts a copy below", keys(win)[:2] == ["preamp", "preamp"])
        win._chain_command("remove", 1)
        check("remove deletes it", len(win.lines) == 8)

        win.chain_view.select_source_row(3)
        win._chain_command("change-type:delay", 3)
        check("change type replaces the line", win.lines[3].key == "delay")
        win.undo()

        win.chain_view.select_source_row(5)
        line_widget = win.inspector.line_widget
        line_widget.line.gain = 6.0
        line_widget.changed.emit()
        check("inspector edits are committed", win.dirty and "Gain 6 dB" in win._snapshot)

        check("save writes the file", win.save())
        with open(path, encoding="utf-8") as handle:
            check("saved text has the edit", "Filter 2: ON LS Fc 100 Hz Gain 6 dB" in handle.read())

        entries = win._palette_entries()
        check("palette lists menu actions", any(e.text == "Save" for e in entries))
        check("palette lists pages", any(e.text == "Go to Editor" for e in entries))

        win.close()

    print("\nALL PASS" if not FAILURES else f"\n{len(FAILURES)} FAILED: {FAILURES}")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    sys.exit(main())
