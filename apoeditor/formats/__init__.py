"""Import and export of EQ formats other tools use.

Every importer turns foreign text into the editor's line model, so an
imported file is edited exactly like a native one. Exporters take the line
model and return text for the other tool.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Callable

from . import exporters, importers


@dataclass(frozen=True)
class Format:
    key: str
    name: str
    #: File dialog filter, e.g. "Text files (*.txt)".
    pattern: str
    function: Callable


IMPORTERS = [
    Format("apo", "Equalizer APO / AutoEQ ParametricEQ", "Text files (*.txt)",
           importers.import_apo),
    Format("rew", "REW filter settings", "Text files (*.txt)", importers.import_rew),
    Format("wavelet", "Wavelet / AutoEQ GraphicEQ", "Text files (*.txt)",
           importers.import_wavelet),
    Format("peace", "Peace preset", "Peace presets (*.peace)", importers.import_peace),
]

EXPORTERS = [
    Format("apo", "Equalizer APO (Includes inlined)", "Text files (*.txt)",
           exporters.export_apo),
    Format("parametric", "AutoEQ ParametricEQ", "Text files (*.txt)",
           exporters.export_parametric),
    Format("wavelet", "Wavelet GraphicEQ", "Text files (*.txt)",
           exporters.export_wavelet),
]


def importer(key: str) -> Format:
    return next(f for f in IMPORTERS if f.key == key)


def exporter(key: str) -> Format:
    return next(f for f in EXPORTERS if f.key == key)


def detect(text: str, filename: str = "") -> str:
    """Best guess at which importer fits this text."""
    if filename.lower().endswith(".peace") or text.lstrip().startswith("["):
        return "peace"
    if "Filter Settings file" in text or "Room EQ V" in text:
        return "rew"
    rows = [row for row in text.splitlines() if row.strip()]
    if len(rows) == 1 and rows[0].strip().lower().startswith("graphiceq:"):
        return "wavelet"
    return "apo"


def import_text(text: str, filename: str = "", key: str | None = None):
    """(lines, warnings) using the named importer, or the detected one."""
    return importer(key or detect(text, filename)).function(text)
