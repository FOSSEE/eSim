# IC_INA826 Precision Instrumentation Amplifier

INA826 is a low-power instrumentation amplifier whose gain is set by one resistor. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- Bridge and sensor amplifiers
- Precision differential measurement

### Example circuit

+/-15 V supplies, gain set to 10 with a 5488.9 ohm resistor, 10 kohm load, -1 mV to +1 mV differential input sweep.

**Expected result:** a straight DC transfer curve with a slope of about 10 V/V.

### How to run

1. Keep the folder name `IC_INA826`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_INA826.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of INA826 please go through the documentation: [INA826 Datasheet](https://www.ti.com/product/INA826)

## Comments/Notes

The model is a nominal behavioral approximation at 25 C written from the typical datasheet values; it is not a manufacturer model. The offset voltages are set to zero and can be changed with `VOSI` and `VOSO` in the subcircuit. Temperature drift is not modelled. The `Spice_Node_Sequence` field on the INA826 symbol matches the package pins to the port order of the model, so keep it when copying the symbol.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
