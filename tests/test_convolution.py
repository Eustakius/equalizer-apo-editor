"""Convolution directive and file picker tests.

Run with:
    python -m tests.test_convolution
or directly:
    python tests/test_convolution.py
"""

import os
import sys

# Ensure offscreen Qt platform before importing PySide6
os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from unittest.mock import patch
from PySide6.QtWidgets import QApplication, QLineEdit, QToolButton

from apoeditor.config.model import ConvolutionLine
from apoeditor.config.parser import parse_config, parse_line, serialize_config
from apoeditor.ui.linewidget import LineWidget

app = QApplication.instance() or QApplication(sys.argv)

FAILURES = []


def check(label: str, condition: bool, detail: str = "") -> None:
    if not condition:
        FAILURES.append(label)
    status = "PASS" if condition else "FAIL"
    print(f"{status}  {label}" + (f"   {detail}" if detail else ""))


def test_model_and_parser():
    line = parse_line(r"Convolution: ..\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav")
    check("parse_line recognizes ConvolutionLine", isinstance(line, ConvolutionLine))
    check("ConvolutionLine parsed path matches", line.path == r"..\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav")
    check("to_text round trip matches", line.to_text() == r"Convolution: ..\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav")


def test_linewidget_relative_path_resolution():
    config_dir = r"D:\Apo\config"
    target_wav = r"D:\Apo\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav"
    expected_relative = r"..\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav"

    conv_line = ConvolutionLine("")
    widget = LineWidget(conv_line, config_dir=config_dir)

    # Find the QLineEdit and QToolButton
    edits = widget.findChildren(QLineEdit)
    check("Found QLineEdit for path", len(edits) >= 1)
    edit = edits[0]

    # Mock QFileDialog.getOpenFileName to return target_wav
    with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=(target_wav, "Wave files (*.wav)")):
        widget._browse(edit, "path")

    check(
        "Browse sets relative path with .. traversal",
        edit.text() == expected_relative,
        f"got: {edit.text()!r}, expected: {expected_relative!r}",
    )
    check(
        "Line model updated with relative path",
        conv_line.path == expected_relative,
        f"got: {conv_line.path!r}",
    )
    check(
        "Serialized line uses relative path",
        conv_line.to_text() == f"Convolution: {expected_relative}",
        f"got: {conv_line.to_text()!r}",
    )


def test_special_characters():
    config_dir = r"D:\Apo\config"
    target_wav = r"D:\Apo\Convolution\My IRs (Cinema - 5.1)\Room [A] #1.wav"
    expected_relative = r"..\Convolution\My IRs (Cinema - 5.1)\Room [A] #1.wav"

    conv_line = ConvolutionLine("")
    widget = LineWidget(conv_line, config_dir=config_dir)
    edits = widget.findChildren(QLineEdit)
    edit = edits[0]

    with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=(target_wav, "Wave files (*.wav)")):
        widget._browse(edit, "path")

    check(
        "Browse handles special characters (spaces, parens, brackets, hyphens)",
        edit.text() == expected_relative,
        f"got: {edit.text()!r}",
    )


def test_dialog_cancellation():
    config_dir = r"D:\Apo\config"
    initial_path = r"..\Convolution\ASH-IR-Dataset\BRIRs\R11\BRIR_R11_P1_E0_A0.wav"

    conv_line = ConvolutionLine(initial_path)
    widget = LineWidget(conv_line, config_dir=config_dir)
    edits = widget.findChildren(QLineEdit)
    edit = edits[0]

    # User cancels dialog -> returns ("", "")
    with patch("PySide6.QtWidgets.QFileDialog.getOpenFileName", return_value=("", "")):
        widget._browse(edit, "path")

    check(
        "Dialog cancellation preserves existing text",
        edit.text() == initial_path,
        f"got: {edit.text()!r}",
    )
    check(
        "Dialog cancellation preserves existing model path",
        conv_line.path == initial_path,
        f"got: {conv_line.path!r}",
    )


def test_manual_typing():
    config_dir = r"D:\Apo\config"
    conv_line = ConvolutionLine("")
    widget = LineWidget(conv_line, config_dir=config_dir)
    edits = widget.findChildren(QLineEdit)
    edit = edits[0]

    typed_path = r"..\Convolution\custom_manual_ir.wav"
    edit.setText(typed_path)
    edit.textEdited.emit(typed_path)

    check(
        "Manual typing updates model path",
        conv_line.path == typed_path,
        f"got: {conv_line.path!r}",
    )


def main():
    print("--- Running Convolution Tests ---")
    test_model_and_parser()
    test_linewidget_relative_path_resolution()
    test_special_characters()
    test_dialog_cancellation()
    test_manual_typing()

    print(f"\n{len(FAILURES)} failure(s)")
    if FAILURES:
        sys.exit(1)


if __name__ == "__main__":
    main()
