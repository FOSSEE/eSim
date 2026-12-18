"""main.py when the Individual Tools tab (gui_fixed) cannot be imported.

main.py used to swallow the ImportError and then call ToolManagerGUI() while
building the window, which raised NameError and hid the real cause. These
tests use the same PyQt6 stand-in as test_gui_status_display.py, so they run
without PyQt6 (CI). The real window is covered in test_gui_concurrency_qt.py.
"""
import sys
import types

import pytest

from test_gui_status_display import _QtModule


@pytest.fixture
def import_main(monkeypatch, fresh_import):
    """Return import_main(gui_fixed_module) -> main imported with PyQt6 stubbed."""
    package = types.ModuleType("PyQt6")
    monkeypatch.setitem(sys.modules, "PyQt6", package)
    for sub in ("QtWidgets", "QtCore", "QtGui"):
        mod = _QtModule(f"PyQt6.{sub}")
        monkeypatch.setitem(sys.modules, f"PyQt6.{sub}", mod)
        setattr(package, sub, mod)

    def _import(gui_fixed_module):
        monkeypatch.delitem(sys.modules, "main", raising=False)
        # None in sys.modules makes "from gui_fixed import ..." raise
        # ImportError, as a missing or broken file would.
        monkeypatch.setitem(sys.modules, "gui_fixed", gui_fixed_module)
        return fresh_import("main", sys.platform)

    yield _import
    for name in ("main", "gui_fixed", "status_protocol", "operation_guard"):
        sys.modules.pop(name, None)


def test_import_error_is_kept_not_swallowed(import_main, capsys):
    main = import_main(None)

    assert main.ToolManagerGUI is None
    assert main.TOOLS_GUI_ERROR.startswith("ModuleNotFoundError: ")
    assert "gui_fixed" in main.TOOLS_GUI_ERROR
    assert "Traceback" in capsys.readouterr().err     # the cause is printed


def test_a_module_without_the_class_is_reported_too(import_main):
    main = import_main(types.ModuleType("gui_fixed"))

    assert main.ToolManagerGUI is None
    assert "ToolManagerGUI" in main.TOOLS_GUI_ERROR


def test_no_error_when_gui_fixed_imports(import_main):
    fake = types.ModuleType("gui_fixed")
    fake.ToolManagerGUI = type("ToolManagerGUI", (), {})
    main = import_main(fake)

    assert main.ToolManagerGUI is fake.ToolManagerGUI
    assert main.TOOLS_GUI_ERROR is None
