"""Checks that Equalizer APO is actually able to process audio.

Equalizer APO fails silently: a stale registry path, a missing DLL or a
device without the APO installed all leave audio untouched with no error.
Each check here returns findings with a plain-language fix.
"""

from __future__ import annotations

import os
from dataclasses import dataclass

from . import devices, paths
from .config.model import ConvolutionLine, IncludeLine, UnknownLine
from .config.parser import parse_config
from .dsp import analysis

OK, WARNING, ERROR = "ok", "warning", "error"


@dataclass
class Finding:
    level: str
    title: str
    detail: str = ""
    fix: str = ""


def check_installation(registry: dict[str, str] | None = None) -> list[Finding]:
    registry = paths.registry_values() if registry is None else registry
    findings: list[Finding] = []

    install = registry.get("InstallPath")
    if not install:
        findings.append(Finding(
            ERROR, "Equalizer APO is not registered",
            "No InstallPath under HKLM\\SOFTWARE\\EqualizerAPO.",
            "Install Equalizer APO from its official release page.",
        ))
    elif not os.path.isdir(install):
        findings.append(Finding(
            ERROR, "Install folder is missing",
            f"The registry points at {install}, which does not exist.",
            "The folder was probably moved or renamed. Reinstall Equalizer APO "
            "instead of renaming, and check the installer's path field: it "
            "pre-fills the stale value.",
        ))
    elif not os.path.isfile(os.path.join(install, "EqualizerAPO.dll")):
        findings.append(Finding(
            ERROR, "EqualizerAPO.dll is missing",
            f"{install} has no EqualizerAPO.dll.",
            "Reinstall Equalizer APO.",
        ))
    else:
        findings.append(Finding(OK, "Equalizer APO is installed", install))

    config = registry.get("ConfigPath")
    if config and not os.path.isdir(config):
        findings.append(Finding(
            ERROR, "Config folder is missing",
            f"The driver reads {config}, which does not exist, so no "
            "configuration is applied.",
            "Reinstall Equalizer APO so ConfigPath points at a real folder.",
        ))
    elif config:
        findings.append(Finding(OK, "Config folder found", config))
    return findings


def check_devices(endpoints: list | None = None) -> list[Finding]:
    if endpoints is None:
        endpoints = devices.list_devices("Render", include_unplugged=False)
    if not endpoints:
        return [Finding(WARNING, "No active playback devices found")]
    with_apo = [d for d in endpoints if d.apo_installed]
    if not with_apo:
        return [Finding(
            ERROR, "No playback device has Equalizer APO",
            "Equalizer APO only processes devices it is installed on.",
            "Open Devices and install it on your headphones or speakers, then "
            "restart the audio service when asked.",
        )]
    names = ", ".join(d.display_name for d in with_apo)
    findings = [Finding(OK, f"Installed on {len(with_apo)} device(s)", names)]
    without = [d for d in endpoints if not d.apo_installed]
    if without:
        findings.append(Finding(
            WARNING, f"{len(without)} active device(s) without Equalizer APO",
            ", ".join(d.display_name for d in without),
            "Install it from Devices if you use them.",
        ))
    return findings


def check_config(path: str, fs: float = 48000.0) -> list[Finding]:
    if not os.path.isfile(path):
        return [Finding(
            ERROR, "config.txt is missing", path,
            "Save a configuration to create it.",
        )]
    try:
        with open(path, "r", encoding="utf-8-sig", errors="replace") as handle:
            lines = parse_config(handle.read())
    except OSError as error:
        return [Finding(ERROR, "config.txt cannot be read", str(error))]

    findings: list[Finding] = []
    base = os.path.dirname(os.path.abspath(path))

    unknown = [line for line in lines if isinstance(line, UnknownLine) and line.enabled]
    if unknown:
        findings.append(Finding(
            WARNING, f"{len(unknown)} line(s) Equalizer APO may not understand",
            "; ".join(line.raw for line in unknown[:3]),
            "Check them for typos. A line the driver cannot parse is ignored.",
        ))

    for line in lines:
        if isinstance(line, (IncludeLine, ConvolutionLine)) and line.enabled:
            target = line.path.strip().strip('"')
            if not os.path.isabs(target):
                target = os.path.join(base, target)
            if not os.path.isfile(target):
                findings.append(Finding(
                    ERROR, f"{line.display_name} file not found", line.path,
                    "Fix the path or remove the line.",
                ))

    notes: list = []
    responses = analysis.compute_response(
        lines, analysis.log_frequencies(10.0, 22000.0, 2048), fs=fs,
        base_dir=base, notes=notes, compute_ir=True,
    )
    peak = analysis.peak_gain_db(responses)
    if peak > 0.05:
        findings.append(Finding(
            WARNING, f"Peak gain is {peak:+.1f} dB",
            "Loud passages will clip.",
            "Use Auto preamp to lower the preamp by the peak.",
        ))
    if any(kind == analysis.NOTE_INCLUDE_LOOP for kind, _ in notes):
        findings.append(Finding(ERROR, "Include loop", "A file includes itself."))

    if not findings:
        findings.append(Finding(OK, "Configuration looks healthy", path))
    return findings


def run_all(config_path: str) -> list[Finding]:
    return check_installation() + check_devices() + check_config(config_path)


def worst_level(findings: list[Finding]) -> str:
    levels = {f.level for f in findings}
    return ERROR if ERROR in levels else WARNING if WARNING in levels else OK
