# IC_INA240A1 Bidirectional Current-Sense Amplifier

INA240A1 is a current-sense amplifier with a fixed gain of 20 V/V and a wide common-mode range. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- Motor phase current sensing
- Low-side and high-side current measurement

### Example circuit

5 V supply, 12 V common-mode voltage, both reference pins at 0 V, 10 kohm load, 0 to 5 mV differential input sweep.

**Expected result:** the output rises with a slope of 20 V/V, reaching about 99 mV at 5 mV input.

### How to run

1. Keep the folder name `IC_INA240A1`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_INA240A1.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of INA240A1 please go through the documentation: [INA240 Datasheet](https://www.ti.com/product/INA240)

## Comments/Notes

The model is a nominal behavioral approximation at 25 C written from the typical datasheet values; it is not a manufacturer model. With both reference pins at 0 V, the typical reference rejection of the datasheet lowers the output by about 1 mV. Temperature drift is not modelled. The symbol pin numbers are SPICE ports, not package pins.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
