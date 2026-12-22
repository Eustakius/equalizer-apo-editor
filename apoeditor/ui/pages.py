"""Sidebar pages besides the editor: AutoEQ, Library, Devices, Health."""

from __future__ import annotations

import os
import shutil

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QDoubleSpinBox,
    QFileDialog,
    QGridLayout,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSpinBox,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import autoeq, autoeq_online, devices, health
from ..config.model import CommentLine, DeviceLine, IncludeLine
from ..config.parser import parse_config
from ..dsp import analysis, curves, fit
from .analysispanel import Overlay, ResponseGraph

#: Comment lines that fence the block the Devices page manages.
PROFILE_START = "--- Device profiles (managed by the editor's Devices page) ---"
PROFILE_END = "--- end of device profiles ---"


def _page(window) -> tuple[QWidget, QVBoxLayout]:
    page = QWidget(window)
    page.setObjectName("page")
    page.setAttribute(Qt.WA_StyledBackground, True)
    layout = QVBoxLayout(page)
    layout.setContentsMargins(16, 14, 16, 12)
    layout.setSpacing(8)
    return page, layout


def _heading(parent, title: str, subtitle: str) -> QWidget:
    box = QWidget(parent)
    layout = QVBoxLayout(box)
    layout.setContentsMargins(0, 0, 0, 4)
    layout.setSpacing(2)
    head = QLabel(title, box)
    head.setObjectName("title")
    sub = QLabel(subtitle, box)
    sub.setObjectName("subtitle")
    sub.setWordWrap(True)
    layout.addWidget(head)
    layout.addWidget(sub)
    return box


def _preview(lines, graph: ResponseGraph, base_dir: str | None = None) -> float:
    """Draw `lines` on a preview graph; returns the peak gain."""
    freqs = analysis.log_frequencies(20.0, 20000.0, 512)
    # Both channels, although one is drawn: a preset may mix R into L.
    response = analysis.compute_response(
        lines, freqs, base_dir=base_dir, compute_ir=True
    )
    values = analysis.magnitude_db(response["L"])
    graph.set_curves({"L": values}, freqs, "Magnitude")
    return max(values) if values else 0.0


def write_preset(window, title: str, text: str) -> str | None:
    """Save preset text into the config's Presets folder, asking before overwriting."""
    folder = os.path.join(window.config_dir, "Presets")
    os.makedirs(folder, exist_ok=True)
    path = os.path.join(folder, f"{autoeq.sanitise(title)}.txt")
    if os.path.exists(path):
        answer = QMessageBox.question(
            window, "Save preset", f"{os.path.basename(path)} exists. Replace it?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
        )
        if answer != QMessageBox.Yes:
            return None
    with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
        handle.write(text)
    return path


# ---------------------------------------------------------------------------
# AutoEQ
# ---------------------------------------------------------------------------
class _Job(QRunnable):
    """Runs a blocking call (network, fitting) off the UI thread."""

    class Signals(QObject):
        done = Signal(object, object)  # result, error message or None

    def __init__(self, function) -> None:
        super().__init__()
        self.function = function
        self.signals = _Job.Signals()

    def run(self) -> None:
        try:
            result, message = self.function(), None
        except Exception as error:  # network, parse: reported, never fatal
            result, message = None, str(error) or error.__class__.__name__
        try:
            self.signals.done.emit(result, message)
        except RuntimeError:
            pass  # the editor closed while this ran: nobody is left to tell


def _start(owner, function, on_done, pool: QThreadPool | None = None) -> None:
    job = _Job(function)
    job.signals.done.connect(on_done)
    owner._jobs.append(job)  # keep the signals object alive until it fires
    job.signals.done.connect(lambda *_a, j=job: owner._jobs.remove(j) if j in owner._jobs else None)
    (pool or QThreadPool.globalInstance()).start(job)


ONLINE, INSTALLED = "online", "installed"


class AutoEqPage:
    """Headphone corrections: AutoEQ's online library, Peace's installed
    databases, and a squig.link-style AutoEQ with your own limits."""

    def __init__(self, window) -> None:
        self.window = window
        self.catalogue: autoeq.Catalogue | None = None
        self.profiles: list | None = None
        self._jobs: list = []
        #: (title, preset text, source description) of what Apply/Save use.
        self.result: tuple[str, str, str] | None = None
        #: (frequencies, measured dB, target dB, description) for the fitter.
        self.measurement: tuple | None = None
        self.custom_target: tuple | None = None

        self.widget, layout = _page(window)
        layout.addWidget(_heading(
            self.widget, "AutoEQ headphone correction",
            "Pick your headphones from AutoEQ's online library (about 9,000 measured "
            "models, MIT licensed) or the databases Peace installs, then apply the "
            "correction or save it as a preset. Custom AutoEQ fits your own limits, "
            "like squig.link: frequency range, gain range, Q range and filter count.",
        ))

        # -- left: source, search, results --------------------------------
        self.source = QComboBox(self.widget)
        self.source.addItem("AutoEQ online library", ONLINE)
        self.source.addItem("Installed with Peace (offline)", INSTALLED)
        self.source.currentIndexChanged.connect(lambda _i: self._load_source())
        self.search = QLineEdit(self.widget)
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search headphones, e.g. hd 600 or wyvern")
        self.search.setClearButtonEnabled(True)
        self.results = QListWidget(self.widget)
        self.results.currentItemChanged.connect(self._on_selected)
        self.results.itemActivated.connect(lambda _item: self.apply())
        self.count = QLabel("", self.widget)
        self.count.setObjectName("subtitle")
        self.count.setWordWrap(True)

        self._debounce = QTimer(self.widget)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(150)
        self._debounce.timeout.connect(self._run_search)
        self.search.textChanged.connect(lambda _t: self._debounce.start())

        left = QWidget(self.widget)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.source)
        left_layout.addWidget(self.search)
        left_layout.addWidget(self.results, 1)
        left_layout.addWidget(self.count)

        # -- right: preview, voicing, actions -----------------------------
        self.title = QLabel("Select a model", self.widget)
        self.title.setObjectName("title")
        self.details = QLabel("", self.widget)
        self.details.setObjectName("subtitle")
        self.details.setWordWrap(True)
        self.voicing = QComboBox(self.widget)
        self.voicing.addItem("No voicing (plain correction)", None)
        for name in autoeq.voicing_names():
            self.voicing.addItem(name, name)
        self.voicing.currentIndexChanged.connect(lambda _i: self._show_result())
        self.graph = ResponseGraph(self.widget)
        self.graph.setMinimumHeight(200)

        self.apply_button = QPushButton("Load into editor", self.widget)
        self.apply_button.setObjectName("primary")
        self.apply_button.clicked.connect(self.apply)
        self.save_button = QPushButton("Save as preset", self.widget)
        self.save_button.clicked.connect(self.save)
        buttons = QHBoxLayout()
        buttons.addWidget(QLabel("Voicing", self.widget))
        buttons.addWidget(self.voicing, 1)
        buttons.addWidget(self.save_button)
        buttons.addWidget(self.apply_button)

        right = QWidget(self.widget)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.addWidget(self.title)
        right_layout.addWidget(self.details)
        right_layout.addWidget(self.graph, 1)
        right_layout.addWidget(self._build_custom_panel())
        right_layout.addLayout(buttons)

        splitter = QSplitter(Qt.Horizontal, self.widget)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([360, 720])
        layout.addWidget(splitter, 1)
        self._set_enabled(False)

    # -- custom AutoEQ panel ---------------------------------------------
    def _spin(self, low, high, value, decimals=0, step=1.0, suffix=""):
        box = QDoubleSpinBox(self.widget)
        box.setRange(low, high)
        box.setDecimals(decimals)
        box.setSingleStep(step)
        box.setValue(value)
        box.setSuffix(suffix)
        box.setFixedWidth(92)
        box.setKeyboardTracking(False)
        return box

    def _build_custom_panel(self) -> QWidget:
        panel = QWidget(self.widget)
        grid = QGridLayout(panel)
        grid.setContentsMargins(0, 6, 0, 6)
        grid.setHorizontalSpacing(8)
        grid.setVerticalSpacing(6)
        heading = QLabel("CUSTOM AUTOEQ", panel)
        heading.setObjectName("sectionLabel")
        grid.addWidget(heading, 0, 0, 1, 6)

        self.f_low = self._spin(10, 20000, 20, 0, 10, " Hz")
        self.f_high = self._spin(100, 22000, 16000, 0, 500, " Hz")
        self.g_low = self._spin(-30, 0, -12, 1, 0.5, " dB")
        self.g_high = self._spin(0, 30, 12, 1, 0.5, " dB")
        self.q_low = self._spin(0.1, 10, 0.5, 2, 0.1)
        self.q_high = self._spin(0.1, 20, 2.0, 2, 0.1)
        self.filter_count = QSpinBox(panel)
        self.filter_count.setRange(1, 30)
        self.filter_count.setValue(10)
        self.filter_count.setFixedWidth(70)
        for row, (label, low, high) in enumerate((
            ("Frequency range", self.f_low, self.f_high),
            ("Gain range", self.g_low, self.g_high),
            ("Q range", self.q_low, self.q_high),
        ), start=1):
            grid.addWidget(QLabel(label, panel), row, 0)
            grid.addWidget(low, row, 1)
            grid.addWidget(QLabel("to", panel), row, 2)
            grid.addWidget(high, row, 3)

        self.target_combo = QComboBox(panel)
        self.target_combo.addItem("Profile's own target", "profile")
        self.target_combo.addItem("Flat", "flat")
        self.target_combo.addItem("Load target curve…", "file")
        self.target_combo.activated.connect(self._target_chosen)
        measure_button = QPushButton("Load measurement…", panel)
        measure_button.setToolTip("A frequency-response CSV/TXT (REW, AutoEQ, squig.link downloads)")
        measure_button.clicked.connect(self._load_measurement)
        self.run_button = QPushButton("Run AutoEQ", panel)
        self.run_button.setObjectName("primary")
        self.run_button.clicked.connect(self.run_custom)
        self.custom_status = QLabel("Select an online profile or load a measurement.", panel)
        self.custom_status.setObjectName("subtitle")
        self.custom_status.setWordWrap(True)

        grid.addWidget(QLabel("Filters", panel), 1, 4)
        grid.addWidget(self.filter_count, 1, 5)
        grid.addWidget(QLabel("Target", panel), 2, 4)
        grid.addWidget(self.target_combo, 2, 5)
        grid.addWidget(measure_button, 3, 4, 1, 2)
        grid.addWidget(self.custom_status, 4, 0, 1, 4)
        grid.addWidget(self.run_button, 4, 4, 1, 2)
        grid.setColumnStretch(6, 1)
        return panel

    def limits(self) -> fit.FitLimits:
        return fit.FitLimits(
            f_low=min(self.f_low.value(), self.f_high.value()),
            f_high=max(self.f_low.value(), self.f_high.value()),
            gain_min=self.g_low.value(), gain_max=self.g_high.value(),
            q_min=min(self.q_low.value(), self.q_high.value()),
            q_max=max(self.q_low.value(), self.q_high.value()),
            filters=self.filter_count.value(),
        )

    # -- sources and search ----------------------------------------------
    def _set_enabled(self, enabled: bool) -> None:
        for widget in (self.apply_button, self.save_button, self.voicing):
            widget.setEnabled(enabled)

    def mode(self) -> str:
        return self.source.currentData()

    def ensure_loaded(self) -> autoeq.Catalogue:
        """Peace's installed catalogue (the command palette searches it)."""
        if self.catalogue is None:
            self.catalogue = autoeq.Catalogue.load(self.window.config_dir)
            if self.mode() == INSTALLED:
                self._run_search()
        return self.catalogue

    def activate(self) -> None:
        """The page became visible: load the current source once."""
        if self.mode() == ONLINE and self.profiles is None:
            self._load_source()
        elif self.mode() == INSTALLED:
            self.ensure_loaded()
            self._run_search()

    def _load_source(self, refresh: bool = False) -> None:
        self.results.clear()
        if self.mode() == INSTALLED:
            self.ensure_loaded()
            self._run_search()
            return
        if self.profiles is not None and not refresh:
            self._run_search()
            return
        self.count.setText("Downloading AutoEQ's index (about 1 MB, once a week)…")
        _start(self, lambda: autoeq_online.load_index(refresh), self._index_loaded)

    def _index_loaded(self, profiles, error) -> None:
        if error is not None:
            self.count.setText(f"Could not reach AutoEQ's library on GitHub: {error}. "
                               "Switch to the installed databases to work offline.")
            return
        self.profiles = profiles
        if self.mode() == ONLINE:
            self._run_search()

    def _run_search(self) -> None:
        self.results.clear()
        query = self.search.text()
        if self.mode() == INSTALLED:
            catalogue = self.ensure_loaded()
            if not catalogue.sources:
                self.count.setText("No AutoEQ databases in the config folder. They ship with "
                                   "Peace; use the online library instead.")
                return
            hits = catalogue.search(query, limit=300)
            for name in hits:
                item = QListWidgetItem(name)
                item.setData(Qt.UserRole, (INSTALLED, name))
                self.results.addItem(item)
            total = len(catalogue)
        else:
            if self.profiles is None:
                return
            hits = autoeq_online.search(self.profiles, query, limit=300)
            for profile in hits:
                item = QListWidgetItem(profile.label)
                item.setData(Qt.UserRole, (ONLINE, profile))
                self.results.addItem(item)
            total = len(self.profiles)
        shown = f"{len(hits)} shown" if len(hits) == 300 else f"{len(hits)} match"
        self.count.setText(f"{total:,} profiles · {shown}")

    def select(self, name: str) -> None:
        self.source.setCurrentIndex(self.source.findData(INSTALLED))
        self.ensure_loaded()
        self.search.setText(name)
        self._run_search()
        matches = self.results.findItems(name, Qt.MatchExactly)
        if matches:
            self.results.setCurrentItem(matches[0])

    # -- selection ---------------------------------------------------------
    def _on_selected(self, current, _previous) -> None:
        if current is None:
            return
        kind, value = current.data(Qt.UserRole)
        self.measurement = None
        if kind == INSTALLED:
            model = self.catalogue.get(value)
            _db_preamp, bands = model.decode()
            self.result = (model.name, autoeq.bands_text(bands), f"{model.source} (Peace)")
            self.custom_status.setText("Installed databases carry no measurement: load one, "
                                       "or use the online library, to run a custom AutoEQ.")
            self._show_result()
            return
        profile = value
        self.title.setText(profile.name)
        self.details.setText(f"Fetching {profile.source}'s profile…")
        self._set_enabled(False)
        _start(self, lambda: (autoeq_online.parametric_eq(profile), autoeq_online.curves(profile)),
               lambda result, error, p=profile: self._profile_loaded(p, result, error))

    def _profile_loaded(self, profile, result, error) -> None:
        item = self.results.currentItem()
        if item is None or item.data(Qt.UserRole)[1] != profile:
            return  # the user moved on
        if error is not None:
            self.details.setText(f"Could not fetch this profile: {error}")
            return
        text, (freqs, raw, target) = result
        source = f"{profile.source}" + (f" on {profile.rig}" if profile.rig else "") + " via AutoEQ"
        self.result = (profile.name, text, source)
        self.measurement = (freqs, raw, target, f"{profile.source}'s measurement")
        self.custom_status.setText(f"Ready: {profile.source}'s measurement of {profile.name}.")
        self._show_result()

    # -- result, preview, actions -------------------------------------------
    def _final_text(self) -> tuple[str, str] | None:
        """(title, preset text) with the chosen voicing stacked and a safe preamp."""
        if self.result is None:
            return None
        title, text, source = self.result
        filters = [l for l in parse_config(text) if l.key == "filter" and l.enabled]
        voicing = self.voicing.currentData()
        if voicing:
            title += f" - {voicing}"
            filters += parse_config(autoeq.bands_text(autoeq.load_voicing(voicing)))
        preamp, peak = analysis.auto_preamp(filters)
        out = [f"# {title}", f"# From {source}.",
               f"# Preamp {preamp:.1f} dB cancels the chain's peak of {peak:+.1f} dB.", "",
               f"Preamp: {preamp:.1f} dB"]
        for number, line in enumerate(filters, 1):
            line.index = number
            out.append(line.to_text())
        return title, "\n".join(out) + "\n"

    def _show_result(self) -> None:
        final = self._final_text()
        self._set_enabled(final is not None)
        if final is None:
            return
        title, text = final
        lines = parse_config(text)
        peak = _preview(lines, self.graph)
        if self.measurement is not None:
            freqs, raw, target, _desc = self.measurement
            grid = self.graph.freqs
            needed = fit.normalise(
                [t - m for t, m in zip(fit.resample(freqs, target, grid), fit.resample(freqs, raw, grid))], grid)
            preamp = next((l.gain for l in lines if l.key == "preamp"), 0.0)
            self.graph.overlays = [Overlay("Needed (target - measurement)", [v + preamp for v in needed], "#fbbf24")]
        else:
            self.graph.overlays = []
        self.graph.update()
        filters = sum(1 for l in lines if l.key == "filter")
        preamp = next((l.gain for l in lines if l.key == "preamp"), 0.0)
        self.title.setText(title)
        self.details.setText(f"{filters} filters · {self.result[2]} · preamp {preamp:+.1f} dB · peak {peak:+.1f} dB")

    def _load_measurement(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self.window, "Load a measurement", self.window.config_dir,
            "Curves (*.csv *.txt *.frd);;All files (*.*)")
        if not path:
            return
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            points = curves.parse_curve(handle.read())
        if len(points) < 10:
            QMessageBox.warning(self.window, "Measurement", "No frequency/dB pairs found in that file.")
            return
        freqs, values = [p[0] for p in points], [p[1] for p in points]
        name = os.path.splitext(os.path.basename(path))[0]
        self.measurement = (freqs, values, [0.0] * len(values), name)
        if self.target_combo.currentData() == "profile":
            self.target_combo.setCurrentIndex(self.target_combo.findData("flat"))
        self.custom_status.setText(f"Ready: {name}. Pick a target and run AutoEQ.")

    def _target_chosen(self) -> None:
        if self.target_combo.currentData() != "file":
            return
        path, _ = QFileDialog.getOpenFileName(
            self.window, "Target curve", self.window.config_dir,
            "Curves (*.csv *.txt *.frd);;All files (*.*)")
        if not path:
            self.target_combo.setCurrentIndex(0)
            return
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            points = curves.parse_curve(handle.read())
        self.custom_target = ([p[0] for p in points], [p[1] for p in points],
                              os.path.splitext(os.path.basename(path))[0])

    def run_custom(self) -> None:
        if self.measurement is None:
            QMessageBox.information(self.window, "Custom AutoEQ",
                                    "Select a profile in the online library, or load a measurement first.")
            return
        freqs, raw, own_target, description = self.measurement
        choice = self.target_combo.currentData()
        if choice == "file" and self.custom_target is not None:
            t_freqs, t_values, t_name = self.custom_target
            target = fit.resample(t_freqs, t_values, freqs)
            target_name = t_name
        elif choice == "flat" or not any(own_target):
            target, target_name = [0.0] * len(freqs), "flat"
        else:
            target, target_name = own_target, "the profile's target"
        limits = self.limits()
        self.run_button.setEnabled(False)
        self.custom_status.setText("Fitting…")
        _start(self, lambda: fit.fit(freqs, raw, target, limits),
               lambda result, error: self._fitted(result, error, limits, description, target_name))

    def _fitted(self, result, error, limits, description, target_name) -> None:
        self.run_button.setEnabled(True)
        if error is not None:
            self.custom_status.setText(f"AutoEQ failed: {error}")
            return
        filters, grid, rest = result
        band = [r for g, r in zip(grid, rest) if limits.f_low <= g <= limits.f_high]
        rms = (sum(x * x for x in band) / len(band)) ** 0.5 if band else 0.0
        base = self.result[0] if self.result else description
        title = f"{base} (custom {limits.f_low:g}-{limits.f_high:g} Hz)"
        source = (f"{description}, towards {target_name}; {limits.f_low:g}-{limits.f_high:g} Hz, "
                  f"gain {limits.gain_min:g}..{limits.gain_max:g} dB, Q {limits.q_min:g}-{limits.q_max:g}")
        self.result = (title, autoeq.bands_text([(f.filter_type, f.fc, f.gain, f.q) for f in filters]), source)
        self.custom_status.setText(f"{len(filters)} filters, remaining error {rms:.1f} dB RMS inside the range.")
        self._show_result()

    def apply(self) -> None:
        final = self._final_text()
        if final is None:
            return
        title, text = final
        self.window.take_backup()
        self.window.replace_lines(parse_config(text), f"Applied {title}")
        self.window.show_page("editor")

    def save(self) -> None:
        final = self._final_text()
        if final is None:
            return
        path = write_preset(self.window, *final)
        if path:
            self.window.statusBar().showMessage(f"Saved preset {path}", 8000)
            self.window.library_page.refresh()


# ---------------------------------------------------------------------------
# Library
# ---------------------------------------------------------------------------
class LibraryPage:
    """Presets in the config folder plus the bundled voicings."""

    def __init__(self, window) -> None:
        self.window = window
        self.widget, layout = _page(window)
        layout.addWidget(_heading(
            self.widget, "Preset library",
            "Load a preset, compare it on the graph, or add it as a layer: a layer is "
            "an Include line, so a headphone correction and a voicing can be stacked "
            "and switched on and off independently in the chain.",
        ))

        self.list = QListWidget(self.widget)
        self.list.currentItemChanged.connect(self._on_selected)
        self.list.itemActivated.connect(lambda _item: self.load())
        self.graph = ResponseGraph(self.widget)
        self.graph.setMinimumHeight(200)
        self.text = QPlainTextEdit(self.widget)
        self.text.setReadOnly(True)
        self.text.setMaximumHeight(160)
        self.text.setPlaceholderText("Select a preset or voicing to preview its curve and its lines.")

        self.load_button = QPushButton("Load into editor", self.widget)
        self.load_button.setObjectName("primary")
        self.load_button.clicked.connect(self.load)
        self.layer_button = QPushButton("Add as layer", self.widget)
        self.layer_button.setToolTip("Append an Include line for this preset")
        self.layer_button.clicked.connect(self.add_layer)
        self.compare_button = QPushButton("Compare on graph", self.widget)
        self.compare_button.clicked.connect(self.compare)
        folder_button = QPushButton("Open folder", self.widget)
        folder_button.clicked.connect(self.open_folder)
        refresh_button = QPushButton("Refresh", self.widget)
        refresh_button.clicked.connect(self.refresh)
        save_button = QPushButton("Save current as preset…", self.widget)
        save_button.setToolTip("Save what is in the editor now as a preset file")
        save_button.clicked.connect(lambda: self.window.save_as_preset())

        buttons = QHBoxLayout()
        for button in (folder_button, refresh_button, save_button):
            buttons.addWidget(button)
        buttons.addStretch(1)
        for button in (self.compare_button, self.layer_button, self.load_button):
            buttons.addWidget(button)

        right = QWidget(self.widget)
        right_layout = QVBoxLayout(right)
        right_layout.setContentsMargins(8, 0, 0, 0)
        right_layout.addWidget(self.graph, 1)
        right_layout.addWidget(self.text)
        right_layout.addLayout(buttons)

        splitter = QSplitter(Qt.Horizontal, self.widget)
        splitter.addWidget(self.list)
        splitter.addWidget(right)
        splitter.setSizes([320, 760])
        layout.addWidget(splitter, 1)
        self.refresh()

    def presets_folder(self) -> str:
        return os.path.join(self.window.config_dir, "Presets")

    def refresh(self) -> None:
        self.list.clear()
        self._section("PRESETS")
        folder = self.presets_folder()
        try:
            names = sorted(n for n in os.listdir(folder) if n.lower().endswith(".txt"))
        except OSError:
            names = []
        for name in names:
            self._entry(name[:-4], os.path.join(folder, name), "preset")
        if not names:
            self._section("   (no presets yet: use Save as preset, or save one from AutoEQ)")
        self._section("VOICINGS")
        for name in autoeq.voicing_names():
            self._entry(name, os.path.join(autoeq.voicing_dir(), f"{name}.txt"), "voicing")
        self._update_buttons()

    def _section(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setFlags(Qt.NoItemFlags)
        item.setForeground(QColor(self.window.current_theme.text_muted))
        if text.isupper():  # a heading, not the empty-folder hint
            font = item.font()
            font.setPointSizeF(max(7.0, font.pointSizeF() - 1.5))
            font.setBold(True)
            item.setFont(font)
        self.list.addItem(item)

    def _entry(self, label: str, path: str, kind: str) -> None:
        item = QListWidgetItem(label)
        item.setData(Qt.UserRole, (path, kind))
        self.list.addItem(item)

    def _current(self) -> tuple[str, str] | None:
        item = self.list.currentItem()
        return item.data(Qt.UserRole) if item is not None else None

    def _read(self, path: str) -> str:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            return handle.read()

    def _update_buttons(self) -> None:
        enabled = self._current() is not None
        for button in (self.load_button, self.layer_button, self.compare_button):
            button.setEnabled(enabled)

    def _on_selected(self, _current, _previous) -> None:
        self._update_buttons()
        current = self._current()
        if current is None:
            return
        path, _kind = current
        try:
            text = self._read(path)
        except OSError as error:
            self.text.setPlainText(f"(cannot read: {error})")
            return
        self.text.setPlainText(text)
        _preview(parse_config(text), self.graph, os.path.dirname(path))

    def load(self) -> None:
        current = self._current()
        if current is not None:
            self.window.load_preset_path(current[0])
            self.window.show_page("editor")

    def add_layer(self) -> None:
        current = self._current()
        if current is None:
            return
        path, kind = current
        if kind == "voicing":
            # Equalizer APO must be able to read the file: copy the bundled
            # voicing next to the user's presets.
            folder = os.path.join(self.presets_folder(), "Voicings")
            os.makedirs(folder, exist_ok=True)
            target = os.path.join(folder, os.path.basename(path))
            if not os.path.exists(target):
                shutil.copyfile(path, target)
            path = target
        try:
            relative = os.path.relpath(path, self.window.config_dir)
        except ValueError:
            relative = path
        self.window.append_lines([IncludeLine(relative)])
        self.window.statusBar().showMessage(
            f"Added {os.path.basename(path)} as a layer. Run Auto preamp if the stack clips.",
            8000,
        )
        self.window.show_page("editor")

    def compare(self) -> None:
        current = self._current()
        if current is None:
            return
        path, _kind = current
        self.window.analysis.add_config_overlay(
            os.path.splitext(os.path.basename(path))[0],
            parse_config(self._read(path)), os.path.dirname(path),
        )
        self.window.show_page("editor")

    def open_folder(self) -> None:
        folder = self.presets_folder()
        os.makedirs(folder, exist_ok=True)
        QDesktopServices.openUrl(QUrl.fromLocalFile(folder))


# ---------------------------------------------------------------------------
# Devices
# ---------------------------------------------------------------------------
def read_profiles(lines) -> dict[str, str]:
    """Device pattern -> Include path from the managed block."""
    profiles: dict[str, str] = {}
    inside = False
    device = None
    for line in lines:
        if isinstance(line, CommentLine) and line.text.strip() == PROFILE_START:
            inside = True
        elif isinstance(line, CommentLine) and line.text.strip() == PROFILE_END:
            break
        elif inside and isinstance(line, DeviceLine):
            device = line.patterns.strip()
        elif inside and isinstance(line, IncludeLine) and device and device != "all":
            profiles[device] = line.path
    return profiles


def write_profiles(lines, profiles: list[tuple[str, str]]) -> list:
    """`lines` with the managed block replaced by `profiles` (pattern, include)."""
    out = []
    inside = False
    for line in lines:
        if isinstance(line, CommentLine) and line.text.strip() == PROFILE_START:
            inside = True
            continue
        if isinstance(line, CommentLine) and line.text.strip() == PROFILE_END:
            inside = False
            continue
        if not inside:
            out.append(line)
    if profiles:
        out.append(CommentLine(PROFILE_START))
        for pattern, include in profiles:
            out.append(DeviceLine(pattern))
            out.append(IncludeLine(include))
        out.append(DeviceLine("all"))
        out.append(CommentLine(PROFILE_END))
    return out


class DevicesPage:
    """APO installation per device, and a preset per device."""

    def __init__(self, window) -> None:
        from .deviceselectordialog import DEVICES_SUBTITLE, DeviceSelectorDialog

        self.window = window
        self.widget, layout = _page(window)

        layout.addWidget(_heading(self.widget, "Devices", DEVICES_SUBTITLE))
        self.manager = DeviceSelectorDialog(window)
        self.manager.setParent(self.widget)
        self.manager.setWindowFlags(Qt.Widget)
        self.manager.close_btn.hide()
        self.manager.header.hide()
        self.manager.layout().setContentsMargins(0, 0, 0, 0)
        self.manager.refresh_btn.clicked.connect(self.refresh_profiles)

        heading = QLabel("PRESET PER DEVICE", self.widget)
        heading.setObjectName("sectionLabel")
        note = QLabel(
            "Choose a preset for each playback device. The editor writes Device and "
            "Include lines at the end of the configuration, so switching from "
            "headphones to speakers switches the EQ automatically.", self.widget,
        )
        note.setObjectName("subtitle")
        note.setWordWrap(True)

        self.table = QTableWidget(0, 2, self.widget)
        self.table.setHorizontalHeaderLabels(["Device", "Preset"])
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.Stretch)
        self.table.verticalHeader().hide()
        self.table.setMinimumHeight(140)

        write_button = QPushButton("Write device profiles", self.widget)
        write_button.setObjectName("primary")
        write_button.clicked.connect(self.write)
        row = QHBoxLayout()
        row.addWidget(note, 1)
        row.addWidget(write_button)

        layout.addWidget(self.manager, 3)
        layout.addWidget(heading)
        layout.addLayout(row)
        layout.addWidget(self.table, 2)
        self._devices: list = []
        self.refresh_profiles()

    def refresh_profiles(self) -> None:
        self._devices = [
            d for d in devices.list_devices("Render", include_unplugged=False) if d.apo_installed
        ]
        existing = read_profiles(self.window.lines)
        presets = self._preset_choices()
        self.table.setRowCount(len(self._devices))
        for row, device in enumerate(self._devices):
            item = QTableWidgetItem(device.display_name)
            item.setFlags(Qt.ItemIsEnabled)
            self.table.setItem(row, 0, item)
            combo = QComboBox(self.table)
            combo.addItem("— same as everything else —", None)
            for label, relative in presets:
                combo.addItem(label, relative)
            current = existing.get(devices.format_device_directive(device))
            if current is not None:
                index = combo.findData(current)
                if index < 0:
                    combo.addItem(current, current)
                    index = combo.count() - 1
                combo.setCurrentIndex(index)
            self.table.setCellWidget(row, 1, combo)

    def _preset_choices(self) -> list[tuple[str, str]]:
        folder = os.path.join(self.window.config_dir, "Presets")
        choices = []
        for root, _dirs, files in os.walk(folder):
            for name in sorted(files):
                if name.lower().endswith(".txt"):
                    path = os.path.join(root, name)
                    relative = os.path.relpath(path, self.window.config_dir)
                    choices.append((os.path.relpath(path, folder)[:-4], relative))
        return sorted(choices)

    def write(self) -> None:
        profiles = []
        for row, device in enumerate(self._devices):
            combo = self.table.cellWidget(row, 1)
            if combo is not None and combo.currentData():
                profiles.append((devices.format_device_directive(device), combo.currentData()))
        self.window.take_backup()
        self.window.replace_lines(
            write_profiles(self.window.lines, profiles),
            f"Wrote {len(profiles)} device profile(s)",
        )


# ---------------------------------------------------------------------------
# Health
# ---------------------------------------------------------------------------
class _HealthSignals(QObject):
    done = Signal(list)


class _HealthRun(QRunnable):
    """Registry scans and IR transforms can take a moment: off the UI thread."""

    def __init__(self, path: str, signals: _HealthSignals) -> None:
        super().__init__()
        self.path = path
        self.signals = signals

    def run(self) -> None:
        try:
            findings = health.run_all(self.path)
        except Exception as error:  # a check must never take the editor down
            findings = [health.Finding(health.ERROR, "Health check failed", str(error))]
        try:
            self.signals.done.emit(findings)
        except RuntimeError:
            pass  # the editor closed while the checks ran


class HealthPage:
    """Why audio might not be processed, with a fix for each problem."""

    def __init__(self, window) -> None:
        self.window = window
        self.findings: list = []
        self.widget, layout = _page(window)
        layout.addWidget(_heading(
            self.widget, "Health check",
            "Equalizer APO fails silently: a moved install folder, a device without the "
            "APO, or a clipping preamp all just sound wrong. These checks look for each.",
        ))
        self.list = QListWidget(self.widget)
        self.list.setWordWrap(True)
        self.list.setSpacing(3)
        self.status = QLabel("", self.widget)
        self.status.setObjectName("subtitle")
        run_button = QPushButton("Run checks again", self.widget)
        run_button.clicked.connect(self.run)
        row = QHBoxLayout()
        row.addWidget(self.status, 1)
        row.addWidget(run_button)
        layout.addWidget(self.list, 1)
        layout.addLayout(row)

        self._signals = _HealthSignals(self.widget)
        self._signals.done.connect(self._show)
        self._running = False

    def run(self) -> None:
        if self._running or not self.window.path:
            return
        self._running = True
        self.status.setText("Checking…")
        QThreadPool.globalInstance().start(_HealthRun(self.window.path, self._signals))

    def _show(self, findings: list) -> None:
        self._running = False
        self.findings = findings
        theme = self.window.current_theme
        colours = {health.OK: theme.good, health.WARNING: theme.warn, health.ERROR: theme.danger}
        marks = {health.OK: "✓", health.WARNING: "!", health.ERROR: "✕"}
        order = {health.ERROR: 0, health.WARNING: 1, health.OK: 2}
        self.list.clear()
        for finding in sorted(findings, key=lambda f: order[f.level]):
            text = f"{marks[finding.level]}  {finding.title}"
            if finding.detail:
                text += f"\n      {finding.detail}"
            if finding.fix:
                text += f"\n      → {finding.fix}"
            item = QListWidgetItem(text)
            item.setForeground(QColor(colours[finding.level]))
            self.list.addItem(item)
        worst = health.worst_level(findings)
        problems = sum(1 for f in findings if f.level != health.OK)
        self.status.setText(
            "Everything checks out." if not problems else f"{problems} thing(s) need attention."
        )
        self.window.set_health_badge(None if worst == health.OK else colours[worst])
