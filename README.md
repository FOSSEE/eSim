<p align="center">
  <img src="images/logo.png" alt="eSim Logo" width="120"/>
</p>

<h1 align="center">eSim — Electronic Circuit Simulation</h1>

<p align="center">
  <strong>An Open-Source EDA Tool for Circuit Design, Simulation, Analysis &amp; PCB Design</strong><br/>
  <em>Developed by <a href="https://www.fossee.in/">FOSSEE Team</a> at <a href="https://www.iitb.ac.in/">IIT Bombay</a></em>
</p>

<p align="center">
  <a href="https://github.com/fossee/esim/releases"><img src="https://img.shields.io/github/v/release/fossee/esim?color=blueviolet&style=for-the-badge&logo=github&logoColor=white" alt="Release"/></a>
  <a href="https://github.com/fossee/esim/blob/master/LICENSE"><img src="https://img.shields.io/github/license/fossee/esim?color=blue&style=for-the-badge&logo=gnu&logoColor=white" alt="License"/></a>
  <a href="https://www.python.org/"><img src="https://img.shields.io/badge/python-v3.6+-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python"/></a>
  <a href="https://doc.qt.io/qtforpython-6/"><img src="https://img.shields.io/badge/GUI-PyQt6-41CD52?style=for-the-badge&logo=qt&logoColor=white" alt="PyQt6"/></a>
</p>

<p align="center">
  <a href="https://esim.readthedocs.io/en/latest/?badge=latest"><img src="https://img.shields.io/readthedocs/esim?style=for-the-badge&logo=readthedocs&logoColor=white&label=docs&color=20739a" alt="Docs"/></a>
  <a href="https://github.com/fossee/esim/network"><img src="https://img.shields.io/github/forks/fossee/esim?style=for-the-badge&logo=git&logoColor=white&color=0984e3" alt="Forks"/></a>
  <a href="https://github.com/fossee/esim/stargazers"><img src="https://img.shields.io/github/stars/fossee/esim?style=for-the-badge&logo=github&logoColor=white&color=fdcb6e" alt="Stars"/></a>
  <a href="https://github.com/fossee/esim/issues"><img src="https://img.shields.io/github/issues/fossee/esim?style=for-the-badge&logo=github&logoColor=white&color=ea4aaa" alt="Issues"/></a>
  <a href="https://github.com/fossee/esim"><img src="https://img.shields.io/badge/PRs-welcome-00b894?style=for-the-badge&logo=github&logoColor=white" alt="PRs Welcome"/></a>
  <a href="https://github.com/fossee/esim/graphs/contributors"><img src="https://img.shields.io/github/contributors/fossee/esim?style=for-the-badge&logo=github&logoColor=white&color=e17055" alt="Contributors"/></a>
  <a href="https://github.com/psf/black"><img src="https://img.shields.io/badge/code%20style-pep8-000000?style=for-the-badge&logo=python&logoColor=white" alt="Code Style"/></a>
</p>

<p align="center">
  <a href="#-features">Features</a> •
  <a href="#%EF%B8%8F-architecture">Architecture</a> •
  <a href="#-installation">Installation</a> •
  <a href="#-project-structure">Project Structure</a> •
  <a href="#-tech-stack">Tech Stack</a> •
  <a href="#-contributing">Contributing</a> •
  <a href="#-license">License</a>
</p>

---

## 📖 About

**eSim** is a free and open-source EDA (Electronic Design Automation) tool for circuit design, simulation, analysis, and PCB design. It is an integrated tool built using open-source software such as **KiCad**, **Ngspice**, **GHDL**, and **Makerchip**, providing a seamless workflow from schematic capture to simulation results.

eSim is designed for electronics engineers, students, educators, and hobbyists who want a powerful yet cost-free alternative to proprietary EDA tools. It supports analog, digital, and **mixed-signal simulations**, including microcontroller integration.

<p align="center">
  <b>📥 Download:</b> <a href="https://esim.fossee.in/downloads">v2.5 Release</a> &nbsp;&nbsp;|&nbsp;&nbsp; 
  <b>📄 Manual:</b> <a href="https://static.fossee.in/esim/manuals/eSim_Manual_2.5.pdf">PDF Guide</a> &nbsp;&nbsp;|&nbsp;&nbsp; 
  <b>📚 Docs:</b> <a href="https://esim.readthedocs.io/en/latest/">ReadTheDocs</a>
</p>

---

## ✨ Features

| Category | Feature | Description |
|:---------|:--------|:------------|
| • **Design** | Schematic Capture | Draw circuit schematics using KiCad's schematic editor with eSim's custom symbol libraries |
| • **Conversion** | KiCad to Ngspice | Convert KiCad schematics to Ngspice-compatible netlists for simulation |
| • **Simulation** | Ngspice Engine | Run DC, AC, Transient, and other SPICE analyses with real-time interactive plots |
| • **Analysis** | Waveform Plotting | Visualize simulation results with matplotlib-based Python plots and Ngspice native plots |
| • **Model Editor** | Device Models | Create and edit SPICE device models (Diodes, BJTs, MOSFETs, JFETs, IGBTs, etc.) |
| • **Subcircuits** | Subcircuit Builder | Build, manage, and upload reusable subcircuit blocks — **741+ ICs** in `SubcircuitLibrary` |
| • **Mixed-Signal** | NGHDL Integration | Interface VHDL digital models (via GHDL) with analog Ngspice simulations |
| • **Verilog** | Makerchip + NgVeri | Use Makerchip IDE for Verilog/TL-Verilog design and convert to Ngspice models |
| • **PCB** | Layout Design | Design PCB layouts using KiCad's PCB editor with eSim's footprint libraries |
| • **Converters** | Schematic Import | Convert PSpice and LTSpice schematics/libraries to KiCad-compatible formats |
| • **Modelica** | Ngspice-to-Modelica | Convert Ngspice netlists to Modelica models for OpenModelica simulation |
| • **SKY130 PDK** | SkyWater 130nm | Support for SkyWater SKY130 open-source Process Design Kit |
| • **IHP PDK** | IHP OpenPDK | Integration with IHP SG13G2 open-source PDK for SiGe BiCMOS |

