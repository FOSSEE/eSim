#!/usr/bin/env python3
"""
Reading the status line a Tool Manager backend prints for the GUI.

Every backend command ends by printing one ``state|field2|field3`` line, and
the GUI shows the result of that line. The two backends fill the last two
fields differently, so the meaning of each field depends on which backend
wrote it:

=============  =================================  =================================
backend        field2                             field3
=============  =================================  =================================
``windows``    installed version, ``none`` or     requested (target) version;
               ``unknown``; for a failure, the    for ``error``, the message
               reason (``not_found``, ...)
``linux``      the tool id (``kicad``, ...)       where it is installed (a path or
                                                  ``dpkg``), ``none``, or the
                                                  reason / package manager
=============  =================================  =================================

The Linux backend never reports a version, so an installed tool is shown as
"version unknown" there rather than with its name or path. This module only
reads the lines; it does not change what either backend prints. It has no Qt
dependency so it can be unit tested anywhere.
"""

from dataclasses import dataclass
from typing import Optional

WINDOWS = "windows"
LINUX = "linux"

KNOWN_STATES = frozenset({
    "installed", "not_installed", "wrong_version",
    "install_failed", "update_failed", "uninstall_failed",
    "error", "not_supported",
})
FAILURE_STATES = frozenset({"install_failed", "update_failed", "uninstall_failed"})

# Values a backend prints when it has no version to report.
_NO_VERSION = {"", "none"}
UNKNOWN = "unknown"


@dataclass(frozen=True)
class ToolStatus:
    state: str
    version: Optional[str]   # installed version, UNKNOWN, or None if not installed
    detail: str              # path, target, reason or message, depending on state


def backend_format(is_windows: bool) -> str:
    """The status format of the backend the GUI runs on this platform."""
    return WINDOWS if is_windows else LINUX


def parse_status_line(line: str, fmt: str) -> Optional[ToolStatus]:
    """Parse one ``state|field2|field3`` line, or return None if it is not one."""
    line = line.strip()
    if line.count("|") != 2:
        return None
    state, field2, field3 = (part.strip() for part in line.split("|"))
    if state not in KNOWN_STATES:
        return None

    if state == "error":
        # Written by the GUI's own worker ("error|none|<message>") as well as
        # by the backends; the message is always the last field.
        return ToolStatus(state, None, field3)

    if fmt == WINDOWS:
        if state in ("installed", "wrong_version"):
            version = UNKNOWN if field2.lower() in _NO_VERSION | {UNKNOWN} else field2
            return ToolStatus(state, version, field3)
        if state in FAILURE_STATES:
            return ToolStatus(state, None, field2)
        return ToolStatus(state, None, field3)

    # Linux: field2 is the tool id and carries no version.
    if state in ("installed", "wrong_version"):
        return ToolStatus(state, UNKNOWN, field3)
    return ToolStatus(state, None, field3)


def last_status(output: str, fmt: str) -> Optional[ToolStatus]:
    """The last status line in a backend's output, or None if there is none."""
    for line in reversed(output.splitlines()):
        status = parse_status_line(line, fmt)
        if status is not None:
            return status
    return None


def status_bar_text(status: Optional[ToolStatus]) -> str:
    """Text for the main window's status bar: a version, or "Not installed"."""
    if status is None or status.state != "installed":
        return "Not installed"
    if status.version == UNKNOWN:
        return "installed"
    return status.version


def installed_column_text(status: ToolStatus) -> str:
    """Text for the "Installed" column of the Individual Tools table."""
    if status.state in ("installed", "wrong_version"):
        if status.version == UNKNOWN:
            return "Installed (ver unknown)"
        return status.version
    if status.state == "not_installed":
        return "Not installed"
    # A failure, error or "not supported" result says nothing reliable about
    # what is installed now; the reason goes to the log instead.
    return "—"


def backend_missing_message(system):
    """Shown when there is no backend script for this OS (e.g. macOS today)."""
    return (f"The Tool Manager does not support {system} yet: there is no "
            "backend for it, so tools cannot be checked, installed or "
            "removed here.")
