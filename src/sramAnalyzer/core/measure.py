"""Simulate both butterfly curves of an SRAM cell and save the results."""

import argparse
import csv
import json
import math
import os
from pathlib import Path
import shutil
import sys

if __package__:
    from .butterfly_geometry import GeometryError, VTC, extract_vtcs
    from .grid_summary import summarize
    from .cell_adapter import read_reference
    from .model_inventory import dependency_closure, sha256
    from .native_data import DataError, IncompleteData, read_ascii
    from .resolution import screen_resolution
    from . import electrical
    from .process_runner import atomic_json, execute_process
    from .curve_checks import diagnostics, parse_model_mapping, validate_plot
else:
    from butterfly_geometry import GeometryError, VTC, extract_vtcs
    from grid_summary import summarize
    from cell_adapter import read_reference
    from model_inventory import dependency_closure, sha256
    from native_data import DataError, IncompleteData, read_ascii
    from resolution import screen_resolution
    import electrical
    from process_runner import atomic_json, execute_process
    from curve_checks import diagnostics, parse_model_mapping, validate_plot

HERE = Path(__file__).resolve().parent
WARNINGS = [
    'Warning: no graphics interface!',
    'Warning: m=xx on .subckt line will override multiplier m hierarchy!',
]


def load(path):
    """Return the contents of a JSON file."""
    return json.loads(path.read_text(encoding='utf-8'))


def failure(folder, exc):
    """Describe a failed case for its status file."""
    states = [load(p)['status'] for p in folder.glob('*/execution.json')]
    simulator = (
        'not_started'
        if not states
        else next(
            (s for s in reversed(states) if s != 'succeeded'), 'succeeded'
        )
    )
    status = (
        'cancelled'
        if isinstance(exc, InterruptedError)
        else 'timed_out' if isinstance(exc, TimeoutError) else 'failed'
    )
    if isinstance(exc, IncompleteData):
        quality = 'incomplete'
    elif isinstance(exc, DataError):
        quality = 'invalid'
    else:
        validations = [
            load(folder / side / 'validation.json')
            for side in ('q', 'qb')
            if (folder / side / 'validation.json').is_file()
        ]
        quality = (
            'valid'
            if len(validations) == 2
            and all(v['accepted'] for v in validations)
            else 'incomplete'
        )
    return dict(
        execution=status,
        simulator_execution=simulator,
        data_quality=quality,
        stability='unresolved',
        measurement=(
            'unresolved' if isinstance(exc, GeometryError) else 'not_available'
        ),
        error=str(exc),
        snm_v=None,
    )


def inputs(settings):
    """Check the settings and return the number of sweep points."""
    if settings['mode'] not in ('hold', 'read') or settings['variant'] not in (
        'reference',
        'wide_q',
    ):
        raise ValueError('Unsupported mode or cell variant')
    v, t, step = settings['vdd'], settings['temperature'], settings['step_uv']
    if not math.isfinite(v) or not 0.5 <= v <= 1.95:
        raise ValueError(
            'Supply must be between 0.5 and 1.95 V (exploratory input range).'
        )
    if abs(v * 1000 - round(v * 1000)) > 1e-7:
        raise ValueError(
            'Use supply values in whole millivolts, e.g. 1.725 V.'
        )
    if not math.isfinite(t) or not -40 <= t <= 125 or int(t) != t:
        raise ValueError(
            'Temperature must be a whole number from -40 to 125 degrees C'
            ' (exploratory).'
        )
    if step not in (250, 500, 1000):
        raise ValueError('Sweep step must be 250, 500 or 1000 microvolts.')
    return int(round(v * 1e6)) // step + 1


def grid_inputs(voltage_text, temperature_text, settings):
    """Read the grid text boxes and check every combination."""
    try:
        volts = [float(x.strip()) for x in voltage_text.split(',')]
        temps = [int(x.strip()) for x in temperature_text.split(',')]
    except ValueError as exc:
        raise ValueError(
            'Enter comma-separated voltages and whole-number temperatures.'
        ) from exc
    if len(volts) * len(temps) > 25:
        raise ValueError(
            'Limit the grid to 25 voltage/temperature combinations.'
        )
    if len(set(volts)) != len(volts) or len(set(temps)) != len(temps):
        raise ValueError('Remove duplicate grid values.')
    for v in volts:
        for t in temps:
            inputs(dict(settings, vdd=v, temperature=t))
    return volts, temps


