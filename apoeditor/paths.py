"""Locate the Equalizer APO installation and its configuration directory."""

from __future__ import annotations

import os
import sys


def resource_path(*parts: str) -> str:
    """Path to a bundled data file (presets/, targets/).

    In the PyInstaller build data lives next to the bundled modules
    (`sys._MEIPASS`); from a source checkout it is the repository root.
    """
    base = getattr(sys, "_MEIPASS", None)
    if base is None:
        base = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


def registry_values() -> dict[str, str]:
    """InstallPath / ConfigPath as Equalizer APO's installer recorded them.

    Values are returned even when they point at missing folders: a stale
    path after a renamed install is exactly what the health check reports.
    """
    try:
        import winreg
    except ImportError:
        return {}
    values: dict[str, str] = {}
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for access in (winreg.KEY_READ, winreg.KEY_READ | winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\EqualizerAPO", 0, access) as key:
                    for name in ("InstallPath", "ConfigPath"):
                        if name in values:
                            continue
                        try:
                            value, _ = winreg.QueryValueEx(key, name)
                        except OSError:
                            continue
                        if value:
                            values[name] = str(value)
            except OSError:
                continue
    return values


def _from_registry() -> str | None:
    try:
        import winreg
    except ImportError:
        return None
    for hive in (winreg.HKEY_LOCAL_MACHINE, winreg.HKEY_CURRENT_USER):
        for access in (winreg.KEY_READ, winreg.KEY_READ | winreg.KEY_WOW64_64KEY):
            try:
                with winreg.OpenKey(hive, r"SOFTWARE\EqualizerAPO", 0, access) as key:
                    path, _ = winreg.QueryValueEx(key, "InstallPath")
                    if path and os.path.isdir(path):
                        return path
            except OSError:
                continue
    return None


def find_install_dir() -> str:
    """Best guess at the Equalizer APO directory containing EqualizerAPO.dll."""
    from_registry = _from_registry()
    if from_registry:
        return from_registry

    # This package normally lives in <install>\ApoEditor\apoeditor.
    parent = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    if os.path.isdir(os.path.join(parent, "config")):
        return parent

    for candidate in (
        r"C:\Program Files\EqualizerAPO",
        r"C:\Program Files (x86)\EqualizerAPO",
    ):
        if os.path.isdir(candidate):
            return candidate
    return parent


def find_config_dir() -> str:
    config = os.path.join(find_install_dir(), "config")
    return config if os.path.isdir(config) else find_install_dir()


def default_config_path() -> str:
    return os.path.join(find_config_dir(), "config.txt")
