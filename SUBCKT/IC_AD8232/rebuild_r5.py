"""Build the AD8232 simulation model from the Analog Devices file.

The downloaded model is changed so that it runs in ngspice, and the control
layer in AD8232_R5_controls.spi is added to it. R5 is the model revision.
"""

import hashlib
import re

VENDOR_SHA256 = (
    "0386d708f2ad140b03fe40e430296ec1bfba8a3118628034cdc3e3a842db1aa8"
)
MODEL_SHA256 = (
    "23b850df7d9cf93da3df630239edc20497f0b0a4fd0fc8d20a04e55192709c64"
)
DUMMY_ELEMENTS = {"R24", "R23", "R22", "R21", "R20", "R3", "I26"}


def adapt_analog_core(source):
    """Return the Analog Devices model with ngspice-compatible elements."""
    if hashlib.sha256(source).hexdigest() != VENDOR_SHA256:
        raise ValueError(
            "This is not the supported Analog Devices AD8232 model (2014)"
        )
    out = [
        "* Locally generated adaptation of the Analog Devices model."
        " Do not redistribute."
    ]
    for line in source.decode("utf-8").splitlines():
        stripped = line.strip()
        tokens = stripped.split()
        if not tokens or stripped.startswith("*"):
            out.append(line)
            continue
        command = tokens[0].upper()
        if command == ".SUBCKT":
            tokens[1] = "AD8232_CORE_ESIM"
            tokens.append("SAT_RAW")
            out.append(" ".join(tokens))
            continue
        if command == ".ENDS":
            out.extend([
                "* Added observation of the beta core pre-limiter signal,"
                " not a package pin.",
                "E_ESIM_SAT SAT_RAW GND 18 GND 1",
                ".ENDS AD8232_CORE_ESIM",
            ])
            continue
        if command in DUMMY_ELEMENTS:
            continue
        if stripped.startswith("."):
            out.append(line)
            continue
        if command.startswith("D") and tokens[-1].upper() == "DX":
            a, b = ["GND" if node == "0" else node for node in tokens[1:3]]
            out.append(
                "* eSim numerical adaptation: piecewise-linear near-ideal"
                " clamp replaces DX IS=5 A diode."
            )
            out.append(f"BCLAMP_{tokens[0]} {a} {b} I=max(V({a},{b}),0)")
            continue

        # Passive and behavioral elements have 2 nodes in this model, and
        # linear dependent sources have 4.
        two_nodes = command[0] in "RCDIV" or "VALUE" in stripped.upper()
        for index in range(1, 3 if two_nodes else 5):
            if tokens[index] == "0":
                tokens[index] = "GND"
        out.append(
            re.sub(
                r"\bV\(([^(),]+)\)",
                r"V(\1,GND)",
                " ".join(tokens),
                flags=re.I,
            )
        )
    return "\n".join(out) + "\n"


def rebuild_model(source, wrapper):
    """Return the complete model from the vendor file and control layer."""
    core = adapt_analog_core(source)
    ports = next(
        line.split()[2:]
        for line in wrapper.splitlines()
        if line.upper().startswith(".SUBCKT AD8232_ESIM ")
    )
    pins = " ".join(ports)
    engine = wrapper.replace("AD8232_ESIM", "AD8232_ESIM_ENGINE")
    if not engine.endswith("\n"):
        engine += "\n"
    model = (
        "* Locally generated R5 eSim extension around the vendor-derived"
        " core.\n"
        f".subckt AD8232_ESIM {pins}\n"
        f"XENGINE {pins} AD8232_ESIM_ENGINE\n"
        f"{core}\n{engine}\n.ends AD8232_ESIM\n"
    )
    data = model.replace("\n", "\r\n").encode("utf-8")
    if hashlib.sha256(data).hexdigest() != MODEL_SHA256:
        raise ValueError("The rebuilt AD8232 model has an unexpected checksum")
    return data
