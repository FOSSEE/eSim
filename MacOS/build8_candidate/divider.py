"""Fixed-fixture electrical checks around the existing pinned converter.

No process execution, resource omission, metadata filtering or implicit net
renaming. Real KiCad output remains unqualified until an approved export passes.
"""
from dataclasses import dataclass
import hashlib
from ..simulation_candidate.basic import (
    Sweep, convert_xml, number, parse_ascii_raw, validated_xml,
)
from ..project_candidate.runtime_paths import IsolationError


EXPECTED_PINS = {
    'r1': {'1': 'in', '2': 'out'},
    'r2': {'1': 'out', '2': '0'},
    'v1': {'1': 'in', '2': '0'},
}
EXPECTED_VALUES = {'r1': 1000.0, 'r2': 1000.0, 'v1': 5.0}


@dataclass(frozen=True)
class PreparedDivider:
    xml_sha256: str
    deck_sha256: str
    deck: bytes
    vectors: tuple
    components: tuple
    expected_samples: tuple


def inspect_divider(raw):
    """Require the exact reviewed terminals, polarity and numerical values."""
    root, refs, nodes = validated_xml(raw)  # Preserve every existing refusal.
    if set(refs) != set(EXPECTED_VALUES) or nodes != ('in', 'out'):
        raise IsolationError('Export is not the reviewed three-device divider')
    values = {ref: number(value) for ref, (_, value) in refs.items()}
    if values != EXPECTED_VALUES:
        raise IsolationError('Divider component values differ from the reviewed fixture')
    pins = {ref: {} for ref in refs}
    for net in root.findall('./nets/net'):
        label = net.get('name').lower()
        label = '0' if label in {'0', 'gnd', 'esim_gnd'} else label
        for terminal in net.findall('node'):
            pins[terminal.get('ref').lower()][terminal.get('pin')] = label
    if pins != EXPECTED_PINS:
        raise IsolationError('Exported divider terminals/source polarity differ from fixture')
    return tuple((ref, pins[ref]['1'], pins[ref]['2'], refs[ref][1])
                 for ref in sorted(refs))


def prepare_divider(raw, scratch):
    """Convert only validated input; no ngspice or KiCad is invoked."""
    components = inspect_divider(raw)
    deck, vectors = convert_xml(raw, scratch, Sweep())
    if vectors != ('v(in)', 'v(out)'):
        raise IsolationError('Unexpected exported signal mapping')
    expected = {ref: (a, b, value) for ref, a, b, value in components}
    actual = {}
    for line in deck.decode('ascii').splitlines():
        if line and line[0].lower() in 'rv' and not line.startswith('*'):
            fields = line.split()
            if len(fields) != 4 or fields[0] in actual:
                raise IsolationError('Ambiguous generated SPICE device')
            actual[fields[0]] = tuple(fields[1:])
    if actual != expected or b'dc v1 0 5 1\n' not in deck:
        raise IsolationError('Generated SPICE does not preserve reviewed device topology')
    ratio = EXPECTED_VALUES['r2'] / (EXPECTED_VALUES['r1'] + EXPECTED_VALUES['r2'])
    samples = tuple((float(i), float(i), i * ratio) for i in range(6))
    return PreparedDivider(hashlib.sha256(raw).hexdigest(),
                           hashlib.sha256(deck).hexdigest(), deck, vectors,
                           components, samples)


def verify_divider_result(raw):
    """Read existing simulator output, never manufacture or execute it."""
    trace = parse_ascii_raw(raw)
    if trace.names not in {('v(v-sweep)', 'v(in)', 'v(out)'),
                           ('v-sweep', 'v(in)', 'v(out)')} or len(trace.rows) != 6 \
            or trace.units != ('voltage', 'voltage', 'voltage'):
        raise IsolationError('Expected six real divider sweep samples and exact signals')
    error = max(abs(value - expected)
                for i, row in enumerate(trace.rows)
                for value, expected in zip(row, (float(i), float(i), i / 2)))
    if error > 1e-6:
        raise IsolationError('Divider numerical output does not match circuit theory')
    return trace, error
