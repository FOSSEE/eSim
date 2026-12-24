"""The dock, offscreen: what a user sees and can do, step by step."""
import pytest

from designLab import study as study_io

_CORNER = {"name": "Corner", "kind": "level_db", "low": 160.0,
           "high": None, "comparison": "<=", "limit": -2.0}
_THIN, _SPACE = "\u202f", "\u00a0"


@pytest.fixture
def project(tmp_path, rc_path):
    folder = tmp_path / "filter"
    folder.mkdir()
    text = open(rc_path).read().replace(
        ".ac dec 20 1Hz 100KHz", ".ac lin 101 10Hz 1010Hz")
    (folder / "filter.cir.out").write_text(text)
    return str(folder)


@pytest.fixture
def panel(qapp, project):
    from designLab.dock import DesignLabPanel
    widget = DesignLabPanel(project)
    widget._timer.stop()            # tests run the preview themselves
    yield widget
    widget.close()
    widget.deleteLater()
    qapp.processEvents()


def _run(panel, analysis):
    """Run an analysis on this thread, as the worker would."""
    panel._timer.stop()
    study = panel._collect()
    panel.study = study
    nominal = [panel.design[part["name"]]
               for part in study_io.varied(study)]
    panel._running = analysis
    panel._job_revision = panel._revision
    panel._finished(panel._work(lambda kind, text: None, analysis, study,
                                nominal, False))
    panel._timer.stop()


def _state(panel, key):
    return panel.tabs[key].state


def _figure(panel):
    return panel.readout.figure_text


def _labels(panel):
    return [label for label, _value in panel.readout.pairs]


# -- opening ------------------------------------------------------------
def test_it_opens_on_the_parts_and_asks_for_a_goal(panel):
    assert panel.parts_table.rowCount() == 2
    assert panel.cell_text(0, 1) == "R1"
    assert panel.cell_text(0, 2) == "1 k\u03a9"
    assert panel.cell_text(0, 3) == "E24"
    assert panel.cell_text(1, 4) == "\u00b15" + _THIN + "%"
    assert panel.output_box.currentText() == "out"
    assert panel.reference_box.currentText() == "in"
    assert not panel.advanced.isVisibleTo(panel)
    assert panel.readout.label.text() == "Goals"
    assert _figure(panel) == "None yet"
    assert not panel.goals_empty.isHidden()
    # The one thing to do is offered; the steps wait for a goal.
    assert not panel.next_button.isHidden()
    assert panel.next_button.text() == "Add goal"
    assert not any(panel.tabs[key].isEnabled()
                   for key in ("select", "yield", "sensitivity"))


def test_the_panel_has_no_title_no_sentences_and_one_filled_button(panel):
    """What the panel is made of: steps, a readout, a chart, a side."""
    from PyQt6 import QtWidgets
    assert [tab.name.text() for tab in panel.tabs.values()] == [
        "Circuit", "Standard values", "Builds", "Causes"]
    filled = [button for button in panel.findChildren(QtWidgets.QPushButton)
              if button.objectName() == "dlPrimary"]
    assert filled == [panel.next_button]
    # Every tab is the same width: none is squeezed by its words.
    panel.resize(1500, 900)
    panel.show()
    QtWidgets.QApplication.processEvents()
    widths = {tab.width() for tab in panel.tabs.values()}
    assert max(widths) - min(widths) <= 1


def test_a_circuit_can_be_looked_at_before_any_goal_exists(
        qapp, ngspice, panel):
    _run(panel, "preview")
    assert panel._preview_data is not None
    assert _figure(panel) == "None yet"
    assert _labels(panel) == ["Sweep", "Range"]
    assert panel.readout.pairs[0][1] == "10\u20131010" + _SPACE + "Hz"
    axes = panel._figures["response"].axes
    assert len(axes) == 1 and axes[0].lines      # the response is drawn
    # A first goal is offered that the circuit as drawn just meets.
    panel._next_action()
    spec = panel.study["specs"][0]
    assert (spec["low"], spec["high"]) == (10.0, 1010.0)
    assert not panel.goal_editor.isHidden()
    _run(panel, "preview")
    assert _figure(panel) == "1 of 1"
    assert all(panel.tabs[key].isEnabled()
               for key in ("select", "yield", "sensitivity"))


def test_tabs_start_unrun_and_each_step_offers_itself(panel):
    panel._add_goal(dict(_CORNER))
    for key, label in (("select", "Find standard values"),
                       ("yield", "Simulate builds"),
                       ("sensitivity", "Explain variation")):
        assert _state(panel, key) == "none"
        panel._choose(key)
        assert panel.view == key
        assert _figure(panel) == "Not run"
        assert panel.tabs[key].toolTip().startswith("Not run")
        assert not panel.next_button.isHidden()
        assert panel.next_button.text() == label


def test_asking_without_a_goal_explains_instead_of_running(panel):
    assert not panel._start("yield")
    assert panel._job is None
    assert not panel.banner.isHidden()
    assert "at least one goal" in panel.banner.text()


def test_asking_with_no_part_to_vary_explains_instead_of_running(panel):
    panel._add_goal(dict(_CORNER))
    for row in panel.study["parts"]:
        row["vary"] = False
    assert not panel._start("yield")
    assert "at least one part" in panel.banner.text()


def test_a_folder_without_a_netlist_is_explained(qapp, tmp_path):
    from designLab.dock import DesignLabPanel
    empty = tmp_path / "empty"
    empty.mkdir()
    widget = DesignLabPanel(str(empty))
    try:
        assert _figure(widget) == "Cannot open this project"
        assert "no netlist" in widget.banner.text()
        assert not widget.banner.isHidden()
        assert widget.next_button.isHidden()
        assert not widget.side.isEnabled()
        assert not any(tab.isEnabled() for tab in widget.tabs.values())
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def test_a_netlist_design_lab_cannot_use_is_explained(qapp, tmp_path):
    from designLab.dock import DesignLabPanel
    folder = tmp_path / "gates"
    folder.mkdir()
    (folder / "gates.cir.out").write_text(
        "* gates\nv1 in gnd ac 1\na1 [in] [out] bridge\n.end\n")
    widget = DesignLabPanel(str(folder))
    try:
        assert "XSPICE" in widget.banner.text()
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


