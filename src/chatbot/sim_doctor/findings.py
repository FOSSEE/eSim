"""The result type every check returns."""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from typing import Dict, List, Optional

ERROR = "error"  # the results are wrong or the run cannot work
WARNING = "warning"  # the results are very likely not what the user wanted
INFO = "info"  # worth a look; may be intended

_RANK = {ERROR: 0, WARNING: 1, INFO: 2}


@dataclass
class Finding:
    """One problem found by a check, with facts and a suggestion."""

    code: str  # stable id, e.g. "SD-H01"
    severity: str
    title: str  # one line, shown in the chat panel
    detail: str  # the facts: which node / element / numbers
    suggestion: str  # what to do about it, in plain words
    stage: str  # "pre-run" or "post-run"
    nodes: List[str] = field(default_factory=list)
    elements: List[str] = field(default_factory=list)
    fix_id: Optional[str] = None  # set when sim_doctor.fixes can apply it

    def to_dict(self) -> Dict:
        """Return the finding as a plain dictionary."""
        return asdict(self)


def sort_findings(findings: List[Finding]) -> List[Finding]:
    """Order findings by severity, then stage, then code."""
    return sorted(
        findings, key=lambda f: (_RANK.get(f.severity, 9), f.stage, f.code)
    )


def fmt(value: float, unit: str = "") -> str:
    """Engineering notation: 0.00047 -> '470u', 1500 -> '1.5k'."""
    if value != value:  # NaN
        return "NaN"
    if value in (float("inf"), float("-inf")):
        return "Inf" if value > 0 else "-Inf"
    if value == 0:
        return f"0{unit}"
    for scale, prefix in (
        (1e12, "T"),
        (1e9, "G"),
        (1e6, "M"),
        (1e3, "k"),
        (1, ""),
        (1e-3, "m"),
        (1e-6, "u"),
        (1e-9, "n"),
        (1e-12, "p"),
        (1e-15, "f"),
    ):
        if abs(value) >= scale:
            text = f"{value / scale:.3g}"
            return f"{text}{prefix}{unit}"
    return f"{value:.3g}{unit}"
