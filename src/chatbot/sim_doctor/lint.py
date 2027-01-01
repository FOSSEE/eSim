"""Pre-run checks: problems visible in the netlist before ngspice runs.

Only checks that no other eSim chatbot work already performs are here.
Missing ground, missing .include files, missing models/subcircuits and a
missing analysis card are handled by netlist_analysis.py in PR #586, so
they are deliberately left out.
"""

from __future__ import annotations

from collections import defaultdict, deque
from typing import Dict, List, Optional, Tuple

from .findings import ERROR, INFO, WARNING, Finding, fmt
from .netlist import Element, Netlist, is_ground, parse_value, value_suffix

GROUND = "0"
POINTS_PER_PERIOD = 20  # below this a periodic waveform looks distorted


def _norm(node: str) -> str:
    return GROUND if is_ground(node) else node.lower()


class _DSU:
    def __init__(self) -> None:
        self.parent: Dict[str, str] = {}

    def find(self, x: str) -> str:
        """Return the representative node of the group holding x."""
        self.parent.setdefault(x, x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> bool:
        """Join a and b; False if they were already joined (a loop)."""
        ra, rb = self.find(a), self.find(b)
        if ra == rb:
            return False
        self.parent[ra] = rb
        return True


def _dc_edges(element: Element) -> List[Tuple[str, str]]:
    """Node pairs this element connects at DC (conducts a DC current)."""
    n = [_norm(x) for x in element.nodes]
    k = element.kind
    if k in "RLVDBSWT" and len(n) >= 2:
        return [(n[0], n[i]) for i in range(1, len(n))]
    if k == "Q" and len(n) >= 3:  # junctions connect c-b-e
        return [(n[0], n[i]) for i in range(1, len(n))]
    if k == "J" and len(n) >= 3:  # gate is a junction diode
        return [(n[0], n[1]), (n[0], n[2])]
    if k == "M" and len(n) >= 4:  # gate is insulated: d-s-b only
        return [(n[0], n[2]), (n[0], n[3])]
    if k in "EH" and len(n) >= 2:  # controlled voltage source output
        return [(n[0], n[1])]
    if k == "X" and len(n) >= 2:  # unknown inside: assume connected
        return [(n[0], n[i]) for i in range(1, len(n))]
    if k == "A":  # XSPICE: bridges/digital, assume ok
        return [(x, GROUND) for x in n]
    return []  # C, I, G, F: no DC conduction


def _is_voltage_type(element: Element) -> bool:
    if element.kind in "VEHL":
        return True
    if element.kind == "B":
        return "v=" in element.line.lower().replace(" ", "")
    return False


# --------------------------------------------------------------------------
# individual checks


def check_dc_path(net: Netlist) -> List[Finding]:
    """SD-L01: every node needs a DC path to ground, or ngspice cannot solve
    the operating point (it reports 'singular matrix' or quietly adds gmin
    and returns a meaningless voltage)."""
    dsu = _DSU()
    dsu.find(GROUND)
    touching: Dict[str, List[str]] = defaultdict(list)
    for element in net.elements:
        for node in element.nodes:
            node = _norm(node)
            dsu.find(node)
            touching[node].append(element.name)
        for a, b in _dc_edges(element):
            dsu.union(a, b)
    ground_root = dsu.find(GROUND)
    groups: Dict[str, List[str]] = defaultdict(list)
    for node in list(dsu.parent):
        if node != GROUND and dsu.find(node) != ground_root:
            groups[dsu.find(node)].append(node)
    findings = []
    for nodes in groups.values():
        nodes.sort()
        parts = sorted({name for node in nodes for name in touching[node]})
        only = ", ".join(nodes)
        findings.append(
            Finding(
                code="SD-L01",
                severity=ERROR,
                title=(
                    "No DC path to ground from"
                    f" node{'s' if len(nodes) > 1 else ''} {only}"
                ),
                detail=(
                    f"Node(s) {only} connect to the rest of the circuit only"
                    " through capacitors, current sources or MOSFET gates"
                    f" (elements: {', '.join(parts)}). Their DC voltage is"
                    " undefined."
                ),
                suggestion=(
                    "Add a path to ground: a bias resistor, or a very large"
                    " resistor (e.g. 1G) from the node to ground if the node"
                    " is meant to be AC-coupled. Check the wire in the"
                    " schematic is really connected."
                ),
                stage="pre-run",
                nodes=nodes,
                elements=parts,
                fix_id="add_leak_resistor",
            )
        )
    return findings


def _path(
    adj: Dict[str, List[Tuple[str, str]]], start: str, goal: str
) -> List[str]:
    """Element names on a path start->goal in the forest built so far."""
    prev: Dict[str, Tuple[str, str]] = {start: ("", "")}
    queue = deque([start])
    while queue:
        node = queue.popleft()
        if node == goal:
            break
        for nxt, name in adj[node]:
            if nxt not in prev:
                prev[nxt] = (node, name)
                queue.append(nxt)
    names = []
    node = goal
    while node in prev and prev[node][0]:
        node, name = prev[node]
        names.append(name)
    return names


def check_voltage_loops(net: Netlist) -> List[Finding]:
    """SD-L02: a loop made only of voltage sources and inductors has no
    unique solution (Kirchhoff's voltage law fixes the sum of ideal
    voltages). Covers loops of any length, not just two sources in parallel."""
    dsu = _DSU()
    adj: Dict[str, List[Tuple[str, str]]] = defaultdict(list)
    findings = []
    # With `.tran ... uic` ngspice skips the DC operating point, so a source
    # across an inductor (e.g. a transformer primary) is legitimate.
    skip_inductors = uses_uic(net)
    for element in net.elements:
        if not _is_voltage_type(element) or len(element.nodes) < 2:
            continue
        if skip_inductors and element.kind == "L":
            continue
        a, b = _norm(element.nodes[0]), _norm(element.nodes[1])
        if not dsu.union(a, b):
            loop = (
                [element.name] + list(reversed(_path(adj, a, b)))
                if a != b
                else [element.name]
            )
            has_source = any(n[0].upper() in "VEHB" for n in loop)
            if has_source:
                kinds = (
                    "voltage sources and inductors"
                    if any(n[0].upper() == "L" for n in loop)
                    else "voltage sources"
                )
                findings.append(
                    Finding(
                        code="SD-L02",
                        severity=ERROR,
                        title="Loop of " + kinds + ": " + " -> ".join(loop),
                        detail=(
                            f"{', '.join(loop)} form a closed loop with no"
                            " resistance. Ideal voltage sources (and"
                            " inductors, which are shorts at DC) in a loop"
                            " either contradict each other or allow any"
                            " current."
                            if a != b
                            else (
                                f"{element.name} has both terminals on the"
                                " same node."
                            )
                        ),
                        suggestion=(
                            "Add a small series resistance (e.g. 1m) in the"
                            " loop, or remove the duplicate source."
                        ),
                        stage="pre-run",
                        elements=loop,
                    )
                )
        adj[a].append((b, element.name))
        adj[b].append((a, element.name))
    return findings


def check_duplicate_names(net: Netlist) -> List[Finding]:
    """SD-L03: two components with the same reference, e.g. after copying
    part of a schematic without re-annotating."""
    count: Dict[str, List[Element]] = defaultdict(list)
    for element in net.elements:
        count[element.key].append(element)
    findings = []
    for key, items in count.items():
        if len(items) < 2:
            continue
        lines = ", ".join(str(e.line_no) for e in items)
        findings.append(
            Finding(
                code="SD-L03",
                severity=ERROR,
                title=(
                    f"Component name {items[0].name} is used {len(items)}"
                    " times"
                ),
                detail=(
                    f"{items[0].name} appears on netlist lines {lines}."
                    " ngspice needs unique names; one of the parts may be"
                    " ignored or the run aborts."
                ),
                suggestion=(
                    "Re-annotate the schematic in KiCad (Tools > Annotate"
                    " Schematic) and convert the netlist again."
                ),
                stage="pre-run",
                elements=[e.name for e in items],
            )
        )
    return findings


def _tran_args(net: Netlist) -> Optional[Tuple[float, float, object]]:
    for analysis in net.analyses:
        if analysis.kind == "tran" and len(analysis.args) >= 2:
            step = parse_value(analysis.args[0])
            stop = parse_value(analysis.args[1])
            if step is not None and stop is not None:
                return step, stop, analysis
    return None


def uses_uic(net: Netlist) -> bool:
    """Return True if a .tran analysis skips the operating point
    (uic).
    """
    return any(
        a.kind == "tran" and any(t.lower() == "uic" for t in a.args)
        for a in net.analyses
    )


def max_internal_step(analysis, step: float, stop: float) -> float:
    """The largest time step ngspice will take: TMAX if given, else the
    smaller of TSTEP and (TSTOP - TSTART) / 50 (ngspice manual, .tran)."""
    args = [a for a in analysis.args if a.lower() != "uic"]
    start = parse_value(args[2]) if len(args) > 2 else 0.0
    tmax = parse_value(args[3]) if len(args) > 3 else None
    if tmax and tmax > 0:
        return min(step, tmax)
    return min(step, (stop - (start or 0.0)) / 50)


def source_periods(
    net: Netlist, kinds=("sin", "pulse"), stop: Optional[float] = None
) -> List[Tuple[Element, float]]:
    """Periods of repeating sources. With ``stop``, a pulse whose period is
    more than 10x the run is treated as a one-shot step, not a repeat."""
    out = []
    for element in net.sources():
        w = element.waveform
        if not (w and w.period and w.kind in kinds):
            continue
        if stop and w.kind == "pulse" and w.period > 10 * stop:
            continue
        out.append((element, w.period))
    return out


def check_transient_setup(net: Netlist) -> List[Finding]:
    """SD-L04..L06: a transient analysis that cannot show the input signal.

    eSim fills `.tran` from the Analysis tab. Leaving it at the default
    gives `.tran 0e-00 0e-00 0e-00`; a stop time shorter than one period of
    the input shows a fragment; a step longer than 1/20 of the period draws
    a jagged or aliased waveform. ngspice runs all of these without error.
    """
    args = _tran_args(net)
    if args is None:
        return []
    step, stop, analysis = args
    where = f"netlist line {analysis.line_no}: {analysis.line.strip()}"
    if stop <= 0:
        return [
            Finding(
                code="SD-L04",
                severity=ERROR,
                title="Transient analysis is not configured (stop time is 0)",
                detail=f"{where}. Nothing will be simulated over time.",
                suggestion=(
                    "Open Simulation > Analysis (or 'Convert KiCad to Ngspice'"
                    " > Analysis) and set a step and stop time, e.g. step ="
                    " period/50 and stop = 5 periods of the input."
                ),
                stage="pre-run",
                fix_id="retime_transient",
            )
        ]
    findings = []
    if step <= 0 or step > stop:
        findings.append(
            Finding(
                code="SD-L04",
                severity=ERROR,
                title=(
                    f"Transient step ({fmt(step, 's')}) is not between 0 and"
                    " the stop time"
                ),
                detail=f"{where}.",
                suggestion=(
                    "Use a step much smaller than the stop time (about"
                    " stop/500)."
                ),
                stage="pre-run",
                fix_id="retime_transient",
            )
        )
        return findings
    periods = source_periods(net, stop=stop)
    if not periods:
        return findings
    slowest_el, slowest = max(periods, key=lambda p: p[1])
    if stop < slowest:
        findings.append(
            Finding(
                code="SD-L05",
                severity=WARNING,
                title=(
                    f"Simulation stops at {fmt(stop, 's')}, before one full"
                    f" cycle of {slowest_el.name} (period {fmt(slowest, 's')})"
                ),
                detail=(
                    f"{where}. {slowest_el.name} repeats every"
                    f" {fmt(slowest, 's')}, so the plot shows only"
                    f" {stop / slowest:.0%} of one cycle."
                ),
                suggestion=(
                    "Set the stop time to a few periods, e.g."
                    f" {fmt(5 * slowest, 's')}."
                ),
                stage="pre-run",
                elements=[slowest_el.name],
                fix_id="retime_transient",
            )
        )
    # Only sines: ngspice puts time points exactly on pulse edges, so pulse
    # waveforms are drawn correctly even with a coarse step.
    sines = source_periods(net, kinds=("sin",))
    if not sines:
        return findings
    fastest_el, fastest = min(sines, key=lambda p: p[1])
    points = fastest / max_internal_step(analysis, step, stop)
    if points < POINTS_PER_PERIOD:
        findings.append(
            Finding(
                code="SD-L06",
                severity=WARNING,
                title=(
                    f"Time step {fmt(step, 's')} is too coarse for"
                    f" {fastest_el.name} ({fmt(1 / fastest, 'Hz')}): at most"
                    f" {points:.1f} points per cycle"
                ),
                detail=(
                    f"{where}. ngspice steps at most"
                    f" {fmt(max_internal_step(analysis, step, stop), 's')} at"
                    f" a time. With fewer than {POINTS_PER_PERIOD} points per"
                    " cycle the waveform is drawn as a jagged or aliased"
                    " shape and peak values are wrong."
                ),
                suggestion=(
                    f"Use a step of {fmt(fastest / 50, 's')} or smaller"
                    " (period/50)."
                ),
                stage="pre-run",
                elements=[fastest_el.name],
                fix_id="retime_transient",
            )
        )
    return findings


def check_ac_setup(net: Netlist) -> List[Finding]:
    """SD-L07/L08: an AC analysis whose result is guaranteed to be empty."""
    findings = []
    for analysis in net.analyses:
        if analysis.kind != "ac":
            continue
        where = f"netlist line {analysis.line_no}: {analysis.line.strip()}"
        sources = net.sources()
        if sources and not any(
            s.waveform and s.waveform.ac_mag for s in sources
        ):
            findings.append(
                Finding(
                    code="SD-L07",
                    severity=ERROR,
                    title=(
                        "AC analysis requested, but no source has an AC"
                        " magnitude"
                    ),
                    detail=(
                        f"{where}. Small-signal (AC) analysis only excites"
                        " sources that carry 'ac <magnitude>'. None do, so"
                        " every node voltage in the AC plot is exactly 0 and"
                        " the Bode plot is empty."
                    ),
                    suggestion=(
                        "Give the input source an AC magnitude: in eSim's"
                        " Source Details set 'AC magnitude' to 1 (netlist: 'ac"
                        " 1')."
                    ),
                    stage="pre-run",
                    elements=[s.name for s in sources],
                    fix_id="add_ac_magnitude",
                )
            )
        if len(analysis.args) >= 4:
            start = parse_value(analysis.args[2])
            stop = parse_value(analysis.args[3])
            sweep = analysis.args[0].lower()
            if (
                start is not None
                and stop is not None
                and (start <= 0 and sweep in ("dec", "oct") or stop < start)
            ):
                findings.append(
                    Finding(
                        code="SD-L08",
                        severity=ERROR,
                        title=(
                            f"AC sweep from {fmt(start, 'Hz')} to"
                            f" {fmt(stop, 'Hz')} is invalid"
                        ),
                        detail=(
                            f"{where}. A logarithmic sweep cannot start at 0"
                            " Hz, and the stop frequency must be above the"
                            " start."
                        ),
                        suggestion=(
                            "Start at a small positive frequency such as 1 Hz."
                        ),
                        stage="pre-run",
                    )
                )
    return findings


def check_dc_sweep(net: Netlist) -> List[Finding]:
    """SD-L09: `.dc` sweeping a source that does not exist."""
    names = (
        {e.key for e in net.sources()}
        | {e.key for e in net.elements if e.kind == "R"}
    )
    findings = []
    for analysis in net.analyses:
        if analysis.kind != "dc" or not analysis.args:
            continue
        target = analysis.args[0].lower()
        if target == "temp" or target in names:
            continue
        findings.append(
            Finding(
                code="SD-L09",
                severity=ERROR,
                title=(
                    f"DC sweep source '{analysis.args[0]}' is not in the"
                    " circuit"
                ),
                detail=(
                    f"netlist line {analysis.line_no}:"
                    f" {analysis.line.strip()}. Sources present:"
                    f" {', '.join(e.name for e in net.sources()) or 'none'}."
                ),
                suggestion=(
                    "In the Analysis tab choose a source that exists in the"
                    " schematic."
                ),
                stage="pre-run",
            )
        )
    return findings


def check_suspicious_values(net: Netlist) -> List[Finding]:
    """SD-L10: values that are legal SPICE but almost certainly a typo.

    The classic one: SPICE suffixes are case-insensitive, so '1M' is one
    *milli*-ohm, not one megaohm ('1meg'). A capacitor written as '10' is
    10 farads."""
    findings = []
    for element in net.elements:
        if element.kind not in "RC" or not element.value:
            continue
        value = parse_value(element.value)
        if value is None:
            continue
        suffix = value_suffix(element.value)
        if element.kind == "R" and suffix.lower() == "m" and value < 1:
            findings.append(
                Finding(
                    code="SD-L10",
                    severity=WARNING,
                    title=(
                        f"{element.name} = {element.value} means {value:g} ohm"
                        " (milli), not megaohms"
                    ),
                    detail=(
                        f"Line {element.line_no}: {element.line.strip()}. In"
                        " SPICE 'M' and 'm' both mean milli (1e-3); mega is"
                        " 'MEG'."
                    ),
                    suggestion=(
                        f"If you meant megaohms write {element.value[:-1]}MEG."
                    ),
                    stage="pre-run",
                    elements=[element.name],
                )
            )
        elif element.kind == "C" and value >= 1e-3 and not suffix:
            findings.append(
                Finding(
                    code="SD-L10",
                    severity=WARNING,
                    title=(
                        f"{element.name} = {element.value} is"
                        f" {fmt(value, 'F')}"
                    ),
                    detail=(
                        f"Line {element.line_no}: {element.line.strip()}. A"
                        " value without a suffix is in farads; real circuit"
                        " capacitors are pF to mF."
                    ),
                    suggestion=(
                        f"Add the unit prefix, e.g. {element.value}u or"
                        f" {element.value}n."
                    ),
                    stage="pre-run",
                    elements=[element.name],
                )
            )
    return findings


def check_plot_targets(net: Netlist) -> List[Finding]:
    """SD-L11: a plotted node that no longer exists (renamed net label)."""
    known = {_norm(n) for n in net.nodes()}
    missing = [n for n in net.plot_nodes if _norm(n) not in known]
    if not missing:
        return []
    return [
        Finding(
            code="SD-L11",
            severity=WARNING,
            title=(
                f"Plotted node{'s' if len(missing) > 1 else ''} not in the"
                " circuit: "
            )
            + ", ".join(missing),
            detail=(
                "The netlist asks to plot "
                + ", ".join(f"v({m})" for m in missing)
                + " but no component connects to that node, so that trace will"
                " be missing or empty."
            ),
            suggestion=(
                "Check the net label / plot probe in the schematic matches the"
                " node name, then convert the netlist again."
            ),
            stage="pre-run",
            nodes=missing,
        )
    ]


CHECKS = (
    check_dc_path,
    check_voltage_loops,
    check_duplicate_names,
    check_transient_setup,
    check_ac_setup,
    check_dc_sweep,
    check_suspicious_values,
    check_plot_targets,
)


def lint(net: Netlist) -> List[Finding]:
    """Run every pre-run check on a netlist."""
    findings: List[Finding] = []
    for check in CHECKS:
        try:
            findings.extend(check(net))
        except Exception as exc:  # a broken check must not hide the others
            findings.append(
                Finding(
                    code="SD-X00",
                    severity=INFO,
                    title=f"{check.__name__} could not run",
                    detail=repr(exc),
                    suggestion="Please report this netlist.",
                    stage="pre-run",
                )
            )
    return findings
