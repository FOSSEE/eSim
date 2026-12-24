"""The Design Lab's charts.

Four drawings, each a plain function of a Matplotlib figure and the data:
the response against its goals, the spread of simulated builds, the
histogram of builds against a limit, and each part's effect on the
variation.  The conventions follow established engineering and statistics
tools rather than chart defaults:

* Text is the interface's own size (12 px) and font, in grey.  One grid
  direction, no frame, no tick marks, no key inside the plot.
* A goal is a limit line over its own band, with the forbidden side
  lightly filled and the limit's number at the line's end.  Nothing on
  the chart turns red: a response entering the fill is the signal.
* A band too narrow to read on the full axis gets a detail view beside
  it, marked on the overview by a tint.  No inset, no connector lines.
* Before and after are two panels on one shared axis.
* Exact values are read by pointing: :class:`Hover` draws a crosshair
  and a readout over a kept copy of the chart, so nothing is redrawn.
"""
import textwrap
from typing import Any, Dict, List, Optional, Sequence, Tuple

import numpy as np
from matplotlib import font_manager, patheffects
from matplotlib.patches import Rectangle
from matplotlib.ticker import FuncFormatter, NullFormatter

from frontEnd import theme_utils

from . import style

_FAMILY: List[str] = []
_NARROW = 0.05           # a goal under this share of the sweep is narrow
_ROW_PITCH = 76          # px between ranked bars, at most


def family() -> List[str]:
    """The interface's fonts that Matplotlib can also find, best first."""
    if not _FAMILY:
        for name in theme_utils.ui_font_families():
            try:
                font_manager.findfont(name, fallback_to_default=False)
            except Exception:          # not installed for Matplotlib
                continue
            _FAMILY.append(name)
        _FAMILY.append('DejaVu Sans')
    return _FAMILY


class Look:
    """Colours and sizes for one drawing, at one zoom."""

    def __init__(self, theme: Dict[str, str], scale: float = 1.0) -> None:
        self.theme = theme
        self.scale = scale
        self.face = theme['surface']
        self.text = theme['text']
        self.muted = theme['muted']
        self.faint = theme['faint']
        self.grid = theme['hair']
        self.data = theme['data']

    def pt(self, px: float) -> float:
        """Points for a size given in px at 100 % zoom (100 dpi)."""
        return px * 0.72 * self.scale

    def halo(self):
        """An outline in the background colour, so text stays readable
        where it crosses a line."""
        return [patheffects.withStroke(linewidth=self.pt(4),
                                       foreground=self.face)]

    def font(self, px: float = 12, weight: str = 'normal') -> Dict[str, Any]:
        return {'fontsize': self.pt(px), 'fontfamily': family(),
                'fontweight': weight}


def _dress(axes, look: Look, grid: str = 'y') -> None:
    """The frame every chart shares: grey 12 px ticks, one grid
    direction, a baseline, nothing else."""
    axes.set_facecolor(look.face)
    for side in ('top', 'right', 'left', 'bottom'):
        axes.spines[side].set_visible(False)
    base = 'bottom' if grid == 'y' else 'left'
    axes.spines[base].set_visible(True)
    axes.spines[base].set_color(look.theme['rule'])
    axes.spines[base].set_linewidth(look.pt(1))
    axes.tick_params(colors=look.muted, length=0, labelsize=look.pt(12),
                     pad=look.pt(6))
    try:
        axes.tick_params(labelfontfamily=family())
    except (TypeError, ValueError):    # Matplotlib before 3.8
        pass
    for label in (axes.xaxis.label, axes.yaxis.label):
        label.set_color(look.muted)
        label.set_fontsize(look.pt(12))
        label.set_fontfamily(family())
    axes.grid(True, axis=grid, color=look.grid, linewidth=look.pt(1))
    axes.grid(False, axis='x' if grid == 'y' else 'y')
    axes.set_axisbelow(True)


def message(figure, look: Look, text: str) -> list:
    """An empty chart with one quiet line in the middle."""
    figure.clear()
    figure.set_facecolor(look.face)
    if text:
        # Broken into lines that fit: a letter is about half as wide as
        # the type is high.
        letter = look.pt(13) * figure.dpi / 72.0 * 0.55
        room = max(20, int(0.85 * figure.bbox.width / letter))
        figure.text(0.5, 0.5, textwrap.fill(text, room), ha='center',
                    va='center', linespacing=1.5, color=look.muted,
                    **look.font(13))
    return []


