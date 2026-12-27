# eSim 2.6 Build 8 — Core SPICE development preview

Status, 14 December 2026: **Build 8 installation, installed integrity checks and both automated installed LaunchServices sessions passed within the restricted scope.** This is a restricted development candidate, not a complete upstream eSim release.

## Requirements

- Apple Silicon ARM64 Mac running **macOS 27.2 exactly**. Other macOS versions and Intel Macs are not qualified; the profile intentionally checks the qualified platform.
- Python 3.11.18, PyQt6 6.11.0, Qt 6.11.2, PyQt6-sip 13.13.0 and ngspice 47 are included. No Codex, Terminal command, developer Python or virtual environment is required to use the application.
- **KiCad 10.0.8 is an external prerequisite**, not included. Only the exact reviewed distribution is accepted. Without it, project/text work and the built-in preview remain usable; KiCad export and the export-to-simulation route stay disabled.

## Install and launch

1. Use `eSim-2.6-macOS-ARM64-Build8-UNSIGNED.pkg` with standard macOS Installer. The destination is `/Applications/eSim26Build8Development.app`; its receipt is `org.fossee.esim26.build8development.pkg`.
2. The installer is **unsigned and unnotarized**. The application has ad-hoc integrity signatures, not Developer ID signing. If macOS blocks it, stop and report the exact message. Do not disable Gatekeeper/SIP or strip quarantine attributes.
3. Open the application from Finder. Read the consent dialog and select **Start supervised session**. The session ends after at most **300 seconds**; save and exit normally before that limit.
4. The standard KiCad installation location is detected when it contains the verified toolset. Otherwise use **Locate external KiCad 10.0.8…** and paste the path to its `KiCad.app` (Finder’s Copy as Pathname can supply it). No system-wide KiCad installation is performed by this package.

## Supported test

Use the **Managed project workspace** and **Managed basic circuit workflow** panels, not unavailable upstream tools.

1. Create a managed project named **Divider**.
2. Create `review.txt`, type text and click **Save**. `.cir` files may also be edited as text; arbitrary user-written SPICE is not executable in this preview.
3. Click **Prepare reviewed Divider schematic**, then **View reviewed Divider (read-only)**. This is an in-app topology preview of the verified fixture, not the KiCad editor.
4. With verified KiCad available, select **DC sweep**, click **Export XML and prepare** once, then **Run prepared analysis** once.
5. The numerical table has six samples: input 0, 1, 2, 3, 4, 5 V; output 0, 0.5, 1, 1.5, 2, 2.5 V. Select input/output plot channels as desired.
6. Close/reopen the project to inspect saved text. On a later launch explicitly open **Divider** and select **Open saved Divider results**; no automatic project restoration occurs.
7. Exit using **File → Exit → Yes** and acknowledge the final session message. If unsaved text is present, use Save or Cancel intentionally; do not let the deadline substitute for normal shutdown.

Each consented session permits at most **one XML export (60 seconds)** and **one ngspice run (20 seconds)**. Do not repeat these operations in the same session. On an unexpected error, stop and preserve the diagnostic location shown by the application.

## Limits and qualification

- Schematic editing, schematic Save As, arbitrary schematic import/authoring, broad component/model/subcircuit libraries, NGHDL and other unqualified tools remain disabled.
- Only the reviewed primitive Divider DC sweep is enabled. General OP/AC/transient/RLC simulation is not a supported GUI feature of this candidate.
- Managed projects/settings are private to `~/Library/Application Support/eSim26Build8Development`; personal projects are not automatically opened or migrated. This application-level boundary is not an OS sandbox against hostile native code.
- KiCad emitted nonfatal Fontconfig configuration warnings during the qualified export. Font fallback warnings from earlier Qt qualification remain documented; do not interpret this as broad font/model/plugin qualification.
- Frozen tests: **57 + 32 = 89 checks passed**, real XML export and simulation exited 0, six numerical samples matched theory with maximum deviation **0 V**, both application sessions exited normally.
- **528 portable regression tests passed.** Package payload/BOM verification passed for **1,141 entries**, including 570 AppleDouble metadata records.
- Build 8 installation and installed integrity checks passed. Automated installed LaunchServices sessions passed **57 + 32 checks**, with real parent/worker/Qt exit codes 0 and no matching crashes. Literal manual Finder double-click, manual consent and the KiCad-location dialog were not independently qualified in these automated sessions.
- Six nonfatal macOS text-input-service diagnostics appeared during installed typing; exact typed content, saving and all functional checks passed. KiCad Fontconfig warnings remain recorded.

## Installer identity

Filename: `eSim-2.6-macOS-ARM64-Build8-UNSIGNED.pkg`\
Size: **49,965,514 bytes**\
Version/build: **2.6.0 / 8**\
SHA-256:

```text
4cf7adc8e743b49f121cce5e8ef7ea55926efd28e408511e69b4f3849d7002aa
```

Licenses/notices and corresponding application source, ngspice source and its portable build recipe accompany the application. Keep private runtime logs, authorizations, machine configuration and development workspaces out of any shared folder.

## Source contribution / developer instructions

This source contribution is a development preview, not a clean-checkout application builder. Historical MacOS/src and the old build_esim.sh/eSim.spec/create_pkg.sh remain unchanged and must not be advertised as the Build 8 build command. The standalone hook-free constructor does not yet contain the complete local metadata/privacy-preserving packaging wrapper.

For portable synthetic tests from repository root, with an existing Python 3.11 interpreter:

```sh
mkdir -p MacOS/.migration-work
PYTHONDONTWRITEBYTECODE=1 PYTHONPATH="$PWD/MacOS:$PWD" python3.11 -B -m unittest discover -s MacOS/tests -p 'test_*.py'
```

The final101-file proposal passed528 tests with Qt imports and real subprocess.Popen blocked. No private package, original development folder or retained authorization is required. Focused tests need the same scratch directory and import path setup. Windows and other host test matrices have not been established by this Mac-only review.

The exact Build 8 artifact has separate frozen and installed qualification; that evidence is not proof that this proposed checkout recreates it. Integrate the existing reviewed source/resource assembly, dependency locks and portable ngspice recipe, PyInstaller spec, metadata-preserving payload and distribution-container steps before claiming an end-to-end reproducible build. Do not install dependencies or run native tools through an undocumented fallback.

The source/resource inventory is a limited pinned subset. Apply0002 only against its stated2.6 baseline after review; it is not an automatic patch series following0001 and must not be applied to historical MacOS/src. Full-source staging remains blocked by97 collision groups and two gitlinks. Schematic editing/SaveAs remain disabled.

Public binary dependency licensing/source obligations need a complete version-specific review beyond the retained notices. The source PR includes no third-party binary dependencies or archives. Static lint still has17 unused-import warnings, with zero undefined-name reports; code cleanup is a separate reviewed follow-up.
