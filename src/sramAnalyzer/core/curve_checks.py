"""Check simulator output and DC transfer curves before they are measured."""

import math
import re

if __package__:
    from .cell_adapter import REFERENCE
    from .native_data import DataError
else:
    from cell_adapter import REFERENCE
    from native_data import DataError


def parse_model_mapping(text):
    """Return the model, width and length that ngspice used per device."""
    if (
        text.count('SRAM_MODELS_BEGIN') != 1
        or text.count('SRAM_MODELS_END') != 1
    ):
        raise DataError('Missing or repeated model evidence block')
    block = text.split('SRAM_MODELS_BEGIN', 1)[1].split('SRAM_MODELS_END', 1)[
        0
    ]
    mappings = {}
    pattern = re.compile(
        r'^\s*(m\.xcell\.xm([1-6])\.msky130_fd_pr__([np]fet_01v8)):\s*$'
    )
    current = None
    for line in block.splitlines():
        match = pattern.match(line.lower())
        if match:
            key = 'xm' + match.group(2)
            if key in mappings:
                raise DataError('Duplicate model instance')
            current = {'instance': match.group(1), 'family': match.group(3)}
            mappings[key] = current
        elif current and (
            field := re.match(
                r'^\s*(model|l|w)\b\s*(?:=\s*)?(\S+)\s*$', line, re.I
            )
        ):
            key, value = field.group(1).lower(), field.group(2)
            if key in current:
                raise DataError('Duplicate model field')
            current[key] = value if key == 'model' else float(value)
        elif line.strip() and (not line[0].isspace() or ' models (' in line):
            current = None
    if set(mappings) != {f'xm{i}' for i in range(1, 7)}:
        raise DataError('Did not capture all six native transistor mappings')
    for key, item in mappings.items():
        if not all(k in item for k in ('model', 'l', 'w')) or not all(
            math.isfinite(item[k]) for k in ('l', 'w')
        ):
            raise DataError('Incomplete model geometry')
    return mappings


def diagnostics(stdout, stderr, case_id):
    """Collect errors, warnings and row counts from the ngspice output."""
    # Warnings are reported for review and never accepted silently.
    text = stdout + '\n' + stderr
    fatal = [
        line
        for line in text.splitlines()
        if re.search(
            r'\berror\b|\bfatal\b|aborted|timestep too small|no such'
            r' (?:vector|parameter)|no matching (?:instances|models)|unknown'
            r' (?:device|parameter|command)|could not|not found|failed',
            line,
            re.I,
        )
    ]
    warnings = [
        line
        for line in text.splitlines()
        if re.search(
            r'\bwarning\b|singular matrix|gmin stepping|source stepping',
            line,
            re.I,
        )
    ]
    markers = all(
        stdout.count(tag + case_id) == 1
        for tag in ('SRAM_RUN_BEGIN_', 'SRAM_RUN_END_')
    )
    rows = re.findall(r'No\. of Data Rows\s*:\s*(\d+)', text, re.I)
    return {
        'fatal_lines': fatal,
        'review_lines': warnings,
        'markers_present_once': markers,
        'analysis_data_row_counts': [int(x) for x in rows],
        'clear_for_automatic_continuation': (
            not fatal and not warnings and markers and len(rows) == 1
        ),
    }


CURRENTS = ('i(vdd)', 'i(vwl)', 'i(vbl)', 'i(vblb)', 'i(vclamp)')
VOLTAGES = ('v(vdd)', 'v(wl)', 'v(bl)', 'v(blb)', 'v(q)', 'v(qb)')
# Terminal pairs as (label, first node, second node); nodes are d, g, s, b.
TERMINAL_PAIRS = (('vds', 0, 2), ('vgs', 1, 2), ('vbs', 3, 2), ('vgd', 1, 0))


def check_vectors(plot, checks):
    """Return the saved vectors after checking their number and units."""
    required = VOLTAGES + CURRENTS
    data = {name: plot.column(name) for name in required}
    checks['only_expected_vectors'] = len(plot.names) == len(required) + 1
    for name in required:
        expected = 'voltage' if name.startswith('v(') else 'current'
        alias = name if name in plot.names else name[2:-1] + '#branch'
        unit = plot.units[plot.names.index(alias)]
        checks['unit_' + name] = unit == expected
    return data


def check_bias(data, mode, rules, checks, metrics):
    """Check that supplies stay at their set values and nodes stay in range."""
    common = rules['common']
    vdd = rules['conditions']['vdd_v']
    wordline = 0 if mode == 'hold' else vdd
    expected = {'vdd': vdd, 'wl': wordline, 'bl': vdd, 'blb': vdd}
    for node, target in expected.items():
        error = max(abs(x - target) for x in data[f'v({node})'])
        metrics['bias_error_' + node] = error
        checks['bias_' + node] = error <= common['bias_tolerance_v']
    slack = common['rail_slack_v']
    for node in ('q', 'qb'):
        values = data[f'v({node})']
        checks['rails_' + node] = (
            min(values) >= -slack and max(values) <= vdd + slack
        )