# -- goals and parts ----------------------------------------------------
def test_goals_read_as_a_limit_and_a_band_and_edit_through_the_form(panel):
    panel._add_goal(dict(_CORNER))
    assert len(panel._goal_rows) == 1
    assert panel.goals_empty.isHidden()
    row = panel._goal_rows[0]
    assert row.name.text() == "Corner"
    assert row.must.text() == (
        "\u2264" + _SPACE + "\u22122" + _SPACE + "dB, 160" + _SPACE + "Hz")
    assert panel.goal_editor.isHidden()      # the form opens on request
    panel._edit_goal(0)
    assert not panel.goal_editor.isHidden()
    panel.goal_high.setText("310")
    panel.goal_limit.setValue(-1.5)
    panel.goal_name.setText("Flat")
    panel._goal_edited()
    spec = panel.study["specs"][0]
    assert (spec["kind"], spec["high"], spec["limit"]) == (
        "band_max_db", 310.0, -1.5)
    assert panel._goal_rows[0].must.text() == (
        "\u2264" + _SPACE + "\u22121.5" + _SPACE + "dB, 160\u2013310"
        + _SPACE + "Hz")
    panel.goal_side.setCurrentIndex(1)
    panel._goal_edited()
    assert panel.study["specs"][0]["kind"] == "band_min_db"
    assert panel._goal_rows[0].must.text().startswith("\u2265")
    panel._remove_goal()
    assert not panel._goal_rows
    assert not panel.goals_empty.isHidden()


def test_an_end_frequency_below_the_start_is_refused_not_guessed(panel):
    panel._add_goal(dict(_CORNER, kind="band_max_db", high=310.0))
    panel._edit_goal(0)
    panel.goal_high.setText("100")
    panel._goal_edited()
    assert panel.study["specs"][0]["high"] == 310.0
    assert "above the start" in panel.banner.text()
    panel.goal_high.setText("")              # one frequency, said plainly
    panel._goal_edited()
    assert panel.study["specs"][0]["kind"] == "level_db"
    assert panel.banner.isHidden()


def test_a_new_goal_opens_ready_to_be_edited(panel):
    panel._add_goal()
    assert len(panel._goal_rows) == 1
    assert not panel.goal_editor.isHidden()
    assert panel.goal_name.text() == "Goal 1"


def test_adding_a_goal_while_another_is_being_edited_copies_nothing(
        panel):
    """The form once kept the first goal's values while the new goal
    was selected, and Done then wrote them into the new goal."""
    panel._add_goal(dict(_CORNER))
    panel._edit_goal(0)
    panel.goal_name.setText("Renamed")           # a draft, not yet taken
    panel._add_goal()
    assert panel.study["specs"][0]["name"] == "Renamed"   # taken first
    assert panel._goal_index == 1
    assert panel.goal_name.text() == "Goal 2"    # the form is the new one's
    assert panel.goal_limit.value() == panel.study["specs"][1]["limit"]
    panel.edit_goal_button.setChecked(False)     # Done
    assert [spec["name"] for spec in panel.study["specs"]] == [
        "Renamed", "Goal 2"]
    assert panel.study["specs"][1]["low"] == 10.0


