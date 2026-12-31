\# HEF4001B Quad 2-Input NOR Gate



HEF4001B contains four independent 2-input NOR gates. Each gate has two inputs (nA, nB) and one output (nY), and the output is HIGH only when both inputs are LOW (nY = NOT(nA + nB)). Inside each gate, the NOR stage is followed by two inverters that act as an output buffer.



The real IC works from a 3 V to 15 V supply. This subcircuit was built and tested with 5 V logic levels on its inputs.



\## Usage/Examples



\- Basic NOR logic

\- Inverter (by tying the two inputs of a gate together)

\- Building other logic circuits, such as half adders and SR latches, from NOR gates



\## Documentation



\[HEF4001B Datasheet](https://assets.nexperia.com/documents/datasheet/HEF4001B.pdf)



\## Comments/Notes



This is a 12-pin eSim subcircuit (8 inputs and 4 outputs) with pin names from the SO14 datasheet pinout (1A, 1B, 1Y ... 4A, 4B, 4Y). It is built from the logic diagram given in the datasheet, with a NOR gate followed by two inverters for each gate. The digital models have no supply pins, so VDD and VSS are not included. The outputs are digital nodes, so a dac\_bridge is needed to view them in the analog plotter.



\## Contributor



Name: Aarthi S

Email: aarthiganesh525@gmail.com

Year: 2026

Position: FOSSEE eSim Intern 2026

