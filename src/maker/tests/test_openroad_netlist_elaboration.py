"""Empirical Adversarial Stress Tests for Milestone 1 Feature 1.

Universal Dual-Path Elaboration:
1. Vector Bus Parsing (64-bit, non-zero indices [7:4] and [31:16], notations, multidimensional, mixed scalar/vector)
2. Macro / Memory Subcircuit Disambiguation (SRAM_2K alone, nested discrete + macro, analog vs digital)
3. SystemVerilog & Slang Frontend Ingestion (.sv, logic, always_comb, always_ff in root and subdirectories)
"""

import os
import re
import sys
import shutil
import tempfile
import unittest
from pathlib import Path

# Setup module search paths
MAKER_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = MAKER_DIR.parent
for _p in (str(SRC_DIR), str(MAKER_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

# Module imports
from openroad_bridge import OpenROADBridge
from netlist_converter.circuit_graph import (
    PortInfo,
    DigitalCircuit,
    GateInstance,
    MacroInstance,
    _group_ports_into_buses,
    extract_circuit,
    legalize_name,
)
from netlist_converter.verilog_emitter import emit_verilog
from netlist_converter.spice_parser import parse_string, parse_file


class TestVectorBusAdversarialStress(unittest.TestCase):
    """Stress tests challenging vector bus parsing and continuous bit-binding."""

    def test_vector_bus_64bit_width(self):
        """Challenge 1.1: 64-bit wide vector bus parsing and continuous binding."""
        in_ports = [
            PortInfo(
                name=f"din_{i}_",
                direction="input",
                spice_analog_net=f"din[{i}]",
                spice_digital_net=f"din[{i}]",
            )
            for i in range(64)
        ]
        out_ports = [
            PortInfo(
                name=f"dout_{i}_",
                direction="output",
                spice_analog_net=f"dout[{i}]",
                spice_digital_net=f"dout[{i}]",
            )
            for i in range(64)
        ]

        buses_in = _group_ports_into_buses(in_ports)
        buses_out = _group_ports_into_buses(out_ports)

        self.assertEqual(len(buses_in), 1)
        self.assertTrue(buses_in[0].is_bus)
        self.assertEqual(buses_in[0].name, "din")
        self.assertEqual(buses_in[0].width, 64)
        self.assertEqual(buses_in[0].bus_msb, 63)
        self.assertEqual(buses_in[0].bus_lsb, 0)
        self.assertEqual(len(buses_in[0].bit_map), 64)

        self.assertEqual(len(buses_out), 1)
        self.assertTrue(buses_out[0].is_bus)
        self.assertEqual(buses_out[0].name, "dout")
        self.assertEqual(buses_out[0].width, 64)
        self.assertEqual(buses_out[0].bus_msb, 63)
        self.assertEqual(buses_out[0].bus_lsb, 0)

        # Build circuit and verify Verilog emission
        circuit = DigitalCircuit(
            module_name="bus64_test",
            ports=buses_in + buses_out,
            wires=[f"din_{i}_" for i in range(64)] + [f"dout_{i}_" for i in range(64)],
            gates=[],
        )
        verilog = emit_verilog(circuit)

        self.assertIn("input [63:0] din", verilog)
        self.assertIn("output [63:0] dout", verilog)

        # Verify bit bindings for boundaries and intermediate bits
        self.assertIn("assign din_0_ = din[0];", verilog)
        self.assertIn("assign din_63_ = din[63];", verilog)
        self.assertIn("assign dout[0] = dout_0_;", verilog)
        self.assertIn("assign dout[63] = dout_63_;", verilog)

    def test_vector_bus_nonzero_starting_indices(self):
        """Challenge 1.2: Vector buses with non-zero start indices: [7:4] and [31:16]."""
        sel_ports = [
            PortInfo(
                name=f"sel_{i}_",
                direction="input",
                spice_analog_net=f"sel[{i}]",
                spice_digital_net=f"sel[{i}]",
            )
            for i in range(4, 8)
        ]
        addr_ports = [
            PortInfo(
                name=f"addr_{i}_",
                direction="output",
                spice_analog_net=f"addr[{i}]",
                spice_digital_net=f"addr[{i}]",
            )
            for i in range(16, 32)
        ]

        buses_sel = _group_ports_into_buses(sel_ports)
        buses_addr = _group_ports_into_buses(addr_ports)

        self.assertEqual(buses_sel[0].width, 4)
        self.assertEqual(buses_sel[0].bus_msb, 7)
        self.assertEqual(buses_sel[0].bus_lsb, 4)

        self.assertEqual(buses_addr[0].width, 16)
        self.assertEqual(buses_addr[0].bus_msb, 31)
        self.assertEqual(buses_addr[0].bus_lsb, 16)

        circuit = DigitalCircuit(
            module_name="nonzero_bus",
            ports=buses_sel + buses_addr,
            wires=[f"sel_{i}_" for i in range(4, 8)] + [f"addr_{i}_" for i in range(16, 32)],
            gates=[],
        )
        verilog = emit_verilog(circuit)

        self.assertIn("input [7:4] sel", verilog)
        self.assertIn("output [31:16] addr", verilog)
        self.assertIn("assign sel_4_ = sel[4];", verilog)
        self.assertIn("assign sel_7_ = sel[7];", verilog)
        self.assertIn("assign addr[16] = addr_16_;", verilog)
        self.assertIn("assign addr[31] = addr_31_;", verilog)

    def test_vector_bus_mixed_scalar_and_vector_ports(self):
        """Challenge 1.3: Mixed scalar and vector ports with bare alphanumerics preserved."""
        mixed = [
            PortInfo(name="clk", direction="input", spice_analog_net="clk", spice_digital_net="clk"),
            PortInfo(name="rst_n", direction="input", spice_analog_net="rst_n", spice_digital_net="rst_n"),
            PortInfo(name="a0", direction="input", spice_analog_net="a0", spice_digital_net="a0"),
            PortInfo(name="a1", direction="input", spice_analog_net="a1", spice_digital_net="a1"),
            PortInfo(name="d_0_", direction="input", spice_analog_net="d[0]", spice_digital_net="d[0]"),
            PortInfo(name="d_1_", direction="input", spice_analog_net="d[1]", spice_digital_net="d[1]"),
            PortInfo(name="d_2_", direction="input", spice_analog_net="d[2]", spice_digital_net="d[2]"),
            PortInfo(name="q0", direction="output", spice_analog_net="q0", spice_digital_net="q0"),
            PortInfo(name="y<0>", direction="output", spice_analog_net="y<0>", spice_digital_net="y<0>"),
            PortInfo(name="y<1>", direction="output", spice_analog_net="y<1>", spice_digital_net="y<1>"),
        ]

        grouped = _group_ports_into_buses(mixed)
        grouped_dict = {p.name: p for p in grouped}

        # Bare scalars must NOT be grouped into buses
        self.assertFalse(grouped_dict["clk"].is_bus)
        self.assertFalse(grouped_dict["rst_n"].is_bus)
        self.assertFalse(grouped_dict["a0"].is_bus)
        self.assertFalse(grouped_dict["a1"].is_bus)
        self.assertFalse(grouped_dict["q0"].is_bus)

        # Vector ports must be properly consolidated
        self.assertTrue(grouped_dict["d"].is_bus)
        self.assertEqual(grouped_dict["d"].width, 3)
        self.assertEqual(grouped_dict["d"].bus_msb, 2)
        self.assertEqual(grouped_dict["d"].bus_lsb, 0)

        self.assertTrue(grouped_dict["y"].is_bus)
        self.assertEqual(grouped_dict["y"].width, 2)
        self.assertEqual(grouped_dict["y"].bus_msb, 1)
        self.assertEqual(grouped_dict["y"].bus_lsb, 0)

    def test_vector_bus_notations_bracket_angle_underscore(self):
        """Challenge 1.4: Support bracket [N], angle bracket <N>, and underscore _N_ notations."""
        ports = [
            # Bracket notation [N]
            PortInfo(name="b_0_", direction="input", spice_analog_net="b[0]", spice_digital_net="b[0]"),
            PortInfo(name="b_1_", direction="input", spice_analog_net="b[1]", spice_digital_net="b[1]"),
            # Angle bracket notation <N>
            PortInfo(name="ang_0_", direction="input", spice_analog_net="ang<0>", spice_digital_net="ang<0>"),
            PortInfo(name="ang_1_", direction="input", spice_analog_net="ang<1>", spice_digital_net="ang<1>"),
            # Underscore notation _N_
            PortInfo(name="und_0_", direction="output", spice_analog_net="und_0_", spice_digital_net="und_0_"),
            PortInfo(name="und_1_", direction="output", spice_analog_net="und_1_", spice_digital_net="und_1_"),
        ]

        grouped = _group_ports_into_buses(ports)
        grouped_dict = {p.name: p for p in grouped}

        self.assertTrue(grouped_dict["b"].is_bus)
        self.assertEqual(grouped_dict["b"].width, 2)

        self.assertTrue(grouped_dict["ang"].is_bus)
        self.assertEqual(grouped_dict["ang"].width, 2)

        self.assertTrue(grouped_dict["und"].is_bus)
        self.assertEqual(grouped_dict["und"].width, 2)

    def test_vector_bus_multidimensional_handling(self):
        """Challenge 1.5: Multi-dimensional array signals flattened into valid 1D vector ports."""
        ports = [
            PortInfo(name="m_0_0_", direction="input", spice_analog_net="m[0][0]", spice_digital_net="m[0][0]"),
            PortInfo(name="m_0_1_", direction="input", spice_analog_net="m[0][1]", spice_digital_net="m[0][1]"),
            PortInfo(name="m_1_0_", direction="input", spice_analog_net="m[1][0]", spice_digital_net="m[1][0]"),
            PortInfo(name="m_1_1_", direction="input", spice_analog_net="m[1][1]", spice_digital_net="m[1][1]"),
        ]
        grouped = _group_ports_into_buses(ports)
        grouped_dict = {p.name: p for p in grouped}

        self.assertIn("m_0_", grouped_dict)
        self.assertIn("m_1_", grouped_dict)
        self.assertTrue(grouped_dict["m_0_"].is_bus)
        self.assertTrue(grouped_dict["m_1_"].is_bus)
        self.assertEqual(grouped_dict["m_0_"].width, 2)
        self.assertEqual(grouped_dict["m_1_"].width, 2)


class TestMacroDisambiguationAdversarialStress(unittest.TestCase):
    """Stress tests challenging macro and memory subcircuit disambiguation."""

    def test_sram_2k_alone_netlist_no_analog_rejection(self):
        """Challenge 2.1: Netlist with ONLY an SRAM_2K macro without discrete logic gates.

        Must NOT raise 'No digital gates found in netlist. This appears to be an analog-only...'.
        """
        netlist = """* Top level netlist with ONLY SRAM_2K
.subckt SRAM_2K clk cs we addr_0_ addr_1_ din_0_ din_1_ dout_0_ dout_1_
.ends
X_sram clk cs we addr_0_ addr_1_ din_0_ din_1_ dout_0_ dout_1_ SRAM_2K
"""
        parsed = parse_string(netlist)
        circuit = extract_circuit(parsed, "sram_top")

        self.assertIsNotNone(circuit)
        self.assertEqual(len(circuit.macro_instances), 1)
        self.assertEqual(circuit.macro_instances[0].subckt_name, "SRAM_2K")
        self.assertEqual(circuit.macro_instances[0].inst_name, "X_sram")

        # Inferred ports
        port_names = {p.name for p in circuit.ports}
        self.assertIn("clk", port_names)
        self.assertIn("cs", port_names)
        self.assertIn("we", port_names)
        self.assertIn("addr", port_names)
        self.assertIn("din", port_names)
        self.assertIn("dout", port_names)

        verilog = emit_verilog(circuit)
        self.assertIn("SRAM_2K X_sram (", verilog)
        self.assertIn("input [1:0] addr", verilog)
        self.assertIn("output [1:0] dout", verilog)

    def test_nested_subcircuits_discrete_gates_and_blackbox_memory(self):
        """Challenge 2.2: Netlist with nested subcircuits containing discrete logic gates AND memory blocks."""
        netlist = """* Multi-subcircuit SoC with Decoder and Memory
.subckt decoder2to4 a0 a1 y0 y1 y2 y3
a_inv0 [a0] [a0_bar] d_inverter
a_inv1 [a1] [a1_bar] d_inverter
a_and0 [a0_bar a1_bar] [y0] d_and
a_and1 [a0 a1_bar] [y1] d_and
a_and2 [a0_bar a1] [y2] d_and
a_and3 [a0 a1] [y3] d_and
.model d_inverter d_inverter(rise_delay = 1.0e-9)
.model d_and d_and(rise_delay = 1.0e-9)
.ends

.subckt SRAM_2K clk cs we addr0 addr1 din0 din1 dout0 dout1
.ends

* Top level
x_dec sel0 sel1 cs0 cs1 cs2 cs3 decoder2to4
x_sram0 clk cs0 we din0 din1 d0 d1 SRAM_2K
x_sram1 clk cs1 we din0 din1 d2 d3 SRAM_2K

a_top_or [d0 d2] [out0] d_or
a_top_or2 [d1 d3] [out1] d_or
.model d_or d_or(rise_delay = 1.0e-9)
"""
        parsed = parse_string(netlist)
        circuit = extract_circuit(parsed, "soc_top")

        # Discrete decoder gates should be flattened into circuit.gates (6 from decoder + 2 from top = 8 gates)
        self.assertEqual(len(circuit.gates), 8)

        # SRAM blocks should be preserved as macro instances
        self.assertEqual(len(circuit.macro_instances), 2)
        inst_names = {mi.inst_name for mi in circuit.macro_instances}
        self.assertEqual(inst_names, {"x_sram0", "x_sram1"})

        verilog = emit_verilog(circuit)
        self.assertIn("SRAM_2K x_sram0 (", verilog)
        self.assertIn("SRAM_2K x_sram1 (", verilog)
        self.assertIn("or d_or (", verilog)

    def test_analog_circuit_rejection_vs_macro_acceptance(self):
        """Challenge 2.3: Genuine analog circuits rejected, digital/macro accepted."""
        bridge = OpenROADBridge()

        with tempfile.TemporaryDirectory() as td:
            # 1. Genuine analog op-amp circuit
            opamp_cir = Path(td) / "opamp.cir"
            opamp_cir.write_text("""* Op-amp circuit
v1 in 0 sin(0 1 1k)
r1 in inv 10k
rf inv out 100k
x1 0 inv vcc vee out LM741
c1 out 0 100p
""", encoding="utf-8")
            self.assertTrue(bridge.is_analog_circuit(opamp_cir))

            # 2. Genuine analog passive RLC filter
            rlc_cir = Path(td) / "rlc.cir"
            rlc_cir.write_text("""* RLC filter
v1 in 0 ac 1
r1 in node1 1k
l1 node1 out 10m
c1 out 0 100n
""", encoding="utf-8")
            self.assertTrue(bridge.is_analog_circuit(rlc_cir))

            # 3. Pure SRAM netlist (must NOT be rejected as analog)
            sram_cir = Path(td) / "sram.cir"
            sram_cir.write_text("""* SRAM Memory Netlist
.subckt SRAM_2K clk cs we addr_0_ addr_1_ din_0_ din_1_ dout_0_ dout_1_
.ends
X_sram clk cs we addr_0_ addr_1_ din_0_ din_1_ dout_0_ dout_1_ SRAM_2K
""", encoding="utf-8")
            self.assertFalse(bridge.is_analog_circuit(sram_cir))

            # 4. Standard digital netlist with gates
            gate_cir = Path(td) / "gate.cir"
            gate_cir.write_text("""* Digital inverter
v1 in 0 pulse(0 5 0 1n 1n 10n 20n)
a1 [in] [out] d_inverter
.model d_inverter d_inverter(rise_delay = 1.0e-9)
""", encoding="utf-8")
            self.assertFalse(bridge.is_analog_circuit(gate_cir))


class TestSystemVerilogAndRTLIngestionAdversarialStress(unittest.TestCase):
    """Stress tests challenging SystemVerilog syntax and Slang frontend injection."""

    def test_systemverilog_root_file_slang_frontend_injection(self):
        """Challenge 3.1: .sv file with logic, always_comb, always_ff triggers Slang."""
        bridge = OpenROADBridge()

        with tempfile.TemporaryDirectory() as td:
            proj_dir = Path(td) / "sv_proj"
            proj_dir.mkdir()
            sv_file = proj_dir / "alu_core.sv"
            sv_file.write_text("""
module alu_core (
    input logic clk,
    input logic rst_n,
    input logic [7:0] a,
    input logic [7:0] b,
    output logic [7:0] y
);
    logic [7:0] temp;

    always_comb begin
        temp = a + b;
    end

    always_ff @(posedge clk or negedge rst_n) begin
        if (!rst_n)
            y <= 8'h00;
        else
            y <= temp;
    end
endmodule
""", encoding="utf-8")

            bridge.workspace_root = Path(td)
            bridge.prepare_design("sv_proj", sv_file, project_dir=proj_dir, platform="sky130hd")

            cfg_mk = Path(td) / "esim_projects" / "designs" / "sky130hd" / "sv_proj" / "config.mk"
            self.assertTrue(cfg_mk.exists())

            content = cfg_mk.read_text(encoding="utf-8")
            self.assertIn("export SYNTH_HDL_FRONTEND = slang", content)
            self.assertIn("export DESIGN_NAME     = alu_core", content)
            self.assertIn("alu_core.sv", content)

    def test_systemverilog_subdirectories_discovery_and_slang(self):
        """Challenge 3.2: .sv files in rtl/ and src/ subdirectories are discovered with Slang."""
        bridge = OpenROADBridge()

        with tempfile.TemporaryDirectory() as td:
            proj_dir = Path(td) / "sv_subdir_proj"
            rtl_dir = proj_dir / "rtl"
            rtl_dir.mkdir(parents=True)

            sv_file = rtl_dir / "riscv_csr.sv"
            sv_file.write_text("""
module riscv_csr (
    input logic clk,
    input logic [11:0] addr,
    output logic [31:0] rdata
);
    always_ff @(posedge clk) begin
        rdata <= 32'h0;
    end
endmodule
""", encoding="utf-8")

            bridge.workspace_root = Path(td)
            inputs = bridge.detect_project_inputs(proj_dir)
            self.assertTrue(any(f.name == "riscv_csr.sv" for f in inputs))

            bridge.prepare_design("sv_subdir_proj", sv_file, project_dir=proj_dir, platform="nangate45")

            cfg_mk = Path(td) / "esim_projects" / "designs" / "nangate45" / "sv_subdir_proj" / "config.mk"
            self.assertTrue(cfg_mk.exists())

    def test_systemverilog_keywords_inside_v_extension(self):
        """Challenge 3.3: .v file containing SystemVerilog keywords (logic, always_comb) triggers Slang."""
        bridge = OpenROADBridge()

        with tempfile.TemporaryDirectory() as td:
            proj_dir = Path(td) / "sv_in_v_proj"
            proj_dir.mkdir()
            v_file = proj_dir / "alu_sv.v"
            v_file.write_text("""
module alu_sv (
    input [3:0] a,
    input [3:0] b,
    output logic [3:0] y
);
    always_comb begin
        y = a ^ b;
    end
endmodule
""", encoding="utf-8")

            bridge.workspace_root = Path(td)
            bridge.prepare_design("sv_in_v_proj", v_file, project_dir=proj_dir, platform="gf180mcu")

            # Canonical platform normalization: gf180mcu -> gf180
            cfg_mk = Path(td) / "esim_projects" / "designs" / "gf180" / "sv_in_v_proj" / "config.mk"
            self.assertTrue(cfg_mk.exists())

            content = cfg_mk.read_text(encoding="utf-8")
            self.assertIn("export SYNTH_HDL_FRONTEND = slang", content)
            self.assertIn("export PLATFORM        = gf180", content)

    def test_end_to_end_spice_64bit_bus_circuit(self):
        """Challenge 1.6: End-to-end SPICE netlist with 64-bit vector bus ports."""
        lines = [
            "* 64-bit bus inverter netlist",
            ".subckt inv64 " + " ".join([f"a_{i}_" for i in range(64)]) + " " + " ".join([f"y_{i}_" for i in range(64)]),
        ]
        for i in range(64):
            lines.append(f"a_inv_{i} [a_{i}_] [y_{i}_] d_inverter")
        lines.append(".model d_inverter d_inverter(rise_delay=1e-9)")
        lines.append(".ends")
        lines.append("X1 " + " ".join([f"din[{i}]" for i in range(64)]) + " " + " ".join([f"dout[{i}]" for i in range(64)]) + " inv64")

        netlist = "\n".join(lines)
        parsed = parse_string(netlist)
        circuit = extract_circuit(parsed, "bus64_top")

        self.assertEqual(len(circuit.gates), 64)
        bus_in = [p for p in circuit.ports if p.direction == "input" and p.is_bus]
        bus_out = [p for p in circuit.ports if p.direction == "output" and p.is_bus]

        self.assertEqual(len(bus_in), 1)
        self.assertEqual(bus_in[0].name, "din")
        self.assertEqual(bus_in[0].width, 64)

        self.assertEqual(len(bus_out), 1)
        self.assertEqual(bus_out[0].name, "dout")
        self.assertEqual(bus_out[0].width, 64)

        verilog = emit_verilog(circuit)
        self.assertIn("input [63:0] din", verilog)
        self.assertIn("output [63:0] dout", verilog)
        self.assertIn("assign din_0_ = din[0];", verilog)
        self.assertIn("assign din_63_ = din[63];", verilog)
        self.assertIn("assign dout[0] = dout_0_;", verilog)
        self.assertIn("assign dout[63] = dout_63_;", verilog)

    def test_blackbox_memory_dffram_subcircuit(self):
        """Challenge 2.4: DFFRAM memory block disambiguated and instantiated with standard DOUT pins."""
        netlist = """* DFFRAM memory test
.subckt DFFRAM_512x32 CLK EN WE ADDR_0_ ADDR_1_ ADDR_2_ DI_0_ DI_1_ DOUT_0_ DOUT_1_
.ends

X_ram CLK EN WE a_0_ a_1_ a_2_ din_0_ din_1_ dout_0_ dout_1_ DFFRAM_512x32
"""
        parsed = parse_string(netlist)
        circuit = extract_circuit(parsed, "ram_top")

        self.assertEqual(len(circuit.macro_instances), 1)
        self.assertEqual(circuit.macro_instances[0].subckt_name, "DFFRAM_512x32")

        verilog = emit_verilog(circuit)
        self.assertIn("DFFRAM_512x32 X_ram (", verilog)
        self.assertIn("input [2:0] a", verilog)
        self.assertIn("input [1:0] din", verilog)
        self.assertIn("output [1:0] dout", verilog)


if __name__ == "__main__":
    unittest.main()