def test_a_check_that_finishes_does_not_overwrite_what_is_being_typed(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    panel._edit_goal(0)
    panel.goal_name.setText("Reject mains")      # typed, focus still there
    _run(panel, "preview")                       # the check comes back
    assert panel.goal_name.text() == "Reject mains"
    panel.goal_high.setText("100")               # below the start
    panel.edit_goal_button.setChecked(False)     # Done
    assert not panel.goal_editor.isHidden()      # stays open
    assert panel.edit_goal_button.isChecked()
    assert "above the start" in panel.banner.text()
    panel.goal_high.setText("")
    panel.edit_goal_button.setChecked(False)
    assert panel.goal_editor.isHidden()
    assert panel.study["specs"][0]["name"] == "Reject mains"


def test_a_goal_form_refuses_what_is_not_a_number(panel):
    panel._add_goal(dict(_CORNER))
    panel._edit_goal(0)
    panel.goal_low.setText("nan")
    panel._goal_edited()
    assert panel.study["specs"][0]["low"] == 160.0
    assert "must be numbers" in panel.banner.text()


def test_a_long_goal_name_does_not_widen_the_side(qapp, panel):
    panel.resize(1400, 900)
    panel.show()
    qapp.processEvents()
    wide = panel.side_body.width()
    panel._add_goal(dict(_CORNER, name="Temperature compensated power "
                         "line rejection over the whole mains band"))
    for _ in range(5):
        qapp.processEvents()
    assert panel.side_body.width() == wide
    row = panel._goal_rows[0]
    assert row.name.text().startswith("Temperature compensated")
    assert row.name.toolTip() == row.name.text()     # cut short on screen


def test_goal_buttons_appear_only_for_a_selected_goal(panel):
    panel._add_goal(dict(_CORNER))
    panel._select_goal(-1)
    assert panel.edit_goal_button.isHidden()
    assert panel.remove_goal_button.isHidden()
    panel._select_goal(0)
    assert not panel.edit_goal_button.isHidden()
    assert not panel.remove_goal_button.isHidden()
    assert panel._goal_rows[0].property("selected") == "true"


def test_a_choice_in_a_cell_goes_to_every_selected_row(panel):
    series = panel._cells[(1, "series")]
    tolerance = panel._cells[(1, "tolerance")]
    assert [label for label, _value in series.choices] == [
        "E6", "E12", "E24", "E96"]
    assert tolerance.current == 0.05
    # One row: the choice is that row's own.
    panel._cell_picked(1, "tolerance", 0.10)
    assert panel.study["parts"][1]["tolerance"] == 0.10
    assert panel.study["parts"][0]["tolerance"] == 0.01
    assert panel.cell_text(1, 4) == "\u00b110" + _THIN + "%"
    # Both rows selected: the cell says so, and one choice changes both.
    panel.parts_table.selectAll()
    assert panel.parts_note.text() == "2 of 2 selected"
    assert panel._cells[(0, "series")].heading == (
        "Apply to 2 selected parts")
    panel._cell_picked(0, "series", "E6")
    assert [row["series"] for row in panel.study["parts"]] == ["E6", "E6"]
    assert panel.cell_text(0, 3) == panel.cell_text(1, 3) == "E6"
    # A cell outside the selection changes its own row only.
    panel.parts_table.clearSelection()
    panel.parts_table.selectRow(1)
    panel._cell_picked(0, "series", "E96")
    assert [row["series"] for row in panel.study["parts"]] == ["E96", "E6"]


def test_the_choice_columns_are_as_wide_as_what_they_hold(qapp, panel):
    """A width fixed in px once cut the last digit of "E12" at 110 %."""
    panel.resize(1400, 900)
    panel.show()
    qapp.processEvents()
    for column, field in ((3, "series"), (4, "tolerance")):
        for row in range(panel.parts_table.rowCount()):
            cell = panel._cells[(row, field)]
            assert panel.parts_table.columnWidth(column) >= (
                cell.sizeHint().width())


def test_a_selection_with_fixed_parts_counts_only_what_it_can_change(
        panel):
    panel.parts_table.item(0, 0).setCheckState(
        panel.parts_table.item(1, 0).checkState().Unchecked)
    panel.parts_table.selectAll()
    assert panel.parts_note.text() == "2 of 2 selected"
    assert panel._cells[(1, "tolerance")].heading == ""    # one target
    panel._cell_picked(1, "tolerance", 0.20)
    assert panel.study["parts"][1]["tolerance"] == 0.20
    assert panel.study["parts"][0]["tolerance"] == 0.01    # fixed: as it was


def test_cells_are_kept_when_the_table_is_refreshed(panel):
    """A cell made again on every change would flicker, and one being
    deleted while it announces a choice would crash."""
    before = dict(panel._cells)
    panel._cell_picked(1, "tolerance", 0.10)
    panel._refresh_parts()
    assert panel._cells == before
    assert panel.parts_table.cellWidget(1, 4) is before[(1, "tolerance")]


def test_a_part_that_does_not_vary_shows_the_value_it_is_simulated_at(
        panel):
    panel.design["r1"] = 1200.0
    panel._refresh_parts()
    assert panel.cell_text(0, 2) == "1.2 k\u03a9"
    panel.parts_table.item(0, 0).setCheckState(
        panel.parts_table.item(1, 0).checkState().Unchecked)
    assert panel.study["parts"][0]["vary"] is False
    assert panel.cell_text(0, 2) == "1 k\u03a9"       # the schematic's
    assert panel.cell_text(0, 4) == "Fixed"
    assert not panel._cells[(0, "tolerance")].isEnabled()


def test_saving_keeps_goals_tolerances_and_the_design(qapp, panel,
                                                      project):
    from designLab.dock import DesignLabPanel
    panel._add_goal(dict(_CORNER))
    panel._cell_picked(1, "tolerance", 0.10)
    panel.design["r1"] = 1200.0
    panel.seed_box.setValue(7)
    panel._advanced_edited()
    assert panel.save_button.isEnabled()
    panel._save()
    assert not panel.save_button.isEnabled()     # nothing left to save
    saved = study_io.load_study(project)
    assert saved["parts"][1]["tolerance"] == pytest.approx(0.10)
    assert saved["specs"][0]["kind"] == "level_db"
    assert saved["design"]["r1"] == 1200.0 and saved["seed"] == 7
    assert "Saved" in panel.status.text()
    again = DesignLabPanel(project)
    again._timer.stop()
    try:
        assert len(again._goal_rows) == 1
        assert again.design["r1"] == 1200.0
        assert again.cell_text(0, 2) == "1.2 k\u03a9"
        assert not again.save_button.isEnabled()
    finally:
        again.close()
        again.deleteLater()
        qapp.processEvents()


# -- the circuit and the three steps -------------------------------------
def test_the_circuit_as_it_stands_is_checked_against_its_goals(
        ngspice, panel):
    """1 kOhm and 10 uF put the corner near 16 Hz, so at 160 Hz the
    level is about -20 dB: below -2 dB, and not above it."""
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    row = panel._goal_rows[0]
    # A goal that is met shows its value and nothing else.
    assert row.now.text() == "\u221220.1" + _SPACE + "dB"
    assert row.now.property("tone") == ""
    assert panel.readout.label.text() == "Goals met"
    assert _figure(panel) == "1 of 1"
    assert _state(panel, "response") == "done"
    assert panel.next_button.text() == "Simulate builds"
    panel._edit_goal(0)
    panel.goal_side.setCurrentIndex(1)       # must stay above -2 dB
    panel._goal_edited()
    _run(panel, "preview")
    # One that is missed says so in a word, not by colour alone.
    assert panel._goal_rows[0].now.text().endswith("Missed")
    assert panel._goal_rows[0].now.property("tone") == "bad"
    assert _figure(panel) == "0 of 1"
    assert _state(panel, "response") == "failed"
    assert "0 of 1 goals met" in panel.tabs["response"].toolTip()


def test_a_miss_by_a_hair_is_not_shown_as_equal_to_the_limit(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    level = float(panel._preview.values[0, 0])   # about -20.1 dB
    panel._edit_goal(0)
    panel.goal_limit.setDecimals(4)
    panel.goal_limit.setValue(round(level, 1) - 0.1)
    panel._goal_edited()
    panel.edit_goal_button.setChecked(False)
    limit = panel.study["specs"][0]["limit"]
    _run(panel, "preview")
    shown = panel._goal_rows[0].now.text()
    assert shown.endswith("Missed")
    figure = float(shown.split("\u00a0")[0].replace("\u2212", "-"))
    assert figure != limit                       # told apart on screen
    assert "short of the limit" in panel._goal_rows[0].now.toolTip()


def test_with_every_part_fixed_the_circuit_can_still_be_looked_at(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    for row in range(2):
        panel.parts_table.item(row, 0).setCheckState(
            panel.parts_table.item(row, 0).checkState().Unchecked)
    panel._timer.stop()
    launched = []
    panel._launch = lambda *args: launched.append(args)
    panel._start_preview()
    analysis, study, nominal = launched[0]
    assert analysis == "preview" and nominal == [1000.0, 1e-05]
    assert panel._preview_error == ""
    assert panel.next_button.isHidden()          # nothing to vary: no step
    assert ("Varied", "No part") in panel.readout.pairs or (
        panel._preview is None)


def test_simulating_builds_gives_one_figure_and_one_next_step(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    _run(panel, "yield")
    assert panel.view == "yield"
    assert panel.readout.label.text() == "Pass the goal"
    assert _figure(panel).endswith(_THIN + "%")
    assert _labels(panel) == ["95" + _THIN + "% interval", "Builds"]
    assert panel.readout.pairs[1][1].endswith(" of 2,048")
    assert panel.foot.text().startswith("2,048 builds, ")
    assert _state(panel, "yield") == "done"
    assert not panel.next_button.isHidden()
    assert panel.next_button.text() == "Explain variation"
    assert panel.undo_button.isHidden()


def test_explaining_names_the_part_then_the_fix_can_be_tried_and_undone(
        ngspice, panel):
    # The level at 160 Hz is -20.1 dB: a limit of -20 dB is met by the
    # design itself and missed by a good share of its builds.
    panel._add_goal(dict(_CORNER, limit=-20.0))
    _run(panel, "preview")
    _run(panel, "yield")
    earlier = panel._shown["yield"]
    _run(panel, "sensitivity")
    assert panel.readout.label.text() == "Leading parts"
    assert _figure(panel) == "C1"
    assert panel.readout.pairs[0] == ("Goal", "Corner")
    assert _state(panel, "sensitivity") == "done"
    assert panel.next_button.text() == "Try \u00b11" + _THIN + "% on C1"
    assert panel._tighten_plan() == ([1], 0.01)
    # What the button does, minus the thread: tighten, then count again.
    panel._start = lambda analysis: True
    panel._try_tighter()
    assert panel.study["parts"][1]["tolerance"] == 0.01
    assert _state(panel, "sensitivity") == "stale"
    _run(panel, "yield")
    assert "\u2192" in _figure(panel)
    assert ("Tolerance of C1", "\u00b15" + _THIN + "% \u2192 \u00b11" + _THIN
            + "%") in panel.readout.pairs
    assert not panel.undo_button.isHidden()
    assert not panel.toggles["compare"].isHidden()
    assert len(panel._figures["yield"].axes) == 2    # before and after
    panel.toggles["compare"].setChecked(False)
    assert len(panel._figures["yield"].axes) == 1
    # The causes were worked out for the old tolerances: no further fix
    # is proposed from them, only a fresh look.
    assert panel._tighten_plan() is None
    assert panel.next_button.text() == "Recalculate causes"
    panel._undo_trial()
    assert panel.study["parts"][1]["tolerance"] == 0.05
    assert panel._shown["yield"] is earlier
    assert _state(panel, "sensitivity") == "done"
    assert "\u2192" not in _figure(panel)
    assert panel.undo_button.isHidden()
    assert panel.toggles["compare"].isHidden()


def test_no_fix_is_proposed_when_every_build_already_passes(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))           # -20.1 dB against -2 dB
    _run(panel, "preview")
    _run(panel, "yield")
    assert panel._shown["yield"]["rate"].pass_rate == 1.0
    _run(panel, "sensitivity")
    assert _figure(panel) == "C1"            # the cause is still named
    assert panel.next_button.isHidden()      # but there is nothing to fix


def test_a_field_left_as_it_was_keeps_the_trial_and_its_undo(
        ngspice, panel):
    """Clicking into the seed box and out again once threw the
    comparison away, though nothing had changed."""
    panel._add_goal(dict(_CORNER, limit=-20.0))
    _run(panel, "preview")
    _run(panel, "yield")
    _run(panel, "sensitivity")
    panel._start = lambda analysis: True
    panel._try_tighter()
    _run(panel, "yield")
    assert not panel.undo_button.isHidden()
    panel._advanced_edited()                     # focus moved on
    panel._timer.stop()
    assert panel._before is not None
    assert not panel.undo_button.isHidden()
    assert "\u2192" in _figure(panel)
    panel.seed_box.setValue(5)                   # a real change does count
    panel._advanced_edited()
    panel._timer.stop()
    assert panel._before is None


def test_a_trial_shows_both_sets_of_builds_and_marks_what_it_changed(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-20.0))
    _run(panel, "preview")
    _run(panel, "yield")
    panel.toggles["responses"].setChecked(True)  # the envelope was on show
    _run(panel, "sensitivity")
    panel._start = lambda analysis: True
    panel._try_tighter()
    _run(panel, "yield")
    assert not panel.toggles["responses"].isChecked()
    assert not panel.toggles["compare"].isHidden()
    assert len(panel._figures["yield"].axes) == 2
    cell = panel._cells[(1, "tolerance")]
    assert cell.property("changed") == "true"
    assert "\u00b15" in cell.toolTip()           # what it was before
    assert panel._cells[(0, "tolerance")].property("changed") == "false"
    panel._undo_trial()
    assert panel._cells[(1, "tolerance")].property("changed") == "false"


def test_the_builds_are_drawn_against_the_goal_chosen_in_the_list(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-20.0))
    panel._add_goal(dict(_CORNER, name="At 500", low=500.0, limit=-25.0))
    panel._select_goal(-1)                       # none chosen: the first
    _run(panel, "preview")
    _run(panel, "yield")
    figure = panel._figures["yield"]
    assert figure.axes[0].get_xlabel() == "Corner (dB)"
    assert panel.key.text() == "Pass all goals, Miss a goal"
    panel._select_goal(1)
    assert figure.axes[0].get_xlabel() == "At 500 (dB)"
    panel._select_goal(-1)
    assert figure.axes[0].get_xlabel() == "Corner (dB)"


def test_a_goal_every_build_meets_alike_gives_way_in_the_histogram():
    import numpy as np
    from designLab.dock import _goal_with_spread
    values = np.array([[-24.0, 0.0], [-18.0, 0.0], [-21.0, 0.0],
                       [np.nan, 0.0]])
    known = np.array([True, True, True, False])
    assert _goal_with_spread(values, known, 0) == 0   # it varies: kept
    assert _goal_with_spread(values, known, 1) == 0   # one bar: the other
    flat = np.zeros((3, 2))
    assert _goal_with_spread(flat, known[:3], 1) == 1  # nothing varies


def test_a_fix_that_cannot_start_leaves_everything_as_it_was(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "yield")
    _run(panel, "sensitivity")
    panel._start = lambda analysis: False
    panel._try_tighter()
    assert panel.study["parts"][1]["tolerance"] == 0.05
    assert panel._before is None
    assert _state(panel, "sensitivity") == "done"


def test_no_tolerance_finer_than_parts_are_sold_in_is_proposed(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    panel.study["parts"][1]["tolerance"] = 0.01     # the capacitor
    _run(panel, "sensitivity")
    # A resistor can still be bought ten times tighter; a capacitor not.
    assert panel._tighten_plan() == ([0], 0.001)
    panel.study["parts"][0]["tolerance"] = 0.001
    _run(panel, "sensitivity")
    assert panel._tighten_plan() is None
    assert ("Tolerance", "Already the tightest sold") in (
        panel.readout.pairs)


def test_finding_values_lists_designs_and_puts_the_best_one_in_use(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-3.5))
    panel._add_goal(dict(_CORNER, name="Not too low", comparison=">=",
                         limit=-5.0))
    before = dict(panel.design)
    _run(panel, "select")
    data = panel._shown["select"]
    assert panel.view == "select"
    assert _state(panel, "select") == "done"
    assert panel.readout.label.text() in ("Corner", "Not too low")
    assert _labels(panel) == ["Rounded", "Limit", "Margin"]
    assert "search, not a proof" in panel.readout.figure.toolTip()
    assert " tested, " in panel.foot.text()
    assert "possible combinations" in panel.readout.figure.toolTip()
    assert panel.key.text() == "Design %d, Rounded" % (data["in_use"] + 1)
    assert panel.design != before
    assert panel.next_button.text() == "Simulate builds"
    # The list of designs is one click away, not in the way.
    assert not panel.toggles["designs"].isHidden()
    assert panel.designs_table.isHidden()
    panel.toggles["designs"].setChecked(True)
    assert not panel.designs_table.isHidden()
    assert panel.designs_table.rowCount() == len(data["ranked"])
    # The design in use met every goal on the full model.
    assert data["checked"].passed[data["in_use"] + 1]


def test_choosing_another_design_changes_everything_that_shows_it(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-3.5))
    panel._add_goal(dict(_CORNER, name="Not too low", comparison=">=",
                         limit=-5.0))
    _run(panel, "select")
    data = panel._shown["select"]
    if len(data["ranked"]) < 2:
        pytest.skip("the search found a single design")
    _run(panel, "yield")
    other = 1 if data["in_use"] == 0 else 0
    panel.designs_table.selectRow(other)
    panel._timer.stop()
    assert data["in_use"] == other
    values = data["ranked"][other][0].values
    assert [panel.design[name] for name in data["names"]] == list(values)
    assert _state(panel, "yield") == "stale"
    assert panel._preview is None            # the goals are checked again


