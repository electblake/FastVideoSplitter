from dataclasses import fields

import qt_themes
from platformdirs import user_config_path
from PySide6.QtCore import QSettings
from PySide6.QtWidgets import (
    QComboBox,
    QDialog,
    QDialogButtonBox,
    QDoubleSpinBox,
    QFormLayout,
    QSpinBox,
)

from .analysis import Settings


def profile():
    return QSettings(
        str(user_config_path("FastVideoSplitter", appauthor=False) / "settings.ini"),
        QSettings.IniFormat,
    )


def detection(settings):
    return Settings(
        **{
            f.name: settings.value("analysis/" + f.name, f.default, type=f.type)
            for f in fields(Settings)
        }
    )


class Preferences(QDialog):
    def __init__(self, window):
        super().__init__(window)
        self.setWindowTitle("Detection settings")
        layout = QFormLayout(self)
        self.controls = {}
        options = [
            ("Maximum samples / second", 12, 60),
            ("Grid side (tiles)", 8, 32),
            ("Colour change threshold", 1, 64),
            ("Minimum still (s)", 0.1, 5.0),
            ("Maximum overlay area (%)", 1, 75),
            ("Shortest loop (s)", 0.2, 2.0),
            ("Longest loop (s)", 0.2, 10.0),
            ("Minimum cycles", 2, 10),
            ("Minimum match (%)", 50, 100),
        ]
        for f, (label, lo, hi) in zip(fields(Settings), options, strict=True):
            control = QSpinBox() if f.type is int else QDoubleSpinBox()
            control.setRange(lo, hi)
            if f.type is float:
                control.setSingleStep(0.05)
            control.setValue(getattr(detection(window.settings), f.name))
            layout.addRow(label, control)
            self.controls[f.name] = control
        self.controls["min_period"].valueChanged.connect(
            self.controls["max_period"].setMinimum
        )
        self.controls["max_period"].setMinimum(self.controls["min_period"].value())
        self.theme = QComboBox()
        self.theme.addItems(sorted(qt_themes.get_themes()))
        self.theme.setCurrentText(window.settings.value("theme", "github_dark"))
        layout.addRow("Theme (on restart)", self.theme)
        buttons = QDialogButtonBox(QDialogButtonBox.Ok | QDialogButtonBox.Cancel)
        buttons.accepted.connect(self.accept)
        buttons.rejected.connect(self.reject)
        layout.addRow(buttons)

    def accept(self):
        for key, control in self.controls.items():
            self.parent().settings.setValue("analysis/" + key, control.value())
        self.parent().settings.setValue("theme", self.theme.currentText())
        super().accept()
