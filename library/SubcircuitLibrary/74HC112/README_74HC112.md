\# 74HC112 Dual JK Flip-Flop with Set and Reset; Negative-Edge Trigger



74HC112 contains two independent JK flip-flops. Each flip-flop has its own data inputs (nJ, nK), clock input (nCP), set input (nSD), reset input (nRD) and complementary outputs (nQ and its complement). The flip-flops change state on the HIGH-to-LOW transition of the clock. The set and reset inputs are active LOW and act independently of the clock.



The J and K inputs select hold, load 0, load 1 or toggle at the falling clock edge, and they must be stable one set-up time before it. The IC works with a 5 V supply and 5 V logic levels.



\## Usage/Examples



\- Frequency division (divide-by-2 in toggle mode)

\- Counters

\- Shift registers and data storage



\## Documentation



\[74HC112 Datasheet](https://assets.nexperia.com/documents/data-sheet/74HC\_HCT112.pdf)



\## Comments/Notes



This is a 16-pin eSim subcircuit with the SO16 pinout. It is built from the logic diagram of one flip-flop given in the datasheet, with two copies in the IC. The transmission gates are made from NMOS and PMOS pairs, because eSim has no transmission gate component, and the clock input uses a CMOS Schmitt trigger. The logic gates are eSim digital models connected through ADC/DAC bridges. Timing values such as propagation delay and set-up time were not matched to the datasheet.



\## Contributor



Name: Aarthi S

Email: aarthiganesh525@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026