def test_a_design_picked_from_a_list_made_for_other_goals_stays_stale(
        ngspice, panel):
    """Choosing a row once marked the search as up to date again, though
    it had been made for goals that no longer stand."""
    panel._add_goal(dict(_CORNER, limit=-3.5))
    panel._add_goal(dict(_CORNER, name="Not too low", comparison=">=",
                         limit=-5.0))
    _run(panel, "select")
    data = panel._shown["select"]
    if len(data["ranked"]) < 2:
        pytest.skip("the search found a single design")
    panel._edit_goal(0)
    panel.goal_limit.setValue(-4.4)              # another question now
    panel._goal_edited()
    panel._timer.stop()
    assert _state(panel, "select") == "stale"
    other = 1 if data["in_use"] == 0 else 0
    panel.designs_table.selectRow(other)
    panel._timer.stop()
    assert data["in_use"] == other               # it may still be used
    assert _state(panel, "select") == "stale"    # but it is no answer
    assert panel.readout.label.text().endswith("out of date")


def test_after_a_reset_no_design_is_shown_as_in_use_even_after_a_zoom(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-3.5))
    panel._add_goal(dict(_CORNER, name="Not too low", comparison=">=",
                         limit=-5.0))
    _run(panel, "select")
    assert panel.designs_table.selectionModel().selectedRows()
    panel._reset_design()
    panel._timer.stop()
    assert not panel.designs_table.selectionModel().selectedRows()
    panel._apply_metrics()                       # as a zoom change does
    assert not panel.designs_table.selectionModel().selectedRows()
    assert _state(panel, "select") == "stale"
    # Picking a row again puts the list, made for these inputs, in use.
    panel.designs_table.selectRow(0)
    panel._timer.stop()
    assert _state(panel, "select") == "done"


