"""A study's results as files that leave eSim: a report and a parts list.

The report is one HTML page with its charts inside it, so it can be
mailed, printed or handed in as it is.  The parts list is a CSV file with
plain numbers, for a spreadsheet or an order form.

Nothing here knows about Qt or runs an analysis: the dock hands over
words, rows and pictures it already has.
"""
import base64
import csv
import html
import io
import os
import tempfile
from dataclasses import dataclass, field
from typing import Any, Dict, List, Sequence, Tuple

from .study import FOLDER

REPORT = 'report.html'
PARTS = 'parts.csv'

# (field of a parts row, heading in the CSV file)
_COLUMNS = (
    ('name', 'Reference'), ('kind', 'Type'), ('value', 'Value'),
    ('unit', 'Unit'), ('label', 'Marked'), ('series', 'Series'),
    ('tolerance', 'Tolerance (%)'), ('schematic', 'Schematic value'))

_STYLE = """
body { font: 15px/1.5 "Segoe UI", "Noto Sans", Arial, sans-serif;
       color: %(text)s; background: %(surface)s;
       max-width: 880px; margin: 0 auto; padding: 32px 24px 48px; }
h1 { font-size: 26px; font-weight: 600; margin: 0 0 2px; }
h2 { font-size: 18px; font-weight: 600; margin: 40px 0 8px; }
p { margin: 0 0 8px; }
.note { color: %(muted)s; font-size: 13px; }
.warn { border: 1px solid %(rule)s; border-radius: 6px;
        padding: 10px 14px; margin: 20px 0 0; }
table { border-collapse: collapse; width: 100%%;
        font-variant-numeric: tabular-nums; }
th, td { text-align: left; padding: 6px 12px 6px 0;
         border-bottom: 1px solid %(hair)s; }
th { color: %(muted)s; font-weight: 400; font-size: 13px; }
.num { text-align: right; }
.figure { font-size: 34px; font-weight: 600; line-height: 1.2; }
dl { display: flex; flex-wrap: wrap; gap: 4px 32px; margin: 8px 0 12px; }
dt { color: %(muted)s; font-size: 13px; }
dd { margin: 0; }
img { display: block; width: 100%%; height: auto; }
.key { color: %(muted)s; font-size: 13px; margin: 0 0 6px; }
.key span { margin-right: 18px; white-space: nowrap; }
.key i { display: inline-block; width: 12px; height: 12px;
         margin-right: 6px; vertical-align: -1px; border-radius: 2px; }
.key i.line { height: 0; width: 18px; border-top: 2px solid;
              vertical-align: 4px; border-radius: 0; }
.key i.dash { height: 0; width: 18px; border-top: 2px dashed;
              vertical-align: 4px; border-radius: 0; }
.key i.whisker { width: 0; border-left: 2px solid; border-radius: 0; }
@media print { body { padding: 0; } section { break-inside: avoid; } }
"""


@dataclass
class Section:
    """One step's result: its heading, readout, chart and small print."""

    title: str
    label: str
    figure: str
    pairs: Sequence[Tuple[str, str]] = ()
    note: str = ''
    foot: str = ''
    chart: bytes = b''            # a PNG picture
    key: Sequence[Tuple[str, str, str]] = ()   # (mark, colour, words)


@dataclass
class Report:
    """Everything the page says, in the order it says it."""

    title: str
    subtitle: str
    goals: Sequence[Tuple[str, str, str]]      # name, must, now
    parts: Sequence[Dict[str, Any]]
    sections: List[Section] = field(default_factory=list)
    warning: str = ''
    method: str = ''


def _cells(tag: str, items: Sequence[Tuple[str, bool]]) -> str:
    return '<tr>%s</tr>' % ''.join(
        '<%s%s>%s</%s>' % (tag, ' class="num"' if right else '',
                           html.escape(text), tag)
        for text, right in items)


def _key(entries: Sequence[Tuple[str, str, str]]) -> str:
    marks = []
    for mark, colour, words in entries:
        paint = 'background' if mark == 'box' else 'border-color'
        marks.append('<span><i class="%s" style="%s: %s"></i>%s</span>' % (
            html.escape(mark), paint, html.escape(colour),
            html.escape(words)))
    return '<p class="key">%s</p>' % ''.join(marks) if marks else ''


