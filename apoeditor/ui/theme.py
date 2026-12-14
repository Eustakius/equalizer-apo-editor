"""Modular Theme Engine for Equalizer APO Configuration Editor.

Supports dynamic live switching between rich pro audio palettes:
- Crimson Epic: Blood red & deep obsidian aesthetic (EPIC / Spotify Odysseus theme)
- Studio Blue: Electric cyan & deep navy DAW theme
- Obsidian Dark: Stealth monochrome titanium
- Emerald Tape: Vintage analog studio green
"""

from __future__ import annotations

from dataclasses import dataclass
import os

from PySide6.QtCore import QPointF, Qt
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap


@dataclass
class Theme:
    key: str
    name: str
    bg_window: str
    bg_toolbar: str
    bg_panel: str
    bg_row: str
    bg_row_hover: str
    bg_row_selected: str
    bg_input: str
    bg_input_hover: str
    bg_input_focus: str
    border_muted: str
    border_default: str
    border_hover: str
    accent: str
    accent_deep: str
    accent_highlight: str
    text_primary: str
    text_secondary: str
    text_muted: str
    plot_bg: str
    plot_rect: str
    plot_minor_grid: str
    plot_major_grid: str
    plot_zero_line: str
    curve_colors: list[str]
    #: Status colours: healthy, attention, clipping/error.
    good: str = "#22c55e"
    warn: str = "#f59e0b"
    danger: str = "#ef4444"


