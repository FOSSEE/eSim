# IC_6N136 High-Speed Optocoupler

6N136 is a 1 MBd optocoupler with an infrared LED, a photodiode and a transistor output. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- Isolated digital signals
- Isolated gate-drive inputs
- Ground-loop isolation

### Example circuit

Pulsed LED drive, 5 V output supply, 1.9 kohm pull-up and 15 pF load. The base pin is left open.

**Expected result:** an inverted output, with delays at 1.5 V of about 0.2 us (falling) and 0.6 us (rising).

### How to run

1. Keep the folder name `IC_6N136`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_6N136.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of 6N136 please go through the documentation: [6N136 Datasheet (Vishay)](https://www.vishay.com/docs/83604/6n136.pdf)

## Comments/Notes

The model is a nominal behavioral approximation written from the Vishay datasheet; it is not a manufacturer model. LED temperature behavior, the base connection and common-mode transient immunity are not calibrated.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
