"""Run a project's Design Lab study from the command line.

::

    python -m designLab path/to/project
    python -m designLab path/to/project --find --require 0.9
    python -m designLab path/to/project --json > result.json

The study is the one saved from the Design Lab dock
(``design_lab/study.json`` in the project folder): its goals, its
tolerances, its seed and the design in use.  The same seed gives the same
figures here as in the dock.

The exit status is 0 when every goal is met with exact part values and,
if ``--require`` is given, at least that share of simulated builds pass;
1 when not; 2 when the study could not be run at all.  That makes a
circuit something a test suite can check.
"""
import argparse
import json
import math
import os
import sys
from typing import Any, Dict, List, Optional

from . import flow
from . import study as study_io
from .analyses import AnalysisError, percent
from .netlist import NetlistError, read_netlist
from .study import StudyError, engineering

_VERDICTS = {
    'leaders tied': 'The leading parts are too close to rank among '
                    'themselves.',
    'under-sampled': 'The leading parts are too close to rank; '
                     '--thorough simulates more builds.',
}


def _ascii(text: str) -> str:
    """Console-safe: a terminal's code page may lack these characters."""
    return (text.replace('Ω', 'Ohm').replace('µ', 'u')
            .replace('−', '-'))


def _say(text: str) -> None:
    """Print, escaping what the terminal's code page cannot show: a
    goal may be named in any script."""
    encoding = getattr(sys.stdout, 'encoding', None) or 'ascii'
    print(text.encode(encoding, 'backslashreplace').decode(encoding))


def _level(value: float, limit: float) -> str:
    """A level in dB: two decimals when it is within a tenth of its
    limit, and more (up to six) while it would still read as the limit,
    so a narrow pass or miss can be told from the limit itself."""
    digits = 2 if abs(value - limit) < 0.1 else 1
    while digits < 6 and value != limit and (
            '%.*f' % (digits, value) == '%.*f' % (digits, limit)):
        digits += 1
    text = '%.*f' % (digits, value)
    return text.lstrip('-') if float(text) == 0.0 else text


def _plain(value: Any) -> Any:
    """JSON has no NaN: a figure that could not be measured is null."""
    if isinstance(value, float) and not math.isfinite(value):
        return None
    if isinstance(value, dict):
        return {key: _plain(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_plain(item) for item in value]
    return value


def _share(text: str) -> float:
    """A share between 0 and 1; "90" for ninety per cent is refused."""
    value = float(text)
    if not 0.0 <= value <= 1.0:
        raise argparse.ArgumentTypeError(
            'give a share between 0 and 1, for example 0.9')
    return value


def _seed(text: str) -> int:
    """A seed: a whole number, not negative."""
    value = int(text)
    if value < 0:
        raise argparse.ArgumentTypeError(
            'give a whole number that is not negative')
    return value


def _whole(value: float) -> str:
    """A whole percentage, and never "-0"."""
    text = '%.0f' % value
    return '0' if text == '-0' else text


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog='python -m designLab',
        description='Run the Design Lab study saved with an eSim project: '
                    'check its goals, count how many simulated builds '
                    'meet them, and rank the parts that cause the '
                    'variation.')
    parser.add_argument('project', help='the eSim project folder')
    parser.add_argument('--find', action='store_true',
                        help='first search standard part values for a '
                             'design that meets every goal, and use it')
    parser.add_argument('--thorough', action='store_true',
                        help='search longer and simulate more builds')
    parser.add_argument('--seed', type=_seed, default=None,
                        help='use this seed instead of the saved one')
    parser.add_argument('--no-causes', action='store_true',
                        help='skip the ranking of causes (it needs builds '
                             'that differ in the first goal)')
    parser.add_argument('--require', type=_share, default=None,
                        metavar='SHARE',
                        help='fail unless at least this share of builds '
                             'pass, for example 0.9')
    parser.add_argument('--json', action='store_true',
                        help='print the results as JSON instead of text')
    return parser