def _tag(figure, look: Look, text: str, colour: str) -> None:
    if text:
        figure.text(0.995, 0.992, text, ha='right', va='top', color=colour,
                    **look.font(12))


# ---------------------------------------------------------------------------
#  goals on a response
# ---------------------------------------------------------------------------
def _band(spec) -> Tuple[float, float]:
    measurement = spec.measurement
    return measurement.low, (measurement.high or measurement.low)


def narrow_goal(freq, specs, selected: int = -1) -> int:
    """The goal to show in detail: the selected one if it is too narrow
    to read on the full axis, else the first that is; -1 if none."""
    span = freq[-1] - freq[0]
    log = freq[0] > 0 and freq[-1] / freq[0] >= 1000
    if log or span <= 0:
        return -1

    def is_narrow(index: int) -> bool:
        if specs[index].measurement.kind == 'band_ripple_db':
            return False
        low, high = _band(specs[index])
        return (high - low) < _NARROW * span
    order = [selected] if 0 <= selected < len(specs) else []
    order += [k for k in range(len(specs)) if k not in order]
    return next((k for k in order if is_narrow(k)), -1)


def _window(freq, spec) -> Tuple[float, float]:
    """About three band widths around a narrow goal, inside the sweep."""
    low, high = _band(spec)
    span = freq[-1] - freq[0]
    half = max(1.5 * (high - low), 0.025 * span)
    centre = 0.5 * (low + high)
    return max(freq[0], centre - half), min(freq[-1], centre + half)


def _limits(axes, look: Look, specs, selected: int, label: bool = True,
            skip: Sequence[int] = ()) -> None:
    """Each goal as engineers draw a requirement: a line over its own
    band, a narrow strip of shade on the side the curve must keep out
    of, the number beyond the strip.  The strip is shallow on purpose:
    shading the whole forbidden region would outweigh the curve."""
    bottom, top = axes.get_ylim()
    left_edge, right_edge = axes.get_xlim()
    depth = 0.028 * (top - bottom)
    for index, spec in enumerate(specs):
        if index in skip or spec.measurement.kind == 'band_ripple_db':
            continue
        low, high = _band(spec)
        if high < left_edge or low > right_edge:
            continue
        chosen = index == selected
        colour = look.text if chosen else look.muted
        ceiling = spec.comparison == '<='
        edge = spec.limit + (depth if ceiling else -depth)
        if high > low:
            axes.fill_between(
                [low, high], spec.limit, edge, color=look.text,
                alpha=0.24 if chosen else 0.15, linewidth=0, zorder=0.5)
            axes.plot([low, high], [spec.limit, spec.limit], color=colour,
                      linewidth=look.pt(1.5), solid_capstyle='butt',
                      zorder=2.2)
        else:
            axes.plot([low], [spec.limit], marker='_',
                      markersize=look.pt(18), markeredgewidth=look.pt(1.5),
                      color=colour, zorder=2.2)
        if not label:
            continue
        # The number sits clear of the strip, so its outline never cuts
        # into the shade: at the right end of a wide band, centred over
        # a narrow one.
        left, right = max(low, left_edge), min(high, right_edge)
        narrow = (right - left) < 0.2 * (right_edge - left_edge)
        axes.annotate(
            style.limit(spec),
            xy=((left + right) / 2.0 if narrow else right, edge),
            xytext=(0 if narrow else -look.pt(4),
                    look.pt(3 if ceiling else -3)),
            textcoords='offset points',
            ha='center' if narrow else 'right',
            va='bottom' if ceiling else 'top', color=look.text,
            path_effects=look.halo(), zorder=6, **look.font(12))
    axes.set_ylim(bottom, top)
    axes.set_xlim(left_edge, right_edge)


