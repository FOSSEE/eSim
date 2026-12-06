# eSim to OpenROAD RTL-to-GDSII Integration

Automated **RTL / eSim SPICE Netlist to GDSII** physical design pipeline for **FOSSEE eSim 2.6**, powered by **OpenROAD Flow Scripts (ORFS)**, **Yosys**, and **KLayout** via Docker (`ghcr.io/fossee/esim-openroad-flow:v2.6`).

## Integrated Source Layout (in `FOSSEE/eSim`)

- `src/frontEnd/Application.py`, `src/frontEnd/DockArea.py` — Main rail (`LAYOUT -> OpenROAD Flow`), Tools menu, and integrated dockable tab.
- `src/maker/NgVeri.py` — `"Physical Design (OpenROAD)"` action directly from the NgVeri Verilog workspace.
- `src/maker/openroad_bridge.py` — Docker orchestration, adaptive Dual-Track floorplan solver (Track 1 Macro/Custom + Track 2 Auto-Sizing), PDN-0185 auto-recovery, signoff metrics parser, and micrograph harvesting.
- `src/maker/OpenROADViewerDialog.py` — Native PyQt6 Physical Design & Signoff Cockpit (Flow Setup, Layout Viewer, CTS, Power/IR, Congestion/Slack, Signoff Dashboard, Stage Diagnostics, and KLayout launcher).
- `src/maker/netlist_converter/` — Universal eSim SPICE (`.cir` / `.cir.out`) to synthesizable Verilog + SDC + testbench converter.
- `openroad/` — Container definition (`Dockerfile`, `docker-compose.yml`), environment bootstrap (`setup.sh` / `setup.ps1`), and standalone overlay installers (`install.sh`, `install_macos.sh`, `install.bat`, `install.ps1`) for existing eSim 2.6 installations.

## Quick Start

### Using eSim 2.6 Directly from Source
1. Ensure Docker Desktop (Windows/macOS) or Docker Engine (Linux) is running.
2. Pull or initialize the pipeline container (`./openroad/setup.sh` on Linux/macOS or `.\openroad\setup.ps1` on Windows).
3. Launch eSim 2.6, open a digital project (Verilog RTL or eSim schematic netlist), and click **OpenROAD Flow** under **LAYOUT** in the left rail (or **Physical Design (OpenROAD)** in NgVeri).

### Supported PDKs
- `sky130hd` (SkyWater 130nm High Density)
- `nangate45` (NanGate 45nm)
- `gf180` (GlobalFoundries 180nm MCU)
- `ihp-sg13g2` (IHP 130nm SiGe BiCMOS)
