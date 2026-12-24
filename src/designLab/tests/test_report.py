"""The report and the parts list: what leaves eSim, and what must not."""
import csv
import io
import re

import pytest

from designLab import report, style
from designLab.tests.test_dock import (_CORNER, _run, panel,  # noqa: F401
                                       project)


@pytest.fixture
def opened(monkeypatch):
    """Files the panel asked the system to open, instead of opening."""
    from PyQt6 import QtGui
    calls = []
    monkeypatch.setattr(QtGui.QDesktopServices, 'openUrl',
                        lambda url: calls.append(url.toLocalFile()))
    return calls


def _read(folder, name):
    with open('%s/design_lab/%s' % (folder, name),
              encoding='utf-8-sig') as stream:
        return stream.read()


def _row(**changes):
    row = {'name': 'C1', 'kind': 'capacitor', 'value': '1e-08',
           'unit': 'F', 'label': '10 nF', 'series': 'E12',
           'tolerance': '5', 'tolerance_label': '5 %',
           'schematic': '1e-07', 'schematic_label': '100 nF'}
    return dict(row, **changes)


def test_words_from_the_project_cannot_break_the_page():
    page = report.to_html(report.Report(
        title='<script>x</script>', subtitle='a & b',
        goals=[('<b>', 'stay below', '1 dB')], parts=[_row(name='<R1>')],
        sections=[report.Section('T', 'L', '<i>', pairs=[('<', '>')])]),
        style.palette(False))
    assert '<script>' not in page and '<R1>' not in page
    assert '&lt;script&gt;' in page and 'a &amp; b' in page


def test_the_parts_list_is_plain_numbers_a_spreadsheet_reads():
    rows = list(csv.reader(io.StringIO(report.to_csv([_row()]))))
    assert rows[0][:4] == ['Reference', 'Type', 'Value', 'Unit']
    assert float(rows[1][2]) == pytest.approx(1e-8)
    assert rows[1][6] == '5'


def test_a_failed_write_keeps_the_earlier_report(tmp_path, monkeypatch):
    path = tmp_path / 'report.html'
    path.write_text('earlier')

    def refuse(*_args):
        raise OSError('disk full')
    monkeypatch.setattr(report.os, 'replace', refuse)
    with pytest.raises(OSError):
        report._write(str(path), 'new', 'utf-8')
    assert path.read_text() == 'earlier'
    assert [item.name for item in tmp_path.iterdir()] == ['report.html']


def test_nothing_to_report_before_there_is_a_goal(panel):  # noqa: F811
    assert not panel.report_button.isEnabled()


def test_the_report_holds_each_result_and_opens(
        ngspice, panel, project, opened):  # noqa: F811
    panel._add_goal(dict(_CORNER))
    _run(panel, 'preview')
    assert panel.report_button.isEnabled()
    _run(panel, 'yield')
    _run(panel, 'preview')
    panel.report_button.click()
    page = _read(project, 'report.html')
    assert [path.rsplit('/', 1)[-1] for path in opened] == ['report.html']
    assert re.findall('<h2>(.*?)</h2>', page) == [
        'Goals', 'Parts', 'Circuit', 'Builds', 'How this was made']
    assert page.count('data:image/png;base64,') == 2
    assert style.pct(panel._shown['yield']['rate'].pass_rate) in page
    assert _read(project, 'parts.csv').count('\n') == 3
    # Making it leaves the panel as it was.
    assert panel.view == 'response' or panel.view == 'yield'
    assert 'report.html' in panel.status.text()


def test_a_result_that_is_out_of_date_is_named_and_left_out(
        ngspice, panel, project, opened):  # noqa: F811
    panel._add_goal(dict(_CORNER))
    _run(panel, 'yield')
    panel._change_parts([0], 'tolerance', 0.10)
    _run(panel, 'preview')
    assert 'yield' in panel._stale
    panel._make_report()
    page = _read(project, 'report.html')
    assert '<h2>Builds</h2>' not in page
    assert 'Left out' in page and 'Builds' in page


def test_a_folder_that_cannot_be_written_is_said_not_raised(
        ngspice, panel, opened, monkeypatch):  # noqa: F811
    panel._add_goal(dict(_CORNER))
    _run(panel, 'preview')

    def refuse(*_args, **_kwargs):
        raise PermissionError('read-only folder')
    monkeypatch.setattr(report, 'save', refuse)
    panel._make_report()
    assert 'read-only folder' in panel.status.text()
    assert not opened