def _worst(axes, look: Look, freq, level, specs,
           only: Optional[Sequence[int]] = None) -> None:
    """A dot, with its value, on the point closest to each limit."""
    bottom, top = axes.get_ylim()
    left_edge, right_edge = axes.get_xlim()
    for index, spec in enumerate(specs):
        if spec.measurement.kind == 'band_ripple_db':
            continue
        if only is not None and index not in only:
            continue
        low, high = _band(spec)
        pad = 1e-9 * max(abs(high), 1.0)
        inside = np.flatnonzero((freq >= low - pad) & (freq <= high + pad))
        if not len(inside):
            continue
        ceiling = spec.comparison == '<='
        pick = inside[np.argmax(level[inside]) if ceiling
                      else np.argmin(level[inside])]
        if not (bottom <= level[pick] <= top
                and left_edge <= freq[pick] <= right_edge):
            continue
        axes.plot([freq[pick]], [level[pick]], 'o', markersize=look.pt(7),
                  color=look.data, markeredgecolor=look.face,
                  markeredgewidth=look.pt(1.5), zorder=5)
        before = level[pick - 1] if pick > 0 else None
        after = level[pick + 1] if pick + 1 < len(level) else None
        if before is None or after is None:
            leftward = after is None
        else:
            leftward = (before > after) if ceiling else (before < after)
        axes.annotate(
            style.db(level[pick]), xy=(freq[pick], level[pick]),
            xytext=(look.pt(-8 if leftward else 8),
                    look.pt(-5 if ceiling else 5)),
            textcoords='offset points',
            ha='right' if leftward else 'left',
            va='top' if ceiling else 'bottom', color=look.text,
            path_effects=look.halo(), zorder=6, **look.font(12, 'bold'))


def _plain_hertz(value: float, _position=None) -> str:
    """A decade as people write it: 1, 10, 100, 1 k, 10 k, 1 M."""
    for size, prefix in ((1e9, 'G'), (1e6, 'M'), (1e3, 'k')):
        if value >= size:
            return '%g%s%s' % (value / size, style.THIN, prefix)
    return '%g' % value


def _frequency_axis(axes, freq) -> None:
    if freq[0] > 0 and freq[-1] / freq[0] >= 1000:
        axes.set_xscale('log')
        axes.xaxis.set_major_formatter(FuncFormatter(_plain_hertz))
        axes.xaxis.set_minor_formatter(NullFormatter())
    axes.set_xlim(freq[0], freq[-1])


def _level_window(specs, levels) -> Optional[Tuple[float, float]]:
    """The same window whatever the curve does, so the chart does not
    jump between steps: from 25 dB under the lowest limit to just above
    the highest thing drawn.

    A needle that dips under that floor at a few frequencies (a notch)
    is cut off, or it would flatten everything else.  A response that
    lives down there over a good part of the sweep (a filter rolling
    off) is shown whole.
    """
    if not specs:
        return None
    limits = [spec.limit for spec in specs]
    tops = [float(np.max(level[np.isfinite(level)])) for level in levels
            if np.isfinite(level).any()]
    high = max([max(limits) + 3.0] + [top + 1.0 for top in tops])
    floor = min(limits) - 25.0
    design = np.asarray(levels[0], dtype=float)
    if np.isfinite(design).any() and np.nanmean(design < floor) > 0.08:
        floor = max(float(np.nanmin(design)) - 2.0, min(limits) - 80.0)
    return floor, high


def _cut_off(axes, look: Look, freq, level) -> None:
    """Where the design's curve dips out of the bottom of the chart, say
    how low it goes: the chart is cut there, the circuit is not."""
    bottom = axes.get_ylim()[0]
    left, right = axes.get_xlim()
    inside = np.flatnonzero((freq >= left) & (freq <= right)
                            & np.isfinite(level))
    if not len(inside):
        return
    lowest = inside[np.argmin(level[inside])]
    if level[lowest] >= bottom:
        return
    axes.annotate(
        '\u2193 %s' % style.db(level[lowest], 0),
        xy=(freq[lowest], bottom), xytext=(look.pt(8), look.pt(6)),
        textcoords='offset points', ha='left', va='bottom',
        color=look.muted, path_effects=look.halo(), zorder=6,
        **look.font(12))


