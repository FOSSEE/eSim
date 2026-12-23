"""Match a saved run to stored transient tests of the same circuit."""

import hashlib
import json
from pathlib import Path
from .cell_adapter import read_reference, gate_cell


def match(folder):
    """Return the stored transient test that applies to this run."""
    try:
        catalog = json.loads(
            Path(__file__).with_name('transient_catalog.json').read_text()
        )
        cfg = json.loads((folder / 'settings.json').read_text())
        if cfg['mode'] != 'read' or cfg['variant'] != 'reference':
            return None
        identity = json.loads((folder / 'provenance.json').read_text())
        if (
            identity['corner'] != 'tt'
            or identity['executable_sha256'] != catalog['executable_sha256']
            or identity['model_inventory'] != catalog['model_inventory']
        ):
            return None
        gate = gate_cell(
            read_reference(
                (folder / 'original.sub').read_text(encoding='utf-8-sig')
            )
        )
        if (
            hashlib.sha256(gate.encode()).hexdigest()
            != catalog['gate_text_sha256']
        ):
            return None
        record = next(
            (
                r
                for r in catalog['conditions']
                if r['vdd'] == cfg['vdd']
                and r['temperature'] == cfg['temperature']
            ),
            None,
        )
        if record is None:
            return None
        return dict(
            record,
            scope=catalog['scope'],
            evidence_archive=catalog['evidence_archive'],
        )
    except (OSError, ValueError, KeyError):
        return None


def caption(record):
    """Describe a matched transient test."""
    if not record:
        return ''
    return (
        'Independent transient test: opposing 330 mV sources, beginning from'
        ' 300 mV DC prebias. '
        + (
            'Both stored states retained and recovered after the defined'
            ' bipolar pulses and return to prebias.'
            if record['outcome'] == 'retained_and_recovered'
            else (
                'Storage-order loss was observed in both states; each run'
                ' stopped at the first crossing.'
            )
        )
        + ' '
        + record['scope']
    )


def label(record):
    """Return a short table label for a transient test."""
    return (
        '330 mV: recovered'
        if record['outcome'] == 'retained_and_recovered'
        else '330 mV: state loss'
    )
