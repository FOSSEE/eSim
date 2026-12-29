\# 74HC192 Presettable Synchronous BCD Decade Up/Down Counter



74HC192 is a presettable synchronous BCD decade up/down counter with separate count-up (CPU) and count-down (CPD) clock inputs. The outputs (Q0 to Q3) change on the LOW-to-HIGH transition of either clock. Counting is 0 to 9 and wraps around in both directions. It has an asynchronous master reset (MR, active HIGH) and an asynchronous parallel load (PL, active LOW). Active-LOW terminal count outputs (TCU for carry, TCD for borrow) allow several stages to be cascaded without external logic.



To count up, pulse CPU while CPD is held HIGH. To count down, pulse CPD while CPU is held HIGH. Only one clock should be pulsed at a time.



The IC works with 5 V logic levels on all inputs and outputs.



\## Usage/Examples



\- Up/down event counting

\- Multistage decade counters (cascading TCU/TCD to the next stage)

\- Presettable counters and timers

\- Frequency division (divide-by-10)



\## Documentation



\[74HC192 Datasheet](https://www.alldatasheet.com/datasheet-pdf/download/15558/PHILIPS/74HC192.html)



\## Comments/Notes



This is a 16-pin eSim subcircuit with the DIP16 pinout. It is built from the logic diagram (Fig. 6) given in the datasheet, using four toggle flip-flops with the set/reset and steering gates. The load and reset inputs act asynchronously, and MR overrides PL and both clocks. In the eSim symbol the active-LOW pins are named PLBAR, TCU\_BAR and TCD\_BAR. Pins VCC (16) and GND (8) are present for the pinout only, and the digital model does not use them.



\## Contributor



Name: Aarthi S

Email: aarthiganesh525@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026

