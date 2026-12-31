# IC_TMUX1101 Precision Analog Switch

TMUX1101 is a 5 V single-channel (SPST) analog switch that is closed when its select input is high. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- Analog signal gating
- Sample-and-hold inputs
- Low-leakage measurement circuits

### Example circuit

3.3 V supply, 1.65 V + 1 V sine input at 250 kHz, 500 kHz select signal, 1 kohm and 20 pF load.

**Expected result:** the output follows the input while SEL is high and falls close to 0 V while SEL is low.

### How to run

1. Keep the folder name `IC_TMUX1101`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_TMUX1101.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of TMUX1101 please go through the documentation: [TMUX1101 Datasheet](https://www.ti.com/product/TMUX1101)

## Comments/Notes

The model is a nominal behavioral approximation of typical datasheet curves (on-resistance, leakage, charge injection and delay); it is not a manufacturer model. Behavior below the minimum supply voltage is not covered.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
