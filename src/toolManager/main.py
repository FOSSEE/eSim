#!/usr/bin/env python3
import os
import sys
import ctypes
import subprocess
from pathlib import Path
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout,
    QHBoxLayout, QPushButton, QLabel, QTabWidget,
    QMessageBox, QFrame, QProgressBar
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QFont
from platform_utils import IS_WINDOWS, IS_LINUX, IS_MAC, distro_label
from status_protocol import (
    backend_format, backend_missing_message, last_status, status_bar_text
)
from operation_guard import GUARD

# If the Individual Tools tab cannot be loaded, keep the reason and show it
# in that tab. Swallowing it used to end in a NameError when the window was
# built, with the real cause lost.
try:
    from gui_fixed import ToolManagerGUI
    TOOLS_GUI_ERROR = None
except Exception as e:
    import traceback
    traceback.print_exc()
    ToolManagerGUI = None
    TOOLS_GUI_ERROR = f"{type(e).__name__}: {e}"

# ==================== CONFIG ====================
BASE_DIR = Path(__file__).resolve().parent
INFO_JSON = BASE_DIR / "information.json"

if IS_WINDOWS:
    BACKEND  = BASE_DIR / "tool_manager_windows.py"
    FULL_GUI = BASE_DIR / "gui_fixed.py"
    OS_LABEL = "Windows Edition"
elif IS_LINUX:
    BACKEND  = BASE_DIR / "tool_manager_linux.py"
    FULL_GUI = BASE_DIR / "updater_gui.py"
    OS_LABEL = f"{distro_label()} Edition"
elif IS_MAC:
    BACKEND  = BASE_DIR / "tool_manager_macos.py"
    FULL_GUI = BASE_DIR / "updater_gui.py"
    OS_LABEL = f"{distro_label()} Edition"
else:
    BACKEND  = BASE_DIR / "tool_manager_linux.py"
    FULL_GUI = BASE_DIR / "updater_gui.py"
    OS_LABEL = "Linux Edition"

# macOS is selected above but tool_manager_macos.py does not exist yet: say
# so instead of running a missing script for every check and install.
if not BACKEND.exists():
    OS_LABEL = f"{distro_label()} (not supported yet)"

PYTHON    = sys.executable

# How to read the backend's status lines (see status_protocol.py).
STATUS_FORMAT = backend_format(IS_WINDOWS)

# Backend exit code for "not supported" (this system or this version), as in
# tool_manager_linux.py and tool_manager_windows.py
_EXIT_UNSUPPORTED = 3

ANALOG_TOOLS  = ["esim", "kicad", "ngspice"]
DIGITAL_TOOLS = ["esim", "kicad", "ngspice", "ghdl", "verilator", "llvm"]

TOOL_LABELS = {
    "esim":      "eSim",
    "kicad":     "KiCad",
    "ngspice":   "Ngspice",
    "ghdl":      "GHDL",
    "verilator": "Verilator",
    "llvm":      "LLVM",
}

TOOL_VERSIONS = {
    "esim":      "2.4",
    "kicad":     "latest",
    "ngspice":   "latest",
    "ghdl":      "latest",
    "verilator": "latest",
    "llvm":      "latest",
}

def is_admin():
    if not IS_WINDOWS:
        return True 
    try:
        return ctypes.windll.shell32.IsUserAnAdmin()
    except Exception:
        return False

def relaunch_as_admin():
    if not IS_WINDOWS:
        return True 
    script = str(Path(__file__).resolve())
    
    # Swap to pythonw.exe to suppress the black console window
    python_exe = PYTHON
    if python_exe.lower().endswith("python.exe"):
        pythonw_exe = python_exe[:-10] + "pythonw.exe"
        if os.path.exists(pythonw_exe):
            python_exe = pythonw_exe

    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", python_exe, f'"{script}"', None, 1
    )

CHECK_TIMEOUT = 15   # seconds per backend "check" run
CHECKING = "Checking..."


