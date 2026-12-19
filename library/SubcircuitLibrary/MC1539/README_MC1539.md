# MC1539 Operational Amplifier

MC1539 is a general-purpose, uncompensated operational amplifier originally made by Motorola. The user connects an external resistor and capacitor between the two compensation pins to set the speed and stability.

## Usage/Examples

- Inverting and non-inverting amplifiers
- Voltage followers
- Filters and integrators

## Documentation

To know the details of MC1539 please go through the documentation: [MC1539 Datasheet]https://www.alldatasheet.com/datasheet-pdf/pdf/130009/MOTOROLA/MC1539.html

## Comments/Notes

This is an analog IC and needs external compensation (tested with 2200 pF and 10 kohm between the compensation pins). It was tested at +/-15 V as a follower and as inverting amplifiers of gain 10 and 100, with correct gain and a stable response. Open-loop gain, offset voltage, offset current, PSRR and positive output swing are within the datasheet limits, and the gain-10 bandwidth is about 250 kHz.

Known deviations from the datasheet: input bias current (1.86 uA, max 0.5 uA), positive-input CMRR (about 23 dB, min 80 dB) and negative output swing (about -5.75 V into 1 kohm, min -10 V). Supply current is about half the datasheet value, and the common-mode range is reduced. These come from the model, not the circuit topology: the two bias current sources (I1/I2, set to 300 uA) are ideal stand-ins for the real chip's bias network, and generic Q2N2222 / Q2N2907A transistor models replace the real matched devices.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026