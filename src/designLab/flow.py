"""The Design Lab's four questions, as plain functions of a saved study.

The dock and the command line both call :func:`run`; neither holds any
of this logic itself.  Nothing here touches a widget, so everything can
run on a worker thread or in a script.

``run`` answers one question at a time:

``'preview'``
    How does the design do with exact part values?
``'select'``
    Which standard values meet every goal, and which of those pass most
    often once the parts vary?
``'yield'``
    Of many simulated builds, how many meet every goal?
``'sensitivity'``
    Which parts cause the build-to-build variation in the first goal?
"""
import threading
from dataclasses import replace
from typing import Any, Callable, Dict, List, Optional, Sequence

import numpy as np

from . import study as study_io
from .analyses import (rank_by_pass_rate, select_components, sensitivity,
                       yield_analysis)
from .measure import apply_specs

ANALYSES = ('preview', 'select', 'yield', 'sensitivity')
# From the search to the list, by way of two rankings.  Every design
# that passes is screened on a few builds (the ones with most exact-value
# headroom are not the ones whose builds pass most often, so none may be
# left out unseen); the best of those are ranked on many builds; the
# best of those are checked on the full netlist; a few are listed.
_SCREEN = 2048
_SCREEN_BUILDS = 32
_POOL = 48
_SHORTLIST = 24
_KEEP = 8
# A pass rate that is better by less than this is not worth moving away
# from the schematic's own values for.
_NO_GAIN = 0.01
# The same, for a search that has to run on a model that is slow to
# simulate: every design ranked costs 256 simulated builds.
_POOL_SLOW = 12
_WALK_SLOW = 256


def scipy_problem() -> str:
    """Why the installed SciPy will not do, or '' when it will."""
    try:
        import scipy
    except ImportError:
        return ('Design Lab needs SciPy 1.11 or newer, and this Python '
                'has none. Install it with: pip install "scipy>=1.11"')
    try:
        major, minor = (int(part) for part in
                        scipy.__version__.split('.')[:2])
    except ValueError:
        return ''                      # an unusual version string: try
    if (major, minor) < (1, 11):
        return ('Design Lab needs SciPy 1.11 or newer; this Python has '
                '%s. Update it with: pip install "scipy>=1.11"'
                % scipy.__version__)
    return ''


def design_values(study: Dict[str, Any], circuit) -> List[float]:
    """The value of every varied part: the design saved with the study,
    or the schematic's value where the study names none."""
    saved = study.get('design', {})
    return [float(saved.get(name, value))
            for name, value in zip(circuit.names, circuit.nominal)]


def _rows(batch, rows: List[int]):
    """The given rows of a batch, as a batch."""
    return replace(
        batch, response=batch.response[rows], ok=batch.ok[rows],
        messages={new: batch.messages[old]
                  for new, old in enumerate(rows) if old in batch.messages})


