"""GUI Integration verification of Convolution browse workflow.

Runs full end-to-end integration through MainWindow, LineWidget, and QFileDialog.
Run with:
    python -m tests.test_gui_convolution
"""

import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
os.environ["APOEDITOR_SETTINGS_ORG"] = "ApoEditorTests"
import tempfile as _tempfile
os.environ.setdefault("APOEDITOR_DATA_DIR", _tempfile.mkdtemp(prefix="apoeditor-test-"))
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QLineEdit, QToolButton

from apoeditor.config.model import ConvolutionLine
from apoeditor.ui.linewidget import LineWidget
from apoeditor.ui.mainwindow import MainWindow

app = QApplication.instance() or QApplication(sys.argv)

FAILURES = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def select_convolution(win):
    """Select the first Convolution line; returns its inspector editor."""
    for row, line in enumerate(win.lines):
        if isinstance(line, ConvolutionLine):
            win.chain_view.select_source_row(row)
            return win.inspector.line_widget
    return None


def main():
    print("--- Running Convolution GUI Integration Test ---")
    config_path = r"D:\Apo\config\config.txt"
    target_wav = r"D:\Apo\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav"
    expected_rel = r"..\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav"

    if not (os.path.isfile(target_wav) and os.path.isfile(config_path)):
        # This test drives the author's own Equalizer APO install; elsewhere
        # (CI, other machines) there is nothing to run it against.
        print("SKIP  needs D:/Apo with the ASH-IR dataset")
        return

    with open(config_path, "r", encoding="utf-8") as f:
        orig_content = f.read()

    try:
        # 1. Launch ApoEditor and load D:\Apo\config\config.txt
        win = MainWindow(path=config_path)
        check("MainWindow initialized and loaded path", win.path == config_path)
        check("MainWindow config_dir matches config parent", win.config_dir.lower() == r"d:\apo\config")

        # 2. Locate or insert a Convolution: line, and open it in the inspector
        conv_widget = select_convolution(win)
        if conv_widget is None:
            win.add_line("convolution")
            conv_widget = win.inspector.line_widget

        check("Found or created Convolution: widget in MainWindow", conv_widget is not None)
        if not conv_widget:
            print(f"\n{len(FAILURES)} failure(s)")
            sys.exit(1)

        # Find the QLineEdit and the Browse QToolButton inside this widget
        edits = conv_widget.findChildren(QLineEdit)
        buttons = [b for b in conv_widget.findChildren(QToolButton) if b.text() == "..."]
        check("Found QLineEdit in Convolution widget", len(edits) > 0)
        check("Found Browse button (...) in Convolution widget", len(buttons) > 0)

        path_edit = edits[0]
        browse_btn = buttons[0]
        print(f"INFO  Initial text in Convolution edit: {path_edit.text()!r}")

        # 3. Simulate file selection by mocking QFileDialog.getOpenFileName
        from unittest.mock import patch

        # 4. Click the Browse button
        with patch("apoeditor.ui.linewidget.QFileDialog.getOpenFileName", return_value=(target_wav, "Wave files (*.wav)")) as mock_dialog:
            browse_btn.click()
            check("QFileDialog.getOpenFileName was called by Browse button", mock_dialog.called)

        # 5. Verify the QLineEdit now displays the relative path
        check(
            "UI displays exactly relative path",
            path_edit.text() == expected_rel,
            f"got: {path_edit.text()!r}, expected: {expected_rel!r}",
        )

        # 6. Verify cancellation does not clear the path
        with patch("apoeditor.ui.linewidget.QFileDialog.getOpenFileName", return_value=("", "")):
            browse_btn.click()

        check(
            "Cancellation does not alter already-selected path",
            path_edit.text() == expected_rel,
            f"got: {path_edit.text()!r}",
        )

        # 7. Save the configuration to disk
        save_result = win.save()
        check("MainWindow.save() returned True", save_result is True)

        with open(config_path, "r", encoding="utf-8") as f:
            content = f.read()

        check(
            "Saved config contains serialized relative Convolution: line",
            f"Convolution: {expected_rel}" in content,
            f"File does not contain 'Convolution: {expected_rel}'" if f"Convolution: {expected_rel}" not in content else "",
        )

        # 8. Reload the window from disk and verify persistence
        win.load(config_path)
        reloaded_conv_widget = select_convolution(win)

        check("Found Convolution widget after reload", reloaded_conv_widget is not None)
        reloaded_edit = reloaded_conv_widget.findChildren(QLineEdit)[0]
        check(
            "Reloaded UI displays exact same relative path",
            reloaded_edit.text() == expected_rel,
            f"got: {reloaded_edit.text()!r}",
        )

        # 9. Verify the resolved path points to the original WAV
        resolved_path = os.path.normpath(os.path.join(win.config_dir, reloaded_edit.text()))
        check(
            "Resolved path matches original WAV path",
            os.path.normcase(resolved_path) == os.path.normcase(os.path.normpath(target_wav)),
            f"resolved: {resolved_path!r}, target: {target_wav!r}",
        )
        check("Resolved path exists on disk as a file", os.path.isfile(resolved_path), resolved_path)

        print(f"\n{len(FAILURES)} failure(s)")
        if FAILURES:
            sys.exit(1)
    finally:
        with open(config_path, "w", encoding="utf-8") as f:
            f.write(orig_content)


if __name__ == "__main__":
    main()
