"""Run many copies of one circuit in a single Ngspice process.

A circuit simulator answers one question per run: these part values, what
response?  Design work asks that question thousands of times.  Starting
Ngspice once per answer costs tens of milliseconds each time, nearly all of
it start-up.  This module instead wraps the circuit in a subcircuit whose
part values are parameters and instantiates it N times in one deck::

    .subckt dlcell out in params: dlp0=1000 dlp1=1e-05
    v1 in gnd ac 1 0
    r1 in out {dlp0}
    c1 out gnd {dlp1}
    .ends dlcell
    xdl0 dl0n0 dl0n1 dlcell dlp0=990 dlp1=1.02e-05
    xdl1 dl1n0 dl1n1 dlcell dlp0=1010 dlp1=9.8e-06

One AC analysis then solves every copy at once, and the result comes back
as a NumPy array with one row per set of part values.  ``Circuit.evaluate``
is therefore an ordinary vectorised function, which is what SciPy's
optimisers and samplers expect.

Three things are checked on every call, because each one has produced a
plausible wrong answer during development:

* the frequency grid Ngspice returns is compared with the grid requested
  (``ac lin 2 5 25`` returns a single point);
* result vectors are matched to circuit copies by name, never by position;
* the raw file must hold exactly the number of bytes its header promises.

Nothing here imports Qt, SciPy or Matplotlib.
"""
import logging
import os
import shutil
import subprocess
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass, field
from typing import Callable, Dict, List, Optional, Sequence, Tuple, Union

import numpy as np

from .netlist import Deck, NetlistError, format_value, read_netlist

logger = logging.getLogger(__name__)

_CELL = 'dlcell'
# Ngspice runs without a console window and just below normal priority:
# a batch may keep every processor busy for seconds, and the program that
# asked for it (eSim's window, usually) must stay quick meanwhile.
_NO_WINDOW = (getattr(subprocess, 'CREATE_NO_WINDOW', 0)
              | getattr(subprocess, 'BELOW_NORMAL_PRIORITY_CLASS', 0))
_MOST_WORKERS = 32          # Ngspice processes at once, at the very most
_HEAVY = set('dqmjx')       # semiconductors and subcircuit calls
_SAVE_PER_LINE = 40
_GRID_RTOL = 1e-9
_DECK_TIMEOUT = 900.0       # seconds one deck may take before it is stuck


class EngineError(RuntimeError):
    """The simulator could not be run, or returned something unusable."""


class Cancelled(Exception):
    """Raised inside ``evaluate`` when the caller's cancel event is set."""


class _ChunkFailed(Exception):
    """One deck failed in a way that may be the fault of a single row."""


class _Stop:
    """One evaluation's stop signal: its own, or any of the events given.

    A simulator killed because the evaluation is being abandoned leaves no
    result, which looks just like a deck with a bad row.  Without a signal
    of its own the evaluation would halve that deck and start it again.
    """

    def __init__(self, *events: Optional[threading.Event]) -> None:
        self._own = threading.Event()
        self._events = [self._own] + [e for e in events if e is not None]

    def set(self) -> None:
        self._own.set()

    def is_set(self) -> bool:
        return any(event.is_set() for event in self._events)


def find_ngspice() -> str:
    """Return the Ngspice executable eSim itself simulates with.

    ``ESIM_DESIGNLAB_NGSPICE`` overrides it (useful in tests).  Otherwise
    eSim's own resolver is asked first, so Design Lab and the Simulate
    button always use the same simulator, then the ``PATH``.
    """
    override = os.environ.get('ESIM_DESIGNLAB_NGSPICE')
    if override and os.path.isfile(override):
        return override
    try:
        from maker import CosimConfig
        candidate = CosimConfig.ngspice_binary()
    except Exception:           # outside eSim, or NGHDL not configured
        candidate = None
    if candidate and os.path.isfile(candidate):
        return candidate
    found = shutil.which('ngspice')
    if found:
        return found
    raise EngineError(
        'Ngspice was not found. Install eSim\'s simulator or set '
        'ESIM_DESIGNLAB_NGSPICE to the ngspice executable.')