def test_removing_the_last_goal_leaves_only_the_circuit(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    _run(panel, "yield")
    assert panel.view == "yield"
    panel._select_goal(0)
    panel._remove_goal()
    panel._timer.stop()
    assert panel.view == "response"              # not a disabled step
    assert _figure(panel) == "None yet"
    for key in ("select", "yield", "sensitivity"):
        assert not panel.tabs[key].isEnabled()
        assert _state(panel, key) == "none"
    assert panel.next_button.text() == "Add goal"


def test_a_step_that_has_not_run_says_what_it_will_do(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    panel._choose("yield")
    figure = panel._figures["yield"]
    assert not figure.axes                       # no chart of another step
    assert "thousand" in figure.texts[0].get_text()
    assert all(toggle.isHidden() for toggle in panel.toggles.values())


def test_editing_after_a_result_marks_it_instead_of_erasing_it(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "yield")
    figure = _figure(panel)
    panel._cell_picked(1, "tolerance", 0.20)
    panel._timer.stop()
    assert _figure(panel) == figure
    assert panel.readout.label.text() == "Pass the goal, out of date"
    assert panel.readout.label.property("tone") == "stale"
    assert _state(panel, "yield") == "stale"
    assert panel.tabs["yield"].toolTip().startswith("Out of date")
    assert panel.next_button.text() == "Simulate again"


def test_cancel_leaves_earlier_results_alone(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "yield")
    figure = _figure(panel)
    panel._cancel.set()
    _run(panel, "sensitivity")
    assert _figure(panel) == figure
    assert "sensitivity" not in panel._shown
    assert "Cancelled" in panel.status.text()


def test_a_run_asked_for_during_the_quick_check_waits_its_turn(panel):
    panel._add_goal(dict(_CORNER))
    panel._job, panel._running = object(), "preview"
    try:
        assert panel._start("yield")
        assert panel._queued == "yield"
    finally:
        panel._job, panel._running, panel._queued = None, "", ""


def test_while_an_analysis_runs_there_is_progress_and_a_way_out(panel):
    panel._add_goal(dict(_CORNER))
    panel._job, panel._running = object(), "yield"
    try:
        panel._progress = "Simulating builds"
        panel._progressed("progress", "512/1024")
        assert panel.next_button.isHidden()
        assert not panel.cancel_button.isHidden()
        assert "build 512 of 1,024" in panel.progress_label.text()
        panel._cancel_run()
        assert panel._cancel.is_set()
        assert panel.progress_label.text().startswith("Cancelling")
    finally:
        panel._job, panel._running = None, ""
        panel._cancel.clear()


def test_a_window_too_narrow_for_both_keeps_the_chart(qapp, panel):
    from PyQt6 import QtWidgets
    host = QtWidgets.QWidget()               # as inside a dock: the host
    panel.setParent(host)                    # decides the size
    host.resize(1400, 900)
    panel.resize(1400, 900)
    host.show()
    qapp.processEvents()
    assert panel.side.isVisible()
    panel.resize(700, 600)
    qapp.processEvents()
    assert not panel.side.isVisible()            # the chart keeps the room
    assert panel.setup_toggle.isChecked()        # the choice is remembered
    assert "too narrow" in panel.setup_toggle.toolTip()
    assert not panel.next_button.isHidden()
    assert panel.next_button.width() >= panel.next_button.sizeHint().width()
    panel.resize(1400, 900)
    qapp.processEvents()
    assert panel.side.isVisible()
    panel.setParent(None)                    # the fixture closes it


def test_setup_can_be_hidden_to_give_the_chart_the_room(panel):
    panel.resize(1400, 900)
    panel.show()
    assert panel.side.isVisible()
    panel.setup_toggle.setChecked(False)
    assert not panel.side.isVisible()
    panel.setup_toggle.setChecked(True)
    assert panel.side.isVisible()


def test_dock_area_opens_one_design_lab_per_project(qapp, project):
    from configuration.Appconfig import Appconfig
    from frontEnd.DockArea import DockArea
    Appconfig().set_current_project(project, "filter")
    area = DockArea()
    try:
        area.designLabEditor(project)
        dock = area._live_tool_dock("design_lab", project)
        assert dock is not None
        assert dock.windowTitle().startswith("DesignLab-filter-")
        dock._tool_widget._timer.stop()
        count = area._count
        area.designLabEditor(project)
        assert area._count == count                 # reused, not rebuilt
        assert dock in Appconfig.dock_dict.get(project, [])
        area._destroy_dock(dock)
        qapp.processEvents()
        assert area._live_tool_dock("design_lab", project) is None
    finally:
        Appconfig.dock_dict.pop(project, None)
        Appconfig().set_current_project(None)
        area.deleteLater()
        qapp.processEvents()


# -- what the chart shows can be switched ---------------------------------
def test_chart_options_belong_to_the_view_that_can_use_them(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, kind="band_max_db", high=900.0))
    _run(panel, "preview")
    shown = {name for name, toggle in panel.toggles.items()
             if not toggle.isHidden()}
    assert shown == {"limits", "markers"}        # no narrow goal: no detail
    _run(panel, "yield")
    shown = {name for name, toggle in panel.toggles.items()
             if not toggle.isHidden()}
    assert shown == {"responses"}
    panel.toggles["responses"].setChecked(True)  # the envelope instead
    assert not panel.toggles["limits"].isHidden()
    assert "Median" in panel.key.text()
    assert "90" in panel.key.text()      # both bands are keyed
    _run(panel, "sensitivity")
    assert all(toggle.isHidden() for toggle in panel.toggles.values())
    assert "Part alone" in panel.key.text()
    assert "interactions" in panel.key.text()


def test_a_narrow_goal_gets_a_detail_beside_the_sweep_not_inside_it(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, kind="band_max_db", low=150.0,
                         high=170.0))
    _run(panel, "preview")
    figure = panel._figures["response"]
    assert not panel.toggles["detail"].isHidden()
    main, detail = figure.axes
    # Side by side, sharing the level axis: nothing is drawn over the
    # response itself.
    assert detail.get_position().x0 >= main.get_position().x1
    assert detail.get_ylim() == main.get_ylim()
    low, high = detail.get_xlim()
    assert low < 150.0 and high > 170.0 and high - low < 200.0
    panel.toggles["detail"].setChecked(False)
    assert len(figure.axes) == 1
    panel.toggles["detail"].setChecked(True)
    assert len(figure.axes) == 2


