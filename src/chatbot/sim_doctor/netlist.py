"""Parse the top level of an eSim / ngspice netlist (``<project>.cir.out``).

Only what the Simulation Doctor needs is extracted: elements with their
nodes and values, independent-source waveforms, analysis cards, the nodes
the user asked to plot, and ``.subckt`` bodies (skipped, not checked).
Parsing never raises on odd input: unknown lines are kept as-is and simply
ignored by the checks, because a lint that crashes is worse than no lint.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Tuple

GROUND_NAMES = frozenset({"0", "gnd", "gnd!"})

# SPICE scale suffixes. Order matters: "meg" and "mil" before "m".
_SUFFIXES = (
    ("meg", 1e6),
    ("mil", 25.4e-6),
    ("t", 1e12),
    ("g", 1e9),
    ("k", 1e3),
    ("m", 1e-3),
    ("u", 1e-6),
    ("µ", 1e-6),
    ("n", 1e-9),
    ("p", 1e-12),
    ("f", 1e-15),
)
_NUMBER_RE = re.compile(
    r"^([+-]?(?:\d+\.?\d*|\.\d+)(?:e[+-]?\d+)?)(.*)$", re.I
)


def parse_value(token: str) -> Optional[float]:
    """Return the numeric value of a SPICE number such as ``4.7k`` or ``1meg``.

    Trailing unit letters after the scale suffix are ignored, as ngspice
    does (``10uF`` is 10e-6). Returns ``None`` for anything that is not a
    number (expressions, model names, ``{param}``).
    """
    if token is None:
        return None
    match = _NUMBER_RE.match(token.strip())
    if not match:
        return None
    number = float(match.group(1))
    rest = match.group(2).lower()
    for suffix, scale in _SUFFIXES:
        if rest.startswith(suffix):
            return number * scale
    return number


def value_suffix(token: str) -> str:
    """The scale suffix as written (``"M"`` for ``1M``), or ``""``."""
    match = _NUMBER_RE.match(token.strip())
    if not match:
        return ""
    rest = match.group(2)
    low = rest.lower()
    for suffix, _ in _SUFFIXES:
        if low.startswith(suffix):
            return rest[: len(suffix)]
    return ""


def is_ground(node: str) -> bool:
    """Return True if the node name means ground."""
    return node.lower() in GROUND_NAMES


@dataclass
class Waveform:
    """An independent source's specification."""

    kind: str  # "dc", "sin", "pulse", "pwl", "exp", "other"
    dc: Optional[float] = None  # DC value / offset
    ac_mag: Optional[float] = None
    params: List[float] = field(default_factory=list)

    @property
    def period(self) -> Optional[float]:
        """Period in seconds for periodic sources, else ``None``."""
        if self.kind == "sin" and len(self.params) >= 3 and self.params[2] > 0:
            return 1.0 / self.params[2]
        if (
            self.kind == "pulse"
            and len(self.params) >= 7
            and self.params[6] > 0
        ):
            return self.params[6]
        return None

    @property
    def amplitude_range(self) -> Tuple[float, float]:
        """(min, max) the source can reach, for magnitude sanity checks."""
        if self.kind == "sin" and len(self.params) >= 2:
            off, amp = self.params[0], abs(self.params[1])
            return off - amp, off + amp
        if self.kind == "pulse" and len(self.params) >= 2:
            return min(self.params[:2]), max(self.params[:2])
        if self.kind == "pwl" and len(self.params) >= 2:
            vals = self.params[1::2]
            return min(vals), max(vals)
        level = self.dc or 0.0
        return level, level


@dataclass
class Element:
    """One circuit element line of the netlist."""

    name: str  # as written, e.g. "R1"
    kind: str  # first letter, upper case
    nodes: List[str]
    value: Optional[str] = None  # raw value token (R/C/L) or model name
    waveform: Optional[Waveform] = None
    line_no: int = 0
    line: str = ""

    @property
    def key(self) -> str:
        """Lower-case name, for case-insensitive lookups."""
        return self.name.lower()


@dataclass
class Analysis:
    """One analysis command, such as .tran or .ac."""

    kind: str  # "tran", "ac", "dc", "op", ...
    args: List[str]
    line_no: int
    line: str


