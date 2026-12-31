# MC1776C Programmable Micropower Operational Amplifier

MC1776C is a programmable micropower operational amplifier. An external current (ISET) into the program pin sets its supply current, gain-bandwidth product and slew rate together.

## Pins
1. Offset null
2. Inverting input
3. Non-inverting input
4. VEE
5. Offset null
6. Output
7. VCC
8. ISET (program pin)

## Usage/Examples

- Battery-powered equipment
- Sensor amplifiers
- Low-power filters and oscillators

## Documentation

To know the details of MC1776C please go through the documentation: [MC1776C Datasheet]https://www.alldatasheet.com/datasheet-pdf/pdf/12009/ONSEMI/MC1776C.html

## Comments/Notes

This is an analog IC. Connect a resistor from pin 8 to ground to set ISET (1 Mohm gives about 14.4 uA at +/-15 V). The internal compensation capacitor is 300 pF in this model, instead of the real device's 30 pF, because the generic transistor models made the circuit oscillate at 30 pF. As a result, rise time (1.61 us) and slew rate (about 0.03 V/us) are slower than the datasheet's typical values (0.35 us and 0.8 V/us). Other results at +/-15 V and ISET = 15 uA: input offset 1.22 mV, output swing +11.7 V / -13.5 V into 5 kohm, open-loop gain about 449,000, overshoot 12.1%. Supply current is below typical but within the maximum, and input bias current is higher than the datasheet maximum.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026