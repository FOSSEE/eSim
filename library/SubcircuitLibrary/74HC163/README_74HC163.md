\# 74HC163 Presettable Synchronous 4-bit Binary Counter; Synchronous Reset



74HC163 is a presettable synchronous 4-bit binary counter with a synchronous reset. All four flip-flops are clocked together on the rising edge of the clock (CP). A LOW on the master reset input (MR) clears the outputs Q0 to Q3 on the next clock edge, and a LOW on the parallel enable input (PE) loads the data inputs D0 to D3 on the next clock edge. Both count enable inputs (CEP and CET) must be HIGH to count. The terminal count output (TC) goes HIGH at count 15 (1111) when CET is HIGH, which allows cascading.



The IC counts from 0 to 15 and wraps around to 0. It works with 5 V logic levels.



\## Usage/Examples



\- Binary counting (0 to 15)

\- Modulo-N counters

\- Frequency division (divide by 2, 4, 8 and 16)

\- Programmable counters using parallel load

\- Cascaded counters (8-bit, 12-bit and 16-bit) using TC, CEP and CET



\## Documentation



\[74HC163 Datasheet](https://www.alldatasheet.com/datasheet-pdf/download/15547/PHILIPS/74HC163.html)



\## Comments/Notes



This is a 16-pin eSim subcircuit with the DIP16 pinout. It is built from the gate-level logic diagram given in the datasheet (Fig. 7). VCC (pin 16) must be connected to 5 V and GND (pin 8) must be connected to ground. MR and PE are active LOW. The unused Set and Reset pins of the internal flip-flops are tied to ground inside the subcircuit.



\## Contributor



Name: Aarthi S

Email: aarthiganesh525@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026

