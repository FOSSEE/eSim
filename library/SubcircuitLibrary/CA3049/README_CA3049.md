# CA3049 Dual Differential Amplifier

CA3049 contains two separate differential amplifiers built from matched NPN transistors on one chip, designed for low-power operation at high frequencies (up to about 500 MHz).

## Usage/Examples

- RF and IF amplifiers
- Mixers
- Wide-band gain stages in communication circuits

## Documentation

To know the details of CA3049 please go through the documentation: [CA3049 Datasheet]https://datasheet4u.com/datasheets/Harris-Semiconductor/CA3049/607877

## Comments/Notes

This is an analog IC built from NPN transistors, so the circuit around it decides what it does. One amplifier was tested on the datasheet test circuit (1 kohm collector resistors, 500 ohm tail resistor, +/-6 V supplies). The model gives a single-ended DC gain of -20.3 (26.2 dB) and a gain of about 23.5 dB at 10 MHz (datasheet: 22 dB typical, 18 dB minimum), with input offset close to zero. The model uses a general-purpose NPN transistor with a lower VBE (about 0.65 V) than the datasheet's typical 0.774 V, so tail current is about 8.5% higher than the 2 mA test condition. High-frequency response differs from the datasheet because of the transistor model.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026