def _drawn_lines(panel):
    """The lines of the response chart, without the pointer's readout."""
    axes = panel._figures["response"].axes[0]
    return [line for line in axes.lines if not line.get_animated()]


def test_limits_and_values_can_be_switched_off_and_on(ngspice, panel):
    panel._add_goal(dict(_CORNER, kind="band_max_db", high=900.0))
    _run(panel, "preview")
    assert len(_drawn_lines(panel)) == 2              # response and limit
    assert panel._figures["response"].axes[0].collections   # its shade
    assert not panel.toggles["markers"].isChecked()   # off until asked
    panel.toggles["limits"].setChecked(False)
    assert len(_drawn_lines(panel)) == 1              # the response only
    assert not panel._figures["response"].axes[0].collections
    panel.toggles["markers"].setChecked(True)
    assert len(_drawn_lines(panel)) == 2              # and its worst point


def test_pointing_at_a_chart_reads_values_without_drawing_it_again(
        qapp, ngspice, panel):
    from matplotlib.backend_bases import MouseEvent
    panel.resize(1200, 800)
    panel.show()
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    for _ in range(20):
        qapp.processEvents()
    panel._resized.stop()
    canvas = panel._canvases["response"]
    canvas.draw()
    hover = panel._hovers["response"]
    paintings = _count_paintings(panel)
    axes = panel._figures["response"].axes[0]
    x, y = axes.transData.transform((500.0, -20.0))
    MouseEvent("motion_notify_event", canvas, x, y)._process()
    assert hover._shown
    text = hover._artists[axes]["box"].get_text()
    assert text.startswith("500 Hz") and "dB" in text
    MouseEvent("figure_leave_event", canvas, x, y)._process()
    assert not hover._shown
    assert paintings == []                    # blitted, never redrawn


# -- answers must never outlive the question they answered ---------------
def test_the_project_name_decides_which_netlist_is_opened(
        qapp, tmp_path, rc_path):
    from designLab.dock import DesignLabPanel
    folder = tmp_path / "reuse"
    folder.mkdir()
    text = open(rc_path).read()
    (folder / "reuse.cir.out").write_text(text)
    (folder / "active.cir.out").write_text(text.replace("1k", "2k"))
    widget = DesignLabPanel(str(folder), stem="active")
    widget._timer.stop()
    try:
        assert widget.cell_text(0, 2) == "2 k\u03a9"
        assert widget.study["netlist"] == "active.cir.out"
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def test_a_result_for_inputs_that_changed_meanwhile_is_dropped(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    study = panel._collect()
    panel.study = study
    nominal = [panel.design[part["name"]]
               for part in study_io.varied(study)]
    outcome = panel._work(lambda kind, text: None, "yield", study,
                          nominal, False)
    panel._running = "yield"
    panel._job_revision = panel._revision
    panel._cell_picked(1, "tolerance", 0.20)    # while it was running
    panel._finished(outcome)
    panel._timer.stop()
    assert "yield" not in panel._shown
    assert "dropped" in panel.status.text()


def test_editing_a_goal_takes_the_old_verdict_down_at_once(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    assert panel._goal_rows[0].now.text() != ""
    panel._edit_goal(0)
    panel.goal_limit.setValue(-35.0)
    panel._goal_edited()
    panel._timer.stop()
    assert panel._goal_rows[0].now.text() == ""
    assert _state(panel, "response") == "none"
    assert _figure(panel) == "\u2026"


def test_a_fix_is_only_compared_with_a_matching_baseline(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "yield")
    panel._edit_goal(0)
    panel.goal_limit.setValue(-40.0)             # another question now
    panel._goal_edited()
    _run(panel, "sensitivity")
    # The builds were counted for the old goal: count again first.
    assert panel.next_button.text() == "Simulate again"
    panel._start = lambda analysis: True
    panel._try_tighter()
    _run(panel, "yield")
    assert "\u2192" not in _figure(panel)             # nothing to compare with
    assert panel.toggles["compare"].isHidden()
    assert not panel.undo_button.isHidden()      # but it can be undone
    panel._undo_trial()
    assert panel.study["parts"][1]["tolerance"] == 0.05


def test_when_nothing_passes_a_row_is_looked_at_not_put_in_use(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-400.0))
    before = dict(panel.design)
    _run(panel, "select")
    data = panel._shown["select"]
    if len(data["ranked"]) < 2:
        pytest.skip("the search kept a single design")
    panel.toggles["designs"].setChecked(True)
    panel.designs_table.selectRow(1)
    panel._timer.stop()
    assert panel.design == before                # as the readout says
    assert data["in_use"] == 1                   # but it is the one drawn
    assert panel.key.text() == "Design 2, Rounded"
    assert _labels(panel)[0] == "Design 2"
    assert _state(panel, "select") == "failed"


def test_when_nothing_passes_the_design_in_use_is_left_alone(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-400.0))
    before = dict(panel.design)
    _run(panel, "select")
    data = panel._shown["select"]
    assert data["passes"] is False
    assert panel.design == before
    assert _figure(panel) == "None found"
    assert _labels(panel) == ["Closest", "Limit"]
    assert "unchanged" in panel.readout.figure.toolTip()
    assert "Closest" in panel.key.text()
    assert _state(panel, "select") == "failed"
    # "Closest" means closest: the lowest level found, not a tie.
    found = data["found"]
    lowest = min(candidate.measured[0] for candidate in found.candidates)
    assert found.best.measured[0] == lowest


