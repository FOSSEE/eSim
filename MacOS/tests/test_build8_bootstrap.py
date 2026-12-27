"""Synthetic fresh-grant/source/persistence boundaries; never launches a GUI."""
import json
import os
from pathlib import Path
import tempfile
import unittest
from unittest import mock
from MacOS.build8_candidate.bootstrap import claim,digest,SCOPE
from MacOS.build8_candidate.supervisor import run as supervise
from MacOS.build8_candidate.native import GuiNativePorts
from MacOS.project_candidate.runtime_paths import IsolationError
from MacOS.tests import test_basic_circuit as circuit_fixtures


class BootstrapTests(unittest.TestCase):
    def setUp(self):
        self.temp=tempfile.TemporaryDirectory();self.addCleanup(self.temp.cleanup)
        self.root=Path(self.temp.name).resolve();self.resources=self.root/'resources';self.resources.mkdir()
        self.sandbox=self.root/'sandbox';self.sandbox.mkdir(mode=0o700)
        (self.sandbox/'.esim-development-sandbox').touch()
        self.controls=self.sandbox/'controls';self.controls.mkdir(mode=0o700)
        for name in ('gui-01','gui-02'):(self.controls/name).mkdir(mode=0o700)
        self.source=self.root/'synthetic.py';self.source.write_text('# inert synthetic source\n')
        self.manifest=self.root/'sources.json';self.manifest.write_text(json.dumps({str(self.source):digest(self.source)}))
        self.config=self.root/'configuration.json'
        self.data={'schema':1,'resources':str(self.resources),'sandbox':str(self.sandbox),
            'data':str(self.sandbox/'data'),'controls':str(self.controls),'source_manifest':str(self.manifest),
            'source_manifest_sha256':digest(self.manifest),'code_root':str(self.root),
            'python_prefix':str(self.root/'environment'),'tools':{},'ngspice':{}}
        self.config.write_text(json.dumps(self.data));self.grant=self.make_grant('first')

    def make_grant(self,mode):
        session=self.controls/('gui-01' if mode=='first' else 'gui-02')
        grant={'scope':SCOPE,'configuration_sha256':digest(self.config),
            'source_manifest_sha256':digest(self.manifest),'session':str(session),'mode':mode,
            'nonce':'a'*64,'maximum_seconds':300,'explicit_gui_authorization':True,
            'native_export':mode=='first','native_simulation':mode=='first'}
        p=session/'authorization.json';p.write_text(json.dumps(grant));p.chmod(0o600)
        return p

    def mutate(self,key,value):
        d=json.loads(self.grant.read_text());d[key]=value;self.grant.write_text(json.dumps(d))

    def test_fresh_claim_consumes_once_and_preflight_does_not_consume(self):
        claim(self.config,self.grant,consume=False)
        self.assertFalse((self.grant.parent/'consumed.json').exists())
        _,_,runtime,_=claim(self.config,self.grant)
        self.assertEqual(runtime.state,self.sandbox/'data')
        with self.assertRaises(IsolationError):claim(self.config,self.grant)

    def test_missing_authorization_never_spawns(self):
        self.grant.unlink()
        with mock.patch('subprocess.Popen',side_effect=AssertionError('Must not launch')):
            with self.assertRaises(IsolationError):supervise(self.config,self.grant)

    def test_wrong_source_configuration_and_nonce_refused(self):
        for key,value in [('scope','old-build7-scope'),('configuration_sha256','0'*64),
                          ('nonce','bad'),('native_simulation',False),('maximum_seconds',600)]:
            self.grant=self.make_grant('first');self.mutate(key,value)
            with self.assertRaises(IsolationError):claim(self.config,self.grant)
            self.assertFalse((self.grant.parent/'consumed.json').exists())

    def test_changed_source_and_existing_data_refused(self):
        self.source.write_text('# changed\n')
        with self.assertRaises(IsolationError):claim(self.config,self.grant)
        self.source.write_text('# inert synthetic source\n')
        (self.sandbox/'data').mkdir(mode=0o700)
        with self.assertRaises(IsolationError):claim(self.config,self.grant)

    def test_symlink_and_insecure_authorization_refused(self):
        self.grant.chmod(0o644)
        with self.assertRaises(IsolationError):claim(self.config,self.grant)
        self.grant.chmod(0o600);other=self.root/'other.json';other.write_bytes(self.grant.read_bytes())
        self.grant.unlink();self.grant.symlink_to(other)
        with self.assertRaises(IsolationError):claim(self.config,self.grant)

    def test_second_launch_uses_distinct_grant_and_requires_first_pass(self):
        self.grant=self.make_grant('reopen');state=self.sandbox/'data';state.mkdir(mode=0o700)
        p=self.controls/'gui-01/qualification.json'
        p.write_text(json.dumps({'status':'FAIL','data':str(state),'configuration_sha256':digest(self.config)}))
        with self.assertRaises(IsolationError):claim(self.config,self.grant)
        p.write_text(json.dumps({'status':'PASS','data':str(state),'configuration_sha256':digest(self.config)}))
        _,grant,runtime,_=claim(self.config,self.grant)
        self.assertFalse(grant['native_export']);self.assertFalse(grant['native_simulation'])
        self.assertEqual(runtime.state,state)
        with self.assertRaises(IsolationError):claim(self.config,self.grant)

    def test_duplicate_keys_and_hardlinked_grants_refused(self):
        text=self.grant.read_text();self.grant.write_text(text[:-1]+',"scope":"duplicate"}')
        with self.assertRaises(IsolationError):claim(self.config,self.grant)
        self.grant=self.make_grant('first');os.link(self.grant,self.root/'hardlink')
        with self.assertRaises(IsolationError):claim(self.config,self.grant)

    def test_no_native_port_exists_without_claim(self):
        with self.assertRaises(IsolationError):GuiNativePorts(None,None,None,None)

    def test_gate_denies_shell_network_unarmed_or_wrong_thread(self):
        import threading
        port=GuiNativePorts(None,None,None,self.root,claimed=True)
        self.assertFalse(port.admit('subprocess.Popen',('x',['x'],'/',{})))

        port.armed=(threading.get_ident(),['x'],'/',{})
        for event in ('os.system','socket.connect'):
            self.assertFalse(port.admit(event,('x',)))
        self.assertFalse(port.admit('subprocess.Popen',('x',['x','extra'],'/',{})))
        self.assertTrue(port.admit('subprocess.Popen',('x',['x'],'/',{})))
        self.assertFalse(port.admit('subprocess.Popen',('x',['x'],'/',{})))

    def test_bad_supervisor_grant_cannot_spawn_a_child(self):
        self.mutate('native_export',False)
        with mock.patch('subprocess.Popen',side_effect=AssertionError('Must not launch')):
            with self.assertRaises(IsolationError):supervise(self.config,self.grant)

    def test_unlisted_resource_cannot_be_adopted(self):
        (self.resources/'unreviewed.py').write_text('# unknown\n')
        with self.assertRaises(IsolationError):claim(self.config,self.grant)
        self.assertFalse((self.grant.parent/'consumed.json').exists())

    def fake_gui_result(self,critical=False,native_roles=True):
        # A mock child writes explicitly synthetic reports; no GUI/native run.
        control=self.grant.parent
        def started(*args,**kwargs):
            for name,data in {
                'scenario.json':{'status':'PASS','checks':{'synthetic_check':True},'errors':[]},
                'qt-exit.json':{'event_loop_exit_code':0},
                'qt-cleanup.json':{'handler_unregistered':True,'messages':[{'kind':'QtCriticalMsg','text':'synthetic failure'}] if critical else []},
                'consumed.json':{'scope':SCOPE,'nonce':'a'*64},
            }.items():(control/name).write_text(json.dumps(data))
            if native_roles:
                for role in ('xml-export','divider-simulation'):(control/(role+'-consumed.json')).write_text('{}')
            child=mock.Mock();child.wait.return_value=0;return child
        with mock.patch('subprocess.Popen',side_effect=started) as launch:
            code=supervise(self.config,self.grant);self.assertEqual(launch.call_count,1)
        return code,json.loads((control/'qualification.json').read_text())

    def test_parent_requires_normal_exit_cleanup_source_claim_and_role_evidence(self):
        code,report=self.fake_gui_result()
        self.assertEqual(code,0);self.assertEqual(report['status'],'PASS')
        self.assertTrue(report['source_claimed']);self.assertTrue(all(report['native_roles'].values()))

    def test_qt_critical_error_blocks_pass_even_with_os_zero(self):
        code,report=self.fake_gui_result(critical=True)
        self.assertEqual(code,1);self.assertEqual(report['status'],'FAIL')
        self.assertTrue(report['qt_critical_messages'])

    def test_missing_native_callbacks_block_pass(self):
        code,report=self.fake_gui_result(native_roles=False)
        self.assertEqual(code,1);self.assertEqual(report['status'],'FAIL')


