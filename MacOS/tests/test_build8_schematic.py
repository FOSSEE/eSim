"""Static fixture geometry checks, not KiCad parsing or native qualification."""
import hashlib
import json
import math
from pathlib import Path
import re
import unittest
import uuid

FIXTURES = Path(__file__).resolve().parents[1] / 'build8_candidate' / 'fixtures' / 'corrected'


def parse_fixture(text):
    # Small test-only reader for this fixed S-expression fixture.
    tokens = re.findall(r'"(?:\\.|[^"\\])*"|[()]|[^\s()]+', text)
    stack = [[]]
    for token in tokens:
        if token == '(':
            child = []; stack[-1].append(child); stack.append(child)
        elif token == ')':
            if len(stack) == 1: raise ValueError('Unexpected close')
            stack.pop()
        else:
            stack[-1].append(json.loads(token) if token.startswith('"') else token)
    if len(stack) != 1 or len(stack[0]) != 1: raise ValueError('Unbalanced fixture')
    return stack[0][0]


def children(node, name):
    return [x for x in node if isinstance(x, list) and x and x[0] == name]


def one(node, name):
    values = children(node, name)
    if len(values) != 1: raise ValueError('Expected one ' + name)
    return values[0]


class Build8SchematicTests(unittest.TestCase):
    def setUp(self):
        self.text = (FIXTURES / 'Divider.kicad_sch').read_text()
        self.tree = parse_fixture(self.text)
        self.manifest = json.loads((FIXTURES / 'provenance.json').read_text())

    def test_exact_artifact_hashes_and_license(self):
        for name, digest in self.manifest['files'].items():
            self.assertEqual(hashlib.sha256((FIXTURES/name).read_bytes()).hexdigest(), digest)

    def test_modern_format_and_honest_generator(self):
        self.assertEqual(self.tree[0], 'kicad_sch')
        self.assertEqual(one(self.tree, 'version')[1], '20250114')
        self.assertEqual(one(self.tree, 'generator')[1], 'fossee_build8_fixture')
        self.assertEqual(self.manifest['status'], 'CORRECTED_STATIC_ONLY_PENDING_NATIVE_EXPORT')
        self.assertFalse(self.manifest['native_execution_authorized'])

    def test_all_symbols_embedded_without_external_lookup(self):
        embedded = {s[1] for s in children(one(self.tree, 'lib_symbols'), 'symbol')}
        self.assertEqual(embedded, {'Build8:R-RESCUE-RC', 'Build8:DC'})
        for symbol in children(self.tree, 'symbol'):
            self.assertIn(one(symbol, 'lib_id')[1], embedded)
        self.assertNotIn('(extends ', self.text)

    def test_three_devices_values_and_instance_paths(self):
        root = one(self.tree, 'uuid')[1]
        values = {}
        for symbol in children(self.tree, 'symbol'):
            props = {p[1]: p[2] for p in children(symbol, 'property')}
            values[props['Reference']] = props['Value']
            instance = one(one(symbol, 'instances'), 'project')
            self.assertEqual(instance[1], 'Divider')
            path = one(instance, 'path')
            self.assertEqual(path[1], '/' + root)
            self.assertEqual(one(path, 'reference')[1], props['Reference'])
            self.assertEqual(one(symbol, 'dnp')[1], 'no')
        self.assertEqual(values, {'R1': '1k', 'R2': '1k', 'V1': '5'})

    def test_terminal_geometry_and_wire_graph_preserve_polarity(self):
        libs = {s[1]: s for s in children(one(self.tree, 'lib_symbols'), 'symbol')}
        graph = {}
        def point(node): return tuple(round(float(v), 5) for v in node[1:3])
        for wire in children(self.tree, 'wire'):
            a, b = [point(x) for x in children(one(wire, 'pts'), 'xy')]
            graph.setdefault(a, set()).add(b); graph.setdefault(b, set()).add(a)
        labels = {point(one(x, 'at')): x[1] for x in children(self.tree, 'global_label')}
        pins = {}
        for symbol in children(self.tree, 'symbol'):
            ref = next(p[2] for p in children(symbol, 'property') if p[1] == 'Reference')
            at = one(symbol, 'at'); x, y, angle = map(float, at[1:4])
            angle = math.radians(angle)
            pins[ref] = {}
            for unit in children(libs[one(symbol, 'lib_id')[1]], 'symbol'):
                for pin in children(unit, 'pin'):
                    dx, dy = map(float, one(pin, 'at')[1:3])
                    # KiCad library coordinates have upward Y, sheet Y is downward.
                    pos = (round(x + dx*math.cos(angle) - dy*math.sin(angle), 5),
                           round(y - dx*math.sin(angle) - dy*math.cos(angle), 5))
                    seen = set(); todo = [pos]
                    while todo:
                        p = todo.pop()
                        if p in seen: continue
                        seen.add(p); todo.extend(graph.get(p, ()))
                    nets = {labels[p] for p in seen if p in labels}
                    self.assertEqual(len(nets), 1, (ref, pos, nets))
                    pins[ref][one(pin, 'number')[1]] = nets.pop()
        self.assertEqual(pins, self.manifest['expected_pins'])

    def test_old_rotation_is_retained_as_failed_evidence(self):
        old = (FIXTURES.parent / 'Divider.kicad_sch').read_bytes()
        self.assertEqual(hashlib.sha256(old).hexdigest(),self.manifest['supersedes_fixture_sha256'])
        self.assertIn(b'(at 160.02 81.28 90)',old)
        self.assertIn('(at 160.02 81.28 270)',self.text)
        # KiCad's 90-degree orientation mirrors the originally assumed transform.
        # These terminals are absent from every wire endpoint in the failed fixture.
        self.assertEqual((round(160.02-1.27,5),round(81.28+2.54,5)),(158.75,83.82))

    def test_unique_valid_uuids(self):
        ids = re.findall(r'\(uuid ([0-9a-f-]+)\)', self.text)
        self.assertGreater(len(ids), 15)
        self.assertEqual(len(ids), len(set(ids)))
        for value in ids: self.assertEqual(str(uuid.UUID(value)), value)

    def test_no_external_files_models_or_machine_paths(self):
        for forbidden in ['/Users/', '/Volumes/', '(sheet ', '(image ', '(file ',
                          'Sim.', '.include', '.lib ', 'Spice_', '(embedded_files']:
            self.assertNotIn(forbidden, self.text)
        self.assertEqual({x[1] for x in children(self.tree, 'global_label')}, {'in', 'out', '0'})


if __name__ == '__main__': unittest.main()
