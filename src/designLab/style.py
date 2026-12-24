"""How the Design Lab looks, and how it writes a number.

The rules are kept here, apart from the panel, so they can be read in one
place.  Each comes from how established engineering tools and published
guidelines do it (the notes are in the pull request):

* The interface is neutral.  One blue appears on the design's own data,
  on the current step and on a selected row, nowhere else.  The one
  filled button is ink.
* Status colours mark exceptions only: a goal missed, a result out of
  date.  A status is never carried by colour alone.
* Four sizes of text (12, 13, 16 and 24 px) and two weights.
* One-pixel borders, small radii, no gradients, no shadows, no capitals.
* A number is a figure and its unit, set apart from words: never part of
  a sentence.  Units follow the SI: a space before the unit and before
  the percent sign, a real minus sign.
"""
import html
import os
from typing import Dict, List, Tuple

import frontEnd
from frontEnd import theme_utils, tokens

MINUS = '\u2212'
THIN = '\u202f'             # narrow no-break space: 33 %, ±5 %
SPACE = '\u00a0'            # no-break space: −24.1 dB
DASH = '\u2013'
_SUPERSCRIPT = str.maketrans(
    '0123456789-',
    '\u2070\u00b9\u00b2\u00b3\u2074\u2075\u2076\u2077\u2078\u2079\u207b')

# Sizes in px at 100 % zoom.
ROW = 28                 # a table row
HEADER_ROW = 26          # a table's header
STEPS = 40               # the row of steps
READOUT = 56             # the row with the result
BAR = 28                 # the row of chart options
BUTTON = 28              # every button
SIDE = 336               # the goals-and-parts side
CHART_MIN = 240          # the least height a chart is given


# ---------------------------------------------------------------------------
#  numbers
# ---------------------------------------------------------------------------
def number(value: float, digits: int = 1) -> str:
    """A figure with a real minus sign, and never "-0.0"."""
    text = '%.*f' % (digits, value)
    if float(text) == 0.0:
        text = text.lstrip('-')
    return text.replace('-', MINUS)


def db(value: float, digits: int = 1) -> str:
    """A level: "−24.1 dB"."""
    return number(value, digits) + SPACE + 'dB'


def db_near(value: float, limit_value: float) -> str:
    """A level beside its limit: with as many decimals as it takes to
    tell the two apart, so that -25.98 against -26 is not shown as
    "-26.0", which would read as exactly on the limit."""
    digits = 1
    while (digits < 4 and value != limit_value
           and round(value, digits) == round(limit_value, digits)):
        digits += 1
    return db(value, digits)


def limit(spec) -> str:
    """A goal's limit with its sign: "≤ −20 dB"."""
    sign = '\u2264' if spec.comparison == '<=' else '\u2265'
    digits = 0 if float(spec.limit).is_integer() else 1
    return '%s%s%s' % (sign, SPACE, db(spec.limit, digits))


def pct(fraction: float) -> str:
    """A share: "33 %".  Whole numbers, except close to either end,
    where rounding would turn "almost all" into "all"."""
    percent = 100.0 * fraction
    text = '%.0f' % percent
    if 0.0 < percent < 1.0 or 99.0 < percent < 100.0:
        fine = '%.1f' % percent
        if fine not in ('0.0', '100.0'):   # still tells them apart
            text = fine
    return text + THIN + '%'


def rate(fraction: float) -> str:
    """A share of builds.  As ``pct``, but with as many decimals as it
    takes: one build in thousands that fails is never "100 %"."""
    text = pct(fraction)
    if 0.0 < fraction < 1.0 and text in (pct(0.0), pct(1.0)):
        for digits in range(2, 7):
            fine = '%.*f' % (digits, 100.0 * fraction)
            if float(fine) not in (0.0, 100.0):
                return fine + THIN + '%'
    return text


def span(low: float, high: float) -> str:
    """An interval of shares, the unit once: "31–35 %"."""
    return '%s%s%s' % (pct(low).split(THIN)[0], DASH, pct(high))


def tol(fraction: float) -> str:
    """A tolerance: "±5 %"."""
    return '\u00b1%g%s%%' % (100.0 * float(fraction), THIN)


def count(value: float) -> str:
    """A count for reading: 35,695, or 4.7 × 10¹³ when it is huge."""
    if value < 1e7:
        return format(int(round(value)), ',')
    mantissa, _, exponent = ('%.1e' % value).partition('e')
    return '%s \u00d7 10%s' % (
        mantissa, str(int(exponent)).translate(_SUPERSCRIPT))


