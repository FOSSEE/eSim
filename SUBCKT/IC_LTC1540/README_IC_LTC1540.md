# IC_LTC1540 Nanopower Comparator with Reference

LTC1540 is a very low power comparator with a built-in 1.182 V reference and adjustable hysteresis. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- Battery voltage monitoring
- Threshold detectors with hysteresis
- Low-power oscillators

### Example circuit

5 V supply, 1.082 to 1.282 V input pulse, 51 kohm and 2.4 Mohm hysteresis network, 100 pF and 10 kohm load.

**Expected result:** a 1.182 V reference, and an output that switches between 0 V and about 5 V roughly 50 us after each input edge.

### How to run

1. Keep the folder name `IC_LTC1540`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_LTC1540.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of LTC1540 please go through the documentation: [LTC1540 Datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/1540fb.pdf)

## Comments/Notes

The model is a nominal behavioral approximation at 25 C written from the datasheet; it is not a manufacturer model. V- and GND are tied together in this example. Noise and temperature variation are not modelled.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
