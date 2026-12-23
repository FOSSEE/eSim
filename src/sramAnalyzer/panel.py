"""Project-local SRAM analyzer launched from eSim's Tools menu."""

import json
import csv
from pathlib import Path
import sys
from uuid import uuid4

from PyQt6 import QtCore, QtGui, QtWidgets as W
from configuration import Dialogs
from maker.CosimConfig import ngspice_binary
from .core.grid_summary import caption, summarize
from .core.resolution import screen_resolution
from .core import electrical, transient_evidence
from .core.replay import replay
from .core.export_run import export_run
from .core.measure import inputs, grid_inputs
from .core.assessment import collect, verdict

REFERENCE_CELL = (
    'library/SubcircuitLibrary/SKY130_IP/vsdsram_sky130/vsdsram_sky130.sub'
)


class FitPlot(W.QLabel):
    """Image label that keeps the plot in proportion."""

    def __init__(self):
        super().__init__()
        self.original = QtGui.QPixmap()
        self.setMinimumSize(160, 160)
        self.setSizePolicy(
            W.QSizePolicy.Policy.Ignored, W.QSizePolicy.Policy.Ignored
        )
        self.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)

    def set_plot(self, pixmap):
        """Show a new plot."""
        self.original = pixmap
        self.fit()

    def clear(self):
        """Remove the plot."""
        self.original = QtGui.QPixmap()
        super().clear()

    def fit(self):
        """Scale the plot to the label."""
        if not self.original.isNull():
            self.setPixmap(
                self.original.scaled(
                    self.contentsRect().size(),
                    QtCore.Qt.AspectRatioMode.KeepAspectRatio,
                    QtCore.Qt.TransformationMode.SmoothTransformation,
                )
            )

    def resizeEvent(self, event):
        """Rescale the plot with the window."""
        super().resizeEvent(event)
        self.fit()