def _sweep_axes(figure, freq, specs, selected: int, detail: bool):
    """The axes for a sweep: one, or two side by side when a goal is too
    narrow to be seen on the whole sweep.  Returns (main, side, goal)."""
    goal = narrow_goal(freq, specs, selected) if detail and specs else -1
    if goal < 0:
        return figure.add_subplot(111), None, -1
    grid = figure.add_gridspec(1, 2, width_ratios=[2.05, 1.0])
    main = figure.add_subplot(grid[0, 0])
    return main, figure.add_subplot(grid[0, 1], sharey=main), goal


def _finish_sweep(look: Look, main, side, freq, specs, goal: int,
                  selected: int, limits: bool) -> None:
    """Labels, the tint that says where the detail comes from, limits."""
    main.set_xlabel('Frequency (Hz)')
    main.set_ylabel('Level (dB)')
    if side is not None:
        window = _window(freq, specs[goal])
        main.axvspan(window[0], window[1], color=look.data, alpha=0.08,
                     linewidth=0, zorder=0.4)
        side.tick_params(labelleft=False)
        side.set_xlabel('Frequency (Hz)')
        side.set_title('%s, %s' % (specs[goal].name,
                                   style.band(*_band(specs[goal]))),
                       loc='left', color=look.muted, pad=look.pt(6),
                       **look.font(12))
    if limits and specs:
        _limits(main, look, specs, selected,
                skip=[goal] if side is not None else ())
        if side is not None:
            _limits(side, look, specs[:goal + 1], goal if selected < 0
                    else selected, skip=range(goal))


def response(figure, look: Look, freq, curves, specs, selected: int = -1,
             limits: bool = True, detail: bool = True,
             markers: bool = False, tag: str = '',
             tag_colour: str = '') -> list:
    """One or two responses against the goals.

    ``curves`` holds ``(level, name)``: the first is the design (drawn
    solid in the data colour), a second is what it is compared with
    (dashed grey).  Returns what :class:`Hover` can read.
    """
    figure.clear()
    figure.set_facecolor(look.face)
    main, side, goal = _sweep_axes(figure, freq, specs, selected, detail)
    styles = [(look.data, '-', 2.25, 3),
              (look.muted, (0, (5, 3)), 1.75, 2.5)]
    targets = []
    for axes in (main, side):
        if axes is None:
            continue
        _dress(axes, look)
        window = None if axes is main else _window(freq, specs[goal])
        near = (slice(None) if window is None else
                (freq >= window[0]) & (freq <= window[1]))
        # Where the sweep puts only a few points inside the goal's band,
        # the detail shows them: the lines between are not measured.
        low, high = _band(specs[goal]) if window else (0.0, 0.0)
        sparse = window is not None and np.count_nonzero(
            (freq >= low) & (freq <= high)) < 5
        for (level, _name), (colour, dash, width, order) in reversed(
                list(zip(curves, styles))):
            axes.plot(freq[near], level[near], color=colour, linestyle=dash,
                      linewidth=look.pt(width), zorder=order,
                      solid_capstyle='round',
                      marker='o' if sparse else None,
                      markersize=look.pt(3.5))
        if window is None:
            _frequency_axis(axes, freq)
        else:
            axes.set_xlim(*window)
        targets.append({'kind': 'lines', 'axes': axes, 'x': freq,
                        'series': [(name, level) for level, name in curves]})
    span = _level_window(specs, [level for level, _ in curves])
    if span is not None:
        main.set_ylim(*span)
        _cut_off(main, look, freq, curves[0][0])
    _finish_sweep(look, main, side, freq, specs, goal, selected, limits)
    if markers and specs:
        design = curves[0][0]
        wide = [k for k in range(len(specs)) if k != goal]
        _worst(main, look, freq, design, specs,
               only=wide if side is not None else None)
        if side is not None:
            _worst(side, look, freq, design, specs, only=[goal])
    _tag(figure, look, tag, tag_colour or look.muted)
    return targets


