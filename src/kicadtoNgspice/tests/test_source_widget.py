import os
import sys

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")

HERE = os.path.dirname(os.path.abspath(__file__))
PKG = os.path.dirname(HERE)
SRC = os.path.dirname(PKG)

for path in (SRC, PKG):
    if path not in sys.path:
        sys.path.insert(0, path)

from PyQt6 import QtWidgets
from kicadtoNgspice import Source, TrackWidget


_app = QtWidgets.QApplication.instance() or QtWidgets.QApplication(sys.argv)


def test_builtin_sine_widget_displays_all_six_parameters(monkeypatch, tmp_path):
    monkeypatch.setattr(
        Source,
        "previous_values_path",
        lambda _path: str(tmp_path / "missing_previous_values.xml"),
    )

    values = ["0", "1", "1k", "0", "2", "45"]
    labels = [
        "Offset",
        "Amplitude",
        "Frequency",
        "Delay",
        "Damping",
        "Phase",
    ]

    source_line = "v1 in 0 SIN ( 0 1 1k 0 2 45 ) AC 1"
    source_data = [0, source_line, "sine", "Sine source v1", *labels]

    track = TrackWidget.TrackWidget()
    source_widget = Source.Source(
        [source_data],
        [],
        str(tmp_path / "test_project.kicad_sch"),
        track=track,
    )

    try:
        actual_values = [
            source_widget.entry_var[index].text()
            for index in range(1, 7)
        ]

        assert actual_values == values
        assert source_widget.start == 1
        assert source_widget.end == 6
    finally:
        source_widget.close()
