"""Opt-in check for a newer release on GitHub.

Off by default (Preferences). When on, it asks GitHub's public releases API at
most once a day, sends nothing but the request itself, and only ever shows a
notice: it never downloads or installs anything.
"""

from __future__ import annotations

import json
import re
import time
import urllib.request

from . import __version__

REPOSITORY = "Eustakius/equalizer-apo-editor"
RELEASES_API = f"https://api.github.com/repos/{REPOSITORY}/releases/latest"
RELEASES_PAGE = f"https://github.com/{REPOSITORY}/releases/latest"
INTERVAL = 24 * 60 * 60


def parse_version(text: str) -> tuple[int, ...]:
    """'v2.1.0' -> (2, 1, 0); anything unparseable is (0,)."""
    numbers = re.findall(r"\d+", text.split("-", 1)[0])
    return tuple(int(n) for n in numbers[:3]) or (0,)


def is_newer(latest: str, current: str = __version__) -> bool:
    return parse_version(latest) > parse_version(current)


def due(last_check: float, now: float | None = None) -> bool:
    return (now if now is not None else time.time()) - last_check >= INTERVAL


def fetch_latest(timeout: float = 6.0) -> tuple[str, str] | None:
    """(tag, release page URL) of the latest release, or None on any failure."""
    request = urllib.request.Request(
        RELEASES_API,
        headers={"Accept": "application/vnd.github+json",
                 "User-Agent": f"ApoEditor/{__version__}"},
    )
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            data = json.load(response)
    except (OSError, ValueError):
        return None
    tag = data.get("tag_name")
    if not isinstance(tag, str):
        return None
    return tag, data.get("html_url") or RELEASES_PAGE
