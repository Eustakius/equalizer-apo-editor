"""The AutoEQ and OPRA headphone databases that Peace ships, decoded.

Peace stores thousands of measured headphone corrections, compressed, in
Equalizer APO's config directory. This module reads them into a searchable
catalogue and builds ordinary APO presets from them, optionally stacked with a
device-independent voicing from presets/voicing/.

Database format, for reference:

    D<model name>
    A<preamp> then repeated <M|I|P><freq>G<gain>Q<q>
        M = low shelf (LSC)   I = high shelf (HSC)   P = peaking (PK)
"""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

from .config.parser import parse_config
from .dsp import analysis
from .paths import resource_path

BAND_TYPES = {"M": "LSC", "I": "HSC", "P": "PK"}
BAND_RE = re.compile(r"([MIP])(-?[\d.]+)G(-?[\d.]+)Q(-?[\d.]+)")
PREAMP_RE = re.compile(r"^A(-?[\d.]+)")

DATABASES = [
    "AutoEQCompressedHarman5.txt",
    "AutoEQCompressedIEF5.txt",
    "AutoEQCompressedIEFBass5.txt",
    "OPRAEQCompressed5.txt",
]

#: (type, fc, gain, q)
Band = tuple[str, float, float, float]


def database_paths(config_dir: str) -> list[str]:
    return [
        os.path.join(config_dir, name)
        for name in DATABASES
        if os.path.isfile(os.path.join(config_dir, name))
    ]


def iter_models(path: str):
    """Yield (model name, compressed entry) pairs from one database file."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        lines = handle.read().splitlines()
    current = None
    for line in lines:
        if line.startswith("D") and len(line) > 1:
            current = line[1:].strip()
        elif line.startswith("A") and "G" in line and current:
            yield current, line
            current = None


def decode(entry: str) -> tuple[float, list[Band]]:
    """Compressed entry -> (database preamp, [(type, fc, gain, q), ...])."""
    match = PREAMP_RE.match(entry)
    preamp = float(match.group(1)) if match else 0.0
    bands = [
        (BAND_TYPES[code], float(fc), float(gain), float(q))
        for code, fc, gain, q in BAND_RE.findall(entry)
    ]
    return preamp, bands


def bands_text(bands: list[Band]) -> str:
    return "\n".join(
        f"Filter {i}: ON {t} Fc {f:g} Hz Gain {g:g} dB Q {q:g}"
        for i, (t, f, g, q) in enumerate(bands, 1)
    )


def safe_preamp(bands: list[Band], extra: list[Band] | None = None) -> tuple[float, float]:
    """(preamp that cancels the chain's measured peak, that peak)."""
    lines = parse_config(bands_text(list(bands) + list(extra or [])))
    return analysis.auto_preamp(lines)


@dataclass
class Model:
    name: str
    source: str
    entry: str

    def decode(self) -> tuple[float, list[Band]]:
        return decode(self.entry)


class Catalogue:
    """Every model across the installed databases; first database wins."""

    def __init__(self, models: dict[str, Model] | None = None, sources: int = 0) -> None:
        self.models = models or {}
        self.sources = sources
        self._lowered = {name: name.lower() for name in self.models}

    @classmethod
    def load(cls, config_dir: str) -> "Catalogue":
        paths = database_paths(config_dir)
        models: dict[str, Model] = {}
        for path in paths:
            source = os.path.basename(path)
            for name, entry in iter_models(path):
                models.setdefault(name, Model(name, source, entry))
        return cls(models, len(paths))

    def __len__(self) -> int:
        return len(self.models)

    def __contains__(self, name: str) -> bool:
        return name in self.models

    def get(self, name: str) -> Model | None:
        return self.models.get(name)

    def search(self, query: str, limit: int = 200) -> list[str]:
        """Models containing every word of the query, best matches first."""
        tokens = query.lower().split()
        if not tokens:
            return sorted(self.models)[:limit]
        needle = " ".join(tokens)
        hits = [
            name for name, lowered in self._lowered.items()
            if all(token in lowered for token in tokens)
        ]

        whole_words = [re.compile(rf"(?<!\w){re.escape(t)}(?!\w)") for t in tokens]

        def rank(name: str):
            lowered = self._lowered[name]
            return (
                lowered != needle,
                # "hd 600" should find the HD 600 before the HD 6000.
                not all(word.search(lowered) for word in whole_words),
                not lowered.startswith(needle),
                needle not in lowered,
                len(name),
                lowered,
            )

        return sorted(hits, key=rank)[:limit]


# ---------------------------------------------------------------------------
# Voicings and preset text
# ---------------------------------------------------------------------------
def voicing_dir() -> str:
    return resource_path("presets", "voicing")


def voicing_names() -> list[str]:
    folder = voicing_dir()
    if not os.path.isdir(folder):
        return []
    return sorted(f[:-4] for f in os.listdir(folder) if f.lower().endswith(".txt"))


def load_voicing(name: str) -> list[Band]:
    """A voicing preset's enabled filters, ready to stack on a correction."""
    path = os.path.join(voicing_dir(), f"{name}.txt")
    with open(path, encoding="utf-8") as handle:
        lines = parse_config(handle.read())
    return [
        (line.filter_type, line.fc, line.gain, line.q)
        for line in lines
        if line.key == "filter" and line.enabled
    ]


def build_preset(model: Model, voicing: str | None = None) -> tuple[str, str]:
    """(title, APO preset text) for a model, optionally with a voicing on top."""
    db_preamp, bands = model.decode()
    extra = load_voicing(voicing) if voicing else []
    preamp, peak = safe_preamp(bands, extra)

    title = model.name + (f" - {voicing}" if voicing else "")
    out = [
        f"# {title}",
        f"# AutoEQ correction decoded from {model.source}.",
        f"# Database preamp {db_preamp:g} dB; recomputed here as {preamp:.1f} dB",
        f"# by cancelling the measured chain peak of {peak:+.1f} dB.",
    ]
    if extra:
        out.append(f"# Filters {len(bands) + 1}+ are the {voicing} voicing.")
    out += ["", f"Preamp: {preamp:.1f} dB", bands_text(list(bands) + list(extra))]
    return title, "\n".join(out) + "\n"


def sanitise(name: str) -> str:
    """A model or title made safe as a Windows file name."""
    return re.sub(r'[<>:"/\\|?*]', "-", name).strip()
