"""One install/update/uninstall at a time, across every Tool Manager window.

The main window (Quick Setup, Uninstall tab), the Individual Tools tab and the
Uninstall window each start backend processes that install or remove tools.
Two of those running at once compete for the same installers, package
managers (apt/dnf/pacman, MSYS2's pacman) and the same information.json, so
every window asks this guard before it starts one, and releases it when done.

Read-only "check" runs do not take the guard.

All callers run on the Qt GUI thread, so no locking is needed. Qt-free, so it
is unit-tested without PyQt6.
"""


class OperationGuard:
    def __init__(self):
        self._token = None
        self._description = None

    @property
    def busy(self):
        return self._token is not None

    @property
    def description(self):
        """What is running, e.g. "Analog Mode installation", or None."""
        return self._description

    def acquire(self, description):
        """Return a token if nothing else is running, otherwise None."""
        if self._token is not None:
            return None
        self._token = object()
        self._description = description
        return self._token

    def release(self, token):
        """Release the guard; a token that does not hold it is ignored."""
        if token is not None and token is self._token:
            self._token = None
            self._description = None

    def busy_message(self):
        return (f"{self._description} is still running.\n\n"
                "Please wait for it to finish before starting another "
                "installation, update or uninstall.")

    def close_message(self):
        return (f"{self._description} is still running.\n\n"
                "Closing now could leave a tool half-installed or "
                "half-removed. Please wait until it finishes, then close "
                "the window.")


# Shared by main.py and gui_fixed.py, which run in the same process.
GUARD = OperationGuard()
