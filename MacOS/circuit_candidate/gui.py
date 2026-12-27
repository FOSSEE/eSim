"""Nonblocking next-candidate KiCad/analysis dock; no default native capability.

Operations use the pure managed controller in a worker. UI/model rendering stays
on the GUI thread; closing the dock cannot terminate an external unsaved editor.
The enclosing application must also refuse its own Exit while running is true.
"""
from PyQt6 import QtCore,QtWidgets
import uuid
from .analyses import OperatingPoint,DCSweep,Transient,ACSweep,RLCTransient
from .result_view import AnalysisResultView


class _Worker(QtCore.QObject):
    completed=QtCore.pyqtSignal(object)
    failed=QtCore.pyqtSignal(str)
    finished=QtCore.pyqtSignal()

    def __init__(self,operation):
        super().__init__();self.operation=operation

    @QtCore.pyqtSlot()
    def execute(self):
        try:self.completed.emit(self.operation())
        except BaseException as exc:self.failed.emit(repr(exc))
        finally:self.finished.emit()


class BackgroundOperation(QtCore.QObject):
    completed=QtCore.pyqtSignal(object)
    failed=QtCore.pyqtSignal(str)
    busy_changed=QtCore.pyqtSignal(bool)

    def __init__(self,parent=None):
        super().__init__(parent);self.thread=None;self.worker=None

    @property
    def running(self):return self.thread is not None

    def start(self,operation):
        if self.running:raise RuntimeError('Another circuit operation is active')
        self.thread=QtCore.QThread(self);self.worker=_Worker(operation)
        self.worker.moveToThread(self.thread)
        self.thread.started.connect(self.worker.execute)
        self.worker.completed.connect(self.completed)
        self.worker.failed.connect(self.failed)
        self.worker.finished.connect(self.thread.quit)
        self.worker.finished.connect(self.worker.deleteLater)
        self.thread.finished.connect(self._cleanup)
        self.busy_changed.emit(True);self.thread.start()

    @QtCore.pyqtSlot()
    def _cleanup(self):
        thread=self.thread;self.worker=None;self.thread=None
        thread.deleteLater();self.busy_changed.emit(False)


class BasicCircuitPanel(QtWidgets.QDockWidget):
    def __init__(self,window,workflow):
        super().__init__('Managed basic circuit workflow',window)
        self.workflow=workflow;self.prepared=None;self.stopped=False;self.pending=None
        self.operation=BackgroundOperation(self)
        self.operation.completed.connect(self._completed)
        self.operation.failed.connect(self._failed)
        self.operation.busy_changed.connect(self._busy)
        body=QtWidgets.QWidget();layout=QtWidgets.QVBoxLayout(body)
        self.status=QtWidgets.QLabel('KiCad/native execution requires explicit external-tool qualification and authorization')
        self.status.setWordWrap(True);layout.addWidget(self.status)
        self.analysis=QtWidgets.QComboBox();self.analysis.addItems(['DC operating point','DC sweep','RC transient (zero initial state)', 'AC linear sweep (1 V small signal; pending native qualification)', 'RLC transient (zero initial state; pending native qualification)'])
        self.analysis.currentIndexChanged.connect(self._invalidate_analysis)
        layout.addWidget(self.analysis)
        row=QtWidgets.QHBoxLayout();layout.addLayout(row)
        self.editor_button=QtWidgets.QPushButton('Open managed schematic')
        self.prepare_button=QtWidgets.QPushButton('Export XML and prepare')
        self.run_button=QtWidgets.QPushButton('Run prepared analysis')
        self.editor_button.clicked.connect(self.edit)
        self.prepare_button.clicked.connect(self.prepare)
        self.run_button.clicked.connect(self.run_analysis)
        for button in [self.editor_button,self.prepare_button,self.run_button]:row.addWidget(button)
        self.results=AnalysisResultView();layout.addWidget(self.results);self.setWidget(body);self._sync()

    def _sync(self):
        ready=not self.stopped and not self.operation.running
        tools=self.workflow.schematics.tools is not None and self.workflow.schematics.launcher is not None
        self.editor_button.setEnabled(ready and tools and getattr(self.workflow.schematics,'editor_enabled',True))
        self.prepare_button.setEnabled(ready and tools)
        self.run_button.setEnabled(ready and self.prepared is not None and self.workflow.simulator is not None)
        self.analysis.setEnabled(ready)

    @QtCore.pyqtSlot(bool)
    def _busy(self,busy):
        if busy:self.status.setText('Operation active — save/close the external editor normally; project transitions are blocked')
        self._sync()

    def _start(self,kind,operation):
        if self.stopped:raise RuntimeError('Circuit panel stopped; preserve diagnostics')
        if self.operation.running:raise RuntimeError('Circuit operation already running')
        self.pending=kind;self.operation.start(operation)

    def edit(self):
        self.prepared=None
        self._start('edit',self.workflow.schematics.edit)

    def prepare(self):
        analysis=[OperatingPoint(),DCSweep(),Transient(),ACSweep(),RLCTransient()][self.analysis.currentIndex()]
        self.prepared=None
        identity=uuid.uuid4().hex
        self._start('prepare',lambda:self.workflow.prepare(analysis,
            xml_leaf='netlist-'+identity+'.xml',deck_leaf='analysis-'+identity+'.cir'))

    @QtCore.pyqtSlot(int)
    def _invalidate_analysis(self,index):
        self.prepared=None;self._sync()

    def run_analysis(self):
        if self.prepared is None:raise RuntimeError('Prepare a validated analysis first')
        prepared=self.prepared
        self._start('run',lambda:self.workflow.run(prepared))

    @QtCore.pyqtSlot(object)
    def _completed(self,result):
        if self.pending=='prepare':self.prepared=result
        elif self.pending=='run':self.results.show_result(result,self.prepared.analysis)
        self.status.setText('Operation completed; inspect saved results and diagnostics')
        self._sync()

    @QtCore.pyqtSlot(str)
    def _failed(self,message):
        self.stopped=True;self.status.setText('STOPPED — '+message);self._sync()

    def closeEvent(self,event):
        if self.operation.running:
            self.status.setText('Close the external editor normally first; it will not be force-closed here')
            event.ignore()
        else:event.accept()
