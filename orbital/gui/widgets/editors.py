"""Value editors used by the inspector: typed quantities, range sliders and rows."""

from __future__ import annotations

import math
from collections.abc import Callable

from PySide6.QtCore import Qt, Signal
from PySide6.QtGui import QFocusEvent, QKeyEvent, QWheelEvent
from PySide6.QtWidgets import QGridLayout, QLabel, QLineEdit, QSizePolicy, QSlider, QWidget

from orbital.components.params import ParameterError
from orbital.gui.theme.fonts import mono_font, ui_font
from orbital.gui.theme.tokens import COLORS

Parser = Callable[[str], float]
Formatter = Callable[[float], str]

SLIDER_STEPS = 1000


class QuantityEdit(QLineEdit):
    """Line edit for a physical quantity: typed input with units, arrow-key stepping.

    Emits :attr:`committed` with the parsed SI value on Enter / focus-out / arrow
    stepping, or :attr:`rejected` with a message when the text cannot be accepted.
    """

    committed = Signal(float)
    rejected = Signal(str)

    def __init__(self, parser: Parser, formatter: Formatter, stepper: Callable[[float, int], float] | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._parser = parser
        self._formatter = formatter
        self._stepper = stepper
        self._value: float | None = None
        self.setFont(mono_font(12))
        self.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
        self.setMinimumWidth(96)
        self.editingFinished.connect(self._commit_text)

    @property
    def value(self) -> float | None:
        return self._value

    def set_value(self, value: float, *, force: bool = False) -> None:
        """Show ``value`` unless the user is in the middle of typing."""
        self._value = value
        if force or not (self.hasFocus() and self.isModified()):
            self.setText(self._formatter(value))
            self.setModified(False)
            self.set_invalid(False)

    def set_invalid(self, invalid: bool) -> None:
        if bool(self.property("invalid")) != invalid:
            self.setProperty("invalid", invalid)
            self.style().unpolish(self)
            self.style().polish(self)

    def _commit_text(self) -> None:
        if not self.isModified():
            return
        try:
            value = self._parser(self.text())
        except ParameterError as error:
            self.set_invalid(True)
            self.rejected.emit(str(error))
            return
        self.setModified(False)
        self.set_invalid(False)
        if self._value is None or not math.isclose(value, self._value, rel_tol=1e-12, abs_tol=1e-15):
            self.committed.emit(value)
        else:
            self.setText(self._formatter(value))

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        if key in (Qt.Key.Key_Up, Qt.Key.Key_Down) and self._stepper is not None and self._value is not None:
            multiplier = 10 if event.modifiers() & Qt.KeyboardModifier.ShiftModifier else 1
            direction = multiplier if key == Qt.Key.Key_Up else -multiplier
            try:
                value = self._stepper(self._value, direction)
            except ParameterError as error:
                self.rejected.emit(str(error))
                return
            self.setModified(False)
            self.committed.emit(value)
            event.accept()
            return
        if key == Qt.Key.Key_Escape and self._value is not None:
            self.set_value(self._value, force=True)
            self.rejected.emit("")
            event.accept()
            return
        super().keyPressEvent(event)

    def focusOutEvent(self, event: QFocusEvent) -> None:  # noqa: N802
        super().focusOutEvent(event)
        if self._value is not None and not self.isModified():
            self.setText(self._formatter(self._value))

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.ignore()


class RangeSlider(QSlider):
    """Horizontal slider over a parameter range (linear or logarithmic)."""

    dragged = Signal(float)

    def __init__(self, minimum: float, maximum: float, *, log_scale: bool = False,
                 parent: QWidget | None = None) -> None:
        super().__init__(Qt.Orientation.Horizontal, parent)
        self._minimum = minimum
        self._maximum = maximum
        self._log = log_scale and minimum > 0
        self.setRange(0, SLIDER_STEPS)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFixedHeight(16)
        self.valueChanged.connect(self._on_value_changed)
        self._updating = False

    def _to_position(self, value: float) -> int:
        if self._log:
            low, high = math.log10(self._minimum), math.log10(self._maximum)
            fraction = (math.log10(max(value, self._minimum)) - low) / (high - low)
        else:
            fraction = (value - self._minimum) / (self._maximum - self._minimum)
        return round(min(max(fraction, 0.0), 1.0) * SLIDER_STEPS)

    def _to_value(self, position: int) -> float:
        fraction = position / SLIDER_STEPS
        if self._log:
            low, high = math.log10(self._minimum), math.log10(self._maximum)
            return 10 ** (low + fraction * (high - low))
        return self._minimum + fraction * (self._maximum - self._minimum)

    def set_value(self, value: float) -> None:
        if self.isSliderDown():
            return
        self._updating = True
        self.setValue(self._to_position(value))
        self._updating = False

    def _on_value_changed(self, position: int) -> None:
        if not self._updating:
            self.dragged.emit(self._to_value(position))

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        event.ignore()


class EditorRow(QWidget):
    """Label + editor (+ optional slider) + inline error message."""

    def __init__(self, label: str, editor: QWidget, *, description: str = "", slider: QSlider | None = None,
                 parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.editor = editor
        self.slider = slider
        layout = QGridLayout(self)
        layout.setContentsMargins(0, 2, 0, 2)
        layout.setHorizontalSpacing(10)
        layout.setVerticalSpacing(2)
        self.label = QLabel(label)
        self.label.setFont(ui_font(12))
        self.label.setStyleSheet(f"color: {COLORS.text_secondary};")
        self.label.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Preferred)
        if description:
            self.label.setToolTip(description)
            editor.setToolTip(description)
        layout.addWidget(self.label, 0, 0)
        editor.setFixedWidth(132)
        layout.addWidget(editor, 0, 1, Qt.AlignmentFlag.AlignRight)
        if slider is not None:
            layout.addWidget(slider, 1, 0, 1, 2)
        self._error = QLabel()
        self._error.setWordWrap(True)
        self._error.setFont(ui_font(11))
        self._error.setStyleSheet(f"color: {COLORS.red};")
        self._error.hide()
        layout.addWidget(self._error, 2, 0, 1, 2)
        layout.setColumnStretch(0, 1)

    def show_error(self, message: str) -> None:
        self._error.setText(message)
        self._error.setVisible(bool(message))
        if isinstance(self.editor, QuantityEdit):
            self.editor.set_invalid(bool(message))

    def clear_error(self) -> None:
        self.show_error("")
