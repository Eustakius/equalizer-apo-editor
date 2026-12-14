"""Two-way sync between the Presets folder and the user's cloud presets.

What syncs: `*.txt` files at the top of the config's `Presets` folder and in
its `Voicings` subfolder. Their cloud name is the relative path without
`.txt` (`Warm`, `Voicings/Cinematic`). config.txt and every other file are
never touched.

A local index remembers, per preset, the cloud id, the text hash and the
cloud `updated_at` seen at the last sync, so each side's changes can be told
apart:

    only here           -> upload           only in the cloud -> download
    changed here only   -> upload           changed there only -> download
    changed on both     -> keep both: the cloud copy is saved next to yours as
                           "<name> (from <device>).txt"
    deleted here        -> deleted in the cloud (a tombstone other devices see)
    deleted elsewhere   -> the local file moves to the sync trash, unless it was
                           edited here since, in which case it is uploaded again
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import time
from dataclasses import dataclass, field

from .backup import data_dir
from .cloud import Cloud

SUBFOLDERS = ("", "Voicings")


@dataclass
class SyncReport:
    uploaded: list[str] = field(default_factory=list)
    downloaded: list[str] = field(default_factory=list)
    deleted_remote: list[str] = field(default_factory=list)
    deleted_local: list[str] = field(default_factory=list)
    conflicts: list[str] = field(default_factory=list)

    def summary(self) -> str:
        parts = [f"{len(v)} {k}" for k, v in (
            ("uploaded", self.uploaded), ("downloaded", self.downloaded),
            ("deleted in the cloud", self.deleted_remote), ("moved to the sync trash", self.deleted_local),
            ("kept both after a conflict", self.conflicts)) if v]
        return ", ".join(parts) if parts else "everything was already in sync"


def _normalise(text: str) -> str:
    return text.replace("\r\n", "\n").rstrip("\n") + "\n"


def _hash(text: str) -> str:
    return hashlib.sha256(_normalise(text).encode("utf-8")).hexdigest()


_SAFE = re.compile(r"^[^<>:\"\\|?*/]+(/[^<>:\"\\|?*/]+)?$")


def _safe_name(name: str) -> bool:
    """Cloud names map to files: refuse anything that could escape the folder.

    Allowed: `Name` or `Voicings/Name`, without path separators or `..`.
    """
    if not _SAFE.match(name) or ".." in name or name.strip() != name:
        return False
    return "/" not in name or name.split("/", 1)[0] == "Voicings"


def _path(folder: str, name: str) -> str:
    return os.path.join(folder, *name.split("/")) + ".txt"


def local_presets(folder: str) -> dict[str, str]:
    out = {}
    for sub in SUBFOLDERS:
        directory = os.path.join(folder, sub) if sub else folder
        try:
            names = os.listdir(directory)
        except OSError:
            continue
        for filename in names:
            path = os.path.join(directory, filename)
            if filename.lower().endswith(".txt") and os.path.isfile(path):
                name = (f"{sub}/" if sub else "") + filename[:-4]
                with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
                    out[name] = handle.read()
    return out


class Index:
    def __init__(self, path: str) -> None:
        self.path = path
        try:
            with open(path, "r", encoding="utf-8") as handle:
                self.data = json.load(handle)
        except (OSError, ValueError):
            self.data = {}

    def entries(self, account: str) -> dict:
        return self.data.setdefault(account, {})

    def save(self) -> None:
        os.makedirs(os.path.dirname(self.path), exist_ok=True)
        temporary = self.path + ".tmp"
        with open(temporary, "w", encoding="utf-8") as handle:
            json.dump(self.data, handle, indent=1)
        os.replace(temporary, self.path)


def default_index_path() -> str:
    return os.path.join(data_dir(), "sync.json")


def sync(cloud: Cloud, folder: str, index_path: str | None = None) -> SyncReport:
    report = SyncReport()
    os.makedirs(folder, exist_ok=True)
    index = Index(index_path or default_index_path())
    # One index section per account and folder: switching either never mixes state.
    known = index.entries(f"{cloud._uid()}|{os.path.normcase(os.path.abspath(folder))}")

    local = local_presets(folder)
    remote = {row["name"]: row for row in cloud.list_presets() if _safe_name(row["name"])}

    def remember(name: str, row: dict, text: str) -> None:
        known[name] = {"id": row["id"], "hash": _hash(text), "remote_updated": row["updated_at"]}

    def write_local(name: str, text: str) -> None:
        path = _path(folder, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8", newline="\r\n") as handle:
            handle.write(_normalise(text))

    for name in sorted(set(local) | set(remote)):
        text = local.get(name)
        row = remote.get(name)
        seen = known.get(name)
        local_changed = text is not None and (seen is None or _hash(text) != seen["hash"])
        # By text, not updated_at: sharing or unsharing also bumps updated_at.
        remote_changed = row is not None and (seen is None or _hash(row["body"]) != seen["hash"])

        if text is not None and (row is None or (row["deleted"] and local_changed)):
            # New here, or edited here after another device deleted it.
            remember(name, cloud.upsert_preset(name, _normalise(text)), text)
            report.uploaded.append(name)
        elif text is None and row is not None:
            if row["deleted"]:
                known.pop(name, None)
            elif seen is not None and not remote_changed:
                # Had it, deleted it here, nobody changed it since: delete everywhere.
                cloud.delete_preset(row["id"])
                known.pop(name, None)
                report.deleted_remote.append(name)
            else:
                write_local(name, row["body"])
                remember(name, row, row["body"])
                report.downloaded.append(name)
        elif text is not None and row is not None:
            if row["deleted"]:
                # Deleted elsewhere, untouched here: follow the deletion, recoverably.
                trash = os.path.join(data_dir(), "sync-trash", time.strftime("%Y%m%d-%H%M%S"))
                os.makedirs(trash, exist_ok=True)
                shutil.move(_path(folder, name), os.path.join(trash, os.path.basename(_path(folder, name))))
                known.pop(name, None)
                report.deleted_local.append(name)
            elif _hash(text) == _hash(row["body"]):
                remember(name, row, text)
            elif local_changed and not remote_changed:
                remember(name, cloud.upsert_preset(name, _normalise(text)), text)
                report.uploaded.append(name)
            elif remote_changed and not local_changed:
                write_local(name, row["body"])
                remember(name, row, row["body"])
                report.downloaded.append(name)
            else:
                # Both sides changed: keep both, nothing is lost.
                device = re.sub(r'[<>:"/\\|?*]', "-", row.get("device_hint") or "another device")
                copy_name = f"{name} (from {device})"
                write_local(copy_name, row["body"])
                remember(copy_name, cloud.upsert_preset(copy_name, _normalise(row["body"])), row["body"])
                remember(name, cloud.upsert_preset(name, _normalise(text)), text)
                report.conflicts.append(name)
    index.save()
    return report
