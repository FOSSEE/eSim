"""Safe, reviewable fixes. They never touch the user's netlist: the fixed
netlist is written next to it as ``<name>.doctor.cir.out`` together with a
unified diff, and the user decides whether to use it.

Only mechanical fixes are offered, ones that cannot make a correct circuit
worse: re-timing a transient analysis, adding a 1 GOhm leak resistor to a
node with no DC path, and adding 'ac 1' to the input source.
"""

from __future__ import annotations

import difflib
import os
import re
from dataclasses import dataclass
from typing import List, Optional

from .findings import Finding, fmt
from .lint import source_periods
from .netlist import Netlist, parse_netlist, parse_value

LEAK_OHMS = "1G"


@dataclass
class FixResult:
    """The fixed netlist, its diff and the changes made."""

    applied: List[str]  # one line per change, for the user
    text: str  # the fixed netlist
    diff: str
    path: Optional[str] = None  # where it was written, if written


def _spice(value: float) -> str:
    """fmt() output as a SPICE number: 'M' (mega) must be written 'meg'."""
    return fmt(value).replace("M", "meg")


def _retime(net: Netlist, lines: List[str], applied: List[str]) -> None:
    """Rewrite only TSTEP and TSTOP of the first .tran; TSTART, TMAX and
    UIC stay as the user wrote them. A stop time is only ever lengthened."""
    for analysis in net.analyses:
        if analysis.kind != "tran":
            continue
        index = analysis.line_no - 1
        old_step = parse_value(analysis.args[0]) if analysis.args else None
        old_stop = (
            parse_value(analysis.args[1]) if len(analysis.args) > 1 else None
        )
        valid = old_step and old_stop and 0 < old_step <= old_stop
        periods = source_periods(
            net, stop=old_stop if old_stop and old_stop > 0 else None
        )
        sines = [p for e, p in periods if e.waveform.kind == "sin"]
        if periods:
            stop = 5 * max(p for _, p in periods)
            if old_stop and old_stop > stop:
                stop = old_stop  # keep a deliberately long run
        else:
            stop = old_stop if old_stop and old_stop > 0 else 1e-3
        step = min(sines) / 50 if sines else stop / 500
        if valid and old_step < step:
            step = old_step  # never coarser than the user's
        line = lines[index]
        indent = line[: len(line) - len(line.lstrip())]
        tokens = line.split()
        rest = tokens[3:] if len(tokens) > 3 else []
        new = " ".join(
            [f"{indent}{tokens[0]}", _spice(step), _spice(stop)] + rest
        )
        applied.append(
            f"line {analysis.line_no}: '{line.strip()}' -> '{new.strip()}' "
            "(step = fastest sine period/50, stop = 5 x slowest period; "
            "other settings kept)"
        )
        lines[index] = new
        return


def _leak(finding: Finding, applied: List[str]) -> List[str]:
    node = finding.nodes[0]
    name = f"Rdoctor_{node}".replace("-", "_").replace("/", "_")
    card = f"{name} {node} 0 {LEAK_OHMS}"
    applied.append(f"added '{card}' so node {node} has a DC path to ground")
    return [card]


def _ac(net: Netlist, lines: List[str], applied: List[str]) -> None:
    sources = net.sources("V")
    varying = [s for s in sources if s.waveform and s.waveform.kind != "dc"]
    chosen = (varying or sources or [None])[0]
    if chosen is None:
        return
    index = chosen.line_no - 1
    # Right after "name node node", which eSim always writes on the first
    # physical line: never inside a trailing comment or a '+' continuation.
    match = re.match(r"^(\s*\S+\s+\S+\s+\S+)", lines[index])
    if not match:
        return
    lines[index] = match.group(1) + " ac 1" + lines[index][match.end():]
    applied.append(f"line {chosen.line_no}: added 'ac 1' to {chosen.name}")


def _top_level_insert_point(lines: List[str]) -> int:
    """Index before the first top-level analysis card, .control block or
    .end, skipping .subckt bodies (".ends" is not ".end")."""
    depth = 0
    for i, line in enumerate(lines):
        low = line.strip().lower()
        word = low.split()[0] if low.split() else ""
        if word == ".subckt":
            depth += 1
        elif word == ".ends":
            depth = max(0, depth - 1)
        elif depth == 0 and (
            word in (
                ".tran",
                ".ac",
                ".dc",
                ".op",
                ".noise",
                ".control",
                ".end",
            )
            or low.startswith("* control statements")
        ):
            return i
    return len(lines)


def apply_fixes(
    net: Netlist, findings: List[Finding], write: bool = False
) -> Optional[FixResult]:
    """Apply the safe fixes for the given findings.

    The result is written to <name>.doctor.cir.out when write is
    True; the original netlist is never changed. Returns None when
    no finding has a fix.
    """
    fixable = [f for f in findings if f.fix_id]
    if not fixable:
        return None
    lines = list(net.lines)
    applied: List[str] = []
    new_cards: List[str] = []
    done = set()
    for finding in fixable:
        if finding.fix_id == "retime_transient" and "retime" not in done:
            _retime(net, lines, applied)
            done.add("retime")
        elif finding.fix_id == "add_leak_resistor" and finding.nodes:
            new_cards.extend(_leak(finding, applied))
        elif finding.fix_id == "add_ac_magnitude" and "ac" not in done:
            _ac(net, lines, applied)
            done.add("ac")
    if new_cards:
        # Insert before the analysis/control section so the card is top level.
        at = _top_level_insert_point(lines)
        lines[at:at] = ["* Added by eSim Simulation Doctor"] + new_cards
    if not applied:
        return None
    text = "\n".join(lines) + "\n"
    original = net.path or "netlist"
    diff = "".join(
        difflib.unified_diff(
            [line + "\n" for line in net.lines],
            text.splitlines(keepends=True),
            fromfile=os.path.basename(original),
            tofile="doctor (suggested)",
        )
    )
    result = FixResult(applied=applied, text=text, diff=diff)
    if write and net.path:
        base = (
            net.path[: -len(".cir.out")]
            if net.path.endswith(".cir.out")
            else os.path.splitext(net.path)[0]
        )
        out = base + ".doctor.cir.out"
        with open(out, "w", encoding="utf-8", newline="\n") as handle:
            handle.write(text)
        result.path = out
    # Sanity: the fixed text must still parse.
    parse_netlist(text)
    return result