THEMES: dict[str, Theme] = {
    "oled_black": Theme(
        key="oled_black",
        name="OLED Black",
        bg_window="#000000",
        bg_toolbar="#040404",
        bg_panel="#080808",
        bg_row="#0b0b0b",
        bg_row_hover="#141414",
        bg_row_selected="#1c1c1c",
        bg_input="#050505",
        bg_input_hover="#111111",
        bg_input_focus="#161616",
        border_muted="#171717",
        border_default="#262626",
        border_hover="#404040",
        accent="#38bdf8",
        accent_deep="#0284c7",
        accent_highlight="#7dd3fc",
        text_primary="#ffffff",
        text_secondary="#a1a1aa",
        text_muted="#52525b",
        plot_bg="#000000",
        plot_rect="#040404",
        plot_minor_grid="#121212",
        plot_major_grid="#222222",
        plot_zero_line="#3f3f46",
        curve_colors=[
            "#38bdf8", "#34d399", "#f59e0b", "#a855f7", "#ec4899", "#ffffff",
        ],
    ),
    "oled_monochrome": Theme(
        key="oled_monochrome",
        name="OLED Monochrome",
        bg_window="#000000",
        bg_toolbar="#040404",
        bg_panel="#080808",
        bg_row="#0b0b0b",
        bg_row_hover="#141414",
        bg_row_selected="#1c1c1c",
        bg_input="#050505",
        bg_input_hover="#111111",
        bg_input_focus="#161616",
        border_muted="#171717",
        border_default="#262626",
        border_hover="#404040",
        accent="#f4f4f5",
        accent_deep="#3f3f46",
        accent_highlight="#ffffff",
        text_primary="#ffffff",
        text_secondary="#a1a1aa",
        text_muted="#52525b",
        plot_bg="#000000",
        plot_rect="#040404",
        plot_minor_grid="#121212",
        plot_major_grid="#222222",
        plot_zero_line="#3f3f46",
        curve_colors=[
            "#ffffff", "#38bdf8", "#34d399", "#f59e0b", "#e4e4e7", "#a1a1aa",
        ],
    ),
    "studio_blue": Theme(
        key="studio_blue",
        name="Studio Blue",
        bg_window="#0c0f16",
        bg_toolbar="#0f131d",
        bg_panel="#111622",
        bg_row="#131825",
        bg_row_hover="#171e2e",
        bg_row_selected="#1a2436",
        bg_input="#161d2a",
        bg_input_hover="#1a2232",
        bg_input_focus="#1c2538",
        border_muted="#1c2436",
        border_default="#253043",
        border_hover="#35445e",
        accent="#38bdf8",
        accent_deep="#0284c7",
        accent_highlight="#7dd3fc",
        text_primary="#f1f5f9",
        text_secondary="#94a3b8",
        text_muted="#64748b",
        plot_bg="#0c0f16",
        plot_rect="#10141f",
        plot_minor_grid="#161d2a",
        plot_major_grid="#222d3f",
        plot_zero_line="#384860",
        curve_colors=[
            "#38bdf8", "#34d399", "#f59e0b", "#a855f7", "#ec4899", "#06b6d4",
        ],
    ),
    "obsidian": Theme(
        key="obsidian",
        name="Obsidian Dark",
        bg_window="#101216",
        bg_toolbar="#14161b",
        bg_panel="#181a20",
        bg_row="#1d2027",
        bg_row_hover="#232730",
        bg_row_selected="#2c313d",
        bg_input="#16181d",
        bg_input_hover="#1f2229",
        bg_input_focus="#262a33",
        border_muted="#262a33",
        border_default="#333845",
        border_hover="#4a5163",
        accent="#e2e8f0",
        accent_deep="#94a3b8",
        accent_highlight="#ffffff",
        text_primary="#f8fafc",
        text_secondary="#94a3b8",
        text_muted="#64748b",
        plot_bg="#101216",
        plot_rect="#14161b",
        plot_minor_grid="#1d2027",
        plot_major_grid="#2c313d",
        plot_zero_line="#4a5163",
        curve_colors=[
            "#f8fafc", "#38bdf8", "#34d399", "#f59e0b", "#e2e8f0", "#94a3b8",
        ],
    ),
    "emerald": Theme(
        key="emerald",
        name="Emerald Tape",
        bg_window="#090e0b",
        bg_toolbar="#0d1410",
        bg_panel="#111a14",
        bg_row="#152119",
        bg_row_hover="#1a2920",
        bg_row_selected="#22382b",
        bg_input="#101813",
        bg_input_hover="#17221b",
        bg_input_focus="#1e2d24",
        border_muted="#1b2b20",
        border_default="#273d2f",
        border_hover="#395743",
        accent="#10b981",
        accent_deep="#059669",
        accent_highlight="#34d399",
        text_primary="#ecfdf5",
        text_secondary="#a7f3d0",
        text_muted="#6ee7b7",
        plot_bg="#090e0b",
        plot_rect="#0d1410",
        plot_minor_grid="#152119",
        plot_major_grid="#273d2f",
        plot_zero_line="#395743",
        curve_colors=[
            "#10b981", "#34d399", "#6ee7b7", "#38bdf8", "#f59e0b", "#f43f5e",
        ],
    ),
    "crimson": Theme(
        key="crimson",
        name="Crimson Epic",
        bg_window="#0d0808",
        bg_toolbar="#140c0c",
        bg_panel="#180f0f",
        bg_row="#1f1212",
        bg_row_hover="#281717",
        bg_row_selected="#381a1a",
        bg_input="#160d0d",
        bg_input_hover="#1f1212",
        bg_input_focus="#281515",
        border_muted="#281414",
        border_default="#381b1b",
        border_hover="#542424",
        accent="#ef4444",
        accent_deep="#b91c1c",
        accent_highlight="#f87171",
        text_primary="#ffffff",
        text_secondary="#d4a5a0",
        text_muted="#8c615d",
        plot_bg="#0d0808",
        plot_rect="#140c0c",
        plot_minor_grid="#221313",
        plot_major_grid="#381b1b",
        plot_zero_line="#6b2121",
        curve_colors=[
            "#ef4444", "#f97316", "#fbbf24", "#f43f5e", "#a855f7", "#38bdf8",
        ],
    ),
}


def get_theme(key: str | None = None) -> Theme:
    """Return theme by key, falling back to oled_black."""
    if not key:
        key = load_theme_preference()
    return THEMES.get(key, THEMES["oled_black"])


def load_theme_preference() -> str:
    """Saved theme key, or oled_black."""
    from .. import settings

    key = settings.theme()
    return key if key in THEMES else "oled_black"


def save_theme_preference(key: str) -> None:
    from .. import settings

    settings.set_theme(key)