def open_study(project: str):
    """The saved study of a project, fitted to its netlist.

    Returns ``(study, deck)``.  Raises :class:`StudyError` when the
    project has no netlist or no saved study.
    """
    netlist = study_io.find_netlist(project)
    if netlist is None:
        raise StudyError('%s holds no Ngspice netlist (.cir.out).' % project)
    study = study_io.load_study(project)
    if study is None:
        raise StudyError(
            'No study is saved with this project. Open Design Lab in '
            'eSim, add at least one goal and press Save.')
    deck = read_netlist(netlist)
    return study_io.reconcile(study, deck), deck


def study_report(project: str, find: bool = False, thorough: bool = False,
                 seed: Optional[int] = None, causes: bool = True,
                 require: Optional[float] = None) -> Dict[str, Any]:
    """Run the saved study and return its results as plain data.

    The dictionary holds ``goals`` (each with its value and whether it
    is met, for exact part values), ``design`` (the values examined),
    ``builds`` (the pass rate and its interval), ``passed`` (every goal
    met and, if ``require`` is given, that share of builds passing) and,
    unless ``causes`` is false, ``causes`` (each part's share of the
    variation in the first goal).  With ``find`` it also holds
    ``search``.
    """
    problem = flow.scipy_problem()
    if problem:
        raise StudyError(problem)
    project = os.path.abspath(project)
    study, deck = open_study(project)
    study['seed'] = int(study.get('seed', 0) if seed is None else seed)
    specs = study_io.build_specs(study)
    kinds = {part.name: part.kind for part in deck.parts}
    report: Dict[str, Any] = {
        'project': os.path.basename(project), 'seed': study['seed'],
        'thorough': bool(thorough)}
    nominal = None
    if find:
        data = flow.run('select', study, project, thorough=thorough)
        found, row = data['found'], data['in_use']
        if data['passes']:           # else the saved design stays in use
            nominal = [float(value)
                       for value in data['ranked'][row][0].values]
        report['search'] = {
            'simulated': found.simulated,
            'combinations': found.combinations,
            'passing': len(found.passing), 'fast_model': data['on_fast'],
            'estimated_pass_rate': data['ranked'][row][1],
            'rounded': [float(value) for value in data['checked'].values[0]],
            'meets_every_goal': data['passes']}
    exact = flow.run('preview', study, project, nominal=nominal)
    checked = exact['checked']
    if not checked.known[0]:
        reason = exact['batch'].messages.get(0) or 'no result'
        raise StudyError('The circuit could not be measured: %s.' % reason)
    report['design'] = dict(zip(exact['names'], exact['nominal']))
    report['design_text'] = ', '.join(
        '%s %s' % (name.upper(), engineering(
            value, study_io.UNITS[kinds[name]]))
        for name, value in zip(exact['names'], exact['nominal']))
    report['goals'] = [
        {'name': spec.name, 'requirement': study_io.describe_goal(raw),
         'value_db': float(checked.values[0, index]), 'limit_db': spec.limit,
         'met': bool(checked.margins[0, index] >= 0)}
        for index, (spec, raw) in enumerate(zip(specs, study['specs']))]
    rate = flow.run('yield', study, project, nominal=exact['nominal'],
                    thorough=thorough)['rate']
    report['builds'] = {
        'pass_rate': rate.pass_rate, 'interval': list(rate.interval),
        'confidence': rate.confidence, 'method': rate.method,
        'builds': rate.builds, 'not_simulated': rate.unknown,
        'seconds': rate.batch.elapsed}
    data = None
    if causes:
        try:
            data = flow.run('sensitivity', study, project,
                            nominal=exact['nominal'], thorough=thorough)
        except AnalysisError as exc:
            # Nothing to rank (builds that do not differ, say) must not
            # cost the goals and the pass rate already worked out.
            report['causes'] = {'error': str(exc)}
    if data is not None:
        share = data['share']
        report['causes'] = {
            'goal': data['spec'].name, 'verdict': share.verdict,
            'builds': share.evaluations, 'fast_model': data['on_fast'],
            'parts': [
                {'part': share.names[k],
                 'share': float(share.total_order[k]),
                 'interval': [float(v) for v in share.total_interval[k]],
                 'alone': float(share.first_order[k]),
                 'tolerance': float(data['tolerances'][k])}
                for k in share.ranking()]}
    missed = [goal['name'] for goal in report['goals'] if not goal['met']]
    short = require is not None and rate.pass_rate < require
    report['required'] = require
    report['passed'] = not missed and not short
    report['why'] = (
        'with exact values it misses %s' % ', '.join(missed) if missed
        else 'fewer builds pass than required' if short else '')
    return _plain(report)