def _section(section: Section) -> str:
    pairs = ''.join('<div><dt>%s</dt><dd>%s</dd></div>' % (
        html.escape(name), html.escape(value))
        for name, value in section.pairs)
    lines = ['<section>', '<h2>%s</h2>' % html.escape(section.title),
             '<p class="note">%s</p>' % html.escape(section.label),
             '<p class="figure">%s</p>' % html.escape(section.figure)]
    if pairs:
        lines.append('<dl>%s</dl>' % pairs)
    if section.chart:
        lines += [_key(section.key),
                  '<img alt="%s" src="data:image/png;base64,%s">' % (
                      html.escape('Chart: %s, %s %s' % (
                          section.title, section.label, section.figure)),
                      base64.b64encode(section.chart).decode('ascii'))]
    for text in (section.note, section.foot):
        if text:
            lines.append('<p class="note">%s</p>' % html.escape(text))
    return '\n'.join(lines + ['</section>'])


def to_html(report: Report, theme: Dict[str, str]) -> str:
    """The whole page as text.  ``theme`` is a :mod:`style` palette."""
    lines = [
        '<!DOCTYPE html>', '<html lang="en">', '<head>',
        '<meta charset="utf-8">',
        '<meta name="viewport" content="width=device-width">',
        '<title>%s</title>' % html.escape(report.title),
        '<style>%s</style>' % (_STYLE % theme), '</head>', '<body>',
        '<h1>%s</h1>' % html.escape(report.title),
        '<p class="note">%s</p>' % html.escape(report.subtitle)]
    if report.warning:
        lines.append('<p class="warn">%s</p>' % html.escape(report.warning))
    if report.goals:
        lines += ['<h2>Goals</h2>', '<table>',
                  _cells('th', [('Goal', False), ('Must', False),
                                ('With exact values', True)])]
        lines += [_cells('td', [(name, False), (must, False), (now, True)])
                  for name, must, now in report.goals]
        lines.append('</table>')
    lines += ['<h2>Parts</h2>', '<table>',
              _cells('th', [('Part', False), ('Value', True),
                            ('Tolerance', True), ('Series', False),
                            ('In the schematic', True)])]
    lines += [_cells('td', [
        (row['name'], False), (row['label'], True),
        (row['tolerance_label'], True), (row['series'], False),
        (row['schematic_label'], True)]) for row in report.parts]
    lines.append('</table>')
    lines += [_section(section) for section in report.sections]
    if report.method:
        lines += ['<h2>How this was made</h2>',
                  '<p class="note">%s</p>' % html.escape(report.method)]
    return '\n'.join(lines + ['</body>', '</html>', ''])


def to_csv(parts: Sequence[Dict[str, Any]]) -> str:
    """The parts list as CSV text, one row per part."""
    stream = io.StringIO()
    writer = csv.writer(stream, lineterminator='\n')
    writer.writerow([heading for _field, heading in _COLUMNS])
    for row in parts:
        writer.writerow([row[name] for name, _heading in _COLUMNS])
    return stream.getvalue()


def _write(path: str, text: str, encoding: str) -> None:
    """Write the file whole or leave the earlier one as it was."""
    handle, temporary = tempfile.mkstemp(dir=os.path.dirname(path),
                                         suffix='.tmp')
    try:
        with os.fdopen(handle, 'w', encoding=encoding,
                       newline='') as stream:
            stream.write(text)
        os.replace(temporary, path)
    except BaseException:
        if os.path.exists(temporary):
            os.remove(temporary)
        raise


def save(project_dir: str, report: Report, theme: Dict[str, str]
         ) -> Tuple[str, str]:
    """Write both files beside the saved study; return their paths."""
    folder = os.path.join(project_dir, FOLDER)
    os.makedirs(folder, exist_ok=True)
    page = os.path.join(folder, REPORT)
    parts = os.path.join(folder, PARTS)
    # Excel reads a CSV file as UTF-8 only when it starts with a mark.
    _write(parts, to_csv(report.parts), 'utf-8-sig')
    _write(page, to_html(report, theme), 'utf-8')
    return page, parts
