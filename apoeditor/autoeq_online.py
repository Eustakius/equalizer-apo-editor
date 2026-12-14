"""The AutoEQ project's published results, fetched from GitHub on demand.

AutoEQ (https://github.com/jaakkopasanen/AutoEq, MIT licence) publishes one
folder per headphone and measurement source, each holding a ready
Equalizer APO preset (`<model> ParametricEQ.txt`) and a CSV with the raw
measurement and the target it was corrected towards. `results/INDEX.md` lists
them all, about 9,000 profiles from many measurement sources.

Only the index is downloaded up front (cached for a week); a profile's files
are fetched when it is selected and cached under the data folder, so the
library keeps working offline for everything already viewed.
"""

from __future__ import annotations

import os
import re
import time
import urllib.parse
import urllib.request
from dataclasses import dataclass

from . import __version__
from .backup import data_dir

RESULTS = "https://raw.githubusercontent.com/jaakkopasanen/AutoEq/master/results/"
INDEX_URL = RESULTS + "INDEX.md"
INDEX_MAX_AGE = 7 * 24 * 60 * 60
TIMEOUT = 15

_ENTRY = re.compile(r"^- \[(?P<name>.+?)\]\(\./(?P<path>[^)]+(?:\([^)]*\)[^)]*)*)\) by (?P<source>.+?)(?: on (?P<rig>.+))?$")


@dataclass(frozen=True)
class Profile:
    name: str
    source: str
    rig: str
    #: URL-encoded folder relative to results/.
    path: str

    @property
    def label(self) -> str:
        return f"{self.name}   · {self.source}" + (f" ({self.rig})" if self.rig else "")

    def url(self, suffix: str) -> str:
        """URL of a file in this profile's folder, e.g. suffix ' ParametricEQ.txt'."""
        filename = urllib.parse.quote(self.name + suffix)
        return RESULTS + self.path + "/" + filename


def cache_dir() -> str:
    return os.path.join(data_dir(), "autoeq-online")


def _get(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": f"ApoEditor/{__version__}"})
    with urllib.request.urlopen(request, timeout=TIMEOUT) as response:
        return response.read().decode("utf-8", errors="replace")


def _cached(url: str, name: str, max_age: float | None = None, refresh: bool = False) -> str:
    """Text at `url`, from the cache when present (and young enough)."""
    path = os.path.join(cache_dir(), name)
    fresh = os.path.isfile(path) and (
        max_age is None or time.time() - os.path.getmtime(path) < max_age
    )
    if fresh and not refresh:
        with open(path, "r", encoding="utf-8") as handle:
            return handle.read()
    try:
        text = _get(url)
    except OSError:
        if os.path.isfile(path):  # offline: an old copy beats nothing
            with open(path, "r", encoding="utf-8") as handle:
                return handle.read()
        raise
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as handle:
        handle.write(text)
    return text


def parse_index(text: str) -> list[Profile]:
    profiles = []
    for line in text.splitlines():
        match = _ENTRY.match(line.strip())
        if match:
            profiles.append(Profile(
                match.group("name"), match.group("source"),
                match.group("rig") or "", match.group("path"),
            ))
    return profiles


def load_index(refresh: bool = False) -> list[Profile]:
    """All profiles (blocking network on the first call of the week)."""
    return parse_index(_cached(INDEX_URL, "INDEX.md", INDEX_MAX_AGE, refresh))


def _profile_file(profile: Profile, suffix: str) -> str:
    safe = re.sub(r'[<>:"/\\|?*]', "-", f"{profile.source} - {profile.rig} - {profile.name}{suffix}")
    return _cached(profile.url(suffix), os.path.join("profiles", safe))


def parametric_eq(profile: Profile) -> str:
    """The profile's Equalizer APO preset text."""
    return _profile_file(profile, " ParametricEQ.txt")


def curves(profile: Profile) -> tuple[list[float], list[float], list[float]]:
    """(frequencies, raw measurement dB, target dB) from the profile's CSV."""
    return parse_curves(_profile_file(profile, ".csv"))


def parse_curves(text: str) -> tuple[list[float], list[float], list[float]]:
    rows = [row.split(",") for row in text.strip().splitlines()]
    header = [h.strip().lower() for h in rows[0]]
    f_col, raw_col = header.index("frequency"), header.index("raw")
    target_col = header.index("target") if "target" in header else None
    freqs, raw, target = [], [], []
    for row in rows[1:]:
        try:
            freqs.append(float(row[f_col]))
            raw.append(float(row[raw_col]))
            target.append(float(row[target_col]) if target_col is not None and row[target_col] else 0.0)
        except (ValueError, IndexError):
            continue
    return freqs, raw, target


def search(profiles: list[Profile], query: str, limit: int = 300) -> list[Profile]:
    """Profiles whose name (or source) contains every word, best first."""
    tokens = query.lower().split()
    if not tokens:
        return profiles[:limit]
    needle = " ".join(tokens)
    words = [re.compile(rf"(?<!\w){re.escape(t)}(?!\w)") for t in tokens]
    hits = []
    for profile in profiles:
        haystack = f"{profile.name} {profile.source}".lower()
        if all(t in haystack for t in tokens):
            name = profile.name.lower()
            rank = (name != needle, not all(w.search(name) for w in words),
                    not name.startswith(needle), len(profile.name), name)
            hits.append((rank, profile))
    hits.sort(key=lambda pair: pair[0])
    return [profile for _rank, profile in hits[:limit]]
