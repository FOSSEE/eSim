# =====================================================================
#          FILE: verilog_emitter.py
#
#   DESCRIPTION: Generates synthesizable Verilog from a DigitalCircuit
#                extracted by circuit_graph.py.  Combinational gates use
#                structural primitives; sequential elements use
#                behavioral ``always`` blocks.
#
# Developed by: FOSSEE, IIT Bombay - eSim-OpenROAD Flow
# eSim-OpenROAD Flow Automation
#  ORGANIZATION: eSim Team at FOSSEE, IIT Bombay
#       CREATED: 2026-09-30
#      REVISION: 2026-10-03 — Added behavioral sequential emission
# =====================================================================

"""Verilog code emitter for eSim digital circuits.

Produces synthesizable Verilog:
- Combinational gates → structural primitives (``and``, ``or``, etc.)
- Sequential elements → behavioral ``always`` blocks (``d_jkff``, etc.)
"""


def emit_verilog(circuit):
    """Generate a Verilog module string from a DigitalCircuit.

    Parameters
    ----------
    circuit : circuit_graph.DigitalCircuit

    Returns
    -------
    str
        Complete Verilog module source.
    """
    lines = []

    # ── Pre-compute which output ports are driven by always blocks ─
    # These need ``output reg`` instead of ``output`` in Verilog-2005.
    seq_regs = set()
    for gate in circuit.gates:
        if gate.pin_map is not None:
            q = gate.pin_map.get("q")
            if q and not _is_constant(q):
                seq_regs.add(q)

    # ── Module header ─────────────────────────────────────────────
    if getattr(circuit, "needs_escape", False):
        lines.append(f"module \\{circuit.module_name} (")
    else:
        lines.append(f"module {circuit.module_name} (")

    port_decls = []
    bus_assignments = []

    for port in circuit.ports:
        if getattr(port, "is_bus", False):
            range_str = f"[{port.bus_msb}:{port.bus_lsb}]"
            if port.direction == "output" and port.name in seq_regs:
                port_decls.append(f"    output reg {range_str} {port.name}")
            else:
                port_decls.append(f"    {port.direction} {range_str} {port.name}")

            for bit_idx, scalar_net in sorted(port.bit_map.items()):
                if port.direction == "input":
                    bus_assignments.append(f"assign {scalar_net} = {port.name}[{bit_idx}];")
                else:
                    bus_assignments.append(f"assign {port.name}[{bit_idx}] = {scalar_net};")
        else:
            if port.direction == "output" and port.name in seq_regs:
                port_decls.append(f"    output reg {port.name}")
            else:
                port_decls.append(f"    {port.direction} {port.name}")

    lines.append(",\n".join(port_decls))
    lines.append(");")
    lines.append("")

    # ── Reg declarations for internal sequential nets ─────────────
    # Only needed for sequential outputs that are NOT module ports
    # (e.g. internal flip-flop outputs feeding other gates).
    port_names = {p.name for p in circuit.ports}
    internal_regs = seq_regs - port_names

    # ── Wire declarations ─────────────────────────────────────────
    # Exclude internal nets that will be declared as 'reg'
    wires_to_declare = [w for w in circuit.wires if w not in internal_regs and w not in port_names]
    if wires_to_declare:
        for wire in sorted(wires_to_declare):
            lines.append(f"wire {wire};")
        lines.append("")

    if internal_regs:
        for reg_name in sorted(internal_regs):
            lines.append(f"reg {reg_name};")
        lines.append("")

    # ── Vector bus continuous bit bindings ────────────────────────
    if bus_assignments:
        lines.append("    // Vector bus continuous bit bindings")
        lines.extend([f"    {ba}" for ba in bus_assignments])
        lines.append("")

    # ── Gate instantiations / behavioral blocks ───────────────────
    for gate in circuit.gates:
        if gate.pin_map is not None:
            # Sequential element — emit behavioral always block
            block = _emit_sequential(gate)
            if block:
                lines.append(block)
        else:
            # Combinational gate — emit structural primitive
            line = _emit_combinational(gate)
            if line:
                lines.append(line)

    # ── Macro / Subcircuit Instantiations ─────────────────────────
    macros = getattr(circuit, "macro_instances", []) or []
    if macros:
        lines.append("")
        lines.append("    // Macro and Subcircuit Instantiations")
        for mi in macros:
            if mi.port_map:
                conns = ", ".join(f".{k}({v})" for k, v in sorted(mi.port_map.items()))
                lines.append(f"    {mi.subckt_name} {mi.inst_name} ({conns});")
            elif mi.nets:
                conns = ", ".join(mi.nets)
                lines.append(f"    {mi.subckt_name} {mi.inst_name} ({conns});")

    lines.append("")
    lines.append("endmodule")
    lines.append("")

    return "\n".join(lines)


# ── Combinational Emission ────────────────────────────────────────

