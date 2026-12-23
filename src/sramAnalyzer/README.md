# SRAM Stability Analyzer

Open a project and select **Tools > SRAM Stability Analyzer**. The tool measures the read stability of a 6T SRAM cell and stores its results in the project's `SRAM_Analysis` folder. The default cell is the SKY130 reference cell supplied with eSim. The tool uses the installed ngspice and the eSim SKY130 TT model library.

- **Read** shows the butterfly plot and the geometric margins for both stored states.
- Set the supply, temperature and sweep step, or run a voltage and temperature grid.
- **Export** copies the complete run so that it can be replayed.

## Notes

- Results apply only to the simulated conditions. The geometric margin alone does not prove electrical stability.
- Hold results are diagnostic only, because the access transistor is biased outside the published model range.
- Stored cross-check data covers a limited set of read conditions and is shown only when the cell, models and simulator match.

See ESIM_LICENSE.txt for the license.

## Contributor

Name: Sanjeev Jaglan  
GitHub: [sanjeev2426](https://github.com/sanjeev2426)  
Year: 2026  
Position: FOSSEE eSim Intern 2026