def envelope(figure, look: Look, freq, levels, specs, selected: int = -1,
             limits: bool = True, detail: bool = True, tag: str = '',
             tag_colour: str = '') -> list:
    """Where the builds fall: the middle half and nine tenths of them,
    around the median."""
    figure.clear()
    figure.set_facecolor(look.face)
    main, side, goal = _sweep_axes(figure, freq, specs, selected, detail)
    bands = np.percentile(levels, [5, 25, 50, 75, 95], axis=0)
    targets = []
    for axes in (main, side):
        if axes is None:
            continue
        _dress(axes, look)
        window = None if axes is main else _window(freq, specs[goal])
        near = (slice(None) if window is None else
                (freq >= window[0]) & (freq <= window[1]))
        axes.fill_between(freq[near], bands[0][near], bands[4][near],
                          color=look.data, alpha=0.14, linewidth=0,
                          zorder=2)
        axes.fill_between(freq[near], bands[1][near], bands[3][near],
                          color=look.data, alpha=0.30, linewidth=0,
                          zorder=2.1)
        axes.plot(freq[near], bands[2][near], color=look.data,
                  linewidth=look.pt(2.25), zorder=3)
        if window is None:
            _frequency_axis(axes, freq)
        else:
            axes.set_xlim(*window)
        targets.append({'kind': 'lines', 'axes': axes, 'x': freq,
                        'series': [('Median', bands[2]),
                                   ('95th percentile', bands[4]),
                                   ('5th percentile', bands[0])]})
    span = _level_window(specs, [bands[2], bands[4]])
    if span is not None:
        main.set_ylim(*span)
    _finish_sweep(look, main, side, freq, specs, goal, selected, limits)
    _tag(figure, look, tag, tag_colour or look.muted)
    return targets


# ---------------------------------------------------------------------------
#  builds against a limit
# ---------------------------------------------------------------------------
def _edges(pools, limit: float) -> np.ndarray:
    """Bins for every panel at once, with one edge exactly on the limit,
    so that no bar straddles it."""
    # Every build is inside the bins: none is gathered into an end bar.
    low = min(min(float(np.min(pool)) for pool in pools), limit)
    high = max(max(float(np.max(pool)) for pool in pools), limit)
    span = max(high - low, 1e-6)
    step = next((size for size in (0.05, 0.1, 0.2, 0.25, 0.5, 1.0, 2.0,
                                   5.0, 10.0, 20.0)
                 if span / size <= 34), span / 34)
    first = np.floor((low - limit) / step)
    last = max(np.ceil((high - limit) / step), first + 1)
    return limit + step * np.arange(first, last + 1)


