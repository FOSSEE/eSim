"""Compare a margin with the sweep step used to measure it."""


def screen_resolution(result, step_uv):
    """Report whether the margin is larger than one sweep step."""
    step = step_uv / 1e6
    lower = result['limiting_lower_v']
    return {
        'sweep_step_v': step,
        'geometry_bracket_width_v': result['limiting_upper_v'] - lower,
        'resolution_screen': (
            'at_or_below_one_step' if lower <= step else 'above_one_step'
        ),
    }
