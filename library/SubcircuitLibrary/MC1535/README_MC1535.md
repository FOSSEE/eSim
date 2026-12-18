# MC1535 Dual High-Gain Operational Amplifier

MC1535 is a Motorola dual high-gain operational amplifier in a 14-pin package, the military-temperature version of the MC1435. It is externally compensated.

## Pins
1. Output A
2. Output lag A
3. Input lag A1
4. Input lag A2
5. Non-inverting input A
6. Inverting input A
7. VEE
8. Inverting input B
9. Non-inverting input B
10. Input lag B2
11. Input lag B1
12. Output lag B
13. Output B
14. VCC

## Usage/Examples

- Active filters
- Summing amplifiers
- Integrators

## Documentation

To know the details of MC1535 please go through the documentation: [MC1535 Datasheet]https://octopart.com/datasheet/motorola/MC1535G

## Comments/Notes

This is an analog IC and needs external compensation. For unity gain, use 4.7 ohm in series with 0.1 uF from pin 2 (output lag A) to VCC. Tested with VCC = +6 V and VEE = -6 V: open-loop gain is about 75.9 dB (datasheet typical: 7,000), slew rate about 0.014 V/us (datasheet: 0.013 V/us), and output swing is about +3.0 V / -3.7 V into 10 kohm. Unity-gain crossover is higher than the datasheet's because the model uses discrete 2N2222 and 2N2907A transistors.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026