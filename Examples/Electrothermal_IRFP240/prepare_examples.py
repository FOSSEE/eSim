"""Create the cold and hot IRFP240 projects in a new folder."""

from argparse import ArgumentParser
import json
from pathlib import Path
import shutil
import tempfile
from xml.etree import ElementTree as ET

# Start, step and stop times with their units, as in eSim's Analysis tab.
TIMING = {
    "cold": ("0", "100", "4", "sec", "ns", "ms"),
    "hot": ("0", "50", "60", "sec", "ns", "ms"),
}


def write_settings(project, destination, name):
    """Write the converter settings of one project."""
    root = ET.Element("KicadtoNgspice")
    for tag in ("source", "model", "devicemodel"):
        ET.SubElement(root, tag)
    subcircuits = ET.SubElement(root, "subcircuit")
    connectivity = json.loads(
        (project / "expected_connectivity.json").read_text(encoding="utf-8")
    )
    for reference, parts in connectivity.items():
        if not reference.startswith("x"):
            continue
        model = parts[-1]
        library = Path("subcircuit_libraries") / model
        if not (project / library / (model + ".sub")).is_file():
            raise FileNotFoundError(f"{model}.sub is missing")
        entry = ET.SubElement(subcircuits, reference)
        ET.SubElement(entry, "field").text = str(destination / library)
    # eSim reads the analysis groups by position: ac, dc, then tran.
    analysis = ET.SubElement(root, "analysis")
    for group, count in (("ac", 8), ("dc", 15)):
        element = ET.SubElement(analysis, group)
        for index in range(1, count + 1):
            ET.SubElement(element, f"field{index}")
    transient = ET.SubElement(analysis, "tran")
    for index, value in enumerate(TIMING[name], start=1):
        ET.SubElement(transient, f"field{index}").text = value
    ET.ElementTree(root).write(
        project / (name + "_Previous_Values.xml"),
        encoding="utf-8",
        xml_declaration=True,
    )


def prepare(source, destination):
    """Copy both projects and write their converter settings."""
    if destination.exists():
        raise ValueError(f"The destination already exists: {destination}")
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".irfp240-", dir=destination.parent
    ) as temporary:
        stage = Path(temporary) / destination.name
        for name in TIMING:
            shutil.copytree(source / name, stage / name)
            write_settings(stage / name, destination / name, name)
        stage.rename(destination)


def main():
    """Read the command line and create the projects."""
    parser = ArgumentParser(description=__doc__)
    parser.add_argument("destination", type=Path, help="new output folder")
    destination = parser.parse_args().destination.resolve()
    try:
        prepare(Path(__file__).resolve().parent, destination)
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")
    for name in TIMING:
        print(f"Ready to open in eSim: {destination / name}")


if __name__ == "__main__":
    main()
