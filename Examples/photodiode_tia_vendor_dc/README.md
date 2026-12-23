# Photodiode Transimpedance Amplifier (DC example)

This example shows the DC transfer of a BPW34-type photodiode and an OPA380 transimpedance amplifier with a 1 Mohm feedback resistor.

**The TI OPA380 model is not included.** Download it separately before using this example.

## How to run

1. Download the PSpice model archive SBOC035B from the [OPA380 product page](https://www.ti.com/product/OPA380).
2. Run the setup script in this folder:

       python prepare_project.py --model D:/models/SBOC035B.zip --destination "D:/eSim workspace/photodiode_tia_vendor_dc"

3. Open the new project folder in eSim 2.6, convert KiCad to Ngspice and simulate.

Do not add the downloaded model or the prepared project to this repository.

**Expected result:** for optical power from 0 to 2.5 uW, the output stays between 0.5 V and 4.5 V and the transimpedance is within 1% of 1 Mohm.

## Notes

- The photodiode is an engineering equivalent. Its dark current (2 nA) and shunt resistance (1 Tohm) are assumed values.
- On the optical control input, 1 V represents 1 W.
- The TI model is used unchanged. Amplifier noise is outside the scope of this example.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
