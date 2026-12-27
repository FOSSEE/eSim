"""Next-candidate primitive analyses; no changes to build-6 code or grants.

Reuses the verified XML validator/converter. Deck preparation and parsing do not
execute a program. DC operating point, ascending sweep and initially uncharged
RC transient are distinct explicit contracts; raw SPICE commands are never input.
"""
from dataclasses import dataclass
import math
from pathlib import Path
import re
import tempfile

from ..simulation_candidate import basic
from ..project_candidate.runtime_paths import IsolationError
from .ac import ACSweep, excite, parse_complex


@dataclass(frozen=True)
class OperatingPoint:
    pass


@dataclass(frozen=True)
class DCSweep:
    source: str = 'V1'
    start: str = '0'
    stop: str = '5'
    step: str = '1'


@dataclass(frozen=True)
class Transient:
    step: str = '10u'
    stop: str = '5m'
    initial_zero: bool = True


@dataclass(frozen=True)
class RLCTransient:
    """Explicit opt-in for initially uncharged capacitors/zero-current inductors."""
    step: str = '1u'
    stop: str = '2m'
    initial_zero: bool = True


PLOTS = {OperatingPoint: 'Operating Point', DCSweep: 'DC transfer characteristic',
         Transient: 'Transient Analysis', RLCTransient: 'Transient Analysis', ACSweep: 'AC Analysis'}


def build_deck(xml, scratch, analysis):
    root, refs, nodes = basic.validated_xml(xml)
    if type(analysis) not in PLOTS:
        raise IsolationError('Choose a supported typed analysis; raw commands are forbidden')
    # Basic graph connectivity is not enough for DC: capacitors/current sources
    # supply no DC voltage reference. Reject islands before starting ngspice.
    graph = {node: set() for node in (*nodes, '0')}; pins = {r: {} for r in refs}
    for net in root.findall('./nets/net'):
        label = net.get('name').lower()
        label = '0' if label in {'0', 'gnd', 'esim_gnd'} else label
        for node in net.findall('node'):
            pins[node.get('ref').lower()][node.get('pin')] = label
    for ref, pair in pins.items():
        if ref[0] in 'rlv':
            a, b = pair['1'], pair['2']; graph[a].add(b); graph[b].add(a)
    reached = {'0'}; pending = ['0']
    while pending:
        for node in graph[pending.pop()] - reached:
            reached.add(node); pending.append(node)
    if reached != set(graph):
        raise IsolationError('Circuit has no DC reference for every node; unsupported floating topology')
    source = next((ref for ref in refs if ref[0] in 'vi'), None)
    if source is None:
        raise IsolationError('At least one independent source is required')
    # The validated build-6 converter already checks exact devices, values and
    # vector identities. Reuse its connectivity, replacing only generated control
    # commands, never accepting control text from a project/editor.
    seed, vectors = basic.convert_xml(xml, scratch, basic.Sweep(source=source, stop='1', step='1'))
    prefix = seed.decode('ascii').split('.control\n', 1)[0]
    if type(analysis) is OperatingPoint:
        command = 'op'
    elif type(analysis) is DCSweep:
        start, stop, step = [basic.number(v) for v in (analysis.start, analysis.stop, analysis.step)]
        if (not isinstance(analysis.source, str) or analysis.source.lower() not in refs
                or analysis.source[0].lower() not in 'vi' or step <= 0 or stop <= start
                or (stop-start)/step + 1 > basic.MAX_POINTS):
            raise IsolationError('Invalid or oversized independent-source DC sweep')
        command = f'dc {analysis.source.lower()} {analysis.start} {analysis.stop} {analysis.step}'
    elif type(analysis) is ACSweep:
        prefix = excite(prefix, refs, analysis)
        command = f'ac lin {analysis.points} {analysis.start} {analysis.stop}'
    else:
        step, stop = basic.number(analysis.step), basic.number(analysis.stop)
        if (type(analysis.initial_zero) is not bool or not analysis.initial_zero
                or not 0 < step <= stop <= 1 or stop / step > 5000
                or (type(analysis) is Transient and any(ref[0] == 'l' for ref in refs))
                or (type(analysis) is RLCTransient and not all(
                    any(ref[0] == kind for ref in refs) for kind in 'rlc'))
                or not any(ref[0] == 'c' for ref in refs)):
            raise IsolationError('Bounded zero-state RC/RLC transient with declared components required')
        # uic means capacitor state begins at zero, not the final DC solution.
        # This explicitly qualifies a DC-source charging response, not PULSE/AC.
        command = f'tran {analysis.step} {analysis.stop} uic'
    return (prefix + '.control\nset filetype=ascii\n' + command + '\nwrite result.raw '
            + ' '.join(vectors) + '\nquit\n.endc\n.end\n').encode(), vectors