@dataclass(frozen=True)
class Sweep:
    """A linear AC sweep: ``points`` frequencies from ``start`` to ``stop``.

    Ngspice returns only the start frequency for a two-point linear sweep,
    so two points are refused here rather than discovered later.  Use
    ``Sweep.point(f)`` for a single frequency.
    """

    start: float
    stop: float
    points: int

    def __post_init__(self) -> None:
        if not (np.isfinite(self.start) and np.isfinite(self.stop)):
            raise ValueError('sweep frequencies must be finite')
        if self.start <= 0 or self.stop <= 0:
            raise ValueError('sweep frequencies must be positive')
        single = self.points == 1 and self.start == self.stop
        ranged = self.points >= 3 and self.stop > self.start
        if not (single or ranged):
            raise ValueError(
                'a sweep is one frequency, or at least three increasing '
                'ones (Ngspice returns one point for a two-point sweep)')

    @staticmethod
    def point(frequency: float) -> 'Sweep':
        """A sweep of exactly one frequency."""
        return Sweep(frequency, frequency, 1)

    def grid(self) -> np.ndarray:
        """The frequencies this sweep asks for, in hertz."""
        return np.linspace(self.start, self.stop, self.points)

    def command(self) -> str:
        """The Ngspice control-language line for this sweep."""
        return 'ac lin %d %s %s' % (
            self.points, format_value(self.start), format_value(self.stop))


@dataclass
class Batch:
    """The response of every row of part values passed to ``evaluate``."""

    freq: np.ndarray                 # (f,) hertz, as Ngspice returned it
    response: np.ndarray             # (n, outputs, f) complex
    ok: np.ndarray                   # (n,) bool: row simulated cleanly
    outputs: List[str]
    messages: Dict[int, str] = field(default_factory=dict)
    elapsed: float = 0.0
    processes: int = 0

    def magnitude_db(self, output: int = 0) -> np.ndarray:
        """Return 20*log10|response| for one output, shape (n, f).

        An exact zero (a perfect null) reads as -400 dB, a real and very
        good value, so it is never confused with a missing result, which
        stays NaN.
        """
        mag = np.abs(self.response[:, output, :])
        return 20.0 * np.log10(np.maximum(mag, 1e-20))


def read_raw(path: str) -> Tuple[List[str], np.ndarray]:
    """Read a one-plot binary Ngspice raw file.

    Returns the vector names (lower-cased) and an array of shape
    (points, vectors), complex for AC results.  The payload length is
    checked against the header, so a truncated or foreign file is an error
    rather than a reshaped surprise.
    """
    with open(path, 'rb') as handle:
        blob = handle.read()
    # At the start of a line: a circuit's title may hold the word too.
    marker = blob.find(b'\nBinary:') + 1
    if marker < 1:
        raise EngineError('%s has no binary section' % path)
    payload = blob[blob.find(b'\n', marker) + 1:]
    fields: Dict[str, str] = {}
    names: List[str] = []
    in_variables = False
    for line in blob[:marker].decode('latin-1').replace('\r', '').split('\n'):
        if in_variables:
            tokens = line.split()
            if len(tokens) >= 3 and tokens[0].isdigit():
                names.append(tokens[1].lower())
            continue
        key, _, value = line.partition(':')
        key = key.strip().lower()
        if key == 'variables':
            in_variables = True
        else:
            fields[key] = value.strip()
    try:
        n_vars = int(fields['no. variables'])
        n_points = int(fields['no. points'].split()[0])
    except (KeyError, ValueError, IndexError):
        raise EngineError('%s has a malformed header' % path)
    if len(names) != n_vars or len(set(names)) != n_vars:
        raise EngineError('%s lists its vectors inconsistently' % path)
    is_complex = 'complex' in fields.get('flags', '').lower()
    width = 16 if is_complex else 8
    if len(payload) != n_vars * n_points * width:
        raise EngineError(
            '%s holds %d bytes of data, its header promises %d' % (
                path, len(payload), n_vars * n_points * width))
    data = np.frombuffer(payload, dtype='<c16' if is_complex else '<f8')
    return names, data.reshape(n_points, n_vars)


def _wrap(prefix: str, items: Sequence[str], per_line: int) -> List[str]:
    """Spread ``items`` over SPICE continuation lines after ``prefix``."""
    lines = [prefix]
    for start in range(0, len(items), per_line):
        lines.append('+ ' + ' '.join(items[start:start + per_line]))
    return lines


