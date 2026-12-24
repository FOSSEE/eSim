# Design Lab

Design Lab answers one question about a circuit you have drawn and
simulated in eSim: **will it still work when it is built from real parts?**

A schematic uses exact values. Real parts come only in standard values,
and each one is off by up to its tolerance. Design Lab

1. searches the standard values for a combination that meets your goals,
2. simulates a thousand or more builds, each with every part somewhere
   within its tolerance, and counts the ones that meet the goals,
3. shows which part's tolerance causes the variation, and lets you try a
   tighter one with one click.

It works on the AC (frequency response) analysis of a project, and it
uses SciPy for the search and the statistics.

## Open it

1. Open a project and convert its schematic to Ngspice as usual, so the
   project folder holds a `.cir.out` netlist with an AC source.
2. Press **Design Lab** in the left rail (or `Ctrl+L`, or Tools → Design
   Lab).

If you convert the schematic again while the panel is open, the panel
reads the new netlist the next time it runs anything, and drops the
results it had worked out for the old one.

To try it, open `Examples/Twin_T_Notch`: a 50 Hz notch filter that takes
mains hum off a heartbeat signal. Its goals and tolerances are already
saved with the example.

## The panel

The panel is one large chart with a row of steps above it and the goals
and parts beside it.

**The four steps** are the path through it. A small mark beside each
name shows its state: a ring (not run), a disc (up to date), a ring with
a dot (out of date), a red disc (goals missed).

| Step | What it shows |
|---|---|
| Circuit | The response with exact values, checked against the goals. It is drawn as soon as the project opens, before any goal exists. |
| Standard values | The response with each part rounded to its nearest standard value (dashed), and the combination the search found instead (solid). **Compare designs** lists the other designs found; click one to put it in use. |
| Builds | How the simulated builds spread around a goal's limit, and the share that meets every goal. The goal is the one selected in the list, or the first. Dark bars are builds that meet every goal, light ones builds that miss one; a note counts the builds that meet this goal and miss another. **Responses** shows where the builds' responses fall instead. |
| Causes | Each part's effect on the build-to-build variation in the first goal. |

A step that has not run yet says what it will do, or why it cannot run
yet and what to change.

If rounding the parts you drew to their nearest standard values already
passes as often as the best design found, that is the design put in use:
a design further from your schematic has to earn its place. When the
goals are so loose that every combination meets them, the footnote says
that they rule nothing out.

**The readout** under the steps gives the result of the step as a
figure with a short label, and two or three further values beside it.
Exact figures and a line of explanation appear when you point at it. The
one filled button is the next step. After **Causes** it offers to tighten
the leading parts and count the builds again; the readout then shows the
pass rate before and after, the chart shows both sets of builds on one
axis, and **Undo** puts everything back.

**Report** saves the results beside the study, in `design_lab/`, and
opens them: `report.html` is one page with the goals, the parts, every
result and its chart, and can be mailed or printed as it is; `parts.csv`
lists the parts for a spreadsheet or an order. A result that is out of
date is named in the report and left out of it.

**The chart.** A goal is drawn as a line over its own band, with a
narrow strip of shade on the side the response must keep out of and the
limit written at its end. A goal that covers only a sliver of the sweep
gets a second chart beside the first, enlarged around its band. Where
the response dips out of the bottom of the chart, a small arrow says how
low it goes. The buttons above the chart switch **Limits**, **Detail**
and **Values** (the point closest to each limit) on and off, and the key
beside them names what is drawn. Point at any chart to read the values
under the pointer.

**Goals** say what the circuit must do: a name, a limit and where it
applies, for example *≤ −20 dB, 49.5–50.5 Hz*. Beside each is the figure
the circuit reaches with exact part values; a goal that is not met says
*Missed*. **Add goal** adds one, starting from a limit the circuit as
drawn just meets; select a goal and press **Edit** (or double-click it)
to change it. Selecting a goal also emphasises it on the chart.

**Parts** lists the resistors, capacitors and inductors of the netlist.
For each one you choose

- whether it varies (the tick),
- the series it is bought from (E6, E12, E24 or E96),
- its tolerance.

Click a series or a tolerance to change it. With several rows selected,
a choice made in one of them applies to all of them. A part that is not
ticked keeps the value in the schematic. **Reset values** puts every
part back to the schematic's value.

When you change a goal, a part or a setting, earlier results stay on
screen, marked *out of date*, until you run them again.

**Save** stores goals, tolerances, the seed and the design in use in
`design_lab/study.json` inside the project folder. Results are not
stored: they are worked out again, and with the same seed they come out
the same.

**Setup** hides the goals and parts to give the chart the full width
(a window too narrow for both keeps the chart), and the panel follows
eSim's zoom setting: for a projector, zoom in, hide Setup and press
**Fullscreen**.

### Analysis settings

