"""Typed, bounded small-signal AC preparation and strict complex ASCII results.

Synthetic coverage is not native AC qualification. No process execution, models,
user control commands or changes to the qualified Build 7 divider path.
"""
from dataclasses import dataclass
import math
import re
from ..simulation_candidate.basic import MAX_RAW, Trace, number
from ..project_candidate.runtime_paths import IsolationError


@dataclass(frozen=True)
class ACSweep:
    source: str = 'V1'
    start: str = '10'
    stop: str = '100k'
    points: int = 101


@dataclass(frozen=True)
class ComplexTrace:
    names: tuple
    units: tuple
    rows: tuple


def frequencies(analysis):
    if type(analysis) is not ACSweep:
        raise IsolationError('Typed AC contract required')
    start, stop = number(analysis.start), number(analysis.stop)
    if (not isinstance(analysis.source, str)
            or not re.fullmatch(r'V[1-9][0-9]*', analysis.source, re.I)
            or type(analysis.points) is not int or not 2 <= analysis.points <= 4096
            or not 0 < start < stop <= 1e9):
        raise IsolationError('AC requires a named voltage source and bounded linear frequency grid')
    return tuple(start + i*(stop-start)/(analysis.points-1) for i in range(analysis.points))


def excite(prefix, refs, analysis):
    """Add a fixed 1 V, zero-phase AC stimulus to one validated literal source."""
    frequencies(analysis)
    ref = analysis.source.lower()
    if ref not in refs:
        raise IsolationError('AC source is absent from this validated circuit')
    lines = prefix.splitlines(); found = 0
    for i, line in enumerate(lines):
        fields = line.split()
        if fields and fields[0] == ref:
            if len(fields) != 4 or fields[3] != refs[ref][1]:
                raise IsolationError('Unexpected converted AC source')
            # Preserve the declared DC bias, add only generated fixed AC terms.
            lines[i] = ' '.join(fields[:3] + ['DC', fields[3], 'AC', '1', '0'])
            found += 1
    if found != 1:
        raise IsolationError('Exactly one converted AC source is required')
    return '\n'.join(lines) + '\n'


def parse_complex(raw, analysis):
    expected = frequencies(analysis)
    if not isinstance(raw, bytes) or not 0 < len(raw) <= MAX_RAW:
        raise IsolationError('Bounded ASCII AC result required')
    try:
        lines = raw.decode('ascii').splitlines()
        vi, di = lines.index('Variables:'), lines.index('Values:')
        headers = {}
        for line in lines[:vi]:
            key, value = line.split(':', 1)
            if key in headers: raise ValueError('Duplicate header')
            headers[key] = value.strip()
        if headers['Flags'] != 'complex' or headers['Plotname'] != 'AC Analysis':
            raise ValueError('Expected complex AC analysis')
        count, points = int(headers['No. Variables']), int(headers['No. Points'])
        if not 2 <= count <= 513 or points != len(expected):
            raise ValueError('AC dimensions differ from contract')
        variables = [line.split() for line in lines[vi+1:di]]
        if len(variables) != count or any(len(v) != 3 or v[0] != str(i) for i,v in enumerate(variables)):
            raise ValueError('Malformed variables')
        names = tuple(v[1] for v in variables); units = tuple(v[2] for v in variables)
        if (names[0] != 'frequency' or units[0] != 'frequency'
                or len(set(n.lower() for n in names)) != count
                or any(not re.fullmatch(r'v\([A-Za-z_][A-Za-z_0-9]*\)', n) for n in names[1:])
                or any(u != 'voltage' for u in units[1:])):
            raise ValueError('Ambiguous AC signal names or units')
        values = [line.split() for line in lines[di+1:] if line.strip()]
        if len(values) != count*points: raise ValueError('Truncated/trailing AC data')
        rows = []
        for i, frequency in enumerate(expected):
            block = values[i*count:(i+1)*count]
            if len(block[0]) != 2 or block[0][0] != str(i) or any(len(v) != 1 for v in block[1:]):
                raise ValueError('Malformed AC sample sequence')
            row = []
            for item in block:
                pair = item[-1].split(',')
                if len(pair) != 2: raise ValueError('Explicit real/imaginary pair required')
                real, imag = map(float, pair)
                if not math.isfinite(real) or not math.isfinite(imag): raise ValueError('Nonfinite AC data')
                row.append(complex(real, imag))
            if row[0].imag != 0 or abs(row[0].real-frequency) > 1e-8*max(1,frequency):
                raise ValueError('Frequency grid differs from declared linear AC sweep')
            rows.append(tuple(row))
        return ComplexTrace(names, units, tuple(rows))
    except (UnicodeError, ValueError, KeyError, IndexError) as exc:
        raise IsolationError('Malformed/unsupported AC result: '+str(exc)) from exc


def display_trace(trace):
    """Keep complex source data; explicitly label magnitude volts and phase degrees."""
    if type(trace) is not ComplexTrace or not trace.rows:
        raise IsolationError('Complex AC trace required for projection')
    names = ('frequency',) + tuple(label for name in trace.names[1:]
                                 for label in ('|'+name+'|', 'phase('+name+')'))
    units = ('Hz',) + ('V', 'degrees')*(len(trace.names)-1)
    rows = tuple((row[0].real,) + tuple(value for z in row[1:]
                 for value in (abs(z), math.degrees(math.atan2(z.imag, z.real))))
                 for row in trace.rows)
    return Trace(names, units, rows)
