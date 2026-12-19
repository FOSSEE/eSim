# uA727 Temperature-Controlled Differential Preamplifier

uA727 is a monolithic differential preamplifier with a fixed gain and an on-chip heater with a temperature-control loop, designed as a low-drift input stage for DC amplifiers (thermocouples, strain gauges, transducers).

## Pins
1. VA+ (amplifier supply)
2. IN2
3. IN1
4. Frequency compensation 2
5. V-
6. Temperature adjust
7. VH+ (heater supply)
8. OUT2
9. OUT1
10. Frequency compensation 1

## Usage/Examples

- Thermocouple and strain-gauge amplifiers
- Transducer input stages
- A/D converter front ends

## Documentation

To know the details of uA727 please go through the documentation: [uA727 Datasheet]https://www.alldatasheet.com/datasheet-pdf/pdf/116808/FAIRCHILD/UA727.html

## Comments/Notes

This is an analog IC. The temperature set point is chosen with a resistor R_ADJ at the temperature adjust pin (330 kohm in the test circuit). Tested with +/-15 V supplies: differential gain is about 155 (43.8 dB), against 60 to 250 in the datasheet, and the outputs sit at a common-mode level of about -3.6 V (datasheet: -5 V typical). Input bias current is higher than the datasheet's typical value because of the generic transistor models. The heater and temperature-control section is included in the circuit, but it is not verified, because the simulator cannot model heat flowing from the heater to the sensor, so the heater current stays at about 0.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026