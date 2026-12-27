"""Read-only exact-fixture topology preview and explicit saved-result loading.

This is an in-app topology view, not a KiCad editor or generic schematic renderer.
It grants no export authority and never modifies a schematic.
"""


def extend_panel(window, panel):
    from PyQt6 import QtCore, QtGui, QtWidgets
    from MacOS.build8_candidate.divider import verify_divider_result
    from MacOS.circuit_candidate.analyses import DCSweep
    layout = panel.widget().layout()
    label = QtWidgets.QLabel('Reviewed Divider only. In-app viewing is read-only.\n'
        'KiCad schematic editing and Save As are disabled pending saved-file qualification.\n'
        'Only DC sweep is enabled. Export and simulation each have a one-use session budget.')
    label.setWordWrap(True);layout.insertWidget(1, label)
    panel.editor_button.setToolTip('Disabled: external schematic editing / Save As is not qualified')
    preview = QtWidgets.QPushButton('View reviewed Divider (read-only)')
    saved = QtWidgets.QPushButton('Open saved Divider results')
    layout.insertWidget(2, preview);layout.insertWidget(3, saved)
    panel.preview_button = preview;panel.saved_results_button = saved
    def show_preview():
        try:
            panel.workflow.schematics.schematic()  # Current owned project + exact reviewed bytes.
            dialog = QtWidgets.QDialog(window);dialog.setAttribute(QtCore.Qt.WidgetAttribute.WA_DeleteOnClose)
            dialog.setObjectName('readOnlyDividerPreview');dialog.setWindowTitle('Reviewed Divider — read-only topology preview')
            box = QtWidgets.QVBoxLayout(dialog)
            box.addWidget(QtWidgets.QLabel('Topology of the verified KiCad Divider fixture.\n'
                'V1 = 5 V DC; R1 = R2 = 1 kΩ; V(out) = V(in)/2.\n'
                'This preview provides no schematic editing or Save As.'))
            scene = QtWidgets.QGraphicsScene(dialog)
            pen = QtGui.QPen(QtGui.QColor('#267c55'), 3)
            def line(x1,y1,x2,y2):scene.addLine(x1,y1,x2,y2,pen)
            line(80,80,320,80);line(320,80,320,110)
            scene.addRect(305,110,30,70,pen);line(320,180,320,230)
            line(320,230,440,230);line(320,230,320,270)
            scene.addRect(305,270,30,70,pen);line(320,340,320,390)
            line(320,390,80,390);line(80,390,80,285);line(80,80,80,175)
            scene.addEllipse(45,175,70,110,pen)
            scene.addText('+').setPos(71,181);scene.addText('−').setPos(71,250)
            for text,x,y in [('V1  5 V',0,220),('in',330,55),('R1  1k',350,130),
                             ('out',440,210),('R2  1k',350,290),('0 / GND',290,395)]:
                scene.addText(text).setPos(x,y)
            view = QtWidgets.QGraphicsView(scene);view.setInteractive(False)
            view.setObjectName('readOnlyTopology');view.setMinimumSize(530,470)
            box.addWidget(view)
            button = QtWidgets.QPushButton('Close preview');button.clicked.connect(dialog.close);box.addWidget(button)
            dialog.show();panel.preview_dialog = dialog
        except (OSError, ValueError, RuntimeError) as exc:
            QtWidgets.QMessageBox.warning(window, 'Preview unavailable', str(exc))
    preview.clicked.connect(show_preview)
    def choose_output():
        index = panel.results.channels.findText('v(out)')
        if index >= 0:
            panel.results.channels.setCurrentIndex(index)
    def load_saved():
        try:
            project = panel.workflow.project;project.check()
            if project.current is None:
                raise ValueError('Open a managed Divider project first')
            raw = project.store.read(project.store.project_file(project.current,'analysis.raw'))
            trace, error = verify_divider_result(raw)
            panel.results.show_result(trace,DCSweep());choose_output()
            panel.status.setText('Loaded six saved Divider samples; numerical error ≤ 1e-6 V')
        except (OSError, ValueError, RuntimeError) as exc:
            QtWidgets.QMessageBox.warning(window, 'Saved result unavailable', str(exc))
    saved.clicked.connect(load_saved)
    panel.operation.completed.connect(lambda result: choose_output() if panel.pending=='run' else None)
    panel.operation.busy_changed.connect(lambda busy: (preview.setEnabled(not busy and not panel.stopped),
                                                       saved.setEnabled(not busy and not panel.stopped)))
