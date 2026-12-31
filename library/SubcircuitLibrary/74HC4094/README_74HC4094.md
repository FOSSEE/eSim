\# 74HC4094 8-Stage Shift-and-Store Bus Register



74HC4094 is an 8-bit serial-in, serial or parallel-out shift register with a storage register and 3-state outputs. Data is shifted in through the serial input (D) on the LOW-to-HIGH transition of the clock (CP). When the strobe input (STR) is HIGH, the shift register content is transferred to the storage register. The stored data appears at the parallel outputs (QP0 to QP7) when the output enable input (OE) is HIGH. A LOW on OE puts the outputs in the high-impedance state without changing the registers.



Two serial outputs are provided for cascading. QS1 changes on the rising edge of CP and QS2 changes on the falling edge of CP.



The IC operates from a 2 V to 6 V supply (74HC4094) using CMOS logic levels.



\## Usage/Examples



\- Serial-to-parallel data conversion

\- Remote control holding register

\- I/O port expansion

\- Cascaded shift registers using QS1 and QS2



\## Documentation



\[74HC4094 Datasheet](https://assets.nexperia.com/documents/data-sheet/74HC\_HCT4094.pdf)



\## Comments/Notes



This is a 16-pin eSim subcircuit with the SO16 pinout. It is built from the logic diagram given in the datasheet, using D flip-flops, D latches and 3-state buffers. The QS2 output uses a latch that is enabled by the inverted clock. VCC and GND are provided as pins, but the internal digital models do not use them. Only the logic function was verified in simulation (shift, store, QS2 timing and OE high-Z). Timing and electrical specifications were not verified.



\## Contributor



Name: Aarthi S

Email: aarthiganesh525@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026

