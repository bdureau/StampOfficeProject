"""
SPZoomView - Preview with zoom
------------------------------
Picture preview of StampPhoto: fitted to the window by default; the mouse
wheel zooms around the pointer (or Ctrl + / Ctrl -), Ctrl+1 shows the picture
at 100 % (one pixel of the picture per pixel of the screen) to check the
perforation or a shade, Ctrl+0 fits it again; the picture is moved by
dragging it with the mouse.

Author: Boris du Reau
Date: 2026-12-06
"""
from PyQt6.QtCore import Qt, pyqtSignal
from PyQt6.QtGui import QPixmap, QColor, QBrush, QPainter
from PyQt6.QtWidgets import QGraphicsView, QGraphicsScene, QGraphicsPixmapItem, QGraphicsTextItem

MIN_ZOOM, MAX_ZOOM = 0.02, 16.0


class ZoomView(QGraphicsView):
    """Picture viewer: fit to window, zoom with the wheel, drag to move."""

    zoomChanged = pyqtSignal(float)      # current zoom (1.0 = 100 %)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._scene = QGraphicsScene(self)
        self.setScene(self._scene)
        self._item = QGraphicsPixmapItem()
        self._item.setTransformationMode(Qt.TransformationMode.SmoothTransformation)
        self._scene.addItem(self._item)
        self._text = QGraphicsTextItem()
        self._text.setDefaultTextColor(QColor("#dddddd"))
        self._scene.addItem(self._text)
        self._fit = True
        self._zoom = 1.0
        # Size of the full picture when the pixmap shown is a reduced copy (retouched preview)
        self._pixel_scale = 1.0
        self.setRenderHints(QPainter.RenderHint.SmoothPixmapTransform | QPainter.RenderHint.Antialiasing)
        self.setBackgroundBrush(QBrush(QColor("#242424")))
        self.setStyleSheet("border: 1px solid #444; border-radius: 4px;")
        self.setDragMode(QGraphicsView.DragMode.ScrollHandDrag)
        self.setTransformationAnchor(QGraphicsView.ViewportAnchor.AnchorUnderMouse)
        self.setResizeAnchor(QGraphicsView.ViewportAnchor.AnchorViewCenter)
        self.setMinimumSize(200, 200)

    # --- content -------------------------------------------------------
    def set_pixmap(self, pixmap: QPixmap, pixel_scale: float = 1.0, keep_view: bool = False):
        """Show a picture. pixel_scale: size of one pixel of this pixmap in pixels of
        the full picture (2.0 for a copy reduced by half), so that 100 % stays 100 %."""
        self._text.setVisible(False)
        self._item.setVisible(True)
        self._item.setPixmap(pixmap)
        self._item.setScale(pixel_scale)
        self._pixel_scale = pixel_scale
        rect = self._item.sceneBoundingRect()
        self._scene.setSceneRect(rect)
        if self._fit or not keep_view:
            self.fit()
        else:
            self._apply_zoom(self._zoom)

    def show_message(self, text: str):
        self._item.setVisible(False)
        self._item.setPixmap(QPixmap())
        self._text.setPlainText(text)
        self._text.setVisible(True)
        self.resetTransform()
        self._scene.setSceneRect(self._text.sceneBoundingRect())
        self.centerOn(self._text)

    def has_picture(self) -> bool:
        return self._item.isVisible() and not self._item.pixmap().isNull()

    # --- zoom ----------------------------------------------------------
    def zoom(self) -> float:
        return self._zoom

    def is_fitted(self) -> bool:
        return self._fit

    def fit(self):
        self._fit = True
        if not self.has_picture():
            return
        rect = self._item.sceneBoundingRect()
        self.resetTransform()
        self.fitInView(rect, Qt.AspectRatioMode.KeepAspectRatio)
        self._zoom = self.transform().m11()
        self.zoomChanged.emit(self._zoom)

    def actual_size(self):
        self._fit = False
        self._apply_zoom(1.0)

    def zoom_in(self):
        self._fit = False
        self._apply_zoom(self._zoom * 1.25)

    def zoom_out(self):
        self._fit = False
        self._apply_zoom(self._zoom / 1.25)

    def _apply_zoom(self, value: float):
        value = max(MIN_ZOOM, min(MAX_ZOOM, value))
        self.resetTransform()
        self.scale(value, value)
        self._zoom = value
        self.zoomChanged.emit(value)

    def wheelEvent(self, event):
        if not self.has_picture():
            return
        steps = event.angleDelta().y() / 120.0
        if steps:
            self._fit = False
            self._apply_zoom(self._zoom * (1.25 ** steps))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self._fit:
            self.fit()

    def mouseDoubleClickEvent(self, event):
        """Double click: 100 % <-> fitted to the window."""
        if self._fit:
            self.actual_size()
        else:
            self.fit()