def histogram(figure, look: Look, panels: List[Dict[str, Any]], spec,
              several: bool = False, tag: str = '',
              tag_colour: str = '') -> list:
    """Every build's figure for one goal, against its limit.

    Each panel is a dict with ``values``, ``passed`` (meets every goal),
    and, when there are two (before and after), a ``title`` and a
    ``rate``.  Builds that pass are the dark part of each bar, builds
    that miss any goal the light part above it.  ``several`` says that
    there is more than the one goal on the axis, so that a build can
    sit on the right side of this limit and still miss another.
    """
    figure.clear()
    figure.set_facecolor(look.face)
    pools = [panel['values'] for panel in panels if len(panel['values'])]
    if not pools:
        return message(figure, look,
                       'None of the builds could be simulated.')
    edges = _edges(pools, spec.limit)
    theme = look.theme
    targets = []
    shared = None
    stacked = len(panels) > 1
    tallest = 0.0
    passing, missing = (('pass all goals', 'miss a goal') if several
                        else ('pass', 'miss'))
    for row, panel in enumerate(panels):
        # Both panels share both scales: a taller bar is more builds.
        axes = figure.add_subplot(len(panels), 1, row + 1, sharex=shared,
                                  sharey=shared)
        shared = shared or axes
        _dress(axes, look)
        values = np.clip(panel['values'], edges[0], edges[-1])
        passed = np.asarray(panel['passed'], dtype=bool)
        good, _ = np.histogram(values[passed], bins=edges)
        bad, _ = np.histogram(values[~passed], bins=edges)
        width = np.diff(edges)
        # A one-pixel seam in the background colour between bars keeps
        # the edge at the limit crisp.
        seam = dict(edgecolor=look.face, linewidth=look.pt(1))
        axes.bar(edges[:-1], good, width=width, align='edge',
                 color=theme['passes'], zorder=3, **seam)
        # Light against dark, and a sparse pattern on the light one:
        # the two stay apart in grey, on a washed-out projector and for
        # every kind of colour vision.
        missed = axes.bar(edges[:-1], bad, width=width, bottom=good,
                          align='edge', color=theme['misses'],
                          edgecolor=theme['misses_edge'], hatch='//',
                          linewidth=0, zorder=3)
        for bar in missed:
            if hasattr(bar, 'set_hatch_linewidth'):
                bar.set_hatch_linewidth(look.pt(0.6))
        axes.bar(edges[:-1], bad, width=width, bottom=good, align='edge',
                 color='none', zorder=3.1, **seam)
        tallest = max(tallest, float((good + bad).max()))
        axes.set_ylim(0, max(1.0, tallest) * 1.16)
        axes.set_xlim(edges[0], edges[-1])
        axes.axvline(spec.limit, color=look.text, linewidth=look.pt(1.5),
                     zorder=4)
        axes.set_ylabel('Builds')
        ceiling = spec.comparison == '<='
        if row == 0:
            # Beside the line at its top, on the side that misses; the
            # other side is kept for the note below.
            axes.annotate(
                style.limit(spec), xy=(spec.limit, 1.0),
                xycoords=('data', 'axes fraction'),
                xytext=(look.pt(8 if ceiling else -8), -look.pt(8)),
                textcoords='offset points',
                ha='left' if ceiling else 'right', va='top',
                color=look.text, path_effects=look.halo(), zorder=6,
                **look.font(14 if stacked else 13, 'bold'))
        here = (values <= spec.limit) if ceiling else (values >= spec.limit)
        elsewhere = int(np.count_nonzero(here & ~passed))
        if several and elsewhere:
            # The light caps on the passing side of this limit.
            axes.annotate(
                '%s miss another goal' % style.count(elsewhere),
                xy=(spec.limit, 1.0), xycoords=('data', 'axes fraction'),
                xytext=(look.pt(-8 if ceiling else 8), -look.pt(8)),
                textcoords='offset points',
                ha='right' if ceiling else 'left', va='top',
                color=look.muted, path_effects=look.halo(), zorder=6,
                **look.font(12))
        if stacked:
            for x, text, side in ((0.0, panel['title'], 'left'),
                                  (1.0, panel['rate'], 'right')):
                axes.annotate(
                    text, xy=(x, 1.0), xycoords='axes fraction',
                    xytext=(0, look.pt(5)), textcoords='offset points',
                    ha=side, va='bottom', color=look.text,
                    **look.font(14, 'bold'))
            if row < len(panels) - 1:
                axes.tick_params(labelbottom=False)
        targets.append({'kind': 'bins', 'axes': axes, 'edges': edges,
                        'good': good, 'bad': bad, 'elsewhere': elsewhere,
                        'words': (passing, missing)})
    axes.set_xlabel('%s (dB)' % spec.name)
    engine = figure.get_layout_engine()
    if stacked and engine is not None:   # air between the two panels
        try:
            engine.set(hspace=0.07)
        except (TypeError, ValueError):
            pass
    _tag(figure, look, tag, tag_colour or look.muted)
    return targets


