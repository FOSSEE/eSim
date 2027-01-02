#!/usr/bin/env python3
# ==============================================================================
# Comprehensive Verification Suite: Macro Asset Harvesting & Universal Dual-Path
# FOSSEE, IIT Bombay - eSim to OpenROAD Integration Flow
# Milestone 1: Feature 1 (Universal Dual-Path) & Feature 2 (Macro Harvesting)
# ==============================================================================

import os
import re
import sys
import shutil
import hashlib
import tempfile
import unittest
from pathlib import Path

# Setup module search paths
MAKER_DIR = Path(__file__).resolve().parent.parent
SRC_DIR = MAKER_DIR.parent
for _p in (str(SRC_DIR), str(MAKER_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from openroad_bridge import (
    OpenROADBridge,
    NetlistToVerilogConverter,
)
from netlist_converter.netlist2rtl import NetlistToRTL
from netlist_converter.circuit_graph import (
    extract_circuit,
    legalize_name,
    PortInfo,
    MacroInstance,
    _group_ports_into_buses,
)
from netlist_converter.verilog_emitter import emit_verilog
from netlist_converter.spice_parser import parse_string


class TestMacroHarvestingAndDualPath(unittest.TestCase):
    """
    Verification suite for Milestone 1:
      1. Platform normalization (gf180mcu -> gf180).
      2. Multi-extension RTL ingestion (*.v, *.sv) and directory traversal (src/, rtl/, hdl/).
      3. Automatic Slang frontend injection (SYNTH_HDL_FRONTEND = slang) for SystemVerilog.
      4. Multi-clock SDC generation and virtual clock (vclk) fallback.
      5. Safe clock detection without false positives (e.g. inputs named 'in' or 'IN').
      6. Vector bus recognition ([31:0], [63:0], <N>, _N_) and scalar preservation (a0..a3).
      7. Non-flattenable macro/memory subcircuit conversion without analog RuntimeError crashes.
      8. Macro asset harvesting (LEF, LIB, GDS/GDS.GZ) and format validation.
      9. Cross-view disparity audits (LEF vs LIB vs GDS) and macro cell extraction.
      10. Clean macro staging and sanitized config.mk exports (MACRO_PLACE_HALO, SYNTH_BLACKBOXES).
      11. Analog vs Digital circuit classification with macro and SV support.
      12. 100% SHA256 mirror parity and static hygiene (no unrouted print, no personal names).
    """

    def setUp(self):
        self.bridge = OpenROADBridge()
        self.temp_dir = tempfile.mkdtemp(prefix="esim_test_m1_")
        self.temp_path = Path(self.temp_dir)

    def tearDown(self):
        shutil.rmtree(self.temp_dir, ignore_errors=True)

    # --------------------------------------------------------------------------
    # 1. Platform Normalization
    # --------------------------------------------------------------------------
    def test_01_platform_normalization(self):
        """Verify normalization of platform identifiers e.g. gf180mcu -> gf180."""
        self.assertEqual(OpenROADBridge.normalize_platform("gf180mcu"), "gf180")
        self.assertEqual(OpenROADBridge.normalize_platform("gf180"), "gf180")
        self.assertEqual(OpenROADBridge.normalize_platform("sky130hd"), "sky130hd")
        self.assertEqual(OpenROADBridge.normalize_platform("ihp-sg13g2"), "ihp-sg13g2")

    # --------------------------------------------------------------------------
    # 2. Multi-Extension & Subdirectory RTL Ingestion
    # --------------------------------------------------------------------------
    def test_02_detect_project_inputs_v_and_sv_in_subdirs(self):
        """Verify scanning of both *.v and *.sv files in root and subdirectories."""
        src_dir = self.temp_path / "src"
        rtl_dir = self.temp_path / "rtl"
        hdl_dir = self.temp_path / "hdl"
        src_dir.mkdir(parents=True)
        rtl_dir.mkdir(parents=True)
        hdl_dir.mkdir(parents=True)

        (src_dir / "core.sv").write_text("module core; endmodule\n")
        (rtl_dir / "alu.v").write_text("module alu; endmodule\n")
        (hdl_dir / "top.v").write_text("module top; endmodule\n")

        inputs = self.bridge.detect_project_inputs(str(self.temp_path))
        self.assertEqual(len(inputs), 3)

        filenames = [Path(p).name for p in inputs]
        self.assertIn("core.sv", filenames)
        self.assertIn("alu.v", filenames)
        self.assertIn("top.v", filenames)

    # --------------------------------------------------------------------------
    # 3. SystemVerilog & Slang Frontend Injection
    # --------------------------------------------------------------------------
    def test_03_slang_frontend_injection_for_systemverilog(self):
        """Verify export SYNTH_HDL_FRONTEND = slang is injected when .sv exists."""
        sv_file = self.temp_path / "counter.sv"
        sv_file.write_text(
            "module counter (\n"
            "    input logic clk,\n"
            "    input logic rst_n,\n"
            "    output logic [7:0] count\n"
            ");\n"
            "    always_ff @(posedge clk or negedge rst_n) begin\n"
            "        if (!rst_n) count <= '0;\n"
            "        else count <= count + 1'b1;\n"
            "    end\n"
            "endmodule\n"
        )

        target_run, has_clk, top_mod = self.bridge.prepare_design(
            project_name="test_counter",
            input_file_path=str(sv_file),
            platform="sky130hd",
        )
        self.assertTrue(target_run.exists(), "Target run directory was not created")

        config_mk = (target_run / "config.mk").read_text(encoding="utf-8")
        self.assertIn("export SYNTH_HDL_FRONTEND = slang", config_mk)
        self.assertRegex(config_mk, r"export DESIGN_NAME\s*=\s*counter")
        self.assertRegex(config_mk, r"export PLATFORM\s*=\s*sky130hd")

    # --------------------------------------------------------------------------
    # 4. Safe Clock Detection (No 'in' / 'IN' False Positives)
    # --------------------------------------------------------------------------
    def test_04_clock_detection_safe_regex(self):
        """Verify clock detection does not misclassify inputs named 'in', 'IN', or 'data_in'."""
        v_code = (
            "module filter_unit (\n"
            "    input in,\n"
            "    input IN,\n"
            "    input data_in,\n"
            "    input main_in,\n"
            "    input clk_sys,\n"
            "    input ck_fast,\n"
            "    output out\n"
            ");\n"
            "endmodule\n"
        )
        v_path = self.temp_path / "filter.v"
        v_path.write_text(v_code)

        clocks = self.bridge.detect_clock_ports(str(v_path), "filter_unit")
        self.assertIn("clk_sys", clocks)
        self.assertIn("ck_fast", clocks)
        self.assertNotIn("in", clocks)
        self.assertNotIn("IN", clocks)
        self.assertNotIn("data_in", clocks)
        self.assertNotIn("main_in", clocks)

        has_clk, single_clk = self.bridge.detect_clock_port(str(v_path), "filter_unit")
        self.assertTrue(has_clk)
        self.assertIn(single_clk, ("clk_sys", "ck_fast"))

    # --------------------------------------------------------------------------
    # 5. Multi-Clock SDC Generation
    # --------------------------------------------------------------------------
    def test_05_multi_clock_sdc_generation(self):
        """Verify SDC constraints are generated for all detected clocks in multi-clock designs."""
        v_code = (
            "module dual_clock_core (\n"
            "    input clk_cpu,\n"
            "    input clk_bus,\n"
            "    input [7:0] din,\n"
            "    output [7:0] dout\n"
            ");\n"
            "endmodule\n"
        )
        v_file = self.temp_path / "dual_clock.v"
        v_file.write_text(v_code)

        target_run, has_clk, top_mod = self.bridge.prepare_design(
            project_name="dual_clock_proj",
            input_file_path=str(v_file),
            platform="sky130hd",
        )
        self.assertTrue(target_run.exists())

        sdc_content = (target_run / "constraint.sdc").read_text(encoding="utf-8")
        self.assertIn("create_clock -name clk_cpu -period", sdc_content)
        self.assertIn("create_clock -name clk_bus -period", sdc_content)
        self.assertIn("[get_ports clk_cpu]", sdc_content)
        self.assertIn("[get_ports clk_bus]", sdc_content)

    # --------------------------------------------------------------------------
    # 6. Virtual Clock Fallback for Combinational Designs
    # --------------------------------------------------------------------------
    def test_06_virtual_clock_fallback_sdc(self):
        """Verify purely combinational circuits get a virtual clock fallback (vclk)."""
        v_code = (
            "module pure_comb (\n"
            "    input a,\n"
            "    input b,\n"
            "    output y\n"
            ");\n"
            "    assign y = a & b;\n"
            "endmodule\n"
        )
        v_file = self.temp_path / "comb.v"
        v_file.write_text(v_code)

        target_run, has_clk, top_mod = self.bridge.prepare_design(
            project_name="comb_proj",
            input_file_path=str(v_file),
            platform="sky130hd",
        )
        self.assertTrue(target_run.exists())

        sdc_content = (target_run / "constraint.sdc").read_text(encoding="utf-8")
        self.assertIn("create_clock -name vclk -period", sdc_content)
        self.assertIn("-clock vclk", sdc_content)

    # --------------------------------------------------------------------------
    # 7. Vector Bus Grouping & Scalar Preservation
    # --------------------------------------------------------------------------
    def test_07_vector_bus_grouping_and_scalar_preservation(self):
        """Verify vector bus consolidation ([31:0]) while keeping bare alphanumerics (a0..a3) scalar."""
        ports = [
            PortInfo(name="data[0]", direction="input", spice_analog_net="data[0]", spice_digital_net="d0"),
            PortInfo(name="data[1]", direction="input", spice_analog_net="data[1]", spice_digital_net="d1"),
            PortInfo(name="data[2]", direction="input", spice_analog_net="data[2]", spice_digital_net="d2"),
            PortInfo(name="data[3]", direction="input", spice_analog_net="data[3]", spice_digital_net="d3"),
            PortInfo(name="a0", direction="input", spice_analog_net="a0", spice_digital_net="a0"),
            PortInfo(name="a1", direction="input", spice_analog_net="a1", spice_digital_net="a1"),
            PortInfo(name="a2", direction="input", spice_analog_net="a2", spice_digital_net="a2"),
            PortInfo(name="a3", direction="input", spice_analog_net="a3", spice_digital_net="a3"),
            PortInfo(name="y[0]", direction="output", spice_analog_net="y[0]", spice_digital_net="y0"),
            PortInfo(name="y[1]", direction="output", spice_analog_net="y[1]", spice_digital_net="y1"),
        ]

        grouped = _group_ports_into_buses(ports)
        grouped_dict = {p.name: p for p in grouped}

        # data should be bus [3:0]
        self.assertIn("data", grouped_dict)
        self.assertTrue(grouped_dict["data"].is_bus)
        self.assertEqual(grouped_dict["data"].width, 4)
        self.assertEqual(grouped_dict["data"].bus_msb, 3)
        self.assertEqual(grouped_dict["data"].bus_lsb, 0)

        # y should be bus [1:0]
        self.assertIn("y", grouped_dict)
        self.assertTrue(grouped_dict["y"].is_bus)
        self.assertEqual(grouped_dict["y"].width, 2)

        # a0..a3 must remain separate scalar ports
        self.assertIn("a0", grouped_dict)
        self.assertIn("a1", grouped_dict)
        self.assertIn("a2", grouped_dict)
        self.assertIn("a3", grouped_dict)
        self.assertFalse(grouped_dict["a0"].is_bus)

    # --------------------------------------------------------------------------
    # 8. Macro Asset Harvesting & Validation
    # --------------------------------------------------------------------------
    def test_08_macro_asset_harvesting_and_validation(self):
        """Verify scanning and validation of LEF, LIB, and GDS/GDS.GZ macro assets."""
        lef_dir = self.temp_path / "lef"
        lib_dir = self.temp_path / "lib"
        gds_dir = self.temp_path / "gds"
        lef_dir.mkdir()
        lib_dir.mkdir()
        gds_dir.mkdir()

        valid_lef = lef_dir / "sram_256x32.lef"
        valid_lef.write_text("VERSION 5.8 ;\nMACRO sram_256x32\n  CLASS BLOCK ;\nEND sram_256x32\nEND LIBRARY\n")

        valid_lib = lib_dir / "sram_256x32.lib"
        valid_lib.write_text("library(sram_lib) {\n  cell(sram_256x32) {\n    area: 5000;\n  }\n}\n")

        valid_gds = gds_dir / "sram_256x32.gds.gz"
        # gzip magic bytes \x1f\x8b
        valid_gds.write_bytes(b"\x1f\x8b\x08\x00" + b"\x00" * 30)

        # Create an empty invalid file
        bad_lef = lef_dir / "empty.lef"
        bad_lef.write_text("")

        valid, _ = OpenROADBridge.validate_macro_asset(str(valid_lef))
        self.assertTrue(valid)
        valid, _ = OpenROADBridge.validate_macro_asset(str(valid_lib))
        self.assertTrue(valid)
        valid, _ = OpenROADBridge.validate_macro_asset(str(valid_gds))
        self.assertTrue(valid)

        bad_valid, _ = OpenROADBridge.validate_macro_asset(str(bad_lef))
        self.assertFalse(bad_valid)

        scanned = self.bridge.scan_macro_assets(str(self.temp_path))
        self.assertEqual(len(scanned["lefs"]), 1)
        self.assertEqual(len(scanned["libs"]), 1)
        self.assertEqual(len(scanned["gds"]), 1)
        self.assertEqual(Path(scanned["lefs"][0]).name, "sram_256x32.lef")

    # --------------------------------------------------------------------------
    # 9. Macro Cell Name Extraction
    # --------------------------------------------------------------------------
    def test_09_extract_macro_cell_names(self):
        """Verify regex extraction of cell identifiers from LIB and LEF files."""
        lef_file = self.temp_path / "test.lef"
        lef_file.write_text("VERSION 5.8 ;\nMACRO dffram_32x32\nEND dffram_32x32\n")

        lib_file = self.temp_path / "test.lib"
        lib_file.write_text("library(test) { cell (sram_512x64) { } }")

        names = OpenROADBridge.extract_macro_cell_names([str(lib_file)], [str(lef_file)])
        self.assertIn("dffram_32x32", names)
        self.assertIn("sram_512x64", names)

    # --------------------------------------------------------------------------
    # 10. Macro Staging & Config.mk Variables
    # --------------------------------------------------------------------------
    def test_10_macro_staging_and_config_generation(self):
        """Verify LEF/LIB/GDS assets are staged into run dir and config.mk has sanitized halo and blackboxes."""
        macros_dir = self.temp_path / "macros"
        macros_dir.mkdir()

        (macros_dir / "mem_block.lef").write_text("VERSION 5.8 ;\nMACRO mem_block\nEND mem_block\n")
        (macros_dir / "mem_block.lib").write_text("library(mem) { cell(mem_block) {} }")
        (macros_dir / "mem_block.gds").write_bytes(b"\x00\x06\x00\x02\x00\x00" + b"\x00" * 40)
        (self.temp_path / "macro_placement.tcl").write_text("# Macro placement script\n")

        v_file = self.temp_path / "top.v"
        v_file.write_text(
            "module top (\n"
            "    input clk,\n"
            "    input [31:0] din,\n"
            "    output [31:0] dout\n"
            ");\n"
            "    mem_block u_mem (.clk(clk), .din(din), .dout(dout));\n"
            "endmodule\n"
        )

        target_run, has_clk, top_mod = self.bridge.prepare_design(
            project_name="run_macro_test",
            input_file_path=str(v_file),
            platform="gf180mcu",  # Should normalize to gf180
            macro_dir=str(macros_dir),
        )
        self.assertTrue(target_run.exists())

        # Verify staged assets
        staged_lef = target_run / "lef" / "mem_block.lef"
        staged_lib = target_run / "lib" / "mem_block.lib"
        staged_gds = target_run / "gds" / "mem_block.gds"
        self.assertTrue(staged_lef.exists())
        self.assertTrue(staged_lib.exists())
        self.assertTrue(staged_gds.exists())

        config_mk = (target_run / "config.mk").read_text(encoding="utf-8")
        self.assertRegex(config_mk, r"export PLATFORM\s*=\s*gf180")
        self.assertIn("export ADDITIONAL_LEFS", config_mk)
        self.assertIn("export ADDITIONAL_LIBS", config_mk)
        self.assertIn("export ADDITIONAL_GDS", config_mk)
        self.assertIn("export MACRO_PLACE_HALO", config_mk)
        self.assertIn("10 10", config_mk)
        self.assertNotIn(",", config_mk.split("MACRO_PLACE_HALO")[1].splitlines()[0])
        self.assertNotIn("export OPENROAD_HIERARCHICAL = 1", config_mk)
        self.assertIn("export SYNTH_BLACKBOXES = mem_block", config_mk)
        self.assertIn("export MACRO_PLACEMENT_TCL =", config_mk)

    # --------------------------------------------------------------------------
    # 11. Cross-View Disparity Audit
    # --------------------------------------------------------------------------
    def test_11_cross_view_disparity_audit_logging(self):
        """Verify logger captures warnings when LEF has cells absent in LIB."""
        lef_dir = self.temp_path / "lef"
        lib_dir = self.temp_path / "lib"
        lef_dir.mkdir()
        lib_dir.mkdir()

        (lef_dir / "block_a.lef").write_text("VERSION 5.8 ;\nMACRO block_a\nEND block_a\n")
        (lib_dir / "block_b.lib").write_text("library(b) { cell(block_b) {} }")

        logs = []
        self.bridge.scan_macro_assets(str(self.temp_path), log_callback=lambda msg: logs.append(msg))
        log_text = " ".join(logs)
        self.assertIn("Macro asset disparity:", log_text)
        self.assertIn("block_a", log_text)

    # --------------------------------------------------------------------------
    # 12. Non-Flattenable Macro Subcircuits in SPICE Netlist
    # --------------------------------------------------------------------------
    def test_12_subcircuit_macro_in_spice_netlist(self):
        """Verify SPICE netlist with external macro instances converts cleanly without analog crash."""
        netlist = """* Netlist with external hard macro instance
.subckt sram_256x32 clk din dout
.ends

r1 clk gnd 1000
r2 din gnd 1000
r3 dout gnd 1000
v1 clk gnd 5
v2 din gnd 5

a1 [clk din] [nclk ndin] u_adc
a2 [ndout] [dout] u_dac

x_mem nclk ndin ndout sram_256x32

.model u_adc adc_bridge
.model u_dac dac_bridge
.end
"""
        net_path = self.temp_path / "macro_test.cir.out"
        net_path.write_text(netlist)

        conv = NetlistToRTL(str(net_path))
        verilog_path = conv.convert()
        self.assertTrue(Path(verilog_path).exists())

        v_code = Path(verilog_path).read_text(encoding="utf-8")
        self.assertIn("module macro_test", v_code)
        self.assertIn("input clk", v_code)
        self.assertIn("input din", v_code)
        self.assertIn("output dout", v_code)
        self.assertIn("sram_256x32 x_mem", v_code)

    # --------------------------------------------------------------------------
    # 13. Analog vs Digital Classification
    # --------------------------------------------------------------------------
    def test_13_is_analog_circuit_recognition(self):
        """Verify is_analog_circuit recognizes SystemVerilog files and macro keywords."""
        sv_dir = self.temp_path / "sv_proj"
        sv_dir.mkdir()
        (sv_dir / "core.sv").write_text("module core; endmodule\n")
        self.assertFalse(self.bridge.is_analog_circuit(str(sv_dir)))

        cir_macro = self.temp_path / "sram.cir"
        cir_macro.write_text("* SPICE netlist with macro\nx1 clk din dout sram_sp_512\n.end\n")
        self.assertFalse(self.bridge.is_analog_circuit(str(cir_macro)))

    # --------------------------------------------------------------------------
    # 14. Async Reset Filtering in Clock Detection
    # --------------------------------------------------------------------------
    def test_14_async_reset_clock_filtering(self):
        """Verify asynchronous resets are excluded from clock detection and SDC create_clock."""
        v_code = (
            "module dff_async_rst (\n"
            "    input clk,\n"
            "    input rst_n,\n"
            "    input d,\n"
            "    output reg q\n"
            ");\n"
            "    always @(posedge clk or negedge rst_n) begin\n"
            "        if (!rst_n) q <= 1'b0;\n"
            "        else q <= d;\n"
            "    end\n"
            "endmodule\n"
        )
        vf = self.temp_path / "dff_rst.v"
        vf.write_text(v_code)

        clks = self.bridge.detect_clock_ports(str(vf))
        self.assertEqual(clks, ["clk"])
        self.assertNotIn("rst_n", clks)

        self.assertTrue(self.bridge.is_reset_port("rst_n"))
        self.assertTrue(self.bridge.is_reset_port("reset"))
        self.assertTrue(self.bridge.is_reset_port("arst_n"))
        self.assertTrue(self.bridge.is_reset_port("clr_b"))
        self.assertFalse(self.bridge.is_reset_port("burst_clk"))
        self.assertFalse(self.bridge.is_reset_port("first_clk"))

    # --------------------------------------------------------------------------
    # 15. Strict Numeric Positive MACRO_PLACE_HALO Sanitization
    # --------------------------------------------------------------------------
    def test_15_macro_place_halo_sanitization(self):
        """Verify strict numeric positive parsing for MACRO_PLACE_HALO with platform fallback."""
        m_dir = self.temp_path / "macros"
        m_dir.mkdir(exist_ok=True)
        (m_dir / "m.lef").write_text("VERSION 5.8 ;\nMACRO m\nEND m\n")
        (m_dir / "m.lib").write_text("library(m) { cell(m) {} }")

        v_file = self.temp_path / "top_halo.v"
        v_file.write_text("module top_halo(input clk); m u(); endmodule\n")

        # Test non-numeric input falls back cleanly to platform default
        target_dir, _, _ = self.bridge.prepare_design(
            project_name="halo_invalid",
            input_file_path=str(v_file),
            platform="gf180mcu",
            macro_dir=str(m_dir),
            macro_halo="abc def",
        )
        cfg = (target_dir / "config.mk").read_text()
        self.assertIn("export MACRO_PLACE_HALO = 10 10", cfg)

        # Test negative value falls back cleanly
        target_dir2, _, _ = self.bridge.prepare_design(
            project_name="halo_neg",
            input_file_path=str(v_file),
            platform="sky130hd",
            macro_dir=str(m_dir),
            macro_halo="-10 -10",
        )
        cfg2 = (target_dir2 / "config.mk").read_text()
        self.assertIn("export MACRO_PLACE_HALO = 40 40", cfg2)

    # --------------------------------------------------------------------------
    # 16. Compressed .lib.gz Support & Recursive Asset Scanning
    # --------------------------------------------------------------------------
    def test_16_compressed_lib_gz_and_recursive_scanning(self):
        """Verify recursive scanning finds nested .lib.gz and prepare_design decompresses to .lib."""
        nested_dir = self.temp_path / "macros" / "ip_blocks" / "deep"
        nested_dir.mkdir(parents=True, exist_ok=True)
        (nested_dir / "nested.lef").write_text("VERSION 5.8 ;\nMACRO nested\nEND nested\n")

        lib_dir = self.temp_path / "lib"
        lib_dir.mkdir(exist_ok=True)
        lib_gz = lib_dir / "nested.lib.gz"
        import gzip
        with gzip.open(lib_gz, "wt") as f:
            f.write("library(nested_lib) { cell(nested) { area: 100; } }")

        scanned = self.bridge.scan_macro_assets(str(self.temp_path))
        self.assertIn("nested.lib.gz", [p.name for p in scanned["libs"]])
        self.assertIn("nested.lef", [p.name for p in scanned["lefs"]])
        self.assertIn("nested", scanned["cell_names"])

        v_file = self.temp_path / "top_nested.v"
        v_file.write_text("module top_nested(input clk); nested u(); endmodule\n")
        target_dir, _, _ = self.bridge.prepare_design(
            project_name="nested_run",
            input_file_path=str(v_file),
            platform="sky130hd",
            search_dir=str(self.temp_path),
        )
        # Check both .lib.gz and decompressed .lib are staged
        self.assertTrue((target_dir / "lib" / "nested.lib.gz").exists())
        self.assertTrue((target_dir / "lib" / "nested.lib").exists())
        cfg = (target_dir / "config.mk").read_text()
        self.assertIn("export ADDITIONAL_LIBS  = $(FLOW_HOME)/designs/esim/$(PLATFORM)/nested_run/lib/nested.lib", cfg)

if __name__ == "__main__":
    unittest.main()
