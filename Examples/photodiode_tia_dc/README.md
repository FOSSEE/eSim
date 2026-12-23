# Photodiode Transimpedance Amplifier (DC example)

This example shows the DC transfer of a BPW34-type photodiode and an OPA380 transimpedance amplifier with a 1 Mohm feedback resistor. The folder contains both subcircuits, their symbols and an editable schematic.

## How to run

1. Keep the folder name `photodiode_tia_dc`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local models.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b photodiode_tia_dc.cir.out` in this folder. Keep the `.spiceinit` file with the project.

**Expected result:** for optical power from 0 to 2.5 uW, the output stays between 0.5 V and 4.5 V and the transimpedance is within 1% of 1 Mohm.

## Notes

- The OPA380 model is a nominal behavioral approximation at 25 C written from the [OPA380 datasheet](https://www.ti.com/product/OPA380); it is not a manufacturer model.
- The photodiode is an engineering equivalent. Its dark current (2 nA) and shunt resistance (1 Tohm) are assumed values.
- On the optical control input, 1 V represents 1 W.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
