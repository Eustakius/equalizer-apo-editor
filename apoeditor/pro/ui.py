"""The Measure page: live analyzer and microphone measurement (Pro only)."""

from __future__ import annotations

import threading
import time
import warnings

import numpy as np
import soundcard as sc
from PySide6.QtCore import Qt, QThread, Signal
from PySide6.QtWidgets import (
    QCheckBox,
    QComboBox,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMessageBox,
    QPushButton,
    QSpinBox,
    QVBoxLayout,
    QWidget,
)

from ..config.model import PreampLine
from ..dsp import analysis, curves
from ..ui.analysispanel import Overlay, ResponseGraph
from . import dsp

RATE = 48000
#: soundcard warns on every block about discontinuities; harmless here.
warnings.filterwarnings("ignore", module="soundcard")


class LoopbackAnalyzer(QThread):
    """Captures what a playback device is playing and emits its spectrum."""

    spectrum = Signal(list)
    failed = Signal(str)

    def __init__(self, speaker_id: str, freqs, parent=None) -> None:
        super().__init__(parent)
        self.speaker_id = speaker_id
        self.freqs = freqs
        self._running = True

    def stop(self) -> None:
        self._running = False

    def run(self) -> None:
        try:
            mic = sc.get_microphone(self.speaker_id, include_loopback=True)
            averaged = None
            with mic.recorder(samplerate=RATE, blocksize=1024) as recorder:
                while self._running:
                    block = recorder.record(numframes=4096)
                    current = dsp.spectrum_db(block, RATE, self.freqs, fraction=6)
                    averaged = current if averaged is None else 0.6 * averaged + 0.4 * current
                    self.spectrum.emit([float(v) for v in averaged])
        except Exception as error:  # device unplugged, exclusive mode, ...
            self.failed.emit(str(error))


class SweepMeasurement(QThread):
    """Plays a log sweep and records it through a microphone."""

    finished_ir = Signal(object)  # numpy impulse response
    failed = Signal(str)

    def __init__(self, speaker_id: str, mic_id: str, seconds: float, parent=None) -> None:
        super().__init__(parent)
        self.speaker_id = speaker_id
        self.mic_id = mic_id
        self.seconds = seconds

    def run(self) -> None:
        try:
            speaker = sc.get_speaker(self.speaker_id)
            mic = sc.get_microphone(self.mic_id)
            sweep, inverse = dsp.log_sweep(20.0, 20000.0, self.seconds, RATE)
            tail = int(0.6 * RATE)
            recorded: dict[str, np.ndarray] = {}

            def record() -> None:
                with mic.recorder(samplerate=RATE, channels=1) as recorder:
                    recorded["data"] = recorder.record(numframes=len(sweep) + 2 * tail)

            thread = threading.Thread(target=record)
            thread.start()
            time.sleep(0.25)  # let the recorder open before the sweep starts
            with speaker.player(samplerate=RATE, channels=1) as player:
                player.play(np.concatenate([sweep, np.zeros(tail)]))
            thread.join()
            data = recorded.get("data")
            if data is None or float(np.max(np.abs(data))) < 1e-4:
                self.failed.emit("The microphone recorded silence. Check the input device and volume.")
                return
            if float(np.max(np.abs(data))) > 0.99:
                self.failed.emit("The recording clipped. Lower the volume and measure again.")
                return
            self.finished_ir.emit(dsp.deconvolve(data, inverse))
        except Exception as error:
            self.failed.emit(str(error))


