# =====================================================================
#          FILE: netlist2rtl.py
#
#   DESCRIPTION: This file is used to convert netlist to verilog
#
# Developed by: FOSSEE, IIT Bombay - eSim-OpenROAD Flow
# eSim-OpenROAD Flow Automation
#  ORGANIZATION: eSim Team at FOSSEE, IIT Bombay
#       CREATED: Monday 2 March 2026
#      REVISION: 2026-09-30 — Rewritten to use parser-based conversion
# FOSSEE EDA Team
# =====================================================================

import os
import sys
import logging

logger = logging.getLogger(__name__)


class NetlistToRTL:

    def __init__(self, cir_file, log_callback=None):

        self.cir_file = cir_file
        self.log_callback = log_callback

        # Handle both .cir and .cir.out inputs.
        # The frontend passes .cir but the actual netlist file is .cir.out.
        self.cir_out_file = self._resolve_cir_out(cir_file)

        basename = os.path.basename(cir_file)
        # Strip .cir.out first, then .cir (for frontend compatibility)
        if basename.endswith(".cir.out"):
            project_name = basename[:-len(".cir.out")]
        elif basename.endswith(".cir"):
            project_name = basename[:-len(".cir")]
        else:
            project_name = basename

        # project_name is used for the output filename (must match eSim GUI)
        self.project_name = project_name

        # module_name is the Verilog identifier (legalized).
        # OpenROAD's formal verification backend (KeplerFormal/naja)
        # fails to parse Verilog escaped identifiers that start with a digit.
        # To maintain compatibility, we prefix numeric module names with 'n_'.
        self.module_name = project_name
        if self.module_name and self.module_name[0].isdigit():
            self.module_name = "n_" + self.module_name
        self.needs_escape = False
        self.circuit = None

    def _log(self, message: str, level: str = "INFO"):
        lvl = getattr(logging, level.upper(), logging.INFO)
        logger.log(lvl, message)
        if self.log_callback:
            try:
                self.log_callback(message)
            except Exception:
                pass

    @staticmethod
    def _resolve_cir_out(cir_file):
        """Find the actual netlist file.

        The frontend may pass ``foo.cir`` but the simulation output
        is ``foo.cir.out``.  Try both paths.
        """
        cir_file = str(cir_file)
        if os.path.exists(cir_file):
            # If it ends with .cir, check if .cir.out exists
            if cir_file.endswith(".cir"):
                cir_out = cir_file + ".out"
                if os.path.exists(cir_out):
                    return cir_out
            return cir_file

        # File doesn't exist — try adding .out
        if cir_file.endswith(".cir"):
            cir_out = cir_file + ".out"
            if os.path.exists(cir_out):
                return cir_out

        return cir_file  # let it fail later with a clear message

    def convert(self):
        """Convert the XSPICE netlist to synthesizable Verilog.

        Returns the path to the generated ``.v`` file.
        """
        try:
            from .spice_parser import parse_file
            from .circuit_graph import extract_circuit
            from .verilog_emitter import emit_verilog
            from .sdc_emitter import emit_sdc
            from .tb_generator import emit_testbench
        except ImportError:
            # Fallback when executed directly as a script by the eSim GUI
            from spice_parser import parse_file
            from circuit_graph import extract_circuit
            from verilog_emitter import emit_verilog
            from sdc_emitter import emit_sdc
            from tb_generator import emit_testbench

        if not os.path.exists(self.cir_out_file):
            raise FileNotFoundError(
                f"\nNetlist file not found:\n{self.cir_out_file}\n"
            )

        self._log(f"Parsing: {self.cir_out_file}")

        parsed = parse_file(self.cir_out_file)

        self._log(f"  Models found   : {len(parsed.models)}")
        self._log(f"  Instances (a)  : {len(parsed.instances)}")
        self._log(f"  Subckt inst (x): {len(parsed.subckt_instances)}")
        self._log(f"  V-sources      : {len(parsed.voltage_sources)}")
        self._log(f"  Includes       : {parsed.includes}")

        circuit = extract_circuit(
            parsed,
            self.module_name,
            needs_escape=self.needs_escape
        )
        self.circuit = circuit
        self.module_name = circuit.module_name

        self._log(f"Extracted circuit: {circuit.module_name}")
        self._log(f"  Ports  : {len(circuit.ports)}")
        self._log(f"  Wires  : {len(circuit.wires)}")
        self._log(f"  Gates  : {len(circuit.gates)}")

        if circuit.clock_net:
            self._log(f"  Clock  : {circuit.clock_net} (period={circuit.clock_period})")

        if getattr(circuit, "generated_clocks", None):
            self._log(f"  Generated Clocks: {len(circuit.generated_clocks)}")
            for gc in circuit.generated_clocks:
                self._log(f"    - {gc.name}: net={gc.target_net}, /={gc.divide_by} (from {gc.master_port})")

        verilog = emit_verilog(circuit)
        sdc = emit_sdc(circuit)
        tb = emit_testbench(circuit, parsed)

        # Write output alongside the input file
        project_dir = os.path.dirname(self.cir_out_file)

        output_file = os.path.join(
            project_dir,
            self.project_name + ".v"
        )

        sdc_file = os.path.join(
            project_dir,
            self.project_name + ".sdc"
        )

        tb_file = os.path.join(
            project_dir,
            self.project_name + "_tb.v"
        )

        with open(output_file, "w", encoding="utf-8") as f:
            f.write(verilog)

        with open(sdc_file, "w", encoding="utf-8") as f:
            f.write(sdc)

        with open(tb_file, "w", encoding="utf-8") as f:
            f.write(tb)

        self.tb_file = tb_file
        self.sdc_file = sdc_file
        return output_file


# ----------------------------------------
# MAIN
# ----------------------------------------

def main():

    if len(sys.argv) < 2:
        sys.stderr.write("\nUsage:\npython3 netlist2rtl.py file.cir.out\n\n")
        sys.exit(1)

    cir_file = sys.argv[1]
    logging.basicConfig(level=logging.INFO, format="%(message)s")
    logger.info("\n========== NETLIST TO RTL ==========")

    try:
        converter = NetlistToRTL(cir_file)
        output_file = converter.convert()
        logger.info("\n========== COMPLETED ==========")
        logger.info(f"\nGenerated : {output_file}\n")
    except Exception as e:
        logger.error(f"\nERROR: {e}\n")
        sys.exit(1)


if __name__ == "__main__":

    main()
