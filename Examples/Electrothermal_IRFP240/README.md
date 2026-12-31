# IRFP240 Electrothermal Buck Converter

Two buck converter examples that link the electrical and thermal behavior of an IRFP240 MOSFET. Temperature nodes use 1 V per degree C.

- `cold`: starts at 25 C and runs for 4 ms.
- `hot`: starts with a preheated protection sensor and runs for 60 ms to show thermal shutdown and restart.

**Use ngspice 47 for these examples.** The version supplied with eSim 2.6 (45.2) ignores the `VP` parameter of the freewheel device model.

## How to run

1. Install ngspice 47 separately. Start eSim with `ESIM_NGSPICE` set to its executable and `SPICE_LIB_DIR` set to its ngspice share directory.
2. Run `python prepare_examples.py <new output folder>` in this folder. It copies both projects and writes their converter settings. Run it again if you move them.
3. Open a project folder in eSim, convert KiCad to Ngspice and simulate.

Useful nodes: `out` (output voltage), `tj` (junction temperature), `sense` (protection sensor) and `enable` (controller state).

During conversion, eSim reads `esim_thermal_controls.json` from the project and checks that the transient settings match it.

## Notes

The model parameters are fitted to published datasheet curves. Switching recovery, hot spots, avalanche, process variation and hardware accuracy are not covered. See [NOTICES.md](NOTICES.md) for sources.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
