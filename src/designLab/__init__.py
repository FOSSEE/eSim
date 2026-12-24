"""Design Lab: a circuit as a function, and SciPy analyses on top of it.

The package turns an eSim netlist into a vectorised callable
(``Circuit.evaluate``: many sets of part values in, one array of responses
out, from one call and a few Ngspice runs) and builds three analyses on
it: selecting
parts from standard values, estimating how many builds meet a spec when
parts vary within their tolerance, and ranking which part's tolerance
matters most.

Everything is importable without Qt, so the same code serves the dock and
a plain Python script::

    from designLab import Circuit, Sweep
    circuit = Circuit.from_netlist('Low_Pass_Filter.cir.out',
                                   outputs=['out'], reference='in')
    batch = circuit.evaluate([[1e3, 10e-6], [2e3, 10e-6]],
                             Sweep(1, 1000, 101))

Names are resolved lazily (PEP 562) so that importing ``designLab`` at
eSim start-up never pulls in SciPy or Matplotlib.
"""
import importlib

_EXPORTS = {
    'Circuit': 'engine', 'Sweep': 'engine', 'Batch': 'engine',
    'EngineError': 'engine', 'Cancelled': 'engine',
    'find_ngspice': 'engine', 'read_raw': 'engine',
    'Deck': 'netlist', 'Part': 'netlist', 'NetlistError': 'netlist',
    'read_netlist': 'netlist', 'parse_value': 'netlist',
    'format_value': 'netlist',
    'Measurement': 'measure', 'Spec': 'measure', 'SpecResult': 'measure',
    'apply_specs': 'measure', 'level_db': 'measure',
    'band_max_db': 'measure', 'band_min_db': 'measure',
    'band_ripple_db': 'measure', 'frequencies_needed': 'measure',
    'series_values': 'catalog', 'series_names': 'catalog',
    'nearest_index': 'catalog', 'snap': 'catalog',
    'Tolerance': 'analyses', 'AnalysisError': 'analyses',
    'yield_analysis': 'analyses', 'compare_grades': 'analyses',
    'sensitivity': 'analyses', 'select_components': 'analyses',
    'rank_by_pass_rate': 'analyses', 'YieldResult': 'analyses',
    'SensitivityResult': 'analyses', 'SelectionResult': 'analyses',
    'Candidate': 'analyses', 'GradeComparison': 'analyses',
    'TYPICAL_TOLERANCE': 'catalog',
    'run': 'flow', 'study_report': '__main__',
    'load_study': 'study', 'save_study': 'study',
}

__all__ = sorted(_EXPORTS)


def __getattr__(name):
    """Import the submodule that defines ``name`` on first use."""
    module = _EXPORTS.get(name)
    if module is None:
        raise AttributeError('module %r has no attribute %r' % (
            __name__, name))
    value = getattr(importlib.import_module('.' + module, __name__), name)
    globals()[name] = value
    return value
