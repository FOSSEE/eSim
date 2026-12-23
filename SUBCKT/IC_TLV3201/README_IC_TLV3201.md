# IC_TLV3201 40 ns Push-Pull Comparator

TLV3201 is a fast, low-power comparator with a push-pull output. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- Fast threshold detection
- Zero-crossing detectors
- Clock and pulse shaping

### Example circuit

5 V supply, 2.5 V reference, 2.48 to 2.52 V input pulse, 15 pF load, 25 C.

**Expected result:** output delays of about 47 ns on the rising edge and 45 ns on the falling edge.

### How to run

1. Keep the folder name `IC_TLV3201`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_TLV3201.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of TLV3201 please go through the documentation: [TLV3201 Datasheet](https://www.ti.com/product/TLV3201)

## Comments/Notes

The model is a nominal behavioral approximation at 25 C written from the 2.7 V and 5 V datasheet tables; it is not a manufacturer model. It includes the typical delay, hysteresis, output drive and supply current. Noise and temperature variation are not modelled.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
