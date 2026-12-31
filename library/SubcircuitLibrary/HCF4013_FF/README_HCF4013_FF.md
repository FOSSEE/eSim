\# HCF4013 Dual D-Type Flip-Flop



HCF4013 contains two identical, independent D-type flip-flops. Each flip-flop has its own data (D), clock (CLOCK), set (SET) and reset (RESET) inputs, and two complementary outputs (Q and QBAR). The logic level at D is transferred to Q on the rising edge of the clock. SET and RESET are asynchronous, active-HIGH inputs that override the clock. If both are HIGH at the same time, both outputs go HIGH.



The IC is simulated with 5 V logic levels on all inputs and outputs.



\## Usage/Examples



\- Shift registers

\- Counters and frequency dividers (toggle mode, QBAR connected to D)

\- Data storage and clock synchronization



\## Documentation



\[HCF4013 Datasheet](https://www.st.com/resource/en/datasheet/hcf4013.pdf)



\## Comments/Notes



This is a 12-pin eSim subcircuit with the PDIP14/SO14 pin numbers of the datasheet. VDD (pin 14) and VSS (pin 7) are not included, because the eSim digital models need no supply pins. Pin numbers: Q1 = 1, QBAR1 = 2, CLK1 = 3, RESET1 = 4, D1 = 5, SET1 = 6, SET2 = 8, D2 = 9, RESET2 = 10, CLK2 = 11, QBAR2 = 12, Q2 = 13.



It is a functional gate-level model. Each flip-flop is built from 2-input NAND gates and inverters (a 6-NAND edge-triggered D flip-flop, with each 3-input NAND made from two 2-input NAND gates and one inverter), and the same circuit is used twice. The datasheet's own circuit uses transmission gates, which eSim's digital library does not have. Delays are fixed gate delays, so datasheet timing values such as clock-to-output delay and maximum clock frequency are not modelled.



\## Contributor



Name: Aarthi S

Email: aarthiganesh525@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026

