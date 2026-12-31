"""Match a saved run to stored, separately measured electrical endpoints."""

import hashlib
import json
from pathlib import Path


def read(path):
    """Return the contents of a JSON file."""
    return json.loads(path.read_text(encoding='utf-8'))


def digest(path):
    """Return the SHA-256 of a file."""
    with path.open('rb') as stream:
        return hashlib.sha256(stream.read()).hexdigest()


def identity(folder):
    """Return one hash for the simulator, models, cell and settings."""
    provenance = read(folder / 'provenance.json')
    signature = {
        k: provenance[k]
        for k in (
            'corner',
            'executable_sha256',
            'geometry_sha256',
            'model_inventory',
        )
    }
    signature['settings'] = read(folder / 'settings.json')
    for name in (
        'original.sub',
        'cell.sub',
        'q/circuit.cir',
        'qb/circuit.cir',
        'q/driver.cir',
        'qb/driver.cir',
    ):
        signature[name] = digest(folder / name)
    return hashlib.sha256(
        json.dumps(signature, sort_keys=True, separators=(',', ':')).encode()
    ).hexdigest()


def match(folder):
    """Return the stored endpoints that apply to this run, if any."""
    unavailable = {'status': 'no_matching_evidence'}
    try:
        records = read(Path(__file__).with_name('electrical_catalog.json'))
        settings = read(folder / 'settings.json')
        record = next(
            (item for item in records if item['settings'] == settings), None
        )
        if record is None or identity(folder) != record['identity']:
            return unavailable
        if __package__:
            from .replay import verify_geometry
        else:
            from replay import verify_geometry
        verify_geometry(folder)
        result = read(folder / 'result.json')
        if (
            result['model_domain_status']
            != 'within_documented_terminal_ranges'
        ):
            return unavailable
        for side in ('q', 'qb'):
            validation = read(folder / side / 'validation.json')
            if (
                not validation['accepted']
                or digest(folder / side / 'native.raw')
                != validation['raw_sha256']
            ):
                return unavailable
        lobes = result['lobes']
        if len(lobes) != 2 or {v['state_side'] for v in lobes} != set(
            record['endpoints_v']
        ):
            return unavailable
        for v in lobes:
            lo, hi = record['endpoints_v'][v['state_side']]
            if not lo <= v['side_lower_v'] <= v['side_upper_v'] <= hi:
                return unavailable
        return dict(status='matched_archived_endpoints', **record)
    except (OSError, ValueError, TypeError, KeyError):
        return unavailable


def caption(record):
    """Describe a matched record in one paragraph."""
    if record['status'] != 'matched_archived_endpoints':
        return 'No matching independent electrical evidence.'
    endpoints = ', '.join(
        f"{side.replace('_', ' ').upper()} {lo*1000:.1f}–{hi*1000:.1f} mV"
        for side, (lo, hi) in record['endpoints_v'].items()
    )
    text = (
        f"Archived electrical endpoints (TT, 1.8 V, 27 °C): {endpoints}. "
        + record['scope']
    )
    stability = record.get('sampled_stability')
    if stability:
        levels = stability['noise_v']
        modes = stability['decaying_modes_per_state_per_point']
        text += (
            f" In both states, all {modes} modes decayed at each of"
            f" {len(levels)} sampled noise levels from {1000*levels[0]:g} to"
            f" {1000*levels[-1]:g} mV. Between-sample stability remains"
            " unverified."
        )
    return text


def save(folder):
    """Write the matched record next to the run."""
    record = match(folder)
    (folder / 'electrical_evidence.json').write_text(
        json.dumps(record, indent=2), encoding='utf-8'
    )
