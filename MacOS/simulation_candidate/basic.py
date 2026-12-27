"""Managed RLC circuit preparation and real-valued ngspice ASCII results.

No process launch, arbitrary SPICE execution, model lookup or implicit library
selection. This deliberately limited path reuses the pinned upstream netlister
only after validating its input. Generated decks are not simulation evidence.
"""
from dataclasses import dataclass
import math
from pathlib import Path
import re
import tempfile
from types import FunctionType
import xml.etree.ElementTree as ET

from ..project_candidate.runtime_paths import IsolationError
from .upstream.KicadNetlister import xml_to_spice_lines


# Execute the unchanged pinned function with private globals, not mutable
# monkeypatches of the upstream module. Primitive-only validation below makes
# model/subcircuit classification unnecessary. Explicit false predicates prevent
# its default filesystem scans of unapproved library/project directories.
_primitive_converter = FunctionType(
    xml_to_spice_lines.__code__,
    dict(xml_to_spice_lines.__globals__,
         _is_model_value=lambda value: False,
         _is_subcircuit_value=lambda value, directory: False),
    'primitive_xml_to_spice_lines', xml_to_spice_lines.__defaults__)

MAX_XML = 1024 * 1024
MAX_COMPONENTS = 256
MAX_RAW = 8 * 1024 * 1024
MAX_POINTS = 10000
NUMBER = re.compile(r'[+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:[eE][+-]?\d+)?(?:meg|[tgkmunpf])?', re.I)
SCALES = {'t': 1e12, 'g': 1e9, 'meg': 1e6, 'k': 1e3, 'm': 1e-3,
          'u': 1e-6, 'n': 1e-9, 'p': 1e-12, 'f': 1e-15}


def number(value):
    """SPICE M means milli; never interpret it as mega or allow expressions."""
    if not isinstance(value, str) or not NUMBER.fullmatch(value):
        raise IsolationError('Expected a finite literal SPICE number')
    suffix = re.search(r'(meg|[tgkmunpf])$', value, re.I)
    numeric = value[:suffix.start()] if suffix else value
    result = float(numeric) * (SCALES[suffix.group().lower()] if suffix else 1)
    if not math.isfinite(result):
        raise IsolationError('Nonfinite value')
    return result


def validated_xml(raw):
    """Fail on unsupported topology/fields instead of silently losing devices."""
    if not isinstance(raw, bytes) or len(raw) > MAX_XML or not raw.strip():
        raise IsolationError('Bounded nonempty XML required')
    # Reject declarations/entities before ElementTree can expand them. UTF-8
    # only, so UTF-16 cannot disguise these byte patterns.
    try:
        text = raw.decode('utf-8')
        if '<!DOCTYPE' in text.upper() or '<!ENTITY' in text.upper() or '\x00' in text:
            raise IsolationError('XML DTDs/entities/encodings outside UTF-8 are unsupported')
        root = ET.fromstring(text)
    except (UnicodeError, ET.ParseError) as exc:
        raise IsolationError('Invalid UTF-8 circuit XML') from exc
    if root.tag != 'export' or root.find('components') is None or root.find('nets') is None:
        raise IsolationError('Expected a KiCad XML export with components and nets')
    components = root.findall('./components/comp')
    if not 1 <= len(components) <= MAX_COMPONENTS:
        raise IsolationError('Component count outside limited RLC scope')
    refs = {}; pins = {}; nets = []; codes = set(); spellings = set()
    for comp in components:
        ref = comp.get('ref', '')
        if not re.fullmatch(r'[RCLVI][1-9][0-9]*', ref, re.I) or ref.lower() in refs:
            raise IsolationError('Only unique two-terminal R/C/L/V/I devices are supported')
        # Modern Sim.*, pin remapping, disabled components and model fields can
        # change electrical meaning. Require their separate review, never ignore.
        if comp.findall('./fields/field') or len(comp.findall('value')) != 1:
            raise IsolationError('Simulation fields or ambiguous values require separate support')
        value = comp.findtext('value', '').strip()
        numeric = number(value)
        if ref[0].upper() in 'RCL' and numeric <= 0:
            raise IsolationError('Passive values must be positive')
        refs[ref.lower()] = (ref, value); pins[ref.lower()] = {}
    net_elements = root.findall('./nets/net')
    if not 2 <= len(net_elements) <= 512:
        raise IsolationError('Expected a bounded connected circuit')
    for net in net_elements:
        code = net.get('code', ''); label = net.get('name', '')
        if not re.fullmatch(r'[1-9][0-9]*', code) or code in codes:
            raise IsolationError('Unique positive net codes required')
        codes.add(code)
        # Restrict spellings rather than letting sanitization collapse signals.
        if not re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*|0', label):
            raise IsolationError('Use simple ASCII node labels in this limited scope')
        node = '0' if label.lower() in {'0', 'gnd', 'esim_gnd'} else label.lower()
        if node in spellings:
            raise IsolationError('Duplicate/collapsing net labels would short distinct nets')
        spellings.add(node); nets.append(node)
        nodes = net.findall('node')
        if not nodes or len(nodes) > MAX_COMPONENTS * 2:
            raise IsolationError('Empty/oversized net')
        for connection in nodes:
            ref = connection.get('ref', '').lower(); pin = connection.get('pin', '')
            if ref not in refs or pin not in {'1', '2'} or pin in pins[ref]:
                raise IsolationError('Unknown, duplicate or unsupported device pin')
            pins[ref][pin] = node
    if '0' not in nets:
        raise IsolationError('An explicit ground net is required')
    graph = {node: set() for node in nets}
    for ref, connections in pins.items():
        if set(connections) != {'1', '2'} or connections['1'] == connections['2']:
            raise IsolationError('Every device requires two distinct connected terminals')
        a, b = connections['1'], connections['2']; graph[a].add(b); graph[b].add(a)
    reached = {'0'}; pending = ['0']
    while pending:
        for node in graph[pending.pop()] - reached:
            reached.add(node); pending.append(node)
    if reached != set(nets):
        raise IsolationError('Disconnected floating circuit island')
    return root, refs, tuple(sorted(set(nets) - {'0'}))