def listed(names: List[str]) -> str:
    """'C1', 'C1 and C2', 'C1, C2 and C3'."""
    if len(names) < 2:
        return ''.join(names)
    return '%s and %s' % (', '.join(names[:-1]), names[-1])


def hertz(value: float) -> str:
    """A frequency as short as it can be written."""
    return ('%g' % value).replace('-', MINUS)


def band(low: float, high) -> str:
    """Where a goal applies: "49.5–50.5 Hz" or "160 Hz"."""
    if high in (None, ''):
        return '%s%sHz' % (hertz(low), SPACE)
    return '%s%s%s%sHz' % (hertz(low), DASH, hertz(high), SPACE)


def split_unit(text: str) -> Tuple[str, str]:
    """'−24.1 dB' -> ('−24.1', 'dB'); text without a unit -> (text, '')."""
    for gap in (THIN, SPACE):
        head, found, tail = text.rpartition(gap)
        if found and tail and not tail[0].isdigit():
            return head, tail
    return text, ''


# ---------------------------------------------------------------------------
#  colours
# ---------------------------------------------------------------------------
def _rgb(hexv: str):
    return tokens.hex_to_rgb(hexv)


def rgba(hexv: str, alpha: float) -> str:
    red, green, blue = _rgb(hexv)
    return 'rgba(%d,%d,%d,%.3f)' % (red, green, blue, alpha)


def mix(first: str, second: str, share: float) -> str:
    """``share`` of ``second`` blended into ``first``, as a hex colour."""
    one, two = _rgb(first), _rgb(second)
    return '#%02X%02X%02X' % tuple(
        int(round(a + (b - a) * share)) for a, b in zip(one, two))


def palette(dark: bool) -> Dict[str, str]:
    """The theme's surfaces and inks, and the colours derived from them.

    Greys are mixed from the surface and the ink, so they sit right on
    eSim's own light and dark surfaces: ``line`` for control edges
    (3:1), ``rule`` for dividers, ``hair`` for grid lines, ``wash`` for a
    hovered or selected row.  ``data`` is the one blue; ``passes`` and
    ``misses`` are the two fills of the histogram, far apart in lightness
    so they hold on a projector and in greyscale.
    """
    theme = {key: value for key, value in tokens.theme(dark).items()
             if isinstance(value, str)}
    surface, ink = theme['surface'], theme['text']
    data = '#8EC3E6' if dark else '#1F5F8B'
    try:
        chosen = theme_utils.get_preferences().get('accent_color', '')
    except Exception:                  # preferences unreadable: default
        chosen = ''
    if isinstance(chosen, str) and chosen.startswith('#'):
        data = chosen                  # the user's own accent colour
    images = os.path.join(os.path.dirname(frontEnd.__file__), 'images')
    check = os.path.join(
        images, 'check_dark.svg' if dark else 'check_light.svg')
    theme.update(
        ink=ink, on_ink=surface,
        side=theme['surface_2'],
        line=mix(surface, ink, 0.52),
        rule=mix(surface, ink, 0.14 if dark else 0.11),
        hair=mix(surface, ink, 0.10 if dark else 0.08),
        wash=mix(surface, ink, 0.07 if dark else 0.045),
        wash_2=mix(surface, ink, 0.12 if dark else 0.085),
        muted=mix(surface, ink, 0.72),
        quiet=mix(surface, ink, 0.60),
        faint=mix(surface, ink, 0.50),
        bar_quiet=mix(surface, ink, 0.22),
        data=data,
        data_pale=mix(surface, data, 0.36),
        data_tint=mix(surface, data, 0.12),
        passes=data,
        misses='#9E4E14' if dark else '#F4B183',
        misses_edge='#D9864A' if dark else '#B45309',
        missed='#FF8A80' if dark else '#B91C1C',
        stale=theme['warning'] if dark else '#B45309',
        check=check.replace(os.sep, '/'))
    return theme


def figure_html(text: str, theme: Dict[str, str], small: int = 16) -> str:
    """A figure for the readout: the number as it is, its unit smaller
    and lighter after it.  ``A → B`` sets the earlier value back too."""
    def one(part: str, quiet: bool) -> str:
        value, unit = split_unit(part.strip())
        colour = theme['muted'] if quiet else theme['text']
        text = '<span style="color:%s;%s">%s</span>' % (
            colour, 'font-size:%dpx;' % small if quiet else '',
            html.escape(value))
        if unit:
            text += ('<span style="font-size:%dpx;font-weight:400;'
                     'color:%s">%s%s</span>' % (
                         small, theme['muted'], THIN, html.escape(unit)))
        return text
    before, arrow, after = text.partition('\u2192')
    if not arrow:
        return one(text, False)
    return '%s<span style="font-size:%dpx;color:%s"> \u2192 </span>%s' % (
        one(before, True), small, theme['muted'], one(after, False))


