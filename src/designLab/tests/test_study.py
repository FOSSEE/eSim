"""The saved study and the objects built from it."""
import json
import os

import numpy as np
import pytest

from designLab import study as study_io
from designLab.netlist import read_netlist
from designLab.study import StudyError, engineering


@pytest.fixture
def project(tmp_path, rc_path):
    """A project folder named like its netlist, as eSim lays it out."""
    folder = tmp_path / "filter"
    folder.mkdir()
    text = open(rc_path).read().replace(
        ".ac dec 20 1Hz 100KHz", ".ac lin 101 10Hz 1010Hz")
    (folder / "filter.cir.out").write_text(text)
    return str(folder)


def _study(project):
    deck = read_netlist(study_io.find_netlist(project))
    study = study_io.default_study(deck, project)
    study["specs"] = [{"name": "corner", "kind": "level_db", "low": 160.0,
                       "high": None, "comparison": "<=", "limit": -2.0,
                       "scale": 1.0}]
    return study


@pytest.mark.parametrize("value, unit, text", [
    (33000.0, "Ω", "33 kΩ"), (1.2e-7, "F", "120 nF"),
    (4.7e-6, "F", "4.7 µF"), (0.1, "H", "100 mH"),
    (15915.0, "Ω", "15.91 kΩ"), (1e6, "Ω", "1 MΩ"),
    (220.0, "Ω", "220 Ω"),
])
def test_engineering_format(value, unit, text):
    assert engineering(value, unit) == text


def test_find_netlist_prefers_the_folder_name(project, tmp_path):
    assert study_io.find_netlist(project).endswith("filter.cir.out")
    empty = tmp_path / "empty"
    empty.mkdir()
    assert study_io.find_netlist(str(empty)) is None


def test_default_study_reads_parts_probes_and_a_linear_sweep(project):
    study = _study(project)
    assert [part["name"] for part in study["parts"]] == ["r1", "c1"]
    assert study["parts"][0]["series"] == "E24"
    assert study["parts"][0]["tolerance"] == 0.01
    assert study["parts"][1]["series"] == "E12"
    assert study["parts"][1]["tolerance"] == 0.05
    assert (study["output"], study["reference"]) == ("out", "in")
    assert study["sweep"] == {"start": 10.0, "stop": 1010.0, "points": 101}
    assert study["fast_netlist"] == ""


def test_save_and_load_round_trip(project):
    study = _study(project)
    path = study_io.save_study(project, study)
    assert path == study_io.study_path(project)
    assert study_io.load_study(project) == study
    assert json.load(open(path))["schema_version"] == 1
    leftovers = [name for name in os.listdir(os.path.dirname(path))
                 if name.endswith(".tmp")]
    assert leftovers == []


def test_no_saved_study_is_none_and_a_foreign_one_is_refused(project):
    assert study_io.load_study(project) is None
    path = study_io.study_path(project)
    os.makedirs(os.path.dirname(path))
    with open(path, "w") as handle:
        json.dump({"schema_version": 99}, handle)
    with pytest.raises(StudyError, match="different version"):
        study_io.load_study(project)


def test_objects_are_built_from_the_study(project):
    study = _study(project)
    sweep = study_io.build_sweep(study)
    assert (sweep.start, sweep.stop, sweep.points) == (10.0, 1010.0, 101)
    specs = study_io.build_specs(study)
    assert specs[0].name == "corner" and specs[0].limit == -2.0
    tolerances = study_io.build_tolerances(study)
    assert [t.fraction for t in tolerances] == [0.01, 0.05]
    tables = study_io.build_catalogues(study)
    assert 1000.0 in tables[0] and 1e-5 in tables[1]
    with study_io.build_circuit(study, project) as circuit:
        assert circuit.names == ["r1", "c1"]
        assert circuit.outputs == ["out"] and circuit.reference == "in"


def test_unticked_parts_are_left_out(project):
    study = _study(project)
    study["parts"][0]["vary"] = False
    assert [p["name"] for p in study_io.varied(study)] == ["c1"]
    assert len(study_io.build_tolerances(study)) == 1
    with study_io.build_circuit(study, project) as circuit:
        np.testing.assert_array_equal(circuit.nominal, [10e-6])


@pytest.mark.parametrize("change, message", [
    (lambda s: s.update(specs=[]), "at least one goal"),
    (lambda s: s["specs"][0].update(low=165.0), "not one of the"),
    (lambda s: s["specs"][0].update(comparison="<"), "not usable"),
    (lambda s: s.update(sweep={"start": 10, "stop": 5, "points": 9}),
     "sweep is not usable"),
    (lambda s: [p.update(vary=False) for p in s["parts"]],
     "at least one part"),
    (lambda s: s.update(output=""), "node to measure"),
    (lambda s: s.update(netlist="gone.cir.out"), "is missing"),
    (lambda s: s["parts"][0].update(series="E13"), "unknown series"),
])
def test_a_study_that_cannot_run_says_what_to_fix(project, change, message):
    study = _study(project)
    change(study)
    with pytest.raises(StudyError, match=message):
        study_io.build_sweep(study)
        study_io.build_specs(study)
        study_io.build_tolerances(study)
        study_io.build_catalogues(study)
        study_io.build_circuit(study, project).close()


@pytest.mark.parametrize("content, message", [
    (b"", "damaged"), (b'{"schema_version": 1, "par', "damaged"),
    (b"\xff\xfe\x00", "damaged"), (b"[1, 2]", "not a Design Lab study"),
])
def test_a_damaged_study_file_is_named_in_the_error(
        project, content, message):
    path = study_io.study_path(project)
    os.makedirs(os.path.dirname(path))
    with open(path, "wb") as handle:
        handle.write(content)
    with pytest.raises(StudyError, match=message) as error:
        study_io.load_study(project)
    assert path in str(error.value)


def test_reconcile_fills_in_what_a_hand_edited_study_lacks(project):
    deck = read_netlist(study_io.find_netlist(project))
    study = {"schema_version": 1, "design": None, "specs": None,
             "sweep": {"points": 11},
             "parts": [{"name": "R1", "tolerance": 0.02}, {"vary": False},
                       "c1", {"name": "r1"}, {"name": "gone"}]}
    study = study_io.reconcile(study, deck)
    assert [part["name"] for part in study["parts"]] == ["r1", "c1"]
    assert study["parts"][0]["tolerance"] == 0.02
    assert study["parts"][0]["series"] == "E24"
    assert study["sweep"] == {"start": 10.0, "stop": 1010.0, "points": 11}
    assert study["specs"] == [] and study["design"] == {}
    study_io.build_catalogues(study)
    study_io.build_circuit(study, project).close()


@pytest.mark.parametrize("card", [".ac lin 1 50Hz 50Hz",
                                  ".ac lin 100 0 1KHz"])
def test_a_sweep_the_engine_cannot_run_is_not_the_default(project, card):
    path = study_io.find_netlist(project)
    text = open(path).read().replace(".ac lin 101 10Hz 1010Hz", card)
    with open(path, "w") as handle:
        handle.write(text)
    study = study_io.default_study(read_netlist(path), project)
    study_io.build_sweep(study)


@pytest.mark.parametrize("key", ["tolerance", "low"])
def test_a_missing_or_empty_part_setting_is_a_study_error(project, key):
    for change in (lambda row: row.pop(key), lambda row: row.update(
            {key: None})):
        study = _study(project)
        change(study["parts"][0])
        with pytest.raises(StudyError):
            study_io.build_tolerances(study)
            study_io.build_catalogues(study)