def write_cell(source, dest, variant):
    """Write the cell netlist and return the transistor widths."""
    devices = read_reference(source.read_text(encoding='utf-8-sig'))
    rows = [
        (
            '* eSim vsdsram_sky130. Source identity is recorded in'
            ' provenance.json.'
        ),
        '.subckt vsdsram_sky130 vdd wl bl blbar q qbar gnd',
    ]
    widths = {}
    for device in devices:
        w = (
            0.48
            if variant == 'wide_q' and device.name == 'xm1'
            else float(device.w)
        )
        widths[device.name] = w
        rows.append(
            ' '.join([
                device.name,
                *device.nodes,
                device.model,
                f'w={w:g}',
                f'l={device.l}',
            ])
        )
    dest.write_text('\n'.join(rows + ['.ends vsdsram_sky130', '']))
    return widths


def derive(folder):
    """Return the saved transfer curves and their geometry."""
    settings = load(folder / 'settings.json')
    count = inputs(settings)
    curves = {}
    for side in ('q', 'qb'):
        f = folder / side
        validation = load(f / 'validation.json')
        raw = f / 'native.raw'
        if (
            not validation['accepted']
            or sha256(raw) != validation['raw_sha256']
        ):
            raise DataError('Unverified or changed transfer curve: ' + side)
        plot = read_ascii(raw)
        curves[side] = VTC(
            [r[0] for r in plot.rows],
            plot.column('v(qb)' if side == 'q' else 'v(q)'),
            side,
            settings,
            0,
            settings['step_uv'] / 1e6,
            count,
        )
    geometry = extract_vtcs(curves['qb'], curves['q'])
    return curves, geometry


def export(folder, curves, result):
    """Save the butterfly plot and its data points."""
    import matplotlib

    matplotlib.use('Agg')
    from matplotlib.figure import Figure

    fig = Figure(figsize=(5.8, 5.4), layout='constrained')
    ax = fig.subplots()
    with (folder / 'butterfly.csv').open('w', newline='') as stream:
        writer = csv.writer(stream)
        writer.writerow(['clamped_node', 'QB_V', 'Q_V'])
        for side in ('qb', 'q'):
            curve = curves[side]
            x, y = (
                (curve.sweep, curve.output)
                if side == 'qb'
                else (curve.output, curve.sweep)
            )
            writer.writerows((side, a, b) for a, b in zip(x, y))
            ax.plot(x, y, label='Clamp ' + side.upper())
    for lobe in result['lobes']:
        vertices = lobe['vertices_v'] + [lobe['vertices_v'][0]]
        ax.plot(*zip(*vertices), color='black', linestyle='--', linewidth=0.9)
    cfg = load(folder / 'settings.json')
    ax.set(
        xlabel='QB (V)',
        ylabel='Q (V)',
        aspect='equal',
        title=(
            f"{cfg['mode'].title()} · {cfg['vdd']:g} V ·"
            f" {cfg['temperature']} °C"
        ),
    )
    ax.legend()
    fig.savefig(folder / 'butterfly.png', dpi=160)


