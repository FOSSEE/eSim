"""The saved study, run without the dock: as a function and a command."""
import json

import pytest

from designLab import study as study_io
from designLab.__main__ import main, study_report

_CORNER = {"name": "Corner", "kind": "level_db", "low": 160.0,
           "high": None, "comparison": "<=", "limit": -2.0, "scale": 1.0}


@pytest.fixture
def project(tmp_path, rc_path):
    folder = tmp_path / "filter"
    folder.mkdir()
    text = open(rc_path).read().replace(
        ".ac dec 20 1Hz 100KHz", ".ac lin 101 10Hz 1010Hz")
    (folder / "filter.cir.out").write_text(text)
    return str(folder)


@pytest.fixture
def saved(project):
    """The project with a study saved: one goal, met with room."""
    from designLab.netlist import read_netlist
    deck = read_netlist(study_io.find_netlist(project))
    study = study_io.default_study(deck, project)
    study["specs"] = [dict(_CORNER)]
    study_io.save_study(project, study)
    return project


def test_a_project_without_a_saved_study_says_what_to_do(project, capsys):
    assert main([project]) == 2
    assert "press Save" in capsys.readouterr().err


def test_a_folder_that_is_no_project_is_an_error_not_a_crash(
        tmp_path, capsys):
    assert main([str(tmp_path / "missing")]) == 2
    assert "designLab:" in capsys.readouterr().err


def test_the_report_states_goals_builds_and_causes(ngspice, saved, capsys):
    assert main([saved]) == 0
    text = capsys.readouterr().out
    assert "Design Lab: filter" in text
    assert "ok    Corner" in text
    assert "stay below -2 dB at 160 Hz" in text
    assert "simulated builds meet every goal" in text
    assert 'Share of the variation in "Corner"' in text
    assert text.isascii()                    # safe on any console


def test_a_required_share_of_builds_sets_the_exit_status(
        ngspice, saved, capsys):
    assert main([saved, "--no-causes", "--require", "0.5"]) == 0
    assert "Result: PASS (required: 50% of builds)" in (
        capsys.readouterr().out)
    study = study_io.load_study(saved)
    study["specs"][0]["limit"] = -20.0          # met, but only just
    study_io.save_study(saved, study)
    assert main([saved, "--no-causes", "--require", "1.0"]) == 1
    assert "Result: FAIL (required: 100% of builds): fewer builds pass" in (
        capsys.readouterr().out)


def test_a_missed_goal_fails_even_without_a_required_share(
        ngspice, saved, capsys):
    study = study_io.load_study(saved)
    study["specs"][0]["comparison"] = ">="   # -20 dB is not above -2 dB
    study_io.save_study(saved, study)
    assert main([saved, "--no-causes", "--require", "0.0"]) == 1
    text = capsys.readouterr().out
    assert "MISS  Corner" in text
    # The verdict names the reason, whatever share of builds passes.
    assert "Result: FAIL" in text and "it misses Corner" in text


def test_json_output_is_plain_data_and_repeats_exactly(
        ngspice, saved, capsys):
    assert main([saved, "--json"]) == 0
    first = json.loads(capsys.readouterr().out)
    assert first["passed"] is True
    assert first["goals"][0]["met"] is True
    assert first["goals"][0]["value_db"] == pytest.approx(-20.1, abs=0.1)
    assert 0.0 <= first["builds"]["pass_rate"] <= 1.0
    assert first["causes"]["parts"][0]["part"] in ("r1", "c1")
    assert set(first["design"]) == {"r1", "c1"}
    assert main([saved, "--json"]) == 0
    second = json.loads(capsys.readouterr().out)
    for report in (first, second):
        report["builds"].pop("seconds")
    assert first == second                   # the same seed, the same run


def test_another_seed_is_another_set_of_builds(ngspice, saved):
    one = study_report(saved, causes=False)
    other = study_report(saved, seed=5, causes=False)
    assert other["seed"] == 5
    assert one["builds"]["builds"] == other["builds"]["builds"]


def test_finding_values_reports_the_search_and_uses_its_design(
        ngspice, saved):
    study = study_io.load_study(saved)
    study["specs"] = [dict(_CORNER, limit=-3.5),
                      dict(_CORNER, name="Not too low", comparison=">=",
                           limit=-5.0)]
    study_io.save_study(saved, study)
    report = study_report(saved, find=True, causes=False)
    assert report["search"]["passing"] >= 1
    assert report["search"]["meets_every_goal"]
    assert all(goal["met"] for goal in report["goals"])
    assert report["design"] != {"r1": 1000.0, "c1": 1e-05}


def test_a_level_that_only_just_misses_is_not_printed_as_the_limit(
        ngspice, saved, capsys):
    study = study_io.load_study(saved)
    study["specs"][0]["limit"] = -20.1          # the level is -20.09
    study_io.save_study(saved, study)
    assert main([saved, "--no-causes"]) == 1
    text = capsys.readouterr().out
    assert "-20.09 dB" in text and "MISS" in text


