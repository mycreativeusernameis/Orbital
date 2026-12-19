"""Top application bar: identity, document title, simulation status and primary actions."""

from __future__ import annotations

import math

from PySide6.QtCore import QElapsedTimer, QRectF, QSize, Qt, QTimer, Signal
from PySide6.QtGui import QAction, QColor, QFont, QFontMetricsF, QPainter
from PySide6.QtWidgets import QFrame, QHBoxLayout, QLabel, QPushButton, QSizePolicy, QToolButton, QWidget

from orbital import APP_NAME
from orbital.gui.theme import icons
from orbital.gui.theme.fonts import ui_font
from orbital.gui.theme.tokens import COLORS, METRICS
from orbital.gui.widgets.logo import LogoMark


class StatusPill(QWidget):
    """Small rounded status indicator with a (pulsing when busy) dot."""

    _COLORS = {
        "live": COLORS.emerald,
        "busy": COLORS.blue_soft,
        "paused": COLORS.amber,
        "pending": COLORS.amber,
        "error": COLORS.red,
        "idle": COLORS.text_muted,
    }

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self._state = "idle"
        self._text = "Ready"
        self._font = ui_font(11, QFont.Weight.Medium)
        self._clock = QElapsedTimer()
        self._clock.start()
        self._pulse = QTimer(self)
        self._pulse.setInterval(40)
        self._pulse.timeout.connect(self.update)
        self.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Fixed)

    def set_status(self, state: str, text: str) -> None:
        if (state, text) == (self._state, self._text):
            return
        self._state, self._text = state, text
        if state == "busy":
            self._pulse.start()
        else:
            self._pulse.stop()
        self.updateGeometry()
        self.update()

    def sizeHint(self) -> QSize:  # noqa: N802
        width = QFontMetricsF(self._font).horizontalAdvance(self._text)
        return QSize(int(width) + 34, 24)

    def paintEvent(self, event) -> None:  # noqa: N802
        painter = QPainter(self)
        painter.setRenderHint(QPainter.RenderHint.Antialiasing)
        color = self._COLORS.get(self._state, COLORS.text_muted)
        rect = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        painter.setPen(Qt.PenStyle.NoPen)
        background = QColor(color)
        background.setAlphaF(0.10)
        painter.setBrush(background)
        painter.drawRoundedRect(rect, rect.height() / 2, rect.height() / 2)
        center_y = rect.center().y()
        dot = QColor(color)
        if self._state == "busy":
            phase = (self._clock.elapsed() % 900) / 900.0
            halo = QColor(color)
            halo.setAlphaF(0.35 * (1 - phase))
            painter.setBrush(halo)
            painter.drawEllipse(QRectF(13 - 3 - 5 * phase, center_y - 3 - 5 * phase, 6 + 10 * phase, 6 + 10 * phase))
            dot.setAlphaF(0.65 + 0.35 * math.cos(phase * math.tau))
        painter.setBrush(dot)
        painter.drawEllipse(QRectF(10, center_y - 3, 6, 6))
        painter.setFont(self._font)
        painter.setPen(QColor(color).lighter(115))
        painter.drawText(QRectF(22, 0, rect.width() - 28, rect.height()), Qt.AlignmentFlag.AlignVCenter, self._text)


class AppBar(QFrame):
    title_clicked = Signal()
    run_toggled = Signal(bool)
    """``True`` → live recalculation, ``False`` → paused."""

    def __init__(self, parent: QWidget | None = None) -> None:
        super().__init__(parent)
        self.setObjectName("appBar")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setFixedHeight(METRICS.app_bar_height + 2)
        self.setStyleSheet(
            f"#appBar {{ background: {COLORS.surface_1}; border-bottom: 1px solid {COLORS.border}; }}"
        )
        self._layout = QHBoxLayout(self)
        self._layout.setContentsMargins(14, 0, 12, 0)
        self._layout.setSpacing(6)

        self._layout.addWidget(LogoMark(26, self))
        wordmark = QLabel(APP_NAME)
        font = ui_font(14, QFont.Weight.Bold)
        font.setLetterSpacing(QFont.SpacingType.AbsoluteSpacing, 2.6)
        wordmark.setFont(font)
        wordmark.setStyleSheet(f"color: {COLORS.text}; padding-left: 4px;")
        self._layout.addWidget(wordmark)
        self._layout.addSpacing(10)
        self._layout.addWidget(self._divider())
        self._layout.addSpacing(4)

        self._title = QToolButton(self)
        self._title.setProperty("role", "text")
        self._title.setFont(ui_font(13, QFont.Weight.Medium))
        self._title.setStyleSheet(f"QToolButton {{ color: {COLORS.text}; }}")
        self._title.setToolTip("Receiver properties")
        self._title.setCursor(Qt.CursorShape.PointingHandCursor)
        self._title.clicked.connect(self.title_clicked)
        self._layout.addWidget(self._title)
        self.status = StatusPill(self)
        self._layout.addWidget(self.status)
        self._layout.addStretch(1)

        self._run = QPushButton(self)
        self._run.setCursor(Qt.CursorShape.PointingHandCursor)
        self._run.setIconSize(QSize(14, 14))
        self._run.setFixedHeight(32)
        self._run.clicked.connect(lambda: self.run_toggled.emit(not self._live))
        self._live = True
        self._title_text = ""
        self._dirty = False

    @staticmethod
    def _divider() -> QFrame:
        divider = QFrame()
        divider.setProperty("role", "vdivider")
        divider.setFixedHeight(22)
        return divider

    def _tool(self, action: QAction) -> QToolButton:
        button = QToolButton(self)
        button.setDefaultAction(action)
        button.setIconSize(QSize(18, 18))
        button.setCursor(Qt.CursorShape.PointingHandCursor)
        button.setAutoRaise(True)
        return button

    def add_actions(self, groups: list[list[QAction | QWidget]]) -> None:
        """Add right-aligned groups of actions/widgets separated by dividers."""
        for index, group in enumerate(groups):
            if index:
                self._layout.addSpacing(4)
                self._layout.addWidget(self._divider())
                self._layout.addSpacing(4)
            for entry in group:
                self._layout.addWidget(self._tool(entry) if isinstance(entry, QAction) else entry)

    def add_run_button(self) -> None:
        self._layout.addSpacing(6)
        self._layout.addWidget(self._run)
        self._layout.addSpacing(6)
        self.set_live(True)

    def set_live(self, live: bool) -> None:
        self._live = live
        if live:
            self._run.setText(" Pause")
            self._run.setIcon(icons.icon("pause", COLORS.text, 14))
            self._run.setProperty("variant", "")
            self._run.setToolTip("Pause live recalculation  (F6)")
        else:
            self._run.setText(" Run")
            self._run.setIcon(icons.icon("play", "#FFFFFF", 14))
            self._run.setProperty("variant", "primary")
            self._run.setToolTip("Resume live recalculation  (F6)")
        self._run.style().unpolish(self._run)
        self._run.style().polish(self._run)

    def set_title(self, title: str, dirty: bool) -> None:
        self._title_text, self._dirty = title, dirty
        dot = "  ●" if dirty else ""
        self._title.setText(f"{title}{dot}")
        self._title.setToolTip("Unsaved changes — receiver properties" if dirty else "Receiver properties")
