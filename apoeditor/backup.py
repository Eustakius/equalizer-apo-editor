"""Rotating backups of configuration files.

Taken at the start of every editing session and before anything that replaces
the whole file (Load preset, import, bypass), so a bad edit made with instant
mode on is always one restore away.
"""

from __future__ import annotations

import hashlib
import os
import re
import shutil
import time

#: Backups kept per configuration file.
KEEP = 30

_STAMP = re.compile(r"^(\d{8}-\d{6})(?:-\d+)?\.txt$")


def data_dir() -> str:
    """Per-user data folder; APOEDITOR_DATA_DIR overrides it (tests)."""
    override = os.environ.get("APOEDITOR_DATA_DIR")
    if override:
        return override
    base = os.environ.get("LOCALAPPDATA") or os.path.expanduser("~")
    return os.path.join(base, "ApoEditor")


def backup_root() -> str:
    return os.path.join(data_dir(), "backups")


def backup_dir(config_path: str, root: str | None = None) -> str:
    """One folder per configuration file, named readably and uniquely."""
    absolute = os.path.normcase(os.path.abspath(config_path))
    digest = hashlib.sha1(absolute.encode("utf-8")).hexdigest()[:8]
    name = os.path.splitext(os.path.basename(config_path))[0] or "config"
    return os.path.join(root or backup_root(), f"{name}-{digest}")


def list_backups(config_path: str, root: str | None = None) -> list[str]:
    """Backup files for this configuration, newest first."""
    folder = backup_dir(config_path, root)
    if not os.path.isdir(folder):
        return []
    names = [n for n in os.listdir(folder) if _STAMP.match(n)]
    return [os.path.join(folder, n) for n in sorted(names, key=_order, reverse=True)]


def _order(name: str) -> tuple[str, int]:
    """(stamp, suffix) of a backup name.

    Same-second backups carry -1, -2... suffixes, which sort as text before
    the unsuffixed name, so ordering must be numeric on the suffix.
    """
    stem = name[:-4]
    suffix = stem[16:]
    return stem[:15], int(suffix) if suffix else 0


def create_backup(config_path: str, root: str | None = None, keep: int = KEEP) -> str | None:
    """Copy the file into its backup folder; returns the copy, or None.

    Identical consecutive backups are not duplicated, and only the newest
    `keep` are retained.
    """
    if not os.path.isfile(config_path):
        return None
    folder = backup_dir(config_path, root)
    os.makedirs(folder, exist_ok=True)

    existing = list_backups(config_path, root)
    if existing and _same_content(existing[0], config_path):
        return existing[0]

    stamp = time.strftime("%Y%m%d-%H%M%S")
    # Within one second, number past the highest suffix used so far: reusing
    # a name freed by rotation would make the newest copy sort as the oldest.
    same_second = [_order(os.path.basename(p)) for p in existing
                   if os.path.basename(p).startswith(stamp)]
    if same_second:
        target = os.path.join(folder, f"{stamp}-{max(s for _, s in same_second) + 1}.txt")
    else:
        target = os.path.join(folder, f"{stamp}.txt")
    shutil.copy2(config_path, target)

    for old in list_backups(config_path, root)[keep:]:
        try:
            os.remove(old)
        except OSError:
            pass
    return target


def _same_content(a: str, b: str) -> bool:
    try:
        with open(a, "rb") as first, open(b, "rb") as second:
            return first.read() == second.read()
    except OSError:
        return False


def describe(path: str) -> str:
    """'2026-12-08 14:03:12' from a backup file name."""
    match = _STAMP.match(os.path.basename(path))
    if not match:
        return os.path.basename(path)
    raw = match.group(1)
    return f"{raw[0:4]}-{raw[4:6]}-{raw[6:8]} {raw[9:11]}:{raw[11:13]}:{raw[13:15]}"
