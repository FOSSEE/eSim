"""Compare bounded butterfly-square estimates across completed grid cases."""

import json
import math
from pathlib import Path


def summarize(folder, rows):
    """Return the smallest margin among the completed grid cases."""
    completed = []
    for row in rows:
        if row['execution'] != 'succeeded':
            continue
        case = row['case']
        if Path(case).name != case or case in ('', '.', '..'):
            raise ValueError('Invalid grid case directory')
        result = json.loads((folder / case / 'result.json').read_text())
        lower, upper = result['limiting_lower_v'], result['limiting_upper_v']
        if not (
            math.isfinite(lower)
            and math.isfinite(upper)
            and 0 <= lower <= upper
        ):
            raise ValueError('Invalid limiting square bounds in ' + case)
        completed.append(
            dict(
                case=case,
                label=row['label'],
                lower_v=lower,
                upper_v=upper,
                possible_limiting_states=result['limiting_state_candidates'],
            )
        )
    upper = min((r['upper_v'] for r in completed), default=None)
    return dict(
        measurement='butterfly_square_side',
        completed=len(completed),
        total=len(rows),
        minimum_lower_v=min((r['lower_v'] for r in completed), default=None),
        minimum_upper_v=upper,
        candidates=[r for r in completed if r['lower_v'] <= upper],
    )


def caption(summary):
    """Describe a grid summary in one sentence."""
    coverage = f"{summary['completed']}/{summary['total']} cases completed"
    if not summary['candidates']:
        return 'No grid minimum available. ' + coverage + '.'
    labels = ', '.join(r['label'] for r in summary['candidates'])
    return (
        f"Lowest butterfly square: {1000*summary['minimum_lower_v']:.3f} mV"
        f" ({labels}). {coverage}."
    )