---

## 🏗️ Architecture

### High-Level System Architecture

```mermaid
graph TB
    %% Styling
    classDef ui fill:#2A3F54,stroke:#1ABB9C,stroke-width:2px,color:#fff
    classDef core fill:#3E536C,stroke:#3498DB,stroke-width:2px,color:#fff
    classDef engine fill:#1F2D3D,stroke:#E74C3C,stroke-width:2px,color:#fff
    classDef data fill:#E9F0F5,stroke:#95A5A6,stroke-width:1px,color:#333
    
    subgraph UI ["User Interface (PyQt6)"]
        A[Application Main Window]:::ui
        PE[Project Explorer]:::ui
        DA[Dock Area Workspace]:::ui
        TE[Time Explorer]:::ui
        CON[Console Widget]:::ui
        
        A --> PE & DA & TE & CON
    end

    subgraph CORE ["Core Python Modules"]
        K2N[KiCad-to-Ngspice]:::core
        SIM[Ngspice Simulator]:::core
        PLT[Matplotlib Plotter]:::core
        ME[Model Editor]:::core
        SC[Subcircuit Builder]:::core
        
        DA --> K2N & SIM & ME & SC
    end

    subgraph INTEGRATION ["Mixed-Signal & External APIs"]
        NGHDL[NGHDL Interface]:::core
        MKR[Makerchip/NgVeri]:::core
        MOD[Modelica Converter]:::core
        CONV[PSpice/LTSpice Converter]:::core
        
        DA --> NGHDL & MKR & MOD & CONV
    end

    subgraph ENGINES ["Simulation & EDA Engines"]
        KICAD[KiCad Eeschema]:::engine
        PCB[KiCad Pcbnew]:::engine
        NGSPICE[Ngspice Backend]:::engine
        GHDL[GHDL Simulator]:::engine
        VER[Verilator]:::engine
        OM[OpenModelica]:::engine
    end

    %% Data Flow
    XML[(Netlist / XML)]:::data
    RAW[(Raw Data / txt)]:::data
    VHDL[(VHDL Files)]:::data
    
    K2N -- Generates --> XML
    XML -- Consumed by --> NGSPICE
    SIM -- Triggers --> NGSPICE
    NGSPICE -- Outputs --> RAW
    RAW -- Parsed by --> PLT
    
    NGHDL -- Compiles --> VHDL
    VHDL -- Simulated by --> GHDL
    GHDL -- Co-simulates --> NGSPICE
    
    MKR -- Verilog/TL-V --> VER
    
    KICAD -- Schematic --> K2N
    KICAD -- Netlist --> PCB
```

*For detailed simulation workflows, sub-system operations, and system flowcharts, please refer to our [Architecture & Workflows Guide](ARCHITECTURE.md).*

---

## 📂 Project Structure

### Root Directory

| Path | Type | Description |
|:-----|:-----|:------------|
| `src/` | 📁 Directory | **Core application source code** — all Python modules for the eSim GUI and backend |
| `library/` | 📁 Directory | **Component libraries** — device models, KiCad symbols, subcircuits, and PDK data |
| `nghdl/` | 📁 Directory | **NGHDL module** — Ngspice-GHDL interface for mixed-signal VHDL simulation |
| `Examples/` | 📁 Directory | **42 example projects** — ready-to-simulate circuits (RC, BJT, Op-Amp, Mixed-Signal, etc.) |
| `images/` | 📁 Directory | **UI assets** — application icons, toolbar images, logos, and splash screen |
| `scripts/` | 📁 Directory | **Launch & setup scripts** — shell scripts for Linux installation and launching |
| `docs/` | 📁 Directory | **Sphinx documentation** — RST files for ReadTheDocs auto-generated developer docs |
| `code/` | 📁 Directory | **Sphinx autodoc config** — mirrors `src/` structure for API documentation generation |
| `flatpak/` | 📁 Directory | **Flatpak packaging** — manifest and wrapper scripts for universal Linux distribution |
| `appimage/` | 📁 Directory | Legacy AppImage contribution, retained for future modernization; not verified for eSim 2.6 |
| `docker-launcher/` | 📁 Directory | **Docker support** — Dockerfile, launcher script, and CI workflows for containerized builds |
| `snap/` | 📁 Directory | Legacy Snap manifest, retained for future maintenance; not verified for eSim 2.6 |
| `ihp/` | 📁 Directory | **IHP PDK integration** — install script, `.spiceinit` config, NMOS example, and ngspice latest installer for IHP SG13G2 SiGe BiCMOS PDK |
| `patches/` | 📁 Directory | **Source patches** — patch files for modifying Ngspice/GHDL behavior in sandboxed environments |
| `.github/` | 📁 Directory | **GitHub config** — issue templates, PR templates, and CI/CD workflow definitions |
| `setup.py` | 📄 File | Python package configuration for pip installation |
| `requirements.txt` | 📄 File | Python dependency list (PyQt6, matplotlib, numpy, scipy, etc.) |
| `conf.py` | 📄 File | Sphinx documentation configuration |
| `VERSION` | 📄 File | Current version identifier (`2.6`) |
| `INSTALL` | 📄 File | Detailed multi-platform installation instructions |
| `LICENSE` | 📄 File | GNU General Public License v3.0 |

