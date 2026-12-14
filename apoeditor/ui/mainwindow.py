"""Main window: sidebar pages, response graph, processing chain and inspector."""

from __future__ import annotations

import copy
import os

from PySide6.QtCore import QFileSystemWatcher, QTimer, Qt
from PySide6.QtGui import QAction, QActionGroup, QKeySequence
from PySide6.QtWidgets import (
    QAbstractSpinBox,
    QApplication,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMainWindow,
    QMenu,
    QMessageBox,
    QSizePolicy,
    QSplitter,
    QStackedWidget,
    QSystemTrayIcon,
    QToolBar,
    QToolButton,
    QVBoxLayout,
    QWidget,
)

from .. import backup, formats, settings, share
from ..config.model import (
    FILTER_TYPES,
    LINE_TYPES,
    LINE_TYPES_BY_KEY,
    BlankLine,
    ConfigLine,
    DeviceLine,
    FilterLine,
    PreampLine,
)
from ..config.parser import parse_config, renumber_filters, serialize_config
from ..dsp import analysis as dsp_analysis
from ..dsp import curves
from ..paths import default_config_path, find_config_dir
from . import icons
from .accountpage import AccountPage
from .analysispanel import AnalysisPanel
from .chain import ChainFilter, ChainModel, ChainView
from .dialogs import BackupDialog, SettingsDialog, ShareDialog
from .pages import AutoEqPage, DevicesPage, HealthPage, LibraryPage
from .shell import CommandPalette, Inspector, PaletteEntry, Sidebar
from .tray import TrayController
from .theme import THEMES, build_stylesheet, get_theme, save_theme_preference

#: Parsing alone gets slow beyond this; the chain view itself is virtualized.
LARGE_FILE_LINES = 100_000

#: Lines that only route or annotate, left alone by Bypass.
_STRUCTURAL = {"device", "channel", "stage", "if", "elseif", "else", "endif",
               "eval", "comment", "blank"}
BYPASS_NOTE = "Bypassed by the configuration editor: turn Bypass off, or restore a backup."