class NativePortTests(unittest.TestCase):
    setUp=circuit_fixtures.ManagedCircuitTests.setUp

    def port(self):
        from types import SimpleNamespace
        control=Path(self.tmp.name)/'controls';control.mkdir(mode=0o700)
        binary=mock.Mock();tools=SimpleNamespace(cli=binary)
        return GuiNativePorts(self.project.store,tools,binary,control,claimed=True),binary

    def test_role_is_one_use_and_child_stays_in_outer_gui_group(self):
        port,binary=self.port();job=self.project.store.target('outputs','mock-native');job.mkdir()
        process=mock.Mock(pid=12345);process.wait.return_value=0
        with mock.patch('subprocess.Popen',return_value=process) as launch:
            result=port._launch('divider-simulation',binary,['synthetic-not-executable'],job,{},20)
            self.assertEqual(result.returncode,0)
            self.assertFalse(launch.call_args.kwargs['start_new_session'])
            with self.assertRaises(IsolationError):port._launch('divider-simulation',binary,['synthetic'],job,{},20)
            self.assertEqual(launch.call_count,1)
        evidence=json.loads((job/'native-execution.json').read_text())
        self.assertEqual(evidence['pid'],12345)
        self.assertEqual(evidence['os_exit_code'],0)
        self.assertEqual(evidence['maximum_seconds'],20)
        self.assertFalse(evidence['automatic_retry'])

    def test_timeout_terminates_only_owned_child_and_consumes_role(self):
        import subprocess
        port,binary=self.port();job=self.project.store.target('outputs','mock-timeout');job.mkdir()
        process=mock.Mock(pid=12346);process.wait.side_effect=[subprocess.TimeoutExpired('synthetic',20),-15]
        with mock.patch('subprocess.Popen',return_value=process):
            with self.assertRaises(IsolationError):port._launch('divider-simulation',binary,['synthetic'],job,{},20)
        process.terminate.assert_called_once();self.assertIn('divider-simulation',port.used)
        self.assertIsNone(port.armed)
        evidence=json.loads((job/'native-execution.json').read_text())
        self.assertEqual(evidence['pid'],12346)
        self.assertIn('Native backstop reached',evidence['error'])
        self.assertFalse(evidence['automatic_retry'])

    def test_unknown_or_excessive_budget_refused_before_process(self):
        port,binary=self.port()
        with mock.patch('subprocess.Popen',side_effect=AssertionError('Must not launch')):
            for role,limit in [('shell',20),('xml-export',61),('divider-simulation',21)]:
                with self.assertRaises(IsolationError):port._launch(role,binary,['synthetic'],self.project.current,{},limit)


if __name__=='__main__':unittest.main()