def measure(
    folder, installation, executable, source, settings, cancel_file=None
):
    """Simulate one condition and write all result files."""
    cancel_file = cancel_file or folder / 'CANCEL'
    count = inputs(settings)
    atomic_json(folder / 'settings.json', settings)
    model = installation / 'library/sky130_fd_pr/models/sky130.lib.spice'
    library_path = model.as_posix()
    if any(c in library_path for c in ('"', '\r', '\n', '$', '`')):
        raise ValueError(
            'Model library path cannot be represented in the netlist'
        )
    deps = dependency_closure(model)
    shutil.copyfile(source, folder / 'original.sub')
    widths = write_cell(
        folder / 'original.sub', folder / 'cell.sub', settings['variant']
    )
    startup = folder / 'startup'
    startup.mkdir()
    (startup / 'spinit').write_text(
        '* SRAM analysis sets its controls explicitly.\n'
    )
    atomic_json(
        folder / 'provenance.json',
        dict(
            executable=str(executable),
            executable_sha256=sha256(executable),
            source=str(source),
            source_sha256=sha256(folder / 'original.sub'),
            cell_sha256=sha256(folder / 'cell.sub'),
            geometry_sha256=sha256(HERE / 'butterfly_geometry.py'),
            model_inventory=deps,
            corner='tt',
        ),
    )
    env = os.environ.copy()
    for key in (
        'SPICE_LIB_DIR',
        'SPICE_USERINIT',
        'NGSPICE_INPUT_DIR',
        'SPICE_ASCIIRAWFILE',
    ):
        env.pop(key, None)
    env['SPICE_SCRIPTS'] = str(startup)
    rules = load(HERE / 'acceptance.json')
    v = settings['vdd']
    temp = settings['temperature']
    step = settings['step_uv'] / 1e6
    mode = settings['mode']
    extended = v not in (1.65, 1.8) or temp not in (0, 27, 70)
    solver = (
        'reltol=1e-8 abstol=1e-15 vntol=1e-12'
        if extended
        else 'reltol=1e-5 abstol=1e-12 vntol=1e-8'
    )
    wl = v if mode == 'read' else 0
    rules['conditions'].update(vdd_v=v, temperature_c=temp)
    rules['vtc'].update(
        step_v=step,
        stop_v=v,
        points=count,
        output_start_above_v=v / 2,
        output_end_below_v=v / 2,
    )
    for side in ('q', 'qb'):
        if cancel_file.exists():
            raise InterruptedError('Cancelled')
        print('Measuring the ' + side.upper() + ' clamp', flush=True)
        f = folder / side
        f.mkdir()
        deck = [
            f'{mode} {side} clamp',
            f'.lib "{library_path}" tt',
            '.include "../cell.sub"',
            f'.temp {temp}',
            (
                f'.options method=trap {solver} gmin=1e-12 itl1=150 itl2=150'
                ' itl4=50'
            ),
            f'VDD vdd 0 {v}',
            f'VWL wl 0 {wl}',
            f'VBL bl 0 {v}',
            f'VBLB blb 0 {v}',
            'Xcell vdd wl bl blb q qb 0 vsdsram_sky130',
            f'Vclamp {side} 0 0',
            f'.dc Vclamp 0 {v} {step}',
            (
                '.save v(vdd) v(wl) v(bl) v(blb) v(q) v(qb) i(vdd) i(vwl)'
                ' i(vbl) i(vblb) i(vclamp)'
            ),
            '.end',
            '',
        ]
        (f / 'circuit.cir').write_text('\n'.join(deck))
        (f / 'driver.cir').write_text(
            (HERE / 'driver.cir').read_text().replace('read_vtc_q', side)
        )
        rec = execute_process(
            [str(executable), '-n', 'driver.cir'],
            f,
            env,
            180,
            lambda pid: atomic_json(f / 'process.json', dict(pid=pid)),
            cancel_file.exists,
        )
        atomic_json(f / 'execution.json', rec)
        if rec['status'] != 'succeeded':
            if rec['status'] == 'cancelled':
                raise InterruptedError('Cancelled')
            if rec['status'] == 'timed_out':
                raise TimeoutError(
                    'Simulator timed out. See ' + str(f / 'stderr.txt')
                )
            raise RuntimeError(
                rec['status'] + ': see ' + str(f / 'stderr.txt')
            )
        stdout = (f / 'stdout.txt').read_text(errors='replace')
        diag = diagnostics(
            stdout, (f / 'stderr.txt').read_text(errors='replace'), side
        )
        raw = f / 'native.raw'
        plot = read_ascii(raw)
        if len(plot.rows) < count:
            raise IncompleteData(
                f'{side} sweep has {len(plot.rows)} of {count} expected points'
            )
        numeric = validate_plot(plot, mode, side, rules)
        mapping = parse_model_mapping(stdout)
        bins = all(
            m['model'].endswith(
                '.160' if m['family'] == 'nfet_01v8' else '.79'
            )
            and abs(m['w'] - widths[name] * 1e-6) < 1e-12
            and abs(m['l'] - 0.21e-6) < 1e-12
            for name, m in mapping.items()
        )
        passed = (
            bins
            and not diag['fatal_lines']
            and all(w in WARNINGS for w in diag['review_lines'])
            and diag['markers_present_once']
            and diag['analysis_data_row_counts'] == [count]
            and numeric['failed'] == 0
        )
        atomic_json(
            f / 'validation.json',
            dict(
                accepted=passed,
                mapping=mapping,
                diagnostics=diag,
                numeric=numeric,
                raw_sha256=sha256(raw),
                deck_sha256=sha256(f / 'circuit.cir'),
                driver_sha256=sha256(f / 'driver.cir'),
            ),
        )
        if not passed:
            raise DataError(
                'Transfer curve failed validation. See '
                + str(f / 'validation.json')
            )
    if cancel_file.exists():
        raise InterruptedError('Cancelled')
    curves, result = derive(folder)
    result.update(
        screen_resolution(result, settings['step_uv']), data_quality='valid'
    )
    export(folder, curves, result)
    domains = [
        load(folder / s / 'validation.json')['numeric']['model_domain_status']
        for s in ('q', 'qb')
    ]
    result['model_domain_status'] = (
        'outside_documented_range'
        if 'outside_documented_range' in domains
        else 'within_documented_terminal_ranges'
    )
    atomic_json(folder / 'result.json', result)
    electrical.save(folder)


