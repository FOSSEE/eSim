# MC1506L 6-Bit Digital-to-Analog Converter

MC1506L is a Motorola 6-bit digital-to-analog converter. Six digital inputs (A1 is the most significant bit) set the analog output, which is scaled by an external reference.

## Pins
1. NC (not connected)
2. GND
3. VEE
4. Output
5. A1 (MSB)
6. A2
7. A3
8. A4
9. A5
10. A6 (LSB)
11. VCC
12. VREF+
13. VREF-
14. Compensation

## Usage/Examples

- Digital-to-analog conversion
- Waveform generation
- Digitally controlled gain or attenuation

## Documentation

To know the details of MC1506L please go through the documentation: [MC1506L Datasheet]https://ftp.mirrorservice.org/sites/www.bitsavers.org/components/motorola/_dataBooks/1973_Motorola_Linear_Integrated_Circuits_Data_Book_3ed.pdf

## Comments/Notes

This is a mixed analog and digital IC. It was tested with +15 V and -5 V supplies, a 5 V logic level on A1 to A6 stepping through all 64 codes in 64 us, a reference network on pins 12 and 13, a 20 pF compensation capacitor on pin 14 and a 50 ohm load on the output. The output moves through 64 steps across a range of about 100 mV, with short glitches at the code transitions because the six input bits do not change at exactly the same instant.

## Contributor

Name: Siddhesh Kulkarni

Email: siddheshkulkarni210@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026