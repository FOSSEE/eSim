"""Tests for the thermal control profile used by the IRFP240 example."""
import importlib.util
import json
from pathlib import Path
from xml.etree import ElementTree as ET

import pytest

from kicadtoNgspice import thermal_profiles as profiles

EXAMPLES = Path(__file__).resolve().parents[3] / 'Examples'
IRFP240 = EXAMPLES / 'Electrothermal_IRFP240'
GENERATED = """* title
.include power.sub
x1 d g s power
.tran 1e-07 4e-03 0e-00

* Control Statements
.control
run
print allv > plot_data_v.txt
print alli > plot_data_i.txt
.endc
.end
"""


@pytest.fixture
def profile():
    """A small valid profile."""
    return {
        'schema_version': 1,
        'description': 'test',
        'preamble': ['.ic v(tj)=25', '.temp 25'],
        'control': ['save v(tj)', 'tran 1e-07 4e-03 0 1e-07',
                    'print allv > plot_data_v.txt',
                    'print alli > plot_data_i.txt',
                    'write simulation.raw all'],
    }


def store(folder, content):
    """Write a profile into a project folder."""
    (folder / profiles.PROFILE_NAME).write_text(json.dumps(content))


@pytest.mark.parametrize('text, value', [
    ('4e-03', 4e-3), ('100e-09e-00', 1e-7), ('10n', 1e-8), ('2MEG', 2e6)])
def test_spice_numbers(text, value):
    assert profiles.spice_number(text) == pytest.approx(value)


@pytest.mark.parametrize('text', ['', 'abc', '1e999', '4e-03e-01'])
def test_wrong_spice_numbers_are_rejected(text):
    with pytest.raises(ValueError):
        profiles.spice_number(text)


def test_a_project_without_a_profile_is_not_changed(tmp_path):
    assert profiles.load_profile(tmp_path) is None


@pytest.mark.parametrize('name', ['cold', 'hot'])
def test_the_example_projects_are_valid(name):
    profile = profiles.load_profile(IRFP240 / name)
    profiles.validate_analysis(IRFP240 / name, profile)


@pytest.mark.parametrize('change', [
    dict(schema_version=2),
    dict(preamble=['r1 a b 1k']),
    dict(preamble=[]),
    dict(control=['shell dir']),
    dict(control=['save v(tj)']),
    dict(control=['save v(tj)\nquit'])])
def test_an_invalid_profile_is_rejected(tmp_path, profile, change):
    store(tmp_path, dict(profile, **change))
    with pytest.raises(ValueError):
        profiles.load_profile(tmp_path)


@pytest.mark.parametrize('analysis, accepted', [
    ('.tran 100e-09 4e-03 0e-00', True),
    ('.tran 1e-07 4e-03 0 1e-07', True),
    ('.tran 1e-07 5e-03 0', False),
    ('.dc v1 0 5 1', False),
    ('.tran 1e-07 4e-03 0\n.ac dec 10 1 1k', False)])
def test_the_analysis_tab_must_agree(tmp_path, profile, analysis, accepted):
    (tmp_path / 'analysis').write_text(analysis)
    if accepted:
        profiles.validate_analysis(tmp_path, profile)
    else:
        with pytest.raises(ValueError):
            profiles.validate_analysis(tmp_path, profile)


def test_only_the_control_section_is_replaced(profile):
    lines = profiles.compose(GENERATED, profile).splitlines()
    assert lines[:3] == GENERATED.splitlines()[:3]
    assert lines[3:5] == profile['preamble']
    assert lines[-7:-2] == profile['control']
    assert not any(line.startswith('.tran') for line in lines)


def test_a_failed_conversion_keeps_the_previous_netlist(tmp_path, profile):
    target = tmp_path / 'buck.cir.out'
    target.write_text('previous')
    with pytest.raises(ValueError):
        profiles.write_netlist(target, 'no control block', profile)
    assert target.read_text() == 'previous'
    profiles.write_netlist(target, GENERATED, profile)
    assert target.read_text() == profiles.compose(GENERATED, profile)
    assert [p.name for p in tmp_path.iterdir()] == ['buck.cir.out']


def test_the_setup_script_writes_units_that_esim_offers(tmp_path):
    """The Analysis tab shows "sec" for a unit that is not in its list."""
    spec = importlib.util.spec_from_file_location(
        'prepare_examples', IRFP240 / 'prepare_examples.py')
    script = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(script)
    script.prepare(IRFP240, tmp_path / 'irfp240')
    for name in ('cold', 'hot'):
        settings = ET.parse(
            tmp_path / 'irfp240' / name / (name + '_Previous_Values.xml'))
        transient = settings.getroot().find('analysis')[2]
        units = [field.text for field in transient[3:]]
        assert set(units) <= {'sec', 'ms', 'us', 'ns', 'ps'}