### Source Code (`src/`) — Detailed Module Breakdown

```
src/
├── frontEnd/               # GUI & Main Application
│   ├── Application.py      # Main window, toolbar setup, menu actions (960 lines)
│   ├── DockArea.py          # Tabbed dock workspace for editors/simulators (24K)
│   ├── ProjectExplorer.py   # File tree browser for project navigation (20K)
│   ├── TimeExplorer.py      # Project snapshot/version management (8K)
│   ├── TerminalUi.py        # Embedded terminal widget (5K)
│   └── Workspace.py         # Workspace selection dialog (6K)
│
├── kicadtoNgspice/          # KiCad-to-Ngspice Conversion Engine
│   ├── KicadtoNgspice.py    # Main conversion controller & UI (41K)
│   ├── Convert.py           # Netlist parsing and SPICE generation (40K)
│   ├── Analysis.py          # Analysis type configuration (DC, AC, Transient) (32K)
│   ├── DeviceModel.py       # Device model parameter handling (56K)
│   ├── Source.py             # Source component configuration (15K)
│   ├── Processing.py         # Netlist processing pipeline (26K)
│   ├── SubcircuitTab.py      # Subcircuit selection in converter (9K)
│   ├── Microcontroller.py    # Microcontroller model support (10K)
│   ├── Model.py              # Model file handling (6K)
│   └── TrackWidget.py        # UI tracking widget (1K)
│
├── ngspiceSimulation/       # Simulation Engine & Plotting
│   ├── NgspiceWidget.py     # Ngspice process management & execution (16K)
│   ├── plot_window.py       # matplotlib-based waveform plotter (66K)
│   ├── plotting_widgets.py  # Custom plot controls and widgets (8K)
│   └── data_extraction.py   # Simulation data file parser (11K)
│
├── modelEditor/             # SPICE Model Editor
│   └── ModelEditor.py       # GUI for creating/editing device models (33K)
│
├── subcircuit/              # Subcircuit Management
│   ├── Subcircuit.py        # Subcircuit manager main window (3K)
│   ├── newSub.py            # Create new subcircuit (3K)
│   ├── openSub.py           # Open existing subcircuit (1K)
│   ├── uploadSub.py         # Upload subcircuit to library (4K)
│   └── convertSub.py        # Subcircuit format conversion (2K)
│
├── maker/                   # Makerchip & NgVeri Integration
│   ├── Maker.py             # Makerchip IDE integration (23K)
│   ├── MakerchipBridge.py   # Secure browser-plugin/file bridge
│   ├── NgVeri.py            # Verilog-to-Ngspice model generator (17K)
│   ├── ModelGeneration.py   # Auto model generation pipeline (48K)
│   ├── createkicad.py       # KiCad symbol creation for models (14K)
│   ├── makerchip.py         # HDL Flow Navigator entry widget (3K)
│   └── Appconfig.py         # Maker-specific configuration (2K)
│
├── converter/               # Schematic Format Converters
│   ├── pspiceToKicad.py     # PSpice schematic importer (5K)
│   ├── ltspiceToKicad.py    # LTSpice schematic importer (6K)
│   ├── libConverter.py      # Library format converter (3K)
│   ├── LtspiceLibConverter.py # LTSpice library converter (4K)
│   ├── browseSchematic.py   # File browser for schematics (550B)
│   ├── LTSpiceToKiCadConverter/ # LTSpice conversion engine
│   └── schematic_converters/    # Additional schematic parsers
│
├── ngspicetoModelica/       # 📐 Ngspice-to-Modelica Converter
│   ├── NgspicetoModelica.py # Core conversion engine (54K)
│   └── ModelicaUI.py        # Modelica converter GUI (10K)
│
├── configuration/           # ⚙️ Application Configuration
│   └── Appconfig.py         # Global config, paths, process tracking (4K)
│
├── projManagement/          # 📋 Project Management
│   ├── Kicad.py             # KiCad integration (launch schematic/PCB editor) (9K)
│   ├── Validation.py        # Tool and file validation utilities (7K)
│   ├── Worker.py            # Background process/thread management (3K)
│   ├── newProject.py        # New project creation logic (5K)
│   └── openProject.py       # Open existing project logic (3K)
│
└── browser/                 # 📖 Help & Documentation
    ├── Welcome.py           # Welcome screen display (941B)
    └── UserManual.py        # User manual viewer (731B)
```

### Library Directory (`library/`) — Component Libraries

