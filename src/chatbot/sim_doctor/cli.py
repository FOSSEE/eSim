"""Command line: ``python -m sim_doctor <project-dir | netlist> [options]``.

Exit code: 0 healthy, 1 warnings only, 2 errors found.
"""

from __future__ import annotations

import argparse
import json
import sys

from .explain import DEFAULT_MODEL, explain, offline_explanation
from .findings import ERROR
from .fixes import apply_fixes
from .report import diagnose


def main(argv=None) -> int:
    """Run the command line tool; return 0 if healthy, 1 on
    warnings, 2 on errors.
    """
    parser = argparse.ArgumentParser(
        prog="sim_doctor",
        description="Find silent simulation problems in an eSim project.",
    )
    parser.add_argument(
        "target", help="eSim project folder, or a .cir.out netlist"
    )
    parser.add_argument(
        "--console", help="file with the ngspice console output of the run"
    )
    parser.add_argument(
        "--pre-only", action="store_true", help="only check the netlist"
    )
    parser.add_argument(
        "--any-age",
        action="store_true",
        help="check plot_data.raw even if it is older than the netlist",
    )
    parser.add_argument(
        "--json", action="store_true", help="print the report as JSON"
    )
    parser.add_argument(
        "--ai",
        action="store_true",
        help="ask the local Ollama model to explain the findings",
    )
    parser.add_argument("--model", default=DEFAULT_MODEL)
    parser.add_argument(
        "--fix",
        action="store_true",
        help=(
            "write <name>.doctor.cir.out with the safe fixes and show the diff"
        ),
    )
    args = parser.parse_args(argv)

    console = None
    if args.console:
        with open(args.console, encoding="utf-8", errors="replace") as handle:
            console = handle.read()
    report = diagnose(
        args.target,
        console_text=console,
        post_run=not args.pre_only,
        check_age=not args.any_age,
    )

    if args.json:
        print(json.dumps(report.to_dict(), indent=2))
    else:
        print(
            explain(report, model=args.model)
            if args.ai
            else offline_explanation(report)
        )

    if args.fix and report.netlist is not None:
        result = apply_fixes(report.netlist, report.findings, write=True)
        if result:
            print("\nSuggested fixes written to", result.path)
            for line in result.applied:
                print("  -", line)
            print("\n" + result.diff)
        else:
            print("\nNo automatic fix applies to these findings.")

    if any(f.severity == ERROR for f in report.findings):
        return 2
    return 0 if report.healthy else 1


if __name__ == "__main__":
    sys.exit(main())