def load_installed_versions(should_stop=lambda: False):
    """Run `check` for every tool, one after another. Blocks: call it from
    StatusWorker, never on the GUI thread. should_stop() is polled between
    tools so a closing window does not wait for all of them."""
    versions = {k: "Not installed" for k in TOOL_LABELS}
    for tool in TOOL_LABELS:
        if should_stop():
            break
        try:
            result = subprocess.run(
                [PYTHON, str(BACKEND), "check", tool, "none"],
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="ignore",
                timeout=CHECK_TIMEOUT,
            )
            output = (result.stdout or "") + (result.stderr or "")
            versions[tool] = status_bar_text(last_status(output, STATUS_FORMAT))
        except Exception as e:
            print(f"Check failed for {tool}: {e}")

    return versions

def darken_color(hex_color, amount=0.15):
    h = hex_color.lstrip("#")
    r = max(0, int(int(h[0:2], 16) * (1 - amount)))
    g = max(0, int(int(h[2:4], 16) * (1 - amount)))
    b = max(0, int(int(h[4:6], 16) * (1 - amount)))
    return f"#{r:02x}{g:02x}{b:02x}"

class _PackageWorker(QThread):
    """Base worker that runs backend sub-commands sequentially."""
    progress = pyqtSignal(str)
    finished = pyqtSignal(bool)

    def __init__(self, tools: list, cmd: str):
        super().__init__()
        self.tools = tools   # list of (tool, version)
        self.cmd   = cmd     # "install", "update", or "uninstall"

    def run(self):
        success = True
        backend = str(BACKEND)
        for tool, version in self.tools:
            label = TOOL_LABELS.get(tool, tool)
            action = self.cmd.capitalize()
            self.progress.emit(f"{action}ing {label} {version}...".replace("Uninstalling", "Uninstalling"))
            try:
                proc = subprocess.Popen(
                    [PYTHON, backend, self.cmd, tool, version],
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="ignore",
                )
                for line in proc.stdout:
                    line = line.rstrip()
                    if line:
                        self.progress.emit(f"  {line}")
                        if "[ERROR]" in line or "_failed|" in line:
                            success = False
                proc.wait()
                if proc.returncode == _EXIT_UNSUPPORTED:
                    self.progress.emit(f"  [WARN] {label} {version} is not supported here "
                                       "(this system or this version) - skipped.")
                if proc.returncode != 0:
                    success = False
            except Exception as e:
                self.progress.emit(f"  [ERROR] {tool}: {e}")
                success = False
        self.finished.emit(success)


class StatusWorker(QThread):
    """Runs load_installed_versions() off the GUI thread.

    It used to run on the GUI thread at startup, on Refresh and after every
    install/uninstall, freezing the window for up to 6 x CHECK_TIMEOUT.
    The result is read from .versions once QThread.finished has fired, so the
    thread has fully returned before the window drops its reference to it.
    """

    def __init__(self):
        super().__init__()
        self.versions = None

    def run(self):
        try:
            self.versions = load_installed_versions(self.isInterruptionRequested)
        except Exception as e:      # never leave the status bar "Checking..."
            print(f"Status check failed: {e}")
            self.versions = None


class InstallWorker(_PackageWorker):
    def __init__(self, tools):
        super().__init__(tools, "install")


class UninstallWorker(_PackageWorker):
    def __init__(self, tools):
        super().__init__(tools, "uninstall")


