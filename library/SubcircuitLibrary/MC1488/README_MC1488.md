# MC1488 Quad RS-232 Line Driver

MC1488 is a quad line driver that converts logic levels into the voltages used by the RS-232 serial standard. Each of the four drivers is an inverting driver.

## Pins
1. VEE
2. Input A
3. Output A
4. Input B1
5. Input B2
6. Output B
7. GND
8. Output C
9. Input C2
10. Input C1
11. Output D
12. Input D2
13. Input D1
14. VCC

## Usage/Examples

- RS-232 serial ports
- Modems and terminals
- Used together with the MC1489 line receiver

## Documentation

To know the details of MC1488 please go through the documentation: [MC1488 Datasheet]https://www.alldatasheet.com/datasheet-pdf/view/12001/ONSEMI/MC1488.html

## Comments/Notes

This is an analog IC that runs from a dual supply (tested with +9 V and -9 V; up to +/-15 V). With a 3 kohm load at +/-9 V, the model gives an output high of +7.2 V and an output low of -7.2 V (datasheet typical: +/-7.0 V), and the short-circuit current is about 7.3 to 7.5 mA (datasheet typical: 10 mA). Supply currents and propagation delay are within the datasheet limits.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026