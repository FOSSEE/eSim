# MC3370P Zero-Voltage Switch

MC3370P is a Motorola zero-voltage switch that triggers a thyristor (triac) at the zero crossings of the AC line. It runs directly from the AC line through a series dropping resistor and needs no external DC supply.

## Pins
1. VEE
2. Output
3. V_AC
4. GND
5. Collector
6. Reference
7. Input 1
8. Input 2

## Usage/Examples

- Heater and temperature control
- Lamp drivers
- Valve and relay control
- Flashers

## Documentation

To know the details of MC3370P please go through the documentation: [MC3370P Datasheet]https://www.alldatasheet.com/datasheet-pdf/pdf/161434/MOTOROLA/MC3370P.html

## Comments/Notes

This is an analog IC. It needs a series dropping resistor on V_AC (5 kohm in the test circuit) and a 100 uF capacitor across VEE and GND. The reference (pin 6) is a divider of two 10 kohm resistors, and pins 7 and 8 are tied together on the sensor divider. In the test circuit, R3 = 12 kohm (sensor below the reference) gives a negative gate pulse of about 70 us at every zero crossing, and R3 = 10 kohm (sensor at the reference) gives no pulses after start-up. The pulses are narrow, so use a small transient step. The datasheet's 7 V zener is replaced by the 1N750 (4.7 V) model, so the supply and pulse current differ a little from the datasheet. The switching behaviour is not affected.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026