@dataclass
class Netlist:
    """A parsed netlist: title, elements, analyses and plots."""

    path: Optional[str]
    title: str
    elements: List[Element]
    analyses: List[Analysis]
    plot_nodes: List[str]  # node names from `plot v(x)` lines
    subckt_names: List[str]
    lines: List[str]  # physical lines, for fixes and diffs

    def by_name(self) -> Dict[str, Element]:
        """Map lower-case element names to elements."""
        return {e.key: e for e in self.elements}

    def sources(self, kinds: str = "VI") -> List[Element]:
        """Return the elements whose kind letter is in kinds."""
        return [e for e in self.elements if e.kind in kinds]

    def nodes(self) -> List[str]:
        """Return every node name once, in lower case."""
        seen: Dict[str, None] = {}
        for element in self.elements:
            for node in element.nodes:
                seen.setdefault(node.lower(), None)
        return list(seen)


# Number of node terminals per element letter. None: variable (X, A).
_NODE_COUNT = {
    "R": 2,
    "C": 2,
    "L": 2,
    "V": 2,
    "I": 2,
    "D": 2,
    "B": 2,
    "E": 4,
    "G": 4,
    "F": 2,
    "H": 2,
    "J": 3,
    "M": 4,
    "Z": 3,
    "S": 4,
    "W": 2,
    "T": 4,
    "O": 4,
    "U": 3,
    "Y": 4,
    "N": None,
    "P": None,
    "K": 0,
    "Q": None,
    "X": None,
    "A": None,
}

_WAVE_RE = re.compile(
    r"\b(sin|pulse|pwl|exp|sffm|am|trnoise|trrandom)\s*\(([^)]*)\)", re.I
)


def _logical_lines(text: str) -> List[Tuple[int, str]]:
    """Join ``+`` continuation lines; return (first line number, text)."""
    out: List[Tuple[int, str]] = []
    for number, raw in enumerate(text.splitlines(), start=1):
        line = raw.rstrip()
        stripped = line.lstrip()
        if stripped.startswith("+") and out:
            first, joined = out[-1]
            out[-1] = (first, joined + " " + stripped[1:].strip())
        else:
            out.append((number, line))
    return out


def _strip_inline_comment(line: str) -> str:
    for marker in (";", "$ "):
        index = line.find(marker)
        if index > 0:
            line = line[:index]
    return line.rstrip()


def _parse_waveform(rest: List[str], line: str) -> Waveform:
    text = " ".join(rest)
    low = text.lower()
    ac_mag = None
    ac = re.search(r"\bac\b(?:\s+([^\s()]+))?", low)
    if ac:
        # a bare "ac" (no number, or followed by the waveform) means
        # magnitude 1
        given = parse_value(ac.group(1)) if ac.group(1) else None
        ac_mag = 1.0 if given is None else given
    dc = None
    dcm = re.search(r"\bdc\s+([^\s()]+)", low)
    if dcm:
        dc = parse_value(dcm.group(1))
    wave = _WAVE_RE.search(text)
    if wave:
        kind = wave.group(1).lower()
        params = [
            v
            for v in (
                parse_value(t)
                for t in re.split(r"[\s,]+", wave.group(2).strip())
                if t
            )
            if v is not None
        ]
        if kind not in ("sin", "pulse", "pwl", "exp"):
            kind = "other"
        if dc is None and kind == "sin" and params:
            dc = params[0]
        return Waveform(kind=kind, dc=dc, ac_mag=ac_mag, params=params)
    if dc is None and rest:
        # "V1 a 0 5" -- a bare value is the DC level.
        first = rest[0]
        if first.lower() not in ("ac", "dc", "distof1", "distof2"):
            dc = parse_value(first)
    return Waveform(kind="dc", dc=dc, ac_mag=ac_mag)


def _split_a_nodes(tokens: List[str]) -> Tuple[List[str], str]:
    """XSPICE ``a1 [n1 n2] out model``: nodes may be bracketed vectors."""
    nodes: List[str] = []
    body = tokens[1:]
    if not body:
        return nodes, ""
    model = body[-1]
    for token in body[:-1]:
        token = token.strip("[]")
        if not token or token.startswith("%"):
            continue
        nodes.append(token)
    return nodes, model


