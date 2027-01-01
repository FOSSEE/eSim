"""Run every check on an eSim project and collect one report."""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from typing import Dict, List, Optional

from .console import check_console
from .findings import ERROR, INFO, WARNING, Finding, sort_findings
from .health import check_plots
from .lint import lint
from .netlist import Netlist, load_netlist
from .rawfile import RawFileError, load_raw

RAW_NAME = "plot_data.raw"


@dataclass
class Report:
    """Everything the Simulation Doctor found for one project."""

    project_dir: str
    netlist_path: Optional[str]
    raw_path: Optional[str]
    findings: List[Finding] = field(default_factory=list)
    notes: List[str] = field(default_factory=list)  # why a stage was skipped
    netlist: Optional[Netlist] = None

    def count(self, severity: str) -> int:
        """Number of findings with the given severity."""
        return sum(1 for f in self.findings if f.severity == severity)

    @property
    def healthy(self) -> bool:
        """True if there are no errors or warnings."""
        return not any(f.severity in (ERROR, WARNING) for f in self.findings)

    def summary(self) -> str:
        """One line such as: 1 error, 2 warnings."""
        if not self.findings:
            return "No problems found."
        parts = []
        for sev, word in (
            (ERROR, "error"),
            (WARNING, "warning"),
            (INFO, "note"),
        ):
            n = self.count(sev)
            if n:
                parts.append(f"{n} {word}{'s' if n > 1 else ''}")
        return ", ".join(parts)

    def to_dict(self) -> Dict:
        """Return the report as a JSON-ready dictionary."""
        return {
            "project_dir": self.project_dir,
            "netlist": self.netlist_path,
            "rawfile": self.raw_path,
            "summary": self.summary(),
            "healthy": self.healthy,
            "notes": self.notes,
            "findings": [f.to_dict() for f in self.findings],
        }


def find_netlist(project_dir: str) -> Optional[str]:
    """The project's main netlist, <stem>.cir.out.

    The stem is the .proj file's name. It is not always the folder's name
    as given: eSim keys projects by a canonical path, which is lower-cased
    on case-insensitive filesystems. A folder can also hold the .cir.out of
    its subcircuits, so "the only .cir.out" is only the last resort.
    """
    try:
        files = os.listdir(project_dir)
    except OSError:
        return None
    outs = {f.lower(): f for f in files if f.lower().endswith(".cir.out")}
    stems = [f[: -len(".proj")] for f in files if f.lower().endswith(".proj")]
    stems.append(os.path.basename(os.path.normpath(project_dir)))
    for stem in stems:
        match = outs.get(stem.lower() + ".cir.out")
        if match:
            return os.path.join(project_dir, match)
    return (
        os.path.join(project_dir, next(iter(outs.values())))
        if len(outs) == 1
        else None
    )


def diagnose(
    target: str,
    console_text: Optional[str] = None,
    pre_run: bool = True,
    post_run: bool = True,
    check_age: bool = True,
) -> Report:
    """Check an eSim project directory (or a single netlist file).

    ``console_text`` is the ngspice console of the last run, if known.
    Post-run checks only use a rawfile that is newer than the netlist, so
    results of an earlier version of the circuit are never judged
    (``check_age=False`` turns that off, e.g. for files fresh from git).
    """
    if os.path.isfile(target):
        netlist_path, project_dir = target, os.path.dirname(
            os.path.abspath(target)
        )
    else:
        project_dir = target
        netlist_path = find_netlist(project_dir)
    report = Report(
        project_dir=project_dir, netlist_path=netlist_path, raw_path=None
    )
    net = None
    if netlist_path:
        try:
            net = load_netlist(netlist_path)
            report.netlist = net
        except OSError as exc:
            report.notes.append(f"Could not read the netlist: {exc}")
    else:
        report.notes.append(
            "No .cir.out netlist found; convert the schematic first."
        )
    if pre_run and net is not None:
        report.findings.extend(lint(net))
    if post_run:
        raw = os.path.join(project_dir, RAW_NAME)
        if not os.path.isfile(raw):
            report.notes.append(
                "No simulation results (plot_data.raw) yet; "
                "post-run checks skipped."
            )
        elif (
            check_age
            and netlist_path
            and os.path.getmtime(raw) < os.path.getmtime(netlist_path)
        ):
            report.notes.append(
                "plot_data.raw is older than the netlist, so it belongs "
                "to an earlier version of the circuit; run the "
                "simulation again to check the results."
            )
        else:
            report.raw_path = raw
            try:
                report.findings.extend(check_plots(net, load_raw(raw)))
            except (RawFileError, OSError, ValueError) as exc:
                report.notes.append(f"Results not checked: {exc}")
        if console_text:
            report.findings.extend(check_console(console_text))
    codes = {f.code for f in report.findings}
    if "SD-H07" in codes:  # measured sampling supersedes the requested step
        report.findings = [f for f in report.findings if f.code != "SD-L06"]
    report.findings = sort_findings(report.findings)
    return report
