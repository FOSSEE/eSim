"""Read the ASCII rawfile eSim writes after every run (``plot_data.raw``).

eSim's generated ``.control`` block ends with ``set filetype=ascii`` and
``write plot_data.raw`` (kicadtoNgspice/KicadtoNgspice.py), so the waveform
data of every successful run is available in text form in the project
directory. A file may hold several plots (one per analysis); each is kept.

The parser started from the ASCII reader in my earlier eSim-Copilot-Logic
``simulation_auditor.py`` and keeps its rules: Not-a-number samples are
recorded, never silently turned into 0, and the declared point count caps
the read so a truncated file is reported instead of misread.
"""

from __future__ import annotations

import math
import os
import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional

MAX_BYTES = (
    50_000_000  # bigger files are skipped, not parsed on the GUI thread
)


@dataclass
class Plot:
    """One plot of an ASCII ngspice rawfile."""

    name: str  # "Transient Analysis", "AC Analysis", ...
    flags: str  # "real" or "complex"
    variables: List[str]  # lower-case names in column order
    types: List[str]  # "time", "voltage", "current", "frequency"
    data: Dict[str, List[float]]  # magnitude for complex; may hold NaN/Inf
    non_finite: Dict[str, int] = field(default_factory=dict)
    declared_points: int = 0
    notes: List[str] = field(default_factory=list)

    @property
    def scale(self) -> List[float]:
        """The values of the first vector: time, frequency or sweep."""
        return self.data[self.variables[0]] if self.variables else []

    @property
    def kind(self) -> str:
        """ngspice plot names: "Transient Analysis", "AC Analysis",
        "DC transfer characteristic", "Operating Point", "Noise ...".
        Matched by prefix: "characteristic" contains "ac"."""
        low = self.name.lower().strip()
        for prefix, kind in (
            ("transient", "tran"),
            ("ac analysis", "ac"),
            ("dc transfer", "dc"),
            ("dc analysis", "dc"),
            ("operating point", "op"),
            ("noise", "noise"),
        ):
            if low.startswith(prefix):
                return kind
        return "other"

    def voltage_vectors(self) -> List[str]:
        """Names of the voltage vectors."""
        return [
            n
            for n, t in zip(self.variables[1:], self.types[1:])
            if t == "voltage"
        ]

    def current_vectors(self) -> List[str]:
        """Names of the current vectors."""
        return [
            n
            for n, t in zip(self.variables[1:], self.types[1:])
            if t == "current"
        ]


class RawFileError(Exception):
    """The rawfile cannot be read."""

    pass


def _float(token: str) -> Optional[float]:
    """float(), plus the spellings of NaN/Inf that ngspice builds made with
    MSVC write: -nan(ind), 1.#IND, 1.#INF, -1.#QNAN."""
    try:
        return float(token)
    except ValueError:
        low = token.lower()
        if "nan" in low or "#ind" in low:
            return float("nan")
        if "inf" in low:
            return float("-inf") if low.startswith("-") else float("inf")
        return None


def _parse_number(token: str, complex_flag: bool) -> Optional[float]:
    if complex_flag:
        real, _, imag = token.partition(",")
        re_part, im_part = _float(real), (_float(imag) if imag else 0.0)
        if re_part is None or im_part is None:
            return None
        return math.hypot(re_part, im_part)
    return _float(token)


def parse_raw(text: str) -> List[Plot]:
    """Parse the text of an ASCII rawfile into its plots."""
    if re.search(r"(?im)^Binary:\s*$", text):
        raise RawFileError("binary rawfile: only ASCII rawfiles are supported")
    plots: List[Plot] = []
    # Each plot starts with a "Title:" header line.
    chunks = re.split(r"(?m)^(?=Title:)", text)
    for chunk in chunks:
        if "Variables:" not in chunk:
            continue
        plots.append(_parse_plot(chunk))
    return plots


def _header(chunk: str, key: str) -> str:
    match = re.search(rf"(?im)^{re.escape(key)}:\s*(.*)$", chunk)
    return match.group(1).strip() if match else ""


def _parse_plot(chunk: str) -> Plot:
    name = _header(chunk, "Plotname")
    flags = _header(chunk, "Flags").lower()
    complex_flag = "complex" in flags
    nvars = int(_header(chunk, "No. Variables") or 0)
    npts = int(_header(chunk, "No. Points") or 0)
    head, _, body = chunk.partition("Values:")
    var_text = head.split("Variables:", 1)[1] if "Variables:" in head else ""
    variables: List[str] = []
    types: List[str] = []
    for line in var_text.strip().splitlines():
        parts = line.split()
        if len(parts) >= 3 and parts[0].isdigit():
            variables.append(parts[1].lower())
            types.append(parts[2].lower())
    nvars = nvars or len(variables)
    data: Dict[str, List[float]] = {v: [] for v in variables}
    non_finite: Dict[str, int] = {}
    tokens = body.split()
    stride = nvars + 1
    points = 0
    cursor = 0
    truncated = False
    while cursor + stride <= len(tokens) and (not npts or points < npts):
        cursor += 1  # point index
        for column in range(nvars):
            value = _parse_number(tokens[cursor], complex_flag)
            cursor += 1
            if value is None:
                truncated = True
                break
            name_ = variables[column] if column < len(variables) else None
            if name_ is None:
                continue
            if not math.isfinite(value):
                # kept in place so every column stays aligned with the scale
                non_finite[name_] = non_finite.get(name_, 0) + 1
            data[name_].append(value)
        if truncated:
            break
        points += 1
    notes = []
    if truncated or (npts and points < npts):
        notes.append(
            f"rawfile declares {npts} points but only {points} could be read"
        )
    return Plot(
        name=name,
        flags=flags,
        variables=variables,
        types=types,
        data=data,
        non_finite=non_finite,
        declared_points=npts,
        notes=notes,
    )


def load_raw(path: str) -> List[Plot]:
    """Read and parse an ASCII rawfile."""
    size = os.path.getsize(path)
    if size > MAX_BYTES:
        raise RawFileError(
            f"rawfile is {size // 1_000_000} MB; too large to check"
        )
    with open(path, encoding="utf-8", errors="replace") as handle:
        return parse_raw(handle.read())
