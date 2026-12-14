"""User preferences, stored with QSettings (the registry on Windows).

One small typed accessor per preference keeps key names and defaults in one
place. The old JSON theme file is read once as a fallback so an upgrade keeps
the user's theme.
"""

from __future__ import annotations

import json
import os

from PySide6.QtCore import QByteArray, QSettings

#: Tests point this elsewhere so they never touch the user's preferences.
ORGANISATION = os.environ.get("APOEDITOR_SETTINGS_ORG", "ApoEditor")
APPLICATION = "ApoEditor"

#: The pre-2.0 theme preference file.
_LEGACY_THEME_FILE = os.path.join(os.path.expanduser("~"), ".apoeditor_theme.json")


def _store() -> QSettings:
    return QSettings(ORGANISATION, APPLICATION)


def get(key: str, default=None):
    return _store().value(key, default)


def set(key: str, value) -> None:  # noqa: A001 (mirrors QSettings)
    _store().setValue(key, value)


def get_bool(key: str, default: bool = False) -> bool:
    value = _store().value(key, default)
    if isinstance(value, str):
        return value.lower() in ("1", "true", "yes")
    return bool(value)


def get_bytes(key: str) -> QByteArray | None:
    value = _store().value(key)
    return value if isinstance(value, QByteArray) else None


# -- theme -----------------------------------------------------------------
def theme() -> str | None:
    value = _store().value("ui/theme")
    if value:
        return str(value)
    try:
        with open(_LEGACY_THEME_FILE, "r", encoding="utf-8") as handle:
            return json.load(handle).get("theme")
    except (OSError, ValueError):
        return None


def set_theme(key: str) -> None:
    set("ui/theme", key)


# -- behaviour -------------------------------------------------------------
def minimize_to_tray() -> bool:
    return get_bool("tray/minimize", False)


def set_minimize_to_tray(enabled: bool) -> None:
    set("tray/minimize", enabled)


def update_check_enabled() -> bool:
    return get_bool("updates/check", False)


def set_update_check_enabled(enabled: bool) -> None:
    set("updates/check", enabled)


def last_update_check() -> float:
    try:
        return float(get("updates/last", 0.0))
    except (TypeError, ValueError):
        return 0.0


def set_last_update_check(timestamp: float) -> None:
    set("updates/last", timestamp)


# -- cloud sync --------------------------------------------------------------
def cloud_project() -> tuple[str, str]:
    """(Supabase project URL, anon key); the baked-in project unless overridden."""
    from .cloud import DEFAULT_ANON_KEY, DEFAULT_URL

    url = str(get("cloud/url", "") or "").strip() or DEFAULT_URL
    key = str(get("cloud/anonKey", "") or "").strip() or DEFAULT_ANON_KEY
    return url, key


def set_cloud_project(url: str, key: str) -> None:
    set("cloud/url", url.strip())
    set("cloud/anonKey", key.strip())


def cloud_follow() -> bool:
    return get_bool("cloud/follow", True)


def set_cloud_follow(enabled: bool) -> None:
    set("cloud/follow", enabled)


def hotkeys() -> dict[str, str]:
    """Global hotkeys, action -> key sequence text (empty = disabled)."""
    defaults = {"bypass": "Ctrl+Alt+B", "next-preset": "", "show": ""}
    stored = get("hotkeys/map")
    if isinstance(stored, str):
        try:
            defaults.update(json.loads(stored))
        except ValueError:
            pass
    return defaults


def set_hotkeys(mapping: dict[str, str]) -> None:
    set("hotkeys/map", json.dumps(mapping))
