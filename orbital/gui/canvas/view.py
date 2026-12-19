"""The topology canvas view: dot grid, smooth zoom/pan, keyboard control and overlays."""

from __future__ import annotations

import math

from PySide6.QtCore import QEasingCurve, QPoint, QPointF, QRectF, Qt, QVariantAnimation, Signal
from PySide6.QtGui import QColor, QKeyEvent, QMouseEvent, QPainter, QPen, QPolygonF, QTransform, QWheelEvent
from PySide6.QtWidgets import QFrame, QGraphicsView, QWidget

from orbital.core.issues import Severity
from orbital.gui.canvas.overlays import ChainHeader, EmptyState, Legend, Toast, ZoomBar
from orbital.gui.canvas.scene import TopologyScene
from orbital.gui.canvas.style import GRID_MAJOR_EVERY
from orbital.gui.theme.tokens import COLORS

MIN_ZOOM = 0.2
MAX_ZOOM = 2.5
ZOOM_STEP = 1.2
OVERLAY_MARGIN = 14
GRID_MINOR_COLOR = "#1D2735"
GRID_MAJOR_COLOR = "#2B374A"


class TopologyView(QGraphicsView):
    zoom_changed = Signal(float)
    load_example_requested = Signal()
    options_changed = Signal()
    """Grid or snap toggled from the canvas toolbar."""

    def __init__(self, scene: TopologyScene, parent: QWidget | None = None) -> None:
        super().__init__(scene, parent)
        self._scene = scene
        self.setRenderHints(
            QPainter.RenderHint.Antialiasing
            | QPainter.RenderHint.TextAntialiasing
            | QPainter.RenderHint.SmoothPixmapTransform
        )
        self.setCacheMode(QGraphicsView.CacheModeFlag.CacheBackground)
        self.setViewportUpdateMode(QGraphicsView.ViewportUpdateMode.MinimalViewportUpdate)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setDragMode(QGraphicsView.DragMode.RubberBandDrag)
        self.setRubberBandSelectionMode(Qt.ItemSelectionMode.IntersectsItemShape)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.setFrameShape(QFrame.Shape.NoFrame)
        self.setFocusPolicy(Qt.FocusPolicy.StrongFocus)
        self.setAcceptDrops(True)
        self.setMouseTracking(True)

        self._pan_origin: QPoint | None = None
        self._space_held = False
        self._fitted_once = False
        self._sticky_fit = True
        """Re-fit on resize until the user zooms or pans."""
        self._view_animation = QVariantAnimation(self)
        self._view_animation.setDuration(320)
        self._view_animation.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._view_animation.setStartValue(0.0)
        self._view_animation.setEndValue(1.0)
        self._view_animation.valueChanged.connect(self._step_view_animation)
        self._animation_from = (1.0, QPointF())
        self._animation_to = (1.0, QPointF())

        self.header = ChainHeader(self)
        self.legend = Legend(self)
        self.zoom_bar = ZoomBar(self)
        self.toast = Toast(self)
        self.empty_state = EmptyState(self)

        self.zoom_bar.zoom_in.connect(lambda: self.zoom_by(ZOOM_STEP, animate=True))
        self.zoom_bar.zoom_out.connect(lambda: self.zoom_by(1 / ZOOM_STEP, animate=True))
        self.zoom_bar.zoom_reset.connect(lambda: self.set_zoom(1.0, animate=True))
        self.zoom_bar.fit.connect(lambda: self.fit_content(animate=True))
        self.zoom_bar.arrange.connect(scene.arrange)
        self.zoom_bar.grid_toggled.connect(self._toggle_grid)
        self.zoom_bar.snap_toggled.connect(self._toggle_snap)
        self.zoom_bar.set_toggles(scene.options.show_grid, scene.options.snap_to_grid)
        self.zoom_changed.connect(self.zoom_bar.set_zoom)
        self.empty_state.load_example.connect(self.load_example_requested)
        self.empty_state.add_antenna.connect(lambda: scene.add_component("antenna.rx"))

        scene.notice.connect(self.toast.show_message)
        scene.analysis_changed.connect(self.header.set_analysis)
        scene.fit_requested.connect(lambda: self.fit_content(animate=True))
        scene.rebuilt.connect(self._on_rebuilt)
        scene.document.node_added.connect(self._update_empty_state)
        scene.document.node_removed.connect(self._update_empty_state)
        self._update_empty_state()

    # ================================================================ zooming

    @property
    def zoom(self) -> float:
        return self.transform().m11()

    def _apply_zoom(self, factor: float) -> None:
        self._sticky_fit = False
        target = min(max(self.zoom * factor, MIN_ZOOM), MAX_ZOOM)
        factor = target / self.zoom
        if abs(factor - 1.0) > 1e-6:
            self.scale(factor, factor)
            self.zoom_changed.emit(self.zoom)

    def zoom_by(self, factor: float, *, animate: bool = False) -> None:
        self._sticky_fit = False
        if animate:
            target = min(max(self.zoom * factor, MIN_ZOOM), MAX_ZOOM)
            self._animate_to(target, self._visible_center())
            return
        anchor = self.transformationAnchor()
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self._apply_zoom(factor)
        self.setTransformationAnchor(anchor)

    def set_zoom(self, zoom: float, *, animate: bool = False) -> None:
        self._sticky_fit = False
        if animate:
            self._animate_to(min(max(zoom, MIN_ZOOM), MAX_ZOOM), self._visible_center())
        else:
            self.zoom_by(zoom / self.zoom)

    def _visible_center(self) -> QPointF:
        return self.mapToScene(self.viewport().rect().center())

    def fit_content(self, *, animate: bool = True) -> None:
        self._sticky_fit = True
        rect = self._scene.content_rect()
        viewport = self.viewport().rect()
        if rect.isNull() or viewport.width() < 50 or viewport.height() < 50:
            self._animate_to(1.0, QPointF(0, 0)) if animate else self._set_view(1.0, QPointF(0, 0))
            return
        top = self.header.height() + OVERLAY_MARGIN + 18
        bottom = self.zoom_bar.height() + OVERLAY_MARGIN + 18
        side = 36
        available_w = max(viewport.width() - 2 * side, 50)
        available_h = max(viewport.height() - top - bottom, 50)
        zoom = min(available_w / rect.width(), available_h / rect.height(), 1.0)
        zoom = min(max(zoom, MIN_ZOOM), MAX_ZOOM)
        safe_center_y = top + available_h / 2.0
        offset_y = (safe_center_y - viewport.height() / 2.0) / zoom
        center = QPointF(rect.center().x(), rect.center().y() - offset_y)
        if animate:
            self._animate_to(zoom, center)
        else:
            self._set_view(zoom, center)

    def _set_view(self, zoom: float, center: QPointF) -> None:
        self.setTransform(QTransform.fromScale(zoom, zoom))
        self.centerOn(center)
        self.zoom_changed.emit(zoom)

    def _animate_to(self, zoom: float, center: QPointF) -> None:
        self._view_animation.stop()
        self._animation_from = (self.zoom, self._visible_center())
        self._animation_to = (zoom, center)
        self._view_animation.start()

    def _step_view_animation(self, value: object) -> None:
        t = float(value)  # type: ignore[arg-type]
        (z0, c0), (z1, c1) = self._animation_from, self._animation_to
        zoom = z0 * math.pow(z1 / z0, t) if z0 > 0 and z1 > 0 else z1
        center = c0 + (c1 - c0) * t
        self._set_view(zoom, center)

    def _on_rebuilt(self) -> None:
        self._update_empty_state()
        self.header.set_analysis(None)
        self.fit_content(animate=self._fitted_once)
        self._fitted_once = True

    # ============================================================== background

    def drawBackground(self, painter: QPainter, rect: QRectF) -> None:  # noqa: N802
        painter.fillRect(rect, QColor(COLORS.canvas))
        options = self._scene.options
        if not options.show_grid:
            return
        zoom = self.zoom
        grid = float(options.grid_size)
        major = grid * GRID_MAJOR_EVERY
        painter.save()
        painter.setRenderHint(QPainter.RenderHint.Antialiasing, False)
        if grid * zoom >= 9.0:
            self._draw_dots(painter, rect, grid, GRID_MINOR_COLOR, 1.0, skip_every=GRID_MAJOR_EVERY)
        if major * zoom >= 14.0:
            self._draw_dots(painter, rect, major, GRID_MAJOR_COLOR, 2.0)
        painter.restore()

    @staticmethod
    def _draw_dots(painter: QPainter, rect: QRectF, step: float, color: str, size: float,
                   skip_every: int = 0) -> None:
        pen = QPen(QColor(color), size)
        pen.setCosmetic(True)
        pen.setCapStyle(Qt.PenCapStyle.SquareCap)
        painter.setPen(pen)
        first_x = math.floor(rect.left() / step)
        first_y = math.floor(rect.top() / step)
        last_x = math.ceil(rect.right() / step)
        last_y = math.ceil(rect.bottom() / step)
        points = QPolygonF()
        for ix in range(first_x, last_x + 1):
            if skip_every and ix % skip_every == 0:
                continue
            x = ix * step
            for iy in range(first_y, last_y + 1):
                if skip_every and iy % skip_every == 0:
                    continue
                points.append(QPointF(x, iy * step))
        painter.drawPoints(points)

    def refresh_background(self) -> None:
        self.resetCachedContent()
        self.viewport().update()

    def _toggle_grid(self, visible: bool) -> None:
        self._scene.options.show_grid = visible
        self.refresh_background()
        self.options_changed.emit()

    def _toggle_snap(self, snap: bool) -> None:
        self._scene.options.snap_to_grid = snap
        self.options_changed.emit()

    def sync_toggles(self) -> None:
        self.zoom_bar.set_toggles(self._scene.options.show_grid, self._scene.options.snap_to_grid)
        self.refresh_background()

    # ================================================================ overlays

    def resizeEvent(self, event) -> None:  # noqa: N802
        super().resizeEvent(event)
        self._layout_overlays()
        if self._sticky_fit and self._view_animation.state() != QVariantAnimation.State.Running:
            self.fit_content(animate=False)

    def _layout_overlays(self) -> None:
        width, height = self.viewport().width(), self.viewport().height()
        self.header.adjustSize()
        self.header.move(OVERLAY_MARGIN, OVERLAY_MARGIN)
        self.zoom_bar.adjustSize()
        self.zoom_bar.move(width - self.zoom_bar.width() - OVERLAY_MARGIN,
                           height - self.zoom_bar.height() - OVERLAY_MARGIN)
        self.legend.adjustSize()
        legend_fits = self.legend.width() + self.zoom_bar.width() + 3 * OVERLAY_MARGIN < width
        self.legend.setVisible(legend_fits)
        self.legend.move(OVERLAY_MARGIN, height - self.legend.height() - OVERLAY_MARGIN
                         - (self.zoom_bar.height() - self.legend.height()) // 2)
        self.empty_state.adjustSize()
        self.empty_state.move((width - self.empty_state.width()) // 2, (height - self.empty_state.height()) // 2)
        if self.toast.isVisible():
            self.toast.move((width - self.toast.width()) // 2, height - self.toast.height() - 64)

    def _update_empty_state(self, *_args: object) -> None:
        empty = not self._scene.node_items()
        self.empty_state.setVisible(empty)
        self.header.setVisible(not empty)
        self._layout_overlays()

    def show_notice(self, message: str, severity: Severity = Severity.INFO) -> None:
        self.toast.show_message(message, int(severity))

    # =================================================================== input

    def wheelEvent(self, event: QWheelEvent) -> None:  # noqa: N802
        modifiers = event.modifiers()
        pixel = event.pixelDelta()
        if not pixel.isNull() and not modifiers & Qt.KeyboardModifier.ControlModifier:
            self._pan_by(QPoint(pixel.x(), pixel.y()))
            event.accept()
            return
        delta = event.angleDelta()
        if modifiers & Qt.KeyboardModifier.ShiftModifier:
            self._pan_by(QPoint(delta.y() or delta.x(), 0))
            event.accept()
            return
        if delta.y():
            self._view_animation.stop()
            self._apply_zoom(math.pow(1.0015, delta.y()))
        event.accept()

    def _pan_by(self, delta: QPoint) -> None:
        self._sticky_fit = False
        self.horizontalScrollBar().setValue(self.horizontalScrollBar().value() - delta.x())
        self.verticalScrollBar().setValue(self.verticalScrollBar().value() - delta.y())

    def mousePressEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if event.button() == Qt.MouseButton.MiddleButton or (
            event.button() == Qt.MouseButton.LeftButton and self._space_held
        ):
            self._view_animation.stop()
            self._pan_origin = event.position().toPoint()
            self.viewport().setCursor(Qt.CursorShape.ClosedHandCursor)
            event.accept()
            return
        super().mousePressEvent(event)

    def mouseMoveEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._pan_origin is not None:
            position = event.position().toPoint()
            self._pan_by(position - self._pan_origin)
            self._pan_origin = position
            event.accept()
            return
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event: QMouseEvent) -> None:  # noqa: N802
        if self._pan_origin is not None and event.button() in (Qt.MouseButton.MiddleButton, Qt.MouseButton.LeftButton):
            self._pan_origin = None
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor if self._space_held else Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def keyPressEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        key = event.key()
        modifiers = event.modifiers()
        ctrl = bool(modifiers & Qt.KeyboardModifier.ControlModifier)
        scene = self._scene
        if key == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = True
            self.viewport().setCursor(Qt.CursorShape.OpenHandCursor)
        elif key in (Qt.Key.Key_Delete, Qt.Key.Key_Backspace):
            scene.delete_selection()
        elif key == Qt.Key.Key_Escape:
            if not scene.cancel_interaction():
                scene.clearSelection()
        elif ctrl and key == Qt.Key.Key_D:
            scene.duplicate_selection()
        elif ctrl and key == Qt.Key.Key_A:
            scene.select_all()
        elif ctrl and key == Qt.Key.Key_0:
            self.set_zoom(1.0, animate=True)
        elif key == Qt.Key.Key_F and not ctrl:
            self.fit_content(animate=True)
        elif key in (Qt.Key.Key_Plus, Qt.Key.Key_Equal):
            self.zoom_by(ZOOM_STEP, animate=True)
        elif key == Qt.Key.Key_Minus:
            self.zoom_by(1 / ZOOM_STEP, animate=True)
        elif key in (Qt.Key.Key_Left, Qt.Key.Key_Right, Qt.Key.Key_Up, Qt.Key.Key_Down) and scene.selected_node_ids():
            step = scene.options.grid_size * (5 if modifiers & Qt.KeyboardModifier.ShiftModifier else 1)
            dx = {Qt.Key.Key_Left: -step, Qt.Key.Key_Right: step}.get(key, 0)
            dy = {Qt.Key.Key_Up: -step, Qt.Key.Key_Down: step}.get(key, 0)
            scene.nudge(dx, dy)
        elif key == Qt.Key.Key_F2 and len(scene.selected_node_ids()) == 1:
            scene.rename(scene.selected_node_ids()[0])
        else:
            super().keyPressEvent(event)
            return
        event.accept()

    def keyReleaseEvent(self, event: QKeyEvent) -> None:  # noqa: N802
        if event.key() == Qt.Key.Key_Space and not event.isAutoRepeat():
            self._space_held = False
            if self._pan_origin is None:
                self.viewport().setCursor(Qt.CursorShape.ArrowCursor)
            event.accept()
            return
        super().keyReleaseEvent(event)

    def showEvent(self, event) -> None:  # noqa: N802
        super().showEvent(event)
        self._scene.set_flow_paused(False)

    def hideEvent(self, event) -> None:  # noqa: N802
        super().hideEvent(event)
        self._scene.set_flow_paused(True)
