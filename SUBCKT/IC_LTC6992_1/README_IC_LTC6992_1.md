# IC_LTC6992_1 Voltage-Controlled PWM Generator

LTC6992-1 is a silicon oscillator whose output duty cycle is set by an analog voltage. This folder contains a behavioral subcircuit, its symbol and an editable example.

## Usage/Examples

- PWM generation from a control voltage
- LED dimming and heater control
- Class-D and motor-control studies

### Example circuit

3.3 V supply, RSET = 200 kohm, DIV = 0 V, MOD = 0.5 V, 5 kohm and 5 pF output load, 2.1 ms transient.

**Expected result:** a 250 kHz output at about 50% duty cycle. The output starts after the nominal 2 ms start-up time.

### How to run

1. Keep the folder name `IC_LTC6992_1`. Run `python setup.py` in this folder once after copying or moving it, so that eSim finds the local model.
2. Open the folder as a project in eSim 2.6, check the schematic, convert KiCad to Ngspice and simulate.
3. To run the saved netlist directly, use `ngspice -b IC_LTC6992_1.cir.out` in this folder. Keep the `.spiceinit` file with the project.

## Documentation

To know the details of LTC6992-1 please go through the documentation: [LTC6992-1 Datasheet](https://www.analog.com/media/en/technical-documentation/data-sheets/LTC6992-1-6992-2-6992-3-6992-4.pdf)

## Comments/Notes

The model is a nominal behavioral approximation written from the datasheet; it is not a manufacturer model. Temperature drift, jitter, output short-circuit behavior and part-to-part variation are not modelled.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