def check_terminals(data, count, mode, rules, checks, metrics):
    """Compare transistor terminal voltages with the documented ranges.

    Returns the excursions. In hold mode the access transistors are expected
    to leave their documented gate-source range; anything else is an error.
    """
    common = rules['common']
    tolerance = common['terminal_comparison_tolerance_v']
    limit = common['terminal_absolute_screen_v'] + tolerance
    nodes = {
        'gnd': [0.0] * count,
        'vdd': data['v(vdd)'],
        'wl': data['v(wl)'],
        'bl': data['v(bl)'],
        'blbar': data['v(blb)'],
        'q': data['v(q)'],
        'qbar': data['v(qb)'],
    }
    excursions, unexpected, records = [], [], {}
    for device in REFERENCE:
        ranges = rules['documented_terminal_ranges_v'][
            device.model.split('__')[1]
        ]
        terms = {}
        for label, first, second in TERMINAL_PAIRS:
            values = [
                a - b
                for a, b in zip(
                    nodes[device.nodes[first]], nodes[device.nodes[second]]
                )
            ]
            terms[label] = {'min_v': min(values), 'max_v': max(values)}
            checks[f'{device.name}_{label}_absolute_screen'] = (
                max(abs(x) for x in values) <= limit
            )
            if label not in ranges:
                continue
            low, high = ranges[label]
            outside = sum(
                x < low - tolerance or x > high + tolerance for x in values
            )
            terms[label]['outside_documented_range_samples'] = outside
            if not outside:
                continue
            issue = {
                'device': device.name,
                'terminal': label,
                'samples': outside,
                'range_v': [low, high],
            }
            excursions.append(issue)
            expected = (
                mode == 'hold'
                and device.name in ('xm5', 'xm6')
                and label == 'vgs'
                and max(values) <= high + tolerance
            )
            if not expected:
                unexpected.append(issue)
        records[device.name] = terms
    checks['no_unexpected_documented_domain_excursions'] = not unexpected
    metrics['terminals'] = records
    return excursions


def check_transfer(plot, data, side, rules, checks, metrics):
    """Check the sweep grid, the clamp and the shape of one transfer curve."""
    limits = rules['vtc']
    scale = [row[0] for row in plot.rows]
    output = data['v(qb)' if side == 'q' else 'v(q)']
    checks['axis_strictly_increasing'] = all(
        b > a for a, b in zip(scale, scale[1:])
    )
    checks['plot_type'] = 'dc transfer' in plot.headers['plotname'].lower()
    checks['scale_unit'] = plot.units[0] == 'voltage'
    checks['sample_count'] = len(scale) == limits['points']
    grid_error = max(
        abs(x - (limits['start_v'] + i * limits['step_v']))
        for i, x in enumerate(scale)
    )
    clamp_error = max(abs(x - y) for x, y in zip(scale, data[f'v({side})']))
    upward = (
        max(b - a for a, b in zip(output, output[1:]))
        if len(output) > 1
        else math.inf
    )
    checks['full_grid'] = grid_error <= limits['grid_tolerance_v']
    checks['clamp_tracking'] = clamp_error <= limits['clamp_tolerance_v']
    checks['decreasing_transfer'] = upward <= limits['max_upward_step_v']
    checks['high_endpoint'] = output[0] > limits['output_start_above_v']
    checks['low_endpoint'] = output[-1] < limits['output_end_below_v']
    metrics.update(
        grid_error_v=grid_error,
        clamp_error_v=clamp_error,
        max_upward_step_v=upward,
        output_start_v=output[0],
        output_end_v=output[-1],
        sample_count=len(scale),
    )


def validate_plot(plot, mode, side, rules):
    """Run every check on one transfer curve and return a summary."""
    checks, metrics = {}, {}
    data = check_vectors(plot, checks)
    check_bias(data, mode, rules, checks, metrics)
    excursions = check_terminals(
        data, len(plot.rows), mode, rules, checks, metrics
    )
    check_transfer(plot, data, side, rules, checks, metrics)
    passed = sum(checks.values())
    return {
        'checks': checks,
        'metrics': metrics,
        'passed': passed,
        'failed': len(checks) - passed,
        'domain_excursions': excursions,
        'model_domain_status': (
            'outside_documented_range'
            if excursions
            else 'within_documented_terminal_ranges'
        ),
    }
