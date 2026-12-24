"""The Design Lab dock: will this circuit still work built from real parts?

The panel is built the way engineering tools are: a fixed frame around
one large chart.

* A row of four steps along the top (Circuit, Standard values, Builds,
  Causes).  Each carries a small mark for its state; the current one is
  underlined.
* Under it, the result as a readout: one figure with a short label, and
  two or three label-over-value pairs.  Never a sentence.  One filled
  button offers the next move.
* The chart takes the rest.  A slim bar above it holds what can be
  switched on and off; exact values are read by pointing.
* At the side, a plain inspector: the goals, and a table of parts whose
  series and tolerance are edited in the cell, for every selected row
  at once.

The panel is a thin layer over :mod:`designLab.flow`.  Analyses run on a
background thread, report progress, can be cancelled and never erase
earlier results: when inputs change, results are marked as out of date.

House rules followed here: heavy imports happen only when this module is
imported (the dock opener does that lazily); colours and sizes come from
:mod:`designLab.style` and follow the theme and the zoom setting; palette
changes go through ``defer_restyle``; messages are inline, never pop-ups.
"""
import copy
import io
import json
import logging
import os
import threading
import time
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PyQt6 import QtCore, QtGui, QtWidgets
from matplotlib.backends.backend_agg import FigureCanvasAgg
from matplotlib.figure import Figure

from frontEnd import theme_utils
from frontEnd.FullScreen import FullScreenToggle
from maker.hdl.jobs import BackgroundJob
from ngspiceSimulation.plot_window import FigureCanvas

from . import charts, flow, report, style
from . import study as study_io
from .catalog import nearest_index, series_values
from .engine import Cancelled
from .netlist import NetlistError, read_netlist
from .study import StudyError, engineering

logger = logging.getLogger(__name__)

# Worker threads still running.  A panel can be destroyed by its host
# while its job runs; the job is held here until it has finished, so the
# thread is never destroyed under itself.
_LIVE_JOBS: set = set()

_TOLERANCES = [0.001, 0.01, 0.02, 0.05, 0.10, 0.20]
_SERIES = ['E6', 'E12', 'E24', 'E96']
_Checked = QtCore.Qt.CheckState.Checked
_Unchecked = QtCore.Qt.CheckState.Unchecked
_Flag = QtCore.Qt.ItemFlag
_Align = QtCore.Qt.AlignmentFlag
_ORDER = ['select', 'yield', 'sensitivity']
_STEPS = [('response', 'Circuit'), ('select', 'Standard values'),
          ('yield', 'Builds'), ('sensitivity', 'Causes')]
_RUN = {'select': 'Find standard values', 'yield': 'Simulate builds',
        'sensitivity': 'Explain variation'}
_RERUN = {'select': 'Search again', 'yield': 'Simulate again',
          'sensitivity': 'Recalculate causes'}
_RUNNING = {'select': 'Searching standard values',
            'yield': 'Simulating builds',
            'sensitivity': 'Simulating builds'}
# What each step does, for the tooltip of its tab and of its button.
_ABOUT = {
    'response': 'The response with exact part values, and the goals it '
                'has to meet.',
    'select': 'Search the standard part values for combinations that '
              'meet every goal, and rank them by how many simulated '
              'builds pass.',
    'yield': 'Simulate a thousand or more builds, every part somewhere '
             'within its tolerance, and count those that meet every goal.',
    'sensitivity': 'Rank the parts by their effect on the build-to-build '
                   'variation in the first goal.',
}
_STATES = {'none': 'Not run', 'done': 'Up to date', 'stale': 'Out of date',
           'failed': 'Goals missed', 'running': 'Running'}
# The tightest tolerance commonly sold, by kind of part.  The panel never
# proposes a grade nobody can buy.
_FINEST = {'resistor': 0.001, 'capacitor': 0.01, 'inductor': 0.01}
# How the interval was worked out, for the readout's tooltip.
_INTERVALS = {'replicates': 'interval from 16 independent sets',
              'exact binomial': 'exact binomial interval'}
_DESIGN_ROWS = 5         # designs visible at once in the list
_WORK_MIN = 480          # px the chart side needs before the setup shows


def _text(text: str, name: str, wrap: bool = False) -> QtWidgets.QLabel:
    label = QtWidgets.QLabel(text)
    label.setObjectName(name)
    label.setWordWrap(wrap)
    return label


def _button(text: str, name: str = 'dlButton', checkable: bool = False
            ) -> QtWidgets.QPushButton:
    button = QtWidgets.QPushButton(text)
    button.setObjectName(name)
    button.setCheckable(checkable)
    button.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
    return button


def _set(widget: QtWidgets.QWidget, name: str, value: str) -> None:
    """Set a dynamic property and make the style notice it."""
    if widget.property(name) == value:
        return
    widget.setProperty(name, value)
    widget.style().unpolish(widget)
    widget.style().polish(widget)


def _goal_with_spread(values: np.ndarray, known: np.ndarray, goal: int,
                      least: float = 0.05) -> int:
    """The goal whose builds the histogram shows.

    When every build reaches the same figure for the chosen goal (a
    filter that never peaks reads 0.0 dB in all of them), its histogram
    is one bar and says nothing.  The first goal whose builds differ is
    drawn in its place; if none differ, the choice stands.
    """
    def spread(index: int) -> float:
        column = values[:, index]
        column = column[np.isfinite(column) & known]
        return float(np.ptp(column)) if len(column) else 0.0

    if spread(goal) >= least:
        return goal
    for index in range(values.shape[1]):
        if spread(index) >= least:
            return index
    return goal


def _tabular(widget: QtWidgets.QWidget) -> None:
    """Digits of equal width, so figures in a column line up."""
    font = widget.font()
    try:
        font.setFeature(QtGui.QFont.Tag('tnum'), 1)
    except (AttributeError, TypeError):    # Qt before 6.7
        return
    widget.setFont(font)


class ElidedLabel(QtWidgets.QLabel):
    """A label that is cut short with an ellipsis instead of pushing its
    surroundings wider.  Cut short, it shows the whole text as its
    tooltip."""

    def __init__(self, text: str = '', parent=None) -> None:
        super().__init__(parent)
        self._full = ''
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,
                           QtWidgets.QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text: str) -> None:
        self._full = text
        self._fit()

    def text(self) -> str:
        return self._full

    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(0, super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        shown = self._full
        if self.width() > 0:
            shown = self.fontMetrics().elidedText(
                self._full, QtCore.Qt.TextElideMode.ElideRight,
                self.width())
        if shown != QtWidgets.QLabel.text(self):
            QtWidgets.QLabel.setText(self, shown)
        self.setToolTip(self._full if shown != self._full else '')


class KeyStrip(QtWidgets.QWidget):
    """What the marks in the chart stand for: small painted samples,
    each followed by its words.  Painted, so that a line looks like the
    line in the chart and a fill like the fill."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName('dlKey')
        self.entries: List[Tuple[str, str, str]] = []

    def set_entries(self, entries: List[Tuple[str, str, str]]) -> None:
        """``entries`` holds (kind, colour, words); the kinds are
        'line', 'dash', 'box' and 'whisker'."""
        if entries != self.entries:
            self.entries = list(entries)
            self.updateGeometry()
            self.update()

    def text(self) -> str:
        return ', '.join(words for _kind, _colour, words in self.entries)

    def _sizes(self) -> Tuple[int, int, int]:
        px = theme_utils.zoom_px
        return px(18), px(6), px(16)       # sample, its gap, between

    def sizeHint(self) -> QtCore.QSize:
        sample, gap, apart = self._sizes()
        metrics = self.fontMetrics()
        width = sum(sample + gap + metrics.horizontalAdvance(words) + apart
                    for _kind, _colour, words in self.entries)
        return QtCore.QSize(max(0, width - apart), metrics.height() + 4)

    def minimumSizeHint(self) -> QtCore.QSize:
        return QtCore.QSize(0, self.sizeHint().height())

    def paintEvent(self, _event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        sample, gap, apart = self._sizes()
        metrics = self.fontMetrics()
        words_pen = QtGui.QPen(self.palette().color(
            QtGui.QPalette.ColorRole.WindowText))
        middle = self.height() / 2.0
        scale = theme_utils.zoom_px(100) / 100.0
        x = 0.0
        for kind, colour, words in self.entries:
            ink = QtGui.QColor(colour)
            if kind == 'box':
                painter.setPen(QtCore.Qt.PenStyle.NoPen)
                painter.setBrush(ink)
                painter.drawRect(QtCore.QRectF(
                    x + 2 * scale, middle - 5 * scale, sample - 4 * scale,
                    10 * scale))
            else:
                thick = {'line': 2.25, 'dash': 1.75, 'whisker': 1.5}[kind]
                pen = QtGui.QPen(ink, thick * scale)
                pen.setCapStyle(QtCore.Qt.PenCapStyle.FlatCap)
                if kind == 'dash':
                    pen.setDashPattern([5 / thick, 3 / thick])
                painter.setPen(pen)
                painter.drawLine(QtCore.QPointF(x, middle),
                                 QtCore.QPointF(x + sample, middle))
            x += sample + gap
            painter.setPen(words_pen)
            width = metrics.horizontalAdvance(words)
            painter.drawText(
                QtCore.QRectF(x, 0, width + 2, self.height()),
                int(_Align.AlignLeft | _Align.AlignVCenter), words)
            x += width + apart
        painter.end()


class Disclosure(QtWidgets.QPushButton):
    """A line that opens and closes what is under it, with the small
    triangle that says so."""

    def __init__(self, text: str, parent=None) -> None:
        super().__init__(text, parent)
        self.setObjectName('dlDisclosure')
        self.setCheckable(True)
        self.setFlat(True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        colour = self.palette().color(QtGui.QPalette.ColorRole.ButtonText)
        painter.setPen(QtCore.Qt.PenStyle.NoPen)
        painter.setBrush(colour)
        size = theme_utils.zoom_px(7)
        x, y = theme_utils.zoom_px(8), self.height() / 2.0
        if self.isChecked():               # open: pointing down
            points = [(x, y - size * 0.3), (x + size, y - size * 0.3),
                      (x + size / 2.0, y + size * 0.45)]
        else:                              # closed: pointing right
            points = [(x + size * 0.2, y - size / 2.0),
                      (x + size * 0.95, y),
                      (x + size * 0.2, y + size / 2.0)]
        painter.drawPolygon(QtGui.QPolygonF(
            [QtCore.QPointF(*point) for point in points]))
        painter.end()


class StateMark(QtWidgets.QWidget):
    """A small round mark for a step's state.  It is painted, not styled,
    so it stays round at every zoom; and the states differ in shape as
    well as in colour: a ring (not run), a disc (up to date, or goals
    missed), a ring with a dot (out of date)."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.state = 'none'
        self.colours: Dict[str, str] = {}

    def set_state(self, state: str) -> None:
        if state != self.state:
            self.state = state
            self.update()

    def paintEvent(self, _event) -> None:
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        colour = QtGui.QColor(self.colours.get(self.state, '#808080'))
        if not self.isEnabled():
            colour.setAlphaF(0.45)
        inset = 2.0 * self.width() / 14.0
        ring = QtCore.QRectF(self.rect()).adjusted(inset, inset, -inset,
                                                   -inset)
        painter.setPen(QtGui.QPen(colour, 1.5 * self.width() / 14.0))
        hollow = self.state in ('none', 'stale')
        painter.setBrush(QtCore.Qt.BrushStyle.NoBrush if hollow
                         else colour)
        painter.drawEllipse(ring)
        if self.state == 'stale':
            painter.setBrush(colour)
            painter.setPen(QtCore.Qt.PenStyle.NoPen)
            inset = ring.width() * 0.34
            painter.drawEllipse(ring.adjusted(inset, inset, -inset,
                                              -inset))
        painter.end()


class StepTab(QtWidgets.QFrame):
    """One step: its name and a small mark for its state."""

    chosen = QtCore.pyqtSignal(str)

    def __init__(self, key: str, label: str, parent=None) -> None:
        super().__init__(parent)
        self.key, self.state = key, 'none'
        self.setObjectName('dlStep')
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(QtCore.Qt.FocusPolicy.TabFocus)
        self.setAccessibleName(label)
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(12, 0, 12, 0)
        row.setSpacing(8)
        self.mark = StateMark()
        self.name = _text(label, 'dlStepName')
        row.addStretch(1)
        row.addWidget(self.mark, 0, _Align.AlignVCenter)
        row.addWidget(self.name, 0, _Align.AlignVCenter)
        row.addStretch(1)
        outer.addLayout(row, 1)
        slot = QtWidgets.QWidget()             # keeps the row's height
        slot.setObjectName('dlBarSlot')
        outer.addWidget(slot)
        # One bar along the bottom edge draws both lines: full for the
        # chosen step, filling up for a running one.  Drawn by the same
        # widget, the two are always at the same height.
        self.bar = QtWidgets.QProgressBar(self)
        self.bar.setObjectName('dlBar')
        self.bar.setTextVisible(False)
        self.bar.setVisible(False)
        self._chosen = self._running = False

    def _place_bar(self) -> None:
        line = self.height() - self.contentsRect().bottom() - 1
        line = max(line, 2)
        self.bar.setGeometry(0, self.height() - line, self.width(), line)
        self.bar.raise_()

    def _show_bar(self) -> None:
        if self._chosen and not self._running:
            self.bar.setRange(0, 1)
            self.bar.setValue(1)
        self._place_bar()
        self.bar.setVisible(self._chosen or self._running)

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_bar()

    def set_state(self, state: str, detail: str = '') -> None:
        """``state`` is a key of ``_STATES``; the tooltip names it, so
        the mark never has to be decoded from its colour."""
        self.state = state
        self.mark.set_state(state)
        about = _ABOUT[self.key]
        self.setToolTip('%s%s\n%s' % (
            _STATES[state], ': ' + detail if detail else '', about))

    def set_selected(self, selected: bool) -> None:
        value = 'true' if selected else 'false'
        if self.property('selected') == value:
            return
        _set(self, 'selected', value)
        # The name's colour depends on the tab's state: polish it too.
        self.name.style().unpolish(self.name)
        self.name.style().polish(self.name)
        self._chosen = selected
        self._show_bar()

    def set_running(self, running: bool) -> None:
        self._running = running
        self.bar.setRange(0, 0)
        self._show_bar()

    def set_progress(self, done: int, total: int) -> None:
        self.bar.setRange(0, max(1, total))
        self.bar.setValue(done)

    def mousePressEvent(self, event) -> None:
        self.chosen.emit(self.key)
        super().mousePressEvent(event)

    def keyPressEvent(self, event) -> None:
        if event.key() in (QtCore.Qt.Key.Key_Return, QtCore.Qt.Key.Key_Enter,
                           QtCore.Qt.Key.Key_Space):
            self.chosen.emit(self.key)
            return
        super().keyPressEvent(event)


class Readout(QtWidgets.QWidget):
    """The result of a view: one figure under a short label, then up to
    three label-over-value pairs.  The words stay; only the figures
    change."""

    def __init__(self, parent=None) -> None:
        super().__init__(parent)
        self.setObjectName('dlReadout')
        self.figure_text = ''
        self.pairs: List[Tuple[str, str]] = []
        # A grid: every label on one line, every value on the next,
        # the values resting on a common foot whatever their size.
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(0, 0, 0, 0)
        grid.setHorizontalSpacing(32)
        grid.setVerticalSpacing(0)
        self._slots: List[Tuple[QtWidgets.QLabel, QtWidgets.QLabel]] = []
        self.label = _text('', 'dlLabel')
        self.figure = _text('', 'dlFigure')
        self.figure.setTextFormat(QtCore.Qt.TextFormat.RichText)
        _tabular(self.figure)
        foot = _Align.AlignLeft | _Align.AlignBottom
        grid.setRowStretch(0, 1)
        grid.addWidget(self.label, 1, 0, foot)
        grid.addWidget(self.figure, 2, 0, foot)
        for column in range(1, 4):
            name, value = _text('', 'dlLabel'), _text('', 'dlValue')
            value.setTextFormat(QtCore.Qt.TextFormat.RichText)
            _tabular(value)
            grid.addWidget(name, 1, column, foot)
            grid.addWidget(value, 2, column, foot)
            self._slots.append((name, value))
        grid.setRowStretch(3, 1)
        grid.setColumnStretch(4, 1)
        self._gap = 32

    def minimumSizeHint(self) -> QtCore.QSize:
        """Only the figure is never given up."""
        return QtCore.QSize(
            max(self.label.sizeHint().width(),
                self.figure.sizeHint().width()),
            super().minimumSizeHint().height())

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._fit()

    def _fit(self) -> None:
        """Show as many of the pairs as there is room for, in order."""
        used = max(self.label.sizeHint().width(),
                   self.figure.sizeHint().width())
        for index, (name, value) in enumerate(self._slots):
            wanted = index < len(self.pairs)
            if wanted:
                used += self._gap + max(name.sizeHint().width(),
                                        value.sizeHint().width())
            shown = wanted and (used <= self.width() or self.width() <= 0)
            name.setVisible(shown)
            value.setVisible(shown)

    def show_result(self, label: str, figure: str,
                    pairs: List[Tuple[str, str]], theme: Dict[str, str],
                    tone: str = '', tip: str = '') -> None:
        self.figure_text, self.pairs = figure, list(pairs)
        self.label.setText(label)
        _set(self.label, 'tone', tone)
        # Sizes written into rich text are not scaled by the style
        # sheet, so the zoom is applied here.
        px = theme_utils.zoom_px
        self.figure.setText(style.figure_html(figure, theme, small=px(16)))
        self.figure.setToolTip(tip)
        for index, (name, value) in enumerate(self._slots):
            if index < len(pairs):
                name.setText(pairs[index][0])
                value.setText(style.figure_html(pairs[index][1], theme,
                                                small=px(13)))
        self._fit()


class CellButton(QtWidgets.QPushButton):
    """A table cell that opens a short list of choices.  It reads as
    plain text; the arrow is drawn only under the pointer."""

    picked = QtCore.pyqtSignal(int, str, object)

    def __init__(self, row: int, field: str, parent=None) -> None:
        super().__init__(parent)
        self.row, self.field = row, field
        self.setObjectName('dlCell')
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setFlat(True)
        self.setSizePolicy(QtWidgets.QSizePolicy.Policy.Ignored,
                           QtWidgets.QSizePolicy.Policy.Ignored)
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover, True)
        self.clicked.connect(self._open)
        self.heading = ''          # e.g. "Apply to 3 selected parts"
        self.active = False        # its row is selected
        self.choices: List[Tuple[str, Any]] = []
        self.current: Any = None
        _tabular(self)

    def _open(self) -> None:
        menu = QtWidgets.QMenu(self)
        menu.setObjectName('dlMenu')
        if self.heading:
            head = menu.addAction(self.heading)
            head.setEnabled(False)
            menu.addSeparator()
        for label, value in self.choices:
            action = menu.addAction(label)
            action.setCheckable(True)
            action.setChecked(value == self.current)
            action.triggered.connect(
                lambda _=False, v=value: self.picked.emit(
                    self.row, self.field, v))
        menu.popup(self.mapToGlobal(QtCore.QPoint(0, self.height())))

    def paintEvent(self, event) -> None:
        super().paintEvent(event)
        if not self.isEnabled():
            return
        painter = QtGui.QPainter(self)
        painter.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        colour = self.palette().color(QtGui.QPalette.ColorRole.ButtonText)
        # Always there, so that the cell is seen to open; clearer under
        # the pointer and in a selected row.
        colour.setAlphaF(0.75 if self.underMouse() or self.active
                         else 0.3)
        painter.setPen(QtGui.QPen(colour, 1.4))
        # Just after the words, so that the arrows of a column line up
        # with what they belong to, whatever the width of the column.
        gap = theme_utils.zoom_px(6)
        x = min(self.width() - 7.0,
                gap + self.fontMetrics().horizontalAdvance(self.text())
                + gap + 4.0)
        y = self.height() / 2.0 - 1.5
        painter.drawPolyline(QtGui.QPolygonF([
            QtCore.QPointF(x - 3.5, y), QtCore.QPointF(x, y + 3.5),
            QtCore.QPointF(x + 3.5, y)]))
        painter.end()