def generate_theme_assets(theme: Theme) -> dict[str, str]:
    """Generate dynamic vector asset PNGs for checkboxes and controls."""
    # Generated per user: the install folder may be read-only (Program Files).
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    assets_dir = os.path.join(base, "ApoEditor", "theme-assets", theme.key)
    os.makedirs(assets_dir, exist_ok=True)

    check_file = os.path.join(assets_dir, "check.png")
    chevron_file = os.path.join(assets_dir, "chevron_down.png")
    chevron_hover_file = os.path.join(assets_dir, "chevron_down_hover.png")
    spin_up_file = os.path.join(assets_dir, "spin_up.png")
    spin_down_file = os.path.join(assets_dir, "spin_down.png")

    from PySide6.QtWidgets import QApplication
    if QApplication.instance() is not None:
        # 1. check.png
        p = QPixmap(14, 14)
        p.fill(Qt.transparent)
        painter = QPainter(p)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor("#ffffff"), 2.2, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath()
        path.moveTo(3.0, 7.2)
        path.lineTo(5.8, 10.2)
        path.lineTo(11.2, 3.8)
        painter.drawPath(path)
        painter.end()
        p.save(check_file, "PNG")

        # 2. chevron_down.png
        p = QPixmap(12, 12)
        p.fill(Qt.transparent)
        painter = QPainter(p)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(theme.text_secondary), 1.6, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath()
        path.moveTo(3.0, 4.5)
        path.lineTo(6.0, 7.5)
        path.lineTo(9.0, 4.5)
        painter.drawPath(path)
        painter.end()
        p.save(chevron_file, "PNG")

        # 3. chevron_down_hover.png
        p = QPixmap(12, 12)
        p.fill(Qt.transparent)
        painter = QPainter(p)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(theme.accent), 1.8, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath()
        path.moveTo(3.0, 4.5)
        path.lineTo(6.0, 7.5)
        path.lineTo(9.0, 4.5)
        painter.drawPath(path)
        painter.end()
        p.save(chevron_hover_file, "PNG")

        # 4. spin_up.png
        p = QPixmap(10, 8)
        p.fill(Qt.transparent)
        painter = QPainter(p)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(theme.text_secondary), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath()
        path.moveTo(2.0, 5.5)
        path.lineTo(5.0, 2.5)
        path.lineTo(8.0, 5.5)
        painter.drawPath(path)
        painter.end()
        p.save(spin_up_file, "PNG")

        # 5. spin_down.png
        p = QPixmap(10, 8)
        p.fill(Qt.transparent)
        painter = QPainter(p)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(QPen(QColor(theme.text_secondary), 1.4, Qt.SolidLine, Qt.RoundCap, Qt.RoundJoin))
        path = QPainterPath()
        path.moveTo(2.0, 2.5)
        path.lineTo(5.0, 5.5)
        path.lineTo(8.0, 2.5)
        painter.drawPath(path)
        painter.end()
        p.save(spin_down_file, "PNG")

    return {
        "check": check_file.replace("\\", "/"),
        "chevron": chevron_file.replace("\\", "/"),
        "chevron_hover": chevron_hover_file.replace("\\", "/"),
        "spin_up": spin_up_file.replace("\\", "/"),
        "spin_down": spin_down_file.replace("\\", "/"),
    }


