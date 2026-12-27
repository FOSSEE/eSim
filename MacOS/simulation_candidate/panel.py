"""Separate circuit dock for the next candidate, not installed into build 5.

Native buttons stay disabled. A Qt-only table/plot avoids claiming that local
Python 3.12 NumPy/Matplotlib packages qualify in the Python 3.11 frozen runtime.
"""
from PyQt6 import QtCore, QtGui, QtWidgets
from .basic import CircuitSession


class TracePlot(QtWidgets.QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.trace = None
        self.setMinimumSize(320, 180)
        self.setObjectName('basicCircuitPlot')

    def set_trace(self, trace):
        self.trace = trace
        self.update()

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), self.palette().base())
        painter.setPen(self.palette().text().color())
        if self.trace is None:
            painter.drawText(self.rect(), QtCore.Qt.AlignmentFlag.AlignCenter,
                             'No simulation result loaded')
            return
        trace = self.trace
        box = QtCore.QRectF(self.rect()).adjusted(55, 35, -15, -30)
        painter.drawRect(box)
        painter.drawText(10, 20, trace.names[0] + ' → ' + ', '.join(trace.names[1:]))
        xs = [row[0] for row in trace.rows]
        ys = [value for row in trace.rows for value in row[1:]]
        lo, hi = min(ys), max(ys)
        if lo == hi:
            lo -= 1; hi += 1
        colors = ['#2070c0', '#c04020', '#308040', '#8030a0']
        painter.save(); painter.setClipRect(box)
        for column in range(1, len(trace.names)):
            painter.setPen(QtGui.QPen(QtGui.QColor(colors[(column - 1) % len(colors)]), 2))
            points = QtGui.QPolygonF([
                QtCore.QPointF(box.left() + (row[0] - xs[0]) / (xs[-1] - xs[0]) * box.width(),
                              box.bottom() - (row[column] - lo) / (hi - lo) * box.height())
                for row in trace.rows])
            painter.drawPolyline(points)
        painter.restore()
        painter.setPen(self.palette().text().color())
        painter.drawText(4, int(box.top()) + 10, f'{hi:.3g}')
        painter.drawText(4, int(box.bottom()), f'{lo:.3g}')
        painter.drawText(int(box.left()), self.height() - 8, f'{xs[0]:.3g}')
        painter.drawText(int(box.right()) - 40, self.height() - 8, f'{xs[-1]:.3g}')


class CircuitPanel(QtWidgets.QDockWidget):
    def __init__(self, window, project, executor=None):
        super().__init__('Basic circuit preparation and results', window)
        self.setObjectName('basicCircuitWorkspace')
        self.circuits = CircuitSession(project)
        self.last_error = None
        self.loaded_trace = None
        self.executor = executor
        body = QtWidgets.QWidget(); layout = QtWidgets.QVBoxLayout(body)
        self.status = QtWidgets.QLabel('Preparation only — schematic editor and simulation are disabled')
        self.status.setWordWrap(True); layout.addWidget(self.status)
        row = QtWidgets.QHBoxLayout(); layout.addLayout(row)
        self.convert_button = QtWidgets.QPushButton('Convert managed XML')
        self.convert_button.setObjectName('convertManagedXml')
        self.convert_button.clicked.connect(lambda: self.invoke(self.choose_xml))
        row.addWidget(self.convert_button)
        self.example_button = QtWidgets.QPushButton('Create divider test circuit')
        self.example_button.clicked.connect(lambda: self.invoke(self.create_example))
        row.addWidget(self.example_button)
        self.results_button = QtWidgets.QPushButton('Open managed result')
        self.results_button.setObjectName('openManagedResult')
        self.results_button.clicked.connect(lambda: self.invoke(self.choose_result))
        row.addWidget(self.results_button)
        for title in ('Open schematic editor', 'Run ngspice'):
            button = QtWidgets.QPushButton(title)
            button.setEnabled(False)
            button.setToolTip('Requires a separately qualified ARM64 dependency and execution authorization')
            row.addWidget(button)
        self.preview = QtWidgets.QPlainTextEdit(); self.preview.setReadOnly(True)
        self.preview.setObjectName('preparedSpiceDeck'); layout.addWidget(self.preview)
        self.table = QtWidgets.QTableWidget(); self.table.setObjectName('circuitResultTable')
        self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table)
        self.plot = TracePlot(); layout.addWidget(self.plot)
        self.setWidget(body)
        self.run_button = QtWidgets.QPushButton('Run divider test once')
        self.run_button.setEnabled(executor is not None)
        self.run_button.setToolTip('Requires a fresh frozen-profile grant; runs only the exact divider fixture')
        self.run_button.clicked.connect(lambda: self.invoke(self.run_divider))
        layout.addWidget(self.run_button)

    def create_example(self):
        from .fixtures import DIVIDER_XML
        project = self.circuits.project
        project.check()
        if project.current is None or project.dirty:
            raise ValueError('Create a managed project and save the current buffer first')
        path = project.store.project_file(project.current, 'divider.xml')
        project.store.write(path, DIVIDER_XML)
        return self.prepare('divider.xml')

    def run_divider(self):
        if self.executor is None:
            raise ValueError('Native execution is not authorized in this profile')
        try:
            trace = self.executor(self.circuits)
            self.display_trace(trace)
            self.status.setText('Real ngspice divider test passed — six samples verified; no further run permitted')
            return trace
        finally:
            if self.executor.attempted:
                self.run_button.setEnabled(False)

    def invoke(self, callback):
        try:
            return callback()
        except (OSError, ValueError, RuntimeError) as exc:
            self.last_error = str(exc)
            self.status.setText('STOPPED: ' + str(exc))
            QtWidgets.QMessageBox.critical(self, 'Circuit operation stopped', str(exc))
            return False

    def choose(self, suffix, title):
        project = self.circuits.project
        project.check()
        choices = [leaf for leaf in project.files() if leaf.endswith(suffix)]
        if not choices:
            raise ValueError('No managed ' + suffix + ' files; native export is not yet qualified')
        name, ok = QtWidgets.QInputDialog.getItem(self, title, 'Managed project file:', choices, 0, False)
        return name if ok else None

    def choose_xml(self):
        leaf = self.choose('.xml', 'Convert circuit')
        if leaf is not None:
            self.prepare(leaf)

    def prepare(self, leaf):
        path, vectors = self.circuits.prepare(leaf)
        self.preview.setPlainText(self.circuits.project.store.read(path).decode('utf-8'))
        self.status.setText('Prepared ' + path.name + ' — NOT simulated; vectors: ' + ', '.join(vectors))
        return path

    def choose_result(self):
        leaf = self.choose('.raw', 'Open circuit result')
        if leaf is not None:
            self.show_result(leaf)

    def show_result(self, leaf):
        trace = self.circuits.result(leaf)
        self.display_trace(trace)
        self.status.setText('Loaded result file ' + leaf + ' — origin must be verified separately')
        return trace

    def display_trace(self, trace):
        self.table.setRowCount(len(trace.rows)); self.table.setColumnCount(len(trace.names))
        self.table.setHorizontalHeaderLabels([f'{n} [{u}]' for n, u in zip(trace.names, trace.units)])
        for row, values in enumerate(trace.rows):
            for col, value in enumerate(values):
                self.table.setItem(row, col, QtWidgets.QTableWidgetItem(format(value, '.12g')))
        self.plot.set_trace(trace); self.loaded_trace = trace