def test_plain_rounding_is_listed_when_it_meets_the_goals(ngspice, panel):
    panel._add_goal(dict(_CORNER))               # the schematic meets it
    _run(panel, "select")
    data = panel._shown["select"]
    rounded = data["found"].rounded.indices
    assert rounded in [candidate.indices
                       for candidate, _ in data["ranked"]]


def test_reset_and_new_tolerances_put_the_search_out_of_date(
        ngspice, panel):
    panel._add_goal(dict(_CORNER, limit=-3.5))
    panel._add_goal(dict(_CORNER, name="Not too low", comparison=">=",
                         limit=-5.0))
    _run(panel, "select")
    assert not panel.reset_button.isHidden()     # the design has moved
    panel._cell_picked(1, "tolerance", 0.10)
    panel._timer.stop()
    assert _state(panel, "select") == "stale"
    _run(panel, "select")
    panel._reset_design()
    panel._timer.stop()
    assert _state(panel, "select") == "stale"
    assert panel.cell_text(0, 2) == "1 k\u03a9"
    assert panel.reset_button.isHidden()         # nothing left to reset


def test_save_is_on_exactly_when_the_screen_differs_from_the_file(
        ngspice, panel, project):
    assert not panel.save_button.isEnabled()     # untouched: nothing to do
    panel._add_goal(dict(_CORNER))
    _run(panel, "yield")
    _run(panel, "sensitivity")
    panel._save()
    assert not panel.save_button.isEnabled()
    panel._start = lambda analysis: True
    panel._try_tighter()
    assert not panel.save_button.isEnabled()     # a trial still running
    _run(panel, "yield")
    assert panel.save_button.isEnabled()
    panel._save()                                # the trial is kept...
    assert study_io.load_study(project)["parts"][1]["tolerance"] == 0.01
    panel._undo_trial()                          # ...then undone on screen
    assert panel.study["parts"][1]["tolerance"] == 0.05
    assert panel.save_button.isEnabled()         # the file says otherwise


def test_a_netlist_converted_again_is_read_again_before_anything_runs(
        ngspice, panel, project):
    import os
    panel._add_goal(dict(_CORNER))
    _run(panel, "yield")
    path = os.path.join(project, "filter.cir.out")
    text = open(path).read().replace("1k", "5k")
    with open(path, "w") as handle:
        handle.write(text)
    assert not panel._start("yield")             # reloads instead
    panel._timer.stop()
    assert panel.cell_text(0, 2) == "5 k\u03a9"
    assert panel.design["r1"] == 5000.0
    assert "yield" not in panel._shown
    assert "read again" in panel.status.text()
    assert len(panel._goal_rows) == 1            # the goals are kept


def test_a_circuit_that_cannot_be_measured_says_so(
        qapp, ngspice, project):
    """A node that sits at zero volts as the reference: every level
    would be a division by zero."""
    import os
    from designLab.dock import DesignLabPanel
    path = os.path.join(project, "filter.cir.out")
    text = open(path).read().replace("c1 ", "r2 ref gnd 1k\nc1 ", 1)
    with open(path, "w") as handle:
        handle.write(text)
    widget = DesignLabPanel(project)
    widget._timer.stop()
    try:
        widget._add_goal(dict(_CORNER))
        widget.reference_box.addItem("ref")
        widget.reference_box.setCurrentText("ref")
        _run(widget, "preview")
        assert _figure(widget) == "Could not be measured"
        assert "reference node is zero" in widget.banner.text()
        assert not widget.banner.isHidden()
        assert _state(widget, "response") == "failed"
        # Once it can be measured again the explanation goes.
        widget.reference_box.setCurrentText("in")
        _run(widget, "preview")
        assert widget.banner.isHidden()
    finally:
        widget.close()
        widget.deleteLater()
        qapp.processEvents()


def test_a_destroyed_panel_tells_its_analysis_to_stop(qapp, project):
    from PyQt6 import QtCore
    from designLab.dock import DesignLabPanel
    widget = DesignLabPanel(project)
    widget._timer.stop()
    cancel = widget._cancel
    assert not cancel.is_set()
    widget.deleteLater()
    qapp.sendPostedEvents(None, QtCore.QEvent.Type.DeferredDelete)
    qapp.processEvents()
    assert cancel.is_set()


def test_sizes_set_from_python_follow_a_zoom_change(panel, monkeypatch):
    from frontEnd import theme_utils
    rows = panel.parts_table.verticalHeader().defaultSectionSize()
    steps = panel.steps_frame.height()
    ticks = panel.parts_table.columnWidth(0)
    monkeypatch.setattr(theme_utils, "zoom_px",
                        lambda px, zoom_level=None: int(round(px * 2)))
    panel._apply_metrics()
    assert panel.parts_table.verticalHeader().defaultSectionSize() == (
        2 * rows)
    assert panel.steps_frame.height() == 2 * steps
    assert panel.parts_table.columnWidth(0) == 2 * ticks