class MeasurePage:
    def __init__(self, window) -> None:
        from ..ui.pages import _heading, _page

        self.window = window
        self.freqs = analysis.log_frequencies(20.0, 20000.0, 384)
        self.measured: np.ndarray | None = None
        self.target = np.zeros(len(self.freqs))
        self.fitted: list = []
        self.analyzer: LoopbackAnalyzer | None = None
        self.measurement: SweepMeasurement | None = None

        self.widget, layout = _page(window)
        layout.addWidget(_heading(
            self.widget, "Measure",
            "Live analyzer: see the spectrum of whatever is playing, behind the EQ curve "
            "on the Editor graph. Measurement: play a sweep through your speakers or "
            "headphones into a microphone, then fit filters that move the response "
            "towards a target.",
        ))

        # -- live analyzer -------------------------------------------------
        self.speaker_combo = QComboBox(self.widget)
        self.live_button = QPushButton("Start live analyzer", self.widget)
        self.live_button.setCheckable(True)
        self.live_button.toggled.connect(self._toggle_live)
        live_row = QHBoxLayout()
        live_row.addWidget(QLabel("Playback device", self.widget))
        live_row.addWidget(self.speaker_combo, 1)
        live_row.addWidget(self.live_button)
        layout.addLayout(live_row)

        # -- measurement ---------------------------------------------------
        heading = QLabel("MICROPHONE MEASUREMENT", self.widget)
        heading.setObjectName("sectionLabel")
        layout.addSpacing(6)
        layout.addWidget(heading)
        self.mic_combo = QComboBox(self.widget)
        self.length_combo = QComboBox(self.widget)
        for seconds in (2, 4, 8):
            self.length_combo.addItem(f"{seconds} s sweep", seconds)
        self.length_combo.setCurrentIndex(1)
        self.bypass_box = QCheckBox("Bypass the EQ while measuring", self.widget)
        self.bypass_box.setChecked(True)
        self.bypass_box.setToolTip("Measure the raw response, not the current correction")
        self.measure_button = QPushButton("Measure", self.widget)
        self.measure_button.setObjectName("primary")
        self.measure_button.clicked.connect(self.measure)
        row = QHBoxLayout()
        row.addWidget(QLabel("Microphone", self.widget))
        row.addWidget(self.mic_combo, 1)
        row.addWidget(self.length_combo)
        row.addWidget(self.bypass_box)
        row.addWidget(self.measure_button)
        layout.addLayout(row)

        warning = QLabel(
            "Turn the volume down before the first sweep and raise it until the sweep is "
            "clearly audible. A sweep through headphones needs a measurement rig or an "
            "in-ear microphone to mean anything.", self.widget,
        )
        warning.setObjectName("subtitle")
        warning.setWordWrap(True)
        layout.addWidget(warning)

        self.graph = ResponseGraph(self.widget)
        self.graph.setMinimumHeight(220)
        layout.addWidget(self.graph, 1)

        self.target_combo = QComboBox(self.widget)
        self.target_combo.addItem("Flat target", "flat")
        self.target_combo.addItem("Load target curve...", "file")
        self.target_combo.activated.connect(self._target_chosen)
        self.filter_count = QSpinBox(self.widget)
        self.filter_count.setRange(1, 20)
        self.filter_count.setValue(8)
        self.fit_button = QPushButton("Fit filters", self.widget)
        self.fit_button.clicked.connect(self.fit)
        self.apply_button = QPushButton("Load into editor", self.widget)
        self.apply_button.setObjectName("primary")
        self.apply_button.clicked.connect(self.apply)
        self.status = QLabel("", self.widget)
        self.status.setObjectName("subtitle")
        fit_row = QHBoxLayout()
        fit_row.addWidget(self.target_combo)
        fit_row.addWidget(QLabel("Filters", self.widget))
        fit_row.addWidget(self.filter_count)
        fit_row.addWidget(self.fit_button)
        fit_row.addWidget(self.status, 1)
        fit_row.addWidget(self.apply_button)
        layout.addLayout(fit_row)

        self.refresh_devices()
        self._update_buttons()

    # -- devices -------------------------------------------------------
    def refresh_devices(self) -> None:
        self.speaker_combo.clear()
        self.mic_combo.clear()
        try:
            default = sc.default_speaker().id
            for speaker in sc.all_speakers():
                self.speaker_combo.addItem(speaker.name, speaker.id)
                if speaker.id == default:
                    self.speaker_combo.setCurrentIndex(self.speaker_combo.count() - 1)
            for mic in sc.all_microphones(include_loopback=False):
                self.mic_combo.addItem(mic.name, mic.id)
        except Exception as error:
            self.status.setText(f"Audio devices unavailable: {error}")

    def _update_buttons(self) -> None:
        self.fit_button.setEnabled(self.measured is not None)
        self.apply_button.setEnabled(bool(self.fitted))

    # -- live analyzer ---------------------------------------------------
    def _toggle_live(self, on: bool) -> None:
        if on:
            speaker = self.speaker_combo.currentData()
            if speaker is None:
                self.live_button.setChecked(False)
                return
            self.analyzer = LoopbackAnalyzer(speaker, self.window.analysis.graph.freqs, self.widget)
            self.analyzer.spectrum.connect(self._on_spectrum)
            self.analyzer.failed.connect(self._on_live_failed)
            self.analyzer.start()
            self.live_button.setText("Stop live analyzer")
            self.window.statusBar().showMessage("Live analyzer running: see the Editor graph", 5000)
        else:
            self.stop_live()

    def stop_live(self) -> None:
        if self.analyzer is not None:
            self.analyzer.stop()
            self.analyzer.wait(2000)
            self.analyzer = None
        self.live_button.blockSignals(True)
        self.live_button.setChecked(False)
        self.live_button.blockSignals(False)
        self.live_button.setText("Start live analyzer")
        self.window.analysis.graph.live = None
        self.window.analysis.graph.update()

    def _on_spectrum(self, values: list) -> None:
        graph = self.window.analysis.graph
        if len(values) == len(graph.freqs):
            graph.live = values
            graph.update()

    def _on_live_failed(self, message: str) -> None:
        self.stop_live()
        QMessageBox.warning(self.window, "Live analyzer", f"Capture stopped:\n{message}")

    # -- measurement -----------------------------------------------------
    def measure(self) -> None:
        if self.mic_combo.currentData() is None:
            QMessageBox.warning(self.window, "Measure", "No microphone found.")
            return
        self._was_bypassed = self.window.bypass_action.isChecked()
        if self.bypass_box.isChecked() and not self._was_bypassed:
            self.window.bypass_action.setChecked(True)
        self.measure_button.setEnabled(False)
        self.status.setText("Measuring… keep quiet")
        self.measurement = SweepMeasurement(
            self.speaker_combo.currentData(), self.mic_combo.currentData(),
            float(self.length_combo.currentData()), self.widget,
        )
        self.measurement.finished_ir.connect(self._on_measured)
        self.measurement.failed.connect(self._on_measure_failed)
        self.measurement.finished.connect(self._measurement_done)
        self.measurement.start()

    def _measurement_done(self) -> None:
        self.measure_button.setEnabled(True)
        if self.bypass_box.isChecked() and not self._was_bypassed:
            self.window.bypass_action.setChecked(False)

    def _on_measure_failed(self, message: str) -> None:
        self.status.setText("")
        QMessageBox.warning(self.window, "Measure", message)

    def _on_measured(self, ir) -> None:
        self.measured = dsp.response_db(ir, RATE, self.freqs, fraction=12)
        self.fitted = []
        self.status.setText("Measured. Pick a target and fit filters.")
        self.window.analysis.add_curve(
            "Measurement", list(zip(self.freqs, (float(v) for v in self.measured)))
        )
        self._redraw()

    def _target_chosen(self) -> None:
        if self.target_combo.currentData() == "flat":
            self.target = np.zeros(len(self.freqs))
        else:
            path, _ = QFileDialog.getOpenFileName(
                self.window, "Target curve", self.window.config_dir,
                "Curves (*.csv *.txt *.frd);;All files (*.*)",
            )
            if not path:
                self.target_combo.setCurrentIndex(0)
                return
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                points = curves.parse_curve(handle.read())
            values = np.asarray(curves.sample(points, self.freqs))
            self.target = values - np.interp(1000.0, self.freqs, values)
        self.fitted = []
        self._redraw()

    def fit(self) -> None:
        if self.measured is None:
            return
        self.fitted = dsp.fit_peq(
            self.freqs, self.measured, self.target, max_filters=self.filter_count.value(),
            fs=float(self.window.analysis.rate),
        )
        self.status.setText(f"{len(self.fitted)} filters proposed.")
        self._redraw()

    def _redraw(self) -> None:
        if self.measured is None:
            return
        curves_db = {"Measured": [float(v) for v in self.measured]}
        overlays = [Overlay("Target", [float(v) for v in self.target], "#fbbf24")]
        if self.fitted:
            corrected = self.measured + dsp._filters_db(self.fitted, self.freqs, RATE)
            curves_db["Corrected"] = [float(v) for v in corrected]
        self.graph.overlays = overlays
        self.graph.set_curves(curves_db, self.freqs, "Magnitude")
        self._update_buttons()

    def apply(self) -> None:
        if not self.fitted:
            return
        lines = list(self.fitted)
        preamp, _peak = analysis.auto_preamp(lines, fs=float(self.window.analysis.rate))
        self.window.replace_lines(
            [PreampLine(round(preamp, 1))] + lines, "Applied the measured correction"
        )
        self.window.show_page("editor")

    def shutdown(self) -> None:
        self.stop_live()
        if self.measurement is not None:
            self.measurement.wait(15000)
