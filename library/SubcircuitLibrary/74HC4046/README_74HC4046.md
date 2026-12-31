\# 74HC4046 Phase-Locked Loop with VCO



74HC4046 contains a linear voltage-controlled oscillator (VCO), three phase comparators (PC1, PC2, PC3) and a demodulator output buffer. The three comparators share one signal input (SIG\_IN) and one comparator input (COMP\_IN). The VCO frequency is set by the voltage at VCO\_IN and by the external components R1, R2 and C1. A HIGH on the inhibit input (INH) disables the VCO.



The VCO output is not connected to the comparators inside the IC. To form a loop, connect VCO\_OUT to COMP\_IN and add a low-pass loop filter between a phase comparator output and VCO\_IN.



\## Usage/Examples



\- FM and FSK modulation and demodulation

\- Frequency synthesis and multiplication

\- Tone decoding and frequency discrimination

\- Data synchronization

\- Voltage-to-frequency conversion

\- Motor speed control



\## Documentation



\[74HC4046A Datasheet](https://assets.nexperia.com/documents/data-sheet/74HC\_HCT4046A.pdf)



\## Comments/Notes



This is a 17-pin eSim subcircuit (74HC4046\_PLL). Pins 1 to 16 follow the SO16 pinout of the datasheet. Pin 17 is VEE, which is added because the LM741 op-amps used in the VCO and the demodulator stage need a negative supply. It is built from the VCO and phase comparator logic diagrams given in the datasheet.



Test circuit used for verification: VCC = 5 V, VEE = -5 V, R1 = 10 kOhm (pin 11 to ground), R2 = 100 kOhm (pin 12 to ground), C1 = 1 nF (between pins 6 and 7), VCO\_OUT joined to COMP\_IN, and PC1\_OUT through a 10 kOhm / 10 nF low-pass filter to VCO\_IN. With a 22.2 kHz reference (0 to 5 V pulse, 50 % duty cycle) on SIG\_IN, the loop locks and VCO\_IN settles at about 2.16 V.



INH stops only the oscillator in this model, and the op-amps stay powered.



\## Contributor



Name: Aarthi S

Email: aarthiganesh525@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026

