"""Frozen candidate qualification; runs only under its fresh explicit grant.

Not called by portable tests or build 5. Uses real widgets and real ngspice,
checks actual disk bytes/numbers and closes through the real Exit dialog.
"""
def run(window, panel, app, evidence):
    import json
    from PyQt6 import QtCore, QtTest, QtWidgets
    checks = {}; errors = []
    circuit = window._circuit_panel
    project = panel.session

    def check(name, condition):
        checks[name] = bool(condition)
        if not condition: raise AssertionError(name)

    def answer_input():
        try:
            dialog = app.activeModalWidget()
            check('new_project_dialog', isinstance(dialog, QtWidgets.QInputDialog))
            edit = dialog.findChild(QtWidgets.QLineEdit)
            edit.setFocus(); QtTest.QTest.keyClicks(edit, 'Divider')
            box = dialog.findChild(QtWidgets.QDialogButtonBox)
            QtTest.QTest.mouseClick(box.button(QtWidgets.QDialogButtonBox.StandardButton.Ok), QtCore.Qt.MouseButton.LeftButton)
        except BaseException as exc:
            errors.append(repr(exc))
            if app.activeModalWidget(): app.activeModalWidget().reject()

    def answer_exit():
        try:
            dialog = app.activeModalWidget()
            check('actual_exit_confirmation', isinstance(dialog, QtWidgets.QMessageBox))
            QtTest.QTest.mouseClick(dialog.button(QtWidgets.QMessageBox.StandardButton.Yes), QtCore.Qt.MouseButton.LeftButton)
        except BaseException as exc:
            errors.append(repr(exc))

    try:
        check('actual_esim_window_visible', window.isVisible() and panel.isVisible() and circuit.isVisible())
        check('menus_in_window', not window.menuBar().isNativeMenuBar())
        check('five_menu_names', [a.text().replace('&', '') for a in window.menuBar().actions()] == ['File', 'Edit', 'View', 'Tools', 'Help'])
        button = next(b for b in panel.findChildren(QtWidgets.QPushButton) if b.text() == 'New project')
        QtCore.QTimer.singleShot(80, answer_input)
        QtTest.QTest.mouseClick(button, QtCore.Qt.MouseButton.LeftButton)
        check('project_created', project.current is not None and project.current.name == 'Divider')
        QtTest.QTest.mouseClick(circuit.example_button, QtCore.Qt.MouseButton.LeftButton)
        check('example_and_deck_saved', (project.current / 'divider.xml').is_file() and (project.current / 'basic.cir').is_file())
        check('conversion_success', circuit.last_error is None)
        panel.refresh()
        item = next(panel.files.item(i) for i in range(panel.files.count()) if panel.files.item(i).text() == 'basic.cir')
        QtTest.QTest.mouseClick(panel.files.viewport(), QtCore.Qt.MouseButton.LeftButton, pos=panel.files.visualItemRect(item).center())
        check('deck_activated_in_editor', project.document is not None and project.document.path.name == 'basic.cir')
        check('saved_deck_matches_editor', project.store.read(project.document.path).decode() == panel.editor.toPlainText())
        check('one_simulation_button_enabled', circuit.run_button.isEnabled())
        QtTest.QTest.mouseClick(circuit.run_button, QtCore.Qt.MouseButton.LeftButton)
        check('run_no_ui_error', circuit.last_error is None)
        check('native_attempt_consumed', circuit.executor.attempted and circuit.executor.gate.used)
        check('one_simulation_button_now_disabled', not circuit.run_button.isEnabled())
        trace = circuit.loaded_trace
        check('six_real_samples', trace is not None and len(trace.rows) == 6)
        check('numerical_divider_oracle', all(abs(row[0] - i) < 1e-6 and abs(row[1] - i) < 1e-6 and abs(row[2] - i / 2) < 1e-6 for i, row in enumerate(trace.rows)))
        check('result_table_six_rows', circuit.table.rowCount() == 6 and circuit.table.item(5, 2).text() == '2.5')
        check('actual_saved_result_matches_ui', circuit.circuits.result('simulation.raw') == trace)
        native_record = json.loads((circuit.executor.last_job / 'run.json').read_text())
        check('ngspice_os_exit_zero', native_record['os_exit_code'] == 0 and native_record['status'] == 'PASS_REAL_DIVIDER')
        check('no_ngspice_runtime_warning', native_record['stderr'] == '')
        check('project_consistent', not project.stopped and not project.dirty and project.current is not None)
        restricted = ('kicad', 'conversion', 'ngspice', 'model', 'subcircuit',
                      'makerchip', 'nghdl', 'omedit', 'omoptim', 'conToeSim')
        check('other_native_actions_disabled', all(hasattr(window, name) and not getattr(window, name).isEnabled() for name in restricted))
        original = project.current
        check('project_close', panel.close_project())
        project.open(original); panel.refresh(); panel.open_file('basic.cir')
        check('project_reopen_preserves_result', circuit.circuits.result('simulation.raw') == trace)
        QtTest.QTest.qWait(100)
        check('actual_plot_screenshot', circuit.plot.grab().save(str(evidence / 'real-divider-plot.png')))
        check('actual_window_screenshot', window.grab().save(str(evidence / 'frozen-circuit-window.png')))
        QtCore.QTimer.singleShot(80, answer_exit)
        window.close()
        check('normal_window_close', not window.isVisible())
        check('project_closed_before_exit', project.current is None and project.document is None)
    except BaseException as exc:
        errors.append(repr(exc))
    finally:
        (evidence / 'scenario.json').write_text(json.dumps({
            'status': 'PASS_FROZEN_REAL_DIVIDER' if not errors and all(checks.values()) else 'FAIL',
            'checks': checks, 'errors': errors, 'kicad_qualified': False,
            'scope': 'Only the exact basic DC divider; no arbitrary models, HDL or circuits'}, indent=2) + '\n')
        app.exit(0 if not errors and all(checks.values()) else 1)
