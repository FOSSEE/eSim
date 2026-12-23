"""Create the eSim project from this folder and the manufacturer's model."""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
from xml.etree import ElementTree as ET
from zipfile import ZipFile, is_zipfile

from ina240_lr1 import derive


def read_model(config, model_path):
    """Return the corrected model from the downloaded .zip or .lib file."""
    data = model_path.read_bytes()
    if is_zipfile(model_path):
        with ZipFile(model_path) as archive:
            member = config["vendor_archive_member"]
            if member not in archive.namelist():
                raise ValueError(f"{model_path.name} has no {member}")
            data = archive.read(member)
    data = derive(data)
    if hashlib.sha256(data).hexdigest() != config["sha256"]:
        raise ValueError(
            f"{model_path.name} is not the supported version of the"
            f" {config['description']} model"
        )
    return data


def prepare(template, model_path, destination):
    """Copy the template, add the model and write the converter settings."""
    config = json.loads(
        (template / "model_dependency.json").read_text(encoding="utf-8")
    )
    if destination.name != config["project"]:
        raise ValueError(
            f"The destination folder must be named {config['project']}"
        )
    if destination.exists():
        raise ValueError(f"The destination already exists: {destination}")
    if template in destination.parents:
        raise ValueError("Choose a destination outside this folder")
    model = read_model(config, model_path)
    library = Path("SubcircuitLibrary")
    required = Path(config["required_file"])
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(
        prefix=".esim-", dir=destination.parent
    ) as temporary:
        stage = Path(temporary) / destination.name
        shutil.copytree(
            template, stage, ignore=shutil.ignore_patterns("__pycache__")
        )
        for relative in (
            required,
            library / config["model_folder"] / required,
        ):
            path = stage / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(model)
        preset = stage / (config["project"] + "_Previous_Values.xml")
        tree = ET.parse(preset)
        for reference, name in config["references"].items():
            shutil.copy2(
                stage / library / name / (name + ".sub"),
                stage / (name + ".sub"),
            )
            entry = tree.getroot().find(f"./subcircuit/{reference}")
            entry[0].text = str(destination / library / name)
        tree.write(preset, encoding="utf-8", xml_declaration=True)
        stage.rename(destination)


def main():
    """Read the command line and create the project."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--model",
        type=Path,
        required=True,
        help="downloaded .zip or .lib file",
    )
    parser.add_argument(
        "--destination", type=Path, required=True, help="new project folder"
    )
    args = parser.parse_args()
    destination = args.destination.resolve()
    try:
        prepare(
            Path(__file__).resolve().parent, args.model.resolve(), destination
        )
    except (OSError, ValueError) as error:
        parser.exit(1, f"Error: {error}\n")
    print(f"Ready to open in eSim: {destination}")


if __name__ == "__main__":
    main()
