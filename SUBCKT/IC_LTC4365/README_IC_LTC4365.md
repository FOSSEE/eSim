# IC_LTC4365 Overvoltage, Undervoltage and Reverse Supply Protection Controller

LTC4365 controls external N-channel MOSFETs to disconnect a load when the input supply is outside a set window. This folder contains a behavioral subcircuit, its symbol, a generic back-to-back MOSFET pair and an editable example.

## Usage/Examples

- Supply protection for 12 V systems
- Overvoltage and undervoltage lockout
- Reverse supply protection studies

### Example circuit

12 V input with a 24 V pulse at 50 ms. The resistor dividers set the limits to about 5 V and 18 V. Load: 12 ohm and 22 uF.

**Expected result:** the output turns on after about 37 ms, disconnects during the 24 V pulse and returns after the input recovers.

### How to run

1. Keep the folder name `IC_LTC4365`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_LTC4365.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of LTC4365 please go through the documentation: [LTC4365 Datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/ltc4365.pdf)

## Comments/Notes

The model is a nominal behavioral approximation at 25 C written from the datasheet; it is not a manufacturer model. The input clamps are approximate, and combined fault and shutdown cases have not been checked. The MOSFET pair is generic.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