def run(analysis: str, study: Dict[str, Any], project_dir: str,
        nominal: Optional[Sequence[float]] = None, thorough: bool = False,
        cancel: Optional[threading.Event] = None,
        progress: Optional[Callable[[int, int], None]] = None,
        stage: Optional[Callable[[str], None]] = None) -> Dict[str, Any]:
    """Answer one question about the study and return what was found.

    ``nominal`` is the design to examine (default: the one saved with
    the study).  ``thorough`` searches longer and simulates more builds.
    ``progress(done, total)`` and ``stage(text)`` are called as the work
    advances; ``cancel`` stops it with :class:`designLab.Cancelled`.

    The full netlist is always used for the figures that are quoted.  A
    study may also name a faster model of the same circuit
    (``fast_netlist``); the search and the ranking of causes use it,
    and everything the search proposes is then checked on the full one.

    For ``'select'`` the result lists the designs worth showing
    (``ranked``, with each one's estimated pass rate), their responses
    on the full netlist (``curves`` and ``checked``; row 0 is every part
    rounded to its nearest value, row ``k + 1`` is ``ranked[k]``),
    ``passes`` (whether any of them meets every goal there) and
    ``in_use``, the first that does, unless plain rounding does as well.
    """
    if analysis not in ANALYSES:
        raise ValueError('unknown analysis %r' % (analysis,))
    sweep = study_io.build_sweep(study)
    # The response can be looked at before any goal has been set; every
    # other question needs at least one.
    specs = (study_io.build_specs(study)
             if study.get('specs') or analysis != 'preview' else [])
    seed = int(study.get('seed', 0))
    has_fast = bool(study.get('fast_netlist'))
    circuits = []
    try:
        full = study_io.build_circuit(study, project_dir)
        circuits.append(full)
        if nominal is None:
            nominal = design_values(study, full)
        nominal = [float(value) for value in nominal]
        if analysis == 'preview':
            batch = full.evaluate(np.array([nominal]), sweep, cancel=cancel)
            return {'batch': batch, 'specs': specs,
                    'checked': apply_specs(batch, specs) if specs else None,
                    'names': list(full.names), 'nominal': nominal}
        tolerances = study_io.build_tolerances(study)
        quick = full
        # Counting builds never touches the fast model, so it must not
        # depend on that file being there.
        if has_fast and analysis != 'yield':
            quick = study_io.build_circuit(study, project_dir, fast=True)
            circuits.append(quick)
        heavy = full.default_chunk < 100
        names = list(full.names)
        grades = [part['tolerance'] for part in study_io.varied(study)]
        if analysis == 'select':
            # One run of the simulator costs about the same whether it
            # holds ten designs or a thousand of a cheap model, so a
            # cheap model gets a far wider search for free.
            wide = quick.default_chunk >= 100
            options = {} if wide else {'walk_moves': _WALK_SLOW}
            found = select_components(
                quick, sweep, specs, study_io.build_catalogues(study),
                nominal=nominal, seed=seed,
                population=128 if wide else 15,
                generations=30 if wide else 60,
                restarts=3 if thorough else 1, keep=12,
                cancel=cancel, progress=progress, **options)
            rounded = found.rounded

            def with_rounded(designs):
                """Plain rounding stays in the running: the fast model
                may fail it where the full netlist passes it."""
                designs = list(designs)
                if rounded.simulated and all(
                        candidate.indices != rounded.indices
                        for candidate in designs):
                    designs.append(rounded)
                return designs

            pool = with_rounded(
                found.passing[:_SCREEN if wide else _POOL_SLOW]
                or found.candidates)
            if len(pool) > _POOL:
                if stage is not None:
                    stage('Screening %s designs that meet every goal'
                          % format(len(pool), ','))
                screened = rank_by_pass_rate(
                    quick, sweep, specs, pool, tolerances, replicates=1,
                    points=_SCREEN_BUILDS, seed=seed + 1, cancel=cancel,
                    progress=progress)
                pool = with_rounded(
                    candidate for candidate, _ in screened[:_POOL])
            if stage is not None:
                stage('Comparing %d designs by how many of their builds '
                      'pass' % len(pool))
            # Ranked on its own random draws: counting builds later, on
            # other draws, is then a fair test of the choice.
            everyone = rank_by_pass_rate(quick, sweep, specs, pool,
                                         tolerances, seed=seed + 1,
                                         cancel=cancel, progress=progress)
            # The best-ranked go to the full netlist, more of them than
            # will be listed: what the fast model passes, the full one
            # may not, and the list should hold designs that do pass.
            short = everyone[:_SHORTLIST]
            short += [pair for pair in everyone[_SHORTLIST:]
                      if pair[0].indices == rounded.indices]
            trial = full.evaluate(
                np.array([rounded.values]
                         + [candidate.values for candidate, _ in short]),
                sweep, cancel=cancel)
            verdict = apply_specs(trial, specs).passed[1:]
            order = ([k for k in range(len(short)) if verdict[k]]
                     + [k for k in range(len(short)) if not verdict[k]])
            keep = order[:_KEEP]
            keep += [k for k in order[_KEEP:] if verdict[k]
                     and short[k][0].indices == rounded.indices]
            ranked = [short[k] for k in keep]
            curves = _rows(trial, [0] + [k + 1 for k in keep])
            checked = apply_specs(curves, specs)
            good = [row for row in range(len(ranked))
                    if checked.passed[row + 1]]
            chosen = good[0] if good else 0
            # A design further from the schematic has to earn its place.
            # With goals that many designs meet, the best-ranked can sit
            # at the edge of the range searched, for no gain at all.
            for row in good:
                candidate, rate = ranked[row]
                if (candidate.indices == rounded.indices
                        and rate >= ranked[chosen][1] - _NO_GAIN):
                    chosen = row
            return {'found': found, 'ranked': ranked, 'curves': curves,
                    'checked': checked, 'specs': specs, 'names': names,
                    'in_use': chosen, 'passes': bool(good),
                    'on_fast': quick is not full, 'tolerances': grades}
        if analysis == 'yield':
            points = (64 if heavy else 128) * (2 if thorough else 1)
            rate = yield_analysis(
                full, sweep, specs, tolerances, nominal=nominal,
                points=points, seed=seed, cancel=cancel, progress=progress)
            return {'rate': rate, 'specs': specs, 'names': names,
                    'tolerances': grades}
        samples = 1024 if thorough else 512
        if heavy and not has_fast:
            samples //= 4
        share = sensitivity(
            quick, sweep, specs[0].measurement, tolerances,
            nominal=nominal, samples=samples, seed=seed, cancel=cancel,
            progress=progress)
        return {'share': share, 'spec': specs[0], 'specs': specs,
                'names': names, 'on_fast': quick is not full,
                'tolerances': grades}
    finally:
        for circuit in circuits:
            circuit.close()
