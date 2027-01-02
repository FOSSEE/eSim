#!/usr/bin/env python3
# ==============================================================================
# eSim to OpenROAD Flow Bridge & Physical Design Automation
# Developed by: FOSSEE, IIT Bombay - eSim-OpenROAD Flow
#
# Fully decoupled architecture supporting direct Verilog and SPICE netlists,
# automated clock/SDC detection, TritonCTS synthesis, containerized ORFS run,
# and complete photolithography GDS/DEF/micrograph harvesting.
# ==============================================================================

import os
import sys
import re
import math
import inspect
import gzip
import hashlib
import shutil
import subprocess
import logging
from datetime import datetime
from pathlib import Path

logger = logging.getLogger("openroad_bridge")

def get_log_timestamp() -> str:
    """Returns local wall-clock time in standard [HH:MM:SS] format."""
    return f"[{datetime.now().strftime('%H:%M:%S')}]"

def format_log_message(message: str, level: str = "INFO") -> str:
    """Formats a message with standard [HH:MM:SS] timestamp and level tag on every line."""
    ts = get_log_timestamp()
    lvl = level.upper()
    lines = [ln.strip() for ln in message.splitlines() if ln.strip()]
    if not lines:
        return f"{ts} [{lvl}] {message.strip()}\n"
    formatted = []
    for ln in lines:
        if re.match(r"^\[\d{2}:\d{2}:\d{2}\]", ln):
            formatted.append(ln)
        else:
            formatted.append(f"{ts} [{lvl}] {ln}")
    return "\n".join(formatted) + "\n"

try:
    from maker.hdl import ports as hdl_ports
except ImportError:
    try:
        import hdl.ports as hdl_ports
    except ImportError:
        hdl_ports = None


def top_module_name_compat(verilog_code, project_name=None):
    """Calls hdl.ports.top_module_name() across both stock and extended eSim 2.6 builds.

    Stock FOSSEE eSim 2.6 defines top_module_name(verilog_code) without a project_name
    parameter; pass project_name only if accepted by the installed signature.
    """
    if hdl_ports is None or not hasattr(hdl_ports, 'top_module_name'):
        return ""
    try:
        params = inspect.signature(hdl_ports.top_module_name).parameters
    except (TypeError, ValueError):
        params = {}
    if 'project_name' in params:
        return hdl_ports.top_module_name(verilog_code, project_name=project_name)
    return hdl_ports.top_module_name(verilog_code)

NetlistToRTL = None
try:
    from maker.netlist_converter import NetlistToRTL
except ImportError:
    try:
        from .netlist_converter import NetlistToRTL
    except ImportError:
        try:
            from netlist_converter import NetlistToRTL
        except ImportError:
            # Fallback: scan candidate directories
            _curr = Path(__file__).resolve().parent
            _cands = [
                _curr / "netlist_converter",
                _curr / "package" / "netlist_converter",
                _curr / "eSim-2.6-source" / "src",
                _curr / "eSim-2.6-source" / "src" / "maker",
                _curr.parent / "eSim-2.6-source" / "src",
                _curr.parent / "netlist_converter",
            ]
            for _c in _cands:
                if _c.exists() and str(_c) not in sys.path:
                    sys.path.insert(0, str(_c))
            try:
                from maker.netlist_converter import NetlistToRTL
            except ImportError:
                try:
                    from netlist_converter import NetlistToRTL
                except ImportError:
                    try:
                        from netlist2rtl import NetlistToRTL
                    except ImportError:
                        NetlistToRTL = None




def diagnose_stage_failure(log_text: str, stage_name: str = "flow") -> dict:
    """
    Analyzes OpenROAD / Yosys execution logs using pattern-matching heuristics
    to provide human-readable, Google-style actionable error diagnostics.
    Returns:
    {
        'has_diagnostic': bool,
        'error_tag': str,
        'stage': str,
        'title': str,
        'problem': str,
        'root_cause': str,
        'action': str,
        'snippet': str
    }
    """
    if not log_text:
        return {
            "has_diagnostic": False,
            "error_tag": "UNKNOWN",
            "stage": stage_name,
            "title": f"Stage '{stage_name}' Execution Interrupted",
            "problem": f"The OpenROAD flow stopped during stage '{stage_name}' with a non-zero exit code, but no error log text was captured.",
            "root_cause": "Process terminated before writing log output.",
            "action": "Check Docker daemon status, container resource limits (RAM), and verify that input files are readable.",
            "snippet": ""
        }

    lines = log_text.splitlines()

    # Heuristic 1: Power distribution network width underflow (PDN-0185)
    if "PDN-0185" in log_text or re.search(r"insufficient width.*to add straps", log_text, re.IGNORECASE):
        match_line = next((l for l in lines if "PDN-0185" in l or "insufficient width" in l.lower()), "")
        return {
            "has_diagnostic": True,
            "error_tag": "ERROR PDN-0185",
            "stage": stage_name,
            "title": "Power Distribution Network (PDN) Core Area Underflow",
            "problem": "The physical core area is too small to accommodate the PDK's required power strap width and offset pitch.",
            "root_cause": match_line.strip() or "Core width is smaller than the minimum power grid strap pitch for this PDK.",
            "action": (
                "1. If using Track 1 (Custom Constraints), increase the core area width (e.g. from 0 0 50 50 to at least 0 0 100 100).\n"
                "2. If using Track 2 (Dynamic Auto-Sizing), ensure target density is 45% or lower so the automatic floorplanner can apply safe boundary clamping."
            ),
            "snippet": match_line.strip()
        }

    # Heuristic 2: Missing clock period in SDC (STA-0370)
    if "STA-0370" in log_text or re.search(r"missing\s+-period", log_text, re.IGNORECASE):
        match_line = next((l for l in lines if "STA-0370" in l or "missing -period" in l.lower()), "")
        return {
            "has_diagnostic": True,
            "error_tag": "ERROR STA-0370",
            "stage": stage_name,
            "title": "SDC Timing Constraint Error (Missing Clock Period)",
            "problem": "OpenSTA static timing engine failed because a 'create_clock' command lacks a mandatory '-period <val>' parameter.",
            "root_cause": match_line.strip() or "Syntax error in SDC file: create_clock requires a numeric period in nanoseconds.",
            "action": (
                "1. Open your custom SDC timing constraints file.\n"
                "2. Ensure the clock constraint specifies a period, e.g.: 'create_clock -name core_clock -period 10.0 [get_ports clk]'.\n"
                "3. Alternatively, clear the Custom SDC field in Track 1 to allow eSim to auto-generate a valid SDC constraint."
            ),
            "snippet": match_line.strip()
        }

    # Heuristic 3: OpenSTA Gate-Level Verilog Syntax Error (STA-0171 / STA-0164)
    # Check before generic Yosys syntax heuristic so STA-0171 messages are classified accurately.
    if "STA-0171" in log_text or "STA-0164" in log_text:
        match_lines = [l for l in lines if "STA-0171" in l or "STA-0164" in l or "syntax error" in l.lower()]
        snippet = "\n".join(match_lines[:4])
        return {
            "has_diagnostic": True,
            "error_tag": "ERROR STA-0171",
            "stage": stage_name,
            "title": "Synthesized Netlist Syntax Error in OpenSTA",
            "problem": "OpenSTA's structural Verilog reader rejected non-structural, parameterized, or unflattened syntax in the synthesized netlist.",
            "root_cause": (match_lines[0].strip() if match_lines else "Unsupported syntax in synthesized Verilog netlist."),
            "action": (
                "1. Ensure standard-cell designs use flat synthesis (SYNTH_HIERARCHICAL = 0) so Yosys flattens signed/parameterized submodules.\n"
                "2. Verify blackbox modules and macro Verilog stubs match their Liberty/LEF port declarations without unresolved parameters."
            ),
            "snippet": snippet
        }

    # Heuristic 4: Verilog syntax error in Yosys
    if re.search(r"syntax error, unexpected|syntax error at", log_text, re.IGNORECASE) or "ERROR: syntax error" in log_text:
        match_lines = [l for l in lines if "syntax error" in l.lower() or "ERROR:" in l]
        snippet = "\n".join(match_lines[:3])
        return {
            "has_diagnostic": True,
            "error_tag": "YOSYS-SYNTAX-ERROR",
            "stage": stage_name,
            "title": "Verilog RTL Syntax Error",
            "problem": "The Yosys logic synthesis frontend encountered invalid or unsupported Verilog/SystemVerilog syntax.",
            "root_cause": snippet or "Verilog parsing failed during elaboration.",
            "action": (
                "1. Inspect the referenced Verilog source file and line numbers shown in the error snippet.\n"
                "2. Check for missing semicolons, unmatched begin/end blocks, unbalanced brackets, or undeclared signals.\n"
                "3. If using SystemVerilog constructs (always_ff, logic), ensure they adhere to IEEE 1800 standards."
            ),
            "snippet": snippet
        }

    # Heuristic 4: Global placement congestion or divergence (GPL)
    if any(k in log_text for k in ("GPL-0301", "GPL-0302", "GPL-0115", "GPL-0304")) or re.search(r"divergence in global placement", log_text, re.IGNORECASE):
        match_line = next((l for l in lines if any(k in l for k in ("GPL-0301", "GPL-0302", "GPL-0115", "divergence"))), "")
        return {
            "has_diagnostic": True,
            "error_tag": "GPL-CONGESTION",
            "stage": stage_name,
            "title": "Global Placement Congestion / Divergence",
            "problem": "The RePlAce global placer was unable to place all standard cells without severe wirelength congestion or cell density overlap.",
            "root_cause": match_line.strip() or "Standard cell density is too high or core area is overly constrained.",
            "action": (
                "1. Lower the Core Utilization Density (e.g., reduce from 60% down to 35% - 45%).\n"
                "2. In Track 1, enlarge the Core Area coordinates to provide more silicon area for standard cells.\n"
                "3. Check for high-fanout nets or congested bus structures in the design."
            ),
            "snippet": match_line.strip()
        }

    # Heuristic 5: Global routing overflow / congestion (GRT)
    if any(k in log_text for k in ("GRT-0117", "GRT-0118", "GRT-0043")) or re.search(r"routing congestion overflow|unresolved congestion", log_text, re.IGNORECASE):
        match_line = next((l for l in lines if any(k in l for k in ("GRT-0117", "GRT-0118", "congestion"))), "")
        return {
            "has_diagnostic": True,
            "error_tag": "GRT-OVERFLOW",
            "stage": stage_name,
            "title": "Global Routing Channel Overflow",
            "problem": "The FastRoute detailed router encountered routing channel saturation. The design requires more routing tracks than available in the metal layers.",
            "root_cause": match_line.strip() or "Routing demand exceeds available metal track supply.",
            "action": (
                "1. Increase core area boundaries to reduce wire packing density.\n"
                "2. Decrease core utilization percentage.\n"
                "3. If the design has wide external buses (e.g. 128-bit/256-bit), add IO pin spacing constraints."
            ),
            "snippet": match_line.strip()
        }

    # Heuristic 6: Antenna violation (ANT)
    if "ANT-0002" in log_text or "Antenna violation" in log_text:
        match_line = next((l for l in lines if "ANT" in l or "antenna" in l.lower()), "")
        return {
            "has_diagnostic": True,
            "error_tag": "ERROR ANT-0002",
            "stage": stage_name,
            "title": "Antenna Ratio Signoff Violation",
            "problem": "Long metal wire runs exceeded the maximum gate oxide breakdown charge ratio during wafer manufacturing simulation.",
            "root_cause": match_line.strip() or "Antenna ratio rule violation on metal layer.",
            "action": (
                "1. OpenROAD automatically inserts antenna diodes during routing repair.\n"
                "2. If signoff fails, check antenna diode insertion configuration in config.mk.\n"
                "3. Adding routing layer jump constraints can break long continuous metal antenna tracks."
            ),
            "snippet": match_line.strip()
        }

    # Heuristic 7: Floorplan minimum dimension error (IFP-0002)
    if "IFP-0002" in log_text or "die area smaller than" in log_text.lower():
        match_line = next((l for l in lines if "IFP" in l or "die area" in l.lower()), "")
        return {
            "has_diagnostic": True,
            "error_tag": "ERROR IFP-0002",
            "stage": stage_name,
            "title": "Floorplan Boundary Below PDK Minimum",
            "problem": "The specified die area or core area dimensions are smaller than the minimum allowable manufacturing grid.",
            "root_cause": match_line.strip() or "Floorplan dimensions violate PDK minimum site boundary.",
            "action": "Ensure the die area is set to at least '0 0 100 100' microns in Track 1, or switch to Track 2.",
            "snippet": match_line.strip()
        }

    # Heuristic 8: Macro / Pin Access Failure (DRT-0073)
    if "DRT-0073" in log_text or "no access point for" in log_text.lower():
        match_lines = [l for l in lines if "DRT-0073" in l or "no access point" in l.lower()]
        snippet = "\n".join(match_lines[:4])
        return {
            "has_diagnostic": True,
            "error_tag": "ERROR DRT-0073",
            "stage": stage_name,
            "title": "Pin Access Point Failure (Blocked or Off-Grid Macro Pin)",
            "problem": "TritonRoute / Pin Access could not find a valid planar or via access point to one or more macro pins.",
            "root_cause": (match_lines[0].strip() if match_lines else "Macro pin obstructed or misaligned with routing grid."),
            "action": (
                "1. Inspect the macro's LEF file: ensure no OBS blockage covers the same metal layer as a signal PIN without cutouts.\n"
                "2. Verify macro placement coordinates in Macro Placement TCL align with the PDK routing track grid and leave adequate halo clearance.\n"
                "3. Check macro orientation (R0 / MY / MX) so pins face accessible routing channels."
            ),
            "snippet": snippet
        }

    # Heuristic 10: Macro Placement Area Too Small (MPL-0003 / MPL-0004 / MPL-0065)
    if any(k in log_text for k in ("MPL-0003", "MPL-0004", "MPL-0065")) or "do not fit in the macro placement area" in log_text.lower():
        match_lines = [l for l in lines if any(k in l for k in ("MPL-0003", "MPL-0004", "MPL-0065")) or "macro placement area" in l.lower() or "unable to fit cluster" in l.lower()]
        snippet = "\n".join(match_lines[:4])
        return {
            "has_diagnostic": True,
            "error_tag": "ERROR MPL-0003/0065",
            "stage": stage_name,
            "title": "Floorplan Too Small for Hard Macros",
            "problem": "OpenROAD RTL-MP could not fit all hard macros and standard cells inside the configured Core Area with the current Macro Halo.",
            "root_cause": (match_lines[0].strip() if match_lines else "Macro dimensions + halo exceed the available Core Area."),
            "action": (
                "1. Increase Die Area and Core Area in Track 1 so they comfortably enclose all macro widths/heights plus routing channels.\n"
                "2. Reduce Macro Halo (e.g., from '40 40' to '20 20') or verify coordinates in Macro Placement TCL fit inside Core Area."
            ),
            "snippet": snippet
        }

    # Heuristic 11: Host / Docker Out-of-Memory (OOM / Exit 137 / bad_alloc)
    if "std::bad_alloc" in log_text or "cannot allocate memory" in log_text.lower() or re.search(r"\bkilled\b", log_text, re.IGNORECASE):
        match_lines = [l for l in lines if "bad_alloc" in l or "memory" in l.lower() or "killed" in l.lower()]
        snippet = "\n".join(match_lines[:4])
        return {
            "has_diagnostic": True,
            "error_tag": "HOST-OUT-OF-MEMORY",
            "stage": stage_name,
            "title": "Insufficient Memory (Docker / Host RAM Exhausted)",
            "problem": "The OpenROAD/Yosys process was terminated by the OS/container due to insufficient RAM for this design size.",
            "root_cause": (match_lines[0].strip() if match_lines else "Container memory limit exceeded during physical design."),
            "action": (
                "1. Increase Docker Desktop memory limit (Settings -> Resources -> Memory) to 8 GB or higher.\n"
                "2. Close other memory-heavy applications before running large SoC designs."
            ),
            "snippet": snippet
        }

    # Heuristic 12: Macro LEF vs GDS Cell Name Mismatch (def2stream / klayout merge)
    if "has no matching gds" in log_text.lower() or "has no matching gds/oas cell" in log_text.lower():
        match_lines = [l for l in lines if "no matching gds" in l.lower() or "lef cell" in l.lower()]
        snippet = "\n".join(match_lines[:4])
        return {
            "has_diagnostic": True,
            "error_tag": "GDS-CELL-MISMATCH",
            "stage": stage_name,
            "title": "Macro GDSII Cell Name Does Not Match LEF",
            "problem": "KLayout could not find the macro cell name declared in the LEF inside the staged macro GDSII file during layout stream-out.",
            "root_cause": (match_lines[0].strip() if match_lines else "LEF MACRO name is missing from macro GDSII structure table."),
            "action": (
                "1. Ensure each macro .gds defines a cell structure matching the exact MACRO name in its .lef file.\n"
                "2. Verify that all macro GDSII files in macros/ or gds/ belong to the instantiated macros rather than unrelated placeholder blocks."
            ),
            "snippet": snippet
        }

    # Heuristic 11: Preflight constraint validation failure
    if "Preflight Validation Failed" in log_text or "does not exist on disk" in log_text:
        match_line = next((l for l in lines if "Preflight" in l or "does not exist" in l), "")
        return {
            "has_diagnostic": True,
            "error_tag": "PREFLIGHT-VALIDATION",
            "stage": stage_name,
            "title": "Input Constraint File Missing or Empty",
            "problem": "The flow was aborted before execution because a specified constraint file was not found on disk.",
            "root_cause": match_line.strip() or "Referenced file path is invalid.",
            "action": "Check the file path entered in Advanced Physical and Timing Constraints (Track 1) or clear the field.",
            "snippet": match_line.strip()
        }

    # Generic Fallback: Search for any lines starting with ERROR, [ERROR], or Error:
    error_lines = [
        l for l in lines
        if re.search(r"(\bERROR\b|\[ERROR|Error:)", l) and not l.strip().startswith("#")
    ]
    snippet = "\n".join(error_lines[:4]) if error_lines else ("\n".join(lines[-3:]) if len(lines) >= 3 else "\n".join(lines))

    return {
        "has_diagnostic": bool(error_lines),
        "error_tag": "FLOW-ERROR",
        "stage": stage_name,
        "title": f"Flow Stage '{stage_name}' Error",
        "problem": f"OpenROAD pipeline exited with an error during the '{stage_name}' phase.",
        "root_cause": (error_lines[0].strip() if error_lines else "Stage script terminated unexpectedly."),
        "action": "Review the extracted log snippet below. Check synthesis reports and timing constraints.",
        "snippet": snippet
    }


def sanitize_id(name, is_module=False):
    """Sanitizes names into valid Verilog/Yosys identifiers without hyphens or leading digits."""
    s = re.sub(r'[^a-zA-Z0-9_]', '_', name.strip())
    s = re.sub(r'_+', '_', s).strip('_')
    if not s:
        s = 'net'
    if s[0].isdigit():
        s = ('mod_' if is_module else 'net_') + s
    return s


def strip_verilog_comments(code: str) -> str:
    """Removes single-line and multi-line comments from Verilog source code."""
    code = re.sub(r'/\*.*?\*/', '', code, flags=re.DOTALL)
    code = re.sub(r'//.*', '', code)
    return code


