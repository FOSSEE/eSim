"""Find warnings ngspice printed during a run that still exited with code 0.

eSim treats exit code 0 as success and only explains *failed* runs. But
ngspice often recovers from trouble and carries on: it steps gmin or the
sources to force convergence, shrinks the timestep, ignores unknown
parameters, or drops a model line it could not read. The waveform can then
be wrong while eSim reports "Simulation completed successfully".
"""

from __future__ import annotations

import re
from typing import Dict, List, Tuple

from .findings import INFO, WARNING, Finding

# (code, regex, severity, title, suggestion)
_PATTERNS: List[Tuple[str, str, str, str, str]] = [
    (
        "SD-C01",
        r"timestep too small",
        WARNING,
        "ngspice hit 'timestep too small' but kept going",
        (
            "The waveform around that time is unreliable. Look for very fast"
            " edges (rise/fall time 0), ideal switches, or a missing series"
            " resistance; give sources a small non-zero rise/fall time."
        ),
    ),
    (
        "SD-C02",
        r"gmin stepping|source stepping|trying gmin|trying source",
        INFO,
        "ngspice needed gmin/source stepping to find the operating point",
        (
            "The circuit was hard to solve at t=0. Check for floating gates, "
            "missing bias resistors or unrealistic component values."
        ),
    ),
    (
        "SD-C03",
        r"(unrecognized|unknown) parameter|parameter .* ignored|"
        r"model parameter.*not (found|recognized)|model issue on line",
        WARNING,
        "ngspice ignored a parameter it did not recognise",
        (
            "A model or component parameter was silently dropped, so the part"
            " behaves with default values for it. If the model comes from"
            " eSim's library, the model file may need fixing (often a '+'"
            " continuation line); otherwise check the spelling against the"
            " ngspice manual."
        ),
    ),
    (
        "SD-C04",
        r"warning:.*(ignored|not available)",
        INFO,
        "ngspice ignored a line or command",
        (
            "Part of the netlist had no effect on the run; make sure it was"
            " not needed."
        ),
    ),
    (
        "SD-C05",
        r"trouble with node|singular matrix|doanalyses|too many iterations",
        WARNING,
        "ngspice reported numerical trouble during the run",
        (
            "Even though the run finished, results near that point are"
            " suspect. A node may have no DC path to ground or two ideal"
            " sources may fight."
        ),
    ),
    (
        "SD-C06",
        r"warning:",
        INFO,
        "ngspice printed a warning",
        (
            "Read the warning; ngspice continued, but the result may differ"
            " from what the schematic suggests."
        ),
    ),
]

# Lines ngspice prints on every healthy eSim run.
_BENIGN = re.compile(
    r"no compatibility mode selected|command 'plot' is not available during "
    r"batch|^\[esim\]|unusual leading characters|p[sd] = .* is less than w",
    re.I,
)


def check_console(console_text: str) -> List[Finding]:
    """Return one finding per warning kind, with up to three example lines."""
    if not console_text:
        return []
    hits: Dict[str, List[str]] = {}
    for raw in console_text.splitlines():
        line = raw.strip()
        if not line or _BENIGN.search(line):
            continue
        low = line.lower()
        for code, pattern, *_ in _PATTERNS:
            if re.search(pattern, low):
                hits.setdefault(code, [])
                if line not in hits[code]:
                    hits[code].append(line)
                break  # first (most specific) pattern wins
    findings: List[Finding] = []
    for code, pattern, severity, title, suggestion in _PATTERNS:
        lines = hits.get(code)
        if not lines:
            continue
        shown = "\n".join(f"  {line}" for line in lines[:3])
        more = f"\n  (+{len(lines) - 3} more)" if len(lines) > 3 else ""
        findings.append(
            Finding(
                code=code,
                severity=severity,
                title=title,
                detail=(
                    "The run exited normally, but the console"
                    f" contains:\n{shown}{more}"
                ),
                suggestion=suggestion,
                stage="post-run",
            )
        )
    return findings