# ---------------------------------------------------------------------------
#  each part's effect on the variation
# ---------------------------------------------------------------------------
def effects(figure, look: Look, names: Sequence[str], total, alone,
            interval, tolerances, leaders: Sequence[int], goal: str,
            tag: str = '', tag_colour: str = '') -> list:
    """Ranked bars: the pale bar is a part's total effect (alone and
    together with others), the dark inner bar its effect alone, the thin
    line the 95 % interval of the total.  Leading parts are in the data
    colour, the rest in grey."""
    figure.clear()
    figure.set_facecolor(look.face)
    order = list(np.argsort(-np.asarray(total)))
    count = len(order)
    # Rows no further apart than a comfortable pitch: with few parts the
    # chart keeps to the top instead of stretching bars to fill the room.
    # Sizes here are in px at 100 % zoom; the canvas counts device
    # pixels, which on a dense display are more.
    ratio = getattr(figure.canvas, 'device_pixel_ratio', 1.0) or 1.0
    room = figure.bbox.height / ratio
    foot = 64 * look.scale
    need = count * _ROW_PITCH * look.scale + foot
    if room > need * 1.1:
        grid = figure.add_gridspec(2, 1, height_ratios=[need, room - need])
        axes = figure.add_subplot(grid[0, 0])
        pitch = _ROW_PITCH * look.scale
    else:
        axes = figure.add_subplot(111)
        pitch = max(1.0, (room - foot) / count)
    # Bars of one thickness whatever the room: about 24 px.
    thick = min(0.56, 28 * look.scale / pitch)
    _dress(axes, look, grid='x')
    places = np.arange(count)[::-1]            # largest at the top
    whole = 100 * np.clip(np.asarray(total)[order], 0.0, None)
    single = 100 * np.clip(np.asarray(alone)[order], 0.0, None)
    low = 100 * np.clip(np.asarray(interval)[order, 0], 0.0, None)
    high = 100 * np.clip(np.asarray(interval)[order, 1], 0.0, None)
    theme = look.theme
    tones = [theme['data'] if k in leaders else look.faint for k in order]
    pale = [theme['data_pale'] if k in leaders else theme['bar_quiet']
            for k in order]
    axes.barh(places, whole, height=thick, color=pale, zorder=3)
    axes.barh(places, single, height=thick * 0.34, color=tones,
              zorder=3.2)
    axes.hlines(places, low, high, color=look.text,
                linewidth=look.pt(1.5), zorder=3.4)
    reach = max(100.0, float(high.max()))
    # One right-aligned column just past the longest interval, so that
    # no figure looks as if it belonged to the end of an interval.
    column = max(float(high.max()), float(whole.max()))
    for place, value in zip(places, whole):
        axes.annotate(style.pct(value / 100.0), xy=(column, place),
                      xytext=(look.pt(52), 0), textcoords='offset points',
                      ha='right', va='center', color=look.text,
                      **look.font(13))
    axes.set_yticks(places)
    axes.set_yticklabels([''] * count)
    for place, k in zip(places, order):
        axes.annotate(
            names[k].upper(), xy=(0, place), xycoords=('axes fraction',
                                                       'data'),
            xytext=(-look.pt(58), 0), textcoords='offset points',
            ha='left', va='center', color=look.text, **look.font(13))
        if tolerances is not None and tolerances[k] is not None:
            axes.annotate(
                style.tol(tolerances[k]), xy=(0, place),
                xycoords=('axes fraction', 'data'),
                xytext=(-look.pt(8), 0), textcoords='offset points',
                ha='right', va='center', color=look.muted,
                **look.font(12))
    axes.set_ylim(-0.6, count - 0.4)
    axes.set_xlim(0, reach * 1.10)
    axes.set_xlabel('Effect on variation in %s (%%)' % goal.lower(),
                    labelpad=look.pt(6))
    _tag(figure, look, tag, tag_colour or look.muted)
    return [{'kind': 'rows', 'axes': axes, 'places': places,
             'rows': [(names[k].upper(), whole[i], single[i], low[i],
                       high[i]) for i, k in enumerate(order)]}]


