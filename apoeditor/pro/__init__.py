"""Optional "Pro" features: live spectrum analyzer and measurement sweeps.

They need numpy and the soundcard package (WASAPI loopback and microphone
capture), which would more than double the size of the lean build, so they
are only offered when those packages are importable:

    pip install -r requirements-pro.txt

Nothing outside this package imports numpy or soundcard.
"""

from __future__ import annotations


def missing() -> list[str]:
    """Packages the Pro features still need; empty when they are available."""
    needed = []
    for name in ("numpy", "soundcard"):
        try:
            __import__(name)
        except Exception:  # soundcard raises more than ImportError without WASAPI
            needed.append(name)
    return needed


def available() -> bool:
    return not missing()
