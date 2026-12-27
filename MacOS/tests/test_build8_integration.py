"""Portable composition/GUI-binding tests using mock ports, no Qt/native launch."""
import hashlib
import types
import unittest
from unittest import mock
from MacOS.build8_candidate.integration import (application_adapter,make_workflow,
    provision_divider,reviewed_fixture,FIXTURE_SHA256)
from MacOS.circuit_candidate.analyses import OperatingPoint,ACSweep
from MacOS.project_candidate.runtime_paths import IsolationError
from MacOS.tests import test_basic_circuit as fixtures
from MacOS.tests import test_kicad_workflow as kicad_fixtures
from MacOS.tests.test_build8_kicad_xml import synthetic_export
from MacOS.tests.test_circuit_analyses import synthetic_raw


class BindingTests(unittest.TestCase):
    def setup_binding(self):
        self.project=types.SimpleNamespace(busy=False,stopped=False)
        self.project_panel=mock.Mock(session=self.project)
        self.panel=mock.Mock(workflow=types.SimpleNamespace(project=self.project))
        self.panel.operation.running=False
        managed=self.project_panel
        class Application:
            def __init__(window):window._managed_panel=managed;window.calls=[]
            def closeEvent(window,event):window.calls.append('close');event.accept()
            def new_project(window):window.calls.append('new')
            def open_project(window):window.calls.append('open')
            def close_project(window):window.calls.append('project-close')
            def change_workspace(window):window.calls.append('workspace')
        return Application

    def adapter(self,app):
        return application_adapter(app,lambda project:self.panel.workflow,lambda w,f:self.panel)

    def test_installs_one_panel_and_restores_all_bindings(self):
        app=self.setup_binding();names=('__init__','closeEvent','new_project','open_project','close_project','change_workspace')
        before={name:getattr(app,name) for name in names}
        with self.adapter(app):
            window=app();self.assertIs(window._build8_circuit_panel,self.panel)
            window.new_project();self.assertEqual(window.calls,['new'])
            callback=self.panel.operation.busy_changed.connect.call_args.args[0]
            callback(True);self.project_panel.setEnabled.assert_called_with(False)
            callback(False);self.project_panel.setEnabled.assert_called_with(True)
            self.project_panel.refresh.assert_called_once()
        self.assertEqual(before,{name:getattr(app,name) for name in names})

    def test_active_worker_blocks_exit_and_all_project_transitions(self):
        app=self.setup_binding()
        with self.adapter(app):
            window=app();self.panel.operation.running=True;event=mock.Mock()
            window.closeEvent(event);event.ignore.assert_called_once();event.accept.assert_not_called()
            for method in ('new_project','open_project','close_project','change_workspace'):
                with self.assertRaises(IsolationError):getattr(window,method)()
            self.assertEqual(window.calls,[])

    def test_native_project_lease_blocks_exit_until_normal_release(self):
        app=self.setup_binding()
        with self.adapter(app):
            window=app();self.project.busy=True;event=mock.Mock();window.closeEvent(event)
            event.ignore.assert_called_once()
            self.project.busy=False;window.closeEvent(event);event.accept.assert_called_once()

    def test_original_unsaved_cancel_flow_is_preserved(self):
        app=self.setup_binding()
        def cancel(window,event):event.ignore()
        app.closeEvent=cancel
        with self.adapter(app):
            event=mock.Mock();app().closeEvent(event);event.ignore.assert_called_once();event.accept.assert_not_called()
        self.assertIs(app.closeEvent,cancel)

    def test_stopped_project_never_refreshes_away_its_buffer(self):
        app=self.setup_binding()
        with self.adapter(app):
            app();self.project.stopped=True
            callback=self.panel.operation.busy_changed.connect.call_args.args[0]
            callback(False);self.project_panel.refresh.assert_not_called()

    def test_exception_restores_bindings_and_duplicate_capability_refused(self):
        app=self.setup_binding();old_init=app.__init__
        def duplicate(window):old_init(window);window._circuit_panel=object()
        app.__init__=duplicate
        with self.assertRaises(IsolationError),self.adapter(app):app()
        self.assertIs(app.__init__,duplicate)


class Build8CompositionTests(unittest.TestCase):
    setUp=fixtures.ManagedCircuitTests.setUp

    def test_default_is_closed_but_reviewed_schematic_can_be_provisioned(self):
        workflow=make_workflow(self.project)
        path=provision_divider(workflow)
        self.assertEqual(path.read_bytes(),reviewed_fixture())
        self.assertEqual(hashlib.sha256(path.read_bytes()).hexdigest(),FIXTURE_SHA256)
        self.assertIsNone(workflow.simulator);self.assertIsNone(workflow.schematics.launcher)
        with mock.patch('subprocess.Popen',side_effect=AssertionError('no native execution')):
            with self.assertRaises(IsolationError):workflow.prepare(OperatingPoint())

    def test_provision_refuses_other_project_and_existing_source(self):
        workflow=make_workflow(self.project);provision_divider(workflow)
        with self.assertRaises(IsolationError):provision_divider(workflow)
        self.project.close();self.project.create('Other')
        with self.assertRaises(IsolationError):provision_divider(workflow)

    def test_actual_controllers_preserve_original_xml_and_validate_deck_and_result(self):
        # Mock native ports deliberately supply synthetic data, NOT qualification.
        old,path=kicad_fixtures.KiCadWorkflowTests.workflow(self);path.unlink()
        original=synthetic_export()
        def export(request):
            request.expected_output.write_bytes(original)
            return types.SimpleNamespace(returncode=0)
        def simulate(request):
            self.assertTrue(self.project.busy)
            request.output.write_bytes(synthetic_raw('Operating Point',('v(in)','v(out)'),('voltage',)*2,[(5,2.5)]))
            return types.SimpleNamespace(returncode=0)
        workflow=make_workflow(self.project,old.tools,export,simulate);provision_divider(workflow)
        prepared=workflow.prepare(OperatingPoint())
        self.assertEqual(prepared.xml.read_bytes(),original)
        self.assertIn(b'r2 out 0 1k',prepared.deck.read_bytes())
        result=workflow.run(prepared);self.assertEqual(result.rows,((5.,2.5),))
        project=self.project.current;self.project.close();self.project.open(project)
        self.assertEqual(prepared.xml.read_bytes(),original)

    def test_ac_preparation_uses_reviewed_export_without_granting_native_simulation(self):
        old,path=kicad_fixtures.KiCadWorkflowTests.workflow(self);path.unlink()
        def export(request):
            request.expected_output.write_bytes(synthetic_export())
            return types.SimpleNamespace(returncode=0)
        workflow=make_workflow(self.project,old.tools,export);provision_divider(workflow)
        prepared=workflow.prepare(ACSweep())
        self.assertIn(b'AC 1 0',prepared.deck.read_bytes())
        with self.assertRaises(IsolationError):workflow.run(prepared)


if __name__=='__main__':unittest.main()