| Path | Description |
|:-----|:------------|
| `deviceModelLibrary/` | SPICE device models organized by type: Diode, BJT (Transistor), MOSFET (MOS), JFET, IGBT, LEDs, Switches, Transmission Lines, and user libraries |
| `kicadLibrary/` | KiCad schematic symbols (`eSim-symbols/`), footprint libraries (`kicad_eSim-Library/`), and project templates |
| `SubcircuitLibrary/` | **741+ reusable subcircuit ICs** — logic gates, flip-flops, op-amps, regulators, timers, multiplexers, shift registers, comparators, multipliers, PDK-specific IPs, and more (see [Subcircuit Library](#-subcircuit-library) section) |
| `modelParamXML/` | XML parameter definitions for device model editor forms |
| `ngspicetoModelica/` | Mapping files for Ngspice-to-Modelica component translation |
| `browser/` | HTML/resource files for the built-in help browser |
| `tlv/` | TL-Verilog support files for Makerchip integration |

### NGHDL Module (`nghdl/`) — Mixed-Signal Interface

| Path | Description |
|:-----|:------------|
| `src/ngspice_ghdl.py` | Core interface: manages VHDL upload, GHDL compilation, and Ngspice code model creation |
| `src/model_generation.py` | Generates C code models from VHDL port definitions for Ngspice |
| `src/createKicadLibrary.py` | Auto-generates KiCad symbols from VHDL entity definitions |
| `src/ghdlserver/` | GHDL foreign interface server for inter-process communication with Ngspice |
| `install-nghdl.sh` | Automated installer for NGHDL dependencies (GHDL, Verilator, Ngspice) |
| `Example/` | Example VHDL models and mixed-signal simulation projects (including **Microwatt NGHDL co-simulation**) |

### IHP PDK Integration (`ihp/`) — SiGe BiCMOS Open PDK

| Path | Description |
|:-----|:------------|
| `ihp-install-script.sh` | Automated installer for IHP SG13G2 open-source SiGe BiCMOS PDK |
| `install-ngspice-latest.sh` | Script to build and install the **latest ngspice** from source (with OSDI support) — requires eSim/NGHDL to be installed first |
| `.spiceinit` | Pre-configured `.spiceinit` file for IHP-Open-PDK; automatically placed in the home directory after configuration |
| `example.cir` | NMOS DC test circuit demonstrating IHP PDK SPICE simulation |

---

## 🛠️ Tech Stack

| Layer | Technology | Purpose |
|:------|:-----------|:--------|
| **Language** | ![Python](https://img.shields.io/badge/Python_3.6+-3776AB?style=flat-square&logo=python&logoColor=white) | Core application logic |
| **GUI Framework** | ![PyQt6](https://img.shields.io/badge/PyQt6-41CD52?style=flat-square&logo=qt&logoColor=white) | Desktop GUI (windows, dialogs, toolbars, docks) |
| **Plotting** | ![matplotlib](https://img.shields.io/badge/matplotlib-11557c?style=flat-square&logo=plotly&logoColor=white) | Waveform visualization and data plotting |
| **Numerics** | ![NumPy](https://img.shields.io/badge/NumPy-013243?style=flat-square&logo=numpy&logoColor=white) ![SciPy](https://img.shields.io/badge/SciPy-8CAAE6?style=flat-square&logo=scipy&logoColor=white) | Numerical computation and signal processing |
| **Schematic & PCB** | ![KiCad](https://img.shields.io/badge/KiCad-314CB0?style=flat-square&logo=kicad&logoColor=white) | Schematic capture and PCB layout design |
| **SPICE Simulation** | ![Ngspice](https://img.shields.io/badge/Ngspice-darkgreen?style=flat-square) | Analog/mixed-signal circuit simulation engine |
| **VHDL Simulation** | ![GHDL](https://img.shields.io/badge/GHDL-2ea44f?style=flat-square) | VHDL analysis, compilation, and simulation |
| **Verilog** | ![Verilator](https://img.shields.io/badge/Verilator-527FFF?style=flat-square) | Verilog HDL simulation and model generation |
| **HDL Cloud IDE** | ![Makerchip](https://img.shields.io/badge/Makerchip-FF6B6B?style=flat-square) | Online Verilog/TL-Verilog IDE integration |
| **Modelica** | ![OpenModelica](https://img.shields.io/badge/OpenModelica-1B2A49?style=flat-square) | Multi-domain modeling and simulation |
| **PDK** | ![SkyWater](https://img.shields.io/badge/SKY130_PDK-blue?style=flat-square) ![IHP](https://img.shields.io/badge/IHP_SG13G2-orange?style=flat-square) | SkyWater 130nm & IHP SiGe BiCMOS open-source PDKs |
| **Packaging** | ![Flatpak](https://img.shields.io/badge/Flatpak-4A86CF?style=flat-square&logo=flatpak&logoColor=white) ![Docker](https://img.shields.io/badge/Docker-2496ED?style=flat-square&logo=docker&logoColor=white) | Cross-distribution Linux packaging & containers |
| **Documentation** | ![Sphinx](https://img.shields.io/badge/Sphinx-000000?style=flat-square&logo=sphinx&logoColor=white) ![RTD](https://img.shields.io/badge/ReadTheDocs-8CA1AF?style=flat-square&logo=readthedocs&logoColor=white) | Auto-generated developer documentation |
| **CI/CD** | ![GitHub Actions](https://img.shields.io/badge/GitHub_Actions-2088FF?style=flat-square&logo=githubactions&logoColor=white) | Automated builds, Docker images, and releases |

### Key Python Dependencies

| Package | Version | Purpose |
|:--------|:--------|:--------|
| `PyQt6` | ≥ 6.5.0 | GUI framework |
| `matplotlib` | 3.7.5 | Waveform plotting |
| `numpy` | 1.24.4 | Numerical computation |
| `scipy` | 1.10.1 | Scientific computing |
| `pillow` | 12.2.0 | Image processing |
| `hdlparse` | 1.0.4 | HDL file parsing |
| `watchdog` | 4.0.2 | File system monitoring |
| `pyparsing` | 3.1.4 | Parser building toolkit |

---

## 💻 Installation

### Supported Platforms

| Platform | Method | Status |
|:---------|:-------|:------:|
| **All Linux** (Fedora, Ubuntu, openSUSE, Arch, etc.) | Flatpak | ✅ Recommended |
| **Ubuntu** 24.04 LTS / 25.04 / 26.04 LTS | Native Installer | ✅ Supported |
| **Windows** 10 / 11 | Windows Installer | ✅ Supported |
| **Docker** (any OS) | Docker Container | ✅ Supported |

### 🐧 Linux — Flatpak (Recommended for all distributions)

```bash
# 1. Install Flatpak (if not already installed)
# Fedora:    sudo dnf install flatpak
# Ubuntu:    sudo apt install flatpak
# openSUSE:  sudo zypper install flatpak
# Arch:      sudo pacman -S flatpak

# 2. Add Flathub repository
flatpak remote-add --if-not-exists flathub https://dl.flathub.org/repo/flathub.flatpakrepo

# 3. Install eSim
flatpak install flathub org.fossee.eSim

# 4. Run eSim
flatpak run org.fossee.eSim
```

> **⚠️ Flatpak Limitations:** NGHDL, Makerchip, and SKY130 PDK are not included in the Flatpak build. For full mixed-signal support, use the Ubuntu native installer.

### 🐧 Ubuntu — Native Installer

**eSim 2.6 quick install** — paste this in a terminal:

```bash
curl -fsSL https://raw.githubusercontent.com/FOSSEE/eSim/v2.6/Ubuntu/bootstrap.sh \
  | ESIM_BRANCH=v2.6 bash
```

This pins both the bootstrap script and downloaded source to the eSim 2.6
release. It becomes available after FOSSEE tags the merged commit as `v2.6`.

For a moving development snapshot, use:

```bash
curl -fsSL https://raw.githubusercontent.com/FOSSEE/eSim/master/Ubuntu/bootstrap.sh | bash
```

Upgrading from an older eSim
2.x? Same line — the installer sweeps old-eSim artifacts and installs
cleanly on top.

Prefer a manual download? The zip flow below runs the exact same installer:

```bash
# 1. Download and extract eSim
unzip eSim-2.6-ubuntu.zip
cd eSim-2.6

# 2. Install eSim with all dependencies
chmod +x install-eSim.sh
./install-eSim.sh --install

# 3. Run eSim
esim
# Or double-click the eSim desktop icon
```

### 🪟 Windows

1. Download the eSim installer from [esim.fossee.in/downloads](https://esim.fossee.in/downloads)
2. Disable antivirus temporarily (if required)
3. **Important:** Remove MinGW/MSYS from the PATH environment variable if previously installed
4. Run the installer and follow the on-screen instructions
5. Launch eSim from the Start Menu or desktop shortcut

### 🐋 Docker

Refer to the [Docker Launcher README](docker-launcher/README.md) for instructions on running eSim in a containerized environment.

> **Note:** The Docker image now includes `libreadline-dev` to fix a build issue on recent Ubuntu base images.

### 📦 Build from Source (Flatpak)

```bash
cd eSim
flatpak-builder build flatpak/org.fossee.eSim.yml --install --user
```

> 📖 For comprehensive installation instructions, see the [INSTALL](INSTALL) file.

### ⚗️ IHP PDK — Latest Ngspice from Source

If you need the latest Ngspice with OSDI support for IHP PDK simulations:

```bash
# Requires eSim/NGHDL to be installed first
chmod +x ihp/install-ngspice-latest.sh
./ihp/install-ngspice-latest.sh
```

---

## 🔄 CI/CD & Packaging

| Workflow | File | Purpose |
|:---------|:-----|:--------|
| Docker Image Build | `.github/workflows/docker-image.yml` | Builds and publishes the eSim Docker image |
| Docker Launcher Build | `.github/workflows/docker-launcher-build.yml` | Builds the cross-platform Python launcher |
| Ubuntu Release | `.github/workflows/release_ubuntu.yml` | Builds the Ubuntu release zip and SHA-256 checksum |

| Packaging Format | Directory | Description |
|:-----------------|:----------|:------------|
| Flatpak | `flatpak/` | Universal Linux package via Flathub |
| AppImage | `appimage/` | Legacy contribution; not a verified eSim 2.6 release path |
| Snap | `snap/` | Legacy manifest; not a verified eSim 2.6 release path |
| Docker | `docker-launcher/` | Containerized distribution with GUI forwarding |

---

## 📋 Example Projects

eSim ships with **42 ready-to-simulate example projects** in the `Examples/` directory:

<details>
<summary><b>📂 Click to expand full example list</b></summary>

| # | Category | Example | Description |
|:-:|:---------|:--------|:------------|
| 1 | 🔌 Basic | `RC` | RC circuit transient analysis |
| 2 | 🔌 Basic | `RL` | RL circuit transient analysis |
| 3 | 🔌 Basic | `RLC` | RLC circuit resonance analysis |
| 4 | 🔌 Basic | `Series_Resonance` | Series RLC resonance |
| 5 | 🔌 Basic | `Parallel_Resonance` | Parallel RLC resonance |
| 6 | 💡 Diodes | `Diode_characteristics` | Diode I-V characteristics |
| 7 | 💡 Diodes | `Halfwave_Rectifier` | Half-wave rectifier circuit |
| 8 | 💡 Diodes | `Fullwavebridgerectifier` | Full-wave bridge rectifier |
| 9 | 💡 Diodes | `Clippercircuit` | Diode clipper circuit |
| 10 | 💡 Diodes | `Clampercircuit` | Diode clamper circuit |
| 11 | 💡 Diodes | `Zener_Characteristic` | Zener diode characteristics |
| 12 | 🔋 BJT | `BJT_CE_config` | BJT common-emitter configuration |
| 13 | 🔋 BJT | `BJT_CB_config` | BJT common-base configuration |
| 14 | 🔋 BJT | `BJT_amplifier` | BJT amplifier circuit |
| 15 | 🔋 BJT | `BJT_Biascircuit` | BJT bias circuit design |
| 16 | 🔋 BJT | `BJT_Frequency_Response` | BJT frequency response analysis |
| 17 | 📟 FET | `FET_Characteristic` | FET output characteristics |
| 18 | 📟 FET | `FET_Amplifier` | FET amplifier circuit |
| 19 | 📟 FET | `FrequencyResponse_JFET` | JFET frequency response |
| 20 | 🎛️ Op-Amp | `InvertingAmplifier` | Op-amp inverting amplifier (LM741) |
| 21 | 🎛️ Op-Amp | `Differentiator` | Op-amp differentiator circuit |
| 22 | 🎛️ Op-Amp | `Integrator_LM_741` | Op-amp integrator |
| 23 | 🎛️ Op-Amp | `Precision_Rectifiers_using_LM741` | Precision rectifier circuits |
| 24 | 🔲 Digital | `BasicGates` | Basic logic gates |
| 25 | 🔲 Digital | `Half_Adder` | Half-adder circuit |
| 26 | 🔲 Digital | `FullAdder` | Full-adder circuit |
| 27 | 🔲 Digital | `JK_Flipflop` | JK flip-flop circuit |
| 28 | 🔲 Digital | `4_bit_JK_ff` | 4-bit JK flip-flop counter |
| 29 | 🔲 Digital | `CMOS_NAND_Gate` | CMOS NAND gate |
| 30 | 🔲 Digital | `Analysis_Of_Digital_IC` | Digital IC analysis |
| 31 | ⏱️ Timers | `Astable555` | 555 timer astable mode |
| 32 | ⏱️ Timers | `Monostable555` | 555 timer monostable mode |
| 33 | 🔁 SCR | `HalfwaveRectifier_SCR` | SCR half-wave rectifier |
| 34 | 🔁 SCR | `FullwaveRectifier_SCR` | SCR full-wave rectifier |
| 35 | 📡 Filters | `High_Pass_Filter` | High-pass filter design |
| 36 | 📡 Filters | `Low_Pass_Filter` | Low-pass filter design |
| 37 | ⚡ Regulators | `7805VoltageRegulator` | 7805 voltage regulator |
| 38 | ⚡ Regulators | `7812VoltageRegulator` | 7812 voltage regulator |
| 39 | 🌀 Oscillators | `UJT_Relaxation_Oscillator` | UJT relaxation oscillator |
| 40 | 🌀 Oscillators | `Phase_Locked_Loop` | PLL circuit |
| 41 | 🔀 Mixed-Signal | `Mixed_Signal` | Mixed analog-digital simulation (NGHDL) |
| 42 | 🔌 Power | `Transformer` | Transformer circuit analysis |

</details>

---

## 📦 Subcircuit Library

The `library/SubcircuitLibrary/` directory contains **741+ verified subcircuit models** contributed by the community. These can be directly used in eSim simulations as subcircuit blocks.

<details>
<summary><b>📂 Click to expand subcircuit categories</b></summary>

| Category | Examples |
|:---------|:---------|
| **Logic Gates & Buffers** | 74HC08, 74HC32, 74HC86, SN74LS00, IC74HC00, INVCMOS, CMOS_NAND, SNx4HC03 |
| **Flip-Flops & Latches** | 74LS379, CD4095BMS, JK flip-flops (74LS112, IC74HC107), D flip-flops, SR latches |
| **Shift Registers** | 74hc589, 74HCT594, 74LS298, 74LS399, SN74LS295B, SN74LS194 |
| **Multiplexers / Demultiplexers** | 74LS150 (16:1 MUX), 74HC157, CD4051_sub, SN74LS451, 74ls670 |
| **Counters & Dividers** | CD4017B, CD4026B, CD4029B, 74ls93, 74ls181, SN74LS461, DM74ls173 |
| **Encoders / Decoders** | SN74LS247, SN74LS353, MM74C923, CD4099B, CD4089B, LM3914 |
| **Op-Amps & Comparators** | LM358_Sub, LM741, LM311, LM393, LT1010, lmh6702, opa656, ths4303, ths4541 |
| **Voltage Regulators** | LM7806, LM7812, LP2950, LP2951, LM317_sub, MCP1700, TCA965, MC1569_Sub |
| **Audio Amplifiers** | MC1306_Sub, MC1554_Sub, LM386, LM833, TDA2003A_sub |
| **RF / IF Amplifiers** | MC1510_sub, MC1545_Sub, MC1550_Sub, vca821 |
| **Multipliers & Modulators** | ad834, ad8307, MC1595_Sub, MC1596_Sub, cppll |
| **Motor Drivers & Power ICs** | L298N, IR2110, IR2130, IP5328P, TP4056, MCP73831, TL494 |
| **CA-Series ICs** | CA3005, CA3018, CA3019, CA3022, CA3028A, CA3036, CA3054, CA3080, CA3094 |
| **SN74-Series ICs** | SN74AS303, SN74AS304, SN74AS305, SN74LS247, SN74LS451, SN74S268, SN74S532, SN74S536, SN74278 |
| **MC-Series ICs** | MC1306_Sub, MC1510_sub, MC1545_Sub, MC1550_Sub, MC1554_Sub, MC1569_Sub, MC1595_Sub, MC1596_Sub |
| **CD/CMOS Series** | CD4016, CD4026B, CD4029B, CD4089B, CD4095BMS, CD4099B, CD74HC563, CD74HCT241 |
| **ADC / DAC** | 3bit_flash_adc, DAC0800, 10bitDAC |
| **Timers** | NE556 (dual 555), lm555n, MC1455B_IC |
| **Miscellaneous** | SN54170, LM2902, LM2904, LM2917, LM2941, TL783, _TL783 |

</details>

> 💡 **Contributing a Subcircuit?** Follow the guidelines in [CONTRIBUTING.md](CONTRIBUTING.md). Each subcircuit should include a `.sub` SPICE file, a KiCad schematic (`.kicad_sch`), and a test circuit (`.cir`).

---

## 🤝 Contributing

We welcome contributions from the community! Whether it's bug fixes, new features, documentation improvements, or example circuits — every contribution matters.

### How to Contribute

```mermaid
flowchart LR
    A["🍴 Fork<br/>Repository"] --> B["🌿 Create<br/>Branch"]
    B --> C["💻 Make<br/>Changes"]
    C --> D["✅ Commit &<br/>Push"]
    D --> E["📬 Open<br/>Pull Request"]

    style A fill:#6c5ce7,color:#fff
    style B fill:#00b894,color:#fff
    style C fill:#0984e3,color:#fff
    style D fill:#fdcb6e,color:#333
    style E fill:#e17055,color:#fff
```

1. **Fork** the repository to your GitHub account
2. **Clone** your fork:
   ```bash
   git clone https://github.com/<your-username>/eSim.git
   ```
3. **Create a new branch** for your changes:
   ```bash
   git checkout -b feature/your-feature-name
   ```
4. **Make your changes** and commit with a descriptive message:
   ```bash
   git add <files>
   git commit -m "Fixes issue #<number> - Brief description of changes"
   ```
5. **Push** to your fork and **open a Pull Request**:
   ```bash
   git push origin feature/your-feature-name
   ```

> **📌 Guidelines:**
> - Each PR should reference an existing issue
> - One commit per pull request (squash if needed)
> - Follow [PEP 8](https://www.python.org/dev/peps/pep-0008/) code style
> - Include a commit body describing what you changed and why

For detailed contribution guidelines, see [CONTRIBUTING.md](CONTRIBUTING.md).

---

## 👥 Contributors

A huge thank you to all **149+ amazing people** who have contributed to eSim! 🎉

<table align="center" style="border:none;">
  <tr>
    <td align="center" width="250" style="border:none;">
      <a href="https://github.com/Eyantra698Sumanto" style="text-decoration:none;">
        <img src="https://github.com/Eyantra698Sumanto.png" width="120" height="120" style="border-radius:10%;" alt="Sumanto Kar"/><br/>
        <b>🥇 Sumanto Kar</b>
      </a><br/>
      <sub>Lead Maintainer · 320 commits</sub>
    </td>
    <td align="center" width="250" style="border:none;">
      <a href="https://github.com/rahulp13" style="text-decoration:none;">
        <img src="https://github.com/rahulp13.png" width="80" height="80" style="border-radius:10%;" alt="Rahul Paknikar"/><br/>
        <b>🥈 Rahul Paknikar</b>
      </a><br/>
      <sub>265 commits</sub>
    </td>
    <td align="center" width="250" style="border:none;">
      <a href="https://github.com/fahim-oscad" style="text-decoration:none;">
        <img src="https://github.com/fahim-oscad.png" width="80" height="80" style="border-radius:10%;" alt="Fahim Khan"/><br/>
        <b>🥉 Fahim Khan</b>
      </a><br/>
      <sub>244 commits</sub>
    </td>
  </tr>
</table>

<p align="center">
  <a href="https://github.com/fossee/esim/graphs/contributors">
    <img src="https://contrib.rocks/image?repo=fossee/esim&max=100&columns=15" alt="Contributors" />
  </a>
</p>

<p align="center"><em>149+ contributors and counting! <a href="https://github.com/fossee/esim/graphs/contributors">View all contributors →</a></em></p>

---
## 🛠️ Automated Tool Manager

The eSim repository includes an Automated Tool Manager for managing external EDA tools required by eSim on Ubuntu Linux systems.

The Tool Manager supports:

- **Ngspice** — Circuit Simulation
- **Verilator** — Digital Verification
- **GHDL** — VHDL Simulation
- **KiCad** — PCB Design

### Features

- Detect installed tools
- Install missing tools using APT
- Check dependencies
- Detect installed and available package versions
- Check for updates
- Upgrade installed tools
- Manage Tool Manager configuration
- Record tool-management operations
- Run automated unit tests

### Running the Tool Manager

From the eSim repository root:

```bash
python3 -m tools.esim_tool_manager

## 📞 Contact & Support

| Channel | Link |
|:--------|:-----|
| 📧 **Email** | [contact-esim@fossee.in](mailto:contact-esim@fossee.in) |
| 🌐 **Website** | [esim.fossee.in](https://esim.fossee.in/) |
| 💬 **Forum** | [forums.fossee.in](https://forums.fossee.in/) |
| 📞 **Contact Page** | [esim.fossee.in/contact-us](https://esim.fossee.in/contact-us) |
| 📄 **User Manual** | [eSim Manual v2.5 (PDF)](https://static.fossee.in/esim/manuals/eSim_Manual_2.5.pdf) |
| 📚 **Developer Docs** | [esim.readthedocs.io](https://esim.readthedocs.io/en/latest/) |

---

## 📝 Recent Changes

A summary of notable changes since the last README update (June 2026):

### 🔧 IHP PDK Enhancements (June 2026)
- Added `ihp/install-ngspice-latest.sh` — a script to build the latest Ngspice from source with OSDI support for IHP PDK users
- Added `ihp/.spiceinit` — pre-configured Ngspice initialization file for IHP-Open-PDK; the install script now correctly places it in the user's home directory
- Added `ihp/example.cir` — an NMOS DC test circuit demonstrating IHP PDK simulation

### 🧩 Subcircuit Library Expansion (June–July 2026)
Over **100 new subcircuit ICs** were contributed and verified, bringing the total to **741+** entries in `library/SubcircuitLibrary/`. Highlights include:
- **CA-series ICs**: CA3005, CA3018, CA3019, CA3022, CA3028A, CA3036, CA3054 (and moved CA3020, CA3021, etc. from misplaced locations)
- **MC-series analog ICs**: MC1306_Sub (audio amp), MC1510_sub (RF/IF amp), MC1545_Sub (video amp), MC1550_Sub (RF/IF amp), MC1554_Sub (audio amp), MC1569_Sub (voltage regulator), MC1595_Sub (4-quadrant multiplier), MC1596_Sub (balanced modulator/demodulator)
- **Analog ICs from PR #604 (Farhana)**: LT1010, vca821, ths4541, ths4303, opa656, lmh6702, cppll, ad834, ad8307, 3bit_flash_adc
- **Power/control ICs**: L298N (motor driver), IR2110, IR2130 (gate drivers), IP5328P (power bank IC), TP4056 (Li-ion charger), MCP73831 (Li-Po charger), TL494 (PWM controller), TL783, LP2950, LP2951
- **Voltage regulators**: LM2941, LM7806, MCP1700, TCA965
- **Op-amps / comparators**: LM2902, LM2904, LM2917, LM1815
- **SN74-series digital ICs**: SN74AS303/304/305, SN74LS247, SN74LS295B, SN74LS353, SN74LS451, SN74LS461, SN74LS498, SN74S268, SN74S532, SN74S536, SN74278
- **TTL/CMOS logic**: 74LS112, 74LS150, 74LS298, 74LS379, 74LS399, 74hc589, 74HCT594, CD4095BMS, CD4016, CD4026B, CD4029B, CD4089B, CD4099B, SN54170, MM74C923, LM3914
- **Additional digital ICs**: 74ls93, 74ls175, 74ls181, 74ls374, 74ls670, 74lv157, DM74ls173, sn74ls244, sn5470, 4024bc

### 🔀 Library Reorganization (July 2026)
- **PR #591**: Cleaned up misplaced subcircuits — moved `CA3020`, `LM108`, `LM3080`, `MC1496`, `NE556`, `TL03xA`, `UA702M` from a duplicate location into the canonical `library/SubcircuitLibrary/` path
- **Subcircuit files** from `SUBCKT/` directory moved to `library/SubcircuitLibrary/` (June 2026)

### 🔬 NGHDL — New Microwatt Example (June 2026)
- Added a **Microwatt NGHDL co-simulation example** in `nghdl/Example/` demonstrating mixed-signal simulation with the open-source Microwatt POWER ISA soft-core processor (via PR #569)

### 🐋 Docker — Build Fix (June 2026)
- Added `libreadline-dev` to the Dockerfile to resolve a build failure on newer Ubuntu base images

### 🛠️ Bug Fix — Workspace Newline (June 2026)
- Fixed workspace newline handling issue (PR #469)

---

## 📄 License

eSim is licensed under the **GNU General Public License v3.0**. See [LICENSE](LICENSE) for details.



<p align="center">
  <strong>Built with ❤️ by the <a href="https://www.fossee.in/">FOSSEE Team</a> at <a href="https://www.iitb.ac.in/">IIT Bombay</a></strong>
</p>

<p align="center">
  <a href="https://esim.fossee.in/">
    <img src="images/fosseeLogo.png" alt="FOSSEE Logo" width="200"/>
  </a>
  &nbsp;&nbsp;&nbsp;&nbsp;
  <a href="https://www.iitb.ac.in/">
    <img src="images/iitblogo.png" alt="IIT Bombay Logo" width="80"/>
  </a>
</p>

<p align="center">
  <sub>⭐ If you find eSim useful, consider giving it a star on GitHub!</sub>
</p>