def test_counting_builds_does_not_need_the_fast_model(ngspice, saved):
    study = study_io.load_study(saved)
    study["fast_netlist"] = "not_there.cir.out"
    study_io.save_study(saved, study)
    report = study_report(saved, causes=False)
    assert report["builds"]["builds"] > 0
    with pytest.raises(study_io.StudyError):    # the causes would need it
        study_report(saved, causes=True)


def test_a_circuit_that_cannot_be_measured_is_an_error_not_a_nan(
        ngspice, saved, capsys):
    import os
    path = os.path.join(saved, "filter.cir.out")
    text = open(path).read().replace("c1 ", "r2 ref gnd 1k\nc1 ", 1)
    with open(path, "w") as handle:
        handle.write(text)
    study = study_io.load_study(saved)
    study["reference"] = "ref"                  # a node at zero volts
    study_io.save_study(saved, study)
    assert main([saved, "--json"]) == 2
    captured = capsys.readouterr()
    assert "could not be measured" in captured.err
    assert "NaN" not in captured.out


def test_json_never_carries_a_nan():
    from designLab.__main__ import _plain
    assert _plain({"a": float("nan"), "b": [1.0, float("inf")],
                   "c": "x"}) == {"a": None, "b": [1.0, None], "c": "x"}


def test_a_share_is_between_nought_and_one(saved, capsys):
    with pytest.raises(SystemExit) as stop:      # argparse refuses "90"
        main([saved, "--require", "90"])
    assert stop.value.code == 2
    assert "between 0 and 1" in capsys.readouterr().err


def test_causes_that_cannot_be_ranked_do_not_cost_the_rest(
        ngspice, saved, capsys):
    """With no tolerance at all the builds are identical: there is no
    variation to share out, but the goals and the builds still stand."""
    study = study_io.load_study(saved)
    for row in study["parts"]:
        row["tolerance"] = 0.0
    study_io.save_study(saved, study)
    assert main([saved]) == 0
    text = capsys.readouterr().out
    assert "ok    Corner" in text
    assert "could not be ranked" in text
    assert "Result: PASS" in text


def test_an_old_scipy_is_named_not_crashed_on(saved, capsys, monkeypatch):
    import scipy
    monkeypatch.setattr(scipy, "__version__", "1.8.0")
    assert main([saved]) == 2
    assert "SciPy 1.11 or newer" in capsys.readouterr().err


@pytest.mark.parametrize("spoilt", [
    KeyError("sweep"), TypeError("NoneType"), AttributeError("get"),
    OverflowError("infinity")])
def test_a_study_spoilt_by_hand_is_a_message_not_a_traceback(
        saved, capsys, monkeypatch, spoilt):
    """What an entry that is missing or of the wrong kind raises."""
    from designLab import __main__ as command

    def fail(*_args, **_options):
        raise spoilt
    monkeypatch.setattr(command, "study_report", fail)
    assert main([saved]) == 2
    error = capsys.readouterr().err
    assert "study is not usable" in error
    assert type(spoilt).__name__ in error


def test_a_study_that_is_not_json_names_the_file(saved, capsys):
    with open(study_io.study_path(saved), "w") as handle:
        handle.write("{broken")
    assert main([saved]) == 2
    assert "study.json" in capsys.readouterr().err


def test_a_negative_seed_is_refused_before_anything_runs(saved, capsys):
    with pytest.raises(SystemExit) as stop:
        main([saved, "--seed", "-1"])
    assert stop.value.code == 2
    assert "not negative" in capsys.readouterr().err


def test_a_goal_named_in_any_script_prints_on_any_console(monkeypatch):
    import io
    import sys
    from designLab.__main__ import _say
    raw = io.BytesIO()
    monkeypatch.setattr(sys, "stdout", io.TextIOWrapper(
        raw, encoding="cp1252", errors="strict"))
    _say("ok  \u0928\u0949\u091a caf\u00e9")
    sys.stdout.flush()
    assert raw.getvalue().rstrip() == b"ok  \\u0928\\u0949\\u091a caf\xe9"


def test_a_narrow_miss_and_a_share_are_printed_as_they_are():
    from designLab.__main__ import _level, _text
    assert _level(-19.998, -20.0) == "-19.998"
    assert _level(-20.0, -20.0) == "-20.00"
    assert _level(-31.24, -20.0) == "-31.2"
    text = _text({
        "project": "p", "seed": 0, "design_text": "R1 1 k",
        "goals": [{"name": "g", "met": True, "value_db": -3.0,
                   "limit_db": -2.0, "requirement": "r"}],
        "builds": {"pass_rate": 2047 / 2048, "interval": [0.998, 1.0],
                   "confidence": 0.95, "builds": 2048, "not_simulated": 0},
        "required": 0.995, "passed": True, "why": ""})
    assert "99.95% of 2,048 simulated builds" in text
    assert "(required: 99.5% of builds)" in text


def test_ctrl_c_ends_without_a_traceback(saved, capsys, monkeypatch):
    from designLab import __main__ as command

    def stop(*_args, **_options):
        raise KeyboardInterrupt
    monkeypatch.setattr(command, "study_report", stop)
    assert main([saved]) == 130
    assert "stopped" in capsys.readouterr().err