| Setting | Meaning |
|---|---|
| Node measured, Relative to | The response is the voltage at the first node divided by the voltage at the second. |
| From, to, points | The frequencies simulated (linear spacing). A goal can only refer to frequencies in this list. A new study takes them from a linear AC analysis in the netlist; for a decade or octave analysis it starts at 1 Hz to 1 kHz, 101 points, for you to change. |
| Seed | The same seed gives the same result. |
| Thorough | A longer search and twice the builds. Not saved with the study. |

The range of values the search may use for each part (a hundredth to a
hundred times the schematic's value, by default) is not in the panel
yet: it is `low` and `high` for each part in `study.json`.

## From the command line

The saved study runs without the window:

```
cd src
python -m designLab ../Examples/Twin_T_Notch
python -m designLab ../Examples/Twin_T_Notch --find --require 0.9
python -m designLab ../Examples/Twin_T_Notch --json
```

| Option | Effect |
|---|---|
| `--find` | Search standard values first and examine the design found. |
| `--require 0.9` | Fail unless this share of builds passes (a number from 0 to 1). |
| `--thorough` | A longer search and twice the builds. |
| `--seed N` | Use this seed instead of the saved one. |
| `--no-causes` | Skip the ranking of causes. |
| `--json` | Print the results as data. |

The exit status is 0 when every goal is met with exact values and the
required share of builds passes, 1 when not, and 2 when the study could
not be run. A goal missed with exact values fails the run whatever share
of builds passes. That makes a project something a script or a test run
can check.

## From Python

Everything the panel does is a function call. The core of it is that a
netlist becomes a function of its part values:

```python
# run from eSim's src folder, or put it on sys.path
import numpy as np
from designLab import Circuit, Sweep

notch = Circuit.from_netlist('../Examples/Twin_T_Notch/Twin_T_Notch.cir.out',
                             vary=['r1', 'r2', 'c1', 'c2'],
                             outputs=['out'], reference='in')
values = notch.nominal * np.array([[1.00, 1.00, 1.00, 1.00],
                                   [1.01, 0.99, 1.05, 0.95]])
response = notch.evaluate(values, Sweep(49.5, 50.5, 3))
print(response.magnitude_db())       # one row per set of values
```

`evaluate` simulates all the rows in one call: it writes many copies of
the circuit into one netlist, and uses a few Ngspice runs side by side
when there are many rows. A complete, runnable example is
`Examples/Twin_T_Notch/as_a_function.py`. The
analyses are `select_components`, `rank_by_pass_rate`, `yield_analysis`
and `sensitivity`, all importable from `designLab`.

## What the figures mean

**Pass rate and its interval.** The builds are drawn with a scrambled
Sobol sequence (`scipy.stats.qmc`), in 16 independent sets. The pass rate
is the mean over the sets, and the 95 % interval comes from how much the
sets differ. When every build passes, or none does, the sets do not
differ at all, and the interval is the exact binomial one instead. Each
part is drawn uniformly between its limits, which is harsher than most
real batches.

**Estimated pass rate in the design list.** The search ranks the designs
it found on 256 builds each, using random draws of its own. Treat it as
a ranking. The figure to quote is the one from **Builds**.

**Effect on the variation.** These are Sobol indices
(`scipy.stats.sobol_indices`). The pale bar is the total-order index:
the part of the variation the part is involved in, alone or together
with others, so the bars can add up to more than 100 %. The dark bar
inside it is the first-order index: what the part causes alone. The thin
line is the 95 % interval of the total; the order of parts whose
intervals overlap is not settled. The figures follow from the tolerances
you entered: a part with a wider tolerance weighs more. If the builds do
not differ in the first goal at all, there is nothing to rank and the
step says so.

**The search.** Standard values are searched with
`scipy.optimize.differential_evolution` on the catalogue positions,
followed by single and double steps from the best designs. It is a
search, not a proof: a better combination may exist.

## What it does not do

- Only AC analysis. Transient and DC analyses are not supported yet.
- Only resistors, capacitors and inductors with a plain value vary.
  Transistor and model parameters do not.
- Netlists with digital or mixed-signal (XSPICE) parts are refused, with
  the reason shown.
- Parts vary independently. Matched or tracking parts are not modelled.
- The catalogue knows standard values, not what a shop has in stock.

## A faster stand-in model

Simulating thousands of builds of a circuit with transistor-level
op-amps takes seconds; searching tens of thousands of designs would take
minutes. A study may name a second, simpler netlist of the same circuit
(`"fast_netlist"` in `study.json`, for example with ideal amplifiers).
The search and the ranking of causes then use it. Every design the search
proposes is simulated again on the full netlist before it is shown, and
**Builds** always uses the full netlist.

## Requirements

SciPy 1.11 or newer. The Windows installer includes it; on Linux it
comes from the distribution (Ubuntu 24.04 has 1.11) or from
`pip install "scipy>=1.11"`. With an older SciPy the panel says so when
it opens. Design Lab uses the Ngspice that eSim already installs.
