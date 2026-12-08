"""Notification-area icon and system-wide hotkeys.

The tray menu switches presets, toggles bypass and brings the window back
without opening it. Global hotkeys use the Win32 RegisterHotKey API, so they
work while another application has focus; WM_HOTKEY arrives through a native
event filter on the window's message queue.
"""

from __future__ import annotations

import ctypes
import os
import sys
from ctypes import wintypes

from PySide6.QtCore import QAbstractNativeEventFilter, QCoreApplication, Qt
from PySide6.QtGui import QGuiApplication, QKeySequence
from PySide6.QtWidgets import QMenu, QSystemTrayIcon

from .. import settings
from . import icons

WM_HOTKEY = 0x0312
MOD_ALT, MOD_CONTROL, MOD_SHIFT, MOD_WIN, MOD_NOREPEAT = 0x1, 0x2, 0x4, 0x8, 0x4000

#: Hotkey ids, one per action.
ACTIONS = {"bypass": 1, "next-preset": 2, "show": 3}
ACTION_LABELS = {
    "bypass": "Toggle bypass",
    "next-preset": "Load the next preset",
    "show": "Show the editor",
}


def parse_hotkey(text: str) -> tuple[int, int] | None:
    """'Ctrl+Alt+B' -> (Win32 modifiers, virtual-key code), None if unusable.

    Letters, digits and F1-F24 are supported, with at least one modifier so
    a bare key is never stolen from every other program.
    """
    sequence = QKeySequence(text)
    if sequence.isEmpty():
        return None
    combo = sequence[0]
    key = combo.key()
    mods = combo.keyboardModifiers()
    win_mods = MOD_NOREPEAT
    if mods & Qt.ControlModifier:
        win_mods |= MOD_CONTROL
    if mods & Qt.AltModifier:
        win_mods |= MOD_ALT
    if mods & Qt.ShiftModifier:
        win_mods |= MOD_SHIFT
    if mods & Qt.MetaModifier:
        win_mods |= MOD_WIN
    if win_mods == MOD_NOREPEAT:
        return None
    value = int(key.value) if hasattr(key, "value") else int(key)
    if Qt.Key_A.value <= value <= Qt.Key_Z.value or Qt.Key_0.value <= value <= Qt.Key_9.value:
        return win_mods, value  # Qt and Win32 agree on ASCII letters/digits
    if Qt.Key_F1.value <= value <= Qt.Key_F24.value:
        return win_mods, 0x70 + (value - Qt.Key_F1.value)
    return None


class GlobalHotkeys(QAbstractNativeEventFilter):
    def __init__(self, window, callbacks: dict[str, callable]) -> None:
        super().__init__()
        self.window = window
        self.callbacks = callbacks
        self.registered: dict[int, str] = {}
        self.failed: list[str] = []
        self._user32 = ctypes.windll.user32 if sys.platform == "win32" else None
        QCoreApplication.instance().installNativeEventFilter(self)

    def apply(self, mapping: dict[str, str]) -> None:
        """(Re)register every hotkey; failures are kept in `failed`."""
        self.clear()
        if self._user32 is None:
            return
        hwnd = int(self.window.winId())
        for action, text in mapping.items():
            if action not in ACTIONS or not text:
                continue
            parsed = parse_hotkey(text)
            if parsed is None or not self._user32.RegisterHotKey(
                wintypes.HWND(hwnd), ACTIONS[action], parsed[0], parsed[1]
            ):
                self.failed.append(f"{ACTION_LABELS[action]} ({text})")
                continue
            self.registered[ACTIONS[action]] = action

    def clear(self) -> None:
        self.failed = []
        if self._user32 is None:
            return
        hwnd = int(self.window.winId())
        for hotkey_id in self.registered:
            self._user32.UnregisterHotKey(wintypes.HWND(hwnd), hotkey_id)
        self.registered.clear()

    def nativeEventFilter(self, event_type, message):  # noqa: N802
        if event_type in (b"windows_generic_MSG", "windows_generic_MSG"):
            msg = wintypes.MSG.from_address(int(message))
            if msg.message == WM_HOTKEY:
                action = self.registered.get(int(msg.wParam))
                if action and action in self.callbacks:
                    self.callbacks[action]()
                    return True, 0
        return False, 0


class TrayController:
    """Owns the tray icon and the hotkeys for one main window."""

    def __init__(self, window) -> None:
        self.window = window
        self.icon = QSystemTrayIcon(icons.app_icon(), window)
        self.icon.setToolTip("Equalizer APO Configuration Editor")
        self.menu = QMenu()
        self.menu.aboutToShow.connect(self._rebuild_menu)
        self.icon.setContextMenu(self.menu)
        self.icon.activated.connect(self._on_activated)
        self.hotkeys = None
        # Only on a real desktop: an offscreen test run must not grab keys.
        if sys.platform == "win32" and QGuiApplication.platformName() == "windows":
            self.hotkeys = GlobalHotkeys(window, {
                "bypass": window.bypass_action.toggle,
                "next-preset": self.next_preset,
                "show": self.show_window,
            })
            self.hotkeys.apply(settings.hotkeys())
        if (QGuiApplication.platformName() == "windows"
                and QSystemTrayIcon.isSystemTrayAvailable()):
            self.icon.show()

    def _rebuild_menu(self) -> None:
        menu = self.menu
        menu.clear()
        menu.addAction("Show editor").triggered.connect(self.show_window)
        menu.addAction(self.window.bypass_action)
        presets = menu.addMenu("Load preset")
        names = self._preset_names()
        for name in names[:60]:
            presets.addAction(name[:-4]).triggered.connect(
                lambda _c=False, n=name: self._load(n)
            )
        presets.setEnabled(bool(names))
        menu.addSeparator()
        menu.addAction("Quit").triggered.connect(self.window.quit)

    def _preset_names(self) -> list[str]:
        folder = self.window.presets_dir()
        try:
            return sorted(n for n in os.listdir(folder) if n.lower().endswith(".txt"))
        except OSError:
            return []

    def _load(self, name: str) -> None:
        self.window._last_preset = name
        self.window.load_preset_path(os.path.join(self.window.presets_dir(), name))
        self.icon.showMessage("Preset loaded", name[:-4], QSystemTrayIcon.Information, 2000)

    def next_preset(self) -> None:
        names = self._preset_names()
        if not names:
            return
        current = getattr(self.window, "_last_preset", None)
        index = (names.index(current) + 1) % len(names) if current in names else 0
        self._load(names[index])

    def show_window(self) -> None:
        self.window.showNormal()
        self.window.raise_()
        self.window.activateWindow()

    def _on_activated(self, reason) -> None:
        if reason in (QSystemTrayIcon.Trigger, QSystemTrayIcon.DoubleClick):
            self.show_window()

    def shutdown(self) -> None:
        if self.hotkeys is not None:
            self.hotkeys.clear()
        self.icon.hide()
