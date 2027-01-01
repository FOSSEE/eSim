"""eSim Simulation Doctor: catch simulations that 'succeed' but are wrong.

from sim_doctor import diagnose, explain
report = diagnose("/path/to/eSim/project", console_text=console)
print(explain(report))
"""

from .explain import explain, offline_explanation
from .findings import ERROR, INFO, WARNING, Finding
from .fixes import apply_fixes
from .report import Report, diagnose

__all__ = [
    "diagnose",
    "explain",
    "offline_explanation",
    "apply_fixes",
    "Report",
    "Finding",
    "ERROR",
    "WARNING",
    "INFO",
]
__version__ = "0.1.0"
