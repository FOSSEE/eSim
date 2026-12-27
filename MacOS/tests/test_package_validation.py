"""Synthetic inert byte fixtures only: no package tools or application imports."""
import contextlib
import copy
import gzip
import hashlib
import io
import json
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest import mock

from MacOS import package_validation as verify
from MacOS import pkg_verify as cli


def digest(data):
    return hashlib.sha256(data).hexdigest()


def record(name, content=b'', mode=stat.S_IFREG | 0o755, nlink=1, rdev=0):
    name = name.encode('utf-8') + b'\0'
    fields = (0, 0, mode, 0, 0, nlink, rdev)
    header = b'070707' + b''.join(f'{v:06o}'.encode() for v in fields)
    header += f'{0:011o}{len(name):06o}{len(content):011o}'.encode()
    return header + name + content


def archive(rows, compressed=True):
    data = b''.join(rows) + record('TRAILER!!!', mode=0)
    data += b'\0' * (-len(data) % 512)
    return gzip.compress(data, mtime=0) if compressed else data


class PackageValidationTests(unittest.TestCase):
    def setUp(self):
        # Existing ignored fixture parent; never use private package artifacts.
        parent = Path(__file__).resolve().parents[1] / '.migration-work'
        parent.mkdir(mode=0o700, exist_ok=True)
        self.temp = tempfile.TemporaryDirectory(prefix='package-synthetic-', dir=parent)
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.members = self.root / 'members'
        self.members.mkdir()
        self.contract_path = self.root / 'contract.json'
        self.hook = b'#!/bin/bash\nexit 99 # inert synthetic bytes: never execute\n'
        self.rows = [record('.', mode=stat.S_IFDIR | 0o755),
                     record('./preinstall', self.hook), record('./postinstall', self.hook)]
        self.xml = (b'<pkg-info identifier="org.example.synthetic" version="9.8.7" '
                    b'install-location="/Applications/Synthetic.app" auth="root">'
                    b'<payload numberOfFiles="0"/><scripts>'
                    b'<preinstall file="./preinstall" timeout="123"/>'
                    b'<postinstall file="./postinstall" timeout="123"/>'
                    b'</scripts></pkg-info>')
        data = {'Bom': b'inert BOM fixture', 'Payload': b'inert opaque payload',
                'Scripts': archive(self.rows), 'PackageInfo': self.xml}
        self.contract = {
            'schema_version': 1,
            'members': {k: digest(v) for k, v in data.items()},
            'package_info': {'identifier': 'org.example.synthetic', 'version': '9.8.7',
                             'install-location': '/Applications/Synthetic.app', 'auth': 'root'},
            'scripts': {
                '.': {'type': 'directory', 'mode': '0755', 'sha256': digest(b'')},
                'preinstall': {'type': 'file', 'mode': '0755', 'sha256': digest(self.hook)},
                'postinstall': {'type': 'file', 'mode': '0755', 'sha256': digest(self.hook)}},
            'hooks': {n: {'path': n, 'interpreter': '#!/bin/bash', 'timeout': '123'}
                      for n in ('preinstall', 'postinstall')}}
        for name, content in data.items():
            (self.members / name).write_bytes(content)
        self.write_contract()

    def write_contract(self):
        self.contract_path.write_text(json.dumps(self.contract), encoding='utf-8')

    def run_verify(self):
        self.write_contract()
        return verify.verify_contents(self.members, self.contract_path)

    def set_member(self, name, data):
        (self.members / name).write_bytes(data)
        self.contract['members'][name] = digest(data)

    def assert_invalid_archive(self, rows, message=None):
        with self.assertRaisesRegex(verify.VerificationError, message or '.'):
            verify.parse_cpio(archive(rows))

    def test_valid_contents_and_explicit_non_authorization(self):
        result = self.run_verify()
        self.assertEqual(result['status'], 'VERIFIED_PACKAGE_CONTENTS_UNAPPROVED')
        self.assertFalse(result['whole_package_verified'])
        self.assertFalse(result['installation_authorized'])
        self.assertEqual(result['scripts'], self.contract['scripts'])

    def test_raw_and_gzip_cpio_agree(self):
        self.assertEqual(verify.parse_cpio(archive(self.rows, False)),
                         verify.parse_cpio(archive(self.rows)))

    def test_reports_are_deterministic_and_path_independent(self):
        first = self.run_verify()
        self.contract = dict(reversed(list(self.contract.items())))
        self.assertEqual(first, self.run_verify())
        report = verify.canonical_json(first)
        self.assertNotIn(str(self.root), report)
        self.assertNotIn('timestamp', report)

    def test_input_bytes_and_modes_are_preserved(self):
        before = {p.name: (p.read_bytes(), p.stat().st_mode) for p in self.members.iterdir()}
        self.run_verify()
        self.assertEqual(before, {p.name: (p.read_bytes(), p.stat().st_mode)
                                  for p in self.members.iterdir()})

    def test_tampered_members(self):
        for name in sorted(verify.MEMBERS):
            with self.subTest(name=name):
                p = self.members / name
                original = p.read_bytes()
                p.write_bytes(original + b'changed')
                with self.assertRaisesRegex(verify.VerificationError, 'SHA-256 mismatch'):
                    self.run_verify()
                p.write_bytes(original)

    def test_incorrect_expected_hash(self):
        self.contract['members']['Payload'] = '0' * 64
        with self.assertRaisesRegex(verify.VerificationError, 'SHA-256 mismatch'):
            self.run_verify()

    def test_missing_member(self):
        (self.members / 'Bom').unlink()
        with self.assertRaisesRegex(verify.VerificationError, 'Member inventory'):
            self.run_verify()

    def test_unexpected_member(self):
        (self.members / 'extra').write_bytes(b'')
        with self.assertRaisesRegex(verify.VerificationError, 'Member inventory'):
            self.run_verify()

    def test_symlinked_member(self):
        p = self.members / 'Payload'
        p.unlink()
        p.symlink_to(self.contract_path)
        with self.assertRaisesRegex(verify.VerificationError, 'Symlinked'):
            self.run_verify()

    def test_symlinked_input_directory_and_contract(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.members, target_is_directory=True)
        with self.assertRaisesRegex(verify.VerificationError, 'Symlinked'):
            verify.verify_contents(alias, self.contract_path)
        alias.unlink()
        alias.symlink_to(self.contract_path)
        with self.assertRaisesRegex(verify.VerificationError, 'Symlinked'):
            verify.verify_contents(self.members, alias)

    def test_symlinked_ancestor(self):
        alias = self.root / 'alias'
        alias.symlink_to(self.root, target_is_directory=True)
        with self.assertRaisesRegex(verify.VerificationError, 'Symlinked'):
            verify.verify_contents(alias / 'members', self.contract_path)

    def test_hardlinked_member(self):
        os.link(self.members / 'Bom', self.root / 'alias')
        with self.assertRaisesRegex(verify.VerificationError, 'non-hard-linked'):
            self.run_verify()

    def test_directory_instead_of_member(self):
        p = self.members / 'Bom'
        p.unlink()
        p.mkdir()
        with self.assertRaisesRegex(verify.VerificationError, 'regular'):
            self.run_verify()

    def test_archive_path_traversal_and_unsafe_names(self):
        for name in ('../escape', '/absolute', 'a/../x', 'a//x', 'a/./x',
                     'a\\x', 'x:ads', '', 'trailing.', ' x', 'x ', 'x\n', '././x',
                     'a/', 'cafe\u0301'):
            with self.subTest(name=name):
                self.assert_invalid_archive([self.rows[0], record(name)])

    def test_duplicate_entries_and_canonical_aliases(self):
        for name in ('./preinstall', 'preinstall'):
            with self.subTest(name=name):
                self.assert_invalid_archive(self.rows + [record(name)], 'Duplicate')

    def test_case_collisions(self):
        self.assert_invalid_archive(self.rows + [record('PREINSTALL')], 'colliding')

    def test_cpio_symlink_and_other_unsupported_types(self):
        for mode in (stat.S_IFLNK | 0o777, stat.S_IFIFO | 0o600,
                     stat.S_IFCHR | 0o600, stat.S_IFBLK | 0o600, stat.S_IFSOCK | 0o600):
            with self.subTest(mode=mode):
                self.assert_invalid_archive([self.rows[0], record('x', b'', mode)], 'unsupported')

    def test_cpio_hardlink_special_permissions_and_device(self):
        for entry in (record('x', nlink=2), record('x', mode=stat.S_IFREG | 0o4755),
                      record('x', mode=0o300755),
                      record('x', rdev=1)):
            self.assert_invalid_archive([self.rows[0], entry])

    def test_missing_root_and_invalid_hierarchy(self):
        for rows in ([record('file')], [record('.')],
                     [self.rows[0], record('a/b')],
                     [self.rows[0], record('a'), record('a/b')]):
            self.assert_invalid_archive(rows)

    def test_directory_content_is_rejected(self):
        self.assert_invalid_archive([record('.', b'data', stat.S_IFDIR | 0o755)])

    def test_malformed_headers_and_truncation(self):
        raw = archive(self.rows, False)
        for data in (b'', b'070707', raw[:90], b'070701' + raw[6:],
                     raw[:6] + b'8' + raw[7:], raw[:-len(raw) + 80]):
            with self.subTest(data=data[:15]), self.assertRaises(verify.VerificationError):
                verify.parse_cpio(data)

    def test_missing_trailer_and_trailing_content(self):
        for data in (b''.join(self.rows), archive(self.rows, False) + b'x',
                     b''.join(self.rows) + record('TRAILER!!!', b'x', mode=0)):
            with self.assertRaises(verify.VerificationError):
                verify.parse_cpio(data)

    def test_invalid_name_encoding_and_terminator(self):
        row = record('z')
        for broken in (row[:76] + b'\xff\0' + row[78:],
                       row[:77] + b'x' + row[78:]):
            self.assert_invalid_archive([self.rows[0], broken])

    def test_gzip_corruption_truncation_and_concatenation(self):
        original = archive(self.rows)
        for data in (original[:-4], original + original, original + b'junk',
                     original[:12] + b'bad' + original[15:]):
            with self.assertRaises(verify.VerificationError):
                verify.parse_cpio(data)

    def test_compressed_size_limit(self):
        with mock.patch.object(verify, 'MAX_ARCHIVE_BYTES', 10):
            with self.assertRaisesRegex(verify.VerificationError, 'size limit'):
                verify.parse_cpio(archive(self.rows))

    def test_expanded_size_limit(self):
        data = gzip.compress(b'0' * 10000, mtime=0)
        with mock.patch.object(verify, 'MAX_EXPANDED_BYTES', 100):
            with self.assertRaisesRegex(verify.VerificationError, 'Expanded'):
                verify.parse_cpio(data)

    def test_entry_size_and_count_limits(self):
        with mock.patch.object(verify, 'MAX_ENTRY_BYTES', 3):
            self.assert_invalid_archive(self.rows, 'entry exceeds')
        with mock.patch.object(verify, 'MAX_ENTRIES', 2):
            self.assert_invalid_archive(self.rows, 'entry-count')

    def test_name_size_limit(self):
        with mock.patch.object(verify, 'MAX_NAME_BYTES', 5):
            self.assert_invalid_archive(self.rows, 'name length')

    def test_opaque_member_size_limit(self):
        with mock.patch.object(verify, 'MAX_MEMBER_BYTES', 2):
            with self.assertRaisesRegex(verify.VerificationError, 'size limit'):
                self.run_verify()

    def test_member_tampering_detected_even_with_updated_outer_hash(self):
        self.set_member('Scripts', archive([self.rows[0], record('preinstall', b'changed'), self.rows[2]]))
        with self.assertRaisesRegex(verify.VerificationError, 'inventory/content/permissions'):
            self.run_verify()

    def test_missing_and_unexpected_scripts(self):
        for rows in (self.rows[:-1], self.rows + [record('unapproved')]):
            self.set_member('Scripts', archive(rows))
            with self.assertRaisesRegex(verify.VerificationError, 'inventory/content/permissions'):
                self.run_verify()

    def test_wrong_hook_permissions(self):
        self.set_member('Scripts', archive([self.rows[0],
                        record('preinstall', self.hook, stat.S_IFREG | 0o644), self.rows[2]]))
        with self.assertRaisesRegex(verify.VerificationError, 'permissions'):
            self.run_verify()

    def test_wrong_hook_interpreter_with_consistent_hashes(self):
        hook = self.hook.replace(b'#!/bin/bash', b'#!/bin/fake')
        self.set_member('Scripts', archive([self.rows[0], record('preinstall', hook), self.rows[2]]))
        self.contract['scripts']['preinstall']['sha256'] = digest(hook)
        with self.assertRaisesRegex(verify.VerificationError, 'interpreter'):
            self.run_verify()

    def test_malformed_metadata_and_prohibited_dtd(self):
        for data in (b'<pkg-info>', b'\xff', b'<!DOCTYPE pkg-info [<!ENTITY x "boom">]>' + self.xml,
                     self.xml.decode().encode('utf-16')):
            self.set_member('PackageInfo', data)
            with self.assertRaises(verify.VerificationError):
                self.run_verify()

    def test_metadata_attributes_exact_match(self):
        for data in (self.xml.replace(b'9.8.7', b'1.0.0'),
                     self.xml.replace(b' auth="root"', b''),
                     self.xml.replace(b' auth="root"', b' auth="root" extra="x"')):
            self.set_member('PackageInfo', data)
            with self.assertRaisesRegex(verify.VerificationError, 'attributes'):
                self.run_verify()

    def test_hook_declaration_mismatch_and_duplicates(self):
        for data in (self.xml.replace(b'timeout="123"', b'timeout="999"'),
                     self.xml.replace(b'./preinstall', b'../preinstall'),
                     self.xml.replace(b'<postinstall', b'<preinstall'),
                     self.xml.replace(b'<scripts>', b'<scripts/><scripts>'),
                     self.xml.replace(b'<scripts>', b'<scripts extra="x">')):
            self.set_member('PackageInfo', data)
            with self.assertRaises(verify.VerificationError):
                self.run_verify()

    def test_contract_unknown_fields_types_and_hashes(self):
        mutations = [lambda c: c.update(extra=True), lambda c: c.update(schema_version=True),
                     lambda c: c['members'].update(Bom='not-a-hash'),
                     lambda c: c.update(scripts=[]), lambda c: c.update(hooks={}),
                     lambda c: c['hooks']['preinstall'].update(extra='x'),
                     lambda c: c['hooks']['preinstall'].update(timeout='0'),
                     lambda c: c['scripts']['preinstall'].update(mode='0644'),
                     lambda c: c['scripts']['preinstall'].update(type='symlink')]
        for mutate in mutations:
            c = copy.deepcopy(self.contract)
            mutate(c)
            with self.assertRaises(verify.VerificationError):
                verify.load_contract(json.dumps(c).encode())

    def test_contract_unsafe_and_noncanonical_paths(self):
        for name in ('../x', '/x', './preinstall', 'a//b'):
            c = copy.deepcopy(self.contract)
            c['scripts'][name] = c['scripts'].pop('preinstall')
            with self.assertRaises(verify.VerificationError):
                verify.validate_contract(c)

    def test_installation_location_must_be_safe_absolute_path(self):
        for location in ('relative', '/Applications/../escape', '//host/share',
                         '/Applications//x', '/Applications/./x', '/.'):
            c = copy.deepcopy(self.contract)
            c['package_info']['install-location'] = location
            with self.subTest(location=location), self.assertRaises(verify.VerificationError):
                verify.validate_contract(c)

    def test_contract_case_collisions_and_invalid_parent(self):
        for name in ('PREINSTALL', 'missing/child'):
            c = copy.deepcopy(self.contract)
            c['scripts'][name] = copy.deepcopy(c['scripts']['preinstall'])
            with self.assertRaises(verify.VerificationError):
                verify.validate_contract(c)

    def test_contract_rejects_duplicate_hook_paths_and_nonempty_directory(self):
        c = copy.deepcopy(self.contract)
        c['hooks']['postinstall']['path'] = 'preinstall'
        with self.assertRaises(verify.VerificationError):
            verify.validate_contract(c)
        c = copy.deepcopy(self.contract)
        c['scripts']['.']['sha256'] = digest(b'unexpected directory content')
        with self.assertRaises(verify.VerificationError):
            verify.validate_contract(c)

    def test_contract_json_duplicate_keys_and_nonfinite(self):
        for data in (b'{"schema_version":1,"schema_version":1}', b'null', b'[]',
                     b'{"x":NaN}', b'\xff', b'{'):
            with self.assertRaises(verify.VerificationError):
                verify.load_contract(data)

    def test_contract_and_metadata_size_limits(self):
        with mock.patch.object(verify, 'MAX_CONTRACT_BYTES', 2):
            with self.assertRaises(verify.VerificationError):
                self.run_verify()
        with mock.patch.object(verify, 'MAX_METADATA_BYTES', 2):
            with self.assertRaises(verify.VerificationError):
                self.run_verify()

    def test_member_change_during_read_is_detected(self):
        real_open = verify.os.open

        def change(path, flags):
            if Path(path).name == 'Payload':
                Path(path).write_bytes(b'changed during read')
            return real_open(path, flags)

        with mock.patch.object(verify.os, 'open', side_effect=change):
            with self.assertRaisesRegex(verify.VerificationError, 'changed before reading'):
                self.run_verify()

    def test_input_swap_after_member_read_is_detected(self):
        original = verify.read_regular

        def read(path, limit, collect=True):
            result = original(path, limit, collect)
            if Path(path).name == 'Scripts':
                # Bom was read first. Its replacement must not go unnoticed.
                (self.members / 'Bom').write_bytes(b'replaced after read')
            return result

        with mock.patch.object(verify, 'read_regular', side_effect=read):
            with self.assertRaisesRegex(verify.VerificationError, 'Member changed'):
                self.run_verify()

    def test_missing_contract_is_not_implicit_trust(self):
        self.contract_path.unlink()
        with self.assertRaises(OSError):
            verify.verify_contents(self.members, self.contract_path)

    def test_cli_success_and_failure_json(self):
        args = ['--members-dir', str(self.members), '--contract', str(self.contract_path)]
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(args), 0)
        self.assertEqual(json.loads(output.getvalue())['status'], 'VERIFIED_PACKAGE_CONTENTS_UNAPPROVED')
        (self.members / 'Payload').write_bytes(b'tampered')
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            self.assertEqual(cli.main(args), 1)
        self.assertEqual(json.loads(output.getvalue())['status'], 'VERIFICATION_FAILED')

    def test_cli_missing_inputs_is_safe_failure(self):
        output = io.StringIO()
        with contextlib.redirect_stdout(output):
            code = cli.main(['--members-dir', str(self.root / 'absent'),
                             '--contract', str(self.root / 'missing')])
        self.assertEqual(code, 1)
        self.assertNotIn(str(self.root), output.getvalue())

    def test_cli_refuses_missing_arguments(self):
        with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) as error:
            cli.main([])
        self.assertEqual(error.exception.code, 2)

    def test_no_execution_or_write_api_in_implementation(self):
        # Structural backstop alongside before/after fixture preservation checks.
        import ast
        for module in (verify, cli):
            tree = ast.parse(Path(module.__file__).read_text())
            imports = [n.names[0].name for n in ast.walk(tree) if isinstance(n, ast.Import)]
            self.assertFalse(set(imports) & {'subprocess', 'shutil', 'tarfile'})
            calls = [n.func.attr for n in ast.walk(tree)
                     if isinstance(n, ast.Call) and isinstance(n.func, ast.Attribute)]
            self.assertFalse(set(calls) & {'write_bytes', 'write_text', 'unlink', 'mkdir',
                                          'chmod', 'chown', 'system', 'extract', 'extractall'})

    def test_schema_is_closed_and_release_values_are_not_fixed(self):
        schema = json.loads((Path(verify.__file__).parent /
                             'build_config/package-contract.schema.json').read_text())
        self.assertFalse(schema['additionalProperties'])
        self.assertEqual(set(schema['required']), set(self.contract))
        self.assertEqual(set(schema['properties']['members']['required']), verify.MEMBERS)
        self.assertEqual(set(schema['$defs']['entry']['required']), {'type', 'mode', 'sha256'})


if __name__ == '__main__':
    unittest.main()