class Analyzer(W.QDialog):
    """Dialog that runs the analysis and shows its results."""

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.setWindowTitle('SRAM Stability Analyzer')
        available = self.screen().availableGeometry()
        self.resize(
            min(1080, available.width() - 40),
            min(720, available.height() - 60),
        )
        self.project = Path(project)
        self.home = Path(__file__).resolve().parents[2]
        self.results = self.project / 'SRAM_Analysis'
        self.folder = None
        self.process = None
        self.config = self.results / 'settings.json'
        self.source = W.QLineEdit(str(self.home / REFERENCE_CELL))
        self.mode = W.QComboBox()
        self.mode.addItems(['Read', 'Hold'])
        self.variant = W.QComboBox()
        self.variant.addItem('Reference 6T cell', 'reference')
        self.variant.addItem(
            'Asymmetric cell (Q pull-down width 0.48 µm)', 'wide_q'
        )
        self.vdd = W.QComboBox()
        self.vdd.addItems(['1.8', '1.65'])
        self.vdd.setEditable(True)
        self.vdd.setToolTip(
            'Exploratory range 0.5–1.95 V; whole millivolts. No guaranteed'
            ' SRAM operating range.'
        )
        self.temp = W.QComboBox()
        self.temp.addItems(['27', '0', '70', '-40', '85', '125'])
        self.temp.setEditable(True)
        self.temp.setToolTip(
            'Exploratory range -40–125 °C, whole degrees. Temperature'
            ' qualification is not established.'
        )
        self.step = W.QComboBox()
        self.step.addItems(['250', '500', '1000'])
        self.inputs = W.QWidget()
        form = W.QFormLayout(self.inputs)
        select = W.QPushButton('Browse…')
        select.clicked.connect(self.pick_cell)
        row = W.QHBoxLayout()
        row.addWidget(self.source)
        row.addWidget(select)
        form.addRow('6T reference subcircuit', row)
        for name, control in [
            ('Operating mode', self.mode),
            ('Cell', self.variant),
            ('Supply (V)', self.vdd),
            ('Temperature (°C)', self.temp),
            ('Sweep step (µV)', self.step),
        ]:
            form.addRow(name, control)
        self.grid_voltages = W.QLineEdit('1.65,1.8', self)
        self.grid_temperatures = W.QLineEdit('27,70', self)
        self.grid_voltages.hide()
        self.grid_temperatures.hide()
        help_text = W.QLabel(
            '6T reference topology only. Editable V/T inputs are exploratory. '
            'Choose grid conditions when you click Run V/T grid.'
        )
        help_text.setWordWrap(True)
        form.addRow(help_text)
        self.step.setToolTip(
            'Voltage sampling increment. Use the same step for comparisons;'
            ' smaller increments sample more finely.'
        )
        self.status = W.QLabel()
        self.grid_status = W.QLabel()
        self.grid_status.setWordWrap(True)
        self.grid_status.hide()
        self.status.setWordWrap(True)
        self.graph = FitPlot()
        self.graph.setAlignment(QtCore.Qt.AlignmentFlag.AlignCenter)
        self.run_button = W.QPushButton('Analyze')
        self.grid_button = W.QPushButton('Run V/T grid')
        self.grid_button.setToolTip(
            'Choose grid voltages and temperatures, then run their'
            ' combinations.'
        )
        self.cases = W.QComboBox()
        self.cases.hide()
        self.cases.currentIndexChanged.connect(self.show_case)
        self.cancel_button = W.QPushButton('Cancel run')
        self.export_button = W.QPushButton('Export results…')
        self.run_button.clicked.connect(self.start)
        self.grid_button.clicked.connect(self.configure_grid)
        self.cancel_button.clicked.connect(self.cancel)
        self.export_button.clicked.connect(self.export)
        self.cancel_button.setEnabled(False)
        self.export_button.setEnabled(False)
        actions = W.QHBoxLayout()
        for button in (
            self.run_button,
            self.grid_button,
            self.cancel_button,
            self.export_button,
        ):
            actions.addWidget(button)
        self.tabs = W.QTabWidget()
        setup = W.QWidget()
        setup_layout = W.QVBoxLayout(setup)
        setup_scroll = W.QScrollArea()
        setup_scroll.setWidgetResizable(True)
        setup_scroll.setWidget(self.inputs)
        setup_layout.addWidget(setup_scroll)
        setup_layout.addLayout(actions)
        setup_layout.addWidget(self.cases)
        self.tabs.addTab(setup, 'Setup')
        results = W.QWidget()
        result_layout = W.QVBoxLayout(results)
        target_row = W.QHBoxLayout()
        target_row.addWidget(W.QLabel('Required geometric margin (mV)'))
        self.target = W.QDoubleSpinBox()
        self.target.setRange(0, 1950)
        self.target.setDecimals(3)
        self.target.setSpecialValueText('Not specified')
        self.target.setToolTip(
            'Your design requirement. No universal SRAM threshold is assumed.'
            ' Zero means unspecified.'
        )
        target_row.addWidget(self.target)
        target_row.addStretch()
        self.result_export = W.QPushButton("Export results…")
        self.result_export.setEnabled(False)
        self.result_export.clicked.connect(self.export)
        target_row.addWidget(self.result_export)
        result_layout.addLayout(target_row)
        self.decision = W.QLabel(
            'Run an analysis or a V/T grid to compare conditions.'
        )
        self.decision.setWordWrap(True)
        result_layout.addWidget(self.decision)
        meaning = W.QLabel(
            'Target comparison uses calculated butterfly geometry. Electrical'
            ' stability is verified only to the scope of matching evidence.'
            ' Untested conditions between grid points remain unverified.'
        )
        meaning.setWordWrap(True)
        result_layout.addWidget(meaning)
        body = W.QHBoxLayout()
        self.table = W.QTableWidget(0, 4)
        self.table.setHorizontalHeaderLabels(
            ['Condition', 'Margin (mV)', 'Assessment', 'Evidence']
        )
        self.table.setEditTriggers(
            W.QAbstractItemView.EditTrigger.NoEditTriggers
        )
        self.table.setSelectionBehavior(
            W.QAbstractItemView.SelectionBehavior.SelectRows
        )
        self.table.setSelectionMode(
            W.QAbstractItemView.SelectionMode.SingleSelection
        )
        self.table.verticalHeader().hide()
        self.table.horizontalHeader().setSectionResizeMode(
            W.QHeaderView.ResizeMode.Stretch
        )
        self.table.verticalHeader().setSectionResizeMode(
            W.QHeaderView.ResizeMode.ResizeToContents
        )
        self.table.setWordWrap(True)
        self.table.setMaximumWidth(590)
        self.table.cellClicked.connect(self.select_condition)
        body.addWidget(self.table, 1)
        body.addWidget(self.graph, 1)
        result_layout.addLayout(body, 1)
        self.details = W.QTextBrowser()
        self.details.setMaximumHeight(115)
        result_layout.addWidget(self.details)
        self.tabs.addTab(results, 'Results')
        guide = W.QTextBrowser()
        guide.setHtml(
            '<h2>How to assess the tested operating conditions</h2><p><b>1.'
            ' Choose a requirement.</b> Enter the minimum geometric noise'
            ' margin required by your design, in mV. There is no universal'
            ' pass threshold. Leave it unspecified until a requirement is'
            ' chosen.</p><p><b>2. Run a V/T grid.</b> Each table row'
            ' represents one simulated supply/temperature combination. Its'
            ' margin is the weaker of the two stored states. Select a row to'
            ' inspect its butterfly plot.</p><p><b>3. Compare the calculated'
            ' margins.</b> Green means the geometric lower bound meets your'
            ' target. Red means even the geometric upper bound is below it.'
            ' Amber means a target is missing, the comparison is unresolved,'
            ' or the result is diagnostic only.</p><p><b>4. Check the'
            ' evidence.</b> A positive butterfly margin alone does not'
            ' establish electrical stability. Archived cross-checks apply only'
            ' to their stated circuit, conditions, noise levels and'
            ' observation scope. Geometry-only rows still need electrical'
            ' validation. Hold remains diagnostic-only under the accepted'
            ' limitation.</p><p><b>Practical decision.</b> Use the weakest'
            ' tested point to identify where a design needs more margin or'
            ' further electrical checks. A point below your target fails that'
            ' geometric design requirement; it does not by itself prove that'
            ' the cell flips during operation. Conditions between the sampled'
            ' points remain unverified.</p><p>The export includes an'
            ' operating_conditions.csv table with your target, margins and'
            ' evidence labels.</p>'
        )
        self.tabs.addTab(guide, 'How to decide')
        self.evidence_rows = []
        self.target.valueChanged.connect(self.refresh_assessment)
        outer = W.QVBoxLayout(self)
        outer.addWidget(self.tabs)
        # These labels only hold text; the details box shows it.
        self.status.hide()
        self.grid_status.hide()
        self.status.setParent(self)
        self.grid_status.setParent(self)
        self.status.hide()
        self.grid_status.hide()
        self.restore()

    def restore(self):
        """Load the inputs that were last used in this project."""
        if not self.config.is_file():
            return
        try:
            cfg = json.loads(self.config.read_text())
            self.mode.setCurrentText(cfg['mode'].title())
            self.variant.setCurrentIndex(
                max(0, self.variant.findData(cfg['variant']))
            )
            for widget, key in [
                (self.vdd, 'vdd'),
                (self.temp, 'temperature'),
                (self.step, 'step_uv'),
            ]:
                widget.setCurrentText(str(cfg[key]))
            self.target.setValue(cfg.get('target_mv', 0))
            self.grid_voltages.setText(cfg.get('grid_voltages', '1.65,1.8'))
            self.grid_temperatures.setText(
                cfg.get('grid_temperatures', '27,70')
            )
            if cfg.get('source'):
                saved = Path(cfg['source'])
                self.source.setText(
                    str(saved if saved.is_absolute() else self.project / saved)
                )
            # Only the inputs are restored; earlier results stay on disk.
        except (OSError, ValueError, KeyError) as exc:
            self.status.setText(
                'Cannot restore the saved analysis. ' + str(exc)
            )

    def pick_cell(self):
        """Let the user choose a cell file."""
        name, _ = W.QFileDialog.getOpenFileName(
            self,
            'Select the reference 6T subcircuit',
            str(self.project),
            'Subcircuits (*.sub *.cir *.spice)',
        )
        if name:
            self.source.setText(name)

    def configure_grid(self):
        """Ask for the grid supplies and temperatures, then run them."""
        if self.process is not None:
            return
        dialog = W.QDialog(self)
        dialog.setWindowTitle('V/T grid settings')
        form = W.QFormLayout(dialog)
        voltages = W.QLineEdit(self.grid_voltages.text())
        temperatures = W.QLineEdit(self.grid_temperatures.text())
        voltages.setObjectName('grid_voltages')
        temperatures.setObjectName('grid_temperatures')
        form.addRow('Supplies (V)', voltages)
        form.addRow('Temperatures (°C)', temperatures)
        note = W.QLabel(
            'Comma-separated values; every combination runs (maximum'
            ' 25).\nExploratory inputs: 0.5–1.95 V, whole mV; -40–125 °C,'
            ' whole degrees.'
        )
        note.setWordWrap(True)
        form.addRow(note)
        error = W.QLabel()
        error.setWordWrap(True)
        form.addRow(error)
        buttons = W.QDialogButtonBox(
            W.QDialogButtonBox.StandardButton.Ok
            | W.QDialogButtonBox.StandardButton.Cancel
        )
        buttons.button(W.QDialogButtonBox.StandardButton.Ok).setText(
            'Run grid'
        )
        form.addRow(buttons)

        def accept():
            """Close the dialog if the grid inputs are valid."""
            try:
                grid_inputs(
                    voltages.text(),
                    temperatures.text(),
                    dict(
                        mode=self.mode.currentText().lower(),
                        variant=self.variant.currentData(),
                        step_uv=int(self.step.currentText()),
                    ),
                )
            except ValueError as exc:
                error.setText(str(exc))
                return
            dialog.accept()

        buttons.accepted.connect(accept)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() == W.QDialog.DialogCode.Accepted:
            self.grid_voltages.setText(voltages.text())
            self.grid_temperatures.setText(temperatures.text())
            self.start(grid=True)
        dialog.deleteLater()

    def start(self, checked=False, grid=False):
        """Check the inputs and start the simulation process."""
        if self.process is not None:
            return
        try:
            source = Path(self.source.text()).resolve(strict=True)
            executable = Path(ngspice_binary()).resolve(strict=True)
            self.results.mkdir(exist_ok=True)
            self.folder = self.results / ('run_' + uuid4().hex)
            cfg = dict(
                mode=self.mode.currentText().lower(),
                variant=self.variant.currentData(),
                vdd=float(self.vdd.currentText()),
                temperature=int(self.temp.currentText()),
                step_uv=int(self.step.currentText()),
                run=self.folder.name,
            )
            inputs(cfg)
            if grid:
                grid_inputs(
                    self.grid_voltages.text(),
                    self.grid_temperatures.text(),
                    cfg,
                )
            cfg.update(
                grid_voltages=self.grid_voltages.text(),
                grid_temperatures=self.grid_temperatures.text(),
                target_mv=self.target.value(),
            )
            if source.is_relative_to(self.project):
                cfg['source'] = str(source.relative_to(self.project))
            elif source != self.home / REFERENCE_CELL:
                cfg['source'] = str(source)
            tmp = self.config.with_suffix('.' + uuid4().hex + '.tmp')
            tmp.write_text(json.dumps(cfg, indent=2))
            tmp.replace(self.config)
            args = [
                str(Path(__file__).parent / 'core/measure.py'),
                '--folder',
                str(self.folder),
                '--installation',
                str(self.home),
                '--executable',
                str(executable),
                '--source',
                str(source),
            ]
            for key in ('mode', 'variant', 'vdd', 'temperature', 'step_uv'):
                args.extend(['--' + key.replace('_', '-'), str(cfg[key])])
            if grid:
                args.extend([
                    '--grid',
                    '--grid-voltages=' + cfg['grid_voltages'],
                    '--grid-temperatures=' + cfg['grid_temperatures'],
                ])
            self.process = QtCore.QProcess(self)
            self.process.setProcessChannelMode(
                QtCore.QProcess.ProcessChannelMode.MergedChannels
            )
            self.process.readyReadStandardOutput.connect(self.progress)
            self.process.finished.connect(self.finished)
            self.process.errorOccurred.connect(self.process_error)
            self.inputs.setEnabled(False)
            self.run_button.setEnabled(False)
            self.grid_button.setEnabled(False)
            self.cases.hide()
            self.grid_status.hide()
            self.export_button.setEnabled(False)
            self.result_export.setEnabled(False)
            self.cancel_button.setEnabled(True)
            self.evidence_rows = []
            self.refresh_assessment()
            self.status.setText('Starting analysis…')
            self.decision.setText('Analysis running…')
            self.details.setPlainText('Analysis running…')
            self.tabs.setCurrentIndex(1)
            self.graph.clear()
            self.process.start(sys.executable, ['-B', *args])
        except (OSError, ValueError) as exc:
            self.status.setText(str(exc))
            self.details.setPlainText(str(exc))
            self.tabs.setCurrentIndex(1)

    def progress(self):
        """Show the latest line from the process."""
        if self.process:
            text = (
                bytes(self.process.readAllStandardOutput())
                .decode(errors='replace')
                .strip()
            )
            if text:
                self.status.setText(text.splitlines()[-1])
                self.details.setPlainText(self.status.text())

    def process_error(self, error):
        """Report a process that could not start."""
        if (
            self.process
            and error == QtCore.QProcess.ProcessError.FailedToStart
        ):
            self.status.setText(self.process.errorString())
            self.details.setPlainText(self.status.text())
            self.finished()

    def cancel(self):
        """Ask the running process to stop."""
        if self.process:
            # A click may arrive before the worker has made its run directory.
            if self.folder.is_dir():
                (self.folder / 'CANCEL').touch()
            else:
                QtCore.QTimer.singleShot(100, self.cancel)
            self.status.setText('Cancelling…')
            self.details.setPlainText('Cancelling…')

    def closeEvent(self, event):
        """Cancel a running analysis before closing."""
        if self.process:
            self.cancel()
            event.ignore()
        else:
            super().closeEvent(event)

    def reject(self):
        """Cancel a running analysis before closing with Escape."""
        if self.process:
            self.cancel()
        else:
            super().reject()

    def finished(self, *args):
        """Reset the buttons and show the result."""
        if self.process:
            self.process.deleteLater()
        self.process = None
        self.inputs.setEnabled(True)
        self.run_button.setEnabled(True)
        self.grid_button.setEnabled(True)
        self.cancel_button.setEnabled(False)
        self.show_result()

    def show_result(self):
        """Load the finished run into the results tab."""
        self.cases.blockSignals(True)
        self.cases.clear()
        self.cases.blockSignals(False)
        grid = self.folder / 'grid.json'
        self.grid_status.hide()
        if grid.is_file():
            rows = json.loads(grid.read_text())
            try:
                summary = summarize(self.folder, rows)
                for row in rows:
                    if row['execution'] == 'succeeded':
                        replay(self.folder / row['case'])
                self.grid_status.setText(
                    caption(summary)
                    + ' This is the minimum among completed tested cases, not'
                    ' a design pass/fail verdict. See the selected case'
                    ' below.'
                )
            except (OSError, ValueError, KeyError) as exc:
                self.grid_status.setText(
                    'Grid minimum unavailable. ' + str(exc)
                )
            self.grid_status.hide()
            self.cases.blockSignals(True)
            for r in rows:
                self.cases.addItem(
                    r['label'] + ' — ' + r['execution'], r['case']
                )
            self.cases.blockSignals(False)
            self.cases.setVisible(True)
        else:
            self.cases.hide()
        self.evidence_rows = collect(self.folder, self.target.value())
        self.refresh_assessment()
        self.show_case()
        self.tabs.setCurrentIndex(1)

    def show_case(self, *args):
        """Show the plot and details of the selected case."""
        folder = self.folder
        if not folder:
            return
        if self.cases.count():
            folder = folder / Path(self.cases.currentData()).name
        self.graph.clear()
        self.export_button.setEnabled((self.folder / 'status.json').is_file())
        try:
            state = json.loads((folder / 'status.json').read_text())
            if state['execution'] != 'succeeded':
                quality = state.get('data_quality', 'unrecorded')
                self.status.setText(
                    f"Data quality: {quality}. "
                    + state.get('error', state['execution'])
                )
                self.details.setPlainText(self.status.text())
                return
            result = json.loads((folder / 'result.json').read_text())
            replay(folder)
            settings = json.loads((folder / 'settings.json').read_text())
            screen = screen_resolution(result, settings['step_uv'])
            note = (
                ' Lower bound is within one sweep increment; near-zero margin'
                ' unresolved.'
                if screen['resolution_screen'] == 'at_or_below_one_step'
                else ''
            )
            labels = [
                f"{v['state_side'].replace('_', ' ').upper()} "
                f" {1000*v['side_lower_v']:.3f} mV"
                for v in result['lobes']
            ]
            candidates = ', '.join(
                x.replace('_', ' ').upper()
                for x in result['limiting_state_candidates']
            )
            record = electrical.match(folder)
            domain = (
                'DIAGNOSTIC ONLY: access VGS is outside the documented model'
                ' range; physical accuracy is unverified.'
                if result['model_domain_status'] == 'outside_documented_range'
                else (
                    'Terminal-voltage screen passed. Temperature qualification'
                    ' and silicon performance are not established.'
                )
            )
            evidence = (
                'Independent electrical cross-check: matched archived'
                ' evidence. '
                if record['status'] == 'matched_archived_endpoints'
                else (
                    'Independent electrical cross-check: unavailable for this'
                    ' exact configuration and source identity. '
                )
            )
            transient = transient_evidence.match(folder)
            if transient:
                evidence = transient_evidence.caption(transient)
            self.status.setText(
                f"Selected case: {settings['mode'].title()},"
                f" {settings['vdd']:g} V, {settings['temperature']} °C,"
                f" {settings['step_uv']} µV step.\nLimiting butterfly square:"
                f" {1000*result['limiting_lower_v']:.3f} mV"
                f" ({candidates}).\nButterfly square sides: "
                + ', '.join(labels)
                + '. Smaller margin limits the two-state comparison.\n'
                + domain
                + note
                + '\nSimulation completed; saved geometry replay verified. '
                + evidence
            )
            self.status.setToolTip(electrical.caption(record))
            pixmap = QtGui.QPixmap(str(folder / 'butterfly.png'))
            self.graph.set_plot(pixmap)
            QtCore.QTimer.singleShot(0, self.graph.fit)
            self.details.setPlainText(
                self.status.text()
                + "\n"
                + (
                    electrical.caption(record)
                    if record["status"] == "matched_archived_endpoints"
                    else ""
                )
            )
            self.export_button.setEnabled(True)
            self.result_export.setEnabled(True)
        except (OSError, ValueError, KeyError) as exc:
            self.status.setText('Cannot read the run result. ' + str(exc))
            self.details.setPlainText(self.status.text())

    def select_condition(self, row, column):
        """Show the case of the clicked table row."""
        if self.cases.count():
            self.cases.setCurrentIndex(row)

    def refresh_assessment(self, *args):
        """Update the table for the current target margin."""
        self.table.setRowCount(len(self.evidence_rows))
        counts = {}
        for i, row in enumerate(self.evidence_rows):
            if 'result' in row:
                row['assessment'] = verdict(
                    row['result'], row['settings'], self.target.value()
                )
            assessment = row['assessment']
            counts[assessment] = counts.get(assessment, 0) + 1
            values = [
                row['condition'],
                '—' if row['margin_mv'] is None else f"{row['margin_mv']:.3f}",
                assessment,
                row['evidence'],
            ]
            color = (
                '#d9f0df'
                if assessment == 'Meets geometric target'
                else (
                    '#f9dcdc'
                    if assessment == 'Below geometric target'
                    else '#fff0c2'
                )
            )
            for j, value in enumerate(values):
                item = W.QTableWidgetItem(value)
                item.setBackground(QtGui.QColor(color))
                item.setForeground(QtGui.QColor('#17212b'))
                item.setToolTip(
                    row.get('reason')
                    or transient_evidence.caption(row.get('transient_test'))
                    or (
                        'Target assessment is geometric; see evidence details'
                        ' for electrical validation.'
                    )
                )
                self.table.setItem(i, j, item)
        valid = [r for r in self.evidence_rows if r['margin_mv'] is not None]
        if not valid:
            self.decision.setText(
                'No verified geometric margin available. Review the run'
                ' details.'
            )
            return
        weakest = min(valid, key=lambda r: r['margin_mv'])
        prefix = (
            f"{len(valid)}/{len(self.evidence_rows)} conditions extracted."
            f" Weakest computed margin: {weakest['margin_mv']:.3f} mV at"
            f" {weakest['condition']}. "
        )
        if self.target.value() == 0:
            message = (
                'Set your required margin to assess the tested conditions.'
            )
        else:
            message = (
                '; '.join(f'{n} {key.lower()}' for key, n in counts.items())
                + '.'
            )
        self.decision.setText(prefix + message)

    def export(self):
        """Copy the run and its table to a folder."""
        target = W.QFileDialog.getExistingDirectory(
            self, 'Export the complete run to a folder', str(self.project)
        )
        if target:
            try:
                parent = Path(target).resolve()
                if parent.is_relative_to(self.folder.resolve()):
                    raise ValueError('Select a folder outside the source run.')
                dest = export_run(self.folder, parent)
                rows = collect(dest, self.target.value())
                with (dest / 'operating_conditions.csv').open(
                    'w', newline='', encoding='utf-8-sig'
                ) as stream:
                    writer = csv.writer(stream)
                    writer.writerow([
                        'Condition',
                        'Geometric margin (mV)',
                        'User target (mV; 0=unset)',
                        'Geometric assessment',
                        'Evidence',
                    ])
                    for row in rows:
                        writer.writerow([
                            row['condition'],
                            row['margin_mv'],
                            self.target.value(),
                            row['assessment'],
                            row['evidence'],
                        ])
                (dest / 'transient_test_evidence.json').write_text(
                    json.dumps(
                        [r.get('transient_test') for r in rows], indent=2
                    ),
                    encoding='utf-8',
                )
                self.status.setText('Exported to ' + str(dest))
                self.details.setPlainText(self.status.text())
            except (ValueError, OSError) as exc:
                self.status.setText(str(exc))
                self.details.setPlainText(str(exc))


def open_analyzer(window):
    """Open the analyzer for the current eSim project."""
    project = window.obj_appconfig.current_project.get('ProjectName')
    if not project or not Path(project).is_dir():
        Dialogs.information(
            window, 'SRAM Stability Analyzer', 'Open an eSim project first.'
        )
        return
    project = Path(project).resolve()
    dialogs = getattr(window, '_sram_analyzers', None)
    if dialogs is None:
        dialogs = window._sram_analyzers = {}
    dialog = dialogs.get(project)
    if dialog is None:
        dialog = Analyzer(project, window)
        dialog.setWindowTitle(f'SRAM Stability Analyzer — {project.name}')
        dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
        dialogs[project] = dialog
        dialog.destroyed.connect(lambda: dialogs.pop(project, None))
    dialog.show()
    dialog.raise_()
    dialog.activateWindow()