def main():
    """Run one condition or a grid from the command line."""
    p = argparse.ArgumentParser()
    for field in ('folder', 'installation', 'executable', 'source'):
        p.add_argument('--' + field, type=Path, required=True)
    p.add_argument('--mode', required=True)
    p.add_argument('--variant', default='reference')
    p.add_argument('--vdd', type=float, default=1.8)
    p.add_argument('--temperature', type=int, default=27)
    p.add_argument('--step-uv', type=int, default=250)
    p.add_argument('--grid', action='store_true')
    p.add_argument('--grid-voltages', default='1.65,1.8')
    p.add_argument('--grid-temperatures', default='27,70')
    args = p.parse_args()
    folder = args.folder.resolve()
    folder.mkdir(parents=True, exist_ok=False)
    settings = {
        key: getattr(args, key)
        for key in ('mode', 'variant', 'vdd', 'temperature', 'step_uv')
    }
    try:
        atomic_json(
            folder / 'status.json', dict(execution='running', snm_v=None)
        )
        paths = (
            args.installation.resolve(),
            args.executable.resolve(strict=True),
            args.source.resolve(strict=True),
        )
        if args.grid:
            supplies, temperatures = grid_inputs(
                args.grid_voltages, args.grid_temperatures, settings
            )
            atomic_json(
                folder / 'settings.json',
                dict(
                    **settings,
                    grid={'vdd': supplies, 'temperature': temperatures},
                ),
            )
            rows = []
            for supply in supplies:
                for temp in temperatures:
                    case = folder / f'{supply:g}V_{temp}C'
                    case.mkdir()
                    label = f'{supply:g} V, {temp} °C'
                    print(label, flush=True)
                    record = dict(
                        case=case.name,
                        label=label,
                        execution='running',
                        snm_v=None,
                    )
                    rows.append(record)
                    atomic_json(folder / 'grid.json', rows)
                    try:
                        if (folder / 'CANCEL').exists():
                            raise InterruptedError('Cancelled')
                        measure(
                            case,
                            *paths,
                            dict(settings, vdd=supply, temperature=temp),
                            folder / 'CANCEL',
                        )
                        record.update(
                            execution='succeeded',
                            simulator_execution='succeeded',
                            data_quality='valid',
                            measurement='geometry_only',
                            stability='not_evaluated',
                        )
                    except Exception as exc:
                        record.update(failure(case, exc))
                    atomic_json(case / 'status.json', record)
                    atomic_json(folder / 'grid.json', rows)
            state = (
                'cancelled'
                if (folder / 'CANCEL').exists()
                else (
                    'succeeded'
                    if all(r['execution'] == 'succeeded' for r in rows)
                    else (
                        'partially_completed'
                        if any(r['execution'] == 'succeeded' for r in rows)
                        else 'failed'
                    )
                )
            )
            atomic_json(folder / 'grid_summary.json', summarize(folder, rows))
            atomic_json(
                folder / 'status.json', dict(execution=state, snm_v=None)
            )
            return 0 if state == 'succeeded' else 1
        measure(folder, *paths, settings)
        atomic_json(
            folder / 'status.json',
            dict(
                execution='succeeded',
                simulator_execution='succeeded',
                data_quality='valid',
                stability='not_evaluated',
                measurement='geometry_only',
                snm_v=None,
                geometry='available',
            ),
        )
    except Exception as exc:
        atomic_json(folder / 'status.json', failure(folder, exc))
        print(str(exc), file=sys.stderr)
        return 1
    return 0


if __name__ == '__main__':
    sys.exit(main())
