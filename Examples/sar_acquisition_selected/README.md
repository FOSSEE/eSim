# SAR ADC Input Acquisition

This example shows how an OPA320 buffer charges the input capacitor of a SAR ADC during a 500 ns track time. It models the ADC input only, not a complete ADC. The folder contains both subcircuits, their symbols and an editable schematic.

## How to run

1. Keep the folder name `sar_acquisition_selected`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local models.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b sar_acquisition_selected.cir.out` in this folder. Keep the `.spiceinit` file with the project.

**Expected result:** the held voltage is within 0.5 LSB of the input for 12 bits and a 3 V range.

## Notes

- The OPA320 model is a nominal behavioral approximation at 25 C written from the [OPA320 datasheet](https://www.ti.com/product/OPA320); it is not a manufacturer model.
- The ADC input uses ideal switches, so charge injection and clock feedthrough are not included.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
