"""Prepared actual-widget lane, not discovered or executed by portable unittest.

The external development supervisor must first claim a fresh artifact/source-bound
GUI grant and explicit native budgets. This driver creates no authorization and
does not bypass the workflow's absent-by-default native capabilities.
"""
import hashlib
import json
from pathlib import Path
import time

TEXT='Build 8 persistent project fixture'


def run(window,app,evidence,*,reopen_only=False):
    from PyQt6 import QtCore,QtTest,QtWidgets
    from MacOS.build8_candidate.divider import verify_divider_result
    evidence=Path(evidence);checks={};errors=[]
    project_panel=window._managed_panel;circuit=window._build8_circuit_panel
    project=project_panel.session
    circuit.operation.failed.connect(errors.append)  # Retain actual worker error, not just failed assertion.

    def check(name,value):
        checks[name]=bool(value)
        if not value:raise AssertionError(name)

    def click(panel,text):
        buttons=[b for b in panel.findChildren(QtWidgets.QPushButton) if b.text()==text]
        check('enabled_button_'+text,len(buttons)==1 and buttons[0].isEnabled())
        QtTest.QTest.mouseClick(buttons[0],QtCore.Qt.MouseButton.LeftButton)

    def answer_text(value):
        def answer():
            try:
                dialog=app.activeModalWidget()
                check('input_dialog_'+value,isinstance(dialog,QtWidgets.QInputDialog))
                if dialog.inputMode()==QtWidgets.QInputDialog.InputMode.TextInput:
                    combo=dialog.findChild(QtWidgets.QComboBox)
                    if combo is not None:
                        check('managed_selection_'+value,combo.findText(value)>=0)
                        combo.setCurrentText(value)
                    else:
                        line=dialog.findChild(QtWidgets.QLineEdit);line.selectAll()
                        QtTest.QTest.keyClicks(line,value)
                box=dialog.findChild(QtWidgets.QDialogButtonBox)
                QtTest.QTest.mouseClick(box.button(QtWidgets.QDialogButtonBox.StandardButton.Ok),QtCore.Qt.MouseButton.LeftButton)
            except BaseException as exc:
                errors.append(repr(exc))
                if app.activeModalWidget():app.activeModalWidget().reject()
        QtCore.QTimer.singleShot(50,answer)

    def answer_message(button):
        def answer():
            try:
                dialog=app.activeModalWidget()
                check('message_'+button.name,isinstance(dialog,QtWidgets.QMessageBox))
                target=dialog.button(button);check('message_button_'+button.name,target is not None)
                QtTest.QTest.mouseClick(target,QtCore.Qt.MouseButton.LeftButton)
            except BaseException as exc:
                errors.append(repr(exc))
                if app.activeModalWidget():app.activeModalWidget().reject()
        QtCore.QTimer.singleShot(50,answer)

    def wait_operation(label,seconds):
        end=time.monotonic()+seconds
        while circuit.operation.running and time.monotonic()<end:
            QtTest.QTest.qWait(20)
        check(label,not circuit.operation.running and not circuit.stopped and not errors)

    try:
        check('main_window_visible',window.isVisible())
        window.raise_();window.activateWindow();QtTest.QTest.qWait(100)
        check('main_window_active',window.isActiveWindow())
        check('main_window_image_saved',window.grab().save(str(evidence/'main-window.png')))
        from MacOS.build8_candidate.cursor_regression import exercise
        check('native_toolbar_cursor_regression',exercise(window,app,evidence)['status']=='PASS')
        check('single_project_owner',circuit.workflow.project is project)
        check('no_automatic_project_restoration',project.current is None)
        bar=window.menuBar();actions=bar.actions()
        check('five_in_window_menus',not bar.isNativeMenuBar() and
              tuple(a.text().replace('&','') for a in actions)==('File','Edit','View','Tools','Help'))
        for action in actions:
            menu=action.menu();spy=QtTest.QSignalSpy(menu.aboutToShow)
            QtTest.QTest.mouseClick(bar,QtCore.Qt.MouseButton.LeftButton,pos=bar.actionGeometry(action).center())
            QtTest.QTest.qWait(30)
            check('menu_visible_'+action.text(),menu.isVisible() and len(spy)>=1)
            QtTest.QTest.keyClick(menu,QtCore.Qt.Key.Key_Escape)
        if reopen_only:
            check('history_persisted',str(project.workspace/'Divider') in project.recent)
            check('editor_setting_persisted',project.wrap)
            answer_text('Divider');click(project_panel,'Open project')
            project_panel.open_file('review.txt')
            check('cross_launch_saved_text',project_panel.editor.toPlainText()==TEXT)
            check('schematic_bytes_persisted',hashlib.sha256(project.store.read(project.current/'Divider.kicad_sch')).hexdigest()==
                  '7a35cf7caf845c98d3bc23ce591d0ff30da3a5e5d019cd433cb9b500b28c71f3')
            result=project.store.read(project.current/'analysis.raw')
            trace,error=verify_divider_result(result)
            check('cross_launch_numerical_result',len(trace.rows)==6 and error<=1e-6)
            QtTest.QTest.mouseClick(circuit.saved_results_button,QtCore.Qt.MouseButton.LeftButton)
            check('saved_results_table_reloaded',circuit.results.model.rowCount()==6)
            check('saved_plot_reloaded',circuit.results.plot.isVisible())
            check('saved_output_channel_selected',circuit.results.channels.currentText()=='v(out)')
        else:
            check('fresh_workspace',project.projects()==[])
            answer_text(str(project.workspace));window.wrkspce.trigger()
            check('workspace_menu_callback',not errors)
            answer_text('Divider');window.newproj.trigger()
            check('new_project_menu_callback',not errors)
            check('project_created',project.current==project.workspace/'Divider')
            answer_text('review.txt');click(project_panel,'New text file')
            check('editable_focus',not project_panel.editor.isReadOnly() and project_panel.editor.hasFocus())
            QtTest.QTest.keyClicks(project_panel.editor,TEXT)
            click(project_panel,'Save')
            check('typed_text_saved',project.store.read(project.current/'review.txt')==TEXT.encode())
            QtTest.QTest.keyClicks(project_panel.editor,' unsaved')
            answer_message(QtWidgets.QMessageBox.StandardButton.Cancel);window.closeproj.trigger()
            check('unsaved_close_cancel_preserves_project',project.current is not None and project.dirty)
            check('cancel_preserves_visible_buffer',project_panel.editor.toPlainText()==TEXT+' unsaved')
            # Restore the known test text through real editor keyboard events.
            project_panel.editor.selectAll();QtTest.QTest.keyClicks(project_panel.editor,TEXT)
            click(project_panel,'Save')
            project_panel.wrap.setChecked(True)
            click(circuit,'Prepare reviewed Divider schematic');wait_operation('schematic_provisioned',5)
            circuit.analysis.setCurrentIndex(1) # Explicit reviewed DC sweep.
            check('external_editor_disabled',not circuit.editor_button.isEnabled())
            QtTest.QTest.mouseClick(circuit.preview_button,QtCore.Qt.MouseButton.LeftButton)
            QtTest.QTest.qWait(60)
            preview=window.findChild(QtWidgets.QDialog,'readOnlyDividerPreview')
            check('read_only_preview_visible',preview is not None and preview.isVisible())
            view=preview.findChild(QtWidgets.QGraphicsView,'readOnlyTopology')
            check('preview_editing_disabled',view is not None and not view.isInteractive())
            click(preview,'Close preview');QtTest.QTest.qWait(30)
            check('export_action_enabled' ,circuit.prepare_button.isEnabled())
            QtTest.QTest.mouseClick(circuit.prepare_button,QtCore.Qt.MouseButton.LeftButton)
            wait_operation('actual_gui_export_and_conversion',65)
            check('prepared_deck_available',circuit.prepared is not None)
            check('native_run_action_enabled',circuit.run_button.isEnabled())
            QtTest.QTest.mouseClick(circuit.run_button,QtCore.Qt.MouseButton.LeftButton)
            wait_operation('actual_gui_simulation',25)
            trace,error=verify_divider_result(project.store.read(project.current/'analysis.raw'))
            check('numerical_divider_result',len(trace.rows)==6 and error<=1e-6)
            check('results_table',circuit.results.model.rowCount()==6)
            check('result_plot_visible',circuit.results.plot.isVisible())
            check('output_channel_selected',circuit.results.channels.currentText()=='v(out)')
            circuit.results.channels.setCurrentText('v(in)')
            check('input_channel_selectable',circuit.results.channels.currentText()=='v(in)')
            circuit.results.channels.setCurrentText('v(out)')
            check('plot_image_saved',circuit.results.plot.grab().save(str(evidence/'divider-plot.png')))
            click(project_panel,'Close project');answer_text('Divider');window.openproj.trigger()
            check('open_project_menu_callback',not errors)
            project_panel.open_file('review.txt')
            check('same_launch_saved_text_reopened',project_panel.editor.toPlainText()==TEXT)
        restricted=[getattr(window,name,None) for name in ('kicad','conversion','ngspice','nghdl','omedit')]
        check('original_native_actions_present',all(action is not None for action in restricted))
        check('original_native_actions_still_disabled',all(not action.isEnabled() for action in restricted))
        click(project_panel,'Close project')
        check('project_closed_consistently',project.current is None and project.document is None)
        file_menu=actions[0].menu();exit_action=window.exit_action
        check('file_exit_available',exit_action in file_menu.actions() and exit_action.isEnabled())
        exit_spy=QtTest.QSignalSpy(exit_action.triggered)
        QtTest.QTest.mouseClick(bar,QtCore.Qt.MouseButton.LeftButton,pos=bar.actionGeometry(actions[0]).center())
        QtTest.QTest.qWait(30);answer_message(QtWidgets.QMessageBox.StandardButton.Yes)
        QtTest.QTest.mouseClick(file_menu,QtCore.Qt.MouseButton.LeftButton,pos=file_menu.actionGeometry(exit_action).center())
        check('actual_exit_action_callback',len(exit_spy)==1)
        check('window_closed_normally',not window.isVisible())
    except BaseException as exc:errors.append(repr(exc))
    finally:
        (evidence/'scenario.json').write_text(json.dumps({'status':'PASS' if not errors and all(checks.values()) else 'FAIL',
            'checks':checks,'errors':errors,'reopen_only':reopen_only,
            'origin':'Actual Qt widgets and saved native results; only valid when run under separately authorized supervisor'},indent=2)+'\n')
        if errors:app.exit(1)