def test_button_heights_come_from_the_style_and_survive_a_restyle(
        qapp, panel):
    """A height set from Python was lost whenever the style was applied
    again, and the buttons shrank to the height of their text."""
    from designLab import dock
    panel.resize(1400, 900)
    panel.show()
    for _ in range(10):
        qapp.processEvents()
    height = panel.next_button.height()
    assert height >= 24
    dock._set(panel.save_button, "attention", "true")   # a restyle
    dock._set(panel.next_button, "probe", "1")
    for _ in range(10):
        qapp.processEvents()
    assert panel.next_button.height() == height
    assert panel.setup_toggle.height() == height


# -- the panel must not work when there is nothing to do -----------------
def _count_paintings(panel):
    """Count every painting of every chart from now on."""
    seen = []
    for canvas in panel._canvases.values():
        canvas.mpl_connect("draw_event", lambda event: seen.append(event))
    return seen


def test_an_idle_panel_neither_restyles_nor_redraws(qapp, ngspice, panel):
    """Setting a style sheet sends the widget a palette change; answering
    that with another style sheet once made the panel restyle and redraw
    itself several times a second, for ever."""
    import time
    panel.show()
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    _run(panel, "yield")
    for _ in range(20):                      # let everything settle
        qapp.processEvents()
    panel._resized.stop()
    styled = panel._styled
    sheets = []
    real = panel.setStyleSheet
    panel.setStyleSheet = lambda text: (sheets.append(text), real(text))
    paintings = _count_paintings(panel)
    stop = time.monotonic() + 0.5
    while time.monotonic() < stop:
        qapp.processEvents()
    panel._timer.stop()
    assert sheets == []
    assert paintings == []
    assert panel._styled is styled
    panel._restyle()                         # asked again, nothing changed
    assert sheets == []


def test_going_back_to_a_tab_shows_its_chart_without_drawing_it_again(
        qapp, ngspice, panel):
    panel.resize(1500, 950)
    panel.show()
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    _run(panel, "yield")
    _run(panel, "sensitivity")
    for key in ("response", "yield", "sensitivity"):
        panel._choose(key)                   # each shown, sized and
        for _ in range(20):                  # painted once
            qapp.processEvents()
        panel.canvas.draw()
        panel._resized.stop()
    # The frame around the chart is the same on every tab, so the chart
    # keeps its size and nothing has to be laid out again.
    sizes = {panel._canvases[key].size().height()
             for key in ("response", "yield", "sensitivity")}
    assert len(sizes) == 1
    axes = {key: list(panel._figures[key].axes)
            for key in ("response", "yield", "sensitivity")}
    paintings = _count_paintings(panel)
    for key in ("yield", "response", "sensitivity", "yield"):
        panel._choose(key)
        assert panel.charts.currentWidget() is panel._canvases[key]
        assert panel.canvas is panel._canvases[key]
        for _ in range(20):                  # as between two clicks
            qapp.processEvents()
    panel._timer.stop()
    panel._resized.stop()
    assert paintings == []
    for key, before in axes.items():         # the very same drawings
        assert list(panel._figures[key].axes) == before


def test_a_chart_is_drawn_again_when_what_it_shows_changes(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    _run(panel, "yield")
    before = list(panel._figures["yield"].axes)
    panel._cell_picked(1, "tolerance", 0.20)  # the result goes out of date
    panel._timer.stop()
    assert list(panel._figures["yield"].axes) != before
    marked = list(panel._figures["yield"].axes)
    _run(panel, "yield")                      # and a new one arrives
    assert list(panel._figures["yield"].axes) != marked


# -- nothing is dropped silently ----------------------------------------
def test_a_goal_that_is_not_usable_stops_the_run_and_the_save(
        ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    panel.edit_goal_button.setChecked(True)
    panel.goal_low.setText("abc")
    assert not panel._start("yield")
    assert panel._job is None
    assert "must be numbers" in panel.banner.text()
    panel._save()
    assert "must be numbers" in panel.banner.text()
    assert study_io.load_study(panel.project_dir) is None
    panel.goal_low.setText("160")
    panel._save()
    assert study_io.load_study(panel.project_dir) is not None


def test_an_edit_after_a_trial_leaves_no_mark_of_it(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    panel._before = {"tolerances": [0.10, 0.10], "shown": {},
                     "stale": set(), "names": ["R1"], "was": [0.10],
                     "now": 0.01}
    panel._refresh_parts()
    cell = panel._cells[(0, "tolerance")]
    assert cell.property("changed") == "true"
    panel._inputs_changed()
    assert panel._before is None
    assert panel._cells[(0, "tolerance")].property("changed") == "false"


def test_thorough_puts_earlier_results_out_of_date(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    _run(panel, "yield")
    panel.thorough.setChecked(True)
    assert _state(panel, "yield") == "stale"
    assert panel.next_button.text() == "Simulate again"


def test_with_nothing_to_vary_the_steps_say_so(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    for row in panel.study["parts"]:
        row["vary"] = False
    panel._inputs_changed()
    panel._choose("yield")
    words = " ".join(text.get_text() for text in panel.figure.texts)
    assert "Tick at least one part" in " ".join(words.split())
    assert panel.next_button.isHidden()


def test_a_circuit_that_cannot_be_checked_offers_no_run(panel):
    panel._add_goal(dict(_CORNER))
    panel._preview_error = "The circuit has no AC source."
    panel._choose("yield")
    assert panel.next_button.isHidden()
    words = " ".join(text.get_text() for text in panel.figure.texts)
    assert "no AC source" in " ".join(words.split())


def test_a_result_does_not_pull_the_user_off_another_tab(ngspice, panel):
    panel._add_goal(dict(_CORNER))
    _run(panel, "preview")
    study = panel._collect()
    nominal = [panel.design[part["name"]]
               for part in study_io.varied(study)]
    panel._running, panel._job_revision = "yield", panel._revision
    outcome = panel._work(lambda *_: None, "yield", study, nominal, False)
    panel._choose("response")
    panel._finished(outcome)
    assert panel.view == "response"
    assert "Builds: the result is ready" in panel.status.text()


def test_a_goal_that_rules_nothing_out_keeps_the_design(ngspice, panel):
    """Any filter meets a loose goal: that is no reason to move every
    part to the edge of the range searched."""
    panel._add_goal({"name": "Loose", "kind": "band_max_db", "low": 10.0,
                     "high": 1010.0, "comparison": "<=", "limit": 1.0})
    before = dict(panel.design)
    _run(panel, "select")
    for name, value in before.items():
        assert 0.7 < panel.design[name] / value < 1.5
    assert "rule nothing out" in panel.foot.text()