def _emit_combinational(gate):
    """Emit a single Verilog gate primitive instantiation.

    Format: ``<type> <inst> (<output>, <input1>, <input2>, ...);``

    Verilog gate primitives put the output first.
    """
    gate_type = gate.gate_type

    if gate_type in ("and", "nand", "or", "nor", "xor", "xnor"):
        if not gate.outputs or not gate.inputs:
            return None
        output = gate.outputs[0]
        inputs = ", ".join(gate.inputs)
        return f"{gate_type} {gate.inst_name} ({output}, {inputs});"

    if gate_type in ("not", "buf"):
        if not gate.outputs or not gate.inputs:
            return None
        output = gate.outputs[0]
        inp = gate.inputs[0]
        return f"{gate_type} {gate.inst_name} ({output}, {inp});"

    if gate_type == "bufif1":
        if not gate.outputs or len(gate.inputs) < 2:
            return None
        output = gate.outputs[0]
        inp = gate.inputs[0]
        enable = gate.inputs[1]
        return f"{gate_type} {gate.inst_name} ({output}, {inp}, {enable});"

    return f"// WARNING: unhandled combinational gate type: {gate_type}"


# ── Sequential Emission ──────────────────────────────────────────

def _is_constant(net_name):
    """Check if a net name is a Verilog constant literal."""
    return net_name in ("1'b0", "1'b1")


def _emit_sequential(gate):
    """Emit a behavioral always block for a sequential element.

    Dispatches to the appropriate template based on ``gate.gate_type``.
    """
    emitters = {
        "jkff":    _emit_jkff,
        "dff":     _emit_dff,
        "tff":     _emit_tff,
        "srff":    _emit_srff,
        "dlatch":  _emit_dlatch,
        "srlatch": _emit_srlatch,
    }
    emitter = emitters.get(gate.gate_type)
    if emitter is None:
        return f"// WARNING: unsupported sequential type: {gate.gate_type}"
    return emitter(gate)


def _emit_async_header(clk, set_pin, reset_pin):
    """Build the sensitivity list for flip-flops."""
    sens = [f"posedge {clk}"]
    has_set = not _is_constant(set_pin)
    has_reset = not _is_constant(reset_pin)

    if has_set:
        sens.append(f"posedge {set_pin}")
    if has_reset:
        sens.append(f"posedge {reset_pin}")

    return " or ".join(sens)


def _emit_jkff(gate):
    """Emit behavioral Verilog for a JK flip-flop."""
    pm = gate.pin_map
    j     = pm.get("j", "1'b0")
    k     = pm.get("k", "1'b0")
    clk   = pm.get("clk", "clk")
    set_  = pm.get("set", "1'b0")
    reset = pm.get("reset", "1'b0")
    q     = pm.get("q", "q")
    qbar  = pm.get("qbar")

    sensitivity = _emit_async_header(clk, set_, reset)

    lines = [f"// JK flip-flop instance {gate.inst_name}"]
    lines.append(f"always @({sensitivity}) begin")

    has_set = not _is_constant(set_)
    has_reset = not _is_constant(reset)

    if has_set and has_reset:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else begin")
    elif has_set:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else begin")
    elif has_reset:
        lines.append(f"    if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else begin")
    else:
        lines.append(f"    begin")

    lines.append(f"        case ({{{j}, {k}}})")
    lines.append(f"            2'b00: {q} <= {q};")
    lines.append(f"            2'b01: {q} <= 1'b0;")
    lines.append(f"            2'b10: {q} <= 1'b1;")
    lines.append(f"            2'b11: {q} <= ~{q};")
    lines.append(f"            default: {q} <= {q};")
    lines.append(f"        endcase")
    lines.append(f"    end")
    lines.append(f"end")

    if qbar and not _is_constant(qbar):
        lines.append(f"assign {qbar} = ~{q};")

    return "\n".join(lines)


def _emit_dff(gate):
    """Emit behavioral Verilog for a D flip-flop."""
    pm = gate.pin_map
    data  = pm.get("data", "1'b0")
    clk   = pm.get("clk", "clk")
    set_  = pm.get("set", "1'b0")
    reset = pm.get("reset", "1'b0")
    q     = pm.get("q", "q")
    qbar  = pm.get("qbar")

    sensitivity = _emit_async_header(clk, set_, reset)

    lines = [f"// D flip-flop instance {gate.inst_name}"]
    lines.append(f"always @({sensitivity}) begin")

    has_set = not _is_constant(set_)
    has_reset = not _is_constant(reset)

    if has_set and has_reset:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else")
    elif has_set:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else")
    elif has_reset:
        lines.append(f"    if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else")
    else:
        lines.append(f"    ")

    lines.append(f"        {q} <= {data};")
    lines.append(f"end")

    if qbar and not _is_constant(qbar):
        lines.append(f"assign {qbar} = ~{q};")

    return "\n".join(lines)


