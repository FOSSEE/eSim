"""Apply an explicit project thermal-control profile during conversion."""

from pathlib import Path
import json
import math
import os
import re
import tempfile

PROFILE_NAME = "esim_thermal_controls.json"
_ANALYSES = {
    ".ac",
    ".dc",
    ".disto",
    ".noise",
    ".op",
    ".pz",
    ".sens",
    ".tf",
    ".tran",
}
_INITIAL = {".ic", ".nodeset", ".option", ".options", ".temp"}
_SCALE = {
    "": 1.0,
    "t": 1e12,
    "g": 1e9,
    "meg": 1e6,
    "k": 1e3,
    "m": 1e-3,
    "u": 1e-6,
    "n": 1e-9,
    "p": 1e-12,
    "f": 1e-15,
}


def spice_number(token):
    """Return the value of a SPICE number such as 10n or 4e-03."""
    # eSim's scientific formatter can append e-00 to an existing exponent.
    # Accept that zero suffix only; it does not change the numeric value.
    token = token.lower()
    token = re.sub(r"(e[+-]?\d+)e[+-]?0+$", r"\1", token)
    match = re.fullmatch(
        r"([+-]?(?:\d+(?:\.\d*)?|\.\d+)(?:e[+-]?\d+)?)(meg|[tgkmunpf]?)", token
    )
    if not match:
        raise ValueError("Unsupported analysis number: " + token)
    value = float(match[1]) * _SCALE[match[2]]
    if not math.isfinite(value):
        raise ValueError("Nonfinite analysis number")
    return value


def transient(line):
    """Return the numbers of a transient command after checking them."""
    fields = line.strip().lower().split()
    if not fields or fields[0] not in ("tran", ".tran") or len(fields) < 3:
        raise ValueError("Thermal profile requires transient analysis")
    numbers = [spice_number(t) for t in fields[1:]]
    if len(numbers) not in (2, 3, 4):
        raise ValueError("Unsupported transient arguments")
    if numbers[0] <= 0 or numbers[1] <= 0:
        raise ValueError("Transient step and stop must be positive")
    if len(numbers) > 2 and not 0 <= numbers[2] < numbers[1]:
        raise ValueError("Invalid transient start")
    if len(numbers) > 3 and numbers[3] <= 0:
        raise ValueError("Invalid maximum timestep")
    return numbers


def load_profile(directory):
    """Return the project's thermal profile, or None if it has none."""
    path = Path(directory) / PROFILE_NAME
    if not path.is_file():
        return None
    profile = json.loads(path.read_text(encoding="utf-8-sig"))
    if (
        set(profile)
        != {"schema_version", "description", "preamble", "control"}
        or profile["schema_version"] != 1
    ):
        raise ValueError("Unsupported thermal-control profile schema")
    for key in ("preamble", "control"):
        if not isinstance(profile[key], list) or not profile[key]:
            raise ValueError("Missing thermal-control lines: " + key)
        if any(
            not isinstance(line, str)
            or not line.strip()
            or "\n" in line
            or "\r" in line
            for line in profile[key]
        ):
            raise ValueError(
                "Each profile entry must be one nonempty SPICE line"
            )
    if any(
        line.split()[0].lower() not in _INITIAL for line in profile["preamble"]
    ):
        raise ValueError(
            "Profile preamble supports initial conditions, options and"
            " temperature only"
        )
    allowed = {"set", "option", "save", "tran", "print", "write", "quit"}
    if any(
        line.split()[0].lower() not in allowed for line in profile["control"]
    ):
        raise ValueError("Unsupported thermal control command")
    analyses = [
        line
        for line in profile["control"]
        if line.split()[0].lower() == "tran"
    ]
    if len(analyses) != 1:
        raise ValueError("Profile must contain exactly one transient command")
    transient(analyses[0])
    if not any(
        line.split()[0].lower() == "save" for line in profile["control"]
    ):
        raise ValueError("Profile must explicitly save its thermal signals")
    if not all(
        any(
            line.startswith("print ") and line.endswith("> " + name)
            for line in profile["control"]
        )
        for name in ("plot_data_v.txt", "plot_data_i.txt")
    ):
        raise ValueError(
            "Profile must retain eSim voltage/current plotting outputs"
        )
    if "write simulation.raw all" not in profile["control"]:
        raise ValueError("Profile must retain the complete native raw trace")
    return profile


def validate_analysis(directory, profile):
    """Check that the Analysis tab agrees with the profile."""
    lines = (
        (Path(directory) / "analysis")
        .read_text(encoding="utf-8-sig")
        .splitlines()
    )
    lines = [
        line
        for line in lines
        if line.strip() and line.split()[0].lower() in _ANALYSES
    ]
    if len(lines) != 1 or lines[0].split()[0].lower() != ".tran":
        raise ValueError(
            "Analysis tab must select only the profile's transient analysis"
        )
    selected = transient(lines[0])
    wanted = transient(
        next(
            line
            for line in profile["control"]
            if line.split()[0].lower() == "tran"
        )
    )
    # The Analysis tab normally has no explicit maximum timestep. The profile
    # supplies it; an explicitly selected maximum must agree too.
    selected = selected + [0.0] if len(selected) == 2 else selected
    wanted = wanted + [0.0] if len(wanted) == 2 else wanted
    if any(
        not math.isclose(a, b, rel_tol=1e-12, abs_tol=1e-18)
        for a, b in zip(selected, wanted)
    ):
        raise ValueError(
            "Analysis tab differs from the thermal profile; align its"
            " step/stop/start before converting"
        )


def compose(generated, profile):
    """Return the netlist with the control section of the profile."""
    lines = generated.splitlines()
    begins = [
        i for i, line in enumerate(lines) if line.strip().lower() == ".control"
    ]
    ends = [
        i for i, line in enumerate(lines) if line.strip().lower() == ".endc"
    ]
    if len(begins) != 1 or len(ends) != 1 or ends[0] <= begins[0]:
        raise ValueError("Generated netlist has an invalid control block")
    after = ends[0] + 1
    if any(
        line.strip()
        and line.split()[0].lower() not in (".end",)
        and not line.lstrip().startswith("*")
        for line in lines[after:]
    ):
        raise ValueError(
            "Unexpected circuit statements after the control block"
        )
    kept = []
    for line in lines[: begins[0]]:
        tokens = line.split()
        if tokens and tokens[0].lower() in _ANALYSES | _INITIAL:
            continue
        if line.strip().lower() == "* control statements":
            continue
        kept.append(line)
    head = "\n".join(kept).rstrip()
    tail = (
        "\n".join(profile["preamble"])
        + "\n\n.control\n"
        + "\n".join(profile["control"])
        + "\n.endc\n.end\n"
    )
    return head + "\n" + tail


def write_netlist(destination, generated, profile):
    """Replace the accepted deck only after a complete profile conversion."""
    destination = Path(destination)
    updated = compose(generated, profile)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(
            mode="w",
            encoding="utf-8",
            newline="\n",
            dir=destination.parent,
            prefix=".thermal-convert-",
            delete=False,
        ) as stream:
            temporary = Path(stream.name)
            stream.write(updated)
        os.replace(temporary, destination)
    finally:
        if temporary is not None:
            temporary.unlink(missing_ok=True)
