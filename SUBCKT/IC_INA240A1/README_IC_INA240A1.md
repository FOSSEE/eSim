# IC_INA240A1 Bidirectional Current-Sense Amplifier

INA240A1 is a current-sense amplifier with a fixed gain of 20 V/V and a wide common-mode range. This folder contains an editable DC example, its symbol and a setup script.

**The manufacturer's model is not included.** Download it separately before using this example.

## Usage/Examples

- Motor phase current sensing
- Low-side and high-side current measurement

### Example circuit

5 V supply, 12 V common-mode voltage, both reference pins at 0 V, 10 kohm load, 0 to 5 mV differential input sweep.

**Expected result:** the output rises with a slope of 20 V/V, reaching about 100 mV at 5 mV input.

### How to run

1. Download the TI PSpice (SBOMBE4) model from the [manufacturer's product page](https://www.ti.com/product/INA240). The setup script uses `ina240a1.lib` and checks that it is the supported version.
2. Run the setup script in this folder. It creates a new project folder and does not change this one:

       python prepare_project.py --model D:/models/SBOMBE4.zip --destination "D:/eSim workspace/IC_INA240A1"

3. Open the new project folder in eSim 2.6, convert KiCad to Ngspice and simulate.

Do not add the downloaded model or the prepared project to this repository.

## Documentation

To know the details of INA240A1 please go through the documentation: [INA240 Datasheet](https://www.ti.com/product/INA240)

## Comments/Notes

The setup script makes one correction to the TI model on your computer: it moves the internal lower-rail anchor from 0.1 V above ground to ground. The changed model is for local simulation only. The symbol pin numbers are SPICE ports, not package pins.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