def _emit_tff(gate):
    """Emit behavioral Verilog for a T flip-flop."""
    pm = gate.pin_map
    t     = pm.get("t", "1'b0")
    clk   = pm.get("clk", "clk")
    set_  = pm.get("set", "1'b0")
    reset = pm.get("reset", "1'b0")
    q     = pm.get("q", "q")
    qbar  = pm.get("qbar")

    sensitivity = _emit_async_header(clk, set_, reset)

    lines = [f"// T flip-flop instance {gate.inst_name}"]
    lines.append(f"always @({sensitivity}) begin")

    has_set = not _is_constant(set_)
    has_reset = not _is_constant(reset)

    if has_set and has_reset:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else if ({t})")
    elif has_set:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else if ({t})")
    elif has_reset:
        lines.append(f"    if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else if ({t})")
    else:
        lines.append(f"    if ({t})")

    lines.append(f"        {q} <= ~{q};")
    lines.append(f"end")

    if qbar and not _is_constant(qbar):
        lines.append(f"assign {qbar} = ~{q};")

    return "\n".join(lines)


def _emit_srff(gate):
    """Emit behavioral Verilog for an SR flip-flop."""
    pm = gate.pin_map
    s     = pm.get("s", "1'b0")
    r     = pm.get("r", "1'b0")
    clk   = pm.get("clk", "clk")
    set_  = pm.get("set", "1'b0")
    reset = pm.get("reset", "1'b0")
    q     = pm.get("q", "q")
    qbar  = pm.get("qbar")

    sensitivity = _emit_async_header(clk, set_, reset)

    lines = [f"// SR flip-flop instance {gate.inst_name}"]
    lines.append(f"always @({sensitivity}) begin")

    has_set = not _is_constant(set_)
    has_reset = not _is_constant(reset)

    if has_set and has_reset:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else begin")
    elif has_set:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} <= 1'b1;")
        lines.append(f"    else begin")
    elif has_reset:
        lines.append(f"    if ({reset})")
        lines.append(f"        {q} <= 1'b0;")
        lines.append(f"    else begin")
    else:
        lines.append(f"    begin")

    lines.append(f"        case ({{{s}, {r}}})")
    lines.append(f"            2'b01: {q} <= 1'b0;")
    lines.append(f"            2'b10: {q} <= 1'b1;")
    lines.append(f"            2'b11: {q} <= 1'bx;")
    lines.append(f"            default: {q} <= {q};")
    lines.append(f"        endcase")
    lines.append(f"    end")
    lines.append(f"end")

    if qbar and not _is_constant(qbar):
        lines.append(f"assign {qbar} = ~{q};")

    return "\n".join(lines)


def _emit_dlatch(gate):
    """Emit behavioral Verilog for a D latch."""
    pm = gate.pin_map
    d     = pm.get("d", "1'b0")
    en    = pm.get("enable", "1'b0")
    set_  = pm.get("set", "1'b0")
    reset = pm.get("reset", "1'b0")
    q     = pm.get("q", "q")
    qbar  = pm.get("qbar")

    lines = [f"// D latch instance {gate.inst_name}"]
    lines.append(f"always @(*) begin")

    has_set = not _is_constant(set_)
    has_reset = not _is_constant(reset)

    if has_set:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} = 1'b1;")
        if has_reset:
            lines.append(f"    else if ({reset})")
            lines.append(f"        {q} = 1'b0;")
        lines.append(f"    else if ({en})")
    elif has_reset:
        lines.append(f"    if ({reset})")
        lines.append(f"        {q} = 1'b0;")
        lines.append(f"    else if ({en})")
    else:
        lines.append(f"    if ({en})")

    lines.append(f"        {q} = {d};")
    lines.append(f"end")

    if qbar and not _is_constant(qbar):
        lines.append(f"assign {qbar} = ~{q};")

    return "\n".join(lines)


def _emit_srlatch(gate):
    """Emit behavioral Verilog for an SR latch."""
    pm = gate.pin_map
    s     = pm.get("s", "1'b0")
    r     = pm.get("r", "1'b0")
    en    = pm.get("enable", "1'b0")
    set_  = pm.get("set", "1'b0")
    reset = pm.get("reset", "1'b0")
    q     = pm.get("q", "q")
    qbar  = pm.get("qbar")

    lines = [f"// SR latch instance {gate.inst_name}"]
    lines.append(f"always @(*) begin")

    has_set = not _is_constant(set_)
    has_reset = not _is_constant(reset)

    if has_set:
        lines.append(f"    if ({set_})")
        lines.append(f"        {q} = 1'b1;")
        if has_reset:
            lines.append(f"    else if ({reset})")
            lines.append(f"        {q} = 1'b0;")
        lines.append(f"    else if ({en}) begin")
    elif has_reset:
        lines.append(f"    if ({reset})")
        lines.append(f"        {q} = 1'b0;")
        lines.append(f"    else if ({en}) begin")
    else:
        lines.append(f"    if ({en}) begin")

    lines.append(f"        case ({{{s}, {r}}})")
    lines.append(f"            2'b01: {q} = 1'b0;")
    lines.append(f"            2'b10: {q} = 1'b1;")
    lines.append(f"            2'b11: {q} = 1'bx;")
    lines.append(f"            default: {q} = {q};")
    lines.append(f"        endcase")
    lines.append(f"    end")
    lines.append(f"end")

    if qbar and not _is_constant(qbar):
        lines.append(f"assign {qbar} = ~{q};")

    return "\n".join(lines)
