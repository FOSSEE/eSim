"""Post-run checks on the waveforms of a run ngspice reported as successful.

eSim's AI Assistant explains failed runs. These checks catch the silent
failures: the run exits with code 0, the plot window opens, and the curves
are wrong. Each check uses the netlist to know what the user cares about
(the nodes in `plot v(...)` lines) and what the circuit should do (source
values, periods), instead of guessing from node names.
"""

from __future__ import annotations

import math
from typing import Dict, List, Optional, Sequence

from .findings import ERROR, INFO, WARNING, Finding, fmt
from .lint import POINTS_PER_PERIOD, source_periods
from .netlist import Netlist, is_ground
from .rawfile import Plot

FLAT_REL = 1e-3  # peak-to-peak below 0.1 % of the level: flat
ZERO_ABS = 1e-9  # volts
CLIP_DISTORTION = 0.05  # RMS deviation from a pure sine, relative to its RMS
CLIP_SHORT = 0.05  # a peak this far (relative to amplitude) below the fit
HUGE_FACTOR = 100  # node voltage this many times the largest source
SUPPLY_CURRENT = 1.0  # amperes drawn from a DC source


def _v(node: str) -> str:
    return f"v({node.lower()})"


def _finite(values: Optional[Sequence[float]]) -> List[float]:
    """NaN/Inf samples are reported by SD-H01; the other checks skip them."""
    return [v for v in (values or []) if math.isfinite(v)]


def _stats(values: Sequence[float]) -> Dict[str, float]:
    lo, hi = min(values), max(values)
    return {
        "min": lo,
        "max": hi,
        "pp": hi - lo,
        "level": max(abs(lo), abs(hi)),
    }


def _internal(vec: str) -> bool:
    """v(x1.17): a node inside a subcircuit model, not the user's circuit."""
    return "." in vec


def _driven(net: Optional[Netlist]) -> set:
    """Vectors whose value is set directly by the user, not by the circuit:
    nodes tied to ground through a voltage source, and nodes on XSPICE
    (digital/bridge) parts, where a constant logic level is normal."""
    out = set()
    if not net:
        return out
    for s in net.sources("V"):
        if len(s.nodes) >= 2:
            if is_ground(s.nodes[1]):
                out.add(_v(s.nodes[0]))
            if is_ground(s.nodes[0]):
                out.add(_v(s.nodes[1]))
    for e in net.elements:
        if e.kind == "A":
            out.update(_v(n) for n in e.nodes)
    return out


def _targets(net: Optional[Netlist], plot: Plot) -> List[str]:
    """Vectors the user looks at: plotted nodes, else every node voltage that
    is not pinned directly by a source to ground."""
    available = set(plot.voltage_vectors())
    driven = _driven(net)
    if net and net.plot_nodes:
        wanted = [_v(n) for n in net.plot_nodes if _v(n) in available]
        if wanted:
            return [v for v in wanted if v not in driven]
    return [
        v
        for v in plot.voltage_vectors()
        if v not in driven and not _internal(v)
    ]


def _varying_inputs(net: Optional[Netlist], plot: Plot) -> List[str]:
    if not net:
        return []
    names = []
    for s in net.sources():
        w = s.waveform
        if not w:
            continue
        if plot.kind == "tran" and w.kind in ("sin", "pulse", "pwl", "exp"):
            lo, hi = w.amplitude_range
            if hi - lo > 0:
                names.append(s.name)
        elif plot.kind == "ac" and w.ac_mag:
            names.append(s.name)
    return names


def check_non_finite(plot: Plot) -> List[Finding]:
    """SD-H01: NaN / Inf samples. ngspice writes them when a node is
    undefined (no DC path) or a behavioural expression divides by zero."""
    bad = {k: v for k, v in plot.non_finite.items() if v}
    if not bad:
        return []
    listing = ", ".join(f"{k} ({n} samples)" for k, n in sorted(bad.items()))
    return [
        Finding(
            code="SD-H01",
            severity=ERROR,
            title=f"{plot.name}: results contain NaN/Inf values",
            detail=(
                f"Non-finite samples in {listing}. The plot will have gaps or"
                " be blank."
            ),
            suggestion=(
                "Usually a node without a DC path to ground, a zero-valued"
                " component, or a behavioural source dividing by zero. Check"
                " the listed nodes."
            ),
            stage="post-run",
            nodes=sorted(bad),
        )
    ]