def build_stylesheet(theme: Theme) -> str:
    """Generate the complete QSS stylesheet for the given theme."""
    assets = generate_theme_assets(theme)

    return f"""
/* --- Window & Core Containers --- */
QMainWindow, QWidget#central {{
    background-color: {theme.bg_window};
    color: {theme.text_primary};
    font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, "Helvetica Neue", Arial, sans-serif;
    font-size: 12px;
}}

/* --- Toolbar --- */
QToolBar {{
    background-color: {theme.bg_toolbar};
    border: none;
    border-bottom: 1px solid {theme.border_muted};
    padding: 3px 4px;
    spacing: 2px;
}}

QToolButton {{
    background-color: transparent;
    color: {theme.text_primary};
    border: 1px solid transparent;
    border-radius: 4px;
    padding: 3px 6px;
    font-size: 12px;
    font-weight: 500;
}}

QToolButton:hover {{
    background-color: {theme.bg_row_hover};
    color: #ffffff;
    border: 1px solid {theme.border_default};
}}

QToolButton:pressed {{
    background-color: {theme.bg_row_selected};
    color: {theme.accent};
    border: 1px solid {theme.accent};
}}

QToolButton:disabled {{
    color: {theme.text_muted};
}}

QToolBar::separator {{
    background-color: {theme.border_muted};
    width: 1px;
    margin: 4px 4px;
}}

/* --- Scroll Area & Line Container --- */
QScrollArea {{
    background-color: {theme.bg_window};
    border: none;
}}

QScrollArea > QWidget > QWidget {{
    background-color: {theme.bg_window};
}}

/* --- Modern Pro Audio Scrollbars --- */
QScrollBar:vertical {{
    background-color: {theme.bg_window};
    width: 10px;
    margin: 0px;
}}

QScrollBar::handle:vertical {{
    background-color: {theme.border_default};
    min-height: 24px;
    border-radius: 5px;
    margin: 2px;
}}

QScrollBar::handle:vertical:hover {{
    background-color: {theme.border_hover};
}}

QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {{
    height: 0px;
}}

QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {{
    background: none;
}}

QScrollBar:horizontal {{
    background-color: {theme.bg_window};
    height: 10px;
    margin: 0px;
}}

QScrollBar::handle:horizontal {{
    background-color: {theme.border_default};
    min-width: 24px;
    border-radius: 5px;
    margin: 2px;
}}

QScrollBar::handle:horizontal:hover {{
    background-color: {theme.border_hover};
}}

QScrollBar::add-line:horizontal, QScrollBar::sub-line:horizontal {{
    width: 0px;
}}

QScrollBar::add-page:horizontal, QScrollBar::sub-page:horizontal {{
    background: none;
}}

/* --- LineWidget Filter Rows --- */
LineWidget {{
    background-color: {theme.bg_row};
    border: 1px solid {theme.border_muted};
    border-radius: 5px;
    margin: 1px 0px;
}}

LineWidget:hover {{
    background-color: {theme.bg_row_hover};
    border: 1px solid {theme.border_default};
}}

/* Line Action Dots Button */
LineWidget QToolButton {{
    color: {theme.text_muted};
    font-weight: bold;
    border: none;
    background: transparent;
    padding: 0px;
}}

LineWidget QToolButton:hover {{
    color: {theme.accent};
    background: {theme.bg_row_hover};
    border-radius: 3px;
}}

/* --- ComboBox (Type Selector, Filters, Channels) --- */
QComboBox {{
    background-color: {theme.bg_input};
    color: {theme.text_primary};
    border: 1px solid {theme.border_default};
    border-radius: 4px;
    padding: 2px 20px 2px 8px;
    font-size: 12px;
    min-height: 22px;
}}

QComboBox:hover {{
    border-color: {theme.border_hover};
    background-color: {theme.bg_input_hover};
}}

QComboBox:focus {{
    border-color: {theme.accent};
}}

QComboBox::drop-down {{
    subcontrol-origin: padding;
    subcontrol-position: top right;
    width: 18px;
    border-left: none;
}}

QComboBox::down-arrow {{
    image: url("{assets['chevron']}");
    width: 10px;
    height: 10px;
}}

QComboBox::down-arrow:hover {{
    image: url("{assets['chevron_hover']}");
}}

QComboBox QAbstractItemView {{
    background-color: {theme.bg_panel};
    color: {theme.text_primary};
    border: 1px solid {theme.border_default};
    border-radius: 6px;
    padding: 4px;
    selection-background-color: {theme.bg_row_selected};
    selection-color: {theme.accent};
    outline: none;
}}

/* --- Numeric Inputs & Line Edits --- */
QLineEdit, QSpinBox, QDoubleSpinBox {{
    background-color: {theme.bg_input};
    color: {theme.text_primary};
    border: 1px solid {theme.border_default};
    border-radius: 4px;
    padding: 2px 6px;
    font-family: Consolas, "Cascadia Code", "JetBrains Mono", monospace;
    font-size: 12px;
    min-height: 22px;
}}

/* Words, not numbers: email, password. */
QLineEdit#plain {{
    font-family: "Segoe UI", sans-serif;
}}

QPlainTextEdit, QTextEdit {{
    background-color: {theme.bg_input};
    color: {theme.text_primary};
    border: 1px solid {theme.border_default};
    border-radius: 4px;
    font-family: Consolas, "Cascadia Code", "JetBrains Mono", monospace;
    font-size: 12px;
    selection-background-color: {theme.accent_deep};
}}

QLineEdit:hover, QSpinBox:hover, QDoubleSpinBox:hover {{
    border-color: {theme.border_hover};
}}

QLineEdit:focus, QSpinBox:focus, QDoubleSpinBox:focus {{
    border-color: {theme.accent};
    background-color: {theme.bg_input_focus};
}}

QSpinBox::up-button, QDoubleSpinBox::up-button {{
    subcontrol-origin: border;
    subcontrol-position: top right;
    width: 14px;
    background: transparent;
    border: none;
}}

QSpinBox::down-button, QDoubleSpinBox::down-button {{
    subcontrol-origin: border;
    subcontrol-position: bottom right;
    width: 14px;
    background: transparent;
    border: none;
}}

QSpinBox::up-arrow, QDoubleSpinBox::up-arrow {{
    image: url("{assets['spin_up']}");
    width: 8px;
    height: 6px;
}}

QSpinBox::down-arrow, QDoubleSpinBox::down-arrow {{
    image: url("{assets['spin_down']}");
    width: 8px;
    height: 6px;
}}

/* --- Labels & Units --- */
QLabel {{
    color: {theme.text_secondary};
    font-size: 12px;
}}

/* --- CheckBoxes --- */
QCheckBox {{
    color: {theme.text_primary};
    font-size: 12px;
    spacing: 6px;
}}

QCheckBox::indicator {{
    width: 15px;
    height: 15px;
    border-radius: 3px;
    border: 1.5px solid {theme.border_default};
    background-color: {theme.bg_input};
}}

QCheckBox::indicator:hover {{
    border-color: {theme.accent};
}}

QCheckBox::indicator:checked {{
    image: url("{assets['check']}");
    background-color: {theme.accent_deep};
    border-color: {theme.accent};
}}

/* --- Context Menus --- */
QMenu {{
    background-color: {theme.bg_panel};
    color: {theme.text_primary};
    border: 1px solid {theme.border_default};
    border-radius: 6px;
    padding: 4px;
}}

QMenu::item {{
    padding: 5px 22px 5px 12px;
    border-radius: 4px;
}}

QMenu::item:selected {{
    background-color: {theme.bg_row_selected};
    color: {theme.accent};
}}

QMenu::separator {{
    height: 1px;
    background-color: {theme.border_muted};
    margin: 4px 8px;
}}

/* --- Splitter & Graph Container --- */
QSplitter::handle {{
    background-color: {theme.bg_toolbar};
    height: 3px;
}}

QSplitter::handle:hover {{
    background-color: {theme.accent};
}}

/* --- Status Bar --- */
QStatusBar {{
    background-color: {theme.bg_window};
    border-top: 1px solid {theme.border_muted};
    color: {theme.text_muted};
    font-size: 11px;
}}

/* --- Tables & Headers --- */
QTableWidget, QTableView {{
    background-color: {theme.bg_panel};
    color: {theme.text_primary};
    gridline-color: {theme.border_muted};
    border: 1px solid {theme.border_default};
    border-radius: 6px;
    selection-background-color: {theme.bg_row_selected};
    selection-color: {theme.accent};
    outline: none;
}}

QTableWidget::item, QTableView::item {{
    padding: 6px;
    border-bottom: 1px solid {theme.border_muted};
}}

QTableWidget::item:selected, QTableView::item:selected {{
    background-color: {theme.bg_row_selected};
    color: {theme.accent_highlight};
}}

QHeaderView::section {{
    background-color: {theme.bg_toolbar};
    color: {theme.text_secondary};
    padding: 6px;
    border: none;
    border-bottom: 1px solid {theme.border_default};
    border-right: 1px solid {theme.border_muted};
    font-weight: bold;
    font-size: 11px;
}}

/* --- Tabs --- */
QTabWidget::pane {{
    border: 1px solid {theme.border_default};
    border-radius: 4px;
    background-color: {theme.bg_panel};
}}

QTabBar::tab {{
    background-color: {theme.bg_toolbar};
    color: {theme.text_secondary};
    border: 1px solid {theme.border_default};
    border-bottom: none;
    border-top-left-radius: 4px;
    border-top-right-radius: 4px;
    padding: 6px 14px;
    margin-right: 2px;
}}

QTabBar::tab:selected {{
    background-color: {theme.bg_panel};
    color: {theme.accent};
    border-color: {theme.border_default};
    border-bottom: 1px solid {theme.bg_panel};
}}

QTabBar::tab:hover:!selected {{
    background-color: {theme.bg_row_hover};
    color: {theme.text_primary};
}}

/* --- Dialogs --- */
QDialog {{
    background-color: {theme.bg_window};
    color: {theme.text_primary};
}}

QPushButton {{
    background-color: {theme.bg_input};
    color: {theme.text_primary};
    border: 1px solid {theme.border_default};
    border-radius: 4px;
    padding: 4px 12px;
    font-size: 12px;
}}

QPushButton:hover {{
    background-color: {theme.bg_row_hover};
    border-color: {theme.accent};
    color: #ffffff;
}}

QPushButton:pressed {{
    background-color: {theme.bg_row_selected};
    color: {theme.accent};
}}

QPushButton:default, QPushButton#primary {{
    background-color: {theme.accent_deep};
    border-color: {theme.accent};
    color: #ffffff;
}}

QPushButton:default:hover, QPushButton#primary:hover {{
    background-color: {theme.accent_deep};
    border-color: {theme.accent_highlight};
}}

/* The id selector above outranks a bare :disabled, so a disabled primary
   button needs its own rule or it keeps looking clickable. */
QPushButton:disabled,
QPushButton:default:disabled,
QPushButton#primary:disabled {{
    background-color: {theme.bg_input};
    color: {theme.text_muted};
    border-color: {theme.border_muted};
}}

/* --- Menu bar --- */
QMenuBar {{
    background-color: {theme.bg_toolbar};
    color: {theme.text_secondary};
    border-bottom: 1px solid {theme.border_muted};
    padding: 1px 4px;
}}

QMenuBar::item {{
    padding: 4px 10px;
    border-radius: 4px;
    background: transparent;
}}

QMenuBar::item:selected {{
    background-color: {theme.bg_row_hover};
    color: {theme.text_primary};
}}

/* --- Sidebar navigation --- */
QWidget#sidebar {{
    background-color: {theme.bg_toolbar};
    border-right: 1px solid {theme.border_muted};
}}

QWidget#sidebar QToolButton {{
    color: {theme.text_muted};
    border: none;
    border-left: 2px solid transparent;
    border-radius: 0px;
    padding: 8px 2px 6px 2px;
    font-size: 10px;
    font-weight: 600;
}}

QWidget#sidebar QToolButton:hover {{
    color: {theme.text_primary};
    background-color: {theme.bg_row_hover};
}}

QWidget#sidebar QToolButton:checked {{
    color: {theme.accent_highlight};
    border-left: 2px solid {theme.accent};
    background-color: {theme.bg_row_selected};
}}

/* --- Chain, inspector, pages --- */
QListView#chain {{
    background-color: {theme.bg_window};
    border: none;
    outline: none;
}}

QWidget#inspector, QWidget#page {{
    background-color: {theme.bg_panel};
}}

QWidget#inspector LineWidget,
QWidget#inspector QScrollArea,
QWidget#inspector QScrollArea > QWidget > QWidget {{
    background-color: transparent;
    border: none;
}}

QLabel#title {{
    color: {theme.text_primary};
    font-size: 15px;
    font-weight: 600;
}}

QLabel#subtitle {{
    color: {theme.text_muted};
    font-size: 11px;
}}

QLabel#sectionLabel {{
    color: {theme.text_muted};
    font-size: 10px;
    font-weight: 700;
    letter-spacing: 1px;
}}

QLineEdit#search {{
    border-radius: 13px;
    padding: 3px 12px;
    font-family: "Segoe UI", sans-serif;
}}

QLabel#peakMeter {{
    font-family: Consolas, "Cascadia Code", monospace;
    font-size: 12px;
    font-weight: 600;
    padding: 2px 8px;
    border-radius: 4px;
    border: 1px solid {theme.border_default};
}}

QLabel#peakMeter[state="ok"] {{ color: {theme.good}; }}
QLabel#peakMeter[state="warn"] {{ color: {theme.warn}; border-color: {theme.warn}; }}
QLabel#peakMeter[state="clip"] {{ color: #ffffff; background-color: {theme.danger}; border-color: {theme.danger}; }}
QLabel#peakMeter[state="bypass"] {{ color: {theme.text_secondary}; border-color: {theme.border_default}; }}

QToolButton:checked {{
    background-color: {theme.bg_row_selected};
    color: {theme.accent_highlight};
    border: 1px solid {theme.accent};
}}

QToolButton#bypass:checked {{
    background-color: {theme.warn};
    color: #000000;
    border-color: {theme.warn};
}}

/* --- Command palette --- */
QDialog#palette {{
    background-color: {theme.bg_panel};
    border: 1px solid {theme.border_hover};
    border-radius: 8px;
}}

QDialog#palette QLineEdit {{
    font-family: "Segoe UI", sans-serif;
    font-size: 14px;
    padding: 6px 10px;
}}

QListWidget {{
    background-color: {theme.bg_panel};
    color: {theme.text_primary};
    border: none;
    outline: none;
}}

QListWidget::item {{
    padding: 5px 8px;
    border-radius: 4px;
}}

QListWidget::item:selected {{
    background-color: {theme.bg_row_selected};
    color: {theme.accent_highlight};
}}
"""


# Default active stylesheet export
STYLE_SHEET = ""