class GoalRow(QtWidgets.QFrame):
    """One goal: its name and what the circuit reaches, then what it
    demands.  A goal that is met shows its value plainly; one that is
    missed says so in words as well as colour."""

    chosen = QtCore.pyqtSignal(int)
    edit_requested = QtCore.pyqtSignal(int)

    def __init__(self, index: int, name: str, must: str, now: str,
                 tone: str, parent=None) -> None:
        super().__init__(parent)
        self.index = index
        self.setObjectName('dlGoal')
        self.setAttribute(QtCore.Qt.WidgetAttribute.WA_Hover, True)
        self.setCursor(QtCore.Qt.CursorShape.PointingHandCursor)
        self.setToolTip('The level is the output relative to the reference '
                        'node, at its worst within the band.\n'
                        'Double-click to edit.')
        grid = QtWidgets.QGridLayout(self)
        grid.setContentsMargins(8, 6, 8, 6)
        grid.setVerticalSpacing(1)
        self.name = ElidedLabel(name)
        self.name.setObjectName('dlGoalName')
        self.now = _text(now, 'dlGoalNow')
        self.now.setProperty('tone', tone)
        _tabular(self.now)
        self.must = ElidedLabel(must)
        self.must.setObjectName('dlGoalMust')
        _tabular(self.must)
        grid.addWidget(self.name, 0, 0)
        grid.addWidget(self.now, 0, 1, _Align.AlignRight)
        grid.addWidget(self.must, 1, 0, 1, 2)
        grid.setColumnStretch(0, 1)

    def set_selected(self, selected: bool) -> None:
        _set(self, 'selected', 'true' if selected else 'false')

    def mousePressEvent(self, event) -> None:
        self.chosen.emit(self.index)
        super().mousePressEvent(event)

    def mouseDoubleClickEvent(self, event) -> None:
        self.edit_requested.emit(self.index)
        super().mouseDoubleClickEvent(event)


