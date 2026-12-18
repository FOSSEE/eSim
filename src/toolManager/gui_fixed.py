#!/usr/bin/env python3
import os
import sys
import ctypes
import subprocess
from pathlib import Path
from platform_utils import IS_WINDOWS, IS_LINUX, IS_MAC, distro_label
from status_protocol import (
    FAILURE_STATES, backend_format, backend_missing_message,
    installed_column_text, last_status
)
from operation_guard import GUARD
from PyQt6.QtWidgets import (
    QApplication, QMainWindow, QWidget, QVBoxLayout, QHBoxLayout,
    QTableWidget, QTableWidgetItem, QHeaderView, QProgressBar,
    QCheckBox, QComboBox,
    QPushButton, QLabel, QMessageBox, QTextEdit, QInputDialog, QLineEdit,
    QAbstractItemView
)
from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QFont
import logging
import threading


PYTHON = sys.executable

BASE_DIR = Path(__file__).resolve().parent

if IS_WINDOWS:
    BACKEND  = BASE_DIR / "tool_manager_windows.py"
elif IS_LINUX:
    BACKEND  = BASE_DIR / "tool_manager_linux.py"
elif IS_MAC:
    BACKEND  = BASE_DIR / "tool_manager_macos.py"
else:
    BACKEND  = BASE_DIR / "tool_manager_linux.py"

# How to read the backend's status lines (see status_protocol.py).
STATUS_FORMAT = backend_format(IS_WINDOWS)


TOOLS = {
    "esim": {
        "versions": ["latest", "2.4", "2.3", "2.2"],
        "desc": "eSim EDA platform by FOSSEE, IIT Bombay"
    },
    "kicad": {
        "versions": ["latest", "6", "7", "8", "9"],
        "desc": "PCB design and schematic capture tool"
    },
    "ngspice": {
        "versions": ["latest", "35", "36", "37", "38", "39", "40", "41", "42"],
        "desc": "SPICE-based analog circuit simulator"
    },
    "llvm": {
        "versions": ["latest", "13", "14", "15", "16", "17", "18", "19"],
        "desc": "Compiler infrastructure used by simulators"
    },
    "ghdl": {
        "versions": ["latest", "4.0.0", "4.1.0", "5.0.0", "5.1.1"],
        "desc": "VHDL simulator used in digital design"
    },
    "verilator": {
        "versions": ["latest", "5.006", "5.018", "5.026", "5.032"] if IS_WINDOWS else ["latest"],
        "desc": "Fast Verilog/SystemVerilog simulator"
    },
}

def is_admin():
    if IS_WINDOWS:
        try:
            return ctypes.windll.shell32.IsUserAnAdmin()
        except Exception:
            return False
    return True

def relaunch_as_admin():
    script = os.path.abspath(sys.argv[0])
    ctypes.windll.shell32.ShellExecuteW(
        None, "runas", PYTHON, f'"{script}"', None, 1
    )

def setup_logging():
    logging.basicConfig(
        level=logging.DEBUG,
        format="%(asctime)s - %(levelname)s - %(message)s",
        filename="tool_manager_debug.log",
        filemode="a"
    )
    console = logging.StreamHandler()
    console.setLevel(logging.WARNING)
    logging.getLogger("").addHandler(console)

# Seconds a read-only "check" may take before it is stopped, as in main.py.
# Installs and updates are not limited: they can legitimately take long.
CHECK_TIMEOUT = 15