def _text(report: Dict[str, Any]) -> str:
    out = ['Design Lab: %s   (seed %d)' % (report['project'],
                                           report['seed'])]
    search = report.get('search')
    if search:
        out += ['', 'Standard values (a search, not a proof of the best)',
                '  %s of %.2g combinations simulated, %s meet every goal%s'
                % (format(search['simulated'], ','),
                   search['combinations'], format(search['passing'], ','),
                   ' on the fast model' if search['fast_model'] else '')]
        if not search['meets_every_goal']:
            out.append('  None of them meets every goal on the full '
                       'netlist: the saved design is examined instead.')
    out += ['', 'Design: ' + report['design_text'], '', 'With exact values']
    width = max(len(goal['name']) for goal in report['goals'])
    for goal in report['goals']:
        out.append('  %-5s %-*s  %8s dB   %s' % (
            'ok' if goal['met'] else 'MISS', width, goal['name'],
            _level(goal['value_db'], goal['limit_db']),
            goal['requirement']))
    builds = report['builds']
    out += ['', 'With every part varying within its tolerance',
            '  %s%% of %s simulated builds meet every goal '
            '(%.0f%% interval %s to %s%%)' % (
                percent(builds['pass_rate']),
                format(builds['builds'], ','),
                100 * builds['confidence'],
                percent(builds['interval'][0]),
                percent(builds['interval'][1]))]
    if builds['not_simulated']:
        out.append('  %d builds did not simulate and count as failing'
                   % builds['not_simulated'])
    causes = report.get('causes')
    if causes and 'error' in causes:
        out += ['', 'The causes of the variation could not be ranked: %s'
                % causes['error']]
    elif causes:
        out += ['', 'Share of the variation in "%s"%s' % (
            causes['goal'], ' (fast model)' if causes['fast_model'] else ''),
            '  (shares overlap: an effect of two parts counts for both)']
        for part in causes['parts']:
            out.append('  %-6s %5s%%   (%s to %s)   +/-%g%%' % (
                part['part'].upper(), _whole(100 * part['share']),
                _whole(100 * part['interval'][0]),
                _whole(100 * part['interval'][1]),
                100 * part['tolerance']))
        if causes['verdict'] in _VERDICTS:
            out.append('  ' + _VERDICTS[causes['verdict']])
    required = ('' if report['required'] is None else
                ' (required: %g%% of builds)' % (100 * report['required']))
    out += ['', 'Result: %s%s%s' % (
        'PASS' if report['passed'] else 'FAIL', required,
        '' if report['passed'] else ': ' + report['why'])]
    return _ascii('\n'.join(out))


def main(argv: Optional[List[str]] = None) -> int:
    args = _parser().parse_args(argv)
    try:
        report = study_report(args.project, find=args.find,
                              thorough=args.thorough, seed=args.seed,
                              causes=not args.no_causes,
                              require=args.require)
    except (StudyError, NetlistError, OSError, RuntimeError,
            ValueError) as exc:
        print('designLab: %s' % exc, file=sys.stderr)
        return 2
    except (KeyError, TypeError, AttributeError, OverflowError) as exc:
        # study.json may be edited by hand; an entry that is missing or
        # of the wrong kind surfaces as one of these.
        print('designLab: the saved study is not usable (%s: %s). Open '
              'it in Design Lab and press Save again.' % (
                  type(exc).__name__, exc), file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print('designLab: stopped.', file=sys.stderr)
        return 130
    if args.json:
        print(json.dumps(report, indent=2, allow_nan=False))
    else:
        _say(_text(report))
    return 0 if report['passed'] else 1


if __name__ == '__main__':
    sys.exit(main())
