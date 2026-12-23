"""Compare measured margins with the margin that the user requires."""

import json
from .replay import replay
from . import electrical, transient_evidence
from .resolution import screen_resolution


def verdict(result, settings, target_mv):
    """Return the assessment text for one result and target in mV."""
    if result['model_domain_status'] != 'within_documented_terminal_ranges':
        return 'Diagnostic only'
    if (
        screen_resolution(result, settings['step_uv'])['resolution_screen']
        == 'at_or_below_one_step'
    ):
        return 'Unresolved near zero'
    if target_mv <= 0:
        return 'Set a margin target'
    if result['limiting_lower_v'] * 1000 >= target_mv:
        return 'Meets geometric target'
    if result['limiting_upper_v'] * 1000 < target_mv:
        return 'Below geometric target'
    return 'Unresolved at target'


def collect(folder, target_mv=0):
    """Return one table row for each saved case in a run folder."""
    grid = folder / 'grid.json'
    cases = (
        json.loads(grid.read_text())
        if grid.exists()
        else [dict(case='', label='Selected condition')]
    )
    rows = []
    for case in cases:
        directory = folder / case['case']
        row = dict(
            condition=case['label'],
            case=case['case'],
            margin_mv=None,
            assessment='Unresolved',
            evidence='Unavailable',
        )
        try:
            replay(directory)
            settings = json.loads((directory / 'settings.json').read_text())
            result = json.loads((directory / 'result.json').read_text())
            record = electrical.match(directory)
            transient = transient_evidence.match(directory)
            row.update(
                transient_test=transient,
                condition=(
                    f"{settings['vdd']:g} V / {settings['temperature']} °C"
                ),
                margin_mv=result['limiting_lower_v'] * 1000,
                assessment=verdict(result, settings, target_mv),
                evidence=(
                    transient_evidence.label(transient)
                    if transient
                    else (
                        'Archived cross-check'
                        if record['status'] == 'matched_archived_endpoints'
                        else 'Geometry only'
                    )
                ),
                settings=settings,
                result=result,
            )
        except (OSError, ValueError, KeyError) as exc:
            row['reason'] = str(exc)
        rows.append(row)
    return rows
