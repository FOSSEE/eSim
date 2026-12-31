# CA3079 Zero-Voltage Switch

CA3079 is a monolithic zero-voltage switch that triggers a thyristor (triac) at the zero crossings of the AC line. It runs directly from the AC line through a series dropping resistor and needs no external DC supply.

## Pins
1. Do not use
2. DC supply
3. High-current negative trigger
4. Trigger output
5. AC input
6. Do not use
7. Common
8. Common
9. Sense amplifier reference
10. R driver V+
11. R driver (common)
12. Do not use
13. Sense amplifier input
14. Do not use

## Usage/Examples

- Heater and temperature control
- Lamp control
- Valve and relay control
- On/off motor switching
- Photosensitive control

## Documentation

To know the details of CA3079 please go through the documentation: [CA3079 Datasheet]https://www.alldatasheet.com/datasheet-pdf/pdf/66313/INTERSIL/CA3079.html

## Comments/Notes

This is an analog IC. It needs a series dropping resistor on the AC input (10 kohm in the test circuit) and a 100 uF capacitor on pin 2. Pin 13 is compared with an internal reference of about 0.49 x V2. In the test circuit (R1 = 5 kohm from pin 2 to pin 13), R2 = 5 kohm gives continuous gate pulses at every zero crossing, and R2 = 3 kohm gives no pulses after start-up. The gate pulses are only about 100 us wide, so use a transient step of 10 us or less. The zener-type diodes are a simulation stand-in, so the supply settles at about 5.4 V instead of the datasheet's 6.5 V. The CA3059-only features (inhibit, fail-safe protection, DC mode and external trigger) are not included.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026