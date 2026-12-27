"""Analysis-aware actual Qt result view; no native tools or application launch.

The table is lazy, avoiding millions of QTableWidgetItem allocations. Transient
and DC sweep use the existing plot for one explicitly selected trace; operating
point is displayed as scalar results rather than dividing by a zero x range.
"""
from PyQt6 import QtCore, QtGui, QtWidgets
from ..simulation_candidate.panel import TracePlot
from ..simulation_candidate.basic import Trace
from .analyses import OperatingPoint
from .ac import ComplexTrace, display_trace


class TraceModel(QtCore.QAbstractTableModel):
    def __init__(self, trace, parent=None):
        super().__init__(parent); self.trace=trace

    def rowCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.trace.rows)

    def columnCount(self, parent=QtCore.QModelIndex()):
        return 0 if parent.isValid() else len(self.trace.names)

    def data(self, index, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if index.isValid() and role==QtCore.Qt.ItemDataRole.DisplayRole:
            return format(self.trace.rows[index.row()][index.column()],'.12g')
        return None

    def headerData(self, section, orientation, role=QtCore.Qt.ItemDataRole.DisplayRole):
        if role!=QtCore.Qt.ItemDataRole.DisplayRole:return None
        if orientation==QtCore.Qt.Orientation.Horizontal:
            return self.trace.names[section]+' ['+self.trace.units[section]+']'
        return str(section)


class AnalysisPlot(TracePlot):
    def __init__(self, parent=None):
        super().__init__(parent);self.operating_point=None

    def paintEvent(self,event):
        if self.operating_point is None:return super().paintEvent(event)
        painter=QtGui.QPainter(self);painter.fillRect(self.rect(),self.palette().base())
        painter.setPen(self.palette().text().color())
        painter.drawText(12,24,'DC operating point — scalar voltages')
        for i,(name,value) in enumerate(zip(self.operating_point.names,self.operating_point.rows[0])):
            painter.drawText(12,48+i*20,f'{name}: {value:.9g} V')


class AnalysisResultView(QtWidgets.QWidget):
    def __init__(self,parent=None):
        super().__init__(parent);layout=QtWidgets.QVBoxLayout(self)
        self.label=QtWidgets.QLabel('No result loaded');layout.addWidget(self.label)
        self.channels=QtWidgets.QComboBox();self.channels.currentIndexChanged.connect(self.select_channel)
        layout.addWidget(self.channels)
        self.table=QtWidgets.QTableView();self.table.setEditTriggers(QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        layout.addWidget(self.table);self.plot=AnalysisPlot();layout.addWidget(self.plot)
        self.trace=None;self.analysis=None;self.model=None

    def show_result(self, trace, analysis):
        # Complex values remain in the saved result/controller; plot explicit
        # magnitude and phase projections rather than discarding imaginary data.
        self.complex_trace = trace if type(trace) is ComplexTrace else None
        if self.complex_trace is not None: trace=display_trace(trace)
        self.trace=trace;self.analysis=analysis
        previous=self.model;self.model=TraceModel(trace,self.table);self.table.setModel(self.model)
        if previous is not None:previous.deleteLater()
        self.label.setText(type(analysis).__name__+f' — {len(trace.rows)} saved samples')
        self.channels.blockSignals(True);self.channels.clear()
        if type(analysis) is OperatingPoint:
            self.channels.setEnabled(False);self.plot.operating_point=trace;self.plot.update()
        else:
            self.channels.setEnabled(True);self.channels.addItems(trace.names[1:])
            self.plot.operating_point=None
        self.channels.blockSignals(False)
        if type(analysis) is not OperatingPoint:self.select_channel(0)

    def select_channel(self,index):
        if self.trace is None or type(self.analysis) is OperatingPoint or index<0:return
        col=index+1;t=self.trace
        self.plot.set_trace(Trace((t.names[0],t.names[col]),(t.units[0],t.units[col]),
                                  tuple((row[0],row[col]) for row in t.rows)))
