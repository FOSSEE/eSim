"""Recompute both square sizes from a saved run without starting ngspice."""

import argparse
import json
from pathlib import Path

if __package__:
    from .measure import derive, load, sha256
    from . import electrical
else:
    from measure import derive, load, sha256
    import electrical


def verify_geometry(folder):
    """Recompute the geometry and compare it with the saved result."""
    provenance = load(folder / 'provenance.json')
    for name, key in [
        ('original.sub', 'source_sha256'),
        ('cell.sub', 'cell_sha256'),
    ]:
        if sha256(folder / name) != provenance[key]:
            raise ValueError('Cell identity changed: ' + name)
    for side in ('q', 'qb'):
        directory = folder / side
        validation = load(directory / 'validation.json')
        for name, key in [
            ('driver.cir', 'driver_sha256'),
            ('circuit.cir', 'deck_sha256'),
        ]:
            if sha256(directory / name) != validation[key]:
                raise ValueError('Case input changed: ' + name)
    if (
        sha256(Path(__file__).with_name('butterfly_geometry.py'))
        != provenance['geometry_sha256']
    ):
        raise ValueError(
            'The geometry implementation differs from the saved run.'
        )
    _, geometry = derive(folder)
    saved = load(folder / 'result.json')
    serialized = json.loads(json.dumps(geometry, allow_nan=False))
    if any(saved.get(key) != value for key, value in serialized.items()):
        raise ValueError(
            'Saved geometry differs from the independently replayed result.'
        )
    return {
        lobe['state_side']: lobe['side_lower_v'] for lobe in geometry['lobes']
    }


def replay(folder):
    """Verify a completed case and return its two margins."""
    if load(folder / 'status.json')['execution'] != 'succeeded':
        raise ValueError('The saved case did not complete.')
    values = verify_geometry(folder)
    evidence = folder / 'electrical_evidence.json'
    if evidence.exists():
        recorded = load(evidence)
        expected = electrical.match(folder)
        # Earlier endpoint-only exports predate the sampled stability study.
        if 'sampled_stability' not in recorded:
            expected.pop('sampled_stability', None)
        if recorded != expected:
            raise ValueError(
                'Saved electrical evidence differs from the applicable'
                ' archived evidence.'
            )
    return values


if __name__ == '__main__':
    p = argparse.ArgumentParser()
    p.add_argument('folder', type=Path)
    folder = p.parse_args().folder
    cases = (
        load(folder / 'grid.json')
        if (folder / 'grid.json').is_file()
        else None
    )
    if cases is None:
        print(replay(folder))
    else:
        for row in cases:
            case = folder / Path(row['case']).name
            print(
                row['label'],
                (
                    replay(case)
                    if row['execution'] == 'succeeded'
                    else row['execution']
                ),
            )