class MainWindow(QMainWindow):
    def __init__(self, path: str | None = None) -> None:
        super().__init__()
        self.config_dir = find_config_dir()
        self.path: str | None = None
        self.lines: list[ConfigLine] = []
        self.selected_index: int | None = None
        self.dirty = False

        self._undo_stack: list[str] = []
        self._redo_stack: list[str] = []
        #: Serialised state as of the last committed edit.
        self._snapshot = ""

        #: Text this editor last wrote, so the file watcher ignores our own saves.
        self._last_written: str | None = None
        self._bypassed = False
        self._pre_bypass_text: str | None = None
        self._edited_while_bypassed = False
        self._quitting = False
        self.share_server: share.ShareServer | None = None
        self.tray: TrayController | None = None

        self.current_theme = get_theme()
        icons.set_theme(self.current_theme)
        self.pages: dict[str, int] = {}
        self._build_ui()

        self._instant_timer = QTimer(self)
        self._instant_timer.setSingleShot(True)
        self._instant_timer.setInterval(300)
        self._instant_timer.timeout.connect(self._instant_save)

        self._analysis_timer = QTimer(self)
        self._analysis_timer.setSingleShot(True)
        self._analysis_timer.setInterval(60)
        self._analysis_timer.timeout.connect(self._refresh_analysis)

        self.watcher = QFileSystemWatcher(self)
        self.watcher.fileChanged.connect(lambda _p: self._watch_timer.start())
        self._watch_timer = QTimer(self)
        self._watch_timer.setSingleShot(True)
        self._watch_timer.setInterval(250)
        self._watch_timer.timeout.connect(self._on_file_changed)

        self._restore_layout()
        self.load(path or default_config_path())
        self.tray = TrayController(self)
        QTimer.singleShot(1500, self.health_page.run)
        QTimer.singleShot(2500, self.account_page.reconnect)
        QTimer.singleShot(4000, lambda: self.check_for_updates(automatic=True))

    # ------------------------------------------------------------------
    # UI construction
    # ------------------------------------------------------------------
    def _action(self, text, slot, shortcut=None, icon=None, tip="", checkable=False):
        action = QAction(text, self)
        if icon is not None:
            action.setIcon(icon)
        if shortcut:
            action.setShortcut(QKeySequence(shortcut))
            action.setShortcutContext(Qt.WindowShortcut)
        action.setToolTip(f"{tip or text.replace('&', '')}"
                          + (f" ({shortcut})" if shortcut else ""))
        action.setCheckable(checkable)
        if checkable:
            action.toggled.connect(slot)
        else:
            action.triggered.connect(slot)
        self.addAction(action)
        return action

    def _build_ui(self) -> None:
        self.resize(1280, 820)
        self.setWindowIcon(icons.app_icon())
        self.setStyleSheet(build_stylesheet(self.current_theme))

        a = self._action
        self.new_action = a("&New", self.new_file, "Ctrl+N", icons.new_icon())
        self.open_action = a("&Open…", self.open_file, "Ctrl+O", icons.open_icon())
        self.save_action = a("&Save", self.save, "Ctrl+S", icons.save_icon())
        self.save_as_action = a("Save &as…", self.save_as, "Ctrl+Shift+S", icons.save_as_icon())
        self.preset_action = a(
            "&Load preset…", self.load_preset, "Ctrl+L", icons.preset_icon(),
            "Replace the configuration with a preset, keeping this file",
        )
        self.save_preset_action = a(
            "Save as &preset…", self.save_as_preset, "Ctrl+Alt+S", icons.save_as_icon(),
            "Save the current configuration as a preset in your presets folder",
        )
        self.undo_action = a("&Undo", self.undo, "Ctrl+Z", icons.undo_icon())
        self.redo_action = a("&Redo", self.redo, "Ctrl+Y", icons.redo_icon())
        self.cut_action = a("Cu&t line", self.cut_line, "Ctrl+X", icons.cut_icon())
        self.copy_action = a("&Copy line", self.copy_line, "Ctrl+C", icons.copy_icon())
        self.paste_action = a("&Paste lines", self.paste_line, "Ctrl+V", icons.paste_icon())
        self.duplicate_action = a("&Duplicate line", lambda: self._chain_command(
            "duplicate", self._current_row()), "Ctrl+D")
        self.delete_action = a("De&lete line", self.remove_selected, "Ctrl+Delete")
        self.add_filter_action = a(
            "Add &filter", lambda: self.add_line("filter"), "Ctrl+Return",
            icons.add_icon(), "Add a filter after the selected line",
        )
        self.find_action = a("&Find in chain", self._focus_search, "Ctrl+F", icons.search_icon())
        self.palette_action = a(
            "Command &palette…", self.show_palette, "Ctrl+K", icons.search_icon(),
            "Find any command, preset or headphone",
        )
        self.instant_action = a(
            "&Instant mode", self._on_instant_toggled, None, None,
            "Write every change to the file immediately so Equalizer APO applies it live",
            checkable=True,
        )
        self.instant_action.setChecked(True)
        self.graph_action = a("Show &graph", self._toggle_analysis, None, None, checkable=True)
        self.graph_action.setChecked(True)
        self.devices_action = a(
            "&Devices…", self.open_device_selector, None, icons.device_icon(),
            "Install Equalizer APO on audio devices",
        )
        self.quit_action = a("E&xit", self.close, "Ctrl+Q")
        self.auto_preamp_action = a(
            "&Auto preamp", self.auto_preamp, "Ctrl+Shift+P", None,
            "Set the preamp so the chain peaks just below 0 dB",
        )
        self.snapshot_action = a(
            "&Snapshot curve for comparison", self.snapshot_curve, "Ctrl+Shift+A", None,
            "Freeze the current curve as an overlay (A/B)",
        )
        self.overlay_curve_action = a(
            "Overlay &measurement or target...", self.overlay_curve_file, None, None,
            "Overlay a frequency-response CSV/TXT (REW, AutoEQ, Squiglink)",
        )
        self.overlay_preset_action = a(
            "Overlay a &preset...", self.overlay_preset_file, None, None,
            "Overlay another configuration's response",
        )
        self.clear_overlays_action = a("&Clear comparison", self._clear_overlays)
        self.bypass_action = a(
            "&Bypass", self.set_bypass, "Ctrl+B", icons.bypass_icon(),
            "Hear the audio without any processing (A/B). The file is restored when "
            "Bypass is turned off.",
            checkable=True,
        )
        self.import_action = a("&Import...", self.import_file, "Ctrl+I", None,
                               "Import REW, Peace, Wavelet or AutoEQ files")
        self.restore_action = a("&Restore backup...", self.restore_backup)
        self.share_action = a("S&hare to phone...", self.share_to_phone, None, None,
                              "Let APOM on your phone fetch this preset over Wi-Fi")
        self.settings_action = a("&Preferences...", self.open_settings, "Ctrl+,")
        self.reference_action = a("Configuration &reference", lambda: self._open_url(
            "https://sourceforge.net/p/equalizerapo/wiki/Configuration%20reference/"))

        self._build_menus()
        self._build_topbar()

        # -- pages ---------------------------------------------------------
        self.sidebar = Sidebar(self)
        self.stack = QStackedWidget(self)
        self.sidebar.pageChanged.connect(self.stack.setCurrentIndex)
        self.add_page("editor", "Editor", icons.eq_icon(), self._build_editor_page())
        self.library_page = LibraryPage(self)
        self.add_page("library", "Library", icons.library_icon(), self.library_page.widget,
                      "Presets and voicings")
        self.autoeq_page = AutoEqPage(self)
        self.add_page("autoeq", "AutoEQ", icons.headphones_icon(), self.autoeq_page.widget,
                      "Headphone corrections")
        self.devices_page = DevicesPage(self)
        self.add_page("devices", "Devices", icons.device_icon(), self.devices_page.widget,
                      "Equalizer APO per device, and a preset per device")
        from .. import pro

        self.measure_page = None
        if pro.available():
            from ..pro.ui import MeasurePage

            self.measure_page = MeasurePage(self)
            self.add_page("measure", "Measure", icons.measure_icon(), self.measure_page.widget,
                          "Live analyzer and microphone measurement (Pro)")
        self.health_page = HealthPage(self)
        self.add_page("health", "Health", icons.health_icon(), self.health_page.widget,
                      "Checks that Equalizer APO can actually process audio")
        self.account_page = AccountPage(self)
        self.add_page("account", "Account", icons.account_icon(), self.account_page.widget,
                      "Sign in to sync and share presets")
        self._health_colour: str | None = None
        self.sidebar.pageChanged.connect(self._on_page_changed)

        central = QWidget(self)
        layout = QHBoxLayout(central)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(self.sidebar)
        layout.addWidget(self.stack, 1)
        self.setCentralWidget(central)

        self.status_label = QLabel("", self)
        self.statusBar().addWidget(self.status_label, 1)
        self.count_label = QLabel("", self)
        self.statusBar().addPermanentWidget(self.count_label)

        self.palette = CommandPalette(self._palette_entries, self)

    def _build_menus(self) -> None:
        bar = self.menuBar()
        file_menu = bar.addMenu("&File")
        for action in (self.new_action, self.open_action, self.save_action,
                       self.save_as_action, None, self.preset_action, self.save_preset_action,
                       self.import_action):
            file_menu.addSeparator() if action is None else file_menu.addAction(action)
        export_menu = file_menu.addMenu("&Export")
        for fmt in formats.EXPORTERS:
            export_menu.addAction(f"{fmt.name}...").triggered.connect(
                lambda _c=False, f=fmt: self.export_file(f)
            )
        file_menu.addSeparator()
        file_menu.addAction(self.restore_action)
        file_menu.addAction(self.share_action)
        file_menu.addSeparator()
        file_menu.addAction(self.settings_action)
        file_menu.addAction(self.quit_action)
        self.file_menu = file_menu

        edit = bar.addMenu("&Edit")
        for action in (self.undo_action, self.redo_action, None, self.cut_action,
                       self.copy_action, self.paste_action, self.duplicate_action,
                       self.delete_action, None, self.add_filter_action):
            edit.addSeparator() if action is None else edit.addAction(action)
        add_menu = edit.addMenu("Add &line")
        self._fill_add_menu(add_menu)
        edit.addSeparator()
        edit.addAction(self.find_action)
        self.edit_menu = edit

        view = bar.addMenu("&View")
        view.addAction(self.graph_action)
        view.addAction(self.palette_action)
        compare = view.addMenu("&Compare")
        for action in (self.snapshot_action, self.overlay_curve_action,
                       self.overlay_preset_action, self.clear_overlays_action):
            compare.addAction(action)
        theme_menu = view.addMenu("&Theme")
        group = QActionGroup(self)
        for key, theme in THEMES.items():
            action = theme_menu.addAction(theme.name)
            action.setCheckable(True)
            action.setChecked(key == self.current_theme.key)
            action.triggered.connect(lambda _c=False, k=key: self.apply_theme(k))
            group.addAction(action)
        self.view_menu = view

        tools = bar.addMenu("&Tools")
        tools.addAction(self.auto_preamp_action)
        tools.addAction(self.bypass_action)
        tools.addSeparator()
        tools.addAction(self.devices_action)
        tools.addAction(self.share_action)
        self.tools_menu = tools

        self.help_menu = bar.addMenu("&Help")
        self.help_menu.addAction(self.reference_action)
        self.help_menu.addAction("Pro features...").triggered.connect(self._about_pro)
        self.help_menu.addSeparator()
        self.help_menu.addAction("Check for updates").triggered.connect(
            lambda: self.check_for_updates(automatic=False))
        self.help_menu.addAction("About").triggered.connect(self._about)

    def _fill_add_menu(self, menu: QMenu) -> None:
        for cls in LINE_TYPES:
            menu.addAction(cls.display_name).triggered.connect(
                lambda _c=False, k=cls.key: self.add_line(k)
            )

    def _build_topbar(self) -> None:
        bar = QToolBar("Main", self)
        bar.setObjectName("topbar")
        bar.setMovable(False)
        bar.setToolButtonStyle(Qt.ToolButtonIconOnly)
        self.addToolBar(bar)
        self.topbar = bar

        for action in (self.save_action, self.undo_action, self.redo_action):
            bar.addAction(action)
        bar.addSeparator()

        self.add_button = QToolButton(self)
        self.add_button.setDefaultAction(self.add_filter_action)
        self.add_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        self.add_button.setPopupMode(QToolButton.MenuButtonPopup)
        add_menu = QMenu(self)
        self._fill_add_menu(add_menu)
        self.add_button.setMenu(add_menu)
        bar.addWidget(self.add_button)
        bar.addSeparator()
        # Labelled: icon-only preset buttons were mistaken for one another.
        for action, label in ((self.preset_action, "Load preset"),
                              (self.save_preset_action, "Save as preset")):
            button = QToolButton(self)
            button.setDefaultAction(action)
            button.setText(label)
            button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
            bar.addWidget(button)

        spacer = QWidget(self)
        spacer.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        bar.addWidget(spacer)
        self.topbar_end = bar.addSeparator()

        self.bypass_button = QToolButton(self)
        self.bypass_button.setObjectName("bypass")
        self.bypass_button.setDefaultAction(self.bypass_action)
        self.bypass_button.setText("Bypass")
        self.bypass_button.setToolButtonStyle(Qt.ToolButtonTextBesideIcon)
        bar.addWidget(self.bypass_button)

        self.instant_button = QToolButton(self)
        self.instant_button.setObjectName("instant")
        self.instant_button.setDefaultAction(self.instant_action)
        self.instant_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        bar.addWidget(self.instant_button)
        self._sync_instant_button()

        self.peak_label = QLabel("Peak  —", self)
        self.peak_label.setObjectName("peakMeter")
        self.peak_label.setToolTip("Highest gain of the whole chain. Above 0 dB, loud audio clips.")
        bar.addWidget(self.peak_label)

        auto_button = QToolButton(self)
        auto_button.setDefaultAction(self.auto_preamp_action)
        auto_button.setText("Auto preamp")
        auto_button.setToolButtonStyle(Qt.ToolButtonTextOnly)
        bar.addWidget(auto_button)

        palette_button = QToolButton(self)
        palette_button.setDefaultAction(self.palette_action)
        bar.addWidget(palette_button)

    def _build_editor_page(self) -> QWidget:
        self.analysis = AnalysisPanel(self)
        self.analysis.peakChanged.connect(self._on_peak)
        self.analysis.nodeSelected.connect(self._select_row)
        self.analysis.nodeDragged.connect(self._on_node_dragged)
        self.analysis.nodeReleased.connect(self._on_node_released)
        self.analysis.nodeWheel.connect(self._on_node_wheel)
        self.analysis.nodeMenu.connect(self._on_node_menu)
        self.analysis.addRequested.connect(self._on_add_requested)
        for action in (self.snapshot_action, self.overlay_curve_action,
                       self.overlay_preset_action, self.clear_overlays_action):
            self.analysis.overlay_menu.addAction(action)
        self.analysis.overlay_menu.addSeparator()

        self._wheel_timer = QTimer(self)
        self._wheel_timer.setSingleShot(True)
        self._wheel_timer.setInterval(400)
        self._wheel_timer.timeout.connect(self._finish_live_edit)
        self._live_timer = QTimer(self)
        self._live_timer.setSingleShot(True)
        self._live_timer.setInterval(120)
        self._live_timer.timeout.connect(self._write_live)

        self.chain_model = ChainModel(self)
        self.chain_model.moveRequested.connect(self._move_rows)
        self.chain_filter = ChainFilter(self)
        self.chain_filter.setSourceModel(self.chain_model)
        self.chain_view = ChainView(self.chain_model, self.chain_filter, self.current_theme, self)
        self.chain_view.setObjectName("chain")
        self.chain_view.selectedRowChanged.connect(self._on_row_selected)
        self.chain_view.toggleRequested.connect(self._toggle_row)
        self.chain_view.command.connect(self._chain_command)

        self.search = QLineEdit(self)
        self.search.setObjectName("search")
        self.search.setPlaceholderText("Filter the chain  (Ctrl+F)")
        self.search.setClearButtonEnabled(True)
        self.search.textChanged.connect(self._on_search)

        heading = QLabel("PROCESSING CHAIN", self)
        heading.setObjectName("sectionLabel")
        chain_column = QWidget(self)
        column = QVBoxLayout(chain_column)
        column.setContentsMargins(8, 8, 4, 4)
        column.setSpacing(6)
        top = QHBoxLayout()
        top.addWidget(heading)
        top.addStretch(1)
        top.addWidget(self.search, 2)
        column.addLayout(top)
        column.addWidget(self.chain_view, 1)

        self.inspector = Inspector(self)
        self.inspector.changed.connect(self._on_line_changed)
        self.inspector.command.connect(self._on_command)

        self.lower_splitter = QSplitter(Qt.Horizontal, self)
        self.lower_splitter.addWidget(chain_column)
        self.lower_splitter.addWidget(self.inspector)
        self.lower_splitter.setStretchFactor(0, 3)
        self.lower_splitter.setStretchFactor(1, 2)
        self.lower_splitter.setSizes([700, 420])

        self.splitter = QSplitter(Qt.Vertical, self)
        self.splitter.addWidget(self.analysis)
        self.splitter.addWidget(self.lower_splitter)
        self.splitter.setStretchFactor(0, 2)
        self.splitter.setStretchFactor(1, 3)
        self.splitter.setSizes([330, 430])
        return self.splitter

    def add_page(self, key: str, label: str, icon, widget: QWidget, tip: str = "") -> int:
        index = self.sidebar.add_page(label, icon, tip)
        self.stack.addWidget(widget)
        self.pages[key] = index
        return index

    def set_health_badge(self, colour: str | None) -> None:
        """Tint the Health icon by the worst finding (None = all fine)."""
        self._health_colour = colour
        self.sidebar.set_icon(self.pages["health"], icons.health_icon(colour))
        self.sidebar.buttons[self.pages["health"]].setToolTip(
            "Checks that Equalizer APO can actually process audio"
            + ("" if colour is None else " - something needs attention")
        )

    def _on_page_changed(self, index: int) -> None:
        if index == self.pages.get("health"):
            self.health_page.run()
        elif index == self.pages.get("autoeq"):
            self.autoeq_page.activate()

    def show_page(self, key: str) -> None:
        index = self.pages.get(key)
        if index is not None:
            self.sidebar.set_current(index)
            self.stack.setCurrentIndex(index)
            self._on_page_changed(index)

    # -- layout persistence --------------------------------------------
    def _restore_layout(self) -> None:
        geometry = settings.get_bytes("window/geometry")
        if geometry is not None:
            self.restoreGeometry(geometry)
        for key, splitter in (("window/split", self.splitter),
                              ("window/lowerSplit", self.lower_splitter)):
            state = settings.get_bytes(key)
            if state is not None:
                splitter.restoreState(state)
        self.instant_action.setChecked(settings.get_bool("editor/instant", True))
        self.graph_action.setChecked(settings.get_bool("editor/graph", True))

    def _save_layout(self) -> None:
        settings.set("window/geometry", self.saveGeometry())
        settings.set("window/split", self.splitter.saveState())
        settings.set("window/lowerSplit", self.lower_splitter.saveState())
        settings.set("editor/instant", self.instant_action.isChecked())
        settings.set("editor/graph", self.graph_action.isChecked())

    # -- theme ---------------------------------------------------------
    def apply_theme(self, key: str) -> None:
        theme = get_theme(key)
        self.current_theme = theme
        icons.set_theme(theme)
        self.setStyleSheet(build_stylesheet(theme))
        self.analysis.set_theme(theme)
        self.chain_view.set_theme(theme)
        save_theme_preference(key)
        self._refresh_icons()

    def _refresh_icons(self) -> None:
        for action, icon in (
            (self.new_action, icons.new_icon), (self.open_action, icons.open_icon),
            (self.save_action, icons.save_icon), (self.save_as_action, icons.save_as_icon),
            (self.preset_action, icons.preset_icon), (self.undo_action, icons.undo_icon),
            (self.save_preset_action, icons.save_as_icon),
            (self.redo_action, icons.redo_icon), (self.cut_action, icons.cut_icon),
            (self.copy_action, icons.copy_icon), (self.paste_action, icons.paste_icon),
            (self.add_filter_action, icons.add_icon), (self.find_action, icons.search_icon),
            (self.palette_action, icons.search_icon), (self.devices_action, icons.device_icon),
        ):
            action.setIcon(icon())
        for key, icon in (("editor", icons.eq_icon), ("library", icons.library_icon),
                          ("autoeq", icons.headphones_icon), ("devices", icons.device_icon),
                          ("measure", icons.measure_icon), ("account", icons.account_icon)):
            if key in self.pages:
                self.sidebar.set_icon(self.pages[key], icon())
        self.bypass_action.setIcon(icons.bypass_icon())
        self.set_health_badge(self._health_colour)

    # ------------------------------------------------------------------
    # File handling
    # ------------------------------------------------------------------
    def load(self, path: str) -> None:
        if not os.path.isfile(path):
            self.path = path
            if path:
                self.config_dir = os.path.dirname(os.path.abspath(path))
            self.lines = [PreampLine(0.0)]
            self._reset_history()
            return

        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read()
        except OSError as error:
            QMessageBox.critical(self, "Open", f"Could not read the file:\n{error}")
            return

        line_count = text.count("\n") + 1
        if line_count > LARGE_FILE_LINES:
            answer = QMessageBox.warning(
                self,
                "Large file",
                f"{os.path.basename(path)} has {line_count:,} lines and will take a "
                "while to parse. Open it anyway?",
                QMessageBox.Yes | QMessageBox.No,
                QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return

        if _is_bypassed_text(text):
            text = self._recover_from_bypass(path, text)

        self.path = path
        self.config_dir = os.path.dirname(os.path.abspath(path))
        self.lines = parse_config(text)
        self._last_written = text
        self.take_backup()
        self._watch(path)
        self._reset_history()
        self.library_page.refresh()
        if self.autoeq_page.catalogue is not None and not self.autoeq_page.catalogue.sources:
            self.autoeq_page.catalogue = None  # retry in the new config folder

    def _recover_from_bypass(self, path: str, text: str) -> str:
        """The file is still the Bypass passthrough: the editor closed without
        turning Bypass off (a crash, a forced shutdown). Offer the version from
        just before Bypass, which set_bypass backed up, so audio is not left
        unprocessed with every filter switched off."""
        clean = None
        for candidate in backup.list_backups(path):
            try:
                with open(candidate, "r", encoding="utf-8-sig", errors="replace") as handle:
                    content = handle.read()
            except OSError:
                continue
            if not _is_bypassed_text(content):
                clean = (candidate, content)
                break
        name = os.path.basename(path)
        if clean is None:
            QMessageBox.warning(
                self, "Bypass was left on",
                f"{name} is still bypassed: every filter is switched off, so Equalizer "
                "APO is not processing audio. No backup from before Bypass was found.\n\n"
                "Switch the lines you want back on, or use File \u25b8 Restore backup.",
            )
            return text
        answer = QMessageBox.question(
            self, "Bypass was left on",
            f"{name} is still bypassed: the editor closed before Bypass was turned off, "
            "so Equalizer APO is not processing audio.\n\n"
            f"Restore the version from {backup.describe(clean[0])}, saved just before Bypass?",
            QMessageBox.Yes | QMessageBox.No, QMessageBox.Yes,
        )
        if answer != QMessageBox.Yes:
            return text
        try:
            backup.create_backup(path)
            with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
                handle.write(clean[1])
        except OSError as error:
            QMessageBox.critical(self, "Bypass was left on", f"Could not restore it:\n{error}")
            return text
        self.statusBar().showMessage(f"Restored {name} from before Bypass", 8000)
        return clean[1]

    def _reset_history(self) -> None:
        self._undo_stack.clear()
        self._redo_stack.clear()
        self._snapshot = serialize_config(self.lines)
        self.selected_index = None
        self._rebuild_list()
        self._set_dirty(False)
        self._update_undo_actions()

    def new_file(self) -> None:
        if not self._confirm_discard():
            return
        self.path = None
        self.config_dir = find_config_dir()
        self.lines = [PreampLine(0.0)]
        self._reset_history()

    def open_file(self) -> None:
        if not self._confirm_discard():
            return
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Open configuration",
            self.config_dir,
            "Configuration files (*.txt);;All files (*.*)",
        )
        if path:
            self.load(path)

    def presets_dir(self) -> str:
        presets = os.path.join(self.config_dir, "Presets")
        return presets if os.path.isdir(presets) else self.config_dir

    def load_preset(self) -> None:
        """Pull a preset's contents into the file currently being edited.

        Unlike Open, this keeps the current path, so with instant mode on the
        preset lands in config.txt and Equalizer APO applies it immediately.
        """
        path, _ = QFileDialog.getOpenFileName(
            self,
            "Load preset into the current configuration",
            self.presets_dir(),
            "Configuration files (*.txt);;All files (*.*)",
        )
        if path:
            self.load_preset_path(path)

    def load_preset_path(self, path: str) -> None:
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read()
        except OSError as error:
            QMessageBox.critical(self, "Load preset", f"Could not read it:\n{error}")
            return
        self.replace_lines(parse_config(text), f"Loaded {os.path.basename(path)}")
        self._last_preset = os.path.basename(path)
        self._last_preset_path = path
        self.account_page.preset_used(path)

    def save_as_preset(self) -> bool:
        """Save the current chain as a preset file, without touching config.txt.

        Opens in the folder the last preset was saved to (else the config's
        Presets folder) with the loaded preset's name filled in, so loading a
        preset and keeping a copy of it is two clicks.
        """
        folder = settings.get("presets/lastFolder") or os.path.join(self.config_dir, "Presets")
        if not os.path.isdir(folder):
            folder = os.path.join(self.config_dir, "Presets")
        os.makedirs(folder, exist_ok=True)
        last = getattr(self, "_last_preset_path", None)
        name = os.path.basename(last) if last else "My preset.txt"
        path, _ = QFileDialog.getSaveFileName(
            self, "Save as preset", os.path.join(folder, name),
            "Configuration files (*.txt);;All files (*.*)",
        )
        if not path:
            return False
        if not path.lower().endswith(".txt"):
            path += ".txt"
        renumber_filters(self.lines)
        try:
            with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
                handle.write(serialize_config(self.lines))
        except OSError as error:
            QMessageBox.critical(self, "Save as preset", f"Could not write the preset:\n{error}")
            return False
        settings.set("presets/lastFolder", os.path.dirname(path))
        self._last_preset_path = path
        self.library_page.refresh()
        self.account_page.preset_used(path, saved=True)
        self.statusBar().showMessage(f"Saved preset {path}", 8000)
        return True

    def replace_lines(self, lines: list[ConfigLine], message: str = "") -> None:
        """Swap the whole chain (preset, import, AutoEQ) as one undoable edit."""
        self.take_backup()
        self.lines = lines
        self.selected_index = None
        self._rebuild_list()
        self._commit()
        if message:
            target = os.path.basename(self.path) if self.path else "the configuration"
            self.statusBar().showMessage(f"{message} into {target}", 6000)

    def save(self) -> bool:
        if not self.path:
            return self.save_as()
        if self._bypassed:
            # An explicit save ends bypass: the real chain goes to disk.
            self._set_bypass_state(False)
        renumber_filters(self.lines)
        if not self._write_text(serialize_config(self.lines), report=True):
            return False
        # Renumbering can change the text, so re-baseline the undo snapshot.
        self._snapshot = serialize_config(self.lines)
        self._set_dirty(False)
        self.chain_model.refresh_all()
        self.inspector.refresh()
        if self.sender() is self.save_action:
            # A visible answer to an explicit Save, which in instant mode has
            # usually nothing new to write.
            self.statusBar().showMessage(f"Saved {self.path}", 5000)
        return True

    def save_as(self) -> bool:
        path, _ = QFileDialog.getSaveFileName(
            self,
            "Save configuration",
            self.path or os.path.join(self.config_dir, "config.txt"),
            "Configuration files (*.txt);;All files (*.*)",
        )
        if not path:
            return False
        self.path = path
        self.config_dir = os.path.dirname(os.path.abspath(path))
        if self.inspector.line_widget is not None:
            self.inspector.line_widget.config_dir = self.config_dir
        return self.save()

    def _confirm_discard(self) -> bool:
        if not self.dirty:
            return True
        answer = QMessageBox.question(
            self,
            "Unsaved changes",
            "The configuration has unsaved changes. Save them now?",
            QMessageBox.Save | QMessageBox.Discard | QMessageBox.Cancel,
            QMessageBox.Save,
        )
        if answer == QMessageBox.Cancel:
            return False
        if answer == QMessageBox.Save:
            return self.save()
        return True

    def closeEvent(self, event) -> None:  # noqa: N802
        if (not self._quitting and settings.minimize_to_tray()
                and self.tray is not None and self.tray.icon.isVisible()):
            self.hide()
            if self._bypassed:
                self.tray.icon.showMessage(
                    "Bypass is still on",
                    "Audio is not being equalized. Turn Bypass off from this icon's menu.",
                    QSystemTrayIcon.Warning,
                )
            else:
                self.tray.icon.showMessage("Still running", "The editor is in the notification area.")
            event.ignore()
            return
        self._quitting = False
        if self._bypassed:
            self.set_bypass(False)
        if self._confirm_discard():
            self._save_layout()
            if self.share_server is not None:
                self.share_server.stop()
            if self.measure_page is not None:
                self.measure_page.shutdown()
            self.account_page.shutdown()
            if self.tray is not None:
                self.tray.shutdown()
            event.accept()
        else:
            event.ignore()

    def quit(self) -> None:
        """Close for real, even when closing normally keeps the editor in the tray."""
        self._quitting = True
        self.close()

    # ------------------------------------------------------------------
    # Chain
    # ------------------------------------------------------------------
    def _rebuild_list(self) -> None:
        """The structure of `self.lines` changed: refresh view and inspector."""
        self.chain_model.set_lines(self.lines)
        if self.selected_index is not None and self.selected_index >= len(self.lines):
            self.selected_index = len(self.lines) - 1 if self.lines else None
        index = self.selected_index if self.selected_index is not None else -1
        self.chain_view.blockSignals(True)
        self.chain_view.select_source_row(index)
        self.chain_view.blockSignals(False)
        self._show_in_inspector()
        self._schedule_analysis()
        self._update_title()

    def _show_in_inspector(self) -> None:
        line = self.lines[self.selected_index] if self.selected_index is not None else None
        self.inspector.show_line(line, self.config_dir)

    def _current_row(self) -> int:
        return self.selected_index if self.selected_index is not None else -1

    def _on_row_selected(self, row: int) -> None:
        self.selected_index = row if row >= 0 else None
        self._show_in_inspector()
        self._schedule_analysis()

    def _on_search(self, text: str) -> None:
        self.chain_filter.set_text(text)
        self.chain_view.select_source_row(self._current_row())

    def _focus_search(self) -> None:
        self.show_page("editor")
        self.search.setFocus()
        self.search.selectAll()

    def _on_line_changed(self) -> None:
        """The inspector edited the selected line."""
        self.chain_model.refresh_row(self._current_row())
        self._commit()

    def _on_command(self, command: str, _widget=None) -> None:
        """A command from the inspector, about the selected line."""
        self._chain_command(command, self._current_row())

    def _toggle_row(self, row: int) -> None:
        if not 0 <= row < len(self.lines):
            return
        self.lines[row].enabled = not self.lines[row].enabled
        self.chain_model.refresh_row(row)
        if row == self.selected_index:
            self.inspector.refresh()
        self._commit()

    def _chain_command(self, command: str, row: int) -> None:
        lines = self.lines
        valid = 0 <= row < len(lines)

        if command.startswith("insert:"):
            self._insert(LINE_TYPES_BY_KEY[command.split(":", 1)[1]](), row)
            return
        if not valid:
            return
        if command == "toggle":
            self._toggle_row(row)
            return

        if command.startswith("change-type:"):
            lines[row] = LINE_TYPES_BY_KEY[command.split(":", 1)[1]]()
        elif command == "insert-above":
            lines.insert(row, BlankLine())
        elif command == "insert-below":
            lines.insert(row + 1, BlankLine())
            row += 1
        elif command == "duplicate":
            lines.insert(row + 1, copy.deepcopy(lines[row]))
            row += 1
        elif command == "remove":
            del lines[row]
            row = min(row, len(lines) - 1)
        elif command == "move-up" and row > 0:
            lines[row - 1], lines[row] = lines[row], lines[row - 1]
            row -= 1
        elif command == "move-down" and row < len(lines) - 1:
            lines[row + 1], lines[row] = lines[row], lines[row + 1]
            row += 1
        else:
            return

        self.selected_index = row if row >= 0 else None
        self._rebuild_list()
        self._commit()

    def _move_rows(self, rows: list[int], destination: int) -> None:
        """Drag and drop: move `rows` so they land before `destination`."""
        rows = [r for r in sorted(set(rows)) if 0 <= r < len(self.lines)]
        if not rows:
            return
        moving = [self.lines[r] for r in rows]
        for r in reversed(rows):
            del self.lines[r]
        destination -= sum(1 for r in rows if r < destination)
        destination = max(0, min(destination, len(self.lines)))
        self.lines[destination:destination] = moving
        self.selected_index = destination
        self._rebuild_list()
        self._commit()

    def _insert(self, line: ConfigLine, after_row: int | None = None) -> None:
        if after_row is None or after_row < 0:
            after_row = self.selected_index if self.selected_index is not None else len(self.lines) - 1
        insert_at = min(after_row + 1, len(self.lines))
        self.lines.insert(insert_at, line)
        if isinstance(line, FilterLine):
            # Number it now (not only on save) so its node and badge are right.
            renumber_filters(self.lines)
        self.selected_index = insert_at
        self._rebuild_list()
        self._commit()

    def add_line(self, key: str) -> None:
        self._insert(LINE_TYPES_BY_KEY[key]())

    def remove_selected(self) -> None:
        if self.selected_index is not None:
            self._chain_command("remove", self.selected_index)

    def insert_device_line(self, name: str, guid: str) -> None:
        """Insert a Device directive locked to the specified endpoint."""
        pattern = f'"{name}" {guid}' if name else guid
        self._insert(DeviceLine(patterns=pattern))

    def open_device_selector(self) -> None:
        """Show the Devices page (installation and per-device presets)."""
        self.devices_page.manager.refresh_devices()
        self.devices_page.refresh_profiles()
        self.show_page("devices")

    # -- clipboard -----------------------------------------------------
    def _focused_text_editor(self):
        """The line edit the user is typing in, if any.

        Cut/copy/paste act on the selected configuration line, but must not
        steal the shortcuts while a text field has focus.
        """
        widget = QApplication.focusWidget()
        if isinstance(widget, QLineEdit):
            return widget
        if isinstance(widget, QAbstractSpinBox):
            return widget.lineEdit()
        return None

    def copy_line(self) -> None:
        editor = self._focused_text_editor()
        if editor is not None and editor.hasSelectedText():
            editor.copy()
            return
        if self.selected_index is None:
            return
        QApplication.clipboard().setText(self.lines[self.selected_index].to_text())

    def cut_line(self) -> None:
        editor = self._focused_text_editor()
        if editor is not None and editor.hasSelectedText():
            editor.cut()
            return
        if self.selected_index is None:
            return
        QApplication.clipboard().setText(self.lines[self.selected_index].to_text())
        self._chain_command("remove", self.selected_index)

    def paste_line(self) -> None:
        editor = self._focused_text_editor()
        if editor is not None:
            editor.paste()
            return
        text = QApplication.clipboard().text().strip()
        if not text:
            return
        pasted = parse_config(text)
        if not pasted:
            return
        insert_at = (
            self.selected_index + 1 if self.selected_index is not None else len(self.lines)
        )
        self.lines[insert_at:insert_at] = pasted
        self.selected_index = insert_at + len(pasted) - 1
        self._rebuild_list()
        self._commit()

    # -- undo / redo ---------------------------------------------------
    def _commit(self) -> None:
        """Record the edit that was just applied and react to it.

        Undo works on whole-file snapshots: `self._snapshot` always holds the
        state before the change now being committed.
        """
        current = serialize_config(self.lines)
        if current != self._snapshot:
            self._undo_stack.append(self._snapshot)
            del self._undo_stack[:-200]
            self._redo_stack.clear()
            self._snapshot = current
            self._set_dirty(True)

        self._update_undo_actions()
        self._schedule_analysis()
        self._update_counts()
        self._update_share()
        if self.instant_action.isChecked():
            self._instant_timer.start()

    def _restore(self, text: str) -> None:
        self._snapshot = text
        self.lines = parse_config(text)
        self._rebuild_list()
        self._set_dirty(True)
        self._update_undo_actions()
        self._schedule_analysis()
        if self.instant_action.isChecked():
            self._instant_timer.start()

    def undo(self) -> None:
        if not self._undo_stack:
            return
        self._redo_stack.append(self._snapshot)
        self._restore(self._undo_stack.pop())

    def redo(self) -> None:
        if not self._redo_stack:
            return
        self._undo_stack.append(self._snapshot)
        self._restore(self._redo_stack.pop())

    def _update_undo_actions(self) -> None:
        self.undo_action.setEnabled(bool(self._undo_stack))
        self.redo_action.setEnabled(bool(self._redo_stack))

    # ------------------------------------------------------------------
    # Analysis, status, instant mode
    # ------------------------------------------------------------------
    def _toggle_analysis(self, visible: bool) -> None:
        if not hasattr(self, "analysis"):
            return  # the action is checked while the window is being built
        self.analysis.setVisible(visible)
        if visible:
            self._schedule_analysis()

    def _schedule_analysis(self) -> None:
        self._analysis_timer.start()

    def _refresh_analysis(self) -> None:
        self.analysis.set_lines(self.lines, self.selected_index, self.config_dir)

    def _on_peak(self, peak: float) -> None:
        self._last_peak = peak
        if self._bypassed:
            state, text = "bypass", "Bypassed"
        elif peak > 0.05:
            state, text = "clip", f"Peak {peak:+.1f} dB"
        elif peak > -0.25 and not self._response_is_flat():
            # Inside Auto preamp's 0.3 dB headroom. A flat chain at 0 dB is
            # unity gain, which adds nothing that could clip.
            state, text = "warn", f"Peak {peak:+.1f} dB"
        else:
            state, text = "ok", f"Peak {peak:+.1f} dB"
        self.peak_label.setText(text)
        self.peak_label.setProperty("state", state)
        self.peak_label.style().unpolish(self.peak_label)
        self.peak_label.style().polish(self.peak_label)

    def _response_is_flat(self) -> bool:
        curves = self.analysis.graph.curves.values()
        return all(not values or max(values) - min(values) < 0.05 for values in curves)

    def _sync_instant_button(self) -> None:
        on = self.instant_action.isChecked()
        self.instant_action.setIconText("Instant: on" if on else "Instant: off")

    def _on_instant_toggled(self, enabled: bool) -> None:
        self._sync_instant_button()
        if enabled and self.dirty:
            self._instant_timer.start()

    def _instant_save(self) -> None:
        if self._bypassed:
            # Held in memory; written when bypass ends.
            self._edited_while_bypassed = True
            return
        if self.path and self.instant_action.isChecked():
            self.save()

    def _set_dirty(self, dirty: bool) -> None:
        self.dirty = dirty
        self._update_title()

    def _update_title(self) -> None:
        name = os.path.basename(self.path) if self.path else "Untitled"
        marker = "*" if self.dirty else ""
        self.setWindowTitle(f"{name}{marker} - Configuration Editor")
        self.status_label.setText(self.path or "No file")
        self._update_counts()

    def _update_counts(self) -> None:
        filters = sum(1 for line in self.lines if line.key == "filter" and line.enabled)
        self.count_label.setText(f"{len(self.lines)} lines · {filters} active filters")

    # ------------------------------------------------------------------
    # Graph editing
    # ------------------------------------------------------------------
    def _select_row(self, row: int) -> None:
        self.chain_view.select_source_row(row)

    def _filter_at(self, row: int) -> FilterLine | None:
        if 0 <= row < len(self.lines) and isinstance(self.lines[row], FilterLine):
            return self.lines[row]
        return None

    def _on_node_dragged(self, row: int, fc: float, gain: float) -> None:
        line = self._filter_at(row)
        if line is None:
            return
        line.fc = round(fc, 1) if fc < 1000 else float(round(fc))
        if line.uses_gain:
            line.gain = round(gain, 1)
        self._live_edit(row)

    def _on_node_released(self, row: int) -> None:
        self._finish_live_edit()

    def _on_node_wheel(self, row: int, steps: int) -> None:
        line = self._filter_at(row)
        if line is None or not line.uses_q:
            return
        if line.bw_oct is not None:
            line.bw_oct = round(min(max(line.bw_oct * 1.12 ** -steps, 0.01), 20.0), 2)
        else:
            line.q = round(min(max(line.q * 1.12 ** steps, 0.05), 30.0), 2)
        self._live_edit(row)
        self._wheel_timer.start()

    def _live_edit(self, row: int) -> None:
        """A graph gesture changed a line: redraw now, commit when it ends."""
        self.chain_model.refresh_row(row)
        self._refresh_analysis()
        if self.instant_action.isChecked() and self.path:
            self._live_timer.start()

    def _finish_live_edit(self) -> None:
        self._live_timer.stop()
        self.inspector.refresh()
        self._commit()

    def _write_live(self) -> None:
        """Write mid-gesture so the change is audible while dragging.

        Unlike save(), this leaves the undo snapshot alone: the gesture
        becomes one undo step when it ends.
        """
        if self.path and not self._bypassed:
            self._write_text(serialize_config(self.lines))

    def _on_add_requested(self, fc: float, gain: float) -> None:
        fc = round(fc, 1) if fc < 1000 else float(round(fc))
        self._insert(FilterLine(1, "PK", fc, round(gain, 1), 1.0))

    def _on_node_menu(self, row: int, position) -> None:
        line = self._filter_at(row)
        if line is None:
            return
        menu = QMenu(self)
        types = menu.addMenu("Type")
        for code in ("PK", "LSC", "HSC", "LS", "HS", "LP", "HP", "LPQ", "HPQ", "BP", "NO", "AP"):
            action = types.addAction(f"{FILTER_TYPES[code][0]}  ({code})")
            action.setCheckable(True)
            action.setChecked(line.filter_type == code)
            action.triggered.connect(lambda _c=False, c=code: self._set_filter_type(row, c))
        menu.addAction("Enable / disable").triggered.connect(lambda: self._toggle_row(row))
        menu.addAction("Duplicate").triggered.connect(
            lambda: self._chain_command("duplicate", row))
        menu.addSeparator()
        menu.addAction("Remove").triggered.connect(lambda: self._chain_command("remove", row))
        menu.exec(position)

    def _set_filter_type(self, row: int, code: str) -> None:
        line = self._filter_at(row)
        if line is None:
            return
        line.filter_type = code
        self.chain_model.refresh_row(row)
        self.inspector.refresh()
        self._commit()

    def auto_preamp(self) -> None:
        preamp, peak = dsp_analysis.auto_preamp(
            self.lines, fs=self.analysis.rate, channels=self.analysis.channels,
            base_dir=self.config_dir,
        )
        preamp = round(preamp, 1)
        existing = [line for line in self.lines if isinstance(line, PreampLine) and line.enabled]
        if existing:
            existing[0].gain = preamp
            for extra in existing[1:]:
                extra.gain = 0.0
            row = self.lines.index(existing[0])
            self.chain_model.refresh_row(row)
            if row == self.selected_index:
                self.inspector.refresh()
            self._commit()
        else:
            self.lines.insert(0, PreampLine(preamp))
            if self.selected_index is not None:
                self.selected_index += 1
            self._rebuild_list()
            self._commit()
        self.statusBar().showMessage(
            f"Preamp set to {preamp:+.1f} dB (chain peak {peak:+.1f} dB without it)", 6000
        )

    # -- comparison overlays -------------------------------------------
    def snapshot_curve(self) -> None:
        count = len(self.analysis._overlay_sources)
        self.analysis.add_snapshot(f"Snapshot {chr(ord('A') + count % 26)}")

    def overlay_curve_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Overlay a measurement or target curve", self.config_dir,
            "Curves (*.csv *.txt *.frd);;All files (*.*)",
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                points = curves.parse_curve(handle.read())
        except OSError as error:
            QMessageBox.critical(self, "Overlay", f"Could not read it:\n{error}")
            return
        if len(points) < 2:
            QMessageBox.warning(self, "Overlay", "No frequency/dB pairs found in that file.")
            return
        self.analysis.add_curve(os.path.splitext(os.path.basename(path))[0], points)

    def overlay_preset_file(self) -> None:
        path, _ = QFileDialog.getOpenFileName(
            self, "Overlay a preset", self.presets_dir(),
            "Configuration files (*.txt);;All files (*.*)",
        )
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                lines = parse_config(handle.read())
        except OSError as error:
            QMessageBox.critical(self, "Overlay", f"Could not read it:\n{error}")
            return
        self.analysis.add_config_overlay(
            os.path.splitext(os.path.basename(path))[0], lines, os.path.dirname(path)
        )

    def _clear_overlays(self) -> None:
        self.analysis.clear_overlays()

    # ------------------------------------------------------------------
    # Disk: writing, watching, backups
    # ------------------------------------------------------------------
    def _write_text(self, text: str, report: bool = False) -> bool:
        try:
            with open(self.path, "w", encoding="utf-8", newline="\r\n") as handle:
                handle.write(text)
        except OSError as error:
            if report:
                QMessageBox.critical(self, "Save", f"Could not write the file:\n{error}")
            return False
        self._last_written = text
        return True

    def take_backup(self) -> None:
        if self.path and os.path.isfile(self.path):
            try:
                backup.create_backup(self.path)
            except OSError:
                pass

    def restore_backup(self) -> None:
        BackupDialog(self).exec()

    def _watch(self, path: str) -> None:
        if self.watcher.files():
            self.watcher.removePaths(self.watcher.files())
        if path and os.path.isfile(path):
            self.watcher.addPath(path)

    def _on_file_changed(self) -> None:
        """Another program changed the file (Peace, a text editor, a sync tool)."""
        if not self.path:
            return
        # Editors that save by replacing the file drop it from the watcher.
        self._watch(self.path)
        try:
            with open(self.path, "r", encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read()
        except OSError:
            return
        if self._last_written is not None and _same_text(text, self._last_written):
            return
        if self._bypassed:
            return
        if self.dirty:
            answer = QMessageBox.question(
                self, "File changed",
                f"{os.path.basename(self.path)} was changed by another program.\n\n"
                "Reload it and lose your unsaved edits?",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No,
            )
            if answer != QMessageBox.Yes:
                return
        selected = self.selected_index
        self.lines = parse_config(text)
        self._last_written = text
        self._reset_history()
        if selected is not None and selected < len(self.lines):
            self.selected_index = selected
            self._rebuild_list()
        self.statusBar().showMessage("Reloaded: the file was changed by another program", 6000)

    # ------------------------------------------------------------------
    # Bypass
    # ------------------------------------------------------------------
    def bypass_text(self) -> str:
        """The chain with every processing line switched off."""
        lines = copy.deepcopy(self.lines)
        for line in lines:
            if line.key not in _STRUCTURAL:
                line.enabled = False
        from ..config.model import CommentLine

        return serialize_config([CommentLine(BYPASS_NOTE)] + lines)

    def set_bypass(self, enabled: bool) -> None:
        if enabled == self._bypassed:
            return
        if not self.path:
            self.bypass_action.setChecked(False)
            self.statusBar().showMessage("Save the configuration before using Bypass", 6000)
            return
        if enabled:
            if self.dirty and self.instant_action.isChecked():
                self.save()
            try:
                with open(self.path, "r", encoding="utf-8-sig", errors="replace") as handle:
                    self._pre_bypass_text = handle.read()
            except OSError:
                self._pre_bypass_text = serialize_config(self.lines)
            self.take_backup()
            self._edited_while_bypassed = False
            if self._write_text(self.bypass_text(), report=True):
                self._set_bypass_state(True)
            else:
                self.bypass_action.setChecked(False)
        else:
            self._set_bypass_state(False)
            if self._edited_while_bypassed and self.instant_action.isChecked():
                self.save()
            elif self._pre_bypass_text is not None:
                self._write_text(self._pre_bypass_text, report=True)
            self._pre_bypass_text = None

    def _set_bypass_state(self, bypassed: bool) -> None:
        self._bypassed = bypassed
        self.bypass_action.blockSignals(True)
        self.bypass_action.setChecked(bypassed)
        self.bypass_action.blockSignals(False)
        self.analysis.set_bypassed(bypassed)
        self._on_peak(getattr(self, "_last_peak", 0.0))
        self.statusBar().showMessage(
            "Bypass on: Equalizer APO is passing audio through untouched" if bypassed
            else "Bypass off", 4000,
        )

    # ------------------------------------------------------------------
    # Import, export, sharing, preferences
    # ------------------------------------------------------------------
    def append_lines(self, lines: list[ConfigLine]) -> None:
        self.lines.extend(lines)
        self.selected_index = len(self.lines) - 1
        self._rebuild_list()
        self._commit()

    def import_file(self) -> None:
        filters = ";;".join(
            ["Everything supported (*.txt *.peace *.csv)"]
            + [f"{fmt.name} ({fmt.pattern.split('(')[1]}" for fmt in formats.IMPORTERS]
        )
        path, chosen = QFileDialog.getOpenFileName(self, "Import", self.config_dir, filters)
        if not path:
            return
        try:
            with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                text = handle.read()
        except OSError as error:
            QMessageBox.critical(self, "Import", f"Could not read it:\n{error}")
            return
        key = next((f.key for f in formats.IMPORTERS if chosen.startswith(f.name)), None)
        lines, warnings = formats.import_text(text, path, key)
        if not lines:
            QMessageBox.warning(self, "Import", "\n".join(warnings) or "Nothing to import.")
            return
        self.replace_lines(lines, f"Imported {os.path.basename(path)}")
        if warnings:
            QMessageBox.information(self, "Import", "Imported, with notes:\n\n" + "\n".join(warnings))

    def export_file(self, fmt) -> None:
        base = os.path.splitext(os.path.basename(self.path or "config.txt"))[0]
        suggestion = os.path.join(self.config_dir, f"{base} - {fmt.name}.txt")
        path, _ = QFileDialog.getSaveFileName(self, f"Export as {fmt.name}", suggestion,
                                              fmt.pattern)
        if not path:
            return
        text = fmt.function(self.lines, self.config_dir, self.analysis.rate)
        try:
            with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
                handle.write(text)
        except OSError as error:
            QMessageBox.critical(self, "Export", f"Could not write it:\n{error}")
            return
        self.statusBar().showMessage(f"Exported {path}", 6000)

    def share_to_phone(self) -> None:
        if self.share_server is None or not self.share_server.running:
            self.share_server = share.ShareServer()
            self._update_share()
            try:
                self.share_server.start()
            except OSError as error:
                QMessageBox.critical(self, "Share", f"Could not start sharing:\n{error}")
                self.share_server = None
                return
        ShareDialog(self, self.share_server).exec()

    def _update_share(self) -> None:
        if self.share_server is None:
            return
        name = os.path.splitext(os.path.basename(self.path or "Untitled"))[0]
        self.share_server.update(
            name,
            formats.exporter("apo").function(self.lines, self.config_dir),
            formats.exporter("wavelet").function(self.lines, self.config_dir),
        )

    def open_settings(self) -> None:
        SettingsDialog(self).exec()

    def apply_hotkeys(self) -> None:
        if self.tray is None or self.tray.hotkeys is None:
            return
        self.tray.hotkeys.apply(settings.hotkeys())
        if self.tray.hotkeys.failed:
            QMessageBox.warning(
                self, "Hotkeys",
                "These hotkeys could not be registered (another program may own them):\n\n"
                + "\n".join(self.tray.hotkeys.failed),
            )

    def check_for_updates(self, automatic: bool) -> None:
        """Ask GitHub for the latest release, off the UI thread.

        Automatic checks only run when enabled in Preferences, at most daily.
        """
        import threading
        import time

        from .. import update

        if automatic and not (settings.update_check_enabled()
                              and update.due(settings.last_update_check())):
            return
        settings.set_last_update_check(time.time())

        def work() -> None:
            self._update_result = update.fetch_latest()
            QTimer.singleShot(0, self, lambda: self._show_update(automatic))

        threading.Thread(target=work, daemon=True).start()

    def _show_update(self, automatic: bool) -> None:
        from .. import __version__, update

        result = getattr(self, "_update_result", None)
        if result is None:
            if not automatic:
                QMessageBox.information(self, "Updates", "Could not reach GitHub.")
            return
        tag, url = result
        if update.is_newer(tag):
            answer = QMessageBox.question(
                self, "Update available",
                f"Version {tag} is available (you have {__version__}). Open the download page?",
            )
            if answer == QMessageBox.Yes:
                self._open_url(url)
        elif not automatic:
            QMessageBox.information(self, "Updates", f"You have the latest version ({__version__}).")

    def _about(self) -> None:
        from .. import __version__

        QMessageBox.about(
            self, "About",
            f"<b>Configuration Editor for Equalizer APO</b> {__version__}<br><br>"
            "An independent editor; Equalizer APO is by jthedering (GPLv2).<br>"
            "Headphone corrections come from AutoEQ and OPRA via Peace.<br>"
            "Filter maths follows Robert Bristow-Johnson's Audio EQ Cookbook.<br><br>"
            "MIT licensed.",
        )

    def _about_pro(self) -> None:
        from .. import pro

        if pro.available():
            QMessageBox.information(
                self, "Pro features",
                "The live analyzer and microphone measurement are on the Measure page.",
            )
            return
        QMessageBox.information(
            self, "Pro features",
            "The live spectrum analyzer and microphone measurement need two extra "
            "packages that the standard build leaves out to stay small:\n\n"
            f"    {', '.join(pro.missing())}\n\n"
            "Use the ApoEditorPro download, or from a source checkout run:\n\n"
            "    .venv\\Scripts\\python -m pip install -r requirements-pro.txt",
        )

    def _open_url(self, url: str) -> None:
        from PySide6.QtCore import QUrl
        from PySide6.QtGui import QDesktopServices

        QDesktopServices.openUrl(QUrl(url))

    # ------------------------------------------------------------------
    # Command palette
    # ------------------------------------------------------------------
    def show_palette(self) -> None:
        self.palette.open()

    def _palette_entries(self) -> list[PaletteEntry]:
        entries: list[PaletteEntry] = []
        seen: set[str] = set()

        def walk(menu: QMenu, prefix: str) -> None:
            for action in menu.actions():
                if action.menu() is not None:
                    walk(action.menu(), f"{prefix}{action.text().replace('&', '')} › ")
                    continue
                text = action.text().replace("&", "").split("\t")[0]
                if not text or action.isSeparator() or not action.isEnabled():
                    continue
                label = prefix + text
                if label in seen:
                    continue
                seen.add(label)
                entries.append(PaletteEntry(
                    label, action.trigger, action.shortcut().toString(),
                ))

        for menu_action in self.menuBar().actions():
            if menu_action.menu() is not None:
                walk(menu_action.menu(), "")

        for key, index in self.pages.items():
            label = self.sidebar.buttons[index].text()
            entries.append(PaletteEntry(
                f"Go to {label}", lambda k=key: self.show_page(k), "page",
            ))

        presets = self.presets_dir()
        try:
            names = sorted(n for n in os.listdir(presets) if n.lower().endswith(".txt"))
        except OSError:
            names = []
        for name in names[:500]:
            path = os.path.join(presets, name)
            entries.append(PaletteEntry(
                f"Load preset: {name[:-4]}", lambda p=path: self.load_preset_path(p), "preset",
            ))
        entries.extend(self.extra_palette_entries())
        return entries

    def extra_palette_entries(self) -> list[PaletteEntry]:
        """Every AutoEQ model, so typing a headphone name jumps to it."""
        catalogue = self.autoeq_page.ensure_loaded()
        return [
            PaletteEntry(f"AutoEQ: {name}", lambda n=name: self._open_model(n), "headphone")
            for name in catalogue.models
        ]

    def _open_model(self, name: str) -> None:
        self.show_page("autoeq")
        self.autoeq_page.select(name)


def _is_bypassed_text(text: str) -> bool:
    """True for a file this editor wrote as the Bypass passthrough."""
    for line in text.splitlines()[:3]:
        if BYPASS_NOTE in line:
            return True
    return False


def _same_text(a: str, b: str) -> bool:
    """Equal apart from line endings, which the save converts to CRLF."""
    return a.replace("\r\n", "\n") == b.replace("\r\n", "\n")
