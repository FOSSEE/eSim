"""Bounded adapter for the attributed eSim vsdsram_sky130 reference cell.

No simulator or GUI calls. Unknown topology is rejected rather than guessed.
"""

from dataclasses import dataclass, replace
from decimal import Decimal, InvalidOperation

PORTS = ('vdd', 'wl', 'bl', 'blbar', 'q', 'qbar', 'gnd')
N = 'sky130_fd_pr__nfet_01v8'
P = 'sky130_fd_pr__pfet_01v8'


class SourceError(ValueError):
    """The cell is not the supported reference 6T cell."""


@dataclass(frozen=True)
class Device:
    """One transistor of the cell."""

    name: str
    nodes: tuple
    model: str
    w: Decimal
    l: Decimal


REFERENCE = (
    Device(
        'xm1', ('q', 'qbar', 'gnd', 'gnd'), N, Decimal('.42'), Decimal('.21')
    ),
    Device(
        'xm2', ('q', 'qbar', 'vdd', 'vdd'), P, Decimal('.84'), Decimal('.21')
    ),
    Device(
        'xm3', ('qbar', 'q', 'gnd', 'gnd'), N, Decimal('.42'), Decimal('.21')
    ),
    Device(
        'xm4', ('qbar', 'q', 'vdd', 'vdd'), P, Decimal('.84'), Decimal('.21')
    ),
    Device('xm5', ('bl', 'wl', 'q', 'gnd'), N, Decimal('.42'), Decimal('.21')),
    Device(
        'xm6',
        ('blbar', 'wl', 'qbar', 'gnd'),
        N,
        Decimal('.42'),
        Decimal('.21'),
    ),
)


def read_reference(text):
    """Read the six transistors and check them against the reference."""
    rows = [
        s.strip().lower()
        for s in text.splitlines()
        if s.strip() and not s.lstrip().startswith('*')
    ]
    if not rows or rows[0].split() != ['.subckt', 'vsdsram_sky130', *PORTS]:
        raise SourceError('Reference name or port order differs')
    if rows[-1].split() not in (['.ends'], ['.ends', 'vsdsram_sky130']):
        raise SourceError('Missing or mismatched .ends')
    devices = []
    for row in rows[1:-1]:
        t = row.split()
        if len(t) != 8 or not t[0].startswith('x'):
            raise SourceError('Unsupported reference statement: ' + row)
        try:
            params = dict(x.split('=') for x in t[6:])
            if set(params) != {'w', 'l'}:
                raise SourceError('Expected one w and one l')
            d = Device(
                t[0],
                tuple(t[1:5]),
                t[5],
                Decimal(params['w']),
                Decimal(params['l']),
            )
            if not all(v.is_finite() and v > 0 for v in (d.w, d.l)):
                raise SourceError('Invalid dimensions')
        except (InvalidOperation, ValueError) as exc:
            raise SourceError('Invalid device parameters: ' + row) from exc
        devices.append(d)
    if len(devices) != 6 or len({d.name for d in devices}) != 6:
        raise SourceError('Expected six distinct devices')
    devices = tuple(sorted(devices, key=lambda d: d.name))
    if devices != REFERENCE:
        raise SourceError(
            'Topology/model/dimensions differ from frozen reference'
        )
    return devices


def gate_adapter(devices):
    """Connect the four inverter gates to separate ports."""
    if tuple(devices) != REFERENCE:
        raise SourceError('Gate adapter accepts only verified reference')
    return tuple(
        (
            replace(
                d, nodes=(d.nodes[0], 'gq' if i < 2 else 'gqb', *d.nodes[2:])
            )
            if i < 4
            else d
        )
        for i, d in enumerate(devices)
    )


def gate_cell(devices):
    """Return the netlist of the cell with separate gate ports."""
    rows = [
        '* Adapted from eSim vsdsram_sky130; original and licenses retained.',
        '* Only four inverter gate connections changed; extra ports gq gqb.',
        '.subckt sram_gate_access ' + ' '.join((*PORTS, 'gq', 'gqb')),
    ]
    rows += [
        f'{d.name} {" ".join(d.nodes)} {d.model} w={d.w} l={d.l}'
        for d in gate_adapter(devices)
    ]
    return '\n'.join([*rows, '.ends sram_gate_access', ''])