def check_dead_outputs(net: Optional[Netlist], plot: Plot) -> List[Finding]:
    """SD-H02/H03: a plotted signal that is exactly 0, or does not move at all
    while the input does."""
    if plot.kind not in ("tran", "ac", "dc"):
        return []
    findings = []
    inputs = _varying_inputs(net, plot)
    for vec in _targets(net, plot):
        values = _finite(plot.data.get(vec))
        if len(values) < 2:
            continue
        s = _stats(values)
        if s["level"] < ZERO_ABS:
            findings.append(
                Finding(
                    code="SD-H02",
                    severity=WARNING,
                    title=f"{vec} is 0 for the whole {plot.name.lower()}",
                    detail=(
                        f"{vec} never leaves 0 V ({len(values)} points). The"
                        " run succeeded, but this signal carries nothing."
                    ),
                    suggestion=(
                        "Check the signal reaches this node: an open"
                        " connection in the schematic, a source set to 0, a"
                        " missing 'ac 1' for AC analysis, or a transistor that"
                        " is fully off."
                    ),
                    stage="post-run",
                    nodes=[vec],
                )
            )
        elif (
            inputs and plot.kind == "tran" and s["pp"] <= FLAT_REL * s["level"]
        ):
            findings.append(
                Finding(
                    code="SD-H03",
                    severity=WARNING,
                    title=(
                        f"{vec} stays at {fmt(s['max'], 'V')} although the"
                        " input changes"
                    ),
                    detail=(
                        f"{', '.join(inputs)}"
                        f" {'vary' if len(inputs) > 1 else 'varies'} during"
                        f" the {plot.name.lower()}, but {vec} moves only"
                        f" {fmt(s['pp'], 'V')}. Expected for a regulator"
                        " output; for an amplifier or filter it means the"
                        " signal is not getting through (stage saturated or"
                        " cut off, or a broken path)."
                    ),
                    suggestion=(
                        "Check the DC operating point (bias) of the stage and"
                        " that the input is connected."
                    ),
                    stage="post-run",
                    nodes=[vec],
                )
            )
    return findings


def _rails(net: Optional[Netlist]) -> List[float]:
    if not net:
        return []
    return [
        s.waveform.dc
        for s in net.sources("V")
        if s.waveform and s.waveform.kind == "dc" and s.waveform.dc
    ]


def _resample(
    time: Sequence[float],
    values: Sequence[float],
    start: float,
    step: float,
    count: int,
) -> List[float]:
    """Linear interpolation at start + i*step; ngspice's time points are not
    evenly spaced, so they cannot be used as samples directly."""
    out, j = [], 0
    for i in range(count):
        t = start + i * step
        while j < len(time) - 2 and time[j + 1] < t:
            j += 1
        t0, t1 = time[j], time[j + 1]
        x0, x1 = values[j], values[j + 1]
        out.append(x0 if t1 == t0 else x0 + (x1 - x0) * (t - t0) / (t1 - t0))
    return out


def sine_fit(
    time: Sequence[float],
    values: Sequence[float],
    period: float,
    per_cycle: int = 64,
) -> Optional[Dict[str, float]]:
    """Fit offset + one sine at the input frequency to the settled part of
    the run (the whole periods in its second half, after start-up).

    Returns the fit amplitude, the distortion (RMS of what the sine cannot
    explain, relative to the sine's RMS) and how far the real peaks fall
    short of the fitted ones at the top and bottom, relative to amplitude.
    """
    if len(time) < 4:
        return None
    end = time[-1]
    cycles = int((end - (time[0] + end) / 2) / period)
    if cycles < 1:
        return None
    start = end - cycles * period
    n = cycles * per_cycle
    x = _resample(time, values, start, period / per_cycle, n)
    w = 2 * math.pi / per_cycle
    offset = sum(x) / n
    a = 2 / n * sum(v * math.cos(w * i) for i, v in enumerate(x))
    b = 2 / n * sum(v * math.sin(w * i) for i, v in enumerate(x))
    amp = math.hypot(a, b)
    if amp <= 0:
        return None
    fit = [
        offset + a * math.cos(w * i) + b * math.sin(w * i) for i in range(n)
    ]
    resid = math.sqrt(sum((v - f) ** 2 for v, f in zip(x, fit)) / n)
    return {
        "amp": amp,
        "offset": offset,
        "distortion": resid / (amp / math.sqrt(2)),
        "top_short": (offset + amp - max(x)) / amp,
        "bottom_short": (min(x) - (offset - amp)) / amp,
        "max": max(x),
        "min": min(x),
    }


