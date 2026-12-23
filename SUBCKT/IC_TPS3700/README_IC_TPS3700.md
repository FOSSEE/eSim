# IC_TPS3700 Window Voltage Detector

TPS3700 is a wide-supply window comparator with a 400 mV internal reference and two open-drain outputs. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- Overvoltage and undervoltage monitoring
- Battery and supply supervision
- Window comparator circuits

### Example circuit

5 V supply, 380 to 420 mV pulses on both inputs offset by 100 us, 10 kohm pull-up on each output.

**Expected result:** OUTA and OUTB switch between about 20 mV and 5 V as their inputs cross the internal threshold.

### How to run

1. Keep the folder name `IC_TPS3700`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_TPS3700.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of TPS3700 please go through the documentation: [TPS3700 Datasheet](https://www.ti.com/product/TPS3700)

## Comments/Notes

The model is a nominal behavioral approximation at 25 C written from the datasheet; it is not a manufacturer model. Delay is fitted for 5%, 10% and 15% overdrive and is clipped outside that range. Temperature and process variation are not modelled.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