class CommandWorker(QThread):
    finished = pyqtSignal(str, str)
    progress = pyqtSignal(str, str)

    def __init__(self, tool, args, password=None, timeout=None):
        super().__init__()
        self.tool     = tool
        self.args     = args
        self.password = password
        self.timeout  = timeout     # None: no limit

    def _start_timer(self, process):
        """Kill *process* after self.timeout seconds; returns (timer, fired)."""
        fired = threading.Event()
        if not self.timeout:
            return None, fired

        def _kill():
            fired.set()
            try:
                process.kill()
            except OSError:
                pass
        timer = threading.Timer(self.timeout, _kill)
        timer.daemon = True
        timer.start()
        return timer, fired

    def run(self):
        output_lines = []
        timer, fired = None, threading.Event()
        try:
            if self.password and IS_LINUX:
                process = subprocess.Popen(
                    self.args,
                    stdin=subprocess.PIPE,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="ignore"
                )
                timer, fired = self._start_timer(process)
                process.stdin.write(self.password + "\n")
                process.stdin.flush()
                process.stdin.close()
                for line in process.stdout:
                    line = line.rstrip()
                    if line:
                        output_lines.append(line)
                        self.progress.emit(self.tool, line)
                process.wait()
            else:
                process = subprocess.Popen(
                    self.args,
                    stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT,
                    text=True,
                    encoding="utf-8",
                    errors="ignore"
                )
                timer, fired = self._start_timer(process)
                for line in process.stdout:
                    line = line.rstrip()
                    if line:
                        output_lines.append(line)
                        self.progress.emit(self.tool, line)
                process.wait()

            output = "\n".join(output_lines)
            if fired.is_set():
                # A hung check used to keep this thread (and closing the
                # window, which waits for it) blocked forever.
                output += f"\nerror|none|timed out after {self.timeout}s"
        except subprocess.TimeoutExpired:
            output = "error|none|Operation timed out"
        except Exception as e:
            output = f"error|none|{str(e)}"
        finally:
            if timer is not None:
                timer.cancel()

        self.finished.emit(self.tool, output)