def check_clipping(net: Optional[Netlist], plot: Plot) -> List[Finding]:
    """SD-H04: an output whose shape is no longer a sine although the only
    input is one: the stage is clipping or saturating.

    Method: fit a sine at the input frequency to the settled output. A linear
    circuit (filter, amplifier within its range) is explained almost
    perfectly; clipping leaves a large remainder, and the side whose peaks
    fall short of the fit is the side that is flattened.
    """
    if plot.kind != "tran" or not net:
        return []
    sines = [
        s
        for s in net.sources()
        if s.waveform
        and s.waveform.kind == "sin"
        and s.waveform.period
        and len(s.waveform.params) >= 2
        and s.waveform.params[1]
    ]
    if len({round(s.waveform.period, 15) for s in sines}) != 1:
        return (
            []
        )  # no sine input, or several tones: a pure-sine fit does not apply
    if any(
        s.waveform and s.waveform.kind in ("pulse", "pwl", "exp")
        for s in net.sources()
    ):
        return []
    if any(e.kind == "D" for e in net.elements):
        return (
            []
        )  # rectifiers, clippers, limiters: a flattened output is the design
    period = sines[0].waveform.period
    time = plot.scale
    if (
        len(time) < 2
        or len(time) * period / max(time[-1] - time[0], 1e-30)
        < POINTS_PER_PERIOD
    ):
        return []  # under-sampled: SD-H07 reports that; a fit would be noise
    rails = _rails(net)
    findings = []
    for vec in _targets(net, plot):
        values = plot.data.get(vec) or []
        if len(values) != len(time) or plot.non_finite.get(vec):
            continue
        fit = sine_fit(time, values, period)
        if not fit or fit["amp"] < 1e-6 or fit["distortion"] < CLIP_DISTORTION:
            continue
        sides = [
            (side, fit[key], fit[short])
            for side, key, short in (
                ("top", "max", "top_short"),
                ("bottom", "min", "bottom_short"),
            )
            if fit[short] >= CLIP_SHORT
        ]
        where = " and ".join(
            f"{side} at {fmt(level, 'V')}" for side, level, _ in sides
        )
        near = [
            r
            for r in rails
            for _, level, _ in sides
            if abs(abs(level) - abs(r)) < 0.1 * abs(r)
        ]
        rail_note = (
            f" The {fmt(near[0], 'V')} supply rail is the limit."
            if near
            else ""
        )
        findings.append(
            Finding(
                code="SD-H04",
                severity=WARNING,
                title=(
                    f"{vec} is distorted ({fit['distortion']:.0%})"
                    + (f": flattened at the {where}" if sides else "")
                ),
                detail=(
                    f"The only input is a {fmt(1 / period, 'Hz')} sine, but in"
                    f" the settled part of the run {vec} differs from a sine"
                    f" by {fit['distortion']:.0%} (RMS). A linear stage stays"
                    f" below {CLIP_DISTORTION:.0%}."
                    + (
                        f" Its peaks are cut short at the {where}: an"
                        " amplifying stage is saturating or cutting off."
                        if sides
                        else ""
                    )
                    + rail_note
                ),
                suggestion=(
                    "Reduce the input amplitude or the gain, or move the bias"
                    " point to the middle of the supply so the output can"
                    " swing both ways."
                ),
                stage="post-run",
                nodes=[vec],
            )
        )
    return findings


def check_magnitudes(net: Optional[Netlist], plot: Plot) -> List[Finding]:
    """SD-H05: node voltages far beyond every source in the circuit, which
    real circuits without transformers/boost stages cannot produce."""
    if not net or plot.kind not in ("tran", "dc", "op"):
        return []
    biggest = 0.0
    for s in net.sources("V"):
        if s.waveform:
            lo, hi = s.waveform.amplitude_range
            biggest = max(biggest, abs(lo), abs(hi))
    if any(e.kind in "LK" for e in net.elements) or biggest <= 0:
        return []  # inductive kick and transformers can legitimately do this
    limit = HUGE_FACTOR * biggest
    over = []
    for vec in plot.voltage_vectors():
        values = plot.data.get(vec) or []
        if _internal(vec):
            continue  # ideal elements inside vendor models may do this
        values = _finite(values)
        if values and max(abs(v) for v in values) > limit:
            over.append((vec, max(values, key=abs)))
    if not over:
        return []
    listing = ", ".join(f"{v} reaches {fmt(x, 'V')}" for v, x in over[:5])
    sweep = plot.kind == "dc"
    return [
        Finding(
            # A DC sweep may deliberately drive a part through regions it
            # cannot conduct in (e.g. a current source reversing a
            # junction): a note only.
            code="SD-H05",
            severity=INFO if sweep else WARNING,
            title="Node voltages far larger than any source"
            + (" during the DC sweep" if sweep else ""),
            detail=(
                f"{listing}; the largest source is {fmt(biggest, 'V')}. This"
                " usually means a node is held only by a current source or a"
                " capacitor, or an ideal element is missing its load."
                + (
                    " In a sweep it often means a current source is pushing"
                    " current the circuit cannot carry at those sweep values"
                    " (check the source direction and sweep range)."
                    if sweep
                    else ""
                )
            ),
            suggestion=(
                "Check the listed nodes have a sensible load and DC path to"
                " ground."
            ),
            stage="post-run",
            nodes=[v for v, _ in over],
        )
    ]


def check_supply_current(net: Optional[Netlist], plot: Plot) -> List[Finding]:
    """SD-H06: a DC source delivering amperes: usually a short circuit or a
    resistor value off by 1000 (10 instead of 10k)."""
    if not net or plot.kind not in ("tran", "dc", "op"):
        return []
    findings = []
    for s in net.sources("V"):
        if not s.waveform or s.waveform.kind != "dc" or not s.waveform.dc:
            continue
        vec = f"i({s.key})"
        values = _finite(plot.data.get(vec))
        if not values:
            continue
        peak = max(abs(v) for v in values)
        if peak >= SUPPLY_CURRENT:
            power = peak * abs(s.waveform.dc)
            findings.append(
                Finding(
                    code="SD-H06",
                    severity=WARNING,
                    title=(
                        f"{s.name} supplies {fmt(peak, 'A')}"
                        f" ({fmt(power, 'W')})"
                    ),
                    detail=(
                        f"The {fmt(s.waveform.dc, 'V')} source {s.name}"
                        f" delivers up to {fmt(peak, 'A')}. Small-signal"
                        " circuits draw milliamps."
                    ),
                    suggestion=(
                        "Look for a short to ground, a resistor value missing"
                        " its 'k' or 'meg', or a transistor driven fully on"
                        " with no current limit."
                    ),
                    stage="post-run",
                    elements=[s.name],
                )
            )
    return findings


def check_sampling(net: Optional[Netlist], plot: Plot) -> List[Finding]:
    """SD-H07: the transient result has too few points per cycle of the
    fastest input (the pre-run check sees the requested step; this one sees
    what ngspice actually stored)."""
    if not net or plot.kind != "tran":
        return []
    periods = source_periods(net, kinds=("sin",))
    time = plot.scale
    if not periods or len(time) < 2:
        return []
    element, period = min(periods, key=lambda p: p[1])
    duration = time[-1] - time[0]
    if duration <= 0:
        return []
    per_cycle = len(time) * period / duration
    if per_cycle >= POINTS_PER_PERIOD:
        return []
    return [
        Finding(
            code="SD-H07",
            severity=WARNING,
            title=(
                f"Only {per_cycle:.1f} stored points per cycle of"
                f" {element.name} ({fmt(1 / period, 'Hz')})"
            ),
            detail=(
                f"The run stored {len(time)} points over {fmt(duration, 's')}."
                " Curves of this signal will look jagged and peaks will be"
                " wrong."
            ),
            suggestion=(
                f"Reduce the transient step to {fmt(period / 50, 's')} or"
                " less."
            ),
            stage="post-run",
            elements=[element.name],
            fix_id="retime_transient",
        )
    ]


def check_truncated(plot: Plot) -> List[Finding]:
    """Report a result file that ngspice did not finish writing."""
    if not plot.notes:
        return []
    return [
        Finding(
            code="SD-H08",
            severity=INFO,
            title=f"{plot.name}: result file incomplete",
            detail="; ".join(plot.notes),
            suggestion=(
                "The run may have been interrupted; run the simulation again."
            ),
            stage="post-run",
        )
    ]


def check_plots(net: Optional[Netlist], plots: List[Plot]) -> List[Finding]:
    """Run every post-run check on the plots of one simulation."""
    findings: List[Finding] = []
    for plot in plots:
        for check in (check_non_finite, check_truncated):
            findings.extend(check(plot))
        for check in (
            check_dead_outputs,
            check_clipping,
            check_magnitudes,
            check_supply_current,
            check_sampling,
        ):
            try:
                findings.extend(check(net, plot))
            except Exception as exc:  # never let one check hide the others
                findings.append(
                    Finding(
                        code="SD-X00",
                        severity=INFO,
                        title=f"{check.__name__} could not run",
                        detail=repr(exc),
                        suggestion="Please report this case.",
                        stage="post-run",
                    )
                )
    return findings