class Circuit:
    """An eSim netlist as a vectorised function of its part values.

    ``vary`` names the parts whose values are the function's inputs, in
    column order (default: every resistor, capacitor and inductor with a
    plain numeric value).  ``outputs`` names the nodes whose voltage is
    returned (default: the nodes probed in the schematic).  If
    ``reference`` is given, each output is divided by that node's voltage,
    so the result is a transfer function whatever amplitude the source has.
    """

    def __init__(self, deck: Deck, vary: Optional[Sequence[str]] = None,
                 outputs: Optional[Sequence[str]] = None,
                 reference: Optional[str] = None,
                 ngspice: Optional[str] = None) -> None:
        self.deck = deck
        self.parts = (list(deck.parts) if vary is None
                      else [deck.part(name) for name in vary])
        if not self.parts:
            raise NetlistError('the netlist has no part with a plain '
                               'numeric value to vary')
        names = [part.name for part in self.parts]
        if len(set(names)) != len(names):
            raise ValueError('a part is named twice in vary (names are '
                             'not case-sensitive): %s' % ', '.join(names))
        self.reference = reference.lower() if reference else None
        chosen = [n.lower() for n in (outputs or deck.probes)]
        if len(set(chosen)) != len(chosen):
            raise ValueError('an output node is named twice (names are '
                             'not case-sensitive): %s' % ', '.join(chosen))
        self.outputs = [n for n in chosen if n != self.reference]
        if not self.outputs:
            raise NetlistError(
                'no output node: probe a node in the schematic or name '
                'one explicitly')
        self._ports = list(self.outputs)
        if self.reference:
            self._ports.append(self.reference)
        used = set(deck.nodes())
        for node in self._ports:
            if node not in used:
                raise NetlistError(
                    'node %r is not in the circuit; its nodes are: %s' % (
                        node, ', '.join(sorted(used))))
        if not deck.ac_sources:
            raise NetlistError(
                'the circuit has no AC source; give one source an AC '
                'amplitude (for example "ac 1")')
        self._ngspice = ngspice
        self._lock = threading.Lock()
        self._running: set = set()
        self._killed: set = set()       # stopped by cancel_running
        self._closed = threading.Event()
        self._counter = 0
        self._workdir = tempfile.mkdtemp(prefix='esim_designlab_')
        # An empty start-up script: eSim's Ngspice otherwise spends most of
        # a second loading digital code models that no accepted deck uses.
        init_dir = os.path.join(self._workdir, 'init')
        os.makedirs(init_dir)
        open(os.path.join(init_dir, 'spinit'), 'w').close()
        self._env = dict(os.environ, SPICE_SCRIPTS=init_dir)
        # Names the generated deck adds must not collide with anything the
        # user's netlist already defines (a parameter called like ours
        # would silently change another part).
        text = ' '.join(deck.header + deck.body).lower()
        self._prefix, self._cell_name = 'dlp', _CELL
        while self._prefix in text:
            self._prefix += 'x'
        while self._cell_name in text:
            self._cell_name += 'x'
        self._cell = self._build_cell()

    @classmethod
    def from_netlist(cls, path: str, **kwargs) -> 'Circuit':
        """Build a circuit straight from an eSim ``.cir.out`` file."""
        return cls(read_netlist(path), **kwargs)

    # -- description ------------------------------------------------------
    @property
    def names(self) -> List[str]:
        """Names of the varied parts, in column order."""
        return [part.name for part in self.parts]

    @property
    def nominal(self) -> np.ndarray:
        """Nominal values of the varied parts, in column order."""
        return np.array([part.value for part in self.parts], dtype=float)

    @property
    def default_chunk(self) -> int:
        """Copies per deck: many for passive circuits, few once each copy
        carries transistors (the operating point then dominates)."""
        heavy = any(line[0].lower() in _HEAVY for line in self.deck.body)
        return 16 if heavy else 256

    # -- deck generation --------------------------------------------------
    def _body_with(self, values: Optional[Sequence[str]]) -> List[str]:
        """The body with varied values replaced by ``values`` (one string
        per varied part), or by cell parameters when ``values`` is None."""
        lines = [line.split() for line in self.deck.body]
        for column, part in enumerate(self.parts):
            text = ('{%s%d}' % (self._prefix, column) if values is None
                    else values[column])
            lines[part.body_index][part.token_index] = text
        return [' '.join(tokens) for tokens in lines]

    def _build_cell(self) -> List[str]:
        params = ['%s%d=%s' % (self._prefix, k, format_value(part.value))
                  for k, part in enumerate(self.parts)]
        ports = ' '.join(self._ports)
        head = _wrap('.subckt %s %s' % (self._cell_name, ports),
                     ['params:'] + params, 6)
        return (head + self._body_with(None)
                + ['.ends %s' % self._cell_name])

    def _control(self, sweeps: Sequence[Sweep]) -> List[str]:
        lines = ['.control', 'set filetype=binary']
        for k, sweep in enumerate(sweeps):
            lines += [sweep.command(), 'write seg%d.raw' % k,
                      'destroy $curplot']
        return lines + ['quit', '.endc', '.end']

    def _batch_deck(self, rows: np.ndarray,
                    sweeps: Sequence[Sweep]) -> List[str]:
        lines = ['* Design Lab batch of %d: %s' % (
            len(rows), self.deck.title.lstrip('* '))]
        lines += self.deck.header + self._cell
        saves: List[str] = []
        for i, row in enumerate(rows):
            nodes = ['dl%dn%d' % (i, j) for j in range(len(self._ports))]
            params = ['%s%d=%s' % (self._prefix, k, format_value(v))
                      for k, v in enumerate(row)]
            lines += _wrap('xdl%d %s %s' % (
                i, ' '.join(nodes), self._cell_name), params, 6)
            saves += ['v(%s)' % node for node in nodes]
        for start in range(0, len(saves), _SAVE_PER_LINE):
            lines.append('.save ' + ' '.join(
                saves[start:start + _SAVE_PER_LINE]))
        return lines + self._control(sweeps)

    def _plain_deck(self, row: np.ndarray,
                    sweeps: Sequence[Sweep]) -> List[str]:
        lines = ['* Design Lab single run: %s' % self.deck.title.lstrip('* ')]
        lines += self.deck.header
        lines += self._body_with([format_value(v) for v in row])
        lines.append('.save ' + ' '.join('v(%s)' % n for n in self._ports))
        return lines + self._control(sweeps)

    # -- running Ngspice --------------------------------------------------
    def _run(self, deck_lines: Sequence[str], sweeps: Sequence[Sweep],
             cancel: Union[threading.Event, _Stop, None]
             ) -> List[Tuple[List[str], np.ndarray]]:
        """Run one deck and return ``read_raw`` output per sweep."""
        if cancel is not None and cancel.is_set():
            raise Cancelled()
        if self._closed.is_set():
            raise EngineError('this circuit has been closed')
        if self._ngspice is None:
            self._ngspice = find_ngspice()
        with self._lock:
            self._counter += 1
            folder = os.path.join(self._workdir, 'run%06d' % self._counter)
        os.makedirs(folder)
        try:
            with open(os.path.join(folder, 'deck.cir'), 'w',
                      encoding='utf-8') as handle:
                handle.write('\n'.join(deck_lines) + '\n')
            try:
                process = subprocess.Popen(
                    [self._ngspice, '-n', '-b', 'deck.cir'], cwd=folder,
                    env=self._env, stdout=subprocess.PIPE,
                    stderr=subprocess.STDOUT, stdin=subprocess.DEVNULL,
                    creationflags=_NO_WINDOW)
            except OSError as exc:
                raise EngineError('could not start Ngspice (%s): %s' % (
                    self._ngspice, exc))
            with self._lock:
                self._running.add(process)
            deadline = time.monotonic() + _DECK_TIMEOUT
            try:
                while True:
                    try:
                        log, _ = process.communicate(timeout=0.2)
                        break
                    except subprocess.TimeoutExpired:
                        if cancel is not None and cancel.is_set():
                            raise Cancelled()
                        if time.monotonic() > deadline:
                            raise EngineError(
                                'Ngspice was still running after %g s and '
                                'was stopped' % _DECK_TIMEOUT)
            finally:
                # Whatever ended the wait, no simulator outlives it.
                if process.poll() is None:
                    process.kill()
                    process.communicate()
                with self._lock:
                    self._running.discard(process)
                    killed = process in self._killed
                    self._killed.discard(process)
            # A run that finished just as cancel was set is still a
            # cancelled run: its result must not be published.
            if killed or (cancel is not None and cancel.is_set()):
                raise Cancelled()
            text = log.decode('utf-8', errors='replace')
            results = []
            for k in range(len(sweeps)):
                raw = os.path.join(folder, 'seg%d.raw' % k)
                if not os.path.isfile(raw):
                    raise _ChunkFailed(_last_lines(text))
                results.append(read_raw(raw))
            return results
        finally:
            shutil.rmtree(folder, ignore_errors=True)

    def _collect(self, results, sweeps: Sequence[Sweep],
                 node_names: Sequence[str]) -> Tuple[np.ndarray, np.ndarray]:
        """Turn per-sweep raw data into (freq, voltages[node, freq])."""
        freqs, columns = [], []
        for sweep, (names, data) in zip(sweeps, results):
            index = {name: k for k, name in enumerate(names)}
            if 'frequency' not in index:
                raise EngineError('Ngspice did not return an AC result')
            freq = data[:, index['frequency']].real
            wanted = sweep.grid()
            if len(freq) == 0:
                raise EngineError(
                    'Ngspice returned no frequencies for a request of %d '
                    'from %g to %g Hz' % (sweep.points, sweep.start,
                                          sweep.stop))
            if (freq.shape != wanted.shape or not np.allclose(
                    freq, wanted, rtol=_GRID_RTOL, atol=0.0)):
                raise EngineError(
                    'Ngspice returned %d frequencies from %g to %g Hz for '
                    'a request of %d from %g to %g Hz' % (
                        len(freq), freq[0], freq[-1], sweep.points,
                        sweep.start, sweep.stop))
            missing = [n for n in node_names if 'v(%s)' % n not in index]
            if missing:
                raise _ChunkFailed('Ngspice returned no data for %s' %
                                   ', '.join(missing[:4]))
            freqs.append(freq)
            columns.append(np.stack(
                [data[:, index['v(%s)' % n]] for n in node_names]))
        return np.concatenate(freqs), np.concatenate(columns, axis=1)

    def _solve(self, rows: np.ndarray, sweeps: Sequence[Sweep],
               cancel: Union[threading.Event, _Stop, None]
               ) -> Tuple[np.ndarray, np.ndarray, List[str], int]:
        """Solve ``rows``; halve and retry when a deck fails, so one bad
        design costs its own row and not the whole chunk."""
        n_ports = len(self._ports)
        nodes = ['dl%dn%d' % (i, j)
                 for i in range(len(rows)) for j in range(n_ports)]
        try:
            results = self._run(self._batch_deck(rows, sweeps), sweeps,
                                cancel)
            freq, volts = self._collect(results, sweeps, nodes)
            volts = volts.reshape(len(rows), n_ports, -1)
            if np.all(np.isfinite(volts)):
                return freq, volts, [''] * len(rows), 1
            reason = 'the simulator returned non-finite values'
        except _ChunkFailed as exc:
            reason = str(exc)
        if len(rows) == 1:
            n_freq = sum(sweep.points for sweep in sweeps)
            empty = np.full((1, n_ports, n_freq), np.nan, dtype=complex)
            return np.concatenate([s.grid() for s in sweeps]), empty, \
                [reason], 1
        half = len(rows) // 2
        f1, v1, m1, p1 = self._solve(rows[:half], sweeps, cancel)
        _f2, v2, m2, p2 = self._solve(rows[half:], sweeps, cancel)
        return f1, np.concatenate([v1, v2]), m1 + m2, 1 + p1 + p2

    def _ratio(self, volts: np.ndarray) -> np.ndarray:
        """Divide outputs by the reference node, if one was named."""
        n_out = len(self.outputs)
        if not self.reference:
            return volts[..., :n_out, :]
        reference = volts[..., n_out:n_out + 1, :]
        with np.errstate(divide='ignore', invalid='ignore'):
            return np.where(reference == 0, np.nan,
                            volts[..., :n_out, :] / reference)

    # -- public API -------------------------------------------------------
    def evaluate(self, values, sweeps: Union[Sweep, Sequence[Sweep]],
                 chunk: Optional[int] = None,
                 workers: Optional[int] = None,
                 cancel: Optional[threading.Event] = None,
                 progress: Optional[Callable[[int, int], None]] = None
                 ) -> Batch:
        """Simulate every row of ``values`` (shape (n, parts)).

        Rows are split into decks of ``chunk`` copies, run in up to
        ``workers`` Ngspice processes at once (by default at most 8).
        ``progress(done, total)`` is called on the calling thread as
        decks finish, in whatever order they do.  Setting ``cancel``
        kills the running simulators and raises ``Cancelled``; nothing
        is returned.
        """
        started = time.perf_counter()
        sweeps = [sweeps] if isinstance(sweeps, Sweep) else list(sweeps)
        if not sweeps:
            raise ValueError('at least one sweep is needed')
        values = np.atleast_2d(np.asarray(values, dtype=float))
        if values.ndim != 2 or values.shape[1] != len(self.parts):
            raise ValueError('expected an array of shape (n, %d), one '
                             'column per varied part' % len(self.parts))
        if not np.all(np.isfinite(values)) or np.any(values <= 0):
            raise ValueError('part values must be finite and positive')
        n_rows = len(values)
        # As many processes as there are processors, bar two left for
        # whoever is waiting; and when each copy is slow to solve, small
        # enough decks that all of those processes have work.
        workers = max(1, int(workers or min(
            _MOST_WORKERS, max(1, (os.cpu_count() or 1) - 2))))
        if not chunk:
            chunk = self.default_chunk
            if chunk < 100:
                chunk = min(chunk, max(4, -(-n_rows // (4 * workers))))
        chunk = max(1, int(chunk))
        groups = [np.arange(s, min(n_rows, s + chunk))
                  for s in range(0, n_rows, chunk)]
        workers = max(1, min(workers, len(groups)))   # no rows, no groups
        n_freq = sum(sweep.points for sweep in sweeps)
        volts = np.full((n_rows, len(self._ports), n_freq), np.nan,
                        dtype=complex)
        messages: Dict[int, str] = {}
        freq = np.concatenate([sweep.grid() for sweep in sweeps])
        processes = done = 0
        failed = False
        stop = _Stop(cancel, self._closed)
        pool = ThreadPoolExecutor(max_workers=workers)
        try:
            futures = {pool.submit(self._solve, values[g], sweeps, stop):
                       g for g in groups}
            # In completion order, so one slow deck (a chunk being halved
            # to find a bad row) does not hold back the progress report.
            for future in as_completed(futures):
                group = futures[future]
                freq, part, notes, count = future.result()
                volts[group] = part
                processes += count
                for row, note in zip(group, notes):
                    if note:
                        messages[int(row)] = note
                done += len(group)
                if cancel is not None and cancel.is_set():
                    raise Cancelled()
                if progress is not None:
                    progress(done, n_rows)
        except BaseException:
            failed = True
            stop.set()        # this evaluation's decks, and only those
            raise
        finally:
            # After an error nothing still queued may start: a wrong
            # grid or a missing simulator would fail the same way again.
            pool.shutdown(wait=True, cancel_futures=failed)
        response = self._ratio(volts)
        ok = np.all(np.isfinite(response), axis=(1, 2))
        for row in np.flatnonzero(~ok):
            messages.setdefault(int(row), 'the reference node is zero')
        return Batch(freq=freq, response=response, ok=ok,
                     outputs=list(self.outputs), messages=messages,
                     elapsed=time.perf_counter() - started,
                     processes=processes)

    def verify(self, values, sweeps: Union[Sweep, Sequence[Sweep]]
               ) -> np.ndarray:
        """Simulate one set of values the plain way and return (outputs, f).

        The circuit is written out flat with the values substituted as
        text, with no subcircuit wrapper, so this is an independent check
        on what ``evaluate`` returns for the same row.
        """
        sweeps = [sweeps] if isinstance(sweeps, Sweep) else list(sweeps)
        row = np.asarray(values, dtype=float).reshape(len(self.parts))
        try:
            results = self._run(self._plain_deck(row, sweeps), sweeps, None)
            _freq, volts = self._collect(results, sweeps, self._ports)
        except _ChunkFailed as exc:
            raise EngineError('the plain run failed: %s' % exc)
        return self._ratio(volts)

    def cancel_running(self) -> None:
        """Kill every Ngspice process this circuit has running.

        The calls waiting for them raise ``Cancelled``.
        """
        with self._lock:
            running = list(self._running)
            self._killed.update(running)
        for process in running:
            try:
                process.kill()
            except OSError:
                pass

    def close(self) -> None:
        """Stop running simulators and remove the temporary folder."""
        self._closed.set()
        self.cancel_running()
        shutil.rmtree(self._workdir, ignore_errors=True)

    def __enter__(self) -> 'Circuit':
        return self

    def __exit__(self, *_exc) -> None:
        self.close()

    def __del__(self) -> None:
        try:
            shutil.rmtree(self._workdir, ignore_errors=True)
        except Exception:
            pass


def _last_lines(text: str, count: int = 3) -> str:
    """What went wrong, from a simulator log, as one line.

    Lines that name a problem come first; a log with none falls back to
    its tail.
    """
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    telling = [line for line in lines if any(
        word in line.lower() for word in (
            'singular', 'error', 'fail', 'abort', 'no such', 'unknown',
            'timestep too small', 'not converge'))]
    chosen = telling[:count] or lines[-count:]
    return ' | '.join(chosen) or 'Ngspice produced no result'
