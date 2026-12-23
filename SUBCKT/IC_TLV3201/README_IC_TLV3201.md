# IC_TLV3201 40 ns Push-Pull Comparator

TLV3201 is a fast, low-power comparator with a push-pull output. This folder contains an editable transient example, its symbol and a setup script.

**The manufacturer's model is not included.** Download it separately before using this example.

## Usage/Examples

- Fast threshold detection
- Zero-crossing detectors
- Clock and pulse shaping

### Example circuit

5 V supply, 2.5 V reference, 2.48 to 2.52 V input pulse, 15 pF load, 25 C.

**Expected result:** output delays between 30 and 50 ns on both edges.

### How to run

1. Download the TI PSpice (SBOMBT6) model from the [manufacturer's product page](https://www.ti.com/product/TLV3201). The setup script uses `tlv3201.lib` and checks that it is the supported version.
2. Run the setup script in this folder. It creates a new project folder and does not change this one:

       python prepare_project.py --model D:/models/SBOMBT6.zip --destination "D:/eSim workspace/IC_TLV3201"

3. Open the new project folder in eSim 2.6, convert KiCad to Ngspice and simulate.

Do not add the downloaded model or the prepared project to this repository.

## Documentation

To know the details of TLV3201 please go through the documentation: [TLV3201 Datasheet](https://www.ti.com/product/TLV3201)

## Comments/Notes

The TI model is used unchanged. This example covers 5 V operation with a light load. Other supplies, heavier output loads and short recovery pulses are not covered.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