# ---------------------------------------------------------------------------
#  the style sheet
# ---------------------------------------------------------------------------
def stylesheet(theme: Dict[str, str]) -> str:
    """Styles for the panel's own pieces, built from the palette."""
    return """
    QWidget#dlRoot, QWidget#dlWork, QWidget#dlReadout,
    QStackedWidget#dlCharts, QWidget#dlSideBody {
        background: transparent; }
    QSplitter#dlSplit { background: transparent; }
    QSplitter#dlSplit::handle { background: %(rule)s; }

    /* ---- the steps: a flat row of equal cells ---- */
    QFrame#dlSteps { background: transparent; border: none;
        border-bottom: 1px solid %(rule)s; }
    QFrame#dlStep { background: transparent; border: none;
        border-bottom: 2px solid transparent; }
    QFrame#dlStep:hover { background: %(wash)s; }
    QFrame#dlStep QLabel { background: transparent; }
    QLabel#dlStepName { font-size: 13px; font-weight: 500;
        color: %(quiet)s; }
    QFrame#dlStep[selected="true"] QLabel#dlStepName { color: %(text)s;
        font-weight: 600; }
    QLabel#dlStepName:disabled { color: %(faint)s; }
    QWidget#dlBarSlot { background: transparent;
        min-height: 2px; max-height: 2px; }
    QProgressBar#dlBar { background: transparent; border: none;
        min-height: 2px; max-height: 2px; }
    QProgressBar#dlBar::chunk { background: %(data)s; }

    /* ---- the readout: a figure, and label-over-value pairs ---- */
    QLabel#dlLabel { font-size: 12px; color: %(muted)s; }
    QLabel#dlLabel[tone="stale"] { color: %(stale)s; }
    QLabel#dlFigure { font-size: 24px; font-weight: 600; color: %(text)s; }
    QLabel#dlValue { font-size: 16px; font-weight: 600; color: %(text)s;
        padding-bottom: 2px; }
    QLabel#dlNote { font-size: 12px; color: %(muted)s; }
    QLabel#dlBanner { background: transparent; color: %(missed)s;
        border: 1px solid %(missed)s; border-radius: 4px;
        padding: 5px 10px; font-size: 12px; }

    /* ---- buttons: one filled, the rest outlined, all one size ---- */
    QPushButton#dlPrimary, QPushButton#dlButton, QPushButton#dlTool {
        min-height: %(button)dpx; max-height: %(button)dpx;
        min-width: 0px; padding: 0px 12px;
        margin: 0px; font-size: 13px; font-weight: 500;
        font-style: normal; border-radius: 4px; }
    QFrame#dlSteps QToolButton { font-size: 12px; color: %(muted)s; }
    QFrame#dlSteps QToolButton:hover { color: %(text)s; }
    QPushButton#dlPrimary { background: %(ink)s; color: %(on_ink)s;
        border: 1px solid %(ink)s; }
    QPushButton#dlPrimary:hover { background: %(muted)s;
        border-color: %(muted)s; }
    QPushButton#dlPrimary:disabled { background: %(wash_2)s;
        border-color: %(wash_2)s; color: %(faint)s; }
    QPushButton#dlButton { background: transparent; color: %(text)s;
        border: 1px solid %(line)s; }
    QPushButton#dlButton:hover { background: %(wash)s; }
    QPushButton#dlButton:disabled { color: %(faint)s;
        border-color: %(rule)s; }
    QPushButton#dlTool { background: transparent; color: %(muted)s;
        border: 1px solid transparent; padding: 0px 10px;
        font-weight: 400; font-size: 12px; }
    QPushButton#dlTool:hover { background: %(wash)s; color: %(text)s; }
    QPushButton#dlTool:checked { background: %(wash_2)s; color: %(text)s; }
    QPushButton#dlTool:disabled { color: %(faint)s; }
    QPushButton#dlTool[attention="true"] { color: %(text)s;
        border: 1px solid %(line)s; }
    QWidget#dlKey { font-size: 12px; color: %(muted)s;
        background: transparent; }

    /* ---- the side: a plain inspector ---- */
    QScrollArea#dlSide { background: %(side)s; border: none; }
    QLabel#dlSection { font-size: 13px; font-weight: 600;
        color: %(text)s; }
    QFrame#dlGoal { background: transparent; border: none;
        border-bottom: 1px solid %(hair)s; }
    QFrame#dlGoal:hover { background: %(wash)s; }
    QFrame#dlGoal[selected="true"] { background: %(data_tint)s; }
    QFrame#dlGoal QLabel { background: transparent; }
    QLabel#dlGoalName { font-size: 13px; color: %(text)s; }
    QLabel#dlGoalMust { font-size: 12px; color: %(muted)s; }
    QLabel#dlGoalNow { font-size: 13px; color: %(text)s; }
    QLabel#dlGoalNow[tone="bad"] { color: %(missed)s; font-weight: 600; }
    QFrame#dlEditor { background: transparent; border: none;
        border-bottom: 1px solid %(hair)s; }
    QFrame#dlEditor QLineEdit, QFrame#dlEditor QComboBox,
    QFrame#dlEditor QDoubleSpinBox, QWidget#dlSettings QLineEdit,
    QWidget#dlSettings QComboBox, QWidget#dlSettings QSpinBox {
        min-height: 18px; max-height: 18px; padding: 2px 6px;
        font-size: 12px;
        border: 1px solid %(line)s; border-radius: 3px;
        background: %(surface)s; color: %(text)s; }
    QWidget#dlSettings QLabel, QWidget#dlSettings QCheckBox {
        font-size: 12px; color: %(muted)s; }

    QTableWidget#dlTable { border: none; background: transparent;
        outline: none; font-size: 13px;
        selection-background-color: %(data_tint)s;
        selection-color: %(text)s; }
    QTableWidget#dlTable::item { padding: 0px 6px; border: none;
        border-radius: 0px; margin: 0px;
        border-bottom: 1px solid %(hair)s; color: %(text)s; }
    QTableWidget#dlTable::item:selected { background: %(data_tint)s;
        color: %(text)s; }
    QTableWidget#dlTable QHeaderView { background: transparent; }
    QTableWidget#dlTable QHeaderView::section {
        background: transparent; border: none;
        border-bottom: 1px solid %(rule)s; padding: 0px 6px;
        color: %(muted)s; font-size: 12px; font-weight: 400;
        text-transform: none; letter-spacing: 0px; }
    QTableWidget#dlTable QHeaderView::section:hover { color: %(muted)s; }
    QTableWidget#dlTable::indicator { width: 13px; height: 13px;
        border: 1px solid %(line)s; border-radius: 2px;
        background: transparent; }
    QTableWidget#dlTable::indicator:checked { background: %(muted)s;
        border-color: %(muted)s; image: url("%(check)s"); }
    QPushButton#dlCell { background: transparent; border: none;
        color: %(text)s; font-size: 13px; font-weight: 400;
        font-style: normal;
        padding: 0px 16px 0px 6px; margin: 0px; min-height: 0px;
        min-width: 0px; border-radius: 3px; text-align: left; }
    QPushButton#dlCell:hover { background: %(wash_2)s; }
    QPushButton#dlCell[changed="true"] { font-weight: 600;
        background: %(data_tint)s; }
    QPushButton#dlDisclosure { background: transparent; border: none;
        color: %(muted)s; font-size: 12px; font-weight: 400;
        font-style: normal; text-align: left; margin: 0px;
        padding: 0px 8px 0px 20px; min-width: 0px;
        min-height: %(button)dpx; max-height: %(button)dpx; }
    QPushButton#dlDisclosure:hover { color: %(text)s; }
    QFrame#dlRule { background: %(hair)s; border: none;
        min-height: 1px; max-height: 1px; }
    QTableWidget#dlTable QScrollBar:vertical { background: transparent;
        width: 6px; margin: 0px; border: none; }
    QTableWidget#dlTable QScrollBar::handle:vertical {
        background: %(line)s; border-radius: 3px; min-height: 24px; }
    QTableWidget#dlTable QScrollBar::add-line:vertical,
    QTableWidget#dlTable QScrollBar::sub-line:vertical { height: 0px; }
    QTableWidget#dlTable QScrollBar::add-page:vertical,
    QTableWidget#dlTable QScrollBar::sub-page:vertical {
        background: transparent; }
    QPushButton#dlCell:disabled { color: %(faint)s; }
    QMenu#dlMenu { background: %(surface)s; color: %(text)s;
        border: 1px solid %(line)s; padding: 4px; font-size: 13px; }
    QMenu#dlMenu::item { padding: 4px 20px 4px 10px; border-radius: 3px; }
    QMenu#dlMenu::item:selected { background: %(wash_2)s;
        color: %(text)s; }
    QMenu#dlMenu::item:disabled { color: %(muted)s; }
    QMenu#dlMenu::separator { height: 1px; background: %(hair)s;
        margin: 3px 4px; }
    """ % dict(theme, button=BUTTON - 2)