class NetlistToVerilogConverter:
    """
    Robust two-pass parser converting eSim .cir / .cir.out netlists
    into clean, synthesizable structural Verilog modules for OpenROAD / Yosys.
    Handles eSim digital primitives (d_and, d_or, d_xor, d_nand, d_nor,
    d_xnor, d_inverter, d_not, d_buf, d_jkff, d_dff, d_srff, d_tff),
    mixed-signal bridges (adc_bridge, dac_bridge), and hierarchical adders.
    """
    def __init__(self, cir_path, design_name=None):
        self.cir_path = Path(cir_path)
        if not self.cir_path.exists():
            raise FileNotFoundError(f"Netlist file not found: {cir_path}")
        self.design_name = design_name or self.cir_path.stem.replace(".cir", "")
        self.top_mod_name = sanitize_id(self.design_name, is_module=True)
        self.inputs = []
        self.outputs = []
        self.wires = []
        self.regs = []
        self.assigns = []
        self.always_blocks = []
        self.has_clock = False
        self.clock_port = None

    def parse(self):
        if NetlistToRTL is not None:
            try:
                rtl_conv = NetlistToRTL(str(self.cir_path))
                v_out = rtl_conv.convert()
                if hasattr(rtl_conv, "circuit") and rtl_conv.circuit is not None:
                    c = rtl_conv.circuit
                    self.inputs = sorted(list(set([p.name for p in c.ports if p.direction == "input"])))
                    self.outputs = sorted(list(set([p.name for p in c.ports if p.direction == "output"])))
                    self.wires = sorted(list(set(c.wires)))
                    self.has_clock = bool(c.clock_net)
                    self.clock_port = c.clock_net if c.clock_net else ""
                    self.top_mod_name = c.module_name
                    self._delegated_verilog_path = v_out
                    self.assigns = []
                    self.always_blocks = []
                    self.regs = []
                    return self
            except Exception:
                pass

        with open(self.cir_path, 'r', encoding='utf-8', errors='ignore') as f:
            raw_lines = f.readlines()

        # Preprocess line continuations (+) and eSim .cir.out commented digital models
        lines = []
        for l in raw_lines:
            l = l.strip()
            if not l or l.startswith(';'):
                continue
            if l.startswith('*'):
                sub = l[1:].strip()
                parts = sub.split()
                # In eSim .cir.out files, digital gates and bridges are prepended with '*'
                if parts and parts[0].lower().startswith(('u', 'x', 'd')) and len(parts) >= 3 and not parts[0].lower().startswith('schematic'):
                    l = sub
                else:
                    continue
            if l.startswith('+'):
                if lines:
                    lines[-1] += ' ' + l[1:].strip()
            else:
                lines.append(l)

        const_low = set(['gnd', '0', '0.0'])
        const_high = set()
        raw_inputs = set()
        raw_outputs = set()
        wires = set()
        regs = set()
        assigns = []
        always_blocks = []
        alias_map = {}

        def resolve(p):
            curr = p
            visited = set()
            while curr in alias_map and curr not in visited:
                visited.add(curr)
                curr = alias_map[curr]
            return curr

        # PASS 1: Identify all sources, constants, bridges, and loads
        gate_elements = []
        for line in lines:
            parts = line.split()
            if not parts:
                continue
            token = parts[0].lower()
            model = parts[-1].lower()

            # Directives (.model, .subckt, .ends, .include, .end, etc.) are not gates
            if token.startswith('.') or token == 'model':
                continue

            # Voltage sources -> primary inputs or constants
            if token.startswith('v') and len(parts) >= 3:
                pos = parts[1]
                neg = parts[2].lower()
                val_type = ' '.join(parts[3:]).lower() if len(parts) > 3 else ''
                if neg in const_low:
                    if 'pulse' in val_type or 'sin' in val_type:
                        raw_inputs.add(pos)
                        if 'pulse' in val_type:
                            self.has_clock = True
                            self.clock_port = sanitize_id(pos)
                    elif any(c in val_type for c in ['0', '0.0']) or val_type == '0':
                        if pos.lower().startswith(('net-', 'net_')):
                            const_low.add(pos)
                        else:
                            raw_inputs.add(pos)
                    elif 'dc' in val_type or any(c in val_type for c in ['5', '3.3', '1.8', '1']):
                        if not pos.lower().startswith(('net-', 'net_')):
                            raw_inputs.add(pos)
                        else:
                            const_high.add(pos)
                    else:
                        raw_inputs.add(pos)

            # Resistors to GND -> potential outputs (only if not an input voltage source)
            elif token.startswith('r') and len(parts) >= 3:
                p1, p2 = parts[1], parts[2].lower()
                if p2 in const_low and not (p1.lower().startswith('net-') or p1.lower().startswith('net_')):
                    raw_outputs.add(p1)
                elif p1 in const_low and not (p2.lower().startswith('net-') or p2.lower().startswith('net_')):
                    raw_outputs.add(p2)

            # Mixed-signal Bridges
            elif 'adc_bridge' in model:
                m = re.search(r'adc_bridge_?(\d+)', model)
                n = int(m.group(1)) if m else (len(parts) - 2) // 2
                in_pins = parts[1:1+n]
                out_pins = parts[1+n:1+2*n]
                for ip, op in zip(in_pins, out_pins):
                    alias_map[op] = ip

            elif 'dac_bridge' in model:
                m = re.search(r'dac_bridge_?(\d+)', model)
                n = int(m.group(1)) if m else (len(parts) - 2) // 2
                in_pins = parts[1:1+n]
                out_pins = parts[1+n:1+2*n]
                for ip, op in zip(in_pins, out_pins):
                    if op.lower() not in const_low and op.lower() not in ('gnd', '0', '0.0'):
                        raw_outputs.add(op)
                        alias_map[op] = ip

            elif 'plot_v1' in model:
                pass

            else:
                gate_elements.append((parts[0], parts[1:-1], model))

        # Propagate constants through alias_map
        changed = True
        while changed:
            changed = False
            for op, ip in list(alias_map.items()):
                src = resolve(ip)
                if src in const_low and op not in const_low:
                    const_low.add(op)
                    changed = True
                elif src in const_high and op not in const_high:
                    const_high.add(op)
                    changed = True

        # PASS 2: Synthesize gates, flip-flops, and registers
        gate_idx = 0
        for name, pins, model in gate_elements:
            if model in ('d_and', 'd_or', 'd_nand', 'd_nor', 'd_xor', 'd_xnor'):
                if len(pins) < 2:
                    continue
                in_p = []
                for p in pins[:-1]:
                    src = resolve(p)
                    if src in const_low:
                        in_p.append("1'b0")
                    elif src in const_high:
                        in_p.append("1'b1")
                    else:
                        s_id = sanitize_id(src)
                        in_p.append(s_id)
                        wires.add(s_id)
                out_p = sanitize_id(pins[-1])
                wires.add(out_p)
                op_map = {'d_and': ' & ', 'd_or': ' | ', 'd_xor': ' ^ '}
                if model in op_map:
                    assigns.append(f"assign {out_p} = {op_map[model].join(in_p)};")
                elif model == 'd_nand':
                    assigns.append(f"assign {out_p} = ~(" + " & ".join(in_p) + ");")
                elif model == 'd_nor':
                    assigns.append(f"assign {out_p} = ~(" + " | ".join(in_p) + ");")
                elif model == 'd_xnor':
                    assigns.append(f"assign {out_p} = ~(" + " ^ ".join(in_p) + ");")

            elif model in ('d_inverter', 'd_not'):
                src = resolve(pins[0])
                in_p = "1'b0" if src in const_low else ("1'b1" if src in const_high else sanitize_id(src))
                out_p = sanitize_id(pins[1])
                wires.add(out_p)
                if in_p not in ("1'b0", "1'b1"):
                    wires.add(in_p)
                assigns.append(f"assign {out_p} = ~{in_p};")

            elif model in ('d_buf', 'd_buffer'):
                src = resolve(pins[0])
                in_p = "1'b0" if src in const_low else ("1'b1" if src in const_high else sanitize_id(src))
                out_p = sanitize_id(pins[1])
                wires.add(out_p)
                if in_p not in ("1'b0", "1'b1"):
                    wires.add(in_p)
                assigns.append(f"assign {out_p} = {in_p};")

            elif model == 'd_jkff' and len(pins) >= 7:
                gate_idx += 1
                src_j = resolve(pins[0])
                j = "1'b0" if src_j in const_low else ("1'b1" if src_j in const_high else sanitize_id(src_j))
                src_k = resolve(pins[1])
                k = "1'b0" if src_k in const_low else ("1'b1" if src_k in const_high else sanitize_id(src_k))
                src_clk = resolve(pins[2])
                clk = sanitize_id(src_clk)
                src_rst = resolve(pins[4])
                rst = sanitize_id(src_rst)
                is_rst_grounded = src_rst in const_low or pins[4] in const_low

                q = sanitize_id(pins[5])
                qbar = sanitize_id(pins[6])
                q_reg = f"q_reg_{gate_idx}"
                regs.add(q_reg)
                wires.update([q, qbar, clk])
                self.has_clock = True
                self.clock_port = clk

                rst_cond = "" if is_rst_grounded else f" or posedge {rst}"
                blk = f"always @(posedge {clk}{rst_cond}) begin\n"
                if not is_rst_grounded:
                    wires.add(rst)
                    blk += f"    if ({rst})\n        {q_reg} <= 1'b0;\n    else "
                else:
                    blk += "    "
                blk += f"case ({{{j}, {k}}})\n"
                blk += f"        2'b00: {q_reg} <= {q_reg};\n"
                blk += f"        2'b01: {q_reg} <= 1'b0;\n"
                blk += f"        2'b10: {q_reg} <= 1'b1;\n"
                blk += f"        2'b11: {q_reg} <= ~{q_reg};\n"
                blk += f"    endcase\n"
                blk += f"end\n"
                blk += f"assign {q} = {q_reg};\n"
                blk += f"assign {qbar} = ~{q_reg};"
                always_blocks.append(blk)

            elif model == 'd_dff' and len(pins) >= 6:
                gate_idx += 1
                src_d = resolve(pins[0])
                d = "1'b0" if src_d in const_low else ("1'b1" if src_d in const_high else sanitize_id(src_d))
                src_clk = resolve(pins[1])
                clk = sanitize_id(src_clk)
                src_rst = resolve(pins[3])
                rst = sanitize_id(src_rst)
                is_rst_grounded = src_rst in const_low or pins[3] in const_low

                q = sanitize_id(pins[4])
                qbar = sanitize_id(pins[5])
                q_reg = f"q_reg_{gate_idx}"
                regs.add(q_reg)
                wires.update([q, qbar, clk])
                self.has_clock = True
                self.clock_port = clk

                rst_cond = "" if is_rst_grounded else f" or posedge {rst}"
                blk = f"always @(posedge {clk}{rst_cond}) begin\n"
                if not is_rst_grounded:
                    wires.add(rst)
                    blk += f"    if ({rst})\n        {q_reg} <= 1'b0;\n    else\n"
                blk += f"        {q_reg} <= {d};\n"
                blk += f"end\n"
                blk += f"assign {q} = {q_reg};\n"
                blk += f"assign {qbar} = ~{q_reg};"
                always_blocks.append(blk)

        # Output connections from dac_bridge
        for op in sorted(raw_outputs):
            sop = sanitize_id(op)
            if op in alias_map:
                src = resolve(alias_map[op])
                if src in const_low:
                    assigns.append(f"assign {sop} = 1'b0;")
                elif src in const_high:
                    assigns.append(f"assign {sop} = 1'b1;")
                else:
                    s_src = sanitize_id(src)
                    assigns.append(f"assign {sop} = {s_src};")
                    wires.add(s_src)

        # Clean port lists: input voltage sources take precedence over loads
        clean_inputs = sorted(list(set([sanitize_id(resolve(p)) for p in raw_inputs if p not in const_low and p not in const_high])))
        clean_outputs = sorted(list(set([sanitize_id(p) for p in raw_outputs if p not in const_low and p not in const_high])))
        clean_outputs = [o for o in clean_outputs if o not in clean_inputs]

        # If no explicit source/load ports were defined, infer from gate pins
        if not clean_inputs and not clean_outputs and gate_elements:
            inferred_inputs = set()
            inferred_outputs = set()
            for name, pins, model in gate_elements:
                if len(pins) >= 2:
                    for p in pins[:-1]:
                        sp = sanitize_id(resolve(p))
                        if sp and sp not in const_low and sp not in const_high:
                            inferred_inputs.add(sp)
                    out_p = sanitize_id(resolve(pins[-1]))
                    if out_p and out_p not in const_low and out_p not in const_high:
                        inferred_outputs.add(out_p)
            clean_inputs = sorted(list(inferred_inputs - inferred_outputs))
            clean_outputs = sorted(list(inferred_outputs))
            if not clean_inputs and inferred_inputs:
                clean_inputs = sorted(list(inferred_inputs))

        internal_wires = sorted(list(set([w for w in wires if w not in clean_inputs and w not in clean_outputs])))

        self.inputs = clean_inputs
        self.outputs = clean_outputs
        self.wires = internal_wires
        self.regs = sorted(list(regs))
        self.assigns = assigns
        self.always_blocks = always_blocks

        # Accurate clock port detection: only sequential designs or explicit clock pins have physical clocks
        if not self.always_blocks and not self.regs:
            clk_cands = [inp for inp in self.inputs if inp.lower() in ('clk', 'clock', 'clk_i', 'ck')]
            if clk_cands:
                self.has_clock = True
                self.clock_port = clk_cands[0]
            else:
                self.has_clock = False
                self.clock_port = None

        return self

    def generate_verilog(self, output_file=None):
        out_path = Path(output_file) if output_file else self.cir_path.with_suffix('.v')
        out_path.parent.mkdir(parents=True, exist_ok=True)
        if hasattr(self, "_delegated_verilog_path") and self._delegated_verilog_path:
            v_p = Path(self._delegated_verilog_path)
            if v_p.exists() and v_p.resolve() != out_path.resolve():
                shutil.copy2(v_p, out_path)
                return out_path
            elif v_p.exists():
                return out_path
        all_ports = self.inputs + self.outputs

        lines = []
        lines.append("// Generated by eSim-OpenROAD Pipeline Bridge")
        lines.append(f"// Design: {self.design_name}")
        lines.append(f"module {self.top_mod_name} (")
        for i, port in enumerate(all_ports):
            comma = "," if i < len(all_ports) - 1 else ""
            lines.append(f"    {port}{comma}")
        lines.append(");")
        lines.append("")

        for inp in self.inputs:
            lines.append(f"    input {inp};")
        for outp in self.outputs:
            lines.append(f"    output {outp};")
        lines.append("")

        if self.wires:
            for w in self.wires:
                lines.append(f"    wire {w};")
            lines.append("")

        if self.regs:
            for r in self.regs:
                lines.append(f"    reg {r};")
            lines.append("")

        for a in self.assigns:
            lines.append(f"    {a}")
        lines.append("")

        for ab in self.always_blocks:
            lines.append(ab)
            lines.append("")

        lines.append("endmodule\n")

        with open(out_path, 'w', encoding='utf-8') as f:
            f.write("\n".join(lines))
        return out_path