@dataclass(frozen=True)
class Sweep:
    source: str = 'V1'
    start: str = '0'
    stop: str = '5'
    step: str = '1'


def convert_xml(raw, scratch, sweep=Sweep()):
    """Use the actual pinned converter, then add a fixed bounded DC analysis.

    scratch must be a fresh private directory created inside the managed runtime
    by CircuitSession. No upstream generate_netlist()/subprocess function runs.
    """
    _, refs, nodes = validated_xml(raw)
    if (not isinstance(sweep.source, str) or sweep.source.lower() not in refs
            or sweep.source[0].upper() not in 'VI'):
        raise IsolationError('DC sweep requires an existing independent source')
    start, stop, step = [number(v) for v in (sweep.start, sweep.stop, sweep.step)]
    if step <= 0 or stop <= start or (stop - start) / step + 1 > MAX_POINTS:
        raise IsolationError('DC sweep must have positive bounded ascending steps')
    scratch = Path(scratch)
    xml = scratch / 'circuit.netlist.xml'
    with xml.open('xb') as handle:
        handle.write(raw)
    try:
        lines = _primitive_converter(str(xml), title='Managed basic RLC circuit', proj_dir=str(scratch))
    finally:
        xml.unlink()
    # The wrapper guarantees primitive-only, one-token literal values; verify
    # upstream output still matches every component without silently dropping it.
    devices = [line for line in lines if line and not line.startswith('*') and line != '.end']
    if len(devices) != len(refs) or {line.split()[0] for line in devices} != set(refs):
        raise IsolationError('Unexpected upstream conversion result')
    expected = {ref: value for ref, (_, value) in refs.items()}
    for line in devices:
        fields = line.split()
        if (len(fields) != 4 or fields[1] not in (*nodes, '0') or fields[2] not in (*nodes, '0')
                or fields[3] != expected[fields[0]]):
            raise IsolationError('Converted device is outside the approved primitive scope')
    vectors = tuple('v(' + node + ')' for node in nodes)
    deck = '\n'.join(lines[:-1] + [
        '.control', 'set filetype=ascii',
        f'dc {sweep.source.lower()} {sweep.start} {sweep.stop} {sweep.step}',
        'write result.raw ' + ' '.join(vectors), 'quit', '.endc', '.end', ''])
    return deck.encode(), vectors


@dataclass(frozen=True)
class Trace:
    names: tuple
    units: tuple
    rows: tuple