class UninstallWindow(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Uninstall Tools")
        self.setFixedSize(520, 480)
        self.workers  = []
        self._queue   = []      # tools still to uninstall, one at a time
        self._token   = None    # shared operation guard, held while running
        self._build_ui()

    def _build_ui(self):
        font_normal = QFont("Segoe UI", 11)
        font_small  = QFont("Segoe UI", 9)
        font_bold   = QFont("Segoe UI", 11, QFont.Weight.Bold)

        layout = QVBoxLayout(self)
        layout.setSpacing(8)
        layout.setContentsMargins(16, 14, 16, 14)

        title = QLabel("Uninstall Tools")
        title.setFont(QFont("Segoe UI", 14, QFont.Weight.Bold))
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        warn = QLabel("⚠  Selected tools will be permanently removed.")
        warn.setFont(font_small)
        warn.setAlignment(Qt.AlignmentFlag.AlignCenter)
        warn.setStyleSheet("color:#e67e22;")
        layout.addWidget(warn)

        self.tool_rows = {}
        for tool in TOOLS:
            row_layout = QHBoxLayout()
            chk = QCheckBox(tool)
            chk.setFont(font_normal)
            chk.setFixedWidth(160)
            status_lbl = QLabel("—")
            status_lbl.setFont(font_small)
            status_lbl.setStyleSheet("color:gray;")
            row_layout.addWidget(chk)
            row_layout.addWidget(status_lbl)
            layout.addLayout(row_layout)
            self.tool_rows[tool] = {"checkbox": chk, "status": status_lbl}

        btn_row = QHBoxLayout()
        self.btn_toggle = QPushButton("Select All")
        self.btn_toggle.setFont(font_normal)
        self.btn_toggle.clicked.connect(self._toggle_all)

        self.btn_uninstall = QPushButton("Uninstall Selected")
        self.btn_uninstall.setFont(font_bold)
        self.btn_uninstall.setFixedHeight(38)
        self.btn_uninstall.setStyleSheet(
            "QPushButton{background:#e74c3c;color:white;border-radius:5px;padding:6px;}"
            "QPushButton:hover{background:#c0392b;}"
            "QPushButton:disabled{background:#aaa;color:#666;}"
        )
        self.btn_uninstall.clicked.connect(self._uninstall_selected)
        btn_row.addWidget(self.btn_toggle)
        btn_row.addWidget(self.btn_uninstall)
        layout.addLayout(btn_row)

        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(QFont("Consolas", 9))
        self.console.setFixedHeight(110)
        self.console.setStyleSheet("background:#1e1e1e;color:#d4d4d4;")
        layout.addWidget(self.console)

    def log(self, msg):
        self.console.append(msg)

    def _toggle_all(self):
        all_checked = all(r["checkbox"].isChecked() for r in self.tool_rows.values())
        for r in self.tool_rows.values():
            r["checkbox"].setChecked(not all_checked)
        self.btn_toggle.setText("Deselect All" if not all_checked else "Select All")

    def _uninstall_selected(self):
        selected = [t for t, r in self.tool_rows.items() if r["checkbox"].isChecked()]
        if not selected:
            QMessageBox.warning(self, "No Selection", "Please select tools to uninstall.")
            return

        reply = QMessageBox.question(
            self, "Confirm Uninstall",
            "Permanently uninstall:\n\n  " + "\n  ".join(selected) + "\n\nThis cannot be undone.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No, QMessageBox.StandardButton.No
        )
        if reply != QMessageBox.StandardButton.Yes:
            return
        if not BACKEND.exists():
            QMessageBox.information(self, "Not supported",
                                    backend_missing_message(distro_label()))
            return

        token = GUARD.acquire("Uninstall of " + ", ".join(selected))
        if token is None:
            QMessageBox.information(self, "Operation in progress", GUARD.busy_message())
            return
        self._token = token

        self.btn_uninstall.setEnabled(False)
        self.btn_toggle.setEnabled(False)
        # One at a time: uninstallers and package managers running in
        # parallel conflict with each other.
        self._queue = list(selected)
        for tool in selected:
            self.tool_rows[tool]["status"].setText("Queued")
            self.tool_rows[tool]["status"].setStyleSheet("color:gray;")
        self._start_next()

    def _start_next(self):
        if not self._queue:
            GUARD.release(self._token)
            self._token = None
            self.btn_uninstall.setEnabled(True)
            self.btn_toggle.setEnabled(True)
            self.log("\n> All uninstall operations complete.")
            return
        tool = self._queue.pop(0)
        self.tool_rows[tool]["status"].setText("Uninstalling...")
        self.tool_rows[tool]["status"].setStyleSheet("color:#3498db;font-weight:bold;")
        self.log(f"> Uninstalling {tool}...")
        worker = CommandWorker(tool, [PYTHON, BACKEND, "uninstall", tool, "none"])
        worker.finished.connect(self._on_done)
        worker.progress.connect(lambda t, line: self.log(f"  {line}"))
        self.workers.append(worker)
        worker.start()

    def _on_done(self, tool, output):
        r = self.tool_rows.get(tool)
        if not r:
            return

        known = {"not_installed", "uninstall_failed", "not_supported"}
        state = None
        for line in reversed(output.strip().split("\n")):
            line = line.strip()
            if "SyntaxWarning" in line or (line.startswith("C:") and ".py:" in line):
                continue
            if "|" in line and line.count("|") == 2:
                parts = line.split("|")
                if parts[0].strip() in known:
                    state = parts[0].strip()
                    break
        if state is None:
            state = "not_installed" if ("[OK]" in output and "uninstalled" in output) else "uninstall_failed"

        if state == "not_installed":
            r["status"].setText("✓ Uninstalled")
            r["status"].setStyleSheet("color:#27ae60;font-weight:bold;")
            self.log(f"[OK] {tool} removed")
        elif state == "not_supported":
            r["status"].setText("— Not supported")
            r["status"].setStyleSheet("color:gray;")
        else:
            r["status"].setText("✗ Failed")
            r["status"].setStyleSheet("color:#e74c3c;font-weight:bold;")
            self.log(f"[FAIL] {tool} uninstall failed")

        self._start_next()

    def closeEvent(self, event):
        if self._token is not None:
            QMessageBox.warning(self, "Operation in progress", GUARD.close_message())
            event.ignore()
            return
        for w in self.workers:
            w.quit()
            w.wait(1000)
        event.accept()

class ToolManagerGUI(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle("eSim Tool & Package Manager")
        self.setFixedSize(1150, 600)
        self.workers       = []
        self.sudo_password = None
        self.active_tools  = set()
        self._sequence       = []    # install/update steps still to run
        self._sequence_tool  = None  # tool whose step is running now
        self._sequence_token = None  # shared operation guard, held meanwhile
        self.build_ui()
        self.check_all()

    def build_ui(self):
        font_header = QFont("Segoe UI", 11, QFont.Weight.Bold)
        font_normal = QFont("Segoe UI", 11)

        layout = QVBoxLayout(self)

        title = QLabel("Tool Manager for eSim")
        title.setFont(QFont("Segoe UI", 15, QFont.Weight.Bold))
        title.setAlignment(Qt.AlignmentFlag.AlignCenter)
        layout.addWidget(title)

        self.table = QTableWidget(len(TOOLS), 5)
        self.table.setHorizontalHeaderLabels(
            ["Tool", "Version", "Description", "Installed Version", "Status"]
        )
        self.table.verticalHeader().setVisible(False)
        self.table.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.table.setColumnWidth(0, 150)
        self.table.setColumnWidth(1, 150)
        self.table.setColumnWidth(2, 400)
        self.table.setColumnWidth(3, 180)
        self.table.setColumnWidth(4, 200)

        for c in range(5):
            self.table.horizontalHeaderItem(c).setFont(font_header)

        self.rows = {}
        for row, tool in enumerate(TOOLS):
            chk = QCheckBox(tool)
            chk.setFont(font_normal)
            self.table.setCellWidget(row, 0, chk)

            combo = QComboBox()
            combo.addItems(TOOLS[tool]["versions"])
            combo.setEnabled(False)
            self.table.setCellWidget(row, 1, combo)

            desc = QLabel(TOOLS[tool]["desc"])
            desc.setWordWrap(True)
            self.table.setCellWidget(row, 2, desc)

            installed = QLabel("Checking...")
            installed.setStyleSheet("color:gray;font-style:italic;")
            self.table.setCellWidget(row, 3, installed)

            status = QLabel("Checking...")
            status.setStyleSheet("color:orange;")
            self.table.setCellWidget(row, 4, status)

            chk.stateChanged.connect(lambda s, c=combo: c.setEnabled(s == Qt.CheckState.Checked.value))
            self.rows[tool] = {
                "checkbox": chk, "combo": combo,
                "installed": installed, "status": status
            }

        layout.addWidget(self.table)

        btn_layout = QHBoxLayout()
        btn_check     = QPushButton("Check Selected")
        btn_install   = QPushButton("Install Selected")
        btn_update    = QPushButton("Update Selected")
        btn_refresh   = QPushButton("Refresh All")
        btn_uninstall = QPushButton("Uninstall...")
        btn_uninstall.setStyleSheet(
            "QPushButton{color:#e74c3c;border:1px solid #e74c3c;border-radius:4px;}"
            "QPushButton:hover{background:#fdecea;}"
        )

        for b in (btn_check, btn_install, btn_update, btn_refresh, btn_uninstall):
            b.setFont(font_normal)
            b.setFixedHeight(36)
            btn_layout.addWidget(b)

        btn_check.clicked.connect(self.check_selected)
        btn_install.clicked.connect(self.install_selected)
        btn_update.clicked.connect(self.update_selected)
        btn_refresh.clicked.connect(self.refresh_all)
        btn_uninstall.clicked.connect(self.open_uninstall_window)

        self.btn_check   = btn_check
        self.btn_install = btn_install
        self.btn_update  = btn_update

        layout.addLayout(btn_layout)

        self.console = QTextEdit()
        self.console.setReadOnly(True)
        self.console.setFont(QFont("Consolas", 10))
        self.console.setFixedHeight(140)
        layout.addWidget(self.console)

    def log(self, msg):
        self.console.append(msg)

    def refresh_all(self):
        self.log("> Refreshing all tool statuses...")
        for tool in self.rows:
            self.rows[tool]["status"].setText("Refreshing...")
            self.rows[tool]["status"].setStyleSheet("color:blue")
            self.rows[tool]["installed"].setText("Checking...")
        QApplication.processEvents()
        self.check_all()

    def get_sudo_password(self):
        if IS_LINUX and self.sudo_password is None:
            password, ok = QInputDialog.getText(
                self, "Authentication Required",
                "Enter your sudo password:", QLineEdit.EchoMode.Password
            )
            if ok and password:
                self.sudo_password = password
                return True
            return False
        return True

    def run_cmd(self, tool, cmd, needs_sudo=False, timeout=None):
        password = None
        if needs_sudo and IS_LINUX:
            password = self.sudo_password

        if not BACKEND.exists():
            return False
        if tool in self.active_tools:
            self.log(f"[BUSY] {tool} is already running - please wait")
            return False

        self.active_tools.add(tool)
        self._set_action_buttons(False)

        worker = CommandWorker(tool, cmd, password, timeout)
        worker.finished.connect(self.update_row)
        worker.finished.connect(lambda t, o, _tool=tool: self._on_worker_done(_tool))
        worker.progress.connect(lambda t, line: self.log(f"  {line}"))
        self.workers.append(worker)
        worker.start()
        return True

    def _on_worker_done(self, tool):
        self.active_tools.discard(tool)
        if self._sequence_token is not None and tool == self._sequence_tool:
            self._start_next_step()
        if not self.active_tools and self._sequence_token is None:
            self._set_action_buttons(True)

    def _run_sequence(self, action, steps):
        """Run install/update steps one after another under the shared guard.

        steps: list of (tool, cmd, log message). Installing several tools in
        parallel made their installers and package managers conflict, and
        nothing stopped the main window starting another install meanwhile.
        """
        if not BACKEND.exists():
            QMessageBox.information(self, "Not supported",
                                    backend_missing_message(distro_label()))
            return
        token = GUARD.acquire(f"{action} of " + ", ".join(t for t, _, _ in steps))
        if token is None:
            QMessageBox.information(self, "Operation in progress", GUARD.busy_message())
            return
        self._sequence_token = token
        self._sequence = list(steps)
        self._set_action_buttons(False)
        for tool, _, _ in steps:
            self.rows[tool]["status"].setText("Queued")
            self.rows[tool]["status"].setStyleSheet("color:gray")
        self._start_next_step()

    def _start_next_step(self):
        while self._sequence:
            tool, cmd, message = self._sequence.pop(0)
            self.log(message)
            self.rows[tool]["status"].setText("Installing..." if cmd[2] == "install" else "Updating...")
            self.rows[tool]["status"].setStyleSheet("color:blue")
            if self.run_cmd(tool, cmd, needs_sudo=True):
                self._sequence_tool = tool
                return
        self._sequence_tool = None
        GUARD.release(self._sequence_token)
        self._sequence_token = None
        if not self.active_tools:
            self._set_action_buttons(True)

    def _set_action_buttons(self, enabled):
        for attr in ["btn_install", "btn_update", "btn_check"]:
            btn = getattr(self, attr, None)
            if btn:
                btn.setEnabled(enabled)
                btn.setStyleSheet("" if enabled else "background-color:#aaa;color:#666;")

    def update_row(self, tool, output):
        if tool not in self.rows:
            return
        r             = self.rows[tool]
        installed_lbl = r["installed"]
        status_lbl    = r["status"]

        QApplication.processEvents()

        status = last_status(output, STATUS_FORMAT)

        if status is None:
            self.log(f"{tool}: No status received. Output: {output[:200]}")
            installed_lbl.setText("Error")
            installed_lbl.setStyleSheet("color:red")
            status_lbl.setText("No Status")
            status_lbl.setStyleSheet("color:red")
            return

        try:
            state = status.state
            installed_lbl.setText(installed_column_text(status))
            if state in FAILURE_STATES or state in ("error", "not_supported"):
                if status.detail and status.detail != "none":
                    self.log(f"{tool}: {state} ({status.detail})")

            if state == "installed":
                installed_lbl.setStyleSheet("color:green;font-weight:bold")
                status_lbl.setText("✓ Installed")
                status_lbl.setStyleSheet("color:green;font-weight:bold")
            elif state == "not_installed":
                installed_lbl.setStyleSheet("color:red")
                status_lbl.setText("✗ Not Installed")
                status_lbl.setStyleSheet("color:red")
            elif state == "wrong_version":
                installed_lbl.setStyleSheet("color:orange;font-weight:bold")
                status_lbl.setText("⚠ Wrong Version")
                status_lbl.setStyleSheet("color:orange;font-weight:bold")
            elif state in ("install_failed", "update_failed", "uninstall_failed"):
                installed_lbl.setStyleSheet("color:red")
                status_lbl.setText("✗ Failed")
                status_lbl.setStyleSheet("color:red;font-weight:bold")
            elif state == "error":
                installed_lbl.setStyleSheet("color:red")
                status_lbl.setText("✗ Error")
                status_lbl.setStyleSheet("color:red;font-weight:bold")
            else:
                status_lbl.setText(state.replace("_", " ").title())
                status_lbl.setStyleSheet("color:blue")

            self.table.repaint()
            QApplication.processEvents()

        except (ValueError, IndexError) as e:
            self.log(f"{tool}: Parse error: {e}, Status: {status}")
            installed_lbl.setText("Parse Error")
            installed_lbl.setStyleSheet("color:red")
            status_lbl.setText("Parse Error")
            status_lbl.setStyleSheet("color:red")

    def check_all(self):
        if not BACKEND.exists():
            self.log("[NOT SUPPORTED] " + backend_missing_message(distro_label()))
            for r in self.rows.values():
                r["status"].setText("Not supported")
                r["status"].setStyleSheet("color:gray")
                r["installed"].setText("—")
            self._set_action_buttons(False)
            return
        for tool in self.rows:
            self.run_cmd(tool, [PYTHON, BACKEND, "check", tool, "none"],
                         timeout=CHECK_TIMEOUT)

    def check_selected(self):
        for tool, r in self.rows.items():
            if r["checkbox"].isChecked():
                version = r["combo"].currentText()
                self.log(f"> Checking {tool} (target: {version})")
                self.run_cmd(tool, [PYTHON, BACKEND, "check", tool, version],
                             timeout=CHECK_TIMEOUT)

    def install_selected(self):
        selected = [t for t, r in self.rows.items() if r["checkbox"].isChecked()]
        if not selected:
            QMessageBox.warning(self, "No Selection", "Please select tools to install.")
            return
        if IS_LINUX and not self.get_sudo_password():
            QMessageBox.warning(self, "Auth Failed", "Sudo password required.")
            return
        steps = []
        for tool in selected:
            version = self.rows[tool]["combo"].currentText()
            steps.append((tool, [PYTHON, BACKEND, "install", tool, version],
                          f"> Installing {tool} version {version}..."))
        self._run_sequence("Installation", steps)

    def update_selected(self):
        selected = [t for t, r in self.rows.items() if r["checkbox"].isChecked()]
        if not selected:
            QMessageBox.warning(self, "No Selection", "Please select tools to update.")
            return
        if IS_LINUX and not self.get_sudo_password():
            QMessageBox.warning(self, "Auth Failed", "Sudo password required.")
            return
        steps = []
        for tool in selected:
            version = self.rows[tool]["combo"].currentText()
            steps.append((tool, [PYTHON, BACKEND, "update", tool, version],
                          f"> Updating {tool} to version {version}..."))
        self._run_sequence("Update", steps)

    def open_uninstall_window(self):
        self._uninstall_win = UninstallWindow()
        self._uninstall_win.show()

    def closeEvent(self, event):
        if GUARD.busy:
            QMessageBox.warning(self, "Operation in progress", GUARD.close_message())
            event.ignore()
            return
        for worker in self.workers:
            worker.quit()
            worker.wait(1000)
        event.accept()


if __name__ == "__main__":

    if IS_WINDOWS and not is_admin():
        app = QApplication(sys.argv)
        msg = QMessageBox()
        msg.setWindowTitle("Administrator Required")
        msg.setIcon(QMessageBox.Icon.Warning)
        msg.setText(
            "Tool Manager needs Administrator privileges to install/update tools.\n\n"
            "Click OK to relaunch as Administrator."
        )
        msg.setStandardButtons(QMessageBox.StandardButton.Ok | QMessageBox.StandardButton.Cancel)
        if msg.exec() == QMessageBox.StandardButton.Ok:
            relaunch_as_admin()
        sys.exit(0)

    app = QApplication(sys.argv)
    setup_logging()
    gui = ToolManagerGUI()
    gui.show()
    sys.exit(app.exec())
