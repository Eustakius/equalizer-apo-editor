"""Sidebar pages besides the editor: AutoEQ, Library, Devices, Health."""

from __future__ import annotations

import os
import shutil

from PySide6.QtCore import QObject, QRunnable, Qt, QThreadPool, QTimer, QUrl, Signal
from PySide6.QtGui import QColor, QDesktopServices
from PySide6.QtWidgets import (
    QComboBox,
    QHBoxLayout,
    QHeaderView,
    QLabel,
    QLineEdit,
    QListWidget,
    QListWidgetItem,
    QMessageBox,
    QPlainTextEdit,
    QPushButton,
    QSplitter,
    QTableWidget,
    QTableWidgetItem,
    QVBoxLayout,
    QWidget,
)

from .. import autoeq, devices, health
from ..config.model import CommentLine, DeviceLine, IncludeLine
from ..config.parser import parse_config
from ..dsp import analysis
from .analysispanel import ResponseGraph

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
    response = analysis.compute_response(
        lines, freqs, channels=["L"], base_dir=base_dir, compute_ir=True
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
class AutoEqPage:
    """Search the headphone databases Peace installs and apply a correction."""

    def __init__(self, window) -> None:
        self.window = window
        self.catalogue: autoeq.Catalogue | None = None
        self.widget, layout = _page(window)
        layout.addWidget(_heading(
            self.widget, "AutoEQ headphone correction",
            "Measured corrections for thousands of headphones, from the AutoEQ and OPRA "
            "databases Peace installs. Pick your model, optionally stack a voicing, "
            "then apply it or save it as a preset. The preamp is recomputed so the "
            "result never clips.",
        ))

        self.search = QLineEdit(self.widget)
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Search headphones, e.g. hd 600")
        self.search.setClearButtonEnabled(True)
        self.results = QListWidget(self.widget)
        self.results.currentItemChanged.connect(self._on_selected)
        self.results.itemActivated.connect(lambda _item: self.apply())
        self.count = QLabel("", self.widget)
        self.count.setObjectName("subtitle")

        self._debounce = QTimer(self.widget)
        self._debounce.setSingleShot(True)
        self._debounce.setInterval(120)
        self._debounce.timeout.connect(self._run_search)
        self.search.textChanged.connect(lambda _t: self._debounce.start())

        left = QWidget(self.widget)
        left_layout = QVBoxLayout(left)
        left_layout.setContentsMargins(0, 0, 0, 0)
        left_layout.addWidget(self.search)
        left_layout.addWidget(self.results, 1)
        left_layout.addWidget(self.count)

        self.title = QLabel("Select a model", self.widget)
        self.title.setObjectName("title")
        self.details = QLabel("", self.widget)
        self.details.setObjectName("subtitle")
        self.details.setWordWrap(True)
        self.voicing = QComboBox(self.widget)
        self.voicing.addItem("No voicing (plain correction)", None)
        for name in autoeq.voicing_names():
            self.voicing.addItem(name, name)
        self.voicing.currentIndexChanged.connect(lambda _i: self._update_preview())
        self.graph = ResponseGraph(self.widget)
        self.graph.setMinimumHeight(220)

        self.apply_button = QPushButton("Apply to configuration", self.widget)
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
        right_layout.addLayout(buttons)

        splitter = QSplitter(Qt.Horizontal, self.widget)
        splitter.addWidget(left)
        splitter.addWidget(right)
        splitter.setSizes([380, 700])
        layout.addWidget(splitter, 1)
        self._set_enabled(False)

    def _set_enabled(self, enabled: bool) -> None:
        for widget in (self.apply_button, self.save_button, self.voicing):
            widget.setEnabled(enabled)

    def ensure_loaded(self) -> autoeq.Catalogue:
        if self.catalogue is None:
            self.catalogue = autoeq.Catalogue.load(self.window.config_dir)
            if not self.catalogue.sources:
                self.count.setText(
                    "No AutoEQ databases in the config folder. They ship with Peace: "
                    "install Peace to get them."
                )
            self._run_search()
        return self.catalogue

    def _run_search(self) -> None:
        catalogue = self.ensure_loaded()
        hits = catalogue.search(self.search.text(), limit=300)
        self.results.clear()
        self.results.addItems(hits)
        if catalogue.sources:
            shown = f"{len(hits)} shown" if len(hits) == 300 else f"{len(hits)} match"
            self.count.setText(f"{len(catalogue):,} models · {shown}")

    def select(self, name: str) -> None:
        self.ensure_loaded()
        self.search.setText(name)
        self._run_search()
        matches = self.results.findItems(name, Qt.MatchExactly)
        if matches:
            self.results.setCurrentItem(matches[0])

    def _model(self) -> autoeq.Model | None:
        item = self.results.currentItem()
        if item is None or self.catalogue is None:
            return None
        return self.catalogue.get(item.text())

    def _on_selected(self, _current, _previous) -> None:
        self._update_preview()

    def _built(self) -> tuple[str, str] | None:
        model = self._model()
        if model is None:
            return None
        return autoeq.build_preset(model, self.voicing.currentData())

    def _update_preview(self) -> None:
        built = self._built()
        self._set_enabled(built is not None)
        if built is None:
            return
        title, text = built
        model = self._model()
        _db_preamp, bands = model.decode()
        lines = parse_config(text)
        peak = _preview(lines, self.graph)
        preamp = next((l.gain for l in lines if l.key == "preamp"), 0.0)
        self.title.setText(title)
        self.details.setText(
            f"{len(bands)} filters from {model.source} · preamp {preamp:+.1f} dB · "
            f"peak {peak:+.1f} dB"
        )

    def apply(self) -> None:
        built = self._built()
        if built is None:
            return
        title, text = built
        self.window.take_backup()
        self.window.replace_lines(parse_config(text), f"Applied {title}")
        self.window.show_page("editor")

    def save(self) -> None:
        built = self._built()
        if built is None:
            return
        path = write_preset(self.window, *built)
        if path:
            self.window.statusBar().showMessage(f"Saved {path}", 6000)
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

        self.load_button = QPushButton("Load into configuration", self.widget)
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

        buttons = QHBoxLayout()
        for button in (folder_button, refresh_button):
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
            self._section("   (no presets yet: save one from AutoEQ or File ▸ Save as)")
        self._section("VOICINGS")
        for name in autoeq.voicing_names():
            self._entry(name, os.path.join(autoeq.voicing_dir(), f"{name}.txt"), "voicing")
        self._update_buttons()

    def _section(self, text: str) -> None:
        item = QListWidgetItem(text)
        item.setFlags(Qt.NoItemFlags)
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
        from .deviceselectordialog import DeviceSelectorDialog

        self.window = window
        self.widget, layout = _page(window)

        self.manager = DeviceSelectorDialog(window)
        self.manager.setParent(self.widget)
        self.manager.setWindowFlags(Qt.Widget)
        self.manager.close_btn.hide()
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
        self.signals.done.emit(findings)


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