class DesignLabPanel(QtWidgets.QWidget):
    """The dock's content for one project folder."""

    def __init__(self, project_dir: str, stem: Optional[str] = None,
                 parent=None) -> None:
        super().__init__(parent)
        self.project_dir = project_dir
        self.stem = stem              # the project's name, if it has one
        self.deck = None
        self._netlist_stamp = None    # the netlist file as last read
        self._revision = 0            # counts every change to the inputs
        self._job_revision = 0        # ... as it was when the job began
        self._saved_text = ''         # the study as last written to disk
        self.study: Optional[Dict[str, Any]] = None
        self.design: Dict[str, float] = {}
        self.view = 'response'
        self._job = None
        self._running = ''
        self._progress = ''
        self._queued = ''
        self._cancel = threading.Event()
        self._shown: Dict[str, Any] = {}
        self._stale: set = set()
        self._before: Optional[Dict[str, Any]] = None
        self._trial_running = False
        self._moved_on = False        # another tab was opened meanwhile
        self._preview = None
        self._preview_data: Optional[Dict[str, Any]] = None
        self._preview_wanted = False
        self._preview_error = ''      # why the circuit cannot be checked
        self._staged = False          # a job said what it is doing now
        self._filling = False
        self._dirty = False
        self._explained = False       # the banner holds a readout's reason
        self._goal_refused = False    # the goal form holds a bad value
        self._editor_for = -1         # the goal whose values the form holds
        self._goal_index = -1
        self._goal_rows: List[GoalRow] = []
        self._cells: Dict[Tuple[int, str], CellButton] = {}
        self._kinds: Dict[str, str] = {}
        self._schematic: Dict[str, float] = {}
        self._timer = QtCore.QTimer(self)
        self._timer.setSingleShot(True)
        self._timer.setInterval(350)
        self._timer.timeout.connect(self._start_preview)
        self._theme = style.palette(theme_utils.current_theme_is_dark())
        self._styled = None           # the (theme, zoom) last applied
        self._drawn: Dict[str, Any] = {}   # what each tab's chart shows
        self._thawed: set = set()     # charts due one laid-out painting
        self._progress_shown = 0.0    # when the progress line last changed
        self._build_ui()
        self._restyle()
        theme_utils.on_zoom_changed(self, self._restyle)
        # However the panel goes away, its running analysis is told to
        # stop.  (The event outlives the panel; a method of it would not.)
        self.destroyed.connect(self._cancel.set)
        self._load()

    # ------------------------------------------------------------------
    #  construction
    # ------------------------------------------------------------------
    def _build_ui(self) -> None:
        self.setObjectName('dlRoot')
        outer = QtWidgets.QVBoxLayout(self)
        outer.setContentsMargins(0, 0, 0, 0)
        outer.setSpacing(0)
        outer.addWidget(self._build_steps())
        self.split = QtWidgets.QSplitter(QtCore.Qt.Orientation.Horizontal)
        self.split.setObjectName('dlSplit')
        self.split.setChildrenCollapsible(False)
        self.split.setHandleWidth(1)
        self.split.addWidget(self._build_work())
        self.side = self._build_side()
        self.split.addWidget(self.side)
        self.split.setStretchFactor(0, 1)
        self.split.setStretchFactor(1, 0)
        self.split.setSizes([4000, style.SIDE])
        outer.addWidget(self.split, 1)

    def _build_steps(self) -> QtWidgets.QWidget:
        frame = QtWidgets.QFrame()
        frame.setObjectName('dlSteps')
        self.steps_frame = frame
        layout = QtWidgets.QHBoxLayout(frame)
        layout.setContentsMargins(0, 0, 8, 0)
        layout.setSpacing(0)
        self.tabs: Dict[str, StepTab] = {}
        for key, label in _STEPS:
            tab = StepTab(key, label)
            tab.chosen.connect(self._choose)
            self.tabs[key] = tab
            layout.addWidget(tab, 1)          # equal cells
        layout.addSpacing(12)
        tools = QtWidgets.QHBoxLayout()
        tools.setSpacing(4)
        self.setup_toggle = _button('Setup', 'dlTool', checkable=True)
        self.setup_toggle.setChecked(True)
        self.setup_toggle.setToolTip('Show or hide the goals and parts.')
        self.save_button = _button('Save', 'dlTool')
        self.save_button.clicked.connect(self._save)
        self.report_button = _button('Report', 'dlTool')
        self.report_button.clicked.connect(self._make_report)
        tools.addWidget(self.setup_toggle)
        tools.addWidget(self.save_button)
        tools.addWidget(self.report_button)
        tools.addWidget(FullScreenToggle())
        layout.addLayout(tools)
        return frame

    def _build_work(self) -> QtWidgets.QWidget:
        work = QtWidgets.QWidget()
        work.setObjectName('dlWork')
        self.work = work
        layout = QtWidgets.QVBoxLayout(work)
        layout.setContentsMargins(16, 0, 16, 6)
        layout.setSpacing(0)

        # -- the readout and the buttons --------------------------------
        self.readout_row = QtWidgets.QWidget()
        self.readout_row.setObjectName('dlReadout')
        head = QtWidgets.QHBoxLayout(self.readout_row)
        head.setContentsMargins(0, 0, 0, 0)
        head.setSpacing(8)
        self.readout = Readout()
        head.addWidget(self.readout, 1)
        self.progress_label = _text('', 'dlNote')
        self.cancel_button = _button('Cancel')
        self.cancel_button.clicked.connect(self._cancel_run)
        self.undo_button = _button('Undo')
        self.undo_button.setToolTip(
            'Put the tolerances back and show the earlier result.')
        self.undo_button.clicked.connect(self._undo_trial)
        self.next_button = _button('', 'dlPrimary')
        self.next_button.clicked.connect(self._next_action)
        for widget in (self.progress_label, self.cancel_button,
                       self.undo_button, self.next_button):
            widget.setVisible(False)
            head.addWidget(widget, 0, _Align.AlignVCenter)
        layout.addWidget(self.readout_row)
        self.banner = _text('', 'dlBanner', wrap=True)
        self.banner.setVisible(False)
        layout.addWidget(self.banner)

        # -- what the chart shows, and what can be switched --------------
        self.view_bar = QtWidgets.QWidget()
        bar = QtWidgets.QHBoxLayout(self.view_bar)
        bar.setContentsMargins(0, 0, 0, 0)
        bar.setSpacing(2)
        self.key = KeyStrip()
        bar.addWidget(self.key)
        bar.addStretch(1)
        self.toggles: Dict[str, QtWidgets.QPushButton] = {}
        for name, label, on, tip in (
                ('designs', 'Compare designs', False,
                 'List the other designs found, and put one in use.'),
                ('compare', 'Before and after', True,
                 'Show the builds before and after the change, on one '
                 'axis.'),
                ('responses', 'Responses', False,
                 'Show where the builds\' responses fall instead of the '
                 'histogram.'),
                ('limits', 'Limits', True,
                 'Draw each goal\'s limit on the chart.'),
                ('detail', 'Detail', True,
                 'Show a narrow goal\'s band enlarged beside the full '
                 'sweep.'),
                ('markers', 'Values', False,
                 'Mark the point closest to each limit with its value.')):
            toggle = _button(label, 'dlTool', checkable=True)
            toggle.setChecked(on)
            toggle.setToolTip(tip)
            toggle.toggled.connect(self._toggled)
            self.toggles[name] = toggle
            bar.addWidget(toggle)
        layout.addWidget(self.view_bar)

        # -- one chart per tab, kept drawn -------------------------------
        self.charts = QtWidgets.QStackedWidget()
        self.charts.setObjectName('dlCharts')
        self._figures: Dict[str, Figure] = {}
        self._canvases: Dict[str, Any] = {}
        self._hovers: Dict[str, charts.Hover] = {}
        # A change of size is followed, once it settles, by a fresh
        # drawing: part of what is drawn depends on the room there is.
        self._resized = QtCore.QTimer(self)
        self._resized.setSingleShot(True)
        self._resized.setInterval(150)
        self._resized.timeout.connect(self._after_resize)
        for key, _label in _STEPS:
            figure = Figure(constrained_layout=True)
            canvas = FigureCanvas(figure)
            canvas.mpl_connect('resize_event',
                               lambda _event: self._resized.start())
            canvas.mpl_connect('draw_event',
                               lambda _event, key=key: self._painted(key))
            self._figures[key], self._canvases[key] = figure, canvas
            self._hovers[key] = charts.Hover(canvas, self._look)
            self.charts.addWidget(canvas)
        self.figure, self.canvas = (self._figures['response'],
                                    self._canvases['response'])
        layout.addWidget(self.charts, 1)

        self.designs_table = QtWidgets.QTableWidget(0, 0)
        self.designs_table.setObjectName('dlTable')
        self.designs_table.setShowGrid(False)
        self.designs_table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        self.designs_table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.SingleSelection)
        self.designs_table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        self.designs_table.verticalHeader().setVisible(False)
        self.designs_table.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.designs_table.setVisible(False)
        self.designs_table.itemSelectionChanged.connect(
            self._use_selected_design)
        _tabular(self.designs_table)
        layout.addWidget(self.designs_table)

        # -- how the figures were made, and passing messages -------------
        foot = QtWidgets.QHBoxLayout()
        foot.setContentsMargins(0, 2, 0, 0)
        self.status = ElidedLabel()
        self.foot = ElidedLabel()
        self.foot.setAlignment(_Align.AlignRight | _Align.AlignVCenter)
        for label in (self.status, self.foot):
            label.setObjectName('dlNote')
        _tabular(self.foot)
        foot.addWidget(self.status, 1)
        foot.addWidget(self.foot, 1)
        layout.addLayout(foot)
        return work

    def _build_side(self) -> QtWidgets.QWidget:
        side = QtWidgets.QScrollArea()
        side.setObjectName('dlSide')
        side.setWidgetResizable(True)
        side.setFrameShape(QtWidgets.QFrame.Shape.NoFrame)
        side.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        side.viewport().setAutoFillBackground(False)
        self.side_body = QtWidgets.QWidget()
        self.side_body.setObjectName('dlSideBody')
        side.setWidget(self.side_body)
        layout = QtWidgets.QVBoxLayout(self.side_body)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(0)
        self._build_goals(layout)
        layout.addSpacing(16)
        self._build_parts(layout)
        layout.addSpacing(12)
        self._build_settings(layout)
        layout.addStretch(1)
        self.setup_toggle.toggled.connect(self._place_side)
        return side

    def _place_side(self, *_args) -> None:
        """Show the setup beside the chart when it is switched on and
        there is room for both; a window too narrow keeps the chart."""
        room = self.width() >= self.side.minimumWidth() + self._least()
        self.side.setVisible(self.setup_toggle.isChecked() and room)
        self.setup_toggle.setToolTip(
            'Show or hide the goals and parts.' if room else
            'The window is too narrow to show the goals and parts '
            'beside the chart.')

    def _section(self, title: str, tools: List[QtWidgets.QWidget]
                 ) -> QtWidgets.QHBoxLayout:
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(8, 0, 0, 4)
        row.setSpacing(2)
        row.addWidget(_text(title, 'dlSection'))
        row.addStretch(1)
        for tool in tools:
            row.addWidget(tool)
        return row

    def _build_goals(self, layout: QtWidgets.QVBoxLayout) -> None:
        self.edit_goal_button = _button('Edit', 'dlTool', checkable=True)
        self.remove_goal_button = _button('Remove', 'dlTool')
        self.add_goal_button = _button('Add goal', 'dlTool')
        self.add_goal_button.clicked.connect(lambda: self._add_goal())
        self.edit_goal_button.toggled.connect(self._show_editor)
        self.remove_goal_button.clicked.connect(self._remove_goal)
        layout.addLayout(self._section('Goals', [
            self.edit_goal_button, self.remove_goal_button,
            self.add_goal_button]))
        self.goals_box = QtWidgets.QVBoxLayout()
        self.goals_box.setSpacing(0)
        layout.addLayout(self.goals_box)
        self.goals_empty = _text(
            'No goals yet. A goal is a limit in dB over a band of '
            'frequencies.', 'dlNote', wrap=True)
        self.goals_empty.setContentsMargins(8, 4, 8, 4)
        layout.addWidget(self.goals_empty)

        self.goal_editor = QtWidgets.QFrame()
        self.goal_editor.setObjectName('dlEditor')
        grid = QtWidgets.QGridLayout(self.goal_editor)
        grid.setContentsMargins(8, 8, 8, 10)
        grid.setHorizontalSpacing(6)
        grid.setVerticalSpacing(6)
        self.goal_name = QtWidgets.QLineEdit()
        self.goal_name.setPlaceholderText('Name')
        self.goal_side = QtWidgets.QComboBox()
        self.goal_side.addItem('Stay below', '<=')
        self.goal_side.addItem('Stay above', '>=')
        self.goal_limit = QtWidgets.QDoubleSpinBox()
        self.goal_limit.setRange(-400.0, 400.0)
        self.goal_limit.setDecimals(1)
        self.goal_limit.setSuffix(' dB')
        self.goal_limit.setButtonSymbols(
            QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.goal_low = QtWidgets.QLineEdit()
        self.goal_high = QtWidgets.QLineEdit()
        self.goal_low.setPlaceholderText('From')
        self.goal_high.setPlaceholderText('To')
        self.goal_high.setToolTip('Leave empty to measure at one '
                                  'frequency.')
        grid.addWidget(self.goal_name, 0, 0, 1, 4)
        grid.addWidget(self.goal_side, 1, 0, 1, 2)
        grid.addWidget(self.goal_limit, 1, 2, 1, 2)
        grid.addWidget(self.goal_low, 2, 0)
        grid.addWidget(_text('to', 'dlNote'), 2, 1, _Align.AlignCenter)
        grid.addWidget(self.goal_high, 2, 2)
        grid.addWidget(_text('Hz', 'dlNote'), 2, 3)
        grid.setColumnStretch(0, 1)
        grid.setColumnStretch(2, 1)
        self.goal_editor.setVisible(False)
        layout.addWidget(self.goal_editor)
        for field in (self.goal_name, self.goal_low, self.goal_high,
                      self.goal_limit):
            field.editingFinished.connect(self._goal_edited)
        self.goal_side.activated.connect(self._goal_edited)

    def _build_parts(self, layout: QtWidgets.QVBoxLayout) -> None:
        self.parts_note = _text('', 'dlNote')
        self.reset_button = _button('Reset values', 'dlTool')
        self.reset_button.setToolTip(
            'Put every part back to the value in the schematic.')
        self.reset_button.clicked.connect(self._reset_design)
        layout.addLayout(self._section(
            'Parts', [self.parts_note, self.reset_button]))
        table = QtWidgets.QTableWidget(0, 5)
        table.setObjectName('dlTable')
        table.setHorizontalHeaderLabels(
            ['Vary', 'Part', 'Value', 'Series', 'Tolerance'])
        table.horizontalHeaderItem(0).setToolTip(
            'Ticked parts vary in the search and in the simulated '
            'builds. A part that is not ticked keeps the value in the '
            'schematic.')
        table.verticalHeader().setVisible(False)
        table.setShowGrid(False)
        table.setSelectionBehavior(
            QtWidgets.QAbstractItemView.SelectionBehavior.SelectRows)
        table.setSelectionMode(
            QtWidgets.QAbstractItemView.SelectionMode.ExtendedSelection)
        table.setEditTriggers(
            QtWidgets.QAbstractItemView.EditTrigger.NoEditTriggers)
        table.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setHorizontalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        table.setFocusPolicy(QtCore.Qt.FocusPolicy.ClickFocus)
        header = table.horizontalHeader()
        mode = QtWidgets.QHeaderView.ResizeMode
        header.setMinimumSectionSize(24)
        header.setSectionResizeMode(mode.Fixed)
        header.setSectionResizeMode(1, mode.ResizeToContents)
        header.setSectionResizeMode(2, mode.Stretch)
        header.setDefaultAlignment(_Align.AlignLeft | _Align.AlignVCenter)
        header.setHighlightSections(False)
        header.setSectionsClickable(False)
        table.itemChanged.connect(self._part_ticked)
        table.itemSelectionChanged.connect(self._parts_selected)
        _tabular(table)
        self.parts_table = table
        layout.addWidget(table)

    def _build_settings(self, layout: QtWidgets.QVBoxLayout) -> None:
        rule = QtWidgets.QFrame()
        rule.setObjectName('dlRule')
        layout.addWidget(rule)
        layout.addSpacing(4)
        row = QtWidgets.QHBoxLayout()
        row.setContentsMargins(0, 0, 0, 0)
        self.advanced_toggle = Disclosure('Analysis settings')
        row.addWidget(self.advanced_toggle)
        row.addStretch(1)
        layout.addLayout(row)
        self.advanced = QtWidgets.QWidget()
        self.advanced.setObjectName('dlSettings')
        form = QtWidgets.QFormLayout(self.advanced)
        form.setContentsMargins(8, 6, 0, 0)
        form.setVerticalSpacing(6)
        self.output_box = QtWidgets.QComboBox()
        self.reference_box = QtWidgets.QComboBox()
        self.sweep_start = QtWidgets.QLineEdit()
        self.sweep_stop = QtWidgets.QLineEdit()
        self.sweep_points = QtWidgets.QSpinBox()
        self.sweep_points.setRange(3, 5001)
        self.sweep_points.setButtonSymbols(
            QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        sweep = QtWidgets.QHBoxLayout()
        sweep.setSpacing(4)
        for widget in (self.sweep_start, self.sweep_stop,
                       self.sweep_points):
            sweep.addWidget(widget)
        self.seed_box = QtWidgets.QSpinBox()
        self.seed_box.setRange(0, 999999)
        self.seed_box.setButtonSymbols(
            QtWidgets.QAbstractSpinBox.ButtonSymbols.NoButtons)
        self.seed_box.setToolTip('The same seed gives the same result.')
        self.thorough = QtWidgets.QCheckBox('Thorough')
        self.thorough.setToolTip('Search longer and simulate twice the '
                                 'builds.')
        form.addRow('Node measured', self.output_box)
        form.addRow('Relative to', self.reference_box)
        form.addRow('From, to (Hz), points', sweep)
        form.addRow('Seed', self.seed_box)
        form.addRow('', self.thorough)
        self.advanced.setVisible(False)
        self.advanced_toggle.toggled.connect(self.advanced.setVisible)
        layout.addWidget(self.advanced)
        for box in (self.output_box, self.reference_box):
            box.activated.connect(self._advanced_edited)
        for field in (self.sweep_start, self.sweep_stop,
                      self.sweep_points, self.seed_box):
            field.editingFinished.connect(self._advanced_edited)
        self.thorough.toggled.connect(self._thorough_toggled)

    @staticmethod
    def _table_height(table: QtWidgets.QTableWidget, rows: int) -> int:
        """The height at which ``rows`` rows show in full, no more."""
        return (table.horizontalHeader().height() + 2 * table.frameWidth()
                + rows * table.verticalHeader().defaultSectionSize() + 2)

    def _apply_metrics(self) -> None:
        """Every size set from Python, at the current zoom.  The style
        sheet scales itself; these numbers have to be set again."""
        px = theme_utils.zoom_px
        self.steps_frame.setFixedHeight(px(style.STEPS))
        self.readout_row.setFixedHeight(px(style.READOUT))
        self.view_bar.setFixedHeight(px(style.BAR))
        self.charts.setMinimumHeight(px(style.CHART_MIN))
        self.side.setMinimumWidth(px(style.SIDE))
        self.side.setMaximumWidth(px(style.SIDE * 1.6))
        for table in (self.parts_table, self.designs_table):
            table.verticalHeader().setDefaultSectionSize(px(style.ROW))
            table.horizontalHeader().setFixedHeight(px(style.HEADER_ROW))
        self.parts_table.setColumnWidth(0, px(38))
        theme = self._theme
        marks = {'none': theme['faint'], 'done': theme['muted'],
                 'stale': theme['stale'], 'failed': theme['missed'],
                 'running': theme['data']}
        for tab in self.tabs.values():
            tab.mark.setFixedSize(px(14), px(14))
            tab.mark.colours = marks
            tab.mark.update()
        # Buttons and fields take their height from the style sheet: a
        # height set here is forgotten whenever the style is applied anew.
        if self.study is not None:
            self._refresh_parts()
            if 'select' in self._shown:
                chosen = self._shown['select'].get('chosen_by_hand', False)
                self._fill_designs(self._shown['select'])
                self._shown['select']['chosen_by_hand'] = chosen

    # ------------------------------------------------------------------
    #  loading, saving, the model behind the widgets
    # ------------------------------------------------------------------
    def _load(self) -> None:
        problem = flow.scipy_problem()
        if problem:
            self._fail(problem)
            return
        netlist = study_io.find_netlist(self.project_dir, self.stem)
        if netlist is None:
            self._fail('This project has no netlist yet. Convert the '
                       'schematic to Ngspice first, then open Design '
                       'Lab again.')
            return
        try:
            self.deck = read_netlist(netlist)
            saved = study_io.load_study(self.project_dir)
            self.study = study_io.reconcile(
                saved or study_io.default_study(self.deck,
                                                self.project_dir),
                self.deck)
        except (NetlistError, StudyError, ValueError, OSError) as exc:
            self.deck = None
            self._fail('Design Lab cannot use this netlist: %s' % exc)
            return
        if not self.deck.parts:
            self.deck = None
            self._fail('The netlist has no resistor, capacitor or '
                       'inductor with a plain value to vary.')
            return
        self._netlist_stamp = self._stamp()
        self._read_deck()
        self.design.update({name: float(value) for name, value in
                            self.study.get('design', {}).items()})
        self._fill_advanced()
        self._refresh_parts()
        self._refresh_goals()
        self._saved_text = self._as_text()   # nothing to save yet
        self._sync_dirty()
        self._refresh()
        self._timer.start()

    def _read_deck(self) -> None:
        """Take part kinds and schematic values from the netlist."""
        self._kinds = {part.name: part.kind for part in self.deck.parts}
        self._schematic = {part.name: part.value
                           for part in self.deck.parts}
        self.design = dict(self._schematic)

    def _stamp(self):
        """Enough of the netlist file to notice it was written again."""
        try:
            info = os.stat(self.deck.path)
        except OSError:
            return None
        return info.st_mtime_ns, info.st_size

    def _netlist_changed(self) -> bool:
        """Reload if the schematic was converted again while the panel
        was open.  Everything worked out for the old netlist goes: the
        design returns to the schematic's values and no result is kept.
        Returns True when it reloaded."""
        if self.deck is None or self._stamp() == self._netlist_stamp:
            return False
        try:
            deck = read_netlist(self.deck.path)
        except (NetlistError, ValueError, OSError) as exc:
            self._warn(
                'The netlist changed on disk and can no longer be read: '
                '%s' % exc if os.path.isfile(self.deck.path) else
                'The netlist is no longer in the project folder. Convert '
                'the schematic to Ngspice again.')
            return True
        if not deck.parts:
            self._warn('The netlist changed on disk and now has no part '
                       'to vary.')
            return True
        self.deck = deck
        self._netlist_stamp = self._stamp()
        self.study = study_io.reconcile(self.study, deck)
        self._read_deck()
        self._shown.clear()
        self._stale.clear()
        self._before = None
        self._preview = self._preview_data = None
        self.view = 'response'
        self._revision += 1
        self._fill_advanced()
        self._refresh_parts()
        self._refresh_goals()
        self._sync_dirty()
        self._refresh()
        self._say('The netlist changed on disk: it was read again, and '
                  'earlier results were dropped.')
        return True

    def _fill_advanced(self) -> None:
        nodes = self.deck.probes or self.deck.nodes()
        self._filling = True
        for box, items, wanted in (
                (self.output_box, nodes, self.study.get('output', '')),
                (self.reference_box, ['(none)'] + list(nodes),
                 self.study.get('reference') or '(none)')):
            box.clear()
            box.addItems(items)
            box.setCurrentIndex(max(0, box.findText(wanted)))
        sweep = self.study['sweep']
        self.sweep_start.setText('%g' % sweep['start'])
        self.sweep_stop.setText('%g' % sweep['stop'])
        self.sweep_points.setValue(int(sweep['points']))
        self.seed_box.setValue(int(self.study.get('seed', 0)))
        self._filling = False

    def _collect(self) -> Dict[str, Any]:
        """The study as it stands, with the settings fields read in."""
        study = copy.deepcopy(self.study)
        reference = self.reference_box.currentText()
        study['output'] = self.output_box.currentText()
        study['reference'] = '' if reference == '(none)' else reference
        try:
            start = float(self.sweep_start.text())
            stop = float(self.sweep_stop.text())
        except ValueError:
            start = stop = float('nan')
        if not (np.isfinite(start) and np.isfinite(stop)):
            raise StudyError('The frequencies under Analysis settings '
                             'must be numbers.')
        study['sweep'] = {'start': start, 'stop': stop,
                          'points': self.sweep_points.value()}
        study['seed'] = self.seed_box.value()
        study['design'] = dict(self.design)
        return study

    @staticmethod
    def _check(study: Dict[str, Any]) -> None:
        """Raise StudyError if the settings cannot be simulated."""
        study_io.build_sweep(study)
        if study.get('reference') and (
                study['reference'] == study.get('output')):
            raise StudyError('The node measured and the node it is '
                             'relative to are the same. Change one of '
                             'them under Analysis settings.')

    def _goal_form_ok(self) -> bool:
        """Take in what is being typed in the goal form.  False, with
        the reason on show, while it holds something unusable: nothing
        may run or be saved on the value it had before."""
        self._goal_refused = False
        if not self.goal_editor.isHidden():
            self._goal_edited()
        return not self._goal_refused

    def _save(self) -> None:
        if not self._goal_form_ok():
            return
        try:
            study = self._collect()
            self._check(study)
            if study.get('specs'):
                study_io.build_specs(study)
            self.study = study
            path = study_io.save_study(self.project_dir, self.study)
        except StudyError as exc:
            self._say('Not saved: %s' % exc)
            return
        except OSError as exc:
            self._warn('Not saved. The project folder could not be '
                       'written to: %s.' % (exc.strerror or exc))
            return
        self._saved_text = self._as_text()
        self._sync_dirty()
        self._say('Saved with the project: %s' % os.path.relpath(
            path, self.project_dir).replace(os.sep, '/'))

    def _as_text(self) -> str:
        """The study as it would be saved, for comparing with the file."""
        try:
            return json.dumps(self._collect(), sort_keys=True)
        except StudyError:
            return 'not saveable'

    def _sync_dirty(self) -> None:
        """Save is on exactly when the screen differs from the file."""
        self._set_dirty(self._as_text() != self._saved_text)

    def _set_dirty(self, dirty: bool) -> None:
        self._dirty = dirty
        # A trial that is still being simulated is not yet a decision.
        self.save_button.setEnabled(dirty and self.deck is not None
                                    and not self._trial_running)
        self.save_button.setToolTip(
            'Save goals, tolerances and the design in use with the '
            'project.' if dirty else 'Saved with the project.')
        _set(self.save_button, 'attention', 'true' if dirty else 'false')
        self.save_button.updateGeometry()

    def _inputs_changed(self, affects: Optional[List[str]] = None,
                        trial: bool = False) -> None:
        """Something the results depend on was edited.

        ``affects`` names the analyses that depend on what changed (all
        of them unless said otherwise).  Their results stay on screen,
        marked as out of date.
        """
        self._revision += 1
        self._say('')
        self._stale.update(key for key in (affects or _ORDER)
                           if key in self._shown)
        if not trial and self._before is not None:
            # The trial is over: its tolerances are now simply the
            # tolerances, and are no longer marked as a change.
            self._before = None
            self._refresh_parts()
        if affects is None:
            # The exact-value verdict may no longer hold: take the
            # figures down now, not when the new check arrives.
            self._preview = None
            self._refresh_goals()
        self._sync_dirty()
        self._refresh()
        self._timer.start()

    # -- goals ----------------------------------------------------------
    @staticmethod
    def _goal_sentence(spec: Dict[str, Any]) -> str:
        """What a goal demands: its limit, then where: "≤ −20 dB, 49.5–
        50.5 Hz"."""
        sign = '\u2264' if spec['comparison'] == '<=' else '\u2265'
        if spec.get('kind') == 'band_ripple_db':
            sign = 'varies ' + sign
        digits = 0 if float(spec['limit']).is_integer() else 1
        return '%s%s%s, %s' % (sign, style.SPACE,
                               style.db(spec['limit'], digits),
                               style.band(spec['low'], spec.get('high')))

    def _refresh_goals(self) -> None:
        specs = self.study.get('specs', [])
        while self.goals_box.count():
            widget = self.goals_box.takeAt(0).widget()
            if widget is not None:
                # Deletion is deferred; until it happens a row that is
                # merely unlisted would still paint under its successor.
                widget.hide()
                widget.setParent(None)
                widget.deleteLater()
        self._goal_rows = []
        preview = self._preview
        for index, spec in enumerate(specs):
            now, tone = '', ''
            if (preview is not None and preview.known[0]
                    and index < preview.values.shape[1]):
                now = style.db_near(preview.values[0, index],
                                    float(spec['limit']))
                if preview.margins[0, index] < 0:
                    now, tone = now + '  Missed', 'bad'
            row = GoalRow(index, spec.get('name', ''),
                          self._goal_sentence(spec), now, tone)
            if now:
                short = -float(preview.margins[0, index])
                row.now.setToolTip('%s, %s the limit' % (
                    style.db(preview.values[0, index], 4),
                    '%s short of' % style.db(short, 4) if short > 0
                    else '%s inside' % style.db(-short, 4)))
            row.chosen.connect(self._select_goal)
            row.edit_requested.connect(self._edit_goal)
            self.goals_box.addWidget(row)
            self._goal_rows.append(row)
        self.goals_empty.setVisible(not specs)
        # With no goal yet, the one way in is the filled button.
        self.add_goal_button.setVisible(bool(specs))
        if self._goal_index >= len(specs):
            self._goal_index = -1
        if self._goal_index < 0:
            self._goal_refused = False
            self.edit_goal_button.setChecked(False)
        # A form that is open keeps what is being typed in it.
        self._select_goal(self._goal_index, redraw=False,
                          refill=self.goal_editor.isHidden())

    def _select_goal(self, index: int, redraw: bool = True,
                     refill: bool = True) -> None:
        """Select a goal.  The chart emphasises its limit and, if its
        band is narrow, shows that band in detail."""
        specs = self.study.get('specs', []) if self.study else []
        active = 0 <= index < len(specs)
        changed = (index if active else -1) != self._goal_index
        self._goal_index = index if active else -1
        for row in self._goal_rows:
            row.set_selected(row.index == self._goal_index)
        self.edit_goal_button.setVisible(active)
        self.remove_goal_button.setVisible(active)
        if not active:
            self._editor_for = -1
        elif refill or changed or self._editor_for != index:
            spec = specs[index]
            self._goal_refused = False
            self._editor_for = index
            self._filling = True
            self.goal_name.setText(spec.get('name', ''))
            self.goal_side.setCurrentIndex(
                max(0, self.goal_side.findData(spec['comparison'])))
            self.goal_limit.setValue(float(spec['limit']))
            self.goal_low.setText('%g' % spec['low'])
            high = spec.get('high')
            self.goal_high.setText(
                '' if high in (None, '') else '%g' % high)
            self._filling = False
        if redraw and changed:
            self._draw()

    def _edit_goal(self, index: int) -> None:
        self._select_goal(index)
        self.edit_goal_button.setChecked(True)

    def _show_editor(self, shown: bool) -> None:
        if not shown and not self.goal_editor.isHidden():
            self._goal_edited()        # take what was typed, if it can be
            if self._goal_refused:     # it cannot: stay open and say why
                self.edit_goal_button.blockSignals(True)
                self.edit_goal_button.setChecked(True)
                self.edit_goal_button.blockSignals(False)
                return
        self.goal_editor.setVisible(shown and self._goal_index >= 0)
        self.edit_goal_button.setText('Done' if shown else 'Edit')

    def _goal_edited(self, *_args) -> None:
        if self._filling:
            return
        row = self._goal_index
        specs = self.study.get('specs', [])
        if not 0 <= row < len(specs):
            return
        self._goal_refused = True
        try:
            low = float(self.goal_low.text())
            text = self.goal_high.text().strip()
            high = float(text) if text else None
        except ValueError:
            low = high = float('nan')
        if not np.isfinite(low) or (high is not None
                                    and not np.isfinite(high)):
            self._warn('A goal\'s frequencies must be numbers.')
            return
        if high is not None and high <= low:
            self._warn('The end frequency must be above the start '
                       '(%g Hz). Leave it empty to measure at one '
                       'frequency.' % low)
            return
        self._goal_refused = False
        side = self.goal_side.currentData()
        old = specs[row]
        kind = old.get('kind')
        if high is None:
            kind = 'level_db'
        elif kind != 'band_ripple_db' or old.get('high') in (None, ''):
            kind = 'band_max_db' if side == '<=' else 'band_min_db'
        new = dict(old, name=self.goal_name.text().strip() or 'Goal',
                   kind=kind, low=low, high=high, comparison=side,
                   limit=self.goal_limit.value())
        self._warn('')
        if new != old:
            specs[row] = new
            self._refresh_goals()
            self._inputs_changed()

    def _first_goal(self) -> Dict[str, Any]:
        """A goal the circuit as drawn just meets, over the whole sweep:
        somewhere to start from, whatever the circuit is."""
        sweep = self.study['sweep']
        limit = 0.0
        data = self._preview_data
        if data is not None:
            level = data['batch'].magnitude_db(0)[0]
            if np.isfinite(level).any():
                limit = float(np.ceil(2.0 * np.nanmax(level) + 1.0) / 2.0)
        return {'kind': 'band_max_db', 'low': float(sweep['start']),
                'high': float(sweep['stop']), 'comparison': '<=',
                'limit': limit}

    def _add_goal(self, spec: Optional[Dict[str, Any]] = None) -> None:
        if not self.goal_editor.isHidden():
            self._goal_edited()        # what was being typed is kept first
            if self._goal_refused:
                return
        specs = self.study.setdefault('specs', [])
        opened = not isinstance(spec, dict)
        if opened:
            spec = dict(self._first_goal(),
                        name='Goal %d' % (len(specs) + 1))
        specs.append(dict({'scale': 1.0}, **spec))
        self._goal_index = len(specs) - 1
        self._refresh_goals()
        if opened:                   # a new goal opens ready to be edited,
            self.setup_toggle.setChecked(True)     # at its limit
            self.edit_goal_button.setChecked(True)
            self.goal_limit.setFocus()
            self.goal_limit.selectAll()
        self._inputs_changed()

    def _remove_goal(self) -> None:
        row = self._goal_index
        specs = self.study.get('specs', [])
        if 0 <= row < len(specs):
            del specs[row]
            self._goal_index = -1
            self._refresh_goals()
            self._inputs_changed()

    # -- parts ----------------------------------------------------------
    def _value_of(self, row: Dict[str, Any]) -> float:
        """The value a part is simulated at.  A part that does not vary
        keeps the schematic's value, whatever design is in use."""
        name = row['name']
        return (self.design[name] if row.get('vary', True)
                else self._schematic[name])

    def cell_text(self, row: int, column: int) -> str:
        """What a parts cell shows, whichever kind of cell it is."""
        widget = self.parts_table.cellWidget(row, column)
        if widget is not None:
            return widget.text()
        return self.parts_table.item(row, column).text()

    def _refresh_parts(self) -> None:
        self._filling = True
        rows = self.study['parts']
        table = self.parts_table
        chosen = {index.row() for index in
                  table.selectionModel().selectedRows()}
        # The cells that open a list are made once and then kept: a
        # cell made again on every change would flicker under the hand.
        cells = self._cells if table.rowCount() == len(rows) else {}
        for cell in set(self._cells.values()) - set(cells.values()):
            cell.hide()
        table.setRowCount(len(rows))
        right = _Align.AlignRight | _Align.AlignVCenter
        self._cells = {}
        before = self._before          # a tolerance trial, if one is on
        for index, row in enumerate(rows):
            varied = row.get('vary', True)
            tick = QtWidgets.QTableWidgetItem()
            tick.setFlags(_Flag.ItemIsUserCheckable | _Flag.ItemIsEnabled
                          | _Flag.ItemIsSelectable)
            tick.setCheckState(_Checked if varied else _Unchecked)
            table.setItem(index, 0, tick)
            name = row['name']
            for column, text in ((1, name.upper()), (2, engineering(
                    self._value_of(row),
                    study_io.UNITS[self._kinds[name]]))):
                item = QtWidgets.QTableWidgetItem(text)
                if column == 2:
                    item.setTextAlignment(right)
                if not varied:
                    item.setToolTip('Not varied: kept at the schematic '
                                    'value')
                table.setItem(index, column, item)
            for column, field, text, options in (
                    (3, 'series', row.get('series', ''),
                     [(series, series) for series in _SERIES]),
                    (4, 'tolerance', style.tol(row['tolerance']),
                     [(style.tol(grade), grade) for grade in _TOLERANCES])):
                cell = cells.get((index, field))
                if cell is None:
                    blank = QtWidgets.QTableWidgetItem('')
                    blank.setFlags(_Flag.ItemIsEnabled
                                   | _Flag.ItemIsSelectable)
                    table.setItem(index, column, blank)
                    cell = CellButton(index, field)
                    cell.picked.connect(self._cell_picked)
                    table.setCellWidget(index, column, cell)
                cell.setText(text if varied else
                             ('' if field == 'series' else 'Fixed'))
                cell.setEnabled(varied)
                cell.choices = options
                cell.current = row.get(field)
                was = (before['tolerances'][index]
                       if before and field == 'tolerance' else None)
                moved = was is not None and was != row['tolerance']
                _set(cell, 'changed', 'true' if moved else 'false')
                cell.setToolTip('Was %s before the trial' % style.tol(was)
                                if moved else '')
                self._cells[(index, field)] = cell
        table.horizontalHeaderItem(2).setTextAlignment(right)
        header = table.horizontalHeader()
        for column, field in ((3, 'series'), (4, 'tolerance')):
            widest = header.sectionSizeHint(column)
            for index in range(len(rows)):
                cell = self._cells[(index, field)]
                cell.ensurePolished()
                widest = max(widest, cell.sizeHint().width())
            table.setColumnWidth(column, widest + 2)
        shown = min(len(rows), 16)
        table.setFixedHeight(self._table_height(table, shown))
        table.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if len(rows) > shown
            else QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        flags = (QtCore.QItemSelectionModel.SelectionFlag.Select
                 | QtCore.QItemSelectionModel.SelectionFlag.Rows)
        for index in chosen:
            if index < len(rows):
                table.selectionModel().select(
                    table.model().index(index, 0), flags)
        self.reset_button.setVisible(not self._at_schematic())
        self._filling = False
        self._parts_selected()

    def _selected_parts(self) -> List[int]:
        return sorted({index.row() for index in
                       self.parts_table.selectionModel().selectedRows()})

    def _selected_varied(self) -> List[int]:
        """The selected rows a series or a tolerance can be given to."""
        parts = self.study['parts']
        return [row for row in self._selected_parts()
                if parts[row].get('vary', True)]

    def _parts_selected(self) -> None:
        """Say how many rows a choice in a cell will change."""
        if self._filling:
            return
        rows = self._selected_parts()
        self.parts_note.setText(
            '%d of %d selected' % (len(rows), len(self.study['parts']))
            if len(rows) > 1 else '')
        varied = self._selected_varied()
        for (row, _field), cell in self._cells.items():
            cell.heading = ('Apply to %d selected parts' % len(varied)
                            if len(varied) > 1 and row in varied else '')
            if cell.active != (row in rows):
                cell.active = row in rows
                cell.update()

    def _part_ticked(self, item) -> None:
        if self._filling or item.column() != 0:
            return
        self.study['parts'][item.row()]['vary'] = (
            item.checkState() == _Checked)
        self._refresh_parts()
        self._inputs_changed()

    def _cell_picked(self, row: int, field: str, value) -> None:
        """A choice made in a cell goes to every selected row when the
        cell's own row is one of them, as in a spreadsheet or a data
        grid: select, change one, all change."""
        rows = self._selected_varied()
        self._change_parts(rows if row in rows and len(rows) > 1
                           else [row], field, value)

    def _set_selected(self, field: str, value) -> None:
        """Give every selected part this series or tolerance."""
        rows = self._selected_parts()
        if not rows:
            self._say('Select one or more parts in the list first.')
            return
        self._change_parts(rows, field, value)

    def _change_parts(self, rows: List[int], field: str, value) -> None:
        for row in rows:
            if self.study['parts'][row].get('vary', True):
                self.study['parts'][row][field] = value
        self._refresh_parts()
        # A tolerance leaves the exact-value check alone, but every
        # result with builds in it, the ranking of designs included,
        # was worked out for the old one.
        self._inputs_changed(list(_ORDER) if field == 'tolerance'
                             else None)

    def _reset_design(self) -> None:
        self.design = dict(self._schematic)
        self._preview = None
        data = self._shown.get('select')
        if data is not None:           # no design from the list is in use
            data['in_use_cleared'] = True
            self._filling = True
            self.designs_table.clearSelection()
            self.designs_table.setCurrentCell(-1, -1)
            self._filling = False
        self._refresh_parts()
        self._refresh_goals()
        self._inputs_changed(list(_ORDER))

    def _advanced_edited(self, *_args) -> None:
        if self._filling:
            return
        try:                           # the study follows the fields
            study = self._collect()
        except StudyError as exc:
            self._warn(str(exc))
            self._inputs_changed()
            return
        self._warn('')

        def settings(one: Dict[str, Any]) -> Dict[str, Any]:
            return {key: value for key, value in one.items()
                    if key != 'design'}

        if settings(study) == settings(self.study):
            return                     # focus moved on, nothing changed
        self.study = study
        self._inputs_changed()

    def _thorough_toggled(self, _checked: bool) -> None:
        """Earlier results were found with the other amount of work."""
        if not self._filling and self.study is not None:
            self._inputs_changed(list(_ORDER))

    def _varied_rows(self) -> List[Dict[str, Any]]:
        return [row for row in self.study['parts'] if row.get('vary', True)]

    def _off_catalogue(self) -> int:
        """How many varied parts are not a standard value as they stand."""
        count = 0
        for row in self._varied_rows():
            value = self.design[row['name']]
            try:
                table = series_values(row['series'], value / 10, value * 10)
            except ValueError:
                continue
            nearest = table[nearest_index(table, value)]
            count += abs(nearest / value - 1.0) > 1e-6
        return count

    def _at_schematic(self) -> bool:
        return all(abs(self.design[name] / value - 1.0) < 1e-9
                   for name, value in self._schematic.items() if value)

    # ------------------------------------------------------------------
    #  running
    # ------------------------------------------------------------------
    def _start(self, analysis: str) -> bool:
        """Run an analysis.  False if it could not be started."""
        if self.deck is None or (self._job is not None
                                 and self._running != 'preview'):
            return False
        if self._job is None and self._netlist_changed():
            return False
        if not self._goal_form_ok():
            return False
        try:
            study = self._collect()
            if not study_io.varied(study):
                raise StudyError('Tick at least one part to vary.')
            self._check(study)
            study_io.build_specs(study)
            study_io.build_tolerances(study)
            study_io.build_catalogues(study)
        except StudyError as exc:
            self._warn(str(exc))
            return False
        self._warn('')
        self.study = study
        if self._job is not None:     # the quick check of the circuit is
            self._queued = analysis   # still running: go right after it
            return True
        self._launch(analysis, study)
        return True

    def _start_preview(self) -> None:
        """Simulate the design as it stands, for the chart and the goals.
        It needs no goal: the response of any circuit can be looked at."""
        if self.deck is None:
            return
        if self._job is not None:
            self._preview_wanted = True
            return
        if self._netlist_changed():
            return
        try:
            study = self._collect()
            self._check(study)
            if study.get('specs'):
                study_io.build_specs(study)
        except StudyError as exc:
            self._preview = self._preview_data = None
            self._preview_error = str(exc)
            self._refresh_goals()
            self._refresh()
            return
        self._preview_error = ''
        nominal = None
        if not any(row.get('vary', True) for row in study['parts']):
            # Nothing varies: the circuit as drawn can still be simulated
            # once, every part at its schematic value.
            study = copy.deepcopy(study)
            for row in study['parts']:
                row['vary'] = True
            nominal = [self._schematic[row['name']]
                       for row in study['parts']]
        self._launch('preview', study, nominal)

    def _launch(self, analysis: str, study: Dict[str, Any],
                nominal: Optional[List[float]] = None) -> None:
        self._cancel.clear()
        if nominal is None:
            nominal = [self.design[part['name']]
                       for part in study_io.varied(study)]
        job = BackgroundJob(self._work, analysis, study, nominal,
                            self.thorough.isChecked())
        job.succeeded.connect(self._finished)
        job.failed.connect(self._failed_run)
        job.progress.connect(self._progressed)
        job.finished.connect(job.deleteLater)
        _LIVE_JOBS.add(job)          # no Qt parent: held until it is done
        job.finished.connect(lambda job=job: _LIVE_JOBS.discard(job))
        self._job = job
        self._running = analysis
        self._job_revision = self._revision
        if analysis in _ORDER:
            # Nothing the result depends on may change under it.
            self._progress = _RUNNING[analysis]
            self._moved_on = False
            self._say('')
            self.side_body.setEnabled(False)
            self.designs_table.setEnabled(False)
            self.tabs[analysis].set_running(True)
            self._set_dirty(self._dirty)
            self._refresh()
        job.start()

    def _work(self, report, analysis: str, study: Dict[str, Any],
              nominal: List[float], thorough: bool):
        """Runs on the worker thread: no widget may be touched here."""
        def progress(done: int, total: int) -> None:
            report('progress', '%d/%d' % (done, total))
        try:
            return analysis, flow.run(
                analysis, study, self.project_dir, nominal, thorough,
                cancel=self._cancel, progress=progress,
                stage=lambda text: report('stage', text))
        except Cancelled:
            return 'cancelled', None

    def _cancel_run(self) -> None:
        self._cancel.set()
        self._progress = 'Cancelling'
        self._refresh_header()

    def _progressed(self, kind: str, text: str) -> None:
        tab = self.tabs.get(self._running)
        if tab is None or self._running not in _ORDER:
            return
        if self._cancel.is_set():      # the header says "Cancelling"
            return
        if kind == 'stage':
            self._progress, self._staged = text, True
            tab.set_running(True)
        elif kind == 'progress':
            done, _, total = text.partition('/')
            try:
                done, total = int(done), int(total)
            except ValueError:
                return
            tab.set_progress(done, total)
            if not self._staged:
                unit = 'step' if self._running == 'select' else 'build'
                self._progress = '%s, %s %s of %s' % (
                    _RUNNING[self._running], unit, format(done, ','),
                    format(total, ','))
            now = time.monotonic()
            if now - self._progress_shown < 0.12 and done < total:
                return
            self._progress_shown = now
        self._refresh_header()

    def _idle(self) -> str:
        was, self._running, self._job = self._running, '', None
        self._progress, self._staged = '', False
        for tab in self.tabs.values():
            tab.set_running(False)
        self.side_body.setEnabled(True)
        self.designs_table.setEnabled(True)
        self._parts_selected()
        return was

    def _finished(self, outcome) -> None:
        analysis, data = outcome
        was = self._idle()
        moved_on, self._moved_on = self._moved_on, False
        if analysis == 'cancelled':
            self._abandon_trial()
            if was in _ORDER:
                self._say('Cancelled. Earlier results are unchanged.')
        elif self._job_revision != self._revision:
            # The inputs changed while this ran: it answers a question
            # nobody is asking any more.
            self._abandon_trial()
            if analysis == 'preview':
                self._preview_wanted = True
            else:
                self._say('The inputs changed while that ran, so its '
                          'result was dropped.')
        elif analysis == 'preview':
            self._preview = data['checked']
            self._preview_data = data
            self._refresh_goals()
        else:
            self._shown[analysis] = data
            self._stale.discard(analysis)
            self._trial_running = False
            if analysis == 'select':
                self._selection_arrived(data)
            self._say('')
            if moved_on and self.view != analysis:
                self._say('%s: the result is ready.' %
                          dict(_STEPS)[analysis])
            else:
                self.view = analysis
        self._sync_dirty()
        self._refresh()
        if self._queued and analysis != 'cancelled':
            queued, self._queued = self._queued, ''
            self._start(queued)
        elif self._preview_wanted or analysis == 'select':
            self._preview_wanted = False
            self._timer.start()

    def _failed_run(self, message: str) -> None:
        was = self._idle()
        self._queued = ''
        self._abandon_trial()
        if was == 'preview':
            self._preview = None
            self._preview_error = message or 'the simulation failed'
            self._refresh_goals()
        else:
            self._warn('That did not run: %s' % (message
                                                 or 'unknown error'))
        self._refresh()

    # ------------------------------------------------------------------
    #  what the steps, the readout and the button say
    # ------------------------------------------------------------------
    def _say(self, text: str) -> None:
        self.status.setText(text)

    def _warn(self, text: str) -> None:
        self.banner.setText(text)
        self.banner.setVisible(bool(text))

    def _fail(self, message: str) -> None:
        """The project cannot be opened here: say why, offer nothing."""
        self.readout.show_result('Design Lab', 'Cannot open this project',
                                 [], self._theme)
        self._warn(message)
        self.side.setEnabled(False)
        self.save_button.setEnabled(False)
        self.report_button.setEnabled(False)
        self.view_bar.setVisible(False)
        for tab in self.tabs.values():
            tab.setEnabled(False)
        self._draw_message('')

    def _fresh(self, key: str) -> bool:
        return key in self._shown and key not in self._stale

    def _goal_count(self) -> int:
        return len(self.study.get('specs', [])) if self.study else 0

    def _refresh(self) -> None:
        """Bring every derived piece of the panel up to date."""
        if self.study is None:
            return
        if not self._goal_count():     # only the circuit is left to see
            self.view = 'response'
        self._refresh_tabs()
        self._draw()

    def _refresh_tabs(self) -> None:
        goals = self._goal_count()
        preview = self._preview
        state, detail = 'none', ''
        if goals and preview is not None and preview.known[0]:
            met = int((preview.margins[0] >= 0).sum())
            state = 'done' if met == goals else 'failed'
            detail = '%d of %d goals met' % (met, goals)
        elif goals and preview is not None:
            state, detail = 'failed', 'could not be measured'
        elif self._preview_error:
            state, detail = 'failed', 'cannot be checked'
        elif not goals and self._preview_data is not None:
            state, detail = 'done', 'simulated, no goals yet'
        self.tabs['response'].set_state(state, detail)
        for key in _ORDER:
            tab = self.tabs[key]
            tab.setEnabled(goals > 0)
            if not goals:
                tab.set_state('none', 'add a goal to run')
            elif self._running == key:
                tab.set_state('running')
            elif key in self._stale and key in self._shown:
                tab.set_state('stale')
            elif key in self._shown:
                tab.set_state(*self._tab_result(key))
            else:
                tab.set_state('none')
        for key, tab in self.tabs.items():
            tab.set_selected(key == self.view)

    def _tab_result(self, key: str) -> Tuple[str, str]:
        data = self._shown[key]
        if key == 'select':
            return (('done', 'a combination meets every goal')
                    if data['passes']
                    else ('failed', 'no combination meets every goal'))
        if key == 'yield':
            return 'done', '%s of builds pass' % style.rate(
                data['rate'].pass_rate)
        share = data['share']
        return 'done', style.listed(
            [share.names[k].upper() for k in self._leaders(share)])

    def _choose(self, key: str) -> None:
        if not self.tabs[key].isEnabled():
            return
        self.view = key
        # A result that arrives later does not pull the user back.
        self._moved_on = self._running in _ORDER
        self._refresh()

    # -- step 1: standard values ----------------------------------------
    def _signature(self) -> str:
        """Everything a search depends on, as text: the study without
        the design in use, and how long the search was to be."""
        try:
            study = self._collect()
        except StudyError:
            return ''
        study.pop('design', None)
        return json.dumps([study, self.thorough.isChecked()],
                          sort_keys=True)

    def _selection_arrived(self, data: Dict[str, Any]) -> None:
        data['chosen_by_hand'] = False
        data['signature'] = self._signature()
        self._fill_designs(data)
        if data['passes']:
            self._adopt(data['names'],
                        data['ranked'][data['in_use']][0].values)
        # Otherwise the design in use stays: nothing found is better.

    @staticmethod
    def _rounded_row(data: Dict[str, Any]) -> int:
        """Where plain rounding sits in the list of designs, or -1."""
        rounded = data['found'].rounded.indices
        for row, (candidate, _) in enumerate(data['ranked']):
            if candidate.indices == rounded:
                return row
        return -1

    def _fill_designs(self, data: Dict[str, Any]) -> None:
        names, ranked, specs = data['names'], data['ranked'], data['specs']
        checked = data['checked']
        unit = [study_io.UNITS[self._kinds[name]] for name in names]
        # A column for each part whose value differs between the designs,
        # so the designs can be compared down a column.  Parts that are
        # the same in all of them are in the row's tooltip.  With very
        # many differing parts, one cell holds them all.
        values = np.array([candidate.values for candidate, _ in ranked])
        differs = [k for k in range(len(names))
                   if len(ranked) and np.ptp(values[:, k]) > 0]
        columns = len(differs) <= 10
        parts = ([names[k].upper() for k in differs] if columns
                 else ['Values'])
        headers = (['Design', 'Est. pass rate']
                   + [spec.name for spec in specs] + parts + [''])
        table = self.designs_table
        self._filling = True
        table.setColumnCount(len(headers))
        table.setHorizontalHeaderLabels(headers)
        table.setRowCount(len(ranked))
        header = table.horizontalHeader()
        header.setSectionResizeMode(
            QtWidgets.QHeaderView.ResizeMode.ResizeToContents)
        header.setSectionResizeMode(
            len(headers) - 1, QtWidgets.QHeaderView.ResizeMode.Stretch)
        header.setDefaultAlignment(_Align.AlignLeft | _Align.AlignVCenter)
        header.setHighlightSections(False)
        header.setSectionsClickable(False)
        right = _Align.AlignRight | _Align.AlignVCenter
        figures = range(1, len(headers) - 1) if columns else range(
            1, 2 + len(specs))
        for column in figures:
            table.horizontalHeaderItem(column).setTextAlignment(right)
        table.horizontalHeaderItem(1).setToolTip(
            'Estimated from 256 simulated builds%s, for the tolerances '
            'at the time of the search. Simulate builds for the figure '
            'to quote.' % (' on the fast model' if data['on_fast'] else ''))

        def value(candidate, k: int) -> str:
            return engineering(candidate.values[k], unit[k])

        for row, (candidate, rate) in enumerate(ranked):
            everything = ', '.join(
                '%s %s' % (names[k].upper(), value(candidate, k))
                for k in range(len(names)))
            cells = ['%d' % (row + 1), style.pct(rate)]
            cells += [style.db(level) for level in checked.values[row + 1]]
            cells += ([value(candidate, k) for k in differs] if columns
                      else [everything])
            for column, text in enumerate(cells + ['']):
                item = QtWidgets.QTableWidgetItem(text)
                item.setToolTip(everything)
                if column in figures:
                    item.setTextAlignment(right)
                table.setItem(row, column, item)
        header.setFixedHeight(theme_utils.zoom_px(style.HEADER_ROW))
        # A few rows at a time: the chart above keeps most of the room,
        # and in a short window it keeps more of it.
        height = self.height()
        rows = (_DESIGN_ROWS if height >= theme_utils.zoom_px(720)
                else 3 if height >= theme_utils.zoom_px(600) else 2)
        shown = min(len(ranked), rows)
        table.setFixedHeight(self._table_height(table, shown))
        table.setVerticalScrollBarPolicy(
            QtCore.Qt.ScrollBarPolicy.ScrollBarAsNeeded
            if len(ranked) > shown
            else QtCore.Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        if ranked and not data.get('in_use_cleared'):
            table.selectRow(data['in_use'])
        else:
            table.clearSelection()
            table.setCurrentCell(-1, -1)
        self._filling = False

    def _use_selected_design(self) -> None:
        """Another design from the list goes into use, everywhere."""
        data = self._shown.get('select')
        row = self.designs_table.currentRow()
        if (self._filling or data is None
                or not 0 <= row < len(data['ranked'])
                or (row == data['in_use']
                    and not data.get('in_use_cleared'))):
            return
        if not data['passes']:
            # None of them meets the goals: a row can be looked at, but
            # the design in use stays as it is.
            data['in_use'] = row
            self._refresh()
            return
        data['in_use'] = row
        data['in_use_cleared'] = False
        # The list is in use again.  It is up to date again only if it
        # was made for the goals, parts and settings as they are now: a
        # design picked from a list made for other goals is still that.
        if data.get('signature') == self._signature():
            self._stale.discard('select')
        data['chosen_by_hand'] = True
        self._adopt(data['names'], data['ranked'][row][0].values)
        self._inputs_changed(['yield', 'sensitivity'])
        self._say('Design %d is now in use.' % (row + 1))

    def _adopt(self, names, values) -> None:
        for name, value in zip(names, values):
            self.design[name] = float(value)
        self._revision += 1
        self._preview = None          # the goals are checked again
        self._before = None
        self._stale.update(key for key in ('yield', 'sensitivity')
                           if key in self._shown)
        self._set_dirty(True)
        self._refresh_parts()
        self._refresh_goals()

    # -- step 3: causes, and trying the fix ------------------------------
    @staticmethod
    def _leaders(share) -> List[int]:
        """Parts with a real effect: at least a fifth, at most four."""
        ranked = share.ranking()
        strong = [k for k in ranked if share.total_order[k] >= 0.2][:4]
        return strong or ranked[:1]

    def _tighten_plan(self):
        """(row indices, new tolerance) for the leading parts, or None.

        Proposes one percent first, then a tenth of a percent, and never
        a grade finer than the kind of part is commonly sold in.
        """
        data = self._shown.get('sensitivity')
        if not data or 'sensitivity' in self._stale:
            return None
        share = data['share']
        parts = self.study['parts']
        rows = {row['name']: index for index, row in enumerate(parts)}
        wanted = [rows[share.names[k]] for k in self._leaders(share)
                  if share.names[k] in rows]
        for target in (0.01, 0.001):
            loose = [index for index in wanted
                     if parts[index]['tolerance'] > target * 1.01
                     and _FINEST[self._kinds[parts[index]['name']]]
                     <= target * 1.01]
            if loose:
                return loose, target
        return None

    def _try_tighter(self) -> None:
        """Tighten the leading parts and count the builds again.  The
        earlier state is kept, so the change can be compared and undone.
        """
        plan = self._tighten_plan()
        if plan is None or not self._goal_form_ok():
            return
        rows, tolerance = plan
        parts = self.study['parts']
        self._before = {
            'tolerances': [row['tolerance'] for row in parts],
            'shown': {key: self._shown[key]
                      for key in ('yield', 'sensitivity')
                      if key in self._shown},
            'stale': set(self._stale),
            'names': [parts[row]['name'].upper() for row in rows],
            'was': sorted({parts[row]['tolerance'] for row in rows}),
            'now': tolerance}
        for row in rows:
            parts[row]['tolerance'] = tolerance
        self._filling = True           # the comparison is what is wanted
        self.toggles['responses'].setChecked(False)
        self.toggles['compare'].setChecked(True)
        self._filling = False
        self._trial_running = True
        self._refresh_parts()
        self._inputs_changed(['select', 'sensitivity'], trial=True)
        if not self._start('yield'):  # it did not start: put things back
            self._abandon_trial()

    def _abandon_trial(self) -> None:
        if self._trial_running:
            self._undo_trial()

    def _undo_trial(self) -> None:
        before = self._before
        if before is None:
            return
        for row, tolerance in zip(self.study['parts'],
                                  before['tolerances']):
            row['tolerance'] = tolerance
        self._shown.update(before['shown'])
        self._stale = set(before['stale'])
        self._before = None
        self._trial_running = False
        self._revision += 1
        self._refresh_parts()
        self._sync_dirty()            # against the file, not a memory
        self._refresh()

    def _before_rate(self):
        """The pass rate before the tolerance trial, if one is on show."""
        before = self._before
        if (before is None or self._trial_running
                or 'yield' not in before['shown']
                or 'yield' in before['stale']    # no matching baseline
                or 'yield' in self._stale):
            return None
        return before['shown']['yield']['rate']

    # -- the one button --------------------------------------------------
    def _plan_next(self) -> Tuple[str, str]:
        """(label, action) for the single filled button, or ('', '')."""
        if (self.deck is None or self._job is not None
                and self._running != 'preview'):
            return '', ''
        if not self._goal_count():
            return 'Add goal', 'goal'
        if self._why_not():            # the chart area says why
            return '', ''
        view = self.view
        if view in _ORDER and view not in self._shown:
            return _RUN[view], view
        if view in self._stale:
            return _RERUN[view], view
        if view == 'response':
            order = list(_ORDER)
            if not self._off_catalogue() and 'select' not in self._shown:
                order.remove('select')
        else:
            order = _ORDER[_ORDER.index(view) + 1:]
        for key in order:
            if key in self._shown and key in self._stale:
                return _RERUN[key], key
            if key not in self._shown:
                return _RUN[key], key
        plan = self._tighten_plan()
        if plan is not None and view != 'select':
            if (self._fresh('yield') and self._before is None
                    and self._shown['yield']['rate'].pass_rate >= 0.995):
                return '', ''          # every build passes: nothing to fix
            if not self._fresh('yield'):
                # A trial is a comparison: it needs the pass rate for
                # these goals and this design to compare with.
                return (_RERUN if 'yield' in self._shown
                        else _RUN)['yield'], 'yield'
            rows, tolerance = plan
            names = [self.study['parts'][row]['name'].upper()
                     for row in rows]
            return 'Try %s on %s' % (style.tol(tolerance),
                                     style.listed(names)), 'trial'
        return '', ''

    def _why_not(self) -> str:
        """Why no analysis can run on this circuit, or ''."""
        if self._preview_error:
            return self._preview_error
        if not self._varied_rows():    # nothing to search or to vary
            return 'Tick at least one part to vary, in the list of parts.'
        return ''

    def _next_action(self) -> None:
        _, action = self._plan_next()
        if action == 'trial':
            self._try_tighter()
        elif action == 'goal':
            self._add_goal()
        elif action:
            self._start(action)

    # -- the readout ----------------------------------------------------
    def _describe(self, view: str = '') -> Dict[str, Any]:
        """Label, figure, pairs, footnote and tooltip for a view: the
        one on show, unless another is named."""
        view = view or self.view
        if view in _ORDER and view not in self._shown:
            return {'label': dict(_STEPS)[view], 'figure': 'Not run',
                    'pairs': [], 'tip': _ABOUT[view]}
        words = {'select': self._describe_selection,
                 'yield': self._describe_rate,
                 'sensitivity': self._describe_effects}.get(
                     view, self._describe_response)()
        if view in self._stale:
            words['label'] += ', out of date'
            words['tone'] = 'stale'
        return words

    def _describe_response(self) -> Dict[str, Any]:
        goals = self._goal_count()
        preview, data = self._preview, self._preview_data
        if preview is None and self._preview_error:
            return {'label': 'Circuit', 'figure': 'Cannot be checked',
                    'pairs': [], 'error': self._preview_error}
        if not goals:
            pairs = []
            if data is not None:
                level = data['batch'].magnitude_db(0)[0]
                freq = data['batch'].freq
                pairs = [('Sweep', style.band(freq[0], freq[-1])),
                         ('Range', '%s to %s' % (
                             style.number(np.nanmin(level)),
                             style.db(np.nanmax(level))))]
            return {'label': 'Goals', 'figure': 'None yet', 'pairs': pairs,
                    'tip': 'A goal says what the circuit must do, for '
                           'example stay below \u221220 dB from 49.5 Hz '
                           'to 50.5 Hz.'}
        if preview is None:
            return {'label': 'Goals met', 'figure': '\u2026', 'pairs': []}
        if not preview.known[0]:
            reason = self._preview_data['batch'].messages.get(0, '')
            return {
                'label': 'Circuit', 'figure': 'Could not be measured',
                'pairs': [],
                'error': 'Ngspice gave no usable result%s. Check the '
                         'node measured and the node it is relative to, '
                         'under Analysis settings.' % (
                             ': ' + reason if reason else '')}
        met = int((preview.margins[0] >= 0).sum())
        pairs = []
        off = self._off_catalogue()
        if off:
            pairs.append(('Not standard', '%d of %d parts' % (
                off, len(self._varied_rows()))))
        if not self._varied_rows():
            pairs.append(('Varied', 'No part'))
        pairs.append(('Values', 'Schematic' if self._at_schematic()
                      else 'Standard'))
        return {
            'label': 'Goals met', 'figure': '%d of %d' % (met, goals),
            'pairs': pairs,
            'tip': 'With exact part values. Real parts come in standard '
                   'values and vary within a tolerance.'}

    def _describe_selection(self) -> Dict[str, Any]:
        data = self._shown['select']
        found, checked, specs = data['found'], data['checked'], \
            data['specs']
        row = data['in_use'] + 1
        # Quote the goal that tells the story: the one rounding misses
        # by most, or the first when rounding misses none.
        quoted = 0
        if (not checked.passed[0]
                and np.isfinite(checked.margins[0]).any()):
            quoted = int(np.nanargmin(checked.margins[0]))
        spec = specs[quoted]

        def level(index: int) -> str:
            value = checked.values[index, quoted]
            return style.db(value) if np.isfinite(value) else 'No result'

        foot = '%s tested, %s meet every goal%s' % (
            style.count(found.simulated), style.count(len(found.passing)),
            ', fast model' if data['on_fast'] else '')
        if data['passes'] and len(found.passing) == found.simulated:
            foot += ': the goals rule nothing out'
        searched = ('Of %s possible combinations of standard values, %s '
                    'were simulated (seed %d). ' % (
                        style.count(found.combinations),
                        style.count(found.simulated), found.seed))
        if not data['passes']:
            return {
                'label': 'Standard values', 'figure': 'None found',
                'pairs': [('Closest' if row == 1 else 'Design %d' % row,
                           level(row)),
                          ('Limit', style.limit(spec))],
                'foot': foot,
                'tip': '%sNone meets every goal. The closest are '
                       'listed and can be drawn; the design in use is '
                       'unchanged. Try a finer series or Thorough.' % (
                           searched)}
        which = ('chosen by hand from the list'
                 if data.get('chosen_by_hand') else
                 'plain rounding, which passes as often as anything found'
                 if data['in_use'] == self._rounded_row(data) else
                 'the one whose simulated builds passed most often')
        margin = abs(checked.values[row, quoted] - spec.limit)
        return {
            'label': spec.name, 'figure': level(row),
            'pairs': [('Rounded', level(0)), ('Limit', style.limit(spec)),
                      ('Margin', style.db(margin))],
            'foot': foot,
            'tip': '%sThe level shown is for the combination in use, '
                   '%s. Rounded: every part at its nearest standard '
                   'value. A search, not a proof of the best.' % (
                       searched, which)}

    def _describe_rate(self) -> Dict[str, Any]:
        data = self._shown['yield']
        rate, specs = data['rate'], data['specs']
        passes = int(rate.specs.passed.sum())
        low, high = rate.interval
        label = 'Pass all goals' if len(specs) > 1 else 'Pass the goal'
        figure = style.rate(rate.pass_rate)
        pairs = [('95\u202f% interval', style.span(low, high)),
                 ('Builds', '%s of %s' % (style.count(passes),
                                          style.count(rate.builds)))]
        before = self._before_rate()
        if before is not None:
            trial = self._before
            figure = '%s \u2192 %s' % (style.rate(before.pass_rate), figure)
            pairs.insert(1, (
                'Tolerance of %s' % style.listed(trial['names']),
                '%s \u2192 %s' % (
                    ' or '.join(style.tol(v) for v in trial['was']),
                    style.tol(trial['now']))))
        first = rate.specs.margins[:, 0] >= 0
        tip = ('Exactly %.2f\u202f%% of %s builds (%s). %s meet '
               '\u201c%s\u201d; %s of those miss another goal. Every '
               'part varies uniformly within its tolerance.' % (
                   100 * rate.pass_rate, style.count(rate.builds),
                   _INTERVALS.get(rate.method, rate.method),
                   style.count(int(first.sum())),
                   specs[0].name,
                   style.count(int((first & ~rate.specs.passed).sum()))))
        foot = '%s builds, %.1f s, seed %d' % (
            style.count(rate.builds), rate.batch.elapsed, rate.seed)
        if rate.unknown:
            foot += ', %d not simulated and counted as missing' % (
                rate.unknown)
        return {'label': label, 'figure': figure, 'pairs': pairs,
                'foot': foot, 'tip': tip}

    def _describe_effects(self) -> Dict[str, Any]:
        data = self._shown['sensitivity']
        share, spec = data['share'], data['spec']
        names = [share.names[k].upper() for k in self._leaders(share)]
        pairs = [('Goal', spec.name)]
        if (self._tighten_plan() is None
                and 'sensitivity' not in self._stale):
            pairs.append(('Tolerance', 'Already the tightest sold'))
        alone = float(np.clip(share.first_order, 0.0, None).sum())
        return {
            'label': 'Leading parts', 'figure': ', '.join(names),
            'pairs': pairs,
            'foot': '%s builds%s, seed %d, parts alone add to %s' % (
                style.count(share.evaluations),
                ', fast model' if data['on_fast'] else '', share.seed,
                style.pct(alone)),
            'tip': 'The parts with the largest effect on the '
                   'build-to-build variation in \u201c%s\u201d. An '
                   'effect that needs two parts counts for both, so the '
                   'figures need not add to 100\u202f%%. The order of '
                   'parts whose intervals overlap is not settled.' % (
                       spec.name)}

    def _refresh_header(self) -> None:
        """The readout, the buttons, the options bar and the footnote."""
        if self.study is None:
            return
        words = self._describe()
        busy = self._running in _ORDER
        self.readout.show_result(
            words['label'], words['figure'], words.get('pairs', []),
            self._theme, tone=words.get('tone', ''),
            tip=words.get('tip', ''))
        if 'error' in words:           # why the circuit has no figures
            self._warn(words['error'])
            self._explained = True
        elif self._explained:
            self._warn('')
            self._explained = False
        self.foot.setText(words.get('foot', ''))
        text, action = self._plan_next()
        self.next_button.setText(text)
        self.next_button.setToolTip(_ABOUT.get(action, ''))
        self.next_button.setVisible(bool(text) and not busy)
        self.cancel_button.setVisible(busy)
        self.progress_label.setVisible(busy)
        self.progress_label.setText(self._progress + '\u2026' if busy
                                    else '')
        self.undo_button.setVisible(
            not busy and self.view == 'yield'
            and self._before is not None and not self._trial_running)
        self._refresh_bar()
        self._refresh_report()

    def _refresh_bar(self) -> None:
        """Which options and which key belong to the view on show."""
        view = self.view
        shown = view in self._shown
        lines = view == 'response' or (view == 'select' and shown)
        builds = view == 'yield' and shown
        responses = builds and self.toggles['responses'].isChecked()
        narrow = False
        data = self._preview_data
        if (lines or responses) and data is not None and data['specs']:
            narrow = charts.narrow_goal(data['batch'].freq, data['specs'],
                                        self._goal_index) >= 0
        visible = {
            'designs': view == 'select' and shown,
            'compare': (builds and not responses
                        and self._before_rate() is not None),
            'responses': builds,
            'limits': (lines or responses) and self._goal_count() > 0,
            'detail': (lines or responses) and narrow,
            'markers': lines and self._goal_count() > 0,
        }
        for name, toggle in self.toggles.items():
            toggle.setVisible(visible[name])
        self.key.set_entries(self._key(view, responses, self._theme))

    def _key(self, view: str, responses: bool, theme: Dict[str, str]
             ) -> List[Tuple[str, str, str]]:
        """What the marks in a view's chart mean."""
        shown = view in self._shown
        builds = view == 'yield' and shown
        key: List[Tuple[str, str, str]] = []
        if view == 'select' and shown:
            data = self._shown['select']
            name = ('Closest' if not data['passes'] and not data['in_use']
                    else 'Design %d' % (data['in_use'] + 1))
            key = [('line', theme['data'], name),
                   ('dash', theme['muted'], 'Rounded')]
        elif view == 'sensitivity' and shown:
            key = [('box', theme['data_pale'], 'Total, with interactions'),
                   ('box', theme['data'], 'Part alone'),
                   ('whisker', theme['text'],
                    '95\u202f% interval of the total')]
        elif responses:
            key = [('line', theme['data'], 'Median'),
                   ('box', style.mix(theme['surface'], theme['data'], 0.40),
                    'Half of the builds'),
                   ('box', style.mix(theme['surface'], theme['data'], 0.14),
                    '90\u202f% of the builds')]
        elif builds:
            several = len(self._shown['yield']['specs']) > 1
            key = [('box', theme['passes'],
                    'Pass all goals' if several else 'Pass'),
                   ('box', theme['misses'],
                    'Miss a goal' if several else 'Miss')]
        return key

    def _toggled(self, _checked: bool) -> None:
        if self.study is None or self._filling:
            return
        self._draw()

    # ------------------------------------------------------------------
    #  drawing
    # ------------------------------------------------------------------
    def _look(self) -> charts.Look:
        return charts.Look(self._theme, theme_utils.font_scale())

    def _show_chart(self, view: str) -> None:
        """Bring a tab's chart to the front; drawing goes to it."""
        self.figure, self.canvas = self._figures[view], self._canvases[view]
        self.charts.setCurrentWidget(self.canvas)

    def _thaw(self) -> None:
        """Let the next painting of the current chart work out its
        layout.  That doubles the cost of a painting, so it is done once
        per drawing and then switched off again (see ``_painted``)."""
        self.figure.set_layout_engine('constrained')
        self._thawed.add(self.view if self.study is not None
                         else 'response')

    def _painted(self, view: str) -> None:
        """A chart was painted: keep its layout as it now is.  Later
        paintings (a resize in progress, an exposed window) then scale
        the chart instead of laying it out again."""
        if view in self._thawed:
            self._thawed.discard(view)
            figure = self._figures[view]
            try:
                figure.set_layout_engine('none')
            except ValueError:        # Matplotlib before 3.7
                figure.set_layout_engine(None)

    def _after_resize(self) -> None:
        """The size has settled: lay the visible chart out afresh."""
        if self.study is not None:
            self._drawn.pop(self.view, None)
            self._draw()

    def _draw_message(self, text: str) -> None:
        """An empty chart area with one quiet line in the middle."""
        if self.study is None:
            self._drawn.clear()
        self._thaw()
        self._hovers[self.view if self.study is not None
                     else 'response'].watch(
                         charts.message(self.figure, self._look(), text))
        self.canvas.draw_idle()

    def _chart_state(self):
        """Everything the chart depends on.  Equal states, equal charts.

        Only the options the view on show can use are part of it, so an
        option changed on one tab never redraws the chart of another.
        """
        view = self.view
        shown = self._shown.get(view)
        on = {name: toggle.isChecked()
              for name, toggle in self.toggles.items()}
        if view == 'sensitivity' and shown is not None:
            options = ()
        elif view == 'yield' and shown is not None:
            options = ((True, on['limits'], on['detail'],
                        self._goal_index) if on['responses']
                       else (False, on['compare'], self._goal_index))
        else:
            options = (on['limits'], on['detail'], on['markers'],
                       self._goal_index)
        return (
            view, id(shown), view in self._stale,
            shown.get('in_use') if view == 'select' and shown else None,
            id(self._before_rate()) if view == 'yield' else None,
            id(self._preview_data), self._preview is None,
            self._why_not(), self._goal_count(), id(self._theme),
            options)

    def _draw(self) -> None:
        if self.study is None:
            return
        self._refresh_header()
        selecting = self.view == 'select' and 'select' in self._shown
        self.designs_table.setVisible(
            selecting and self.toggles['designs'].isChecked())
        # Building and painting a chart is the costly part of a refresh,
        # and most refreshes change words, not the chart.
        self._show_chart(self.view)
        state = self._chart_state()
        if state == self._drawn.get(self.view):
            return
        self._drawn[self.view] = state
        self._thaw()
        on = {name: toggle.isChecked()
              for name, toggle in self.toggles.items()}
        targets = self._paint(self.figure, self.view, self._look(), on)
        self._hovers[self.view].watch(targets)
        self.canvas.draw_idle()

    def _paint(self, figure, view: str, look: charts.Look,
               on: Dict[str, bool]) -> list:
        """Draw a view's chart on ``figure``, on screen or for the
        report, and return what can be pointed at."""
        stale = view in self._stale
        tag = 'Earlier inputs' if stale else ''
        colour = look.theme['stale'] if stale else ''
        data = self._shown.get(view)
        if view == 'yield' and data is not None:
            targets = self._draw_builds(figure, look, data, on, tag,
                                        colour)
        elif view == 'sensitivity' and data is not None:
            share = data['share']
            targets = charts.effects(
                figure, look, share.names, share.total_order,
                share.first_order, share.total_interval,
                data.get('tolerances'), self._leaders(share),
                data['spec'].name, tag=tag, tag_colour=colour)
        elif view == 'select' and data is not None:
            curves = data['curves']
            level = curves.magnitude_db(0)
            targets = charts.response(
                figure, look, curves.freq,
                [(level[data['in_use'] + 1],
                  'Closest' if not data['passes'] and not data['in_use']
                  else 'Design %d' % (data['in_use'] + 1)),
                 (level[0], 'Rounded')],
                data['specs'], selected=self._goal_index,
                limits=on['limits'], detail=on['detail'],
                markers=on['markers'], tag=tag, tag_colour=colour)
        elif view in _ORDER:           # not run yet: what it will do
            targets = charts.message(figure, look,
                                     self._why_not() or _ABOUT[view])
        elif self._preview_data is None:
            targets = charts.message(
                figure, look,
                '' if self._preview_error else 'Simulating the circuit')
        else:
            preview = self._preview_data
            batch = preview['batch']
            targets = charts.response(
                figure, look, batch.freq,
                [(batch.magnitude_db(0)[0], '')], preview['specs'],
                selected=self._goal_index, limits=on['limits'],
                detail=on['detail'], markers=on['markers'])
        if stale:
            # Out of date: everything drawn steps back, so that it is
            # seen at a glance and not only read in a corner.
            for axes in figure.axes:
                for artist in (list(axes.patches) + list(axes.lines)
                               + list(axes.collections)):
                    alpha = artist.get_alpha()
                    artist.set_alpha(0.5 * (1.0 if alpha is None
                                            else alpha))
        return targets

    def _draw_builds(self, figure, look, data, on, tag, colour
                     ) -> list:
        rate, specs = data['rate'], data['specs']
        result = rate.specs
        if on['responses']:
            levels = rate.batch.magnitude_db(0)[result.known]
            if not len(levels):
                return charts.message(
                    figure, look,
                    'None of the builds could be simulated.')
            return charts.envelope(
                figure, look, rate.batch.freq, levels, specs,
                selected=self._goal_index, limits=on['limits'],
                detail=on['detail'], tag=tag, tag_colour=colour)

        goal = self._goal_index if 0 <= self._goal_index < len(
            specs) else 0
        goal = _goal_with_spread(rate.specs.values, rate.specs.known, goal)

        def panel(one, title=''):
            values = one.specs.values[:, goal]
            known = np.isfinite(values) & one.specs.known
            return {'values': values[known],
                    'passed': one.specs.passed[known], 'title': title,
                    'rate': style.rate(one.pass_rate)}

        before = self._before_rate()
        if before is not None and on['compare']:
            trial = self._before
            panels = [
                panel(before, 'Before, %s' % ' or '.join(
                    style.tol(value) for value in trial['was'])),
                panel(rate, 'After, %s' % style.tol(trial['now']))]
        else:
            panels = [panel(rate)]
        return charts.histogram(figure, look, panels, specs[goal],
                                several=len(specs) > 1, tag=tag,
                                tag_colour=colour)

    # ------------------------------------------------------------------
    #  the report
    # ------------------------------------------------------------------
    def _refresh_report(self) -> None:
        """A report needs a result to report, and a moment of quiet."""
        ready = (self._preview is not None and bool(self._goal_count())
                 and bool(self._preview.known[0])
                 and (self._job is None or self._running == 'preview'))
        self.report_button.setEnabled(ready)
        self.report_button.setToolTip(
            'Save the results as a page to share, and the parts as a '
            'list for ordering, and open the page.' if ready else
            'Needs a goal and a simulated circuit.')

    def _part_rows(self) -> List[Dict[str, Any]]:
        """Every part as it would be bought, for the parts list."""
        rows = []
        for row in self.study['parts']:
            name, varied = row['name'], row.get('vary', True)
            kind = self._kinds[name]
            unit = study_io.UNITS[kind]
            value, drawn = self._value_of(row), self._schematic[name]
            rows.append({
                'name': name.upper(), 'kind': kind,
                'value': '%.6g' % value, 'unit': unit,
                'label': engineering(value, unit),
                'series': row.get('series', '') if varied else '',
                'tolerance': ('%g' % (100 * row['tolerance'])
                              if varied else ''),
                'tolerance_label': (style.tol(row['tolerance'])
                                    if varied else 'Not varied'),
                'schematic': '%.6g' % drawn,
                'schematic_label': engineering(drawn, unit)})
        return rows

    def _picture(self, view: str, theme: Dict[str, str]) -> bytes:
        """A view's chart as a PNG picture, in the report's colours."""
        figure = Figure(figsize=(8.8, 4.0), constrained_layout=True)
        FigureCanvasAgg(figure)
        figure.set_facecolor(theme['surface'])
        self._paint(figure, view, charts.Look(theme), {
            'designs': False, 'compare': True, 'responses': False,
            'limits': True, 'detail': True, 'markers': False})
        stream = io.BytesIO()
        figure.savefig(stream, format='png', dpi=200,
                       facecolor=theme['surface'])
        return stream.getvalue()

    def _report(self, theme: Dict[str, str]) -> report.Report:
        """The results that answer the inputs as they now stand.  One
        that is out of date is named, never shown as if it held."""
        checked, specs = self._preview, self.study['specs']
        goals = []
        for index, spec in enumerate(specs):
            value = checked.values[0, index]
            goals.append((
                spec.get('name') or 'Goal %d' % (index + 1),
                study_io.describe_goal(spec),
                '%s, %s' % (style.db(value), 'met'
                            if checked.margins[0, index] >= 0
                            else 'missed')
                if np.isfinite(value) else 'No result'))
        sections = []
        titles = dict(_STEPS)
        for view in ['response'] + _ORDER:
            if view != 'response' and not self._fresh(view):
                continue
            words = self._describe(view)
            sections.append(report.Section(
                title=titles[view], label=words['label'],
                figure=words['figure'], pairs=words['pairs'],
                note=words.get('tip', ''), foot=words.get('foot', ''),
                chart=self._picture(view, theme),
                key=self._key(view, False, theme)))
        old = [titles[key] for key in _ORDER
               if key in self._shown and key in self._stale]
        warning = ''
        if old:
            warning = ('Left out, because the inputs changed after %s '
                       'ran: %s. Run %s again and make a new report.' % (
                           'it' if len(old) == 1 else 'they',
                           style.listed(old),
                           'it' if len(old) == 1 else 'them'))
        reference = self.study.get('reference')
        sweep = self.study['sweep']
        return report.Report(
            title='%s: Design Lab report' % (
                self.stem or os.path.basename(
                    os.path.normpath(self.project_dir))),
            subtitle='Netlist %s, %s' % (
                self.study['netlist'], time.strftime('%d %B %Y, %H:%M')),
            goals=goals, parts=self._part_rows(), sections=sections,
            warning=warning,
            method='Every figure comes from Ngspice AC analyses of the '
                   'netlist, %d points from %g Hz to %g Hz, measured at '
                   '%s%s, with seed %d. These are simulated builds, not '
                   'measurements of real boards.' % (
                       sweep['points'], sweep['start'], sweep['stop'],
                       self.study['output'],
                       ' relative to %s' % reference if reference else '',
                       self.study['seed']))

    def _make_report(self) -> None:
        """Write the report and the parts list, and open the report."""
        try:
            self.study = self._collect()
            theme = style.palette(False)      # paper is white
            page, _parts = report.save(self.project_dir,
                                       self._report(theme), theme)
        except (StudyError, OSError) as exc:
            self._say('No report: %s' % exc)
            return
        self._say('Saved in %s: %s and %s' % (
            study_io.FOLDER, report.REPORT, report.PARTS))
        QtGui.QDesktopServices.openUrl(QtCore.QUrl.fromLocalFile(page))

    # ------------------------------------------------------------------
    #  Qt events
    # ------------------------------------------------------------------
    def changeEvent(self, event) -> None:
        if event.type() == QtCore.QEvent.Type.PaletteChange:
            theme_utils.defer_restyle(self, self._restyle)
        super().changeEvent(event)

    def _restyle(self, *_args) -> None:
        """Colours and sizes again, after a theme or a zoom change.

        Setting a style sheet makes Qt send this widget a palette change
        of its own, which arrives back here.  So nothing is done unless
        the theme or the zoom really changed: without that check the
        panel restyles and redraws itself for ever.
        """
        theme = style.palette(theme_utils.current_theme_is_dark())
        zoom = theme_utils.current_zoom()
        if (theme, zoom) == self._styled:
            return
        self._styled = (theme, zoom)
        self._theme = theme
        self.setStyleSheet(theme_utils.scale_qss_px(
            style.stylesheet(self._theme), zoom))
        self._apply_metrics()
        if self.study is not None:
            self._refresh_goals()
            self._refresh()
        else:                          # an empty chart still has a colour
            self._draw_message('')

    def minimumSizeHint(self) -> QtCore.QSize:
        """The least the chart and its readout need: the goals and parts
        step aside before the chart is squeezed (see ``_place_side``)."""
        hint = super().minimumSizeHint()
        return QtCore.QSize(min(hint.width(), self._least()),
                            hint.height())

    def _least(self) -> int:
        """The width under which the chart and its readout are cramped."""
        return max(self.work.minimumSizeHint().width(),
                   theme_utils.zoom_px(_WORK_MIN))

    def resizeEvent(self, event) -> None:
        super().resizeEvent(event)
        self._place_side()

    def closeEvent(self, event) -> None:
        """Stop a running analysis before the dock is destroyed."""
        self._timer.stop()
        self._cancel.set()
        job = self._job
        if job is not None:
            job.wait(5000)
        super().closeEvent(event)
