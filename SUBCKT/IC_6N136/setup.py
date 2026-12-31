"""Point the converter settings of this project to its local model folder."""

from pathlib import Path
import xml.etree.ElementTree as ET


def main():
    """Update the model paths in the _Previous_Values.xml file."""
    root = Path(__file__).resolve().parent
    preset = root / (root.name + '_Previous_Values.xml')
    if not preset.is_file():
        raise SystemExit(
            'Error: ' + preset.name + ' is missing. Keep the original name '
            'of the project folder.'
        )
    tree = ET.parse(preset)
    for element in tree.findall('./subcircuit/*/field'):
        # The stored path may come from Windows or from Linux.
        name = element.text.replace('\\', '/').rsplit('/', 1)[-1]
        folder = root / 'SubcircuitLibrary' / name
        library = folder / (name + '.sub')
        local = root / (name + '.sub')
        if not library.is_file() or not local.is_file():
            raise SystemExit('Error: ' + name + '.sub is missing.')
        if library.read_bytes() != local.read_bytes():
            raise SystemExit(
                'Error: the two copies of ' + name + '.sub are different.'
            )
        element.text = str(folder)
    tree.write(preset, encoding='utf-8', xml_declaration=True)
    print('Ready to open in eSim: ' + str(root))


if __name__ == '__main__':
    main()
