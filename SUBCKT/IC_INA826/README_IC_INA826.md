# IC_INA826 Precision Instrumentation Amplifier

INA826 is a low-power instrumentation amplifier whose gain is set by one resistor. This folder contains an editable DC example, its symbol and a setup script.

**The manufacturer's model is not included.** Download it separately before using this example.

## Usage/Examples

- Bridge and sensor amplifiers
- Precision differential measurement

### Example circuit

+/-15 V supplies, gain set to 10 with a 5488.9 ohm resistor, 10 kohm load, -1 mV to +1 mV differential input sweep.

**Expected result:** a straight DC transfer curve with a slope of about 10 V/V.

### How to run

1. Download the TI PSpice (SBOMC48) model from the [manufacturer's product page](https://www.ti.com/product/INA826). The setup script uses `ina826.lib` and checks that it is the supported version.
2. Run the setup script in this folder. It creates a new project folder and does not change this one:

       python prepare_project.py --model D:/models/SBOMC48.zip --destination "D:/eSim workspace/IC_INA826"

3. Open the new project folder in eSim 2.6, convert KiCad to Ngspice and simulate.

Do not add the downloaded model or the prepared project to this repository.

## Documentation

To know the details of INA826 please go through the documentation: [INA826 Datasheet](https://www.ti.com/product/INA826)

## Comments/Notes

The TI model is used unchanged. This example checks the DC transfer only. The `Spice_Node_Sequence` field on the INA826 symbol matches the package pins to the pin order of the TI model, so keep it when copying the symbol.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
