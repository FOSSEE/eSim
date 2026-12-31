# IC_AD8232 Single-Lead Heart Rate Monitor Front End

AD8232 is an analog front end for ECG and other biopotential signals. This folder contains an editable 20-pin example, its symbol, an added control layer and a setup script.

**The manufacturer's model is not included.** Download it separately before using this example.

## Usage/Examples

- ECG front-end study
- Biopotential amplifier circuits
- Lead-off and fast-restore behavior

### Example circuit

3 V supply, 1.5 V reference, 1 mV peak differential input at 10 Hz, 0.5 s transient.

**Expected result:** an amplified 10 Hz waveform centered near the 1.5 V reference.

### How to run

1. Download the AD8232 SPICE macro model from the [manufacturer's product page](https://www.analog.com/en/products/ad8232.html). The setup script uses `AD8232.cir` and checks that it is the supported version.
2. Run the setup script in this folder. It creates a new project folder and does not change this one:

       python prepare_project.py --model D:/models/AD8232.cir --destination "D:/eSim workspace/IC_AD8232"

3. Open the new project folder in eSim 2.6, convert KiCad to Ngspice and simulate.

This example was run with ngspice 45.2, the version supplied with eSim 2.6, and with ngspice 47.

Do not add the downloaded model or the prepared project to this repository.

## Documentation

To know the details of AD8232 please go through the documentation: [AD8232 Datasheet and product page](https://www.analog.com/en/products/ad8232.html)

## Comments/Notes

The setup script builds the simulation model on your computer from the Analog Devices file and the control layer in this folder. The control layer adds lead-off detection, shutdown and fast restore. It also changes the internal limiter so that it works in ngspice. The result is an engineering approximation and is not an Analog Devices release. See the [Analog Devices SPICE model terms](https://www.analog.com/en/license/spice-models.html) before using or sharing the model.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
