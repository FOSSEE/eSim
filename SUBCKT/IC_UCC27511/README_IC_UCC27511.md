# IC_UCC27511 Single-Channel Low-Side Gate Driver

UCC27511 is a low-side gate driver with 4 A source and 8 A sink peak current and split outputs. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- MOSFET, IGBT and GaN gate drive
- Switch-mode power supplies
- Studying separate turn-on and turn-off resistors

### Example circuit

12 V supply, 5 V input pulses, 10 ohm turn-on path, direct turn-off path and 1.8 nF gate load.

**Expected result:** a 0 to 12 V gate signal with a slower rise through 10 ohm (about 53 ns) and a fast fall (about 7 ns).

### How to run

1. Keep the folder name `IC_UCC27511`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_UCC27511.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of UCC27511 please go through the documentation: [UCC27511 Datasheet](https://www.ti.com/product/UCC27511)

## Comments/Notes

The model is a nominal behavioral approximation at 25 C written from the datasheet; it is not a manufacturer model. The output diode curve is assumed. Temperature and process variation are not modelled.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