# ==================== MAIN WINDOW ====================
class ToolManagerWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self.installed_versions = {k: CHECKING for k in TOOL_LABELS}
        self._install_worker    = None
        self._operation_token   = None
        self._status_frame      = None
        self._status_worker     = None
        self._status_pending    = False   # a Refresh arrived while checking
        self.initUI()
        self._refresh_status()

    def initUI(self):
        self.setWindowTitle("eSim Tool Manager")
        self.setGeometry(100, 100, 820, 720)
        self.setMinimumSize(880, 760)

        central = QWidget()
        self.setCentralWidget(central)
        self._main_layout = QVBoxLayout(central)
        self._main_layout.setSpacing(0)
        self._main_layout.setContentsMargins(0, 0, 0, 0)

        self._main_layout.addWidget(self._create_header())

        self._status_frame = self._create_status_panel()
        self._main_layout.addWidget(self._status_frame)

        tabs = QTabWidget()
        tabs.setStyleSheet("""
            QTabWidget::pane { border: none; background: white; }
            QTabBar::tab {
                background: #f5f5f5; color: #555;
                padding: 12px 24px; margin-right: 2px;
                border: none;
                border-top-left-radius: 4px;
                border-top-right-radius: 4px;
                font-size: 13px; font-weight: 500;
            }
            QTabBar::tab:selected { background: white; color: #4A90E2; }
            QTabBar::tab:hover    { background: #e8e8e8; }
        """)
        tabs.addTab(self._create_installation_tab(), "Quick Setup (Modes)")
        if ToolManagerGUI is not None:
            tabs.addTab(ToolManagerGUI(), "Individual Tools")
        else:
            tabs.addTab(self._create_tools_unavailable_tab(), "Individual Tools")
        tabs.addTab(self._create_uninstall_tab(),    "Bulk Uninstall")
        tabs.addTab(self._create_about_tab(),        "About")
        self._main_layout.addWidget(tabs)
        self._main_layout.addWidget(self._create_footer())

    def _create_header(self):
        frame = QFrame()
        frame.setFixedHeight(140)
        frame.setStyleSheet("""
            QFrame {
                background: qlineargradient(x1:0, y1:0, x2:1, y2:0,
                    stop:0 #5B9BD5, stop:1 #4A90E2);
            }
        """)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(30, 20, 30, 20)

        logo = QLabel("⚙️")
        logo.setStyleSheet("font-size: 48px; background: transparent;")
        layout.addWidget(logo)

        vbox = QVBoxLayout()
        vbox.setSpacing(5)
        t1 = QLabel("eSim Tool Manager")
        t1.setFont(QFont("Arial", 24, QFont.Weight.Bold))
        t1.setStyleSheet("color: white; background: transparent;")
        t2 = QLabel(OS_LABEL)
        t2.setFont(QFont("Arial", 11))
        t2.setStyleSheet("color: rgba(255,255,255,0.9); background: transparent;")
        vbox.addWidget(t1)
        vbox.addWidget(t2)
        vbox.addStretch()
        layout.addLayout(vbox)
        layout.addStretch()
        return frame

    def _create_status_panel(self):
        if not BACKEND.exists():
            return self._create_unsupported_panel()
        frame = QFrame()
        frame.setStyleSheet("""
            QFrame {
                background: #f8f9fa;
                border-bottom: 1px solid #e0e0e0;
            }
        """)
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(30, 12, 30, 12)

        lbl = QLabel("📦 Available Tools:")
        lbl.setFont(QFont("Arial", 10, QFont.Weight.Bold))
        lbl.setStyleSheet("color: #666; background: transparent;")
        layout.addWidget(lbl)

        for key, label in TOOL_LABELS.items():
            ver = self.installed_versions.get(key, "Not installed")
            if ver == CHECKING:
                text = (f"<span style='color:#999;'>●</span> {label} "
                        f"<span style='color:#999;'>…</span>")
            elif ver != "Not installed":
                text = (f"<span style='color:#28a745;'>●</span> {label} "
                        f"<span style='color:#666;'>{ver}</span>")
            else:
                text = (f"<span style='color:#dc3545;'>○</span> {label} "
                        f"<span style='color:#999;'>—</span>")
            l2 = QLabel(text)
            l2.setFont(QFont("Arial", 9))
            l2.setStyleSheet("color: #555; background: transparent; margin-left: 10px;")
            layout.addWidget(l2)

        layout.addStretch()

        rbtn = QPushButton("↻ Refresh")
        rbtn.setFont(QFont("Arial", 9))
        rbtn.setFixedHeight(26)
        rbtn.setCursor(Qt.CursorShape.PointingHandCursor)
        rbtn.setStyleSheet("""
            QPushButton {
                background: #e9ecef; border: 1px solid #ced4da;
                border-radius: 4px; padding: 2px 10px; color: #555;
            }
            QPushButton:hover { background: #dee2e6; }
        """)
        rbtn.clicked.connect(self._refresh_status)
        if self._status_worker is not None:
            rbtn.setText("Checking...")
            rbtn.setEnabled(False)
        self._refresh_button = rbtn
        layout.addWidget(rbtn)
        return frame

    def _create_unsupported_panel(self):
        frame = QFrame()
        frame.setStyleSheet("QFrame { background: #fff3cd; border-bottom: 1px solid #e0e0e0; }")
        layout = QHBoxLayout(frame)
        layout.setContentsMargins(30, 12, 30, 12)
        lbl = QLabel("⚠ " + backend_missing_message(distro_label()))
        lbl.setWordWrap(True)
        lbl.setStyleSheet("color: #856404; background: transparent;")
        layout.addWidget(lbl)
        self._refresh_button = None
        return frame

    def _create_installation_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(20)

        desc = QLabel(
            "Install eSim with the required simulation tools.\n"
            "Choose Analog for circuit design and SPICE simulation, "
            "or Digital to also include HDL simulators."
        )
        desc.setFont(QFont("Arial", 11))
        desc.setStyleSheet("color: #666;")
        desc.setWordWrap(True)
        layout.addWidget(desc)

        layout.addWidget(self._create_install_card(
            title       = "🔌  Analog Mode",
            description = ("Installs eSim, KiCad (latest), and Ngspice (latest) "
                           "for schematic and analog/mixed-signal simulation."),
            features    = ["✓ eSim EDA Platform",
                           "✓ KiCad",
                           "✓ Ngspice",
                           "✓ eSim Component Libraries"],
            disk_space  = "~1.5 GB",
            btn_text    = "Install Analog Mode",
            btn_color   = "#28a745",
            callback    = self._install_analog,
        ))

        layout.addWidget(self._create_install_card(
            title       = "💻  Digital Mode",
            description = ("Installs Analog Mode PLUS GHDL, Verilator, "
                           "and LLVM for VHDL and Verilog digital simulation."),
            features    = ["✓ Analog Mode",
                           "✓ GHDL",
                           "✓ Verilator",
                           "✓ LLVM "],
            disk_space  = "~3.0 GB",
            btn_text    = "Install Digital Mode",
            btn_color   = "#4A90E2",
            callback    = self._install_digital,
        ))

        self.progress_frame = QFrame()
        self.progress_frame.setVisible(False)
        self.progress_frame.setStyleSheet(
            "QFrame { background: #1e1e1e; border-radius: 6px; }"
        )
        pf_layout = QVBoxLayout(self.progress_frame)
        pf_layout.setContentsMargins(12, 10, 12, 10)
        pf_layout.setSpacing(6)

        pf_title = QLabel("Installation Progress")
        pf_title.setFont(QFont("Arial", 9, QFont.Weight.Bold))
        pf_title.setStyleSheet("color: #aaa; background: transparent;")
        pf_layout.addWidget(pf_title)

        self.progress_log = QLabel("")
        self.progress_log.setFont(QFont("Consolas", 9))
        self.progress_log.setStyleSheet(
            "color: #d4d4d4; background: transparent;"
        )
        self.progress_log.setWordWrap(True)
        self.progress_log.setAlignment(Qt.AlignmentFlag.AlignTop)
        self.progress_log.setMinimumHeight(60)
        pf_layout.addWidget(self.progress_log)

        self.progress_bar = QProgressBar()
        self.progress_bar.setRange(0, 0)
        self.progress_bar.setFixedHeight(6)
        self.progress_bar.setStyleSheet("""
            QProgressBar {
                background: #333; border-radius: 3px; border: none;
            }
            QProgressBar::chunk {
                background: #4A90E2; border-radius: 3px;
            }
        """)
        pf_layout.addWidget(self.progress_bar)
        layout.addWidget(self.progress_frame)
        layout.addStretch()
        return tab

    def _create_install_card(self, title, description, features,
                              disk_space, btn_text, btn_color, callback):
        card = QFrame()
        card.setStyleSheet("""
            QFrame {
                background: white;
                border: none;
                border-radius: 8px;
            }
        """)
        layout = QVBoxLayout(card)
        layout.setContentsMargins(25, 20, 25, 20)
        layout.setSpacing(10)

        t = QLabel(title)
        t.setFont(QFont("Arial", 13, QFont.Weight.Bold))
        t.setStyleSheet("color: #333; background: transparent;")
        layout.addWidget(t)

        d = QLabel(description)
        d.setFont(QFont("Arial", 10))
        d.setStyleSheet("color: #666; background: transparent;")
        d.setWordWrap(True)
        layout.addWidget(d)

        f = QLabel("    ".join(features))
        f.setFont(QFont("Arial", 9))
        f.setStyleSheet("color: #555; background: transparent;")
        f.setWordWrap(True)
        layout.addWidget(f)

        bottom = QHBoxLayout()
        dl = QLabel(f"💾 {disk_space}")
        dl.setFont(QFont("Arial", 9))
        dl.setStyleSheet("color: #999; background: transparent;")
        bottom.addWidget(dl)
        bottom.addStretch()

        btn = QPushButton(btn_text)
        btn.setFont(QFont("Arial", 11, QFont.Weight.Bold))
        btn.setCursor(Qt.CursorShape.PointingHandCursor)
        btn.setMinimumHeight(40)
        btn.setStyleSheet(f"""
            QPushButton {{
                background: {btn_color}; color: white;
                border: none; border-radius: 4px; padding: 10px 24px;
            }}
            QPushButton:hover     {{ background: {darken_color(btn_color)}; }}
            QPushButton:pressed   {{ background: {darken_color(btn_color, 0.3)}; }}
            QPushButton:disabled  {{ background: #aaa; color: #ddd; }}
        """)
        btn.clicked.connect(callback)
        bottom.addWidget(btn)
        layout.addLayout(bottom)
        return card


    def _create_tools_unavailable_tab(self):
        w = QWidget()
        layout = QVBoxLayout(w)
        msg = QLabel(
            "The Individual Tools tab could not be loaded:\n\n"
            f"{TOOLS_GUI_ERROR}\n\n"
            "Quick Setup and Bulk Uninstall still work."
        )
        msg.setWordWrap(True)
        msg.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse)
        msg.setStyleSheet("color: #c0392b; padding: 20px;")
        layout.addWidget(msg)
        layout.addStretch()
        return w

    def _create_uninstall_tab(self):
        tab = QWidget()
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(30, 30, 30, 30)
        layout.setSpacing(16)

        # Warning banner
        warn = QFrame()
        warn.setStyleSheet("""
            QFrame {
                background: #fff3cd;
                border-left: 4px solid #ffc107;
                border-radius: 4px;
            }
        """)
        wl = QVBoxLayout(warn)
        wl.setContentsMargins(16, 12, 16, 12)
        wt = QLabel("⚠️  Warning")
        wt.setFont(QFont("Arial", 12, QFont.Weight.Bold))
        wt.setStyleSheet("color: #856404; background: transparent;")
        wd = QLabel(
            "Uninstalling packages will remove them permanently. "
            "This action cannot be undone."
        )
        wd.setFont(QFont("Arial", 10))
        wd.setStyleSheet("color: #856404; background: transparent;")
        wd.setWordWrap(True)
        wl.addWidget(wt)
        wl.addWidget(wd)
        layout.addWidget(warn)

        desc = QLabel("Select what to uninstall:")
        desc.setFont(QFont("Arial", 11))
        desc.setStyleSheet("color: #666;")
        layout.addWidget(desc)

        def make_btn(text, color, callback):
            b = QPushButton(text)
            b.setFont(QFont("Arial", 10))
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFixedHeight(46)
            dark = darken_color(color, 0.1)
            b.setStyleSheet(f"""
                QPushButton {{
                    background: {color}; color: white;
                    border: none; border-radius: 6px;
                    text-align: left; padding-left: 16px;
                }}
                QPushButton:hover {{ background: {dark}; }}
            """)
            b.clicked.connect(callback)
            return b

        layout.addWidget(make_btn(
            "🗑️   Uninstall Digital Packages  (GHDL + Verilator + LLVM)",
            "#dc3545", self._uninstall_digital
        ))
        layout.addWidget(make_btn(
            "🗑️   Uninstall Analog Packages  (KiCad + Ngspice)",
            "#e67e22", self._uninstall_analog
        ))
        layout.addWidget(make_btn(
            "🗑️   Uninstall Everything  (eSim + All Packages)",
            "#6c757d", self._uninstall_all
        ))

        sep = QLabel("— or uninstall tools individually via the Individual Tools tab —")
        sep.setFont(QFont("Arial", 9))
        sep.setAlignment(Qt.AlignmentFlag.AlignCenter)
        sep.setStyleSheet("color: #aaa;")
        layout.addWidget(sep)
        layout.addStretch()
        return tab

    def _create_about_tab(self):
        """Create about tab optimized for Windows 10/11"""
        tab = QWidget()
        tab.setStyleSheet("background-color: #ffffff;")
        
        layout = QVBoxLayout(tab)
        layout.setContentsMargins(50, 40, 50, 40)
        layout.setSpacing(15)
        
        title = QLabel("About eSim Tool Manager")
        title.setFont(QFont("Segoe UI", 18, QFont.Weight.Bold))
        title.setStyleSheet("color: #0056b3; margin-bottom: 5px;")
        layout.addWidget(title)        

        info_text = """
        <div style='font-family: "Segoe UI", sans-serif; font-size: 10.5pt; color: #333; line-height: 1.5;'>
            <p><b>Key Features:</b><br>
            <span style='color: #555;'>• Install analog or digital simulation packages<br>
            • Update individual package versions<br>
            • Uninstall packages selectively and Integrated with eSim GUI</span></p>
            
            <p><b>Supported Packages:</b><br>
            <span style='color: #555;'>• KiCad: 6.0.11, 7.0.11, 8.0.9<br>
            • Ngspice: 35, 36, 37, 38, 39, 40, 41, 42, 43<br>
            • GHDL: 3.0.0, 4.0.0, 4.1.0, nightly and Verilator: 4.228, 5.020, 5.026, 5.030</span></p>
        </div>
        """
        
        info_label = QLabel(info_text)
        info_label.setWordWrap(True)
        info_label.setStyleSheet("""
            background-color: #fcfcfc; 
            padding: 25px; 
            border: 1px solid #e0e0e0; 
            border-radius: 4px;
        """)
        layout.addWidget(info_label)
        
        layout.addStretch()
        return tab

    def _create_footer(self):
        footer = QFrame()
        footer.setFixedHeight(40)
        footer.setStyleSheet("""
            QFrame {
                background: #f5f5f5;
                border-top: 1px solid #e0e0e0;
            }
        """)
        layout = QHBoxLayout(footer)
        layout.setContentsMargins(20, 0, 20, 0)
        lbl = QLabel(
            "eSim Tool Manager"
        )
        lbl.setFont(QFont("Arial", 9))
        lbl.setStyleSheet("color: #999; background: transparent;")
        layout.addWidget(lbl)
        layout.addStretch()
        return footer

    def _refresh_status(self):
        """Start a background status check; never blocks the GUI thread.

        A request made while a check is running is remembered and runs once
        that one ends (repeated Refresh clicks or an install finishing).
        """
        if not BACKEND.exists():
            return                  # nothing to check with
        if self._status_worker is not None:
            self._status_pending = True
            return
        self._status_pending = False
        worker = StatusWorker()
        worker.finished.connect(self._on_status_loaded)
        self._status_worker = worker
        self._refresh_button.setText("Checking...")
        self._refresh_button.setEnabled(False)
        worker.start()

    def _on_status_loaded(self):
        worker, self._status_worker = self._status_worker, None
        if worker is None:          # the window is closing
            return
        # "finished" is emitted just before the thread ends; wait() returns
        # at once and makes dropping the last reference safe.
        worker.wait()
        if worker.versions is not None:
            self.installed_versions = worker.versions
        elif CHECKING in self.installed_versions.values():
            self.installed_versions = {k: "Not installed" for k in TOOL_LABELS}
        self._rebuild_status_panel()
        if self._status_pending:
            self._refresh_status()

    def _rebuild_status_panel(self):
        new_panel = self._create_status_panel()
        self._main_layout.replaceWidget(self._status_frame, new_panel)
        self._status_frame.deleteLater()
        self._status_frame = new_panel

    def _install_analog(self):
        reply = QMessageBox.question(
            self, "Confirm Analog Mode Installation",
            "Install Analog Mode?\n\n"
            "This will install:\n"
            "  • eSim\n  • KiCad (latest)\n  • Ngspice (latest)\n\n"
            "Estimated size: ~1.5 GB\n"
            "This may take 20–40 minutes.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_install(
                [(t, TOOL_VERSIONS[t]) for t in ANALOG_TOOLS],
                "Analog Mode"
            )

    def _install_digital(self):
        reply = QMessageBox.question(
            self, "Confirm Digital Mode Installation",
            "Install Digital Mode?\n\n"
            "This will install:\n"
            "  • eSim\n  • KiCad (latest)\n  • Ngspice (latest)\n"
            "  • GHDL (latest)\n  • Verilator (latest)\n  • LLVM (latest)\n\n"
            "Estimated size: ~3.0 GB\n"
            "This may take 40–80 minutes.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_install(
                [(t, TOOL_VERSIONS[t]) for t in DIGITAL_TOOLS],
                "Digital Mode"
            )

    def _start_operation(self, description):
        """Take the shared guard, or tell the user what is still running.

        Without it a second Quick Setup click replaced the running worker,
        and Qt aborts the whole process when a running QThread is destroyed.
        """
        if not BACKEND.exists():
            QMessageBox.information(self, "Not supported",
                                    backend_missing_message(distro_label()))
            return False
        token = GUARD.acquire(description)
        if token is None:
            QMessageBox.information(self, "Operation in progress", GUARD.busy_message())
            return False
        self._operation_token = token
        # The previous worker has emitted "finished" by now; let its thread
        # return completely before its last reference is dropped.
        if self._install_worker is not None:
            self._install_worker.wait()
        return True

    def _end_operation(self):
        GUARD.release(self._operation_token)
        self._operation_token = None

    def closeEvent(self, event):
        if GUARD.busy:
            QMessageBox.warning(self, "Operation in progress", GUARD.close_message())
            event.ignore()
            return
        # Only read-only checks can still be running. Qt aborts the process
        # if a running QThread is destroyed, so let them end first: the status
        # worker stops after its current tool, table checks are short.
        worker, self._status_worker = self._status_worker, None
        if worker is not None:
            worker.requestInterruption()
            worker.wait()
        for tools_gui in self.findChildren(QWidget):
            for w in getattr(tools_gui, "workers", []):
                w.wait()
        event.accept()

    def _run_install(self, tools, mode_name):
        if not self._start_operation(f"{mode_name} installation"):
            return
        self.progress_frame.setVisible(True)
        self.progress_log.setText(f"Starting {mode_name} installation...")
        self.progress_bar.setRange(0, 0)
        self._install_worker = InstallWorker(tools)
        self._install_worker.progress.connect(self._on_progress)
        self._install_worker.finished.connect(
            lambda ok: self._on_install_done(ok, mode_name)
        )
        self._install_worker.start()

    def _on_progress(self, line):
        lines = self.progress_log.text().split("\n")[-7:] + [line]
        self.progress_log.setText("\n".join(lines))

    def _on_install_done(self, success, mode_name):
        self._end_operation()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self._refresh_status()
        if success:
            self.progress_log.setText(f"✓ {mode_name} installation complete!")
            QMessageBox.information(
                self, "Installation Complete",
                f"{mode_name} installed successfully!\n\n"
                "All tools are ready to use.\n"
                "Click Refresh in the status bar to update version display."
            )
        else:
            self.progress_log.setText(
                f"⚠ {mode_name} finished with some issues.\n"
                "Open Full Tool Manager to check individual tools."
            )
            QMessageBox.warning(
                self, "Installation Finished with Warnings",
                f"{mode_name} completed but some tools may not have\n"
                "installed correctly.\n\n"
                "Open the Full Tool Manager to check and fix individual tools."
            )



    def _uninstall_digital(self):
        reply = QMessageBox.warning(
            self, "Confirm Uninstall",
            "Uninstall digital packages?\n\n"
            "Removes: GHDL • Verilator • LLVM\n\n"
            "This cannot be undone!",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_uninstall(
                [("ghdl","none"), ("verilator","none"), ("llvm","none")],
                "Digital packages"
            )

    def _uninstall_analog(self):
        reply = QMessageBox.warning(
            self, "Confirm Uninstall",
            "Uninstall analog packages?\n\n"
            "Removes: KiCad • Ngspice\n\n"
            "This cannot be undone!",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_uninstall(
                [("kicad","none"), ("ngspice","none")],
                "Analog packages"
            )

    def _uninstall_all(self):
        reply = QMessageBox.warning(
            self, "Confirm Complete Uninstall",
            "Uninstall EVERYTHING?\n\n"
            "Removes: eSim • KiCad • Ngspice\n"
            "         GHDL • Verilator • LLVM\n\n"
            "This cannot be undone!",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
        )
        if reply == QMessageBox.StandardButton.Yes:
            self._run_uninstall(
                [(t, "none") for t in DIGITAL_TOOLS],
                "All packages"
            )

    def _run_uninstall(self, tools, label):
        """Run uninstall sequentially in a worker thread."""
        if not self._start_operation(f"Uninstall of {label}"):
            return
        self.progress_frame.setVisible(True)
        self.progress_log.setText(f"Starting uninstall of {label}...")
        self.progress_bar.setRange(0, 0)
        self._install_worker = UninstallWorker(tools)
        self._install_worker.progress.connect(self._on_progress)
        self._install_worker.finished.connect(
            lambda ok: self._on_uninstall_done(ok, label)
        )
        self._install_worker.start()

    def _on_uninstall_done(self, success, label):
        self._end_operation()
        self.progress_bar.setRange(0, 1)
        self.progress_bar.setValue(1)
        self._refresh_status()
        if success:
            self.progress_log.setText(f"{label} uninstalled.")
            QMessageBox.information(
                self, "Uninstall Complete",
                f"{label} removed successfully.\n\n"
                "Click Refresh to update the status display."
            )
        else:
            self.progress_log.setText(
                f"{label} some packages may not have been removed.\n"
                "Check the log above for details."
            )
            QMessageBox.warning(
                self, "Uninstall Finished with Warnings",
                f"{label} completed but some tools may not have\n"
                "been removed correctly.\n\n"
                "Check the progress log for details."
            )

def _ensure_x11_platform():
    if not IS_LINUX:
        return
    if os.environ.get("QT_QPA_PLATFORM"): 
        return
    has_x11     = bool(os.environ.get("DISPLAY"))
    has_wayland = bool(os.environ.get("WAYLAND_DISPLAY"))
    if has_x11:
        if has_wayland:
            print(
                "[INFO] Both DISPLAY and WAYLAND_DISPLAY are set "
                "forcing QT_QPA_PLATFORM=xcb to avoid the Wayland "
                "compositor crash",
                flush=True,
            )
        else:
            print(
                "[INFO] DISPLAY is set forcing QT_QPA_PLATFORM=xcb.",
                flush=True,
            )
        os.environ["QT_QPA_PLATFORM"] = "xcb"
    elif has_wayland:
        print(
            "[WARN] Only WAYLAND_DISPLAY is set"
            "letting Qt use its default Wayland platform plugin.",
            flush=True,
        )


def main():
    if IS_WINDOWS and not is_admin():
        # Note: We deliberately skip a manual PyQt consent dialog here because
        # Windows will natively prompt the user with a UAC shield anyway.
        relaunch_as_admin()
        sys.exit(0)

    _ensure_x11_platform()
    app = QApplication(sys.argv)
    app.setFont(QFont("Arial", 10))
    app.setStyle("Fusion")

    win = ToolManagerWindow()
    win.show()

    screen = app.primaryScreen().geometry()
    win.move(
        (screen.width()  - win.width())  // 2,
        (screen.height() - win.height()) // 3
    )
    sys.exit(app.exec())


if __name__ == "__main__":
    main()