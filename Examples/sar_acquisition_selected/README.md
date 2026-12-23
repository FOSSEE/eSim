# SAR ADC Input Acquisition

This example shows how an OPAx320-Q1 buffer charges the input capacitor of a SAR ADC during a 500 ns track time. It models the ADC input only, not a complete ADC.

**The TI OPAx320-Q1 model is not included.** Download it separately before using this example.

## How to run

1. Download the PSpice model archive SBOMBW3 from the [OPA320-Q1 product page](https://www.ti.com/product/OPA320-Q1).
2. Run the setup script in this folder:

       python prepare_project.py --model D:/models/SBOMBW3.zip --destination "D:/eSim workspace/sar_acquisition_selected"

3. Open the new project folder in eSim 2.6, convert KiCad to Ngspice and simulate.

Do not add the downloaded model or the prepared project to this repository. If you move the prepared project, run the setup script again with a new destination.

**Target:** the held voltage is within 0.5 LSB of the input for 12 bits and a 3 V range.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