def parse_ascii_raw(raw):
    """Parse one real-valued ngspice ASCII plot; reject incomplete/complex data.

    This does not manufacture simulated values or claim AC complex support.
    Synthetic fixtures must be labeled as such by callers.
    """
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_RAW:
        raise IsolationError('Result exceeds bounded ASCII scope')
    try:
        lines = raw.decode('ascii').splitlines()
    except UnicodeError as exc:
        raise IsolationError('Binary/Unicode raw output unsupported') from exc
    try:
        variable_index = lines.index('Variables:'); value_index = lines.index('Values:')
        headers = {}
        for line in lines[:variable_index]:
            key, value = line.split(':', 1)
            if key in headers:
                raise ValueError('Duplicate header')
            headers[key] = value.strip()
        if headers['Flags'] != 'real' or headers['Plotname'] != 'DC transfer characteristic':
            raise ValueError('Only real DC sweep data is supported')
        count, points = int(headers['No. Variables']), int(headers['No. Points'])
        if not 2 <= count <= 513 or not 2 <= points <= MAX_POINTS:
            raise ValueError('Invalid dimensions')
        variables = [line.split() for line in lines[variable_index + 1:value_index]]
        if len(variables) != count or any(len(row) != 3 or row[0] != str(i) for i, row in enumerate(variables)):
            raise ValueError('Invalid variable sequence')
        names = tuple(row[1] for row in variables); units = tuple(row[2] for row in variables)
        if (len(set(n.lower() for n in names)) != count
                or not all(re.fullmatch(r'[A-Za-z_][A-Za-z_0-9]*|[vi]-sweep|v\(v-sweep\)|i\(i-sweep\)|v\([A-Za-z_][A-Za-z_0-9]*\)', n) for n in names)
                or any(unit not in {'voltage', 'current'} for unit in units)):
            raise ValueError('Ambiguous variables/units')
        values = [line.split() for line in lines[value_index + 1:] if line.strip()]
        if len(values) != count * points:
            raise ValueError('Missing/trailing result values')
        rows = []
        for point in range(points):
            block = values[point * count:(point + 1) * count]
            if len(block[0]) != 2 or block[0][0] != str(point) or any(len(v) != 1 for v in block[1:]):
                raise ValueError('Invalid sample sequence')
            row = tuple(float(v[-1]) for v in block)
            if not all(math.isfinite(v) for v in row):
                raise ValueError('Nonfinite sample')
            if rows and row[0] <= rows[-1][0]:
                raise ValueError('Nonascending sweep')
            rows.append(row)
    except (ValueError, KeyError, IndexError) as exc:
        raise IsolationError('Malformed or unsupported ngspice ASCII result: ' + str(exc)) from exc
    return Trace(names, units, tuple(rows))


class CircuitSession:
    """Attach bounded preparation/results to the existing owned project model.

    Never allows native execution; no execution grants are created by this API.
    Existing store boundaries, ownership and no-overwrite writes are reused.
    """
    def __init__(self, project):
        self.project = project

    def prepare(self, xml_leaf, deck_leaf='basic.cir', sweep=Sweep()):
        p = self.project; p.check()
        if p.current is None or p.dirty:
            raise IsolationError('Open a project and save/close any unsaved text first')
        if Path(xml_leaf).suffix != '.xml' or Path(deck_leaf).suffix != '.cir':
            raise IsolationError('Expected managed .xml input and a new .cir output')
        source = p.store.project_file(p.current, xml_leaf)
        if source.stat().st_size > MAX_XML:
            raise IsolationError('Oversized circuit XML')
        raw = p.store.read(source)
        tmp = p.store.target('tmp'); tmp.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='circuit-', dir=tmp) as work:
            deck, vectors = convert_xml(raw, work, sweep)
        output = p.store.project_file(p.current, deck_leaf)
        p.store.write(output, deck)  # Exclusive publish; never clobber editor content.
        return output, vectors

    def result(self, raw_leaf):
        p = self.project; p.check()
        if p.current is None or Path(raw_leaf).suffix != '.raw':
            raise IsolationError('Select a .raw file in the active managed project')
        path = p.store.project_file(p.current, raw_leaf)
        if path.stat().st_size > MAX_RAW:
            raise IsolationError('Oversized result')
        return parse_ascii_raw(p.store.read(path))

    def simulate(self):
        raise IsolationError('Native execution disabled: no qualified ngspice dependency or execution grant')