def parse_result(raw, analysis):
    if type(analysis) not in PLOTS:
        raise IsolationError('Unknown result analysis contract')
    if type(analysis) is ACSweep:
        return parse_complex(raw, analysis)
    if type(analysis) is DCSweep:
        trace = basic.parse_ascii_raw(raw)
        start, stop, step = [basic.number(v) for v in (analysis.start, analysis.stop, analysis.step)]
        if step <= 0 or stop <= start or (stop-start)/step + 1 > basic.MAX_POINTS:
            raise IsolationError('Invalid sweep result contract')
        points = int(math.floor((stop-start)/step+1e-9))+1
        if len(trace.rows) != points or any(abs(row[0]-(start+i*step)) > 1e-9*max(1,abs(row[0])) for i,row in enumerate(trace.rows)):
            raise IsolationError('Saved sweep scale does not match declared analysis')
        return trace
    if not isinstance(raw, bytes) or not 0 < len(raw) <= basic.MAX_RAW:
        raise IsolationError('Bounded ASCII result required')
    try:
        lines = raw.decode('ascii').splitlines()
        vi = lines.index('Variables:'); di = lines.index('Values:')
        headers = {}
        for line in lines[:vi]:
            key, value = line.split(':', 1)
            if key in headers: raise ValueError('Duplicate header')
            headers[key] = value.strip()
        if headers['Flags'] != 'real' or headers['Plotname'] != PLOTS[type(analysis)]:
            raise ValueError('Result does not match the declared real analysis')
        count, points = int(headers['No. Variables']), int(headers['No. Points'])
        if not 1 <= count <= 513 or not 1 <= points <= basic.MAX_POINTS:
            raise ValueError('Invalid dimensions')
        if type(analysis) is OperatingPoint and points != 1:
            raise ValueError('Operating point must have one row')
        if type(analysis) in (Transient,RLCTransient) and (points < 2 or count < 2):
            raise ValueError('Transient requires time plus at least one voltage trace')
        variables = [line.split() for line in lines[vi+1:di]]
        if len(variables) != count or any(len(row) != 3 or row[0] != str(i) for i, row in enumerate(variables)):
            raise ValueError('Malformed variable declarations')
        names = tuple(row[1] for row in variables); units = tuple(row[2] for row in variables)
        # ngspice postcoms.c::com_write adds a default scale if vec_eq did not
        # find it among requested vectors; rawfile.c puts scale first. In OP,
        # this can duplicate the first
        # requested voltage name. Admit only this first/second pair and require
        # exact equality of their data below. Keep both columns, labeling scale.
        scale_duplicate = (type(analysis) is OperatingPoint and count >= 2
            and names[0] == names[1] and units[0] == units[1] == 'voltage'
            and len(set(n.lower() for n in names[1:])) == count-1)
        if len(set(n.lower() for n in names)) != count and not scale_duplicate:
            raise ValueError('Duplicate vector')
        for i, (name, unit) in enumerate(zip(names, units)):
            if type(analysis) in (Transient,RLCTransient) and i == 0:
                if (name, unit) != ('time', 'time'): raise ValueError('Missing time scale')
            elif not re.fullmatch(r'v\([A-Za-z_][A-Za-z_0-9]*\)', name) or unit != 'voltage':
                raise ValueError('Unsupported voltage vector')
        values = [line.split() for line in lines[di+1:] if line.strip()]
        if len(values) != points*count: raise ValueError('Missing/trailing samples')
        rows = []
        for i in range(points):
            block = values[i*count:(i+1)*count]
            if len(block[0]) != 2 or block[0][0] != str(i) or any(len(v) != 1 for v in block[1:]):
                raise ValueError('Malformed sample sequence')
            row = tuple(float(v[-1]) for v in block)
            if not all(math.isfinite(v) for v in row): raise ValueError('Nonfinite result')
            if scale_duplicate and row[0] != row[1]: raise ValueError('Inconsistent implicit OP scale')
            if type(analysis) in (Transient,RLCTransient):
                if row[0] < 0 or row[0] > basic.number(analysis.stop)*(1+1e-9):
                    raise ValueError('Time outside declared interval')
                if rows and row[0] <= rows[-1][0]: raise ValueError('Nonascending time')
            rows.append(row)
    except (UnicodeError, ValueError, KeyError, IndexError) as exc:
        raise IsolationError('Malformed/unsupported result: '+str(exc)) from exc
    if scale_duplicate:names=(names[0]+' [scale]',)+names[1:]
    return basic.Trace(names, units, tuple(rows))


class AnalysisSession:
    def __init__(self, project, xml_transform=None):
        self.project = project
        self.xml_transform = xml_transform

    def prepare(self, xml_leaf, deck_leaf, analysis):
        p = self.project; p.check()
        if p.current is None or p.dirty:
            raise IsolationError('Open a managed project and save unsaved text first')
        if Path(xml_leaf).suffix != '.xml' or Path(deck_leaf).suffix != '.cir':
            raise IsolationError('Managed XML input and new CIR destination required')
        source = p.store.project_file(p.current, xml_leaf)
        if source.stat().st_size > basic.MAX_XML: raise IsolationError('XML size limit')
        tmp = p.store.target('tmp'); tmp.mkdir(exist_ok=True)
        with tempfile.TemporaryDirectory(prefix='analysis-', dir=tmp) as scratch:
            raw=p.store.read(source)
            if self.xml_transform is not None:raw=self.xml_transform(raw)
            deck, vectors = build_deck(raw, scratch, analysis)
        output = p.store.project_file(p.current, deck_leaf)
        p.store.write(output, deck)
        return output, vectors

    def result(self, leaf, analysis):
        p = self.project; p.check()
        if p.current is None or Path(leaf).suffix != '.raw': raise IsolationError('Managed RAW result required')
        path = p.store.project_file(p.current, leaf)
        if path.stat().st_size > basic.MAX_RAW: raise IsolationError('Result size limit')
        return parse_result(p.store.read(path), analysis)
