"""Object model for Equalizer APO configuration lines.

Every line of a config file is represented by one ConfigLine subclass. Each class
knows how to render itself back to config syntax and describes its editable
parameters, so the UI can build the right widgets without knowing the details.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any


def fmt_num(value: float) -> str:
    """Format a number the way Equalizer APO writes them: no trailing zeros."""
    if value is None:
        return "0"
    if float(value).is_integer():
        return str(int(value))
    return f"{value:.6f}".rstrip("0").rstrip(".")


# Parameter kinds understood by the UI layer.
FLOAT = "float"
INT = "int"
TEXT = "text"
COMBO = "combo"
GRAPHICEQ = "graphiceq"
COEFFS = "coeffs"
FILE = "file"


@dataclass
class ParamSpec:
    """Describes one editable field of a line, for generic widget building."""

    name: str
    label: str
    kind: str = FLOAT
    suffix: str = ""
    minimum: float = -1e9
    maximum: float = 1e9
    decimals: int = 2
    step: float = 1.0
    width: int = 90
    options: list[tuple[str, str]] = field(default_factory=list)
    tooltip: str = ""


class ConfigLine:
    """Base class for a single line of the configuration."""

    #: Name shown in the type combo box.
    display_name = "Unknown"
    #: Key used by the type combo box.
    key = "unknown"
    #: Lines that are commented out when disabled (Filter uses ON/OFF instead).
    disable_by_comment = True

    def __init__(self) -> None:
        self.enabled: bool = True
        #: Text that followed the directive but could not be parsed; preserved.
        self.trailing: str = ""

    # -- serialisation -------------------------------------------------
    def body(self) -> str:
        """The line as config syntax, ignoring the enabled flag."""
        raise NotImplementedError

    def to_text(self) -> str:
        text = self.body()
        if not self.enabled and self.disable_by_comment:
            return "# " + text
        return text

    # -- UI description ------------------------------------------------
    def params(self) -> list[ParamSpec]:
        return []

    def summary(self) -> str:
        """Short description shown when the line is collapsed."""
        return self.body()

    def get(self, name: str) -> Any:
        return getattr(self, name)

    def set(self, name: str, value: Any) -> None:
        setattr(self, name, value)


class BlankLine(ConfigLine):
    display_name = "(blank line)"
    key = "blank"
    disable_by_comment = False

    def body(self) -> str:
        return ""


class CommentLine(ConfigLine):
    display_name = "Comment"
    key = "comment"
    disable_by_comment = False

    def __init__(self, text: str = "") -> None:
        super().__init__()
        self.text = text

    def body(self) -> str:
        return "# " + self.text if self.text else "#"

    def params(self) -> list[ParamSpec]:
        return [ParamSpec("text", "", TEXT, width=520)]


class UnknownLine(ConfigLine):
    """A line the parser did not recognise. Kept verbatim so nothing is lost."""

    display_name = "Unrecognised"
    key = "unknown"

    def __init__(self, raw: str = "") -> None:
        super().__init__()
        self.raw = raw

    def body(self) -> str:
        return self.raw

    def params(self) -> list[ParamSpec]:
        return [ParamSpec("raw", "", TEXT, width=520)]


class PreampLine(ConfigLine):
    display_name = "Preamplification"
    key = "preamp"

    def __init__(self, gain: float = 0.0) -> None:
        super().__init__()
        self.gain = gain

    def body(self) -> str:
        return f"Preamp: {fmt_num(self.gain)} dB"

    def params(self) -> list[ParamSpec]:
        return [
            ParamSpec("gain", "Gain", FLOAT, "dB", -100.0, 100.0, 1, 0.5, 95),
        ]


# ---------------------------------------------------------------------------
# Filter
# ---------------------------------------------------------------------------

#: code -> (display name, uses Fc, uses gain, uses Q)
FILTER_TYPES: dict[str, tuple[str, bool, bool, bool]] = {
    "PK": ("Peaking", True, True, True),
    "Modal": ("Modal", True, True, True),
    "LP": ("Low-pass", True, False, False),
    "LPQ": ("Low-pass with Q", True, False, True),
    "HP": ("High-pass", True, False, False),
    "HPQ": ("High-pass with Q", True, False, True),
    "BP": ("Band-pass", True, False, True),
    "LS": ("Low-shelf", True, True, False),
    "LSC": ("Low-shelf with Q", True, True, True),
    "LS 6dB": ("Low-shelf 6 dB/oct", True, True, False),
    "LS 12dB": ("Low-shelf 12 dB/oct", True, True, False),
    "HS": ("High-shelf", True, True, False),
    "HSC": ("High-shelf with Q", True, True, True),
    "HS 6dB": ("High-shelf 6 dB/oct", True, True, False),
    "HS 12dB": ("High-shelf 12 dB/oct", True, True, False),
    "NO": ("Notch", True, False, True),
    "AP": ("All-pass", True, False, True),
    "IIR": ("Custom IIR coefficients", False, False, False),
    "None": ("None", False, False, False),
}


class FilterLine(ConfigLine):
    display_name = "Filter"
    key = "filter"
    disable_by_comment = False  # uses the ON/OFF keyword instead

    def __init__(
        self,
        index: int = 1,
        filter_type: str = "PK",
        fc: float = 1000.0,
        gain: float = 0.0,
        q: float = 1.0,
    ) -> None:
        super().__init__()
        self.index = index
        self.filter_type = filter_type
        self.fc = fc
        self.gain = gain
        self.q = q
        #: When set, bandwidth in octaves is written instead of Q.
        self.bw_oct: float | None = None
        self.order: int = 2
        self.coeffs: list[float] = []

    # -- helpers -------------------------------------------------------
    @property
    def spec(self) -> tuple[str, bool, bool, bool]:
        return FILTER_TYPES.get(self.filter_type, ("Peaking", True, True, True))

    @property
    def uses_fc(self) -> bool:
        return self.spec[1]

    @property
    def uses_gain(self) -> bool:
        return self.spec[2]

    @property
    def uses_q(self) -> bool:
        return self.spec[3]

    # -- serialisation -------------------------------------------------
    def body(self) -> str:
        state = "ON" if self.enabled else "OFF"
        parts = [f"Filter {self.index}: {state} {self.filter_type}"]

        if self.filter_type == "IIR":
            coeffs = " ".join(fmt_num(c) for c in self.coeffs)
            return f"Filter {self.index}: {state} IIR Order {self.order} Coefficients {coeffs}"
        if self.filter_type == "None":
            return f"Filter {self.index}: {state} None"

        if self.uses_fc:
            parts.append(f"Fc {fmt_num(self.fc)} Hz")
        if self.uses_gain:
            parts.append(f"Gain {fmt_num(self.gain)} dB")
        if self.uses_q:
            if self.bw_oct is not None:
                parts.append(f"BW Oct {fmt_num(self.bw_oct)}")
            else:
                parts.append(f"Q {fmt_num(self.q)}")
        return " ".join(parts)

    def params(self) -> list[ParamSpec]:
        options = [(code, name) for code, (name, *_rest) in FILTER_TYPES.items()]
        specs = [ParamSpec("filter_type", "", COMBO, width=170, options=options)]

        if self.filter_type == "IIR":
            specs.append(ParamSpec("order", "Order", INT, "", 1, 20, 0, 1, 60))
            specs.append(ParamSpec("coeffs", "Coefficients", COEFFS, width=420))
            return specs
        if self.filter_type == "None":
            return specs

        if self.uses_fc:
            specs.append(
                ParamSpec("fc", "Frequency", FLOAT, "Hz", 0.1, 96000.0, 1, 10.0, 105)
            )
        if self.uses_gain:
            specs.append(ParamSpec("gain", "Gain", FLOAT, "dB", -100.0, 100.0, 1, 0.5, 90))
        if self.uses_q:
            if self.bw_oct is not None:
                specs.append(
                    ParamSpec("bw_oct", "BW", FLOAT, "oct", 0.01, 20.0, 2, 0.1, 90)
                )
            else:
                specs.append(ParamSpec("q", "Q", FLOAT, "", 0.01, 100.0, 2, 0.1, 90))
        return specs


# ---------------------------------------------------------------------------
# Remaining directives
# ---------------------------------------------------------------------------


class GraphicEqLine(ConfigLine):
    display_name = "Graphic EQ"
    key = "graphiceq"

    def __init__(self, points: list[tuple[float, float]] | None = None) -> None:
        super().__init__()
        self.points: list[tuple[float, float]] = points or [(20.0, 0.0), (20000.0, 0.0)]

    def body(self) -> str:
        body = "; ".join(f"{fmt_num(f)} {fmt_num(g)}" for f, g in self.points)
        return f"GraphicEQ: {body}"

    def params(self) -> list[ParamSpec]:
        return [ParamSpec("points", "", GRAPHICEQ, width=520)]

    def summary(self) -> str:
        return f"GraphicEQ: {len(self.points)} points"


class ConvolutionLine(ConfigLine):
    display_name = "Convolution"
    key = "convolution"

    def __init__(self, path: str = "") -> None:
        super().__init__()
        self.path = path

    def body(self) -> str:
        return f"Convolution: {self.path}"

    def params(self) -> list[ParamSpec]:
        return [
            ParamSpec(
                "path", "File", FILE, width=420,
                tooltip="Impulse response (.wav) relative to the config directory",
            )
        ]


class CopyLine(ConfigLine):
    display_name = "Copy"
    key = "copy"

    # Identity by default. A new Copy row must be audibly inert until it is
    # edited -- defaulting to "L=R R=L" silently swapped the user's channels.
    def __init__(self, expression: str = "L=L R=R") -> None:
        super().__init__()
        self.expression = expression

    def body(self) -> str:
        return f"Copy: {self.expression}"

    def params(self) -> list[ParamSpec]:
        return [
            ParamSpec(
                "expression", "", TEXT, width=420,
                tooltip="L=L R=R does nothing. Widen: L=1.075*L-0.075*R "
                        "R=1.075*R-0.075*L. Every part must start with a "
                        "positive term.",
            )
        ]


class DelayLine(ConfigLine):
    display_name = "Delay"
    key = "delay"

    def __init__(self, value: float = 0.0, unit: str = "ms") -> None:
        super().__init__()
        self.value = value
        self.unit = unit

    def body(self) -> str:
        return f"Delay: {fmt_num(self.value)} {self.unit}"

    def params(self) -> list[ParamSpec]:
        return [
            ParamSpec("value", "Delay", FLOAT, "", 0.0, 100000.0, 2, 1.0, 100),
            ParamSpec(
                "unit", "", COMBO, width=100,
                options=[("ms", "milliseconds"), ("samples", "samples")],
            ),
        ]


class DeviceLine(ConfigLine):
    display_name = "Device"
    key = "device"

    def __init__(self, patterns: str = "") -> None:
        super().__init__()
        self.patterns = patterns

    def body(self) -> str:
        return f"Device: {self.patterns}"

    def params(self) -> list[ParamSpec]:
        return [
            ParamSpec(
                "patterns", "", TEXT, width=420,
                tooltip="Semicolon-separated device name patterns, * matches anything",
            )
        ]


class ChannelLine(ConfigLine):
    display_name = "Channel"
    key = "channel"

    def __init__(self, channels: str = "all") -> None:
        super().__init__()
        self.channels = channels

    def body(self) -> str:
        return f"Channel: {self.channels}"

    def params(self) -> list[ParamSpec]:
        return [
            ParamSpec(
                "channels", "", TEXT, width=420,
                tooltip="e.g. L R  /  1 2  /  all",
            )
        ]


class IncludeLine(ConfigLine):
    display_name = "Include"
    key = "include"

    def __init__(self, path: str = "") -> None:
        super().__init__()
        self.path = path

    def body(self) -> str:
        return f"Include: {self.path}"

    def params(self) -> list[ParamSpec]:
        return [ParamSpec("path", "File", FILE, width=420)]


class StageLine(ConfigLine):
    display_name = "Stage"
    key = "stage"

    def __init__(self, stages: str = "post-mix") -> None:
        super().__init__()
        self.stages = stages

    def body(self) -> str:
        return f"Stage: {self.stages}"

    def params(self) -> list[ParamSpec]:
        return [
            ParamSpec(
                "stages", "", COMBO, width=200,
                options=[
                    ("pre-mix", "pre-mix"),
                    ("post-mix", "post-mix"),
                    ("capture", "capture"),
                    ("pre-mix post-mix", "pre-mix post-mix"),
                ],
            )
        ]


class IfLine(ConfigLine):
    display_name = "If"
    key = "if"

    def __init__(self, expression: str = "") -> None:
        super().__init__()
        self.expression = expression

    def body(self) -> str:
        return f"If: {self.expression}"

    def params(self) -> list[ParamSpec]:
        return [ParamSpec("expression", "", TEXT, width=420)]


class ElseIfLine(IfLine):
    display_name = "ElseIf"
    key = "elseif"

    def body(self) -> str:
        return f"ElseIf: {self.expression}"


class ElseLine(ConfigLine):
    display_name = "Else"
    key = "else"

    def body(self) -> str:
        return "Else:"


class EndIfLine(ConfigLine):
    display_name = "EndIf"
    key = "endif"

    def body(self) -> str:
        return "EndIf:"


class EvalLine(ConfigLine):
    display_name = "Eval"
    key = "eval"

    def __init__(self, expression: str = "") -> None:
        super().__init__()
        self.expression = expression

    def body(self) -> str:
        return f"Eval: {self.expression}"

    def params(self) -> list[ParamSpec]:
        return [ParamSpec("expression", "", TEXT, width=420)]


#: Order of the "add line" menu, mirroring the Editor.exe type list.
LINE_TYPES: list[type[ConfigLine]] = [
    PreampLine,
    FilterLine,
    GraphicEqLine,
    ConvolutionLine,
    CopyLine,
    DelayLine,
    DeviceLine,
    ChannelLine,
    StageLine,
    IncludeLine,
    IfLine,
    ElseIfLine,
    ElseLine,
    EndIfLine,
    EvalLine,
    CommentLine,
    BlankLine,
]

LINE_TYPES_BY_KEY = {cls.key: cls for cls in LINE_TYPES}
