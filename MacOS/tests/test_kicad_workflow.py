"""Synthetic KiCad launcher adapters; NEVER runs an editor/CLI."""
import hashlib
import os
from pathlib import Path
import struct
import types
import unittest

from MacOS.tests import test_basic_circuit as fixtures
from MacOS.circuit_candidate.kicad import Executable, Toolset, SchematicWorkflow
from MacOS.project_candidate.runtime_paths import IsolationError


class KiCadWorkflowTests(unittest.TestCase):
    setUp=fixtures.ManagedCircuitTests.setUp

    def workflow(self, launcher=None):
        root=Path(self.tmp.name).resolve()
        cli=root/'kicad-cli';editor=root/'eeschema'
        # Header-only synthetic architecture fixtures, no real executable code.
        data=struct.pack('<II',0xfeedfacf,0x0100000c)+b'SYNTHETIC-NOT-CODE'*3
        for p in (cli,editor):p.write_bytes(data);p.chmod(0o700)
        tools=Toolset((10,0,8),Executable(cli,hashlib.sha256(data).hexdigest()),Executable(editor,hashlib.sha256(data).hexdigest()))
        schematic=b'(kicad_sch (version 20250114) (generator synthetic_test_fixture))\n'
        path=self.project.store.project_file(self.project.current,self.project.current.name+'.kicad_sch')
        self.project.store.write(path,schematic)
        return SchematicWorkflow(self.project,tools,[hashlib.sha256(schematic).hexdigest()],launcher),path

    def export_fake(self, request):
        self.assertEqual(request.role,'xml-export');self.assertEqual(request.timeout_seconds,60)
        self.assertEqual(request.argv[1:6],('sch','export','netlist','--format','kicadxml'))
        env=request.environment()
        self.assertEqual(env['KICAD_CONFIG_HOME'],str(request.home/'config'))
        self.assertEqual(env['KICAD_DOCUMENTS_HOME'],str(request.home/'documents'))
        self.assertNotIn('DYLD_LIBRARY_PATH',env)
        self.assertTrue(self.project.busy)
        with self.assertRaises(IsolationError):self.project.close()
        request.expected_output.write_bytes(fixtures.DIVIDER_XML)
        return types.SimpleNamespace(returncode=0)

    def test_export_uses_exact_absolute_argv_and_publishes_validated_xml(self):
        w,path=self.workflow(self.export_fake);out=w.export()
        self.assertEqual(out.read_bytes(),fixtures.DIVIDER_XML);self.assertFalse(self.project.busy)
        self.assertFalse(self.project.stopped)

    def test_no_tool_or_authorization_defaults_launch_nothing(self):
        w,path=self.workflow()
        with self.assertRaises(IsolationError):w.export()
        w.tools=None;w.launcher=lambda r:self.fail('must not launch')
        with self.assertRaises(IsolationError):w.edit()

    def test_editor_path_and_project_lease(self):
        calls=[]
        def fake(req):
            calls.append(req);self.assertEqual(req.role,'schematic-editor')
            self.assertEqual(req.timeout_seconds,300);self.assertTrue(self.project.busy)
            return types.SimpleNamespace(returncode=0)
        w,path=self.workflow(fake);self.assertEqual(w.edit(),path)
        self.assertEqual(calls[0].argv,(str(w.tools.editor.path),str(path)))
        self.assertFalse(self.project.busy)

    def test_unreviewed_editor_rewrite_stops_without_auto_approval(self):
        def fake(req):
            Path(req.argv[-1]).write_bytes(b'(kicad_sch (new unreviewed bytes))')
            return types.SimpleNamespace(returncode=0)
        w,path=self.workflow(fake)
        with self.assertRaises(IsolationError):w.edit()
        self.assertTrue(self.project.stopped);self.assertFalse(self.project.busy)

    def test_unapproved_schematic_refused_before_launcher(self):
        w,path=self.workflow(lambda r:self.fail('must not launch'));path.write_bytes(b'(kicad_sch (changed))')
        with self.assertRaises(IsolationError):w.export()

    def test_export_traversal_and_existing_destination_refused(self):
        w,path=self.workflow(lambda r:self.fail('must not launch'))
        for name in ['../out.xml','out.cir',str(path)]:
            with self.assertRaises(IsolationError):w.export(name)
        self.project.store.write(self.project.current/'existing.xml',b'keep')
        with self.assertRaises(IsolationError):w.export('existing.xml')
        self.assertEqual((self.project.current/'existing.xml').read_bytes(),b'keep')

    def test_export_failure_retains_diagnostics_and_stops(self):
        def fake(req):
            (req.cwd/'diagnostic.log').write_text('synthetic export failure')
            return types.SimpleNamespace(returncode=1)
        w,path=self.workflow(fake)
        with self.assertRaises(IsolationError):w.export()
        self.assertTrue(self.project.stopped);self.assertFalse(self.project.busy)
        self.assertTrue(list(self.project.store.target('outputs').glob('*/diagnostic.log')))
        self.assertFalse((self.project.current/'netlist.xml').exists())

    def test_export_missing_output_stops(self):
        w,path=self.workflow(lambda req:types.SimpleNamespace(returncode=0))
        with self.assertRaises(OSError):w.export()
        self.assertTrue(self.project.stopped)

    def test_symlinked_export_is_rejected(self):
        def fake(req):
            target=req.cwd/'other.xml';target.write_bytes(fixtures.DIVIDER_XML)
            req.expected_output.symlink_to(target)
            return types.SimpleNamespace(returncode=0)
        w,path=self.workflow(fake)
        with self.assertRaises(IsolationError):w.export()
        self.assertTrue(self.project.stopped)

    def test_changed_schematic_during_export_refused(self):
        def fake(req):
            Path(req.argv[-1]).write_bytes(b'(kicad_sch (changed))')
            req.expected_output.write_bytes(fixtures.DIVIDER_XML)
            return types.SimpleNamespace(returncode=0)
        w,path=self.workflow(fake)
        with self.assertRaises(IsolationError):w.export()
        self.assertTrue(self.project.stopped);self.assertFalse((self.project.current/'netlist.xml').exists())

    def test_bad_xml_never_published(self):
        def fake(req):req.expected_output.write_bytes(b'<bad>');return types.SimpleNamespace(returncode=0)
        w,path=self.workflow(fake)
        with self.assertRaises(IsolationError):w.export()
        self.assertTrue(self.project.stopped);self.assertFalse((self.project.current/'netlist.xml').exists())

    def test_os_success_with_empty_netlist_stops_before_publication(self):
        def fake(req):
            req.expected_output.write_bytes(b'<export><components/><nets/></export>')
            return types.SimpleNamespace(returncode=0)
        w,path=self.workflow(fake)
        with self.assertRaises(IsolationError):w.export()
        self.assertTrue(self.project.stopped);self.assertFalse(self.project.busy)
        self.assertFalse((self.project.current/'netlist.xml').exists())

    def test_schematic_symlink_and_hardlink_rejected(self):
        w,path=self.workflow(lambda r:self.fail('must not launch'));other=path.with_name('other.kicad_sch')
        other.write_bytes(path.read_bytes());path.unlink();path.symlink_to(other)
        with self.assertRaises(IsolationError):w.export()
        path.unlink();os.link(other,path)
        with self.assertRaises(IsolationError):w.export()

    def test_binary_hash_architecture_symlink_and_mode_checks(self):
        w,path=self.workflow();binary=w.tools.cli.path
        binary.write_bytes(b'changed')
        with self.assertRaises(IsolationError):w.tools.check()
        data=struct.pack('<II',0xfeedfacf,0x01000007)+b'SYNTHETIC-X86'
        binary.write_bytes(data)
        with self.assertRaises(IsolationError):Executable(binary,hashlib.sha256(data).hexdigest()).check()
        binary.chmod(0o777)
        with self.assertRaises(IsolationError):Executable(binary,hashlib.sha256(data).hexdigest()).check()

    def test_unsupported_version_and_unsaved_text_refused(self):
        w,path=self.workflow(lambda r:self.fail('must not launch'))
        with self.assertRaises(IsolationError):Toolset((11,0,0),w.tools.cli,w.tools.editor).check()
        self.project.new_file('notes.txt');self.project.edit('retain')
        with self.assertRaises(IsolationError):w.export()
        self.assertEqual(self.project.text,'retain')


if __name__=='__main__':unittest.main()