def _parse_element(
    tokens: List[str], line_no: int, line: str
) -> Optional[Element]:
    name = tokens[0]
    kind = name[0].upper()
    if kind == "A":
        nodes, model = _split_a_nodes(tokens)
        return Element(
            name, kind, nodes, value=model, line_no=line_no, line=line
        )
    if kind == "X":
        params_start = next(
            (
                i
                for i, t in enumerate(tokens)
                if "=" in t or t.lower() == "params:"
            ),
            len(tokens),
        )
        body = tokens[1:params_start]
        if not body:
            return None
        return Element(
            name, kind, body[:-1], value=body[-1], line_no=line_no, line=line
        )
    if kind == "Q":
        # Q c b e [substrate] model: 3 nodes unless the 4th token is not a
        # model name; resolved in parse_netlist once all .model names are
        # known.
        body = tokens[1:]
        return Element(
            name,
            kind,
            body[:3],
            value=body[3] if len(body) > 3 else None,
            line_no=line_no,
            line=line,
        )
    count = _NODE_COUNT.get(kind)
    if count is None:
        return Element(name, kind, [], line_no=line_no, line=line)
    if len(tokens) < 1 + count:
        return Element(name, kind, tokens[1:], line_no=line_no, line=line)
    nodes = tokens[1:1 + count]
    rest = tokens[1 + count:]
    element = Element(name, kind, nodes, line_no=line_no, line=line)
    if kind in "VI":
        element.waveform = _parse_waveform(rest, line)
    elif rest:
        element.value = rest[0]
    return element


def parse_netlist(text: str, path: Optional[str] = None) -> Netlist:
    """Parse the text of a SPICE netlist as eSim writes it."""
    elements: List[Element] = []
    analyses: List[Analysis] = []
    plot_nodes: List[str] = []
    subckts: List[str] = []
    models: set = set()
    title = ""
    depth = 0  # inside .subckt
    in_control = False
    logical = _logical_lines(text)
    for index, (line_no, raw) in enumerate(logical):
        line = _strip_inline_comment(raw).strip()
        if index == 0:
            # SPICE: the first line is always the title, with or without '*'
            title = line.lstrip("* ").strip()
            continue
        if not line or line.startswith("*"):
            continue
        low = line.lower()
        tokens = line.split()
        head = tokens[0].lower()
        if head == ".control":
            in_control = True
            continue
        if head == ".endc":
            in_control = False
            continue
        if in_control:
            if head == "plot":
                for match in re.finditer(
                    r"\bv\(\s*([^),\s]+)\s*(?:,\s*([^)\s]+)\s*)?\)", low
                ):
                    plot_nodes.append(match.group(1))
            elif head in ("tran", "ac", "dc", "op", "noise"):
                analyses.append(Analysis(head, tokens[1:], line_no, line))
            continue
        if head == ".subckt":
            depth += 1
            if len(tokens) > 1:
                subckts.append(tokens[1].lower())
            continue
        if head == ".ends":
            depth = max(0, depth - 1)
            continue
        if depth:
            continue
        if head.startswith("."):
            kind = head[1:]
            if kind == "model" and len(tokens) > 1:
                models.add(tokens[1].lower())
            if kind in (
                "tran",
                "ac",
                "dc",
                "op",
                "noise",
                "tf",
                "pz",
                "sens",
                "disto",
            ):
                analyses.append(Analysis(kind, tokens[1:], line_no, line))
            continue
        element = _parse_element(tokens, line_no, line)
        if element is not None:
            elements.append(element)
    for element in elements:
        if element.kind != "Q":
            continue
        body = element.line.split()[1:]
        if (
            len(body) >= 5
            and body[3].lower() not in models
            and body[4].lower() in models
        ):
            element.nodes, element.value = body[:4], body[4]
    # eSim wraps plot lines in `if $?batchmode = 0 ... end`; they are still
    # plain `plot` lines inside .control, so the loop above catches them.
    seen: Dict[str, None] = {}
    for node in plot_nodes:
        seen.setdefault(node, None)
    return Netlist(
        path=path,
        title=title,
        elements=elements,
        analyses=analyses,
        plot_nodes=list(seen),
        subckt_names=subckts,
        lines=text.splitlines(),
    )


def load_netlist(path: str) -> Netlist:
    """Read and parse a netlist file."""
    with open(path, encoding="utf-8", errors="replace") as handle:
        return parse_netlist(handle.read(), path)