# ---------------------------------------------------------------------------
#  reading values by pointing
# ---------------------------------------------------------------------------
class Hover:
    """A crosshair and a readout that follow the pointer.

    They are drawn over a copy of the finished chart kept from its last
    painting, so moving the pointer costs a blit, not a redraw.
    """

    def __init__(self, canvas, look_of) -> None:
        self.canvas = canvas
        self._look_of = look_of        # the panel's current Look
        self._targets: list = []
        self._artists: Dict[Any, Dict[str, Any]] = {}
        self._background = None
        self._shown = False
        canvas.mpl_connect('draw_event', self._painted)
        canvas.mpl_connect('motion_notify_event', self._moved)
        canvas.mpl_connect('axes_leave_event', self._left)
        canvas.mpl_connect('figure_leave_event', self._left)

    def watch(self, targets: list) -> None:
        """Call after every drawing with what the drawing returned."""
        self._targets = targets
        self._artists = {}
        self._background = None
        self._shown = False
        look = self._look_of()
        for target in targets:
            axes = target['axes']
            box = axes.text(
                0.012, 0.975, '', transform=axes.transAxes, ha='left',
                va='top', color=look.text, animated=True, zorder=20,
                linespacing=1.35,
                bbox=dict(boxstyle='round,pad=0.45,rounding_size=0.25',
                          facecolor=look.face, edgecolor=look.theme['line'],
                          linewidth=look.pt(1)), **look.font(12))
            parts: Dict[str, Any] = {'box': box}
            if target['kind'] == 'lines':
                parts['line'] = axes.axvline(
                    target['x'][0], color=look.faint, linewidth=look.pt(1),
                    animated=True, zorder=10)
                parts['dots'] = [
                    axes.plot([], [], 'o', markersize=look.pt(6),
                              color=look.data if index == 0 else look.faint,
                              markeredgecolor=look.face,
                              markeredgewidth=look.pt(1.5), animated=True,
                              zorder=11)[0]
                    for index in range(len(target['series']))]
            else:
                parts['mark'] = axes.add_patch(Rectangle(
                    (0, 0), 0, 0, facecolor='none', edgecolor=look.text,
                    linewidth=look.pt(1), animated=True, zorder=10))
            self._artists[axes] = parts

    def _painted(self, _event) -> None:
        self._background = self.canvas.copy_from_bbox(
            self.canvas.figure.bbox)
        self._shown = False

    def _left(self, _event=None) -> None:
        if self._shown and self._background is not None:
            self.canvas.restore_region(self._background)
            self.canvas.blit(self.canvas.figure.bbox)
        self._shown = False

    def _moved(self, event) -> None:
        target = next((t for t in self._targets
                       if t['axes'] is event.inaxes), None)
        if (target is None or self._background is None
                or event.xdata is None or event.ydata is None):
            self._left()
            return
        axes = target['axes']
        parts = self._artists[axes]
        drawn = [parts['box']]
        if target['kind'] == 'lines':
            x = target['x']
            index = int(np.argmin(np.abs(x - event.xdata)))
            parts['line'].set_xdata([x[index], x[index]])
            lines = ['%s Hz' % style.hertz(x[index])]
            bottom, top = axes.get_ylim()
            for dot, (name, level) in zip(parts['dots'], target['series']):
                inside = bottom <= level[index] <= top
                dot.set_data([x[index]] if inside else [],
                             [level[index]] if inside else [])
                lines.append('%s  %s' % (style.db(level[index]), name)
                             if name else style.db(level[index]))
            drawn += [parts['line']] + parts['dots']
        elif target['kind'] == 'bins':
            edges = target['edges']
            index = int(np.clip(np.searchsorted(edges, event.xdata) - 1, 0,
                                len(edges) - 2))
            good, bad = target['good'][index], target['bad'][index]
            parts['mark'].set_bounds(edges[index], 0,
                                     edges[index + 1] - edges[index],
                                     good + bad)
            lines = ['%s to %s' % (style.number(edges[index], 2),
                                   style.db(edges[index + 1], 2)),
                     '%s %s' % (style.count(good), target['words'][0]),
                     '%s %s' % (style.count(bad), target['words'][1])]
            drawn.append(parts['mark'])
        else:
            places = target['places']
            index = int(np.argmin(np.abs(places - event.ydata)))
            name, whole, single, low, high = target['rows'][index]
            parts['mark'].set_bounds(0, places[index] - 0.32,
                                     max(whole, high), 0.64)
            lines = ['%s' % name,
                     'Total effect  %s' % style.pct(whole / 100.0),
                     '95 %% interval  %s to %s' % (
                         style.pct(low / 100.0).split(style.THIN)[0],
                         style.pct(high / 100.0)),
                     'Alone  %s' % style.pct(single / 100.0)]
            drawn.append(parts['mark'])
        parts['box'].set_text('\n'.join(lines))
        # Keep the readout out from under the pointer.
        left_half = event.x < (axes.bbox.x0 + axes.bbox.x1) / 2
        parts['box'].set_x(0.988 if left_half else 0.012)
        parts['box'].set_ha('right' if left_half else 'left')
        self.canvas.restore_region(self._background)
        for artist in drawn:
            axes.draw_artist(artist)
        # Everything drawn here lies inside the axes: only that part of
        # the window is sent to the screen.
        self.canvas.blit(axes.bbox)
        self._shown = True