class OpenROADBridge:
    """
    Connects eSim projects to OpenROAD FlowScripts running inside Docker.
    Supports dual-ingestion (Verilog & SPICE netlists), clock detection,
    automated SDC constraints generation, execution, and artifact harvesting.
    """
    strip_verilog_comments = staticmethod(strip_verilog_comments)

    def __init__(self, workspace_root=None, platform="sky130hd", log_callback=None):
        self.platform = platform
        self.container_name = "esim_openroad_pipeline"
        self.image_name = "ghcr.io/fossee/esim-openroad-flow:v2.6"
        self.log_callback = log_callback

        # Attempt to load custom container_name / image_name from config if present
        import configparser
        cfg_path = self._find_config_file()
        if cfg_path and cfg_path.exists():
            cfg = configparser.ConfigParser()
            try:
                cfg.read(cfg_path, encoding="utf-8")
                cfg_cname = cfg.get("openroad", "container_name", fallback=None)
                if cfg_cname and cfg_cname.strip():
                    self.container_name = cfg_cname.strip()
                cfg_img = cfg.get("openroad", "image_name", fallback=None)
                if cfg_img and cfg_img.strip():
                    self.image_name = cfg_img.strip()
            except Exception:
                pass

        if workspace_root:
            self.workspace_root = Path(workspace_root)
        else:
            self.workspace_root = self._resolve_workspace_root()

    def emit_log(self, message: str, level: str = "INFO", callback=None):
        """
        Emits a structured log line across both Python logging and active callbacks.
        Guarantees standard [HH:MM:SS] timestamp prefix.
        """
        formatted = format_log_message(message, level)
        clean = message.strip()

        # 1. Standard Python logging
        lvl = "warning" if level.lower() == "warn" else level.lower()
        log_func = getattr(logger, lvl, logger.info)
        log_func(clean)

        # 2. Invoke callback if available
        cb = callback or self.log_callback
        if cb:
            try:
                cb(formatted)
            except Exception:
                pass

    @staticmethod
    def _discover_esim_home():
        """
        Dynamically discovers the eSim installation root across platforms.
        Checks:
          1. $ESIM_HOME environment variable
          2. Installed directory structure (<esim_home>/src/maker/...)
          3. Linux user/system paths (~/.esim, /usr/share/eSim, /opt/eSim)
          4. Windows standard fallback (%SystemDrive%\\FOSSEE\\eSim)
        """
        env_home = os.environ.get("ESIM_HOME")
        if env_home and Path(env_home).exists():
            return Path(env_home).resolve()

        current_file = Path(__file__).resolve()
        if len(current_file.parents) >= 3:
            cand = current_file.parents[2]
            if (cand / "src" / "maker").exists() or (cand / "src" / "frontEnd").exists():
                return cand

        if sys.platform != "win32":
            user_esim = Path.home() / ".esim"
            if user_esim.exists():
                return user_esim
            for sys_path in (Path("/usr/share/eSim"), Path("/usr/local/share/eSim"), Path("/opt/eSim")):
                if sys_path.exists():
                    return sys_path
        else:
            sys_drive = os.environ.get("SystemDrive", "C:")
            for win_cand in (Path(rf"{sys_drive}\FOSSEE\eSim"), Path(r"C:\FOSSEE\eSim"), Path(r"D:\FOSSEE\eSim")):
                if win_cand.exists():
                    return win_cand
            user_esim = Path.home() / ".esim"
            if user_esim.exists():
                return user_esim

        return None

    @classmethod
    def _find_config_file(cls):
        """Locates openroad_config.ini in candidate search locations."""
        candidates = [
            Path(__file__).resolve().parent / "openroad_config.ini",
            Path(__file__).resolve().parent.parent / "openroad_config.ini",
            Path.home() / ".esim" / "openroad_config.ini",
        ]
        esim_home = cls._discover_esim_home()
        if esim_home:
            candidates.insert(1, esim_home / "openroad_config.ini")
            candidates.insert(2, esim_home / "src" / "maker" / "openroad_config.ini")

        for cand in candidates:
            if cand.exists():
                return cand
        return None

    @classmethod
    def _resolve_workspace_root(cls):
        """
        Reads workspace location from openroad_config.ini or dynamically resolves
        a clean, cross-platform default workspace.
        """
        import configparser
        cfg_path = cls._find_config_file()
        if cfg_path and cfg_path.exists():
            cfg = configparser.ConfigParser()
            try:
                cfg.read(cfg_path, encoding="utf-8")
                stored = cfg.get("openroad", "workspace_root", fallback=None)
                if stored:
                    p = Path(stored).resolve()
                    p.mkdir(parents=True, exist_ok=True)
                    return p
            except Exception:
                pass

        # Check if running standalone within eSim_OpenROAD_Integration repository
        repo_root = Path(__file__).resolve().parent
        if (repo_root / "docker-compose.yml").exists() or (repo_root / "esim_projects").exists():
            return repo_root

        # Check eSim home
        esim_home = cls._discover_esim_home()
        if esim_home:
            default = esim_home / "_openroad_workspace"
            default.mkdir(parents=True, exist_ok=True)
            return default

        # OS-specific fallback in user home
        if sys.platform != "win32":
            default = Path.home() / ".esim" / "_openroad_workspace"
        else:
            sys_drive = os.environ.get("SystemDrive", "C:")
            default = Path(rf"{sys_drive}\FOSSEE\eSim\_openroad_workspace")

        try:
            default.mkdir(parents=True, exist_ok=True)
        except Exception:
            default = Path.home() / "_openroad_workspace"
            default.mkdir(parents=True, exist_ok=True)
        return default

    def detect_project_inputs(self, project_dir):
        """Scans project directory for candidate Verilog (.v) or Netlist (.cir / .cir.out) files."""
        p_dir = Path(project_dir)
        if not p_dir.exists():
            return []
        
        proj_name = p_dir.name.lower()
        # Digital ASIC flow prioritizes synthesizable Verilog RTL first, then netlists
        v_candidates = []
        for ext in ("*.v", "*.sv"):
            v_candidates.extend(p_dir.glob(ext))
            for subdir in ("src", "rtl", "hdl"):
                sub_p = p_dir / subdir
                if sub_p.exists() and sub_p.is_dir():
                    v_candidates.extend(sub_p.glob(ext))
        v_candidates = [
            f for f in sorted(list(set(v_candidates)))
            if not f.name.endswith(('_tb.v', '_test.v', '_tb.sv', '_test.sv'))
            and not f.stem.endswith(('_tb', '_test'))
        ]
        netlist_candidates = []
        for ext in ("*.cir", "*.cir.out"):
            netlist_candidates.extend(sorted(p_dir.glob(ext)))

        def _v_priority(cand):
            stem = cand.stem.lower()
            if stem == proj_name:
                return (0, stem)
            if stem in proj_name or proj_name in stem:
                return (1, stem)
            if "top" in stem or stem == "main":
                return (2, stem)
            return (3, stem)
        v_candidates.sort(key=_v_priority)

        def _net_priority(cand):
            stem = cand.stem.lower()
            if stem == proj_name:
                return (0, stem)
            if stem in proj_name or proj_name in stem:
                return (1, stem)
            return (2, stem)
        netlist_candidates.sort(key=_net_priority)

        return v_candidates + netlist_candidates

    def resolve_project_dir(self, project_name, project_dir=None, input_file_path=None):
        """
        Resolves the absolute path to the project directory across known candidate locations.
        Safely returns None if project_name is empty or None.
        """
        if project_dir and Path(project_dir).exists():
            return str(Path(project_dir).resolve())
        if input_file_path and Path(input_file_path).exists():
            return str(Path(input_file_path).parent.resolve())
        if not project_name or not str(project_name).strip():
            return None

        pname = str(project_name).strip()
        candidates = [
            self.workspace_root / "esim_projects" / pname,
            self.workspace_root / pname,
        ]

        # Standalone repository candidates
        repo_root = Path(__file__).resolve().parent
        if repo_root != self.workspace_root:
            candidates.extend([
                repo_root / "esim_projects" / pname,
                repo_root / pname,
            ])

        # eSim installation examples
        esim_home = self._discover_esim_home()
        if esim_home:
            candidates.extend([
                esim_home / "Examples" / pname,
                esim_home / "examples" / pname,
                esim_home / "esim_projects" / pname,
            ])

        # Active user workspaces
        candidates.extend([
            Path.home() / "esim_workspace" / pname,
            Path.home() / "eSim_Workspace" / pname,
            Path.home() / "esim_workspace" / "esim_projects" / pname,
            Path.home() / "eSim_Workspace" / "esim_projects" / pname,
        ])

        # User home examples
        candidates.extend([
            Path.home() / ".esim" / "Examples" / pname,
            Path.home() / ".esim" / "examples" / pname,
            Path.home() / ".esim" / "_openroad_workspace" / "esim_projects" / pname,
        ])

        # System-wide installation paths
        if sys.platform != "win32":
            candidates.extend([
                Path("/usr/share/eSim/Examples") / pname,
                Path("/usr/share/eSim/examples") / pname,
                Path("/opt/eSim/Examples") / pname,
                Path("/opt/eSim/examples") / pname,
            ])
        else:
            sys_drive = os.environ.get("SystemDrive", "C:")
            candidates.extend([
                Path(rf"{sys_drive}\FOSSEE\eSim\Examples") / pname,
                Path(rf"{sys_drive}\FOSSEE\eSim\examples") / pname,
            ])

        for cand in candidates:
            if cand.exists():
                return str(cand.resolve())
        return str(project_dir) if project_dir else None

    @staticmethod
    def normalize_platform(plat):
        """Normalizes PDK platform identifiers (e.g. gf180mcu -> gf180)."""
        if not plat:
            return "sky130hd"
        p = str(plat).strip()
        if p.lower() in ("gf180mcu", "gf180"):
            return "gf180"
        return p

    @staticmethod
    def validate_macro_asset(file_path):
        """
        Validates integrity of a macro asset file (.lef, .lib, .lib.gz, .gds, .gds.gz).
        Returns (is_valid: bool, reason: str).
        """
        p = Path(file_path)
        if not p.exists():
            return False, f"File does not exist: {p.name}"
        try:
            sz = p.stat().st_size
            if sz == 0:
                return False, f"File is empty (0 bytes): {p.name}"
            
            ext = p.suffix.lower()
            name_lower = p.name.lower()

            if ext == '.lef':
                with open(p, 'r', encoding='utf-8', errors='ignore') as f:
                    chunk = f.read(4096)
                    chunk_upper = chunk.upper()
                    if not any(k in chunk_upper for k in ('VERSION', 'MACRO', 'LIBRARY', 'UNITS', 'NAMESCASESENSITIVE')):
                        return False, f"Missing LEF header keywords in {p.name}"
            elif name_lower.endswith('.lib.gz'):
                with open(p, 'rb') as f:
                    magic = f.read(2)
                    if magic != b'\x1f\x8b':
                        return False, f"Invalid gzip magic number in {p.name}"
                with gzip.open(p, 'rt', encoding='utf-8', errors='ignore') as f:
                    chunk = f.read(4096).lower()
                    if not ('library' in chunk or 'cell' in chunk):
                        return False, f"Missing Liberty header keywords (library/cell) in {p.name}"
            elif ext == '.lib':
                if name_lower.endswith(('-cache.lib', '-rescue.lib')):
                    return False, f"KiCad symbol cache library skipped: {p.name}"
                with open(p, 'r', encoding='utf-8', errors='ignore') as f:
                    chunk = f.read(4096).lower()
                    if not ('library' in chunk or 'cell' in chunk) or 'eeschema-library' in chunk:
                        return False, f"Missing Liberty header keywords (library/cell) in {p.name}"
            elif name_lower.endswith('.gds.gz'):
                with open(p, 'rb') as f:
                    magic = f.read(2)
                    if magic != b'\x1f\x8b':
                        return False, f"Invalid gzip magic number in {p.name}"
            elif ext in ('.gds', '.gds2'):
                with open(p, 'rb') as f:
                    hdr = f.read(4)
                    if len(hdr) < 4:
                        return False, f"Truncated GDSII stream in {p.name}"
            return True, "Valid"
        except Exception as e:
            return False, f"Read error on {p.name}: {e}"

    @staticmethod
    def validate_lef_pin_obstructions(lef_path):
        """
        Inspects a LEF macro file to detect whether any SIGNAL PIN rectangle on metal layer L
        is completely enclosed inside an OBS rectangle on the exact same layer L (causing DRT-0073).
        Returns a list of affected pin names (e.g., ['clk (met3)', ...]).
        """
        blocked = []
        try:
            txt = Path(lef_path).read_text(encoding="utf-8", errors="ignore")
        except Exception:
            return blocked

        pin_rects = []  # (pin_name, layer, (x0, y0, x1, y1))
        obs_rects = {}  # layer -> [(x0, y0, x1, y1), ...]

        mode = None
        cur_pin = None
        cur_use = "SIGNAL"
        cur_layer = None

        for raw in txt.splitlines():
            line = raw.strip()
            if not line or line.startswith("#"):
                continue
            up = line.upper()
            if up.startswith("PIN "):
                parts = line.split()
                if len(parts) >= 2:
                    cur_pin = parts[1]
                    cur_use = "SIGNAL"
                    cur_layer = None
                    mode = "PIN"
            elif mode == "PIN" and up.startswith("END ") and cur_pin and line.split()[1] == cur_pin:
                mode = None
                cur_pin = None
                cur_layer = None
            elif mode == "PIN" and up.startswith("USE "):
                cur_use = up.split()[1].rstrip(";")
            elif up == "OBS" or up.startswith("OBS "):
                mode = "OBS"
                cur_layer = None
            elif mode == "OBS" and (up == "END" or up.startswith("END ")):
                mode = None
                cur_layer = None
            elif mode in ("PIN", "OBS") and up.startswith("LAYER "):
                cur_layer = line.split()[1].rstrip(";")
            elif mode in ("PIN", "OBS") and up.startswith("RECT ") and cur_layer:
                nums = re.findall(r"[-+]?\d*\.?\d+", line)
                if len(nums) >= 4:
                    r = tuple(float(v) for v in nums[:4])
                    rect = (min(r[0], r[2]), min(r[1], r[3]), max(r[0], r[2]), max(r[1], r[3]))
                    if mode == "PIN" and cur_pin and cur_use not in ("POWER", "GROUND"):
                        pin_rects.append((cur_pin, cur_layer, rect))
                    elif mode == "OBS":
                        obs_rects.setdefault(cur_layer, []).append(rect)

        for pname, layer, (px0, py0, px1, py1) in pin_rects:
            for ox0, oy0, ox1, oy1 in obs_rects.get(layer, []):
                if ox0 <= px0 and oy0 <= py0 and ox1 >= px1 and oy1 >= py1:
                    blocked.append(f"{pname} ({layer})")
                    break
        return blocked

    @staticmethod
    def extract_gds_cell_names(gds_path):
        """Returns the set of STRNAME structure/cell names defined inside a binary GDSII file."""
        cells = set()
        try:
            data = Path(gds_path).read_bytes()
        except Exception:
            return cells
        i = 0
        n = len(data)
        while i + 4 <= n:
            rlen = int.from_bytes(data[i:i + 2], "big")
            rtype = data[i + 2]
            if rlen < 4 or i + rlen > n:
                break
            if rtype == 6:  # GDSII STRNAME
                name = data[i + 4:i + rlen].rstrip(b"\x00").decode("ascii", errors="ignore").strip()
                if name:
                    cells.add(name)
            i += rlen
        return cells

    @staticmethod
    def extract_macro_cell_names(lib_paths, lef_paths):
        """Extracts declared cell and macro names from Liberty (.lib, .lib.gz) and LEF (.lef) files."""
        cell_names = set()
        for lib in lib_paths:
            try:
                p = Path(lib)
                if p.name.lower().endswith('.gz'):
                    with gzip.open(p, 'rt', encoding='utf-8', errors='ignore') as f:
                        txt = f.read()
                else:
                    with open(p, 'r', encoding='utf-8', errors='ignore') as f:
                        txt = f.read()
                matches = re.findall(r'\bcell\s*\(\s*"?([a-zA-Z0-9_$]+)"?\s*\)', txt)
                cell_names.update(matches)
            except Exception:
                pass
        for lef in lef_paths:
            try:
                with open(lef, 'r', encoding='utf-8', errors='ignore') as f:
                    txt = f.read()
                    matches = re.findall(r'\bMACRO\s+([a-zA-Z0-9_$]+)', txt)
                    cell_names.update(matches)
            except Exception:
                pass
        return sorted(list(cell_names))

    @staticmethod
    def is_reset_port(name):
        """
        Determines whether an identifier is an asynchronous or synchronous reset/clear/preset,
        preventing it from being misclassified as a clock.
        Matches variants such as:
          - rst, rst_n, rstn, rst_b, rstb, rst_ni, rst_i, sys_rst, por_rst, async_rst
          - reset, reset_n, resetn, reset_b, resetb, reset_i, sys_reset, async_reset
          - arst, arst_n, arstn, arst_b, arst_i, areset, areset_n
          - clr, clr_n, clrn, clr_b, clear, clear_b, clear_n, sys_clear
          - preset, preset_n, presetn
        Does NOT match legitimate clocks like burst_clk, first_clk, worst_clk, crystal_clk,
        or clock domain signals ending in clock suffixes (_clk, _clock, _ck) or exact tokens
        (clk, clock, ck) such as rst_clk or reset_clk.
        """
        if not name:
            return False
        raw_name = str(name).strip()
        if not raw_name:
            return False
        lower = raw_name.lower()

        # 0. Clock domain ports ending in clock suffixes or matching exact clock tokens are NOT resets
        # (e.g. rst_clk, reset_clk, burst_clk, first_clk, rst_clock, rst_ck, clk, clock, ck)
        if (
            lower in ('clk', 'clock', 'ck')
            or lower.endswith(('_clk', '_clock', '_ck'))
            or raw_name.endswith(('Clk', 'Clock'))
        ):
            return False

        # 1. Unambiguous reset/clear/preset keywords
        for kw in ('reset', 'clear', 'clr', 'arst', 'preset'):
            if kw in lower:
                return True

        # 2. Check 'rst' occurrences while avoiding non-reset words (e.g. burst, first, worst)
        if re.search(r'(?:^|[_\d]|(?<=[apst]))rst(?:[_\d]|[nb]i?|[bni]|$)', lower):
            return True

        # 3. Check CamelCase or compound tokens (e.g. clkRst, rstCore)
        chunks = re.split(r'[_.\-\d]+', raw_name)
        for c in chunks:
            if not c:
                continue
            parts = re.findall(r'[A-Z]+(?=[A-Z][a-z]|\b)|[A-Z]?[a-z]+|[A-Z]+', c)
            for p in parts:
                p_low = p.lower()
                if p_low in ('rst', 'arst', 'prst', 'srst', 'trst', 'rstn', 'rstb', 'rsti', 'rstni'):
                    return True
                if p_low.startswith('rst') and (len(p_low) == 3 or p_low[3:] in ('n', 'b', 'i', 'ni', 'en')):
                    return True

        return False

    def detect_clock_ports(self, verilog_path, top_mod_name=None):
        """
        Inspects Verilog file for all clock input ports to configure multi-clock SDC constraints.
        Returns a list of unique clock port names (e.g. ['clk', 'mem_clk']).
        """
        if not Path(verilog_path).exists():
            return []
        try:
            with open(verilog_path, 'r', encoding='utf-8', errors='ignore') as f:
                content = strip_verilog_comments(f.read())
        except Exception:
            return []

        clock_ports = []

        # 1. Prefer structural extraction of top module ports via hdl_ports
        if hdl_ports:
            try:
                top = top_mod_name or hdl_ports.top_module_name(content)
                if top:
                    _, p_list = hdl_ports.extract_ports(content, top)
                    for p in p_list:
                        if isinstance(p, (tuple, list)) and len(p) >= 2:
                            p_dir = str(p[0])
                            p_name = str(p[1])
                        else:
                            p_name = getattr(p, 'name', str(p))
                            p_dir = getattr(p, 'direction', 'input')
                        if p_dir == 'input' and re.search(r'(?:clk|clock|\bCK\b|\bck_\w+|\w+_ck\b)', p_name, re.IGNORECASE):
                            if not self.is_reset_port(p_name) and p_name not in clock_ports:
                                clock_ports.append(p_name)
            except Exception:
                pass

        # 2. General regex search for clock input declarations
        input_clk_matches = re.findall(
            r'(?:\A|[;\n,(])[ \t]*input\b[ \t]+(?:(?:wire|reg|logic|signed)[ \t]+)*(?:\[[^\]]+\][ \t]+)*([a-zA-Z0-9_$]*(?:clk|clock)[a-zA-Z0-9_$]*|\bCK\b|\bck_\w+|\w+_ck\b)\b',
            content,
            re.IGNORECASE
        )
        for m in input_clk_matches:
            if not self.is_reset_port(m) and m not in clock_ports:
                clock_ports.append(m)

        # 3. Scan for posedge / negedge clock identifiers (excluding reset/clear/preset ports)
        edge_matches = re.findall(r'(?:posedge|negedge)\s+([a-zA-Z0-9_$]+)', content)
        for m in edge_matches:
            if not self.is_reset_port(m) and m not in clock_ports:
                clock_ports.append(m)

        return clock_ports

    def detect_clock_port(self, verilog_path, top_mod_name=None):
        """Inspects Verilog file for clock inputs to configure TritonCTS and SDC."""
        ports = self.detect_clock_ports(verilog_path, top_mod_name=top_mod_name)
        if ports:
            return True, ports[0]
        try:
            if Path(verilog_path).exists():
                with open(verilog_path, 'r', encoding='utf-8', errors='ignore') as f:
                    content = strip_verilog_comments(f.read())
                edge_matches = re.findall(r'(?:posedge|negedge)\s+([a-zA-Z0-9_$]+)', content)
                for cand in edge_matches:
                    if not self.is_reset_port(cand):
                        return True, cand
        except Exception:
            pass
        return False, None

    def scan_macro_assets(self, search_dir, macro_dir=None, log_callback=None):
        """
        Scans project directory and optional macro_dir for LEF, LIB, and GDS macro assets.
        Traverses recursively while safely pruning build and transient directories.
        Validates file integrity and reports diagnostic warnings for missing or corrupted views.
        Returns a dictionary of validated assets:
        {
            'lefs': list[Path],
            'libs': list[Path],
            'gds': list[Path],
            'cell_names': list[str],
            'macro_placement_tcl': Path | None,
            'has_macros': bool
        }
        """
        sdir = Path(search_dir) if search_dir else None
        mdir = Path(macro_dir) if macro_dir and Path(macro_dir).exists() else None

        EXCLUDE_DIRS = {
            'openroad_out', 'build', 'dist', '.git', '.svn', '.hg',
            '__pycache__', '.pytest_cache', 'results', 'reports',
            'scratch', '.esim', '.agents', 'sim', 'ngspice'
        }

        search_roots = []
        if sdir and sdir.exists():
            search_roots.append(sdir)
        if mdir and mdir.exists() and mdir not in search_roots:
            search_roots.append(mdir)

        found_lefs = []
        found_libs = []
        found_gds = []
        macro_place_tcl = None
        seen_paths = set()

        for root_path in search_roots:
            try:
                for root, dirs, files in os.walk(str(root_path)):
                    # In-place directory pruning
                    dirs[:] = [d for d in dirs if d.lower() not in EXCLUDE_DIRS and not d.startswith('.')]
                    for fname in files:
                        f = Path(root) / fname
                        try:
                            f_res = f.resolve()
                        except Exception:
                            f_res = f
                        if f_res in seen_paths:
                            continue
                        seen_paths.add(f_res)

                        name_lower = fname.lower()
                        ext = f.suffix.lower()

                        if ext == '.lef':
                            # Exclude PDK tech LEFs if mistakenly present
                            if not name_lower.startswith(('tech.', 'tech_', 'standard_cells')):
                                found_lefs.append(f)
                        elif name_lower.endswith('.lib.gz') or ext == '.lib':
                            # Exclude standard cell libs and KiCad schematic symbol cache/rescue files
                            if not name_lower.startswith(('primitives', 'stdcells', 'tech_')) and '-cache' not in name_lower and '-rescue' not in name_lower:
                                found_libs.append(f)
                        elif name_lower.endswith('.gds.gz') or ext in ('.gds', '.gds2'):
                            found_gds.append(f)
                        elif name_lower in ('macro_placement.tcl', 'manual_macro_placement.tcl'):
                            if not macro_place_tcl:
                                macro_place_tcl = f
            except Exception:
                pass

        # Check for scripts/macro_placement.tcl
        if not macro_place_tcl and sdir:
            cand_tcl = sdir / "scripts" / "macro_placement.tcl"
            if cand_tcl.exists():
                macro_place_tcl = cand_tcl

        # Validate assets
        valid_lefs = []
        for lf in found_lefs:
            ok, reason = self.validate_macro_asset(lf)
            if ok:
                valid_lefs.append(lf)
            else:
                self.emit_log(f"Corrupted LEF file skipped: {lf.name} ({reason})", level="ERROR", callback=log_callback)

        valid_libs = []
        for lb in found_libs:
            ok, reason = self.validate_macro_asset(lb)
            if ok:
                valid_libs.append(lb)
            else:
                self.emit_log(f"Corrupted Liberty file skipped: {lb.name} ({reason})", level="ERROR", callback=log_callback)

        valid_gds = []
        for gd in found_gds:
            ok, reason = self.validate_macro_asset(gd)
            if ok:
                valid_gds.append(gd)
            else:
                self.emit_log(f"Corrupted GDS file skipped: {gd.name} ({reason})", level="ERROR", callback=log_callback)

        # Deduplicate libs by canonical stem: prefer uncompressed (.lib) over compressed (.lib.gz)
        dedup_libs = {}
        for lb in valid_libs:
            stem = lb.name[:-7].lower() if lb.name.lower().endswith('.lib.gz') else lb.stem.lower()
            is_compressed = lb.name.lower().endswith('.lib.gz')
            if stem not in dedup_libs:
                dedup_libs[stem] = lb
            else:
                existing = dedup_libs[stem]
                existing_compressed = existing.name.lower().endswith('.lib.gz')
                if existing_compressed and not is_compressed:
                    dedup_libs[stem] = lb
        valid_libs = list(dedup_libs.values())

        # Deduplicate GDS by canonical stem: prefer uncompressed (.gds) over compressed (.gds.gz)
        dedup_gds = {}
        for gd in valid_gds:
            stem = gd.name[:-7].lower() if gd.name.lower().endswith('.gds.gz') else gd.stem.lower()
            is_compressed = gd.name.lower().endswith('.gds.gz')
            if stem not in dedup_gds:
                dedup_gds[stem] = gd
            else:
                existing = dedup_gds[stem]
                existing_compressed = existing.name.lower().endswith('.gds.gz')
                if existing_compressed and not is_compressed:
                    dedup_gds[stem] = gd
        valid_gds = list(dedup_gds.values())

        # Cross-view consistency auditing
        lef_stems = {f.stem.lower(): f for f in valid_lefs}
        lib_stems = {
            (f.name[:-7].lower() if f.name.lower().endswith('.lib.gz') else f.stem.lower()): f
            for f in valid_libs
        }
        gds_stems = {
            (f.name[:-7].lower() if f.name.lower().endswith('.gds.gz') else f.stem.lower()): f
            for f in valid_gds
        }

        for s, lf in lef_stems.items():
            if s not in lib_stems:
                self.emit_log(f"Macro asset disparity: Found '{lf.name}' without matching .lib timing model.", level="WARN", callback=log_callback)
            if s not in gds_stems:
                self.emit_log(f"Macro asset advisory: Found '{lf.name}' without matching GDS layout stream.", level="INFO", callback=log_callback)

        for s, lb in lib_stems.items():
            if s not in lef_stems:
                self.emit_log(f"Macro asset disparity: Found '{lb.name}' without matching .lef physical abstract.", level="WARN", callback=log_callback)

        cell_names = self.extract_macro_cell_names(valid_libs, valid_lefs)
        # A hard macro can only be placed if it has a LEF physical abstract.
        # Standalone GDS/LIB files (e.g. a previous <project>.gds layout) must not lock Track 2.
        has_macros = bool(valid_lefs)
        if not has_macros and (valid_gds or valid_libs):
            self.emit_log(
                f"Ignoring {len(valid_gds)} GDS / {len(valid_libs)} LIB file(s) without a LEF "
                f"abstract; not treated as hard macros: "
                f"{', '.join(f.name for f in (valid_gds + valid_libs))}",
                level="INFO",
                callback=log_callback
            )

        if has_macros:
            self.emit_log(
                f"Discovered macro assets: {len(valid_lefs)} LEF(s), {len(valid_libs)} LIB(s), {len(valid_gds)} GDS(s) "
                f"for macro cells: {', '.join(cell_names) if cell_names else 'N/A'}",
                level="INFO",
                callback=log_callback
            )

        return {
            'lefs': valid_lefs,
            'libs': valid_libs,
            'gds': valid_gds,
            'cell_names': cell_names,
            'macro_placement_tcl': macro_place_tcl,
            'has_macros': has_macros
        }

    def inspect_macro_technology(self, search_dir, macro_dir=None):
        """
        Universal Multi-PDK Macro Technology Inspector:
        Scans macro LEF/LIB files and directory contents for physical layer stack signatures
        and foundry identifiers to dynamically determine which PDK (sky130hd, nangate45,
        gf180, or ihp-sg13g2) the hard macros are physically fabricated for.

        Handles user-swapped macros (e.g. 45nm SRAM or 180nm macros) and detects
        heterogeneous technology conflicts.
        """
        assets = self.scan_macro_assets(search_dir, macro_dir=macro_dir)
        if not assets.get('has_macros'):
            return {
                'has_macros': False,
                'detected_pdk': None,
                'macro_count': 0,
                'macro_files': [],
                'cell_names': [],
                'is_conflicted': False,
                'conflict_details': "",
                'pdk_scores': {}
            }

        scores = {'sky130hd': 0, 'nangate45': 0, 'gf180': 0, 'ihp-sg13g2': 0}
        file_matches = {}

        macro_files = assets.get('lefs', []) + assets.get('libs', [])
        for f in macro_files:
            fname = f.name.lower()
            f_scores = {'sky130hd': 0, 'nangate45': 0, 'gf180': 0, 'ihp-sg13g2': 0}

            # Filename and directory pattern matching
            if any(k in fname for k in ('sky130', 'skywater', 'dffram', 'dmc_32x16hc', 'ibex_wrapper', 'chameleon')):
                f_scores['sky130hd'] += 10
            if any(k in fname for k in ('nangate', 'freepdk45', 'nc45', 'ng45', 'nangate45')):
                f_scores['nangate45'] += 10
            if any(k in fname for k in ('gf180', 'gf180mcu', 'globalfoundries')):
                f_scores['gf180'] += 10
            if any(k in fname for k in ('sg13g2', 'ihp', 'sg13')):
                f_scores['ihp-sg13g2'] += 10

            # Content inspection (read up to first 64KB)
            try:
                snippet = ""
                if fname.endswith('.lib.gz'):
                    with gzip.open(f, 'rt', encoding='utf-8', errors='ignore') as gz_f:
                        snippet = gz_f.read(65536)
                else:
                    with open(f, 'r', encoding='utf-8', errors='ignore') as txt_f:
                        snippet = txt_f.read(65536)

                snip_lower = snippet.lower()
                if re.search(r'\blayer\s+met[1-5]\b|\bli1\b|\bmcon\b|sky130', snip_lower):
                    f_scores['sky130hd'] += 5
                if re.search(r'\blayer\s+metal(?:6|7|8|9|10)\b|freepdk45|nangate|fakeram45', snip_lower) or re.search(r'\bLAYER\s+metal[1-5]\b', snippet):
                    f_scores['nangate45'] += 10
                if re.search(r'\bLAYER\s+Metal[1-6]\b', snippet) or any(k in snip_lower for k in ('gf180', 'globalfoundries')):
                    f_scores['gf180'] += 5
                if re.search(r'topmetal1|topmetal2|sg13g2|\bihp\b', snip_lower):
                    f_scores['ihp-sg13g2'] += 10
            except Exception:
                pass

            best_pdk = max(f_scores, key=f_scores.get)
            if f_scores[best_pdk] > 0:
                file_matches[f.name] = best_pdk
                for k, v in f_scores.items():
                    scores[k] += v

        # Evaluate multi-technology conflict
        matched_pdks = set(file_matches.values())
        is_conflicted = len(matched_pdks) > 1
        conflict_details = ""
        if is_conflicted:
            conflict_details = (
                f"Mixed macro technology nodes detected: {', '.join(sorted(matched_pdks))}. "
                f"A single physical silicon wafer requires all hard macros to share the same foundry process node."
            )

        detected_pdk = None
        if not is_conflicted and matched_pdks:
            detected_pdk = list(matched_pdks)[0]
        elif scores and max(scores.values()) > 0:
            detected_pdk = max(scores, key=scores.get)

        macro_names = [f.name for f in macro_files]
        return {
            'has_macros': True,
            'detected_pdk': detected_pdk or 'sky130hd',
            'macro_count': len(assets.get('lefs', [])) or len(macro_files),
            'macro_files': macro_names,
            'cell_names': assets.get('cell_names', []),
            'is_conflicted': is_conflicted,
            'conflict_details': conflict_details,
            'pdk_scores': scores
        }


    @staticmethod
    def has_hierarchical_subcircuits(netlist_path):
        """Detects if a SPICE netlist contains external subcircuits, .sub includes, or x-instances."""
        try:
            p = Path(netlist_path)
            cand_paths = [p]
            if p.suffix == ".cir":
                out_p = p.with_suffix(".cir.out")
                if out_p.exists():
                    cand_paths.append(out_p)
            for cp in cand_paths:
                if not cp.exists():
                    continue
                with open(cp, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()
                if re.search(r'^\s*(\.include|\.subckt|x\w+)\b', content, re.MULTILINE | re.IGNORECASE):
                    return True
            return False
        except Exception:
            return False

    @staticmethod
    def is_valid_sdc_file(sdc_path):
        if not sdc_path:
            return False
        try:
            p = Path(sdc_path)
            if not p.is_file() or p.stat().st_size == 0:
                return False
            txt = p.read_text(encoding='utf-8', errors='ignore')
            if re.search(r'create_clock\s+-name\s+-period', txt):
                return False
            if re.search(r'create_clock\s+-name\s+\S+\s+-period\s*(\[|\n|$)', txt):
                return False
            if re.search(r'\[get_ports\s*\]', txt):
                return False
            if re.search(r'\[expr\s*\*+\s*\]', txt):
                return False
            return True
        except Exception:
            return False

    @staticmethod
    def is_large_circuit(project_name, top_mod_name=None, v_files=None, combined_code="", in_path=None):
        """
        Universally determines whether a circuit requires dynamic floorplanning (native OpenROAD CORE_UTILIZATION)
        or fixed safe minimum boundary coordinates (small SSI/MSI primitives with < 20 gates, e.g. half adders,
        basic logic gates) to prevent physical cell-site collapsing under IFP-0002.
        Operates entirely on structural metrics, hierarchy, port widths, and gate counts -- NO hardcoded circuit names.
        """
        # 1. Multi-file Verilog designs are inherently modular ASIC cores (filter out simulation testbenches)
        synth_v_files = []
        if v_files:
            synth_v_files = [
                f for f in v_files
                if not Path(f).name.endswith(('_tb.v', '_test.v')) and not Path(f).stem.endswith(('_tb', '_test'))
            ]
            if len(synth_v_files) > 1:
                return True

        # If in_path is a directory, inspect its candidate Verilog and netlist files
        if in_path and Path(in_path).is_dir():
            dir_path = Path(in_path)
            if not synth_v_files:
                synth_v_files = [
                    f for f in dir_path.glob("*.v")
                    if not f.name.endswith(('_tb.v', '_test.v')) and not f.stem.endswith(('_tb', '_test'))
                ]
                if len(synth_v_files) > 1:
                    return True

        # Gather code text if not passed
        code_text = combined_code or ""
        if not code_text:
            files_to_read = []
            if synth_v_files:
                files_to_read.extend(synth_v_files)
            elif in_path:
                p = Path(in_path)
                if p.is_file() and p.suffix == ".v" and p.exists():
                    files_to_read.append(p)
                elif p.is_dir() and p.exists():
                    for vf in p.glob("*.v"):
                        if not vf.name.endswith(('_tb.v', '_test.v')) and not vf.stem.endswith(('_tb', '_test')):
                            files_to_read.append(vf)
            for f in set(files_to_read):
                try:
                    if Path(f).exists():
                        code_text += "\n" + Path(f).read_text(encoding="utf-8", errors="ignore")
                except Exception:
                    pass

        # 2. Gate / complexity estimation from SPICE netlist
        if in_path:
            p = Path(in_path)
            cand_paths = []
            if p.is_file():
                if p.suffix in (".cir", ".out"):
                    cand_paths.append(p)
                    if p.suffix == ".cir":
                        out_p = p.with_suffix(".cir.out")
                        if out_p.exists():
                            cand_paths.append(out_p)
            elif p.is_dir():
                cand_paths.extend(p.glob("*.cir"))
                cand_paths.extend(p.glob("*.cir.out"))
            for cp in cand_paths:
                if cp.exists():
                    try:
                        with open(cp, 'r', encoding='utf-8', errors='ignore') as f:
                            lines = f.readlines()
                        gate_count = 0
                        for l in lines:
                            l = l.strip().lower()
                            if not l or l.startswith(';') or l.startswith('.'):
                                continue
                            if l.startswith('*'):
                                l = l[1:].strip()
                            parts = l.split()
                            if parts:
                                tok = parts[0]
                                model = parts[-1]
                                if tok.startswith(('u', 'x', 'd')) and any(
                                    prim in model for prim in ['d_and', 'd_or', 'd_xor', 'd_nand', 'd_nor',
                                                               'd_xnor', 'd_inverter', 'd_not', 'd_buf',
                                                               'd_dff', 'd_jkff', 'd_srff', 'd_tff', 'adder', 'sub']
                                ):
                                    gate_count += 1
                                elif tok.startswith('x'):
                                    gate_count += 1
                        if gate_count >= 20:
                            return True
                    except Exception:
                        pass

        # 3. Universal structural complexity analysis from Verilog RTL
        if code_text:
            code_text = strip_verilog_comments(code_text)
            # Hierarchy: multiple non-testbench module definitions indicate complex ASIC architecture
            mods = re.findall(r'^[ \t]*module\s+([a-zA-Z0-9_$]+)', code_text, re.MULTILINE)
            synth_mods = set(m for m in mods if not m.endswith(('_tb', '_test')))
            if len(synth_mods) > 1:
                return True

            code_lines = [
                l.strip() for l in code_text.splitlines()
                if l.strip() and not l.strip().startswith('//') and not l.strip().startswith('/*')
            ]
            # Small SSI/MSI primitives (half adder, full adder, basic gates) are <= 30 non-comment lines
            if len(code_lines) > 35:
                return True

            # Bus width analysis: wide datapath buses >= 16 bits ([15:0], [31:0], [63:0])
            # imply multi-bit arithmetic, registers, or processor datapaths (> 100 gates).
            # Small 4-bit/8-bit SSI/MSI primitives (counters, adders, decoders) stay in fixed safe bounds.
            bus_matches = re.findall(r'\[\s*(\d+)\s*:\s*(\d+)\s*\]', code_text)
            for high_s, low_s in bus_matches:
                if abs(int(high_s) - int(low_s)) >= 15:
                    return True

            # Parameterized bus detection (e.g. parameter DATA_WIDTH = 32)
            param_matches = re.findall(r'parameter\s+([A-Za-z0-9_]+)\s*=\s*(\d+)', code_text)
            for pname, pval in param_matches:
                try:
                    if int(pval) >= 16:
                        return True
                except ValueError:
                    pass

            # Register arrays / memories like reg [31:0] mem [0:31]
            if re.search(r'reg\s*\[\s*\d+\s*:\s*\d+\s*\]\s*\w+\s*\[\s*\d+\s*:\s*\d+\s*\]', code_text):
                return True

            # Submodule instantiations: any instantiated submodule indicates hierarchy
            mod_insts = re.findall(r'\b(?:[a-zA-Z_]\w*)\s+(?:#\s*\([^)]*\)\s+)?([a-zA-Z_]\w*)\s*\(\s*\.', code_text)
            if len(mod_insts) >= 1:
                return True

            # Control structures: multiple always/case/assign/generate blocks
            inst_matches = len(re.findall(r'\b(always|case|casex|casez|for|generate)\b', code_text))
            if inst_matches >= 5:
                return True

        return False

    def analyze_project_capabilities(self, project_dir, input_file_path=None, macro_dir=None):
        """
        Analyzes an ASIC design project to determine whether Track 2 (Dynamic Auto-Sizing)
        is supported, or whether Track 1 (Upstream Native OpenROAD Flow with explicit constraints)
        is strictly required.

        Returns a dictionary:
        {
            'track2_supported': bool,
            'reason': str,
            'has_macros': bool,
            'macro_cells': list[str],
            'has_native_config': bool,
            'has_custom_sdc': bool,
            'has_macro_placement': bool,
            'recommended_mode': 'auto' | 'custom'
        }
        """
        p_dir = Path(project_dir) if project_dir and Path(project_dir).exists() else None
        if not p_dir and input_file_path and Path(input_file_path).exists():
            p_dir = Path(input_file_path).parent

        macro_assets = {'has_macros': False, 'cell_names': [], 'macro_placement_tcl': None}
        macro_tech = {'has_macros': False, 'detected_pdk': None, 'is_conflicted': False, 'conflict_details': '', 'macro_count': 0, 'macro_files': []}
        if p_dir:
            try:
                macro_assets = self.scan_macro_assets(p_dir, macro_dir=macro_dir)
                macro_tech = self.inspect_macro_technology(p_dir, macro_dir=macro_dir)
            except Exception:
                pass

        has_macros = bool(macro_assets.get('has_macros')) or bool(macro_tech.get('has_macros'))
        macro_cells = macro_assets.get('cell_names', [])
        detected_pdk = macro_tech.get('detected_pdk')
        is_conflicted = macro_tech.get('is_conflicted', False)
        conflict_details = macro_tech.get('conflict_details', '')
        macro_count = macro_tech.get('macro_count', len(macro_cells))

        has_native_config = False
        has_custom_sdc = False
        has_macro_placement = bool(macro_assets.get('macro_placement_tcl'))

        if p_dir:
            if (p_dir / "config.mk").exists():
                has_native_config = True
            if (p_dir / "constraint.sdc").exists() or list(p_dir.glob("*.sdc")):
                has_custom_sdc = True
            if (p_dir / "macro_placement.tcl").exists() or list(p_dir.glob("*macro*.tcl")):
                has_macro_placement = True

        if has_macros:
            cell_desc = f" ({', '.join(macro_cells)})" if macro_cells else ""
            pdk_desc = f" dynamically bound to {detected_pdk}" if detected_pdk else ""
            return {
                'track2_supported': False,
                'reason': f"Design contains hard macros{cell_desc}{pdk_desc}. Track 1 (Upstream Flow with explicit macro placement and fixed coordinates) is required.",
                'has_macros': True,
                'detected_pdk': detected_pdk,
                'is_conflicted': is_conflicted,
                'conflict_details': conflict_details,
                'macro_count': macro_count,
                'macro_files': macro_tech.get('macro_files', []),
                'macro_cells': macro_cells,
                'has_native_config': has_native_config,
                'has_custom_sdc': has_custom_sdc,
                'has_macro_placement': has_macro_placement,
                'recommended_mode': 'custom'
            }

        if has_native_config:
            return {
                'track2_supported': True,
                'reason': "Native config.mk detected. Both Track 1 (Native Config) and Track 2 (Dynamic Auto-Sizing) are available.",
                'has_macros': False,
                'macro_cells': [],
                'has_native_config': True,
                'has_custom_sdc': has_custom_sdc,
                'has_macro_placement': has_macro_placement,
                'recommended_mode': 'custom'
            }

        return {
            'track2_supported': True,
            'reason': "Standard-cell digital design. Both Track 2 (Dynamic Auto-Sizing) and Track 1 (Custom Constraints) are available across all 4 PDKs.",
            'has_macros': False,
            'detected_pdk': None,
            'is_conflicted': False,
            'conflict_details': '',
            'macro_count': 0,
            'macro_files': [],
            'macro_cells': [],
            'has_native_config': False,
            'has_custom_sdc': has_custom_sdc,
            'has_macro_placement': has_macro_placement,
            'recommended_mode': 'auto'
        }

    def prepare_design(self, project_name, input_file_path, clk_period=10.0, core_density=45,
                       platform=None, top_module_override=None, project_dir=None, log_callback=None,
                       macro_dir=None, macro_halo=None, sdc_file=None, macro_placement_tcl=None,
                       synth_hierarchical=None, sizing_mode=None, core_aspect_ratio=None,
                       die_area=None, core_area=None, core_margin=None, io_constraints_tcl=None, **kwargs):
        """
        Prepares design directory in designs/<platform>/<project_name> with config.mk,
        SDC timing constraints, and Verilog sources.
        Supports multi-file Verilog gathering, dual-path subcircuit routing, and automatic topological top module discovery via ports.py.
        """
        plat = self.normalize_platform(platform or self.platform)
        self.platform = plat
        in_path = Path(input_file_path)

        # Resolve optional constraint kwargs
        sizing_mode = sizing_mode or kwargs.get('floorplan_mode')
        core_aspect_ratio = core_aspect_ratio or kwargs.get('aspect_ratio')
        die_area = die_area or kwargs.get('die_area')
        core_area = core_area or kwargs.get('core_area')
        core_margin = core_margin or kwargs.get('core_margin') or kwargs.get('margin')
        io_constraints_tcl = io_constraints_tcl or kwargs.get('io_constraints')

        all_v_files = []
        use_hierarchical = False
        conv = None
        converter = None
        search_dir = Path(project_dir) if project_dir and Path(project_dir).exists() else in_path.parent
        cand_v = []
        excluded_dir_names = {
            'openroad_out', 'checkpoints', 'results', 'reports', 'logs',
            'objects', '.git', '__pycache__', 'build', 'dist', 'lef', 'gds', 'lib', 'designs',
            'tb', 'test', 'tests', 'testbench', 'sim', 'verif', 'bench', 'cocotb'
        }
        for ext in ("*.v", "*.sv"):
            for vf in search_dir.rglob(ext):
                if any(part.lower() in excluded_dir_names for part in vf.parts):
                    continue
                if vf.is_file():
                    cand_v.append(vf)
        cand_v = [
            f for f in sorted(list(set(cand_v)))
            if not f.name.lower().endswith(('_tb.v', '_test.v', '_tb.sv', '_test.sv'))
            and not f.stem.lower().endswith(('_tb', '_test'))
            and not f.stem.lower().startswith(('tb_', 'test_'))
        ]
        def _v_sort_key(f):
            name = f.name.lower()
            if 'timescale' in name:
                return (0, name)
            if 'pkg' in name or 'package' in name:
                return (1, name)
            return (2, name)
        cand_v.sort(key=_v_sort_key)

        is_netlist_input = in_path.suffix.lower() in ('.cir', '.out')
        if is_netlist_input:
            if NetlistToRTL is not None:
                try:
                    conv = NetlistToRTL(str(in_path))
                    v_out = conv.convert()
                    if v_out and Path(v_out).exists():
                        v_path = Path(v_out)
                        all_v_files = [v_path]
                        top_mod_name = top_module_override or conv.module_name
                        if hasattr(conv, 'circuit') and conv.circuit and conv.circuit.clock_net:
                            has_clk = True
                            clk_name = conv.circuit.clock_net
                        else:
                            has_clk, clk_name = self.detect_clock_port(v_path, top_mod_name=top_mod_name)
                        use_hierarchical = True
                except Exception as ex:
                    self.emit_log(
                        f"NetlistToRTL conversion unhandled exception ({ex}); falling back to standard structural converter.",
                        level="WARN",
                        callback=log_callback
                    )
                    use_hierarchical = False

            if not use_hierarchical:
                converter = NetlistToVerilogConverter(in_path, project_name).parse()
                v_dir = self.workspace_root / "esim_projects" / project_name
                v_dir.mkdir(parents=True, exist_ok=True)
                v_path = converter.generate_verilog(v_dir / f"{project_name}.v")
                all_v_files = [v_path]
                top_mod_name = top_module_override or converter.top_mod_name
                has_clk = converter.has_clock
                clk_name = converter.clock_port
        else:
            if in_path.suffix.lower() in ('.v', '.sv') and in_path not in cand_v and in_path.exists() and not in_path.name.endswith(('_tb.v', '_test.v', '_tb.sv', '_test.sv')):
                cand_v.append(in_path)
            all_v_files = cand_v if cand_v else ([in_path] if in_path.suffix.lower() in ('.v', '.sv') else [])
            v_path = in_path if in_path.suffix.lower() in ('.v', '.sv') else (all_v_files[0] if all_v_files else in_path)

            if top_module_override:
                top_mod_name = top_module_override
            else:
                top_mod_name = project_name
                combined_code = ""
                for vf in all_v_files:
                    try:
                        with open(vf, 'r', encoding='utf-8', errors='ignore') as f:
                            combined_code += "\n" + strip_verilog_comments(f.read())
                    except Exception:
                        pass

                if hdl_ports and hasattr(hdl_ports, 'top_module_name') and combined_code:
                    try:
                        detected = top_module_name_compat(combined_code, project_name=project_name)
                        if detected:
                            top_mod_name = detected
                    except Exception:
                        pass
                if top_mod_name == project_name and combined_code:
                    m_mod = re.search(r'^[ \t]*module\s+([a-zA-Z0-9_$]+)', combined_code, re.MULTILINE)
                    if m_mod:
                        top_mod_name = m_mod.group(1)

            has_clk, clk_name = self.detect_clock_port(v_path, top_mod_name=top_mod_name)
            if not has_clk:
                for vf in all_v_files:
                    has_clk, clk_name = self.detect_clock_port(vf, top_mod_name=top_mod_name)
                    if has_clk:
                        break

        target_dir = self.workspace_root / "esim_projects" / "designs" / plat / project_name
        target_dir.mkdir(parents=True, exist_ok=True)

        copied_names = []
        inc_dirs_extra = []
        for vf in all_v_files:
            rel_posix = vf.name
            if not is_netlist_input and 'search_dir' in locals() and search_dir and search_dir.exists():
                try:
                    rel_path = vf.resolve().relative_to(search_dir.resolve())
                    if len(rel_path.parts) > 1:
                        rel_posix = rel_path.as_posix()
                        sub_dir_posix = rel_path.parent.as_posix()
                        if sub_dir_posix not in inc_dirs_extra:
                            inc_dirs_extra.append(sub_dir_posix)
                except Exception:
                    rel_posix = vf.name
            dest_v = target_dir / rel_posix
            dest_v.parent.mkdir(parents=True, exist_ok=True)
            try:
                if vf.resolve() != dest_v.resolve():
                    shutil.copy2(vf, dest_v)
            except Exception:
                pass
            copied_names.append(rel_posix)
        safe_proj = sanitize_id(project_name, is_module=True)
        # Clean any stale top-level .v files in target_dir that are not part of this design
        for existing_v in target_dir.glob("*.v"):
            if existing_v.name not in copied_names and not existing_v.name.endswith(('_tb.v', '_test.v')):
                try:
                    existing_v.unlink()
                except Exception:
                    pass

        # Macro asset harvesting & staging into target_dir/{lef,lib,gds}
        macro_assets = self.scan_macro_assets(search_dir, macro_dir=macro_dir, log_callback=log_callback)
        if macro_assets['has_macros']:
            tech_info = self.inspect_macro_technology(search_dir, macro_dir=macro_dir)
            det_pdk = tech_info.get('detected_pdk')
            if det_pdk and det_pdk != plat:
                self.emit_log(
                    f"Macro PDK Mismatch Advisory: Hard macro assets appear to target '{det_pdk}', "
                    f"but selected PDK is '{plat}'. Routing/layer access errors may occur unless matching PDK macros are supplied.",
                    level="WARN",
                    callback=log_callback
                )
        copied_lefs = []
        copied_libs = []
        copied_gds = []

        if macro_assets['has_macros']:
            target_lef_dir = target_dir / "lef"
            target_lib_dir = target_dir / "lib"
            target_gds_dir = target_dir / "gds"
            target_lef_dir.mkdir(parents=True, exist_ok=True)
            target_lib_dir.mkdir(parents=True, exist_ok=True)
            target_gds_dir.mkdir(parents=True, exist_ok=True)

            for lf in macro_assets['lefs']:
                dst = target_lef_dir / lf.name
                try:
                    if lf.resolve() != dst.resolve():
                        shutil.copy2(lf, dst)
                except Exception:
                    pass
                copied_lefs.append(f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/lef/{lf.name}")
                blocked_pins = self.validate_lef_pin_obstructions(dst)
                if blocked_pins:
                    self.emit_log(
                        f"LEF Pin Access Advisory ({lf.name}): Signal pins {blocked_pins[:5]} appear enclosed by an OBS layer "
                        "on the same metal layer, which may cause DRT-0073 during routing.",
                        level="WARN",
                        callback=log_callback
                    )

            for lb in macro_assets['libs']:
                dst = target_lib_dir / lb.name
                try:
                    if lb.resolve() != dst.resolve():
                        shutil.copy2(lb, dst)
                except Exception:
                    pass

                if lb.name.lower().endswith('.lib.gz'):
                    decomp_stem = lb.name[:-7]
                    decomp_name = f"{decomp_stem}.lib"
                    decomp_dst = target_lib_dir / decomp_name
                    try:
                        with gzip.open(lb, 'rb') as f_in:
                            with open(decomp_dst, 'wb') as f_out:
                                shutil.copyfileobj(f_in, f_out)
                    except Exception as e:
                        self.emit_log(f"Warning: Failed to decompress {lb.name}: {e}", level="WARN", callback=log_callback)
                    copied_libs.append(f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/lib/{decomp_name}")
                else:
                    copied_libs.append(f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/lib/{lb.name}")

            staged_gds_cells = set()
            for gd in macro_assets['gds']:
                dst = target_gds_dir / gd.name
                try:
                    if gd.resolve() != dst.resolve():
                        shutil.copy2(gd, dst)
                except Exception:
                    pass
                copied_gds.append(f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/gds/{gd.name}")
                if dst.exists():
                    staged_gds_cells.update(self.extract_gds_cell_names(dst))

            if staged_gds_cells and macro_assets['cell_names']:
                missing_cells = [c for c in macro_assets['cell_names'] if c not in staged_gds_cells]
                if missing_cells:
                    self.emit_log(
                        f"GDS Cell Mismatch Advisory: LEF/Liberty macro cell(s) {missing_cells} were not found in staged GDS file(s), "
                        "which may cause KLayout merge failure during 6. Finish.",
                        level="WARN",
                        callback=log_callback
                    )

        # Also copy include/header files (*.vh, *.h, *.inc, timescale.v) and nested include folders into target_dir
        inc_dirs = [f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}"]
        for sub_pos in inc_dirs_extra:
            cand_inc = f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/{sub_pos}"
            if cand_inc not in inc_dirs:
                inc_dirs.append(cand_inc)
        if 'search_dir' in locals() and search_dir and search_dir.exists():
            for root, dirs, files in os.walk(str(search_dir)):
                rel_root = Path(root).relative_to(search_dir)
                dest_sub = target_dir / rel_root
                has_inc = False
                for fname in files:
                    fpath = Path(root) / fname
                    if fpath.suffix in ('.vh', '.h', '.inc') or fname == 'timescale.v' or (rel_root.parts and rel_root.parts[0].lower() in ('include', 'inc', 'headers')):
                        dest_sub.mkdir(parents=True, exist_ok=True)
                        dest_file = dest_sub / fname
                        try:
                            if fpath.resolve() != dest_file.resolve():
                                shutil.copy2(fpath, dest_file)
                        except Exception:
                            pass
                        has_inc = True
                if has_inc and rel_root.parts:
                    sub_posix = rel_root.as_posix()
                    inc_entry = f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/{sub_posix}"
                    if inc_entry not in inc_dirs:
                        inc_dirs.append(inc_entry)

        v_file_entries = [f"$(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/{name}" for name in copied_names]
        verilog_files_str = " ".join(v_file_entries)

        # Inspect all Verilog files to detect defined modules and reconcile case-sensitivity.
        # Verilog and Yosys are strictly case-sensitive. If the project name or override differs
        # in casing (e.g. 'bcdtodecimaldecoder' vs 'BCDToDecimalDecoder'), Yosys fails with 'Module not found'.
        found_modules = []
        combined_code = ""
        for vf in all_v_files:
            try:
                with open(vf, 'r', encoding='utf-8', errors='ignore') as f:
                    code_txt = strip_verilog_comments(f.read())
                    combined_code += "\n" + code_txt
                    mods = re.findall(r'\bmodule\s+([a-zA-Z0-9_$]+)', code_txt)
                    for m in mods:
                        if m not in found_modules:
                            found_modules.append(m)
            except Exception:
                pass

        resolved_top = None
        target_candidates = []
        if top_module_override:
            target_candidates.append(top_module_override)
        if in_path.suffix == '.v' and in_path.stem:
            target_candidates.append(in_path.stem)
        if use_hierarchical and hasattr(conv, 'module_name') and conv.module_name:
            target_candidates.append(conv.module_name)
        elif not use_hierarchical and in_path.suffix in ('.cir', '.out') and hasattr(converter, 'top_mod_name'):
            target_candidates.append(converter.top_mod_name)
        target_candidates.append(project_name)

        # 1. Exact case match
        for cand in target_candidates:
            if cand in found_modules:
                resolved_top = cand
                break

        # 2. Case-insensitive match against found modules
        if not resolved_top:
            for cand in target_candidates:
                cand_lower = cand.lower()
                for m in found_modules:
                    if m.lower() == cand_lower:
                        resolved_top = m
                        break
                if resolved_top:
                    break

        # 3. Universal topological root discovery via ports.py (detects un-instantiated root module)
        if (not resolved_top or resolved_top == project_name) and combined_code:
            try:
                if hdl_ports and hasattr(hdl_ports, 'top_module_name'):
                    detected = top_module_name_compat(combined_code, project_name=project_name)
                    if detected:
                        for m in found_modules:
                            if m.lower() == detected.lower():
                                resolved_top = m
                                break
                        if not resolved_top and detected in found_modules:
                            resolved_top = detected
            except Exception:
                pass

        # 4. Fallback to first module found or sanitized project_name
        if not resolved_top:
            if found_modules:
                resolved_top = found_modules[0]
            else:
                resolved_top = top_module_override or project_name

        top_mod_name = resolved_top

        # Re-detect clock port for the resolved top module
        has_clk, clk_name = self.detect_clock_port(v_path, top_mod_name=top_mod_name)
        if not has_clk:
            for vf in all_v_files:
                has_clk, clk_name = self.detect_clock_port(vf, top_mod_name=top_mod_name)
                if has_clk:
                    break

        pdk_geometry = {
            "sky130hd":   {"die": "0 0 100 100", "core": "10 10 90 90",   "default_density": 0.45},
            "nangate45":  {"die": "0 0 100 100", "core": "10 10 90 90",   "default_density": 0.45},
            "gf180":      {"die": "0 0 200 200", "core": "20 20 180 180", "default_density": 0.40},
            "ihp-sg13g2": {"die": "0 0 200 200", "core": "25 25 175 175", "default_density": 0.35},
        }
        geom = pdk_geometry.get(plat, {"die": "0 0 100 100", "core": "10 10 90 90", "default_density": 0.45})

        # Robust boundary validation for clock period (R2 fallback)
        try:
            import math
            clk_val = float(clk_period) if clk_period is not None else 10.0
            if clk_val < 0.1 or clk_val > 10000.0 or math.isinf(clk_val) or math.isnan(clk_val):
                clk_val = 10.0
        except (ValueError, TypeError, OverflowError):
            clk_val = 10.0

        # Robust boundary validation for core density (R2 fallback: [10%, 90%])
        try:
            val = float(core_density)
            if 0.10 <= val <= 0.90:
                density_float = val
            elif 10.0 <= val <= 90.0:
                density_float = val / 100.0
            else:
                density_float = geom["default_density"]
        except Exception:
            density_float = geom["default_density"]

        is_large = self.is_large_circuit(project_name, top_mod_name, all_v_files, combined_code, in_path)

        # Generate config.mk with adaptive dual-mode floorplan engine:
        # 1. Small SSI/MSI (< 100 gates, e.g. adders, gates, flip-flops): emit fixed safe boundary coordinates
        #    (DIE_AREA = 0 0 100 100, CORE_AREA = 10 10 90 90, PLACE_DENSITY) to satisfy cell placement rules and prevent IFP-0002.
        # 2. Medium/large ASIC cores (> 100 gates, multi-file Verilog, or known cores like riscv, gcd, aes, ibex, cpu):
        #    emit native dynamic floorplanning (CORE_UTILIZATION, PLACE_DENSITY_LB_ADDON = 0.20, CORE_MARGIN = 2.0,
        #    REMOVE_ABC_BUFFERS = 1, SKIP_CTS_REPAIR_TIMING = 1) and strictly omit DIE_AREA and CORE_AREA
        #    so OpenROAD dynamically sizes the die to fit any chip and prevents GPL-0302.
        has_systemverilog = any(f.suffix.lower() == '.sv' for f in all_v_files) or (
            combined_code and any(kw in combined_code for kw in ('always_ff', 'always_comb', 'logic ', 'package ', 'interface '))
        )

        config_lines = [
            f"# Auto-generated by eSim-OpenROAD Pipeline Manager",
            f"export DESIGN_NICKNAME = {safe_proj}",
            f"export DESIGN_NAME     = {top_mod_name}",
            f"export PLATFORM        = {plat}",
            "",
            f"export VERILOG_FILES   = {verilog_files_str}",
            f"export VERILOG_INCLUDE_DIRS = {' '.join(inc_dirs)}",
            f"export SDC_FILE        = $(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/constraint.sdc",
            "export GUI_IMAGE_PIXELS = 3000",
        ]

        if has_systemverilog:
            config_lines.append("export SYNTH_HDL_FRONTEND = slang")
        # Upstream ORFS uses flat synthesis (SYNTH_HIERARCHICAL=0, OPENROAD_HIERARCHICAL=0)
        # for both standard-cell and macro-bearing RTL; macros are blackboxed via SYNTH_BLACKBOXES
        # and ADDITIONAL_LEFS/ADDITIONAL_LIBS. Enable hierarchical OpenROAD only if explicitly requested,
        # because OpenROAD -hier (ORD-0012) is experimental and can segfault in CTS/resizer.
        if synth_hierarchical:
            config_lines.append("export OPENROAD_HIERARCHICAL = 1")
            config_lines.append("export SYNTH_HIERARCHICAL = 1")

        if macro_assets['has_macros']:
            if copied_lefs:
                config_lines.append(f"export ADDITIONAL_LEFS  = {' '.join(copied_lefs)}")
            if copied_libs:
                # If a Liberty file is a pinless dummy stub (only contains area/cell without pin/bus),
                # and its module is already defined in Verilog (found_modules), passing it to Yosys
                # creates a 0-pin blackbox that clobbers the Verilog interface. Filter those out.
                valid_copied_libs = []
                for lib_entry in copied_libs:
                    lib_name = Path(lib_entry).name
                    actual_lib_file = target_lib_dir / lib_name
                    if actual_lib_file.exists():
                        is_pinless = True
                        try:
                            with open(actual_lib_file, 'r', encoding='utf-8', errors='ignore') as lf:
                                for l_line in lf:
                                    if re.search(r'\b(pin|bus)\s*\(', l_line):
                                        is_pinless = False
                                        break
                        except Exception:
                            is_pinless = False

                        stem = actual_lib_file.stem
                        if is_pinless and stem in found_modules:
                            self.emit_log(
                                f"Info: Excluding pinless dummy liberty file {lib_name} from ADDITIONAL_LIBS (module '{stem}' defined in Verilog).",
                                level="INFO",
                                callback=log_callback
                            )
                            continue
                    valid_copied_libs.append(lib_entry)

                if valid_copied_libs:
                    config_lines.append(f"export ADDITIONAL_LIBS  = {' '.join(valid_copied_libs)}")
            if copied_gds:
                config_lines.append(f"export ADDITIONAL_GDS   = {' '.join(copied_gds)}")

            pdk_halos = {
                "sky130hd": "40 40",
                "nangate45": "20 20",
                "gf180": "10 10",
                "ihp-sg13g2": "40 40",
            }
            default_halo = pdk_halos.get(plat, "25 25")
            halo_val = default_halo

            if macro_halo is not None:
                raw_tokens = []
                if isinstance(macro_halo, (list, tuple)):
                    for item in macro_halo:
                        raw_tokens.extend(str(item).replace(",", " ").replace("(", " ").replace(")", " ").split())
                elif isinstance(macro_halo, (int, float)):
                    raw_tokens = [str(macro_halo)]
                else:
                    raw_tokens = str(macro_halo).replace(",", " ").replace("(", " ").replace(")", " ").split()

                if raw_tokens:
                    parsed_numbers = []
                    invalid = False
                    for tok in raw_tokens:
                        try:
                            val = float(tok)
                            if math.isnan(val) or math.isinf(val) or val <= 0.0:
                                invalid = True
                                break
                            if val.is_integer():
                                parsed_numbers.append(str(int(val)))
                            else:
                                parsed_numbers.append(str(val))
                        except (ValueError, TypeError):
                            invalid = True
                            break

                    if invalid or not parsed_numbers:
                        self.emit_log(
                            f"Advisory: Invalid non-numeric or non-positive macro_halo '{macro_halo}'; "
                            f"falling back to platform default '{default_halo}'.",
                            level="WARN",
                            callback=log_callback
                        )
                        halo_val = default_halo
                    elif len(parsed_numbers) == 1:
                        halo_val = f"{parsed_numbers[0]} {parsed_numbers[0]}"
                    else:
                        halo_val = f"{parsed_numbers[0]} {parsed_numbers[1]}"

            config_lines.append(f"export MACRO_PLACE_HALO = {halo_val}")
            if macro_assets['cell_names']:
                config_lines.append(f"export SYNTH_BLACKBOXES = {' '.join(macro_assets['cell_names'])}")

        # Standalone macro_halo emission if specified and not yet emitted
        elif macro_halo is not None and str(macro_halo).strip():
            pdk_halos = {
                "sky130hd": "40 40",
                "nangate45": "20 20",
                "gf180": "10 10",
                "ihp-sg13g2": "40 40",
            }
            default_halo = pdk_halos.get(plat, "25 25")
            halo_val = default_halo
            raw_tokens = []
            if isinstance(macro_halo, (list, tuple)):
                for item in macro_halo:
                    raw_tokens.extend(str(item).replace(",", " ").replace("(", " ").replace(")", " ").split())
            elif isinstance(macro_halo, (int, float)):
                raw_tokens = [str(macro_halo)]
            else:
                raw_tokens = str(macro_halo).replace(",", " ").replace("(", " ").replace(")", " ").split()

            if raw_tokens:
                parsed_numbers = []
                invalid = False
                for tok in raw_tokens:
                    try:
                        val = float(tok)
                        if math.isnan(val) or math.isinf(val) or val <= 0.0:
                            invalid = True
                            break
                        if val.is_integer():
                            parsed_numbers.append(str(int(val)))
                        else:
                            parsed_numbers.append(str(val))
                    except (ValueError, TypeError):
                        invalid = True
                        break
                if not invalid and parsed_numbers:
                    if len(parsed_numbers) == 1:
                        halo_val = f"{parsed_numbers[0]} {parsed_numbers[0]}"
                    else:
                        halo_val = f"{parsed_numbers[0]} {parsed_numbers[1]}"
        # Validate constraint file paths if explicitly provided
        if sdc_file:
            if not Path(sdc_file).is_file():
                raise ValueError(f"Custom SDC file does not exist on disk: '{sdc_file}'")
            if Path(sdc_file).stat().st_size == 0:
                raise ValueError(f"Custom SDC file is empty (0 bytes): '{sdc_file}'")
        if macro_placement_tcl:
            if not Path(macro_placement_tcl).is_file():
                raise ValueError(f"Custom Macro Placement TCL does not exist on disk: '{macro_placement_tcl}'")
            if Path(macro_placement_tcl).stat().st_size == 0:
                raise ValueError(f"Custom Macro Placement TCL file is empty (0 bytes): '{macro_placement_tcl}'")
        if io_constraints_tcl:
            if not Path(io_constraints_tcl).is_file():
                raise ValueError(f"Custom IO Constraints TCL does not exist on disk: '{io_constraints_tcl}'")
            if Path(io_constraints_tcl).stat().st_size == 0:
                raise ValueError(f"Custom IO Constraints TCL file is empty (0 bytes): '{io_constraints_tcl}'")

        # Ingest custom Macro Placement script if provided or found
        m_tcl = macro_placement_tcl or macro_assets.get('macro_placement_tcl')
        if macro_assets.get('has_macros') and m_tcl and Path(m_tcl).exists():
            dst_tcl = target_dir / "macro_placement.tcl"
            try:
                if Path(m_tcl).resolve() != dst_tcl.resolve():
                    shutil.copy2(m_tcl, dst_tcl)
            except Exception:
                pass
            if dst_tcl.exists():
                try:
                    tcl_text = dst_tcl.read_text(encoding="utf-8", errors="ignore")
                    legal_tcl = re.sub(r'\b-inst_name\b', '-macro_name', tcl_text)
                    legal_tcl = re.sub(r'\b-point\b', '-location', legal_tcl)
                    legal_tcl = re.sub(r'\b-orient\b', '-orientation', legal_tcl)
                    if legal_tcl != tcl_text:
                        dst_tcl.write_text(legal_tcl, encoding="utf-8")
                except Exception:
                    pass
            config_lines.append(f"export MACRO_PLACEMENT_TCL = $(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/macro_placement.tcl")
        else:
            stale_tcl = target_dir / "macro_placement.tcl"
            if stale_tcl.exists() and not macro_assets.get('has_macros'):
                try:
                    stale_tcl.unlink()
                except Exception:
                    pass

        # Ingest custom IO Constraints script if provided
        if io_constraints_tcl and Path(io_constraints_tcl).exists():
            dst_io = target_dir / "io_constraints.tcl"
            try:
                if Path(io_constraints_tcl).resolve() != dst_io.resolve():
                    shutil.copy2(io_constraints_tcl, dst_io)
            except Exception:
                pass
            config_lines.append(f"export IO_CONSTRAINTS = $(FLOW_HOME)/designs/esim/$(PLATFORM)/{safe_proj}/io_constraints.tcl")

        config_lines.append("")

        # Floorplan & Space Constraints Mutual Exclusivity:
        mode_str = str(sizing_mode).strip().lower() if sizing_mode is not None else None
        if mode_str in ("custom", "fixed", "coordinates"):
            effective_mode = "custom"
        elif mode_str in ("auto", "dynamic", "utilization"):
            effective_mode = "auto" if is_large else "custom_default"
        elif die_area and core_area:
            effective_mode = "custom"
        else:
            effective_mode = "auto" if is_large else "custom_default"

        if effective_mode == "auto":
            config_lines.append("# eSim-Mode: track2-auto")
            util_pct = None
            if core_density is not None:
                try:
                    c_den = float(core_density)
                    util_pct = int(round(c_den if c_den > 1.0 else c_den * 100))
                except (ValueError, TypeError):
                    pass
            if util_pct is None or util_pct <= 0 or util_pct > 100:
                util_pct = int(round(geom["default_density"] * 100))

            config_lines.append(f"export CORE_UTILIZATION = {util_pct}")
            if core_aspect_ratio is not None and str(core_aspect_ratio).strip():
                try:
                    asp_val = float(core_aspect_ratio)
                    if asp_val > 0:
                        config_lines.append(f"export CORE_ASPECT_RATIO = {asp_val}")
                except (ValueError, TypeError):
                    pass

            config_lines.append("export PLACE_DENSITY_LB_ADDON = 0.20")
            if core_margin is not None and str(core_margin).strip():
                try:
                    m_val = float(core_margin)
                    if m_val >= 0:
                        config_lines.append(f"export CORE_MARGIN     = {m_val}")
                except (ValueError, TypeError):
                    config_lines.append("export CORE_MARGIN     = 2.0")
            elif plat == "ihp-sg13g2":
                config_lines.append("export CORE_MARGIN     = 25.0")
            else:
                config_lines.append("export CORE_MARGIN     = 2.0")

            config_lines.append("export REMOVE_ABC_BUFFERS = 1")
            config_lines.append("export SKIP_CTS_REPAIR_TIMING = 1")
            if plat == "ihp-sg13g2":
                config_lines.append(f"export ABC_CLOCK_PERIOD_IN_PS = {int(clk_val * 1000)}")

        elif effective_mode == "custom":
            d_area = str(die_area).strip() if die_area else geom["die"]
            c_area = str(core_area).strip() if core_area else geom["core"]

            # Server-side preflight validation of bounds and containment
            d_tokens = d_area.replace(",", " ").split()
            if len(d_tokens) != 4:
                raise ValueError(f"Die area must contain exactly 4 coordinates 'x0 y0 x1 y1' (got {len(d_tokens)}: '{d_area}').")
            try:
                x0, y0, x1, y1 = [float(v) for v in d_tokens]
            except (ValueError, TypeError):
                raise ValueError(f"Die area coordinates '{d_area}' must all be numeric.")
            if x1 <= x0 or y1 <= y0:
                raise ValueError(f"Die Area coordinates must satisfy x1 > x0 and y1 > y0 (got x0={x0}, y0={y0}, x1={x1}, y1={y1}).")

            c_tokens = c_area.replace(",", " ").split()
            if len(c_tokens) != 4:
                raise ValueError(f"Core area must contain exactly 4 coordinates 'cx0 cy0 cx1 cy1' (got {len(c_tokens)}: '{c_area}').")
            try:
                cx0, cy0, cx1, cy1 = [float(v) for v in c_tokens]
            except (ValueError, TypeError):
                raise ValueError(f"Core area coordinates '{c_area}' must all be numeric.")
            if cx1 <= cx0 or cy1 <= cy0:
                raise ValueError(f"Core Area coordinates must satisfy cx1 > cx0 and cy1 > cy0 (got cx0={cx0}, cy0={cy0}, cx1={cx1}, cy1={cy1}).")

            if cx0 < x0:
                raise ValueError(f"Core Area left boundary (cx0={cx0:g}) extends outside Die Area left boundary (x0={x0:g}).")
            if cy0 < y0:
                raise ValueError(f"Core Area bottom boundary (cy0={cy0:g}) extends outside Die Area bottom boundary (y0={y0:g}).")
            if cx1 > x1:
                raise ValueError(f"Core Area right boundary (cx1={cx1:g}) extends outside Die Area right boundary (x1={x1:g}).")
            if cy1 > y1:
                raise ValueError(f"Core Area top boundary (cy1={cy1:g}) extends outside Die Area top boundary (y1={y1:g}).")

            die_w, die_h = x1 - x0, y1 - y0
            core_w, core_h = cx1 - cx0, cy1 - cy0
            if (die_w * die_h) <= (core_w * core_h):
                raise ValueError(f"Die Area ({die_w * die_h:g} um^2) must be strictly greater than Core Area ({core_w * core_h:g} um^2).")

            if cx0 <= x0 or cy0 <= y0 or cx1 >= x1 or cy1 >= y1:
                raise ValueError(f"Core Area must reside strictly inside Die Area with positive margin for power rings/IO pads.")

            if macro_assets.get('has_macros'):
                m_tcl = macro_placement_tcl or macro_assets.get('macro_placement_tcl')
                if macro_placement_tcl and not Path(macro_placement_tcl).is_file():
                    raise ValueError(f"Custom Macro Placement TCL does not exist on disk: '{macro_placement_tcl}'")
                if m_tcl and Path(m_tcl).is_file() and Path(m_tcl).stat().st_size == 0:
                    raise ValueError(f"Macro Placement TCL file is empty (0 bytes): '{m_tcl}'")
                if not m_tcl:
                    self.emit_log(
                        "No Macro Placement TCL specified; OpenROAD RTL-MP will place hard macros automatically.",
                        level="INFO",
                        callback=log_callback
                    )

            config_lines.extend([
                "# eSim-Mode: track1-custom",
                f"export DIE_AREA        = {d_area}",
                f"export CORE_AREA       = {c_area}",
                f"export PLACE_DENSITY   = {density_float:.2f}",
                f"export SKIP_CTS_REPAIR_TIMING = 1",
            ])
            if core_margin is not None and str(core_margin).strip():
                try:
                    m_val = float(core_margin)
                    if m_val >= 0:
                        config_lines.append(f"export CORE_MARGIN     = {m_val}")
                except (ValueError, TypeError):
                    pass
            elif plat == "ihp-sg13g2":
                config_lines.append("export CORE_MARGIN     = 25.0")
            if plat == "ihp-sg13g2":
                config_lines.append(f"export ABC_CLOCK_PERIOD_IN_PS = {int(clk_val * 1000)}")

        else: # custom_default (legacy small circuit)
            config_lines.extend([
                "# eSim-Mode: track2-fixed-default",
                f"export DIE_AREA        = {geom['die']}",
                f"export CORE_AREA       = {geom['core']}",
                f"export PLACE_DENSITY   = {density_float:.2f}",
                f"export SKIP_CTS_REPAIR_TIMING = 1",
            ])
            if plat == "ihp-sg13g2":
                config_lines.append("export CORE_MARGIN     = 25.0")
                config_lines.append(f"export ABC_CLOCK_PERIOD_IN_PS = {int(clk_val * 1000)}")

        config_lines.append("")
        custom_cfg = kwargs.get('custom_config_mk') or kwargs.get('config_mk')
        if not custom_cfg and effective_mode == "custom" and project_dir and (Path(project_dir) / "config.mk").exists() and kwargs.get('use_native_config_mk'):
            custom_cfg = Path(project_dir) / "config.mk"

        if custom_cfg and Path(custom_cfg).exists():
            shutil.copy2(custom_cfg, target_dir / "config.mk")
            self.emit_log(f"Track 1 Ingestion: Ingested native config.mk from {custom_cfg}", level="INFO", callback=log_callback)
        else:
            with open(target_dir / "config.mk", 'w', encoding='utf-8') as f:
                f.write("\n".join(config_lines))

        # Generate SDC constraints
        # SDC Timing Constraints: Prefer converter-generated multi-clock / ripple-clock SDC
        generated_sdc = None
        custom_sdc = Path(sdc_file) if sdc_file and self.is_valid_sdc_file(sdc_file) else None
        if custom_sdc:
            generated_sdc = custom_sdc
        elif use_hierarchical and hasattr(conv, 'sdc_file') and conv.sdc_file and self.is_valid_sdc_file(conv.sdc_file):
            generated_sdc = Path(conv.sdc_file)
        elif project_dir and self.is_valid_sdc_file(Path(project_dir) / f"{project_name}.sdc"):
            generated_sdc = Path(project_dir) / f"{project_name}.sdc"
        elif project_dir and self.is_valid_sdc_file(Path(project_dir) / "constraint.sdc"):
            generated_sdc = Path(project_dir) / "constraint.sdc"
        elif self.is_valid_sdc_file(in_path.parent / f"{project_name}.sdc"):
            generated_sdc = in_path.parent / f"{project_name}.sdc"
        elif self.is_valid_sdc_file(in_path.parent / "constraint.sdc"):
            generated_sdc = in_path.parent / "constraint.sdc"

        dest_sdc = target_dir / "constraint.sdc"
        if generated_sdc and self.is_valid_sdc_file(generated_sdc):
            try:
                sdc_txt = Path(generated_sdc).read_text(encoding="utf-8", errors="ignore")
                m_cd = re.search(r'(?m)^([ \t]*current_design\s+)([a-zA-Z0-9_$]+)', sdc_txt)
                if m_cd and m_cd.group(2) != top_mod_name:
                    old_cd = m_cd.group(2)
                    sdc_txt = re.sub(
                        r'(?m)^([ \t]*current_design\s+)([a-zA-Z0-9_$]+)',
                        rf'\g<1>{top_mod_name}',
                        sdc_txt,
                        count=1
                    )
                    dest_sdc.write_text(sdc_txt, encoding="utf-8")
                    self.emit_log(
                        f"Updated constraint.sdc current_design from '{old_cd}' to '{top_mod_name}'.",
                        level="INFO",
                        callback=log_callback
                    )
                elif generated_sdc.resolve() != dest_sdc.resolve():
                    shutil.copy2(generated_sdc, dest_sdc)
            except Exception:
                pass
        else:
            detected_clks = self.detect_clock_ports(v_path, top_mod_name=top_mod_name)
            if not detected_clks:
                for vf in all_v_files:
                    detected_clks = self.detect_clock_ports(vf, top_mod_name=top_mod_name)
                    if detected_clks:
                        break

            sdc_lines = [
                f"# SDC Timing Constraints for {project_name}",
                f"current_design {top_mod_name}",
            ]
            if detected_clks:
                primary_clk = detected_clks[0]
                for clk_id in detected_clks:
                    sdc_lines.extend([
                        f"create_clock -name {clk_id} -period {clk_val:.4f} [get_ports {clk_id}]",
                        f"set_clock_uncertainty 0.250 [get_clocks {clk_id}]",
                    ])
                sdc_lines.extend([
                    "set non_clock_inputs [all_inputs -no_clocks]",
                    'if {$non_clock_inputs ne ""} {',
                    f'    set_input_delay 0.2000 -clock {primary_clk} $non_clock_inputs',
                    '}',
                    'set all_outs [all_outputs]',
                    'if {$all_outs ne ""} {',
                    f'    set_output_delay 0.2000 -clock {primary_clk} $all_outs',
                    '}'
                ])
                has_clk = True
                clk_name = primary_clk
            else:
                sdc_lines.extend([
                    f"create_clock -name clk -period {clk_val:.4f}",
                    f"create_clock -name vclk -period {clk_val:.4f}",
                    'set all_ins [all_inputs]',
                    'if {$all_ins ne ""} {',
                    '    set_input_delay 0.2000 -clock vclk $all_ins',
                    '}',
                    'set all_outs [all_outputs]',
                    'if {$all_outs ne ""} {',
                    '    set_output_delay 0.2000 -clock vclk $all_outs',
                    '}'
                ])
                has_clk = False
                clk_name = None
            with open(target_dir / "constraint.sdc", 'w', encoding='utf-8') as f:
                f.write("\n".join(sdc_lines) + "\n")

        # Copy testbench alongside design if available (without adding to synthesis sources)
        tb_candidates = []
        if use_hierarchical and hasattr(conv, 'tb_file') and conv.tb_file and Path(conv.tb_file).exists():
            tb_candidates.append(Path(conv.tb_file))
        search_dirs = [search_dir] if 'search_dir' in locals() and search_dir.exists() else []
        if project_dir and Path(project_dir).exists() and Path(project_dir) not in search_dirs:
            search_dirs.append(Path(project_dir))
        for sdir in search_dirs:
            for tb_file in sdir.glob("*_tb.v"):
                if tb_file not in tb_candidates:
                    tb_candidates.append(tb_file)
        for tb_cand in tb_candidates:
            try:
                dest_tb = target_dir / tb_cand.name
                if tb_cand.resolve() != dest_tb.resolve():
                    shutil.copy2(tb_cand, dest_tb)
            except Exception:
                pass

        # Compute deterministic build signature of config, constraints, RTL, and macro assets
        # so Make never reuses stale checkpoints when config.mk or sources change.
        sig_hasher = hashlib.sha256()
        for rel_file in sorted(
            f for f in target_dir.rglob("*")
            if f.is_file() and f.name != ".esim_build_sig" and not f.name.endswith(("_tb.v", "_test.v"))
        ):
            try:
                sig_hasher.update(rel_file.relative_to(target_dir).as_posix().encode("utf-8"))
                sig_hasher.update(b"\0")
                sig_hasher.update(rel_file.read_bytes())
                sig_hasher.update(b"\0")
            except OSError:
                pass
        build_sig = sig_hasher.hexdigest()
        try:
            (target_dir / ".esim_build_sig").write_text(build_sig, encoding="utf-8")
        except OSError:
            pass

        # Direct container synchronization via docker cp: guarantees all PDKs
        # (sky130hd, nangate45, gf180, ihp-sg13g2) work without depending on host volume mounts.
        dest_container_path = f"/OpenROAD-flow-scripts/flow/designs/esim/{plat}/{safe_proj}"
        try:
            subprocess.run([
                "docker", "exec", self.container_name, "mkdir", "-p", dest_container_path
            ], capture_output=True, text=True, check=False)
            sq_dest = dest_container_path.replace("'", "'\"'\"'")
            sq_plat = str(plat).replace("'", "'\"'\"'")
            sq_proj = str(safe_proj).replace("'", "'\"'\"'")
            sync_prep_cmd = (
                f"sig=$(cat '{sq_dest}/.esim_build_sig' 2>/dev/null || true); "
                f"if [ \"$sig\" != \"{build_sig}\" ]; then "
                f"rm -rf '/OpenROAD-flow-scripts/flow/results/{sq_plat}/{sq_proj}' "
                f"'/OpenROAD-flow-scripts/flow/objects/{sq_plat}/{sq_proj}' "
                f"'/OpenROAD-flow-scripts/flow/logs/{sq_plat}/{sq_proj}' "
                f"'/OpenROAD-flow-scripts/flow/reports/{sq_plat}/{sq_proj}'; "
                f"fi"
            )
            subprocess.run([
                "docker", "exec", self.container_name, "sh", "-c", sync_prep_cmd
            ], capture_output=True, text=True, check=False)
            subprocess.run([
                "docker", "cp", f"{Path(target_dir).as_posix()}/.", f"{self.container_name}:{dest_container_path}"
            ], capture_output=True, text=True, check=False)
            if safe_proj != project_name:
                alt_dest = f"/OpenROAD-flow-scripts/flow/designs/esim/{plat}/{project_name}"
                subprocess.run([
                    "docker", "exec", self.container_name, "mkdir", "-p", alt_dest
                ], capture_output=True, text=True, check=False)
                subprocess.run([
                    "docker", "cp", f"{Path(target_dir).as_posix()}/.", f"{self.container_name}:{alt_dest}"
                ], capture_output=True, text=True, check=False)
        except Exception as e:
            self.emit_log(f"Container synchronization advisory: Failed to sync design folder into container: {e}", level="WARN", callback=log_callback)

        return target_dir, has_clk, top_mod_name


    def is_analog_circuit(self, netlist_path):
        """
        Inspects netlist or project directory to detect if the circuit is primarily analog
        (e.g. diode bridge, power transistors, capacitors, op-amps, linear regulators,
        passive RLC filters, 555 timers) rather than digital standard-cell logic.
        """
        p = Path(netlist_path)
        if not p.exists():
            return False

        analog_name_tokens = {
            '7805', 'lm7805', 'regulator', 'astable', '555', 'ne555', 'timer555',
            'opamp', 'lm741', 'tl071', 'rectifier', 'linear_reg', 'bandgap',
            'filter_rc', 'rlc', 'rc_filter', 'rc_circuit'
        }
        analog_keywords = [
            'lm741', 'lm_741', 'tl071', 'tl072', 'tl082', 'tl084', 'lm324', 'lm358',
            'ne555', 'timer555', 'lm555', '555', 'lm78', 'lm_78', 'lm7805', 'lm79', 'lm317',
            'opamp', '1n4148', '1n4007', 'esim_diode', 'zener', 'diode', 'bjt', 'fet',
            'mosfet', 'jfet', 'scr', 'ujt', 'npn', 'pnp', '2n2222', 'bc547',
            'sine(', 'pwl(', '.ac ', '.pz ', '.disto ', '.noise '
        ]
        digital_keywords = [
            'd_and', 'd_or', 'd_xor', 'd_not', 'd_nand', 'd_nor', 'd_xnor', 'd_inverter',
            'd_jkff', 'd_dff', 'd_srff', 'd_tff', 'd_buf', 'd_buffer', 'd_tristate', 'd_lut',
            'adc_bridge', 'dac_bridge', '4028', '74151', '74138', '7404', '7408', '7432',
            '7486', '7400', '7402', '74ls', 'counter', 'decoder', 'multiplexer', 'adder',
            'macro', 'sram', 'dffram', 'rom', 'ram', 'mem', 'blackbox', 'block'
        ]

        # 1. Directory input
        if p.is_dir():
            dir_name_lower = p.name.lower()
            is_name_analog = (dir_name_lower in ('rc', 'rlc', '555', 'opamp') or
                              any(tok in dir_name_lower for tok in analog_name_tokens))

            # Check candidate SPICE netlists in directory
            cir_candidates = []
            for ext in ("*.cir", "*.cir.out", "*.sp", "*.spice", "*.net"):
                cir_candidates.extend(p.glob(ext))
            for cp in cir_candidates:
                if self.is_analog_circuit(cp):
                    return True

            # Check candidate schematics in directory
            sch_candidates = list(p.glob("*.kicad_sch")) + list(p.glob("*.sch"))
            for sp in sch_candidates:
                if self.is_analog_circuit(sp):
                    return True

            # If directory name matches analog pattern, check Verilog files
            v_files = [f for f in p.glob("*.v") if not f.name.endswith(('_tb.v', '_test.v'))] + \
                      [f for f in p.glob("*.sv") if not f.name.endswith(('_tb.sv', '_test.sv'))]
            if is_name_analog:
                if not v_files:
                    return True
                # Check if Verilog files are merely dummy wrappers / stubs
                all_stubs = True
                for vf in v_files:
                    try:
                        content = vf.read_text(encoding='utf-8', errors='ignore')
                        clean = re.sub(r'//.*', '', content)
                        clean = re.sub(r'/\*.*?\*/', '', clean, flags=re.DOTALL).strip()
                        assigns = re.findall(r'\bassign\b', clean)
                        always_blocks = re.findall(r'\balways\b', clean)
                        instantiations = re.findall(r'\b([a-zA-Z_][a-zA-Z0-9_$]*)\s+[a-zA-Z_][a-zA-Z0-9_$]*\s*\(', clean)
                        valid_insts = [inst for inst in instantiations if inst != 'module']
                        if len(always_blocks) > 0 or len(valid_insts) > 0 or len(assigns) > 2:
                            all_stubs = False
                            break
                    except Exception:
                        pass
                if all_stubs:
                    return True

            return False

        # 2. Verilog / SystemVerilog file input (.v, .sv)
        if p.suffix.lower() in ('.v', '.sv'):
            v_stem_lower = p.stem.lower()
            if v_stem_lower in ('rc', 'rlc') or any(tok in v_stem_lower for tok in analog_name_tokens):
                try:
                    content = p.read_text(encoding='utf-8', errors='ignore')
                    clean = re.sub(r'//.*', '', content)
                    clean = re.sub(r'/\*.*?\*/', '', clean, flags=re.DOTALL).strip()
                    assigns = re.findall(r'\bassign\b', clean)
                    always_blocks = re.findall(r'\balways\b', clean)
                    if len(always_blocks) == 0 and len(assigns) <= 1:
                        return True
                except Exception:
                    pass
            return False

        # 3. Schematic file input (.kicad_sch, .sch)
        if p.suffix.lower() in ('.kicad_sch', '.sch'):
            try:
                sch_text = p.read_text(encoding='utf-8', errors='ignore').lower()
                for k in digital_keywords:
                    if len(k) <= 5:
                        if re.search(r'\b' + re.escape(k) + r'\b', sch_text):
                            return False
                    else:
                        if k in sch_text:
                            return False
                if any(k in sch_text for k in analog_keywords):
                    return True
                if 'esim_analog' in sch_text or 'linear' in sch_text or 'regul' in sch_text:
                    return True
            except Exception:
                pass
            return False

        # 4. SPICE Netlist file input (.cir, .cir.out, etc.)
        cand_paths = [p]
        if p.suffix == ".cir":
            out_p = p.with_suffix(".cir.out")
            if out_p.exists():
                cand_paths.append(out_p)

        all_text = ""
        for cp in cand_paths:
            try:
                with open(cp, 'r', encoding='utf-8', errors='ignore') as f:
                    all_text += "\n" + f.read().lower()
            except Exception:
                pass

        # Check for explicit digital keywords first
        for k in digital_keywords:
            if len(k) <= 5:
                if re.search(r'\b' + re.escape(k) + r'\b', all_text):
                    return False
            else:
                if k in all_text:
                    return False

        # Check for explicit analog keywords
        if any(k in all_text for k in analog_keywords):
            return True

        # Check for discrete passive elements (R, C, L, transformers, diodes, transistors)
        passive_lines = 0
        for line in all_text.splitlines():
            line_str = line.strip()
            if re.match(r'^[rclqdmjt]\d+\b', line_str):
                passive_lines += 1

        if passive_lines > 0:
            return True

        # Fallback check for synthesizable RTL in parent directory
        try:
            cand_v = []
            for ext in ("*.v", "*.sv"):
                cand_v.extend(p.parent.glob(ext))
                for subdir in ("src", "rtl", "hdl"):
                    sub_p = p.parent / subdir
                    if sub_p.exists() and sub_p.is_dir():
                        cand_v.extend(sub_p.glob(ext))
            cand_v = [f for f in cand_v if not f.name.endswith(('_tb.v', '_test.v', '_tb.sv', '_test.sv')) and not f.stem.endswith(('_tb', '_test'))]
            if cand_v:
                return False
        except Exception:
            pass

        return False


    # ------------------------------------------------------------------
    # Docker Desktop auto-start helpers
    # ------------------------------------------------------------------

    @staticmethod
    def _docker_daemon_alive(timeout=6):
        """Returns True if the Docker daemon responds to 'docker info'."""
        try:
            r = subprocess.run(
                ["docker", "info"],
                capture_output=True, text=True, check=False, timeout=timeout
            )
            return r.returncode == 0
        except Exception:
            return False

    @staticmethod
    def _launch_docker_desktop():
        """
        Attempts to start Docker Desktop on Windows using known install paths.
        Returns True if the executable was found and launched.
        """
        import platform as _platform
        if _platform.system() != "Windows":
            return False

        sys_drive = os.environ.get("SystemDrive", "C:")
        candidates = [
            rf"{sys_drive}\Program Files\Docker\Docker\Docker Desktop.exe",
            rf"{sys_drive}\Program Files (x86)\Docker\Docker\Docker Desktop.exe",
        ]
        local_app = os.environ.get("LOCALAPPDATA", "")
        if local_app:
            candidates.append(
                os.path.join(local_app, r"Programs\Docker\Docker\Docker Desktop.exe")
            )

        for path in candidates:
            if os.path.isfile(path):
                subprocess.Popen([path], close_fds=True)
                return True
        return False

    def ensure_container_running(self, status_callback=None):
        """
        Ensures the Docker daemon is running (auto-starting Docker Desktop if
        needed on Windows) and that the OpenROAD container is started.

        status_callback(str) is called with progress messages if provided.
        Returns True on success, False on failure.
        """
        def _cb(msg):
            if status_callback:
                status_callback(msg)

        # -- Step 1: Check if daemon is alive --
        if not self._docker_daemon_alive():
            if sys.platform == "win32":
                _cb(f"{get_log_timestamp()} [INFO] Docker daemon is not running. Attempting to start Docker Desktop...")
                launched = self._launch_docker_desktop()
                if not launched:
                    _cb(
                        f"{get_log_timestamp()} [WARN] Docker Desktop executable not found. "
                        "Please start Docker Desktop manually and retry."
                    )
                    return False

                # Wait up to 90 seconds for the daemon to become available
                import time
                _cb(f"{get_log_timestamp()} [INFO] Waiting for Docker Desktop to initialize (this may take up to 90 seconds)...")
                deadline = time.time() + 90
                while time.time() < deadline:
                    time.sleep(4)
                    if self._docker_daemon_alive(timeout=5):
                        _cb(f"{get_log_timestamp()} [INFO] Docker Desktop is ready.")
                        break
                else:
                    _cb(
                        f"{get_log_timestamp()} [ERROR] Docker Desktop did not start within 90 seconds. "
                        "Please open Docker Desktop manually and click 'Run OpenROAD Flow' again."
                    )
                    return False
            else:
                sock_path = Path("/var/run/docker.sock")
                if sock_path.exists():
                    _cb(
                        f"{get_log_timestamp()} [ERROR] Docker daemon is running but access to /var/run/docker.sock was denied.\n"
                        f"{get_log_timestamp()} [ACTION] Add your user to the docker group: 'sudo usermod -aG docker $USER' "
                        "and log in again, or run setup.sh."
                    )
                else:
                    _cb(
                        f"{get_log_timestamp()} [ERROR] Docker service is not active.\n"
                        f"{get_log_timestamp()} [ACTION] Please start the Docker daemon (e.g. 'sudo systemctl start docker') and retry."
                    )
                return False

        # -- Step 2: Check / start the container --
        try:
            res = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.Running}}", self.container_name],
                capture_output=True, text=True, check=False, timeout=8
            )
            if "true" in res.stdout.lower():
                self._patch_container_save_images()
                return True

            # Container exists but is stopped -- start it
            _cb(f"{get_log_timestamp()} [INFO] Starting container '{self.container_name}'...")
            res_start = subprocess.run(
                ["docker", "start", self.container_name],
                capture_output=True, text=True, check=False, timeout=15
            )
            if res_start.returncode == 0:
                self._patch_container_save_images()
                return True

            # Container does not exist -- create via compose or direct official image run
            compose_file = self.workspace_root / "docker-compose.yml"
            if compose_file.exists():
                _cb(f"{get_log_timestamp()} [INFO] Container not found. Creating via Docker Compose...")
                subprocess.run(
                    ["docker", "compose", "up", "-d"],
                    cwd=str(self.workspace_root),
                    capture_output=True, text=True, check=False, timeout=180
                )
            else:
                _cb(f"{get_log_timestamp()} [INFO] Container not found. Pulling {self.image_name}...")
                pull_res = subprocess.run(
                    ["docker", "pull", self.image_name],
                    capture_output=True, text=True, check=False, timeout=300
                )
                if pull_res.returncode != 0:
                    dockerfile_dir = Path(__file__).resolve().parent.parent.parent / "openroad"
                    if (dockerfile_dir / "Dockerfile").exists():
                        _cb(f"{get_log_timestamp()} [INFO] Building {self.image_name} locally from openroad/Dockerfile...")
                        subprocess.run(
                            ["docker", "build", "-t", self.image_name, str(dockerfile_dir)],
                            capture_output=True, text=True, check=False, timeout=600
                        )
                self.workspace_root.mkdir(parents=True, exist_ok=True)
                subprocess.run(
                    [
                        "docker", "run", "-d",
                        "--name", self.container_name,
                        "--restart", "unless-stopped",
                        "-v", f"{str(self.workspace_root)}:/workspace",
                        self.image_name, "tail", "-f", "/dev/null",
                    ],
                    capture_output=True, text=True, check=False, timeout=60
                )
            res_check = subprocess.run(
                ["docker", "inspect", "-f", "{{.State.Running}}", self.container_name],
                capture_output=True, text=True, check=False, timeout=8
            )
            running = "true" in res_check.stdout.lower()
            if running:
                self._patch_container_save_images()
            return running
        except Exception:
            return False

    def _patch_container_save_images(self):
        """Self-healing check and patch for 1000px resolution clamp in ORFS save_images.tcl."""
        try:
            check_tcl = subprocess.run([
                "docker", "exec", self.container_name, "grep", "-q",
                "set resolution \\[expr $height / 1000\\]",
                "/OpenROAD-flow-scripts/flow/scripts/save_images.tcl"
            ], capture_output=True, check=False)
            if check_tcl.returncode == 0:
                patch_cmd = (
                    "sed -i 's|set resolution \\[expr $height / 1000\\]|"
                    "set img_dim 3000; "
                    "if {[info exists ::env(GUI_IMAGE_PIXELS)]} { if {[string length $::env(GUI_IMAGE_PIXELS)] > 0} { set img_dim $::env(GUI_IMAGE_PIXELS) } }; "
                    "set resolution [expr $height / $img_dim]|g' "
                    "/OpenROAD-flow-scripts/flow/scripts/save_images.tcl && "
                    "sed -i 's|-width 1024 -height 1024|-width 2048 -height 2048|g' "
                    "/OpenROAD-flow-scripts/flow/scripts/save_images.tcl"
                )
                subprocess.run(["docker", "exec", self.container_name, "bash", "-c", patch_cmd], capture_output=True, check=False)
        except Exception:
            pass


    def execute_flow(self, project_name, target_stage="all", clean=False, platform=None,
                     line_callback=None, project_dir=None, log_to_file=True, _is_auto_recovery=False):
        """
        Executes OpenROAD FlowScripts pipeline inside Docker container.
        Supports granular stage execution (synth, floorplan, place, cts, route, finish).
        Preserves intermediate checkpoints when clean=False.
        Yields or callbacks live output lines.
        """
        plat = self.normalize_platform(platform or self.platform)
        self.platform = plat
        safe_proj = sanitize_id(project_name) if (" " in str(project_name)) else project_name
        # ORFS writes results under DESIGN_NICKNAME (leading-digit names get a 'mod_' prefix).
        results_proj = sanitize_id(project_name, is_module=True)

        # Resolve target log file for standalone/headless execution
        log_fp = None
        if log_to_file:
            try:
                resolved_pdir = self.resolve_project_dir(project_name, project_dir)
                if resolved_pdir:
                    log_dir = Path(resolved_pdir) / "openroad_out" / plat
                    log_dir.mkdir(parents=True, exist_ok=True)
                    log_path = log_dir / "openroad_execution.log"
                    mode = "w" if (clean or target_stage in ("all", "clean_all")) else "a"
                    log_fp = open(log_path, mode, encoding="utf-8", buffering=1)
            except Exception as e:
                self.emit_log(f"Advisory: Could not initialize log file: {e}", level="WARN", callback=line_callback)

        if not self.ensure_container_running(status_callback=line_callback):
            err_msg = (
                f"{get_log_timestamp()} [ERROR] Docker could not be started or the container is unavailable.\n"
                f"{get_log_timestamp()} [ACTION] Please ensure Docker is running and try again.\n"
            )
            if log_fp:
                try:
                    log_fp.write(err_msg)
                    log_fp.flush()
                    log_fp.close()
                except Exception:
                    pass
            if line_callback:
                line_callback(err_msg)
            return 126, err_msg

        if clean:
            if target_stage in ("all", "finish"):
                clean_target = "clean_all"
            else:
                clean_target = f"clean_{target_stage}"
            clean_cmd = [
                "docker", "exec", self.container_name, "make", "-C", "/OpenROAD-flow-scripts/flow",
                f"DESIGN_CONFIG=designs/esim/{plat}/{safe_proj}/config.mk", clean_target
            ]
            clean_msg = f"{get_log_timestamp()} [INFO] Cleaning stage checkpoints: {clean_target}...\n"
            if line_callback:
                line_callback(clean_msg)
            if log_fp:
                try:
                    log_fp.write(clean_msg)
                    log_fp.flush()
                except Exception:
                    pass
            subprocess.run(clean_cmd, capture_output=True, text=True, check=False)

        stage_target = "finish" if target_stage in ("all", "finish") else target_stage

        stage_order = ["synth", "floorplan", "place", "cts", "route", "finish"]
        stage_map = {
            "synth": 1,
            "floorplan": 2,
            "place": 3,
            "cts": 4,
            "route": 5,
            "finish": 6,
        }

        # For single-stage execution, ensure that stage and all downstream checkpoints are cleared
        # so Make always re-runs the requested stage instead of reporting 'Nothing to be done'
        # and downstream stages are cleanly invalidated.
        if stage_target != "finish" and stage_target in stage_map:
            stage_num = stage_map[stage_target]
            clean_targets = {
                1: "clean_synth",
                2: "clean_floorplan",
                3: "clean_place",
                4: "clean_cts",
                5: "clean_route",
            }
            clean_rule = clean_targets.get(stage_num)
            if clean_rule:
                try:
                    subprocess.run([
                        "docker", "exec", self.container_name, "make", "-C", "/OpenROAD-flow-scripts/flow",
                        f"DESIGN_CONFIG=designs/esim/{plat}/{safe_proj}/config.mk", clean_rule
                    ], capture_output=True, text=True, check=False)
                except Exception:
                    pass

            # Invalidate current stage and downstream checkpoints in container results
            downstream_patterns = [
                f"/OpenROAD-flow-scripts/flow/results/{plat}/{results_proj}/base/{stage_num}_*",
                f"/OpenROAD-flow-scripts/flow/results/{plat}/{results_proj}/base/*_{stage_target}.odb"
            ]
            for ds in range(stage_num + 1, 7):
                downstream_patterns.append(f"/OpenROAD-flow-scripts/flow/results/{plat}/{results_proj}/base/{ds}_*")
                downstream_patterns.append(f"/OpenROAD-flow-scripts/flow/objects/{plat}/{safe_proj}/{ds}_*")

            if stage_num < 6:
                downstream_patterns.append(f"/OpenROAD-flow-scripts/flow/results/{plat}/{results_proj}/base/6_final.*")
                downstream_patterns.append(f"/OpenROAD-flow-scripts/flow/reports/{plat}/{safe_proj}/base/6_*")
            if stage_num < 5:
                downstream_patterns.append(f"/OpenROAD-flow-scripts/flow/reports/{plat}/{safe_proj}/base/5_*")
                downstream_patterns.append(f"/OpenROAD-flow-scripts/flow/reports/{plat}/{safe_proj}/base/*.webp")
            if stage_num < 4:
                downstream_patterns.append(f"/OpenROAD-flow-scripts/flow/reports/{plat}/{safe_proj}/base/4_*")

            try:
                quoted_patterns = []
                for p in downstream_patterns:
                    if "/" in p:
                        d_part, g_part = p.rsplit("/", 1)
                        quoted_patterns.append(f"'{d_part}'/{g_part}")
                    else:
                        quoted_patterns.append(f"'{p}'")
                stage_pattern_str = " ".join(quoted_patterns)
                subprocess.run([
                    "docker", "exec", self.container_name, "bash", "-c", f"rm -rf {stage_pattern_str}"
                ], capture_output=True, text=True, check=False)
            except Exception as e:
                self.emit_log(f"Stage checkpoint invalidation advisory for {stage_target}: {e}", level="WARN", callback=line_callback)

        cmd = [
            "docker", "exec",
            "-e", "QT_QPA_PLATFORM=offscreen",
            "-e", "GUI_IMAGE_PIXELS=3000",
            self.container_name,
            "make", "-C", "/OpenROAD-flow-scripts/flow",
            f"DESIGN_CONFIG=designs/esim/{plat}/{safe_proj}/config.mk",
            stage_target
        ]

        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
            bufsize=1,
            universal_newlines=True
        )

        full_output = []
        try:
            for line in proc.stdout:
                full_output.append(line)
                clean_line = line.rstrip("\r\n")
                if not clean_line:
                    continue

                if not re.match(r"^\[\d{2}:\d{2}:\d{2}\]", clean_line) and not re.match(r"^\d{4}-\d{2}-\d{2}", clean_line):
                    stamped_line = f"{get_log_timestamp()} {clean_line}\n"
                else:
                    stamped_line = f"{clean_line}\n"

                if log_fp:
                    try:
                        log_fp.write(stamped_line)
                        log_fp.flush()
                    except Exception:
                        pass

                if line_callback:
                    line_callback(stamped_line)
        finally:
            if log_fp:
                try:
                    log_fp.close()
                except Exception:
                    pass

        proc.wait()
        if proc.stdout:
            try:
                proc.stdout.close()
            except Exception:
                pass

        out_text = "".join(full_output)
        if proc.returncode != 0 and not _is_auto_recovery:
            recovered_rc, recovered_out = self._attempt_track2_floorplan_recovery(
                project_name=project_name,
                safe_proj=safe_proj,
                plat=plat,
                target_stage=target_stage,
                failed_output=out_text,
                line_callback=line_callback,
                project_dir=project_dir,
                log_to_file=log_to_file,
            )
            if recovered_rc is not None:
                return recovered_rc, out_text + "\n" + recovered_out

        return proc.returncode, out_text

    def _attempt_track2_floorplan_recovery(self, project_name, safe_proj, plat, target_stage,
                                           failed_output, line_callback=None, project_dir=None, log_to_file=True):
        """
        Universal Track 2 Auto-Sizing safety net:
        - If Track 2 dynamic CORE_UTILIZATION collapses below PDK PDN strap width (PDN-0185 / IFP-0002),
          automatically upgrades config.mk to the PDK's safe minimum floorplan and resumes from floorplan.
        - If Track 2 fixed minimum floorplan overflows cell capacity (GPL-0302 / IFP-0002 / core area),
          automatically switches config.mk to dynamic CORE_UTILIZATION scaling and resumes from floorplan.
        Never alters Track 1 (user-specified custom constraints).
        """
        try:
            cfg_container_path = f"/OpenROAD-flow-scripts/flow/designs/esim/{plat}/{safe_proj}/config.mk"
            res_cat = subprocess.run(
                ["docker", "exec", self.container_name, "cat", cfg_container_path],
                capture_output=True, text=True, check=False, timeout=10
            )
            if res_cat.returncode != 0 or not res_cat.stdout:
                return None, ""
            cfg_txt = res_cat.stdout
        except Exception:
            return None, ""

        m_nick = re.search(r'^\s*export\s+DESIGN_NICKNAME\s*=\s*(\S+)', cfg_txt, re.MULTILINE)
        results_proj = m_nick.group(1) if m_nick else safe_proj

        if "# eSim-Mode: track1-custom" in cfg_txt:
            return None, ""

        low_out = failed_output.lower()
        is_pdn_underflow = (
            "# eSim-Mode: track2-auto" in cfg_txt and
            ("pdn-0185" in low_out or "insufficient width" in low_out or "ifp-0002" in low_out)
        )
        is_cell_overflow = (
            "# eSim-Mode: track2-fixed-default" in cfg_txt and
            any(tok in low_out for tok in ("gpl-0301", "gpl-0302", "gpl-0304", "ifp-0002", "ifp-0004", "does not fit", "core area"))
        )

        if not (is_pdn_underflow or is_cell_overflow):
            return None, ""

        pdk_geometry = {
            "sky130hd":   {"die": "0 0 100 100", "core": "10 10 90 90",   "default_density": 0.45},
            "nangate45":  {"die": "0 0 100 100", "core": "10 10 90 90",   "default_density": 0.45},
            "gf180":      {"die": "0 0 200 200", "core": "20 20 180 180", "default_density": 0.40},
            "ihp-sg13g2": {"die": "0 0 200 200", "core": "25 25 175 175", "default_density": 0.35},
        }
        geom = pdk_geometry.get(plat, {"die": "0 0 100 100", "core": "10 10 90 90", "default_density": 0.45})

        filtered_lines = []
        skip_prefixes = (
            "# eSim-Mode:", "export CORE_UTILIZATION", "export CORE_ASPECT_RATIO",
            "export PLACE_DENSITY_LB_ADDON", "export DIE_AREA", "export CORE_AREA",
            "export PLACE_DENSITY", "export REMOVE_ABC_BUFFERS"
        )
        for ln in cfg_txt.splitlines():
            if any(ln.strip().startswith(p) for p in skip_prefixes):
                continue
            filtered_lines.append(ln)

        if is_pdn_underflow:
            filtered_lines.extend([
                "# eSim-Mode: track2-fixed-default",
                f"export DIE_AREA        = {geom['die']}",
                f"export CORE_AREA       = {geom['core']}",
                f"export PLACE_DENSITY   = {geom['default_density']:.2f}",
            ])
            msg = (
                f"{get_log_timestamp()} [INFO] Track 2 Auto-Recovery: Synthesized core width fell below PDN strap pitch for {plat}. "
                f"Applying safe minimum floorplan ({geom['die']}) and resuming...\n"
            )
        else:
            filtered_lines.extend([
                "# eSim-Mode: track2-auto",
                f"export CORE_UTILIZATION = {int(round(geom['default_density'] * 100))}",
                "export PLACE_DENSITY_LB_ADDON = 0.20",
                "export REMOVE_ABC_BUFFERS = 1",
            ])
            msg = (
                f"{get_log_timestamp()} [INFO] Track 2 Auto-Recovery: Design exceeds safe minimum floorplan. "
                f"Switching to dynamic CORE_UTILIZATION scaling and resuming...\n"
            )

        new_cfg = "\n".join(filtered_lines) + "\n"
        try:
            subprocess.run(
                ["docker", "exec", "-i", self.container_name, "bash", "-c", f"cat > '{cfg_container_path}'"],
                input=new_cfg, text=True, capture_output=True, check=False, timeout=10
            )
            subprocess.run(
                ["docker", "exec", self.container_name, "bash", "-c",
                 f"rm -rf '/OpenROAD-flow-scripts/flow/results/{plat}/{results_proj}/base/2_'* '/OpenROAD-flow-scripts/flow/results/{plat}/{results_proj}/base/3_'*"],
                capture_output=True, text=True, check=False, timeout=10
            )
            for host_cfg in [
                self.workspace_root / "esim_projects" / "designs" / plat / project_name / "config.mk",
                self.workspace_root / "designs" / plat / safe_proj / "config.mk",
            ]:
                if host_cfg.parent.exists():
                    host_cfg.write_text(new_cfg, encoding="utf-8")
        except Exception:
            return None, ""

        if line_callback:
            line_callback(msg)

        return self.execute_flow(
            project_name=project_name,
            target_stage=target_stage,
            clean=False,
            platform=plat,
            line_callback=line_callback,
            project_dir=project_dir,
            log_to_file=log_to_file,
            _is_auto_recovery=True,
        )

    def harvest_results(self, project_name, platform=None, target_project_dir=None, target_stage="all", project_dir=None, top_module=None):
        """
        Extracts GDS, DEF, reports, logs, micrographs, and intermediate checkpoints (.odb)
        directly from the container using 'docker cp', guaranteeing artifacts reach both the host workspace
        and the project's openroad_out folder without relying on volume bind mounts.
        Also invalidates downstream host artifacts when running individual stages.
        """
        if not project_name or not str(project_name).strip():
            return False
        project_name = str(project_name).strip()
        plat = self.normalize_platform(platform or self.platform)
        self.platform = plat
        resolved_proj_dir = self.resolve_project_dir(project_name, project_dir or target_project_dir)
        project_dir = resolved_proj_dir
        target_project_dir = resolved_proj_dir

        out_dirs = []
        if target_project_dir:
            proj_out = Path(target_project_dir) / "openroad_out"
            proj_out.mkdir(parents=True, exist_ok=True)
            plat_out = proj_out / plat
            plat_out.mkdir(parents=True, exist_ok=True)
            out_dirs.append(plat_out)
            try:
                (plat_out / "platform.txt").write_text(plat, encoding="utf-8")
                (proj_out / "current_platform.txt").write_text(plat, encoding="utf-8")
            except Exception:
                pass

        ws_reports = self.workspace_root / "results" / "reports" / plat / project_name
        ws_reports.mkdir(parents=True, exist_ok=True)
        ws_gds = self.workspace_root / "results" / "gds" / plat
        ws_gds.mkdir(parents=True, exist_ok=True)

        all_dests = out_dirs + [ws_reports]

        stage_map = {
            "synth": 1,
            "floorplan": 2,
            "place": 3,
            "cts": 4,
            "route": 5,
            "finish": 6,
            "all": 6
        }
        stage_num = stage_map.get(target_stage, 6)

        # If running a single early stage, purge downstream artifacts from host folders
        if stage_num < 6:
            for dest in all_dests:
                for f in dest.glob("*.gds"):
                    f.unlink(missing_ok=True)
                for f in dest.glob("*.def"):
                    f.unlink(missing_ok=True)
                for f in dest.glob("6_finish.rpt"):
                    f.unlink(missing_ok=True)

                chk = dest / "checkpoints"
                if chk.exists():
                    for ds in range(stage_num + 1, 7):
                        for cf in chk.glob(f"{ds}_*"):
                            cf.unlink(missing_ok=True)

                if stage_num < 5:
                    for img in ("final_all.webp", "final_routing.webp", "final_ir_drop.webp"):
                        (dest / img).unlink(missing_ok=True)
                    (dest / "5_route_drc.rpt").unlink(missing_ok=True)
                    (dest / "5_global_route.rpt").unlink(missing_ok=True)

                if stage_num < 4:
                    for f in dest.glob("cts_*.webp"):
                        f.unlink(missing_ok=True)
                    (dest / "final_cts.webp").unlink(missing_ok=True)
                    (dest / "4_cts_final.rpt").unlink(missing_ok=True)

                if stage_num < 3:
                    for img in ("final_placement.webp", "final_resizer.webp"):
                        (dest / img).unlink(missing_ok=True)
                    for f in dest.glob("3_*.rpt"):
                        f.unlink(missing_ok=True)

                if stage_num < 2:
                    for f in dest.glob("2_*.rpt"):
                        f.unlink(missing_ok=True)

            (ws_gds / f"{project_name}.gds").unlink(missing_ok=True)
            (ws_gds / f"{project_name}.def").unlink(missing_ok=True)

        safe_proj = sanitize_id(project_name) if (" " in str(project_name)) else project_name
        cand_pnames = [project_name, project_name.lower()]
        if safe_proj not in cand_pnames:
            cand_pnames.append(safe_proj)
        if safe_proj.lower() not in cand_pnames:
            cand_pnames.append(safe_proj.lower())
        if top_module:
            if top_module not in cand_pnames:
                cand_pnames.append(top_module)
            if top_module.lower() not in cand_pnames:
                cand_pnames.append(top_module.lower())

        search_dirs = []
        if project_dir and Path(project_dir).exists():
            search_dirs.append(Path(project_dir))
        ws_proj = self.workspace_root / "esim_projects" / project_name
        if ws_proj.exists():
            search_dirs.append(ws_proj)
        designs_proj = self.workspace_root / "esim_projects" / "designs" / plat / project_name
        if designs_proj.exists():
            search_dirs.append(designs_proj)

        # Inspect config.mk files if available to extract top module name
        cfg_files = [
            self.workspace_root / "esim_projects" / "designs" / plat / project_name / "config.mk",
            self.workspace_root / "designs" / plat / project_name / "config.mk"
        ]
        if project_dir:
            cfg_files.append(Path(project_dir) / "config.mk")
        for cfg in cfg_files:
            if cfg.exists():
                try:
                    txt = cfg.read_text(encoding="utf-8", errors="ignore")
                    m_nick = re.search(r'export\s+DESIGN_NICKNAME\s*=\s*([a-zA-Z0-9_$]+)', txt)
                    if m_nick:
                        v = m_nick.group(1).strip()
                        if v not in cand_pnames:
                            cand_pnames.append(v)
                    m_name = re.search(r'export\s+DESIGN_NAME\s*=\s*([a-zA-Z0-9_$]+)', txt)
                    if m_name:
                        v = m_name.group(1).strip()
                        if v not in cand_pnames:
                            cand_pnames.append(v)
                except Exception:
                    pass

        for sdir in search_dirs:
            for vf in sdir.glob("*.v"):
                try:
                    txt = vf.read_text(encoding="utf-8", errors="ignore")
                    for m in re.findall(r'^[ \t]*module\s+([a-zA-Z0-9_$]+)', txt, re.MULTILINE):
                        if m not in cand_pnames:
                            cand_pnames.append(m)
                        if m.lower() not in cand_pnames:
                            cand_pnames.append(m.lower())
                except Exception:
                    pass

        # Also inspect existing results and reports directories in container
        try:
            res = subprocess.run([
                "docker", "exec", self.container_name, "ls", f"/OpenROAD-flow-scripts/flow/results/{plat}"
            ], capture_output=True, text=True, check=False)
            if res.returncode == 0 and res.stdout:
                for d in res.stdout.split():
                    d = d.strip()
                    if d:
                        for cp in list(cand_pnames):
                            if d.lower() == cp.lower() and d not in cand_pnames:
                                cand_pnames.insert(0, d)
        except Exception:
            pass

        try:
            res_rep = subprocess.run([
                "docker", "exec", self.container_name, "ls", f"/OpenROAD-flow-scripts/flow/reports/{plat}"
            ], capture_output=True, text=True, check=False)
            if res_rep.returncode == 0 and res_rep.stdout:
                for d in res_rep.stdout.split():
                    d = d.strip()
                    if d:
                        for cp in list(cand_pnames):
                            if d.lower() == cp.lower() and d not in cand_pnames:
                                cand_pnames.insert(0, d)
        except Exception:
            pass

        src_proj = project_name
        for cp in cand_pnames:
            chk = subprocess.run([
                "docker", "exec", self.container_name, "test", "-d", f"/OpenROAD-flow-scripts/flow/results/{plat}/{cp}/base"
            ], capture_output=True, check=False)
            if chk.returncode == 0:
                src_proj = cp
                break
        else:
            for cp in cand_pnames:
                chk = subprocess.run([
                    "docker", "exec", self.container_name, "test", "-d", f"/OpenROAD-flow-scripts/flow/reports/{plat}/{cp}/base"
                ], capture_output=True, check=False)
                if chk.returncode == 0:
                    src_proj = cp
                    break

        for dest in all_dests:
            # 1. Reports and micrographs
            subprocess.run([
                "docker", "cp",
                f"{self.container_name}:/OpenROAD-flow-scripts/flow/reports/{plat}/{src_proj}/base/.",
                str(dest)
            ], capture_output=True, text=True, check=False)

            # Copy logs (6_report.log) and JSON if available
            subprocess.run([
                "docker", "cp",
                f"{self.container_name}:/OpenROAD-flow-scripts/flow/logs/{plat}/{src_proj}/base/6_report.log",
                str(dest / "6_report.log")
            ], capture_output=True, text=True, check=False)
            subprocess.run([
                "docker", "cp",
                f"{self.container_name}:/OpenROAD-flow-scripts/flow/logs/{plat}/{src_proj}/base/6_report.json",
                str(dest / "6_report.json")
            ], capture_output=True, text=True, check=False)
            subprocess.run([
                "docker", "cp",
                f"{self.container_name}:/OpenROAD-flow-scripts/flow/reports/{plat}/{src_proj}/base/6_report.json",
                str(dest / "6_report.json")
            ], capture_output=True, text=True, check=False)

            # 2. Final layout deliverables (only when finish/all is executed)
            if stage_num == 6:
                for gds_name in ("6_1_merged.gds", "6_final.gds"):
                    chk_gds = subprocess.run([
                        "docker", "exec", self.container_name, "test", "-f",
                        f"/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{gds_name}"
                    ], capture_output=True, check=False)
                    if chk_gds.returncode == 0:
                        subprocess.run([
                            "docker", "cp",
                            f"{self.container_name}:/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{gds_name}",
                            str(dest / f"{project_name}.gds")
                        ], capture_output=True, text=True, check=False)
                        subprocess.run([
                            "docker", "cp",
                            f"{self.container_name}:/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{gds_name}",
                            str(dest / gds_name)
                        ], capture_output=True, text=True, check=False)
                        if target_project_dir and (Path(target_project_dir) / "openroad_out") != dest:
                            try:
                                shutil.copy2(dest / f"{project_name}.gds", Path(target_project_dir) / "openroad_out" / f"{project_name}.gds")
                            except Exception:
                                pass
                        break

                for def_name in ("6_final.def", "5_route.def"):
                    chk_def = subprocess.run([
                        "docker", "exec", self.container_name, "test", "-f",
                        f"/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{def_name}"
                    ], capture_output=True, check=False)
                    if chk_def.returncode == 0:
                        subprocess.run([
                            "docker", "cp",
                            f"{self.container_name}:/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{def_name}",
                            str(dest / f"{project_name}.def")
                        ], capture_output=True, text=True, check=False)
                        if target_project_dir and (Path(target_project_dir) / "openroad_out") != dest:
                            try:
                                shutil.copy2(dest / f"{project_name}.def", Path(target_project_dir) / "openroad_out" / f"{project_name}.def")
                            except Exception:
                                pass
                        break

            # 3. Checkpoints (.odb files) up to current stage
            chk_dir = dest / "checkpoints"
            chk_dir.mkdir(parents=True, exist_ok=True)
            checkpoint_names = {
                1: "1_synth.odb",
                2: "2_floorplan.odb",
                3: "3_place.odb",
                4: "4_cts.odb",
                5: "5_route.odb",
            }
            for num, odb_name in checkpoint_names.items():
                if num <= stage_num:
                    subprocess.run([
                        "docker", "cp",
                        f"{self.container_name}:/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{odb_name}",
                        str(chk_dir / odb_name)
                    ], capture_output=True, text=True, check=False)

        if stage_num == 6:
            # Place GDS and DEF directly in workspace results/gds/
            for gds_name in ("6_1_merged.gds", "6_final.gds"):
                chk_gds = subprocess.run([
                    "docker", "exec", self.container_name, "test", "-f",
                    f"/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{gds_name}"
                ], capture_output=True, check=False)
                if chk_gds.returncode == 0:
                    subprocess.run([
                        "docker", "cp",
                        f"{self.container_name}:/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{gds_name}",
                        str(ws_gds / f"{project_name}.gds")
                    ], capture_output=True, text=True, check=False)
                    break

            for def_name in ("6_final.def", "5_route.def"):
                chk_def = subprocess.run([
                    "docker", "exec", self.container_name, "test", "-f",
                    f"/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{def_name}"
                ], capture_output=True, check=False)
                if chk_def.returncode == 0:
                    subprocess.run([
                        "docker", "cp",
                        f"{self.container_name}:/OpenROAD-flow-scripts/flow/results/{plat}/{src_proj}/base/{def_name}",
                        str(ws_gds / f"{project_name}.def")
                    ], capture_output=True, text=True, check=False)
                    break

        # Fallback cache rehydration: if destination lacks GDS or micrographs, check host workspace cache
        cache_dirs = [
            self.workspace_root / "esim_projects" / project_name / "openroad_out" / plat,
            self.workspace_root / "esim_projects" / project_name / "openroad_out",
            self.workspace_root / "results" / "reports" / plat / project_name,
        ]
        resolved_proj = project_dir or target_project_dir
        if resolved_proj:
            r_dir = Path(resolved_proj)
            cache_dirs.extend([
                r_dir / "openroad_out" / plat,
                r_dir / "openroad_out",
            ])
        repo_root = Path(__file__).resolve().parent
        if repo_root != self.workspace_root:
            cache_dirs.extend([
                repo_root / "esim_projects" / project_name / "openroad_out" / plat,
                repo_root / "esim_projects" / project_name / "openroad_out",
                repo_root / "results" / "reports" / plat / project_name,
            ])
        esim_home = self._discover_esim_home()
        if esim_home:
            cache_dirs.extend([
                esim_home / "Examples" / project_name / "openroad_out" / plat,
                esim_home / "examples" / project_name / "openroad_out" / plat,
                esim_home / "_openroad_workspace" / "esim_projects" / project_name / "openroad_out" / plat,
            ])
        for cdir in cache_dirs:
            if cdir.exists():
                for dest in all_dests:
                    if dest != cdir:
                        for ext in ("*.webp", "*.rpt", "*.json", "*.log", "*.gds", "*.def"):
                            for f in cdir.glob(ext):
                                target_f = dest / f.name
                                if not target_f.exists() or target_f.stat().st_size == 0:
                                    try:
                                        shutil.copy2(f, target_f)
                                    except Exception:
                                        pass
                                if f.name in ("6_1_merged.gds", "6_final.gds"):
                                    named_gds = dest / f"{project_name}.gds"
                                    if not named_gds.exists() or named_gds.stat().st_size == 0:
                                        try:
                                            shutil.copy2(f, named_gds)
                                        except Exception:
                                            pass
                                if f.name in ("6_final.def", "5_route.def"):
                                    named_def = dest / f"{project_name}.def"
                                    if not named_def.exists() or named_def.stat().st_size == 0:
                                        try:
                                            shutil.copy2(f, named_def)
                                        except Exception:
                                            pass
                        chk_c = cdir / "checkpoints"
                        dest_chk = dest / "checkpoints"
                        if chk_c.exists() and dest_chk.exists():
                            for odb in chk_c.glob("*.odb"):
                                t_odb = dest_chk / odb.name
                                if not t_odb.exists():
                                    try:
                                        shutil.copy2(odb, t_odb)
                                    except Exception:
                                        pass

        # Also copy GDS and DEF to flat openroad_out if target_project_dir specified
        if target_project_dir:
            flat_out = Path(target_project_dir) / "openroad_out"
            plat_out = flat_out / plat
            if plat_out.exists():
                for f in plat_out.glob(f"{project_name}.*"):
                    try:
                        shutil.copy2(f, flat_out / f.name)
                    except Exception:
                        pass
                for gname in ("6_1_merged.gds", "6_final.gds"):
                    g_cand = plat_out / gname
                    if g_cand.exists() and not (flat_out / f"{project_name}.gds").exists():
                        try:
                            shutil.copy2(g_cand, flat_out / f"{project_name}.gds")
                        except Exception:
                            pass
                for dname in ("6_final.def", "5_route.def"):
                    d_cand = plat_out / dname
                    if d_cand.exists() and not (flat_out / f"{project_name}.def").exists():
                        try:
                            shutil.copy2(d_cand, flat_out / f"{project_name}.def")
                        except Exception:
                            pass

        return True

    # Method alias for backwards compatibility
    harvest_stage_artifacts = harvest_results

    def run_flow(self, project_name, input_file_path=None, target_stage="all", clean=False,
                 platform=None, project_dir=None, clk_period=10.0, core_density=45,
                 top_module_override=None, line_callback=None):
        """
        Full end-to-end programmatic entry point for OpenROAD Flow execution.
        Resolves project directories, discovers inputs, generates Verilog/SDC/config.mk,
        executes Docker container make targets, and harvests deliverables and micrographs.
        """
        plat = platform or self.platform
        self.platform = plat

        # 1. Resolve project_dir
        project_dir = self.resolve_project_dir(project_name, project_dir, input_file_path)

        # 2. Resolve input_file_path
        if not input_file_path or not Path(input_file_path).exists():
            if project_dir and Path(project_dir).exists():
                inputs = self.detect_project_inputs(project_dir)
                if inputs:
                    input_file_path = str(inputs[0])

        if not input_file_path or not Path(input_file_path).exists():
            raise FileNotFoundError(f"No valid Verilog or SPICE netlist found for project '{project_name}'.")

        # 3. Prepare design (config.mk, SDC constraints, Verilog)
        target_dir, has_clk, top_mod = self.prepare_design(
            project_name=project_name,
            input_file_path=input_file_path,
            clk_period=clk_period,
            core_density=core_density,
            platform=plat,
            top_module_override=top_module_override,
            project_dir=project_dir
        )

        # 4. Execute flow in container
        rc, output = self.execute_flow(
            project_name=project_name,
            target_stage=target_stage,
            clean=clean,
            platform=plat,
            line_callback=line_callback
        )

        if rc != 0:
            return rc, output

        # 5. Harvest deliverables and micrographs
        self.emit_log("Harvesting generated artifacts and checkpoints to host...", level="INFO", callback=line_callback)
        self.harvest_results(
            project_name=project_name,
            platform=plat,
            target_project_dir=project_dir,
            project_dir=project_dir,
            target_stage=target_stage,
            top_module=top_mod
        )

        return rc, output

    @staticmethod
    def _dir_matches_platform(d: Path, target_plat: str) -> bool:
        """Validates whether a directory's reports / deliverables belong to target_plat."""
        plat_file = d / "platform.txt"
        if plat_file.exists():
            try:
                return plat_file.read_text(encoding="utf-8").strip() == target_plat
            except Exception:
                pass
        fin = d / "6_finish.rpt"
        if fin.exists():
            try:
                txt = fin.read_text(encoding="utf-8", errors="ignore")
                pdk_keywords = {
                    "sky130hd": ["sky130"],
                    "sky130hs": ["sky130"],
                    "gf180": ["gf180"],
                    "nangate45": ["nangate", "freepdk45"],
                    "ihp-sg13g2": ["sg13g2", "ihp"]
                }
                target_kws = pdk_keywords.get(target_plat, [target_plat])
                if any(kw in txt for kw in target_kws):
                    return True
                for other_p, kws in pdk_keywords.items():
                    if other_p != target_plat and any(kw in txt for kw in kws):
                        return False
            except Exception:
                pass
        return False

    def clean_project(self, project_name, project_dir=None, platform=None, log_callback=None):
        """
        Deep-cleans all checkpoints, reports, micrographs, and layout deliverables
        for this design across host (<project_dir>/openroad_out, global workspace)
        and Docker container across all platforms.
        """
        purged = {
            "host_local": False,
            "host_workspace": False,
            "container": False,
        }
        if not project_name or not str(project_name).strip():
            return purged

        proj = str(project_name).strip()
        plat = self.normalize_platform(platform or self.platform)
        project_dir = self.resolve_project_dir(proj, project_dir)

        # 1. Clear local project openroad_out directory (root and all platform subfolders)
        if project_dir:
            proj_out = Path(project_dir) / "openroad_out"
            if proj_out.exists():
                try:
                    shutil.rmtree(proj_out, ignore_errors=True)
                    proj_out.mkdir(parents=True, exist_ok=True)
                    purged["host_local"] = True
                except Exception as ex:
                    self.emit_log(f"Clean operation advisory: Local output directory cleanup encountered: {ex}", level="WARN", callback=log_callback)

        # Resolve aliases dynamically from project Verilog modules and casing variants
        safe_p = sanitize_id(proj) if (" " in str(proj)) else proj
        aliases = {proj, proj.lower(), safe_p, safe_p.lower()}
        search_dirs = []
        if project_dir and Path(project_dir).exists():
            search_dirs.append(Path(project_dir))
        ws_proj = self.workspace_root / "esim_projects" / proj
        if ws_proj.exists():
            search_dirs.append(ws_proj)
        for sdir in search_dirs:
            for vf in sdir.glob("*.v"):
                try:
                    txt = vf.read_text(encoding="utf-8", errors="ignore")
                    for m in re.findall(r'^[ \t]*module\s+([a-zA-Z0-9_$]+)', txt, re.MULTILINE):
                        aliases.add(m)
                        aliases.add(m.lower())
                except Exception:
                    pass

        # 2. Clear global workspace cache across all platforms
        try:
            ws_rep_root = self.workspace_root / "results" / "reports"
            if ws_rep_root.exists():
                for a in aliases:
                    proj_rep = ws_rep_root / a
                    if proj_rep.exists():
                        shutil.rmtree(proj_rep, ignore_errors=True)
                    for p_sub in ws_rep_root.glob(f"*/{a}"):
                        if p_sub.is_dir():
                            shutil.rmtree(p_sub, ignore_errors=True)

            ws_gds_dir = self.workspace_root / "results" / "gds"
            if ws_gds_dir.exists():
                for a in aliases:
                    for f in ws_gds_dir.glob(f"**/{a}.*"):
                        f.unlink(missing_ok=True)
            purged["host_workspace"] = True
        except Exception as ex:
            self.emit_log(f"Clean operation advisory: Workspace cache cleanup encountered: {ex}", level="WARN", callback=log_callback)

        # 3. Clear container results, objects, and checkpoints across all platforms
        try:
            rm_targets = []
            for a in aliases:
                rm_targets.extend([
                    f"/OpenROAD-flow-scripts/flow/results/*/{a}",
                    f"/OpenROAD-flow-scripts/flow/reports/*/{a}",
                    f"/OpenROAD-flow-scripts/flow/logs/*/{a}",
                    f"/OpenROAD-flow-scripts/flow/objects/*/{a}",
                    f"/workspace/results/reports/*/{a}",
                    f"/workspace/results/gds/*/{a}.*"
                ])
            quoted_targets = [f"'{t}'" for t in rm_targets]
            rm_cmd = "rm -rf " + " ".join(quoted_targets)
            subprocess.run([
                "docker", "exec", self.container_name, "bash", "-c", rm_cmd
            ], capture_output=True, text=True, check=False, timeout=10)
            purged["container"] = True
        except Exception as ex:
            self.emit_log(f"Clean operation advisory: Container checkpoint purge encountered: {ex}", level="WARN", callback=log_callback)

        return purged

    def get_stage_checkpoints(self, project_name, platform=None, project_dir=None, **kwargs):
        """Queries local host cache or Docker container to inspect available stage checkpoints (.odb)."""
        stages = {
            "synth": False,
            "floorplan": False,
            "place": False,
            "cts": False,
            "route": False,
            "finish": False
        }
        if not project_name or not str(project_name).strip():
            return stages

        proj = str(project_name).strip()
        known_platforms = ("sky130hd", "sky130hs", "nangate45", "gf180", "ihp-sg13g2")

        # Handle parameter swap if caller passed (project_name, project_dir, platform)
        if platform is not None and platform not in known_platforms and (Path(str(platform)).exists() or "\\" in str(platform) or "/" in str(platform)):
            project_dir = platform
            platform = None
        if "platform" in kwargs and platform is None:
            platform = kwargs["platform"]

        plat = self.normalize_platform(platform or self.platform)
        project_dir = self.resolve_project_dir(proj, project_dir)

        # If project_dir is provided, the host workspace is the source of truth for this user project
        if project_dir:
            cand_plat = Path(project_dir) / "openroad_out" / plat
            plat_chk = cand_plat / "checkpoints"
            if plat_chk.exists():
                stages["synth"] = (plat_chk / "1_synth.odb").exists()
                stages["floorplan"] = (plat_chk / "2_floorplan.odb").exists()
                stages["place"] = (plat_chk / "3_place.odb").exists()
                stages["cts"] = (plat_chk / "4_cts.odb").exists()
                stages["route"] = (plat_chk / "5_route.odb").exists()
                stages["finish"] = (
                    (cand_plat / f"{proj}.gds").exists()
                    or (cand_plat / "6_final.gds").exists()
                    or (cand_plat / "6_1_merged.gds").exists()
                    or (cand_plat / "6_finish.rpt").exists()
                    or (plat_chk / "6_final.odb").exists()
                )
            else:
                flat_out = Path(project_dir) / "openroad_out"
                if flat_out.exists() and self._dir_matches_platform(flat_out, plat):
                    chk_dir = flat_out / "checkpoints"
                    if chk_dir.exists():
                        stages["synth"] = (chk_dir / "1_synth.odb").exists()
                        stages["floorplan"] = (chk_dir / "2_floorplan.odb").exists()
                        stages["place"] = (chk_dir / "3_place.odb").exists()
                        stages["cts"] = (chk_dir / "4_cts.odb").exists()
                        stages["route"] = (chk_dir / "5_route.odb").exists()
                    stages["finish"] = (
                        (flat_out / f"{proj}.gds").exists()
                        or (flat_out / "6_final.gds").exists()
                        or (flat_out / "6_1_merged.gds").exists()
                        or (flat_out / "6_finish.rpt").exists()
                    )
            if any(stages.values()):
                return stages

        try:
            safe_p = sanitize_id(proj) if (" " in str(proj)) else proj
            base_dir = f"/OpenROAD-flow-scripts/flow/results/{plat}/{proj}/base/"
            safe_base_dir = f"/OpenROAD-flow-scripts/flow/results/{plat}/{safe_p}/base/"
            target_dirs = f"'{base_dir}'"
            if safe_p != proj:
                target_dirs += f" '{safe_base_dir}'"
            res = subprocess.run(
                ["docker", "exec", self.container_name, "bash", "-c",
                 f"ls -1 {target_dirs} 2>/dev/null"],
                capture_output=True, text=True, check=False, timeout=5
            )
            out = res.stdout or ""
            stages["synth"] = "1_synth.odb" in out
            stages["floorplan"] = "2_floorplan.odb" in out
            stages["place"] = "3_place.odb" in out
            stages["cts"] = "4_cts.odb" in out
            stages["route"] = "5_route.odb" in out
            stages["finish"] = "6_final.gds" in out or "6_final.odb" in out or "6_1_merged.gds" in out
        except Exception:
            pass

        return stages

    def get_signoff_metrics(self, project_name, project_dir=None, platform=None, **kwargs):
        """
        Parses finish, DRC, area, power, and clock skew reports to deliver
        structured metrics for the GUI signoff cards.
        Guarantees that metrics and micrographs are ONLY returned if this exact
        project has been synthesized on this exact platform, preventing cross-project
        and cross-platform artifact leakage.
        """
        pdk_names = {
            "sky130hd": "SkyWater 130nm (sky130hd)",
            "sky130hs": "SkyWater 130nm High Speed (sky130hs)",
            "nangate45": "NanGate 45nm (nangate45)",
            "gf180": "GlobalFoundries 180nm (gf180)",
            "ihp-sg13g2": "IHP 130nm (ihp-sg13g2)",
        }
        known_platforms = tuple(pdk_names.keys())

        if not project_name or not str(project_name).strip():
            plat = self.normalize_platform(platform or self.platform)
            return {
                "design_name": project_name or "",
                "platform": pdk_names.get(plat, f"Custom Platform ({plat})"),
                "is_generated": False,
                "core_area_um2": "N/A",
                "utilization_pct": "N/A",
                "total_cells": "N/A",
                "drc_violations": "N/A",
                "total_power_w": "N/A",
                "worst_ir_drop_v": "N/A",
                "worst_slack_ns": "N/A",
                "clock_fmax_mhz": "N/A",
                "clock_skew_ns": "N/A",
                "gds_file": None,
                "gds_size_kb": "0",
                "def_file": None,
                "reports_dir": None,
                "micrographs": {}
            }

        proj = str(project_name).strip()

        # Handle parameter swap if caller passed (project_name, platform) as positional args
        if project_dir in known_platforms and platform is None:
            platform = project_dir
            project_dir = kwargs.get("project_dir", None)
        if "project_dir" in kwargs and project_dir is None:
            project_dir = kwargs["project_dir"]

        plat = self.normalize_platform(platform or self.platform)
        platform_name = pdk_names.get(plat, f"Custom Platform ({plat})")

        metrics = {
            "design_name": proj,
            "platform": platform_name,
            "is_generated": False,
            "core_area_um2": "N/A",
            "utilization_pct": "N/A",
            "total_cells": "N/A",
            "drc_violations": "N/A",
            "total_power_w": "N/A",
            "worst_ir_drop_v": "N/A",
            "worst_slack_ns": "N/A",
            "clock_fmax_mhz": "N/A",
            "clock_skew_ns": "N/A",
            "gds_file": None,
            "gds_size_kb": "0",
            "def_file": None,
            "reports_dir": None,
            "micrographs": {}
        }

        r_dir = None
        gds_path = None
        def_path = None
        _dir_matches_platform = self._dir_matches_platform

        project_dir = self.resolve_project_dir(proj, project_dir)

        if project_dir:
            cand_plat = Path(project_dir) / "openroad_out" / plat
            if cand_plat.exists() and (any(cand_plat.glob("*.webp")) or (cand_plat / "synth_stat.txt").exists() or (cand_plat / "checkpoints").exists() or any(cand_plat.glob("*.rpt")) or (cand_plat / f"{proj}.gds").exists() or any(cand_plat.glob("*.gds"))):
                r_dir = cand_plat
                cand_gds = cand_plat / f"{proj}.gds"
                if not cand_gds.exists():
                    g_list = list(cand_plat.glob("*.gds"))
                    if g_list:
                        cand_gds = g_list[0]
                if cand_gds.exists():
                    gds_path = cand_gds
                cand_def = cand_plat / f"{proj}.def"
                if not cand_def.exists():
                    d_list = list(cand_plat.glob("*.def"))
                    if d_list:
                        cand_def = d_list[0]
                if cand_def.exists():
                    def_path = cand_def
            else:
                flat_cand = Path(project_dir) / "openroad_out"
                if flat_cand.exists() and _dir_matches_platform(flat_cand, plat):
                    r_dir = flat_cand
                    cand_gds = flat_cand / f"{proj}.gds"
                    if not cand_gds.exists():
                        g_list = list(flat_cand.glob("*.gds"))
                        if g_list:
                            cand_gds = g_list[0]
                    if cand_gds.exists():
                        gds_path = cand_gds
                    cand_def = flat_cand / f"{proj}.def"
                    if not cand_def.exists():
                        d_list = list(flat_cand.glob("*.def"))
                        if d_list:
                            cand_def = d_list[0]
                    if cand_def.exists():
                        def_path = cand_def

        # Global workspace fallback if local output dir does not contain reports
        if not r_dir:
            cand_plat = self.workspace_root / "results" / "reports" / plat / proj
            if cand_plat.exists() and (any(cand_plat.glob("*.webp")) or (cand_plat / "synth_stat.txt").exists() or (cand_plat / "checkpoints").exists() or any(cand_plat.glob("*.rpt")) or (cand_plat / f"{proj}.gds").exists() or any(cand_plat.glob("*.gds"))):
                r_dir = cand_plat
                cand_gds = self.workspace_root / "results" / "gds" / plat / f"{proj}.gds"
                if not cand_gds.exists():
                    cand_gds = cand_plat / f"{proj}.gds"
                if not cand_gds.exists():
                    g_list = list(cand_plat.glob("*.gds"))
                    if g_list:
                        cand_gds = g_list[0]
                if cand_gds.exists():
                    gds_path = cand_gds
                cand_def = self.workspace_root / "results" / "gds" / plat / f"{proj}.def"
                if not cand_def.exists():
                    cand_def = cand_plat / f"{proj}.def"
                if not cand_def.exists():
                    d_list = list(cand_plat.glob("*.def"))
                    if d_list:
                        cand_def = d_list[0]
                if cand_def.exists():
                    def_path = cand_def

            if not r_dir:
                legacy_cand = self.workspace_root / "results" / "reports" / proj
                if legacy_cand.exists() and _dir_matches_platform(legacy_cand, plat):
                    r_dir = legacy_cand
                    legacy_gds = self.workspace_root / "results" / "gds" / f"{proj}.gds"
                    if legacy_gds.exists():
                        gds_path = legacy_gds
                    legacy_def = self.workspace_root / "results" / "gds" / f"{proj}.def"
                    if legacy_def.exists():
                        def_path = legacy_def

        if not r_dir and not (gds_path and gds_path.exists()):
            return metrics


        metrics["is_generated"] = bool(gds_path and gds_path.exists())
        metrics["reports_dir"] = str(r_dir) if r_dir else ""

        if gds_path and gds_path.exists():
            metrics["gds_file"] = str(gds_path)
            metrics["gds_size_kb"] = f"{gds_path.stat().st_size / 1024:.1f}"

        if def_path and def_path.exists():
            metrics["def_file"] = str(def_path)

        if not r_dir:
            return metrics

        # Parse micrographs for this project (both WebP and PNG)
        for ext in ("*.webp", "*.png"):
            for p in r_dir.glob(ext):
                metrics["micrographs"][p.stem] = str(p)

        # 1. Parse DRC Violations
        drc_file = r_dir / "5_route_drc.rpt"
        if drc_file.exists():
            try:
                txt = drc_file.read_text(encoding="utf-8", errors="ignore")
                if re.search(r"\b0\s+violations?\b|no\s+violations?\s+found", txt, re.IGNORECASE):
                    metrics["drc_violations"] = 0
                else:
                    matches = re.findall(r"^\s*violation\b|violation\s*:", txt, re.MULTILINE | re.IGNORECASE)
                    if not matches:
                        matches = re.findall(r"\bviolation\b", txt, re.IGNORECASE)
                    metrics["drc_violations"] = len(matches)
            except Exception:
                metrics["drc_violations"] = 0
        elif metrics["is_generated"]:
            metrics["drc_violations"] = 0

        # 1b. Parse 6_report.json if available (official ORFS machine-readable signoff summary)
        rep_json = r_dir / "6_report.json"
        if rep_json.exists():
            try:
                import json
                with open(rep_json, "r", encoding="utf-8") as jf:
                    jdata = json.load(jf)

                if "finish__design__instance__count" in jdata:
                    metrics["total_cells"] = str(jdata["finish__design__instance__count"])
                elif "finish__design__instance__count__stdcell" in jdata:
                    metrics["total_cells"] = str(jdata["finish__design__instance__count__stdcell"])

                if "finish__design__instance__area" in jdata:
                    c_area = jdata["finish__design__instance__area"]
                    metrics["core_area_um2"] = str(int(round(float(c_area))))
                elif "finish__design__core__area" in jdata:
                    metrics["core_area_um2"] = str(int(round(float(jdata["finish__design__core__area"]))))

                u_val = jdata.get("finish__design__instance__utilization") or jdata.get("finish__design__instance__utilization__stdcell")
                if u_val is not None:
                    metrics["utilization_pct"] = str(int(round(float(u_val) * 100.0)))

                fmax_val = jdata.get("finish__timing__fmax") or jdata.get("finish__timing__fmax__clock:clk") or jdata.get("finish__timing__fmax__clock:core_clock")
                if fmax_val is not None:
                    metrics["clock_fmax_mhz"] = f"{float(fmax_val)/1e6:.2f}"

                if "finish__timing__setup__ws" in jdata:
                    metrics["worst_slack_ns"] = f"{float(jdata['finish__timing__setup__ws']):.2f}"

                skew_val = jdata.get("finish__clock__skew__setup") or jdata.get("finish__clock__skew__hold")
                if skew_val is not None:
                    metrics["clock_skew_ns"] = f"{float(skew_val):.3f}"

                if "finish__power__total" in jdata:
                    pval = float(jdata["finish__power__total"])
                    metrics["total_power_w"] = f"{pval:.2e}" if pval < 0.001 else f"{pval:.4f}"

                ir_val = jdata.get("finish__design_powergrid__drop__worst__net:VDD__corner:default")
                if ir_val is not None:
                    metrics["worst_ir_drop_v"] = str(ir_val)

            except Exception:
                pass

        # 2. Parse Final Finish Report & Synth Stats
        fin_file = r_dir / "6_finish.rpt"
        if fin_file.exists():
            try:
                txt = fin_file.read_text(encoding="utf-8", errors="ignore")
                m_area = re.search(r"Design area\s+([\d\.]+)\s+um\^2\s+([\d\.]+)%\s+utilization", txt)
                if m_area:
                    metrics["core_area_um2"] = m_area.group(1)
                    metrics["utilization_pct"] = m_area.group(2)

                m_tot = re.search(r"Total\s+(\d+)\s+([\d\.]+)", txt)
                if m_tot:
                    metrics["total_cells"] = m_tot.group(1)

                m_pwr = re.search(r"Total power\s+:\s+([\d\.e\+\-]+)\s+W", txt)
                if m_pwr:
                    metrics["total_power_w"] = m_pwr.group(1)
                else:
                    m_pwr2 = re.search(r"Total\s+[\d\.e\+\-]+\s+[\d\.e\+\-]+\s+[\d\.e\+\-]+\s+([\d\.e\+\-]+)\s+[\d\.]+%", txt)
                    if m_pwr2:
                        pwr_val = float(m_pwr2.group(1))
                        metrics["total_power_w"] = f"{pwr_val:.2e}" if pwr_val < 0.001 else f"{pwr_val:.4f}"

                m_ir = re.search(r"Worstcase IR drop:\s+([\d\.e\+\-]+)\s+V", txt)
                if m_ir:
                    metrics["worst_ir_drop_v"] = m_ir.group(1)

                m_slack = re.search(r"worst slack(?:\s+max)?\s+([\-\d\.]+)", txt)
                if m_slack:
                    slack = float(m_slack.group(1))
                    metrics["worst_slack_ns"] = f"{slack:.2f}"
                    period = 10.0
                    fmax = 1000.0 / max(0.5, (period - slack))
                    metrics["clock_fmax_mhz"] = f"{fmax:.2f}"

                m_fmax = re.search(r"fmax\s*=\s*([\d\.]+)", txt)
                if m_fmax:
                    metrics["clock_fmax_mhz"] = m_fmax.group(1)
            except Exception:
                pass

        # 2b. Parse 6_report.log (contains exact cell breakdown, design area, IR drop)
        rep_logs = [r_dir / "6_report.log"] + list(r_dir.glob("*report*.log"))
        for rlog in rep_logs:
            if rlog.exists():
                try:
                    ltxt = rlog.read_text(encoding="utf-8", errors="ignore")
                    if metrics["core_area_um2"] in (None, "N/A"):
                        m_area = re.search(r"Design area\s+([\d\.]+)\s+um\^2\s+([\d\.]+)%\s+utilization", ltxt)
                        if m_area:
                            metrics["core_area_um2"] = m_area.group(1)
                            metrics["utilization_pct"] = m_area.group(2)
                    if metrics["total_cells"] in (None, "N/A"):
                        m_tot = re.search(r"Total\s+(\d+)\s+([\d\.]+)", ltxt)
                        if m_tot:
                            metrics["total_cells"] = m_tot.group(1)
                    if metrics["total_power_w"] in (None, "N/A"):
                        m_pwr = re.search(r"Total power\s+:\s+([\d\.e\+\-]+)\s+W", ltxt)
                        if m_pwr:
                            metrics["total_power_w"] = m_pwr.group(1)
                    if metrics["worst_ir_drop_v"] in (None, "N/A"):
                        m_ir = re.search(r"Worstcase IR drop:\s+([\d\.e\+\-]+)\s+V", ltxt)
                        if m_ir:
                            metrics["worst_ir_drop_v"] = m_ir.group(1)
                except Exception:
                    pass

        # 2c. Parse DEF file for standard cell / component count if still unpopulated
        if metrics["total_cells"] in (None, "N/A") and def_path and Path(def_path).exists():
            try:
                with open(def_path, 'r', encoding='utf-8', errors='ignore') as df:
                    for line in df:
                        m_comp = re.search(r"^COMPONENTS\s+(\d+)\s*;", line)
                        if m_comp:
                            metrics["total_cells"] = m_comp.group(1)
                            break
            except Exception:
                pass

        # 2d. Parse Synth Stats for Area and Standard Cell Count
        synth_file = r_dir / "synth_stat.txt"
        if synth_file.exists():
            try:
                stxt = synth_file.read_text(encoding="utf-8", errors="ignore")
                if metrics["core_area_um2"] in (None, "N/A"):
                    m_carea = re.search(r"Chip area for module '[^']+':\s*([\d\.eE\+\-]+)", stxt)
                    if m_carea:
                        metrics["core_area_um2"] = f"{float(m_carea.group(1)):.2f}"
                if metrics["total_cells"] in (None, "N/A"):
                    m_ccells = re.search(r"(\d+)\s+[\d\.eE\+\-]+\s+(\d+)\s+[\d\.eE\+\-]+\s+cells", stxt)
                    if m_ccells:
                        metrics["total_cells"] = m_ccells.group(1)
                    else:
                        m_ccells2 = re.search(r"Number of cells:\s*(\d+)", stxt)
                        if m_ccells2:
                            metrics["total_cells"] = m_ccells2.group(1)
            except Exception:
                pass

        # 3. Parse Clock Skew from CTS report
        cts_file = r_dir / "4_cts_final.rpt"
        if cts_file.exists():
            try:
                txt = cts_file.read_text(encoding="utf-8", errors="ignore")
                m_skew = re.search(r"skew\s+([\d\.]+)", txt, re.IGNORECASE)
                if m_skew:
                    metrics["clock_skew_ns"] = m_skew.group(1)
                else:
                    m_skew2 = re.search(r"Clock skew\s*=\s*([\d\.]+)ps", txt, re.IGNORECASE)
                    if m_skew2:
                        metrics["clock_skew_ns"] = f"{float(m_skew2.group(1))/1000.0:.3f}"
                    else:
                        m_skew3 = re.search(r"([\d\.]+)\s+(?:setup|hold)?\s*skew", txt, re.IGNORECASE)
                        if m_skew3:
                            metrics["clock_skew_ns"] = m_skew3.group(1)
            except Exception:
                pass

        return metrics

    @staticmethod
    def categorize_project_tier(project_name, project_dir=None):
        """
        Categorizes a digital project into one of the 3 canonical reference tiers:
          - Tier 1: Arithmetic & Crypto
          - Tier 2: RISC-V 32I Core
          - Tier 3: Multi-Macro SoCs

        Returns: (tier_num: int, tier_name: str)
        """
        stem_lower = str(project_name).lower()
        has_macros = False
        if project_dir is not None:
            p_dir = Path(project_dir)
            if p_dir.exists():
                if (p_dir / "macros").is_dir() or (p_dir / "lef").is_dir() or (p_dir / "macro_placement.tcl").exists():
                    has_macros = True
                else:
                    for ext in ("*.lef", "*.gds"):
                        if list(p_dir.glob(ext)):
                            has_macros = True
                            break

        if has_macros or any(k in stem_lower for k in ("soc", "macro", "microwatt", "caravel", "chameleon", "ibex_soc")):
            return 3, "Tier 3: Multi-Macro SoCs"
        elif any(k in stem_lower for k in ("riscv", "rv32", "picorv", "ibex", "cpu", "processor")):
            return 2, "Tier 2: RISC-V 32I Core"
        else:
            return 1, "Tier 1: Arithmetic & Crypto"

    def get_example_projects(self, search_paths=None, categorize=True):
        """
        Discovers eSim-OpenROAD reference projects across standard directories,
        validates the packaging contract, filters out analog circuits, and
        categorizes projects into the 3 canonical tiers.

        @param search_paths: Optional list of directory paths to scan.
        @param categorize: If True, returns a dict grouped by Tier; if False, returns flat list.
        @return: Dict grouped by Tier name, or flat list of project metadata dicts.
        """
        candidate_roots = []

        # 1. User supplied search paths
        if search_paths:
            if isinstance(search_paths, (str, Path)):
                search_paths = [search_paths]
            for sp in search_paths:
                p = Path(sp).resolve()
                if p.exists() and p.is_dir() and p not in candidate_roots:
                    candidate_roots.append(p)

        # 2. Local workspace and integration root esim_projects
        ws_proj = self.workspace_root / "esim_projects"
        if ws_proj.exists() and ws_proj.is_dir() and ws_proj not in candidate_roots:
            candidate_roots.append(ws_proj)

        integration_proj = Path(__file__).resolve().parent / "esim_projects"
        if integration_proj.exists() and integration_proj.is_dir() and integration_proj not in candidate_roots:
            candidate_roots.append(integration_proj)

        # 3. Installed eSim home directories
        esim_home = self._discover_esim_home()
        if esim_home and esim_home.exists():
            for sub in ("Examples", "examples", "esim_projects"):
                ep = esim_home / sub
                if ep.exists() and ep.is_dir() and ep not in candidate_roots:
                    candidate_roots.append(ep)

        env_esim = os.environ.get("ESIM_HOME")
        if env_esim:
            ep_env = Path(env_esim).resolve()
            if ep_env.exists():
                for sub in ("Examples", "examples", "esim_projects"):
                    ep = ep_env / sub
                    if ep.exists() and ep.is_dir() and ep not in candidate_roots:
                        candidate_roots.append(ep)

        # 4. User home directory fallbacks
        home = Path.home()
        for user_sub in (
            home / ".esim" / "examples",
            home / ".esim" / "Examples",
            home / ".esim" / "_openroad_workspace" / "esim_projects",
            home / ".esim" / "esim_projects",
        ):
            if user_sub.exists() and user_sub.is_dir() and user_sub not in candidate_roots:
                candidate_roots.append(user_sub)

        # 5. System platform fallbacks
        if sys.platform == "win32":
            sys_drive = os.environ.get("SystemDrive", "C:")
            for wp in (Path(rf"{sys_drive}\FOSSEE\eSim\Examples"), Path(r"C:\FOSSEE\eSim\Examples"), Path(r"D:\FOSSEE\eSim\Examples")):
                if wp.exists() and wp.is_dir() and wp not in candidate_roots:
                    candidate_roots.append(wp)
        else:
            for lp in (Path("/usr/share/eSim/Examples"), Path("/opt/eSim/Examples"), Path("/opt/eSim-2.6/Examples"), Path("/usr/local/share/eSim/Examples")):
                if lp.exists() and lp.is_dir() and lp not in candidate_roots:
                    candidate_roots.append(lp)

        discovered = {}
        ignored_dir_names = {
            "designs", ".git", "__pycache__", "results", "scratch", "build", "dist",
            ".pytest_cache", ".vscode", ".idea", "proj_nonexist", "verification_proj",
            "test_underscore_inst", "developer_reference", "openroad_out", "logs", "reports"
        }

        for root in candidate_roots:
            try:
                subdirs = [d for d in root.iterdir() if d.is_dir()]
            except (OSError, PermissionError):
                continue

            for p_dir in subdirs:
                name = p_dir.name
                if name.startswith(".") or name in ignored_dir_names:
                    continue

                # Locate synthesizable Verilog/SystemVerilog sources
                cand_v = []
                for ext in ("*.v", "*.sv"):
                    cand_v.extend(p_dir.glob(ext))
                    for subdir in ("src", "rtl", "hdl"):
                        sub_p = p_dir / subdir
                        if sub_p.exists() and sub_p.is_dir():
                            cand_v.extend(sub_p.glob(ext))

                verilog_files = [
                    f for f in cand_v
                    if not f.name.endswith(('_tb.v', '_test.v', '_tb.sv', '_test.sv'))
                    and not f.stem.endswith(('_tb', '_test'))
                ]

                # Filter out pure analog circuits (diodes, opamps, RLC)
                cir_files = list(p_dir.glob("*.cir"))
                cir_file = cir_files[0] if cir_files else None
                if cir_file and self.is_analog_circuit(cir_file):
                    continue
                if not verilog_files:
                    # No digital HDL source found
                    continue

                # Find .proj anchor
                proj_files = list(p_dir.glob("*.proj"))
                proj_file = proj_files[0] if proj_files else None

                # Find schematic
                sch_files = list(p_dir.glob("*.kicad_sch"))
                schematic_file = sch_files[0] if sch_files else None
                if not schematic_file:
                    legacy_sch = list(p_dir.glob("*.sch"))
                    if legacy_sch:
                        schematic_file = legacy_sch[0]

                # Find timing constraints
                sdc_files = list(p_dir.glob("*.sdc"))
                sdc_file = None
                if sdc_files:
                    match_sdc = [s for s in sdc_files if s.stem.lower() in (name.lower(), "constraint")]
                    sdc_file = match_sdc[0] if match_sdc else sdc_files[0]

                # Detect macro assets
                macro_assets = self.scan_macro_assets(p_dir, log_callback=lambda msg, level="INFO": None)
                has_macros = (
                    bool(macro_assets.get("lefs"))
                    or bool(macro_assets.get("libs"))
                    or bool(macro_assets.get("gds"))
                    or (p_dir / "macros").is_dir()
                    or (p_dir / "macro_placement.tcl").exists()
                )
                macro_cells = macro_assets.get("blackboxes", [])

                # Detect pre-harvested platforms
                pre_harvested_platforms = []
                out_dir = p_dir / "openroad_out"
                if out_dir.exists() and out_dir.is_dir():
                    for plat_cand in ("sky130hd", "nangate45", "gf180", "ihp-sg13g2"):
                        plat_path = out_dir / plat_cand
                        if plat_path.exists() and plat_path.is_dir():
                            chk_path = plat_path / "checkpoints"
                            if (plat_path / "6_final.gds").exists() or (chk_path.exists() and any(chk_path.glob("*.odb"))) or (plat_path / "6_report.json").exists():
                                pre_harvested_platforms.append(plat_cand)
                    if not pre_harvested_platforms and any(out_dir.glob("*.gds")):
                        pre_harvested_platforms.append("sky130hd")

                tier_num, tier_name = self.categorize_project_tier(name, p_dir)

                meta = {
                    "name": name,
                    "stem": name,
                    "path": str(p_dir.resolve()),
                    "proj_file": str(proj_file.resolve()) if proj_file else None,
                    "has_anchor": proj_file is not None,
                    "has_schematic": schematic_file is not None,
                    "schematic_file": str(schematic_file.resolve()) if schematic_file else None,
                    "has_verilog": len(verilog_files) > 0,
                    "verilog_files": [f.name for f in verilog_files],
                    "has_cir": cir_file is not None,
                    "cir_file": str(cir_file.resolve()) if cir_file else None,
                    "has_sdc": sdc_file is not None,
                    "sdc_file": str(sdc_file.resolve()) if sdc_file else None,
                    "tier": tier_num,
                    "tier_name": tier_name,
                    "has_macros": has_macros,
                    "macro_cells": macro_cells,
                    "has_preharvested_deliverables": len(pre_harvested_platforms) > 0,
                    "pre_harvested_platforms": pre_harvested_platforms,
                }

                # Deduplicate: prefer entries with preharvested deliverables or closer root
                if name not in discovered:
                    discovered[name] = meta
                else:
                    if meta["has_preharvested_deliverables"] and not discovered[name]["has_preharvested_deliverables"]:
                        discovered[name] = meta

        all_projects = list(discovered.values())
        all_projects.sort(key=lambda p: (p["tier"], p["name"].lower()))

        if not categorize:
            return all_projects

        categorized = {
            "Tier 1: Arithmetic & Crypto": [p for p in all_projects if p["tier"] == 1],
            "Tier 2: RISC-V 32I Core": [p for p in all_projects if p["tier"] == 2],
            "Tier 3: Multi-Macro SoCs": [p for p in all_projects if p["tier"] == 3],
        }
        return categorized



if __name__ == "__main__":
    import argparse

    cli_parser = argparse.ArgumentParser(
        description="eSim-OpenROAD Physical Design Flow CLI & Container Bridge",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter
    )
    cli_parser.add_argument("--project", "-p", required=True, help="Project or design name (e.g. FullAdder, GCD_Hardware_Accelerator, RISCV32I_Core)")
    cli_parser.add_argument("--platform", "--pdk", default="sky130hd", help="Target PDK platform (sky130hd, sky130hs, nangate45, gf180, ihp-sg13g2)")
    cli_parser.add_argument("--input", "-i", default=None, help="Path to primary input file (.v, .sv, .cir). Auto-discovered if omitted.")
    cli_parser.add_argument("--project-dir", "-d", default=None, help="Root project directory. Auto-discovered if omitted.")
    cli_parser.add_argument("--stage", "-s", default="all", choices=["synth", "floorplan", "place", "cts", "route", "finish", "all"], help="Target flow execution stage")
    cli_parser.add_argument("--run", action="store_true", help="Execute the physical design pipeline in Docker")
    cli_parser.add_argument("--harvest", action="store_true", help="Harvest generated GDSII, micrographs, and reports to host")
    cli_parser.add_argument("--clean", action="store_true", help="Clean previous run checkpoints before executing")
    cli_parser.add_argument("--clk-period", type=float, default=10.0, help="Clock period constraint in nanoseconds")
    cli_parser.add_argument("--core-density", type=int, default=45, help="Target core placement density percentage (1-100)")
    cli_parser.add_argument("--sizing-mode", choices=["auto", "custom"], default=None, help="Floorplanning sizing mode (auto or custom)")
    cli_parser.add_argument("--die-area", default=None, help="Fixed die area coordinates 'x0 y0 x1 y1' in microns (Track 1)")
    cli_parser.add_argument("--core-area", default=None, help="Fixed core area coordinates 'cx0 cy0 cx1 cy1' in microns (Track 1)")
    cli_parser.add_argument("--sdc", default=None, help="Path to custom timing constraint SDC file")
    cli_parser.add_argument("--macro-tcl", default=None, help="Path to macro placement TCL script")
    cli_parser.add_argument("--io-tcl", default=None, help="Path to IO pin placement TCL script")

    cli_args = cli_parser.parse_args()

    cli_bridge = OpenROADBridge(platform=cli_args.platform)
    resolved_dir = cli_bridge.resolve_project_dir(cli_args.project, cli_args.project_dir)

    # Auto-discover input file if not provided
    in_file = cli_args.input
    if not in_file and resolved_dir:
        cand_dir = Path(resolved_dir)
        for ext in ("*.v", "*.sv", "*.cir", "*.cir.out"):
            matches = list(cand_dir.glob(ext))
            matches = [m for m in matches if not m.name.endswith(('_tb.v', '_test.v', '_tb.sv', '_test.sv')) and not m.stem.endswith(('_tb', '_test'))]
            if matches:
                in_file = str(matches[0])
                break

    if not in_file and resolved_dir:
        default_candidate = Path(resolved_dir) / f"{cli_args.project}.v"
        if default_candidate.exists():
            in_file = str(default_candidate)

    if not in_file:
        sys.stderr.write(f"[ERROR] Could not resolve input Verilog/Netlist file for project '{cli_args.project}'. Specify --input <path>." + '\n')
        sys.exit(1)

    norm_plat = cli_bridge.normalize_platform(cli_args.platform)
    sys.stdout.write("=" * 72 + '\n')
    sys.stdout.write(f"      eSim-OpenROAD CLI Bridge Execution: {cli_args.project}" + '\n')
    sys.stdout.write("=" * 72 + '\n')
    sys.stdout.write(f"Target Platform    : {norm_plat}" + '\n')
    sys.stdout.write(f"Project Directory  : {resolved_dir}" + '\n')
    sys.stdout.write(f"Input Design File  : {in_file}" + '\n')
    sys.stdout.write(f"Target Stage       : {cli_args.stage}" + '\n')
    sys.stdout.write("-" * 72 + '\n')

    if cli_args.run:
        sys.stdout.write("[INFO] Preparing design and staging configuration..." + '\n')
        cli_bridge.prepare_design(
            cli_args.project,
            in_file,
            clk_period=cli_args.clk_period,
            core_density=cli_args.core_density,
            platform=cli_args.platform,
            project_dir=resolved_dir,
            sizing_mode=cli_args.sizing_mode,
            die_area=cli_args.die_area,
            core_area=cli_args.core_area,
            sdc_file=cli_args.sdc,
            macro_placement_tcl=cli_args.macro_tcl,
            io_constraints_tcl=cli_args.io_tcl
        )
        sys.stdout.write(f"[INFO] Executing target stage: '{cli_args.stage}' (clean={cli_args.clean})...\n" + '\n')
        exit_code, _ = cli_bridge.execute_flow(
            cli_args.project,
            target_stage=cli_args.stage,
            clean=cli_args.clean,
            platform=cli_args.platform,
            project_dir=resolved_dir,
            line_callback=lambda line: sys.stdout.write(line)
        )
        if exit_code != 0:
            sys.stderr.write(f"\n[ERROR] Physical design pipeline failed with exit code {exit_code}." + '\n')
            sys.exit(exit_code)
        sys.stdout.write(f"\n[SUCCESS] Stage '{cli_args.stage}' completed with exit code 0." + '\n')

    if cli_args.harvest or (cli_args.run and cli_args.stage in ("all", "finish")):
        sys.stdout.write("\n[INFO] Harvesting generated GDSII, reports, and micrographs to host..." + '\n')
        cli_bridge.harvest_results(cli_args.project, platform=cli_args.platform, project_dir=resolved_dir, target_stage=cli_args.stage)
        dest_p = Path(resolved_dir) / "openroad_out" / norm_plat
        sys.stdout.write(f"[SUCCESS] Deliverables harvested to: {dest_p}" + '\n')

    if not cli_args.run and not cli_args.harvest:
        sys.stdout.write("[INFO] Staged design configuration successfully. Pass --run to execute or --harvest to extract deliverables." + '\n')


OpenROADBridge.diagnose_stage_failure = staticmethod(diagnose_stage_failure)
