"""
Graphics View Module
--------------------
Handles custom QGraphicsView display, scene scaling, rulers and guide lines.
Copy/paste shortcuts are delegated to the main window (album file format).

Author: Boris du Reau
"""

from PyQt6.QtCore import Qt
from PyQt6 import QtCore, QtWidgets, QtGui
from PyQt6.QtGui import QShortcut, QTransform


class GraphicsView(QtWidgets.QGraphicsView):
    """Custom QGraphicsView with dynamic scaling and clipboard support."""

    zoomChanged = QtCore.pyqtSignal(int)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setScene(parent)

        # Enable smooth anti-aliased rendering during scaling
        self.setRenderHint(QtGui.QPainter.RenderHint.Antialiasing)
        self.setRenderHint(QtGui.QPainter.RenderHint.SmoothPixmapTransform)

        # Enable horizontal and vertical scrollbars when scene overflows viewport
        self.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)
        self.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAsNeeded)

        # Background color for the area outside the page
        self.setBackgroundBrush(QtGui.QBrush(QtGui.QColor("#a0a0a0")))

        self.current_zoom = 1.0

        QShortcut(
            QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Copy),
            self,
            activated=self.copy_items
        )
        QShortcut(
             QtGui.QKeySequence(QtGui.QKeySequence.StandardKey.Paste),
             self,
             activated=self.paste_items,
        )

        # Allow drag and drop on the view
        self.setAcceptDrops(True)


    def drawBackground(self, painter: QtGui.QPainter, rect: QtCore.QRectF):
        """Draw a white page rectangle over a dark grey workspace background."""
        # 1. Fill the viewport background with dark grey
        painter.fillRect(rect, QtGui.QColor("#808080"))

        scene = self.scene()
        if scene:
            scene_rect = scene.sceneRect()

            # 2. Draw a subtle drop shadow under the page
            shadow_rect = scene_rect.translated(4, 4)
            painter.fillRect(shadow_rect, QtGui.QColor("#404040"))

            # 3. Use the scene backgroundBrush (white or grid) instead of a fixed white
            painter.fillRect(scene_rect, scene.backgroundBrush())

            # 4. Draw a fine grey border around the white page
            painter.setPen(QtGui.QPen(QtGui.QColor("#b0b0b0"), 1))
            painter.drawRect(scene_rect)

    def setZoomFactor(self, factor: float):
        """Set viewport zoom factor bounded between 25% (0.25) and 200% (2.0)."""
        factor = max(0.25, min(2.0, factor))

        # Avoid any unnecessary re-execution
        if abs(self.current_zoom - factor) < 0.001:
            return

        self.current_zoom = factor

        # Apply transformation
        t = QTransform()
        t.scale(factor, factor)
        self.setTransform(t)

        self.zoomChanged.emit(int(factor * 100))

    def getZoomFactor(self) -> float:
        return self.current_zoom

    @QtCore.pyqtSlot()
    def copy_items(self):
        """Ctrl+C: delegated to the main window (album file format)."""
        handler = getattr(self, "copyHandler", None)
        if handler is not None:
            handler()

    @QtCore.pyqtSlot()
    def paste_items(self):
        """Ctrl+V: delegated to the main window (album file format)."""
        handler = getattr(self, "pasteHandler", None)
        if handler is not None:
            handler()

    def mouseDoubleClickEvent_old(self, event: QtGui.QMouseEvent):
        """Intercept double clicks at the viewport level before Qt unselects text items."""
        scene_pos = self.mapToScene(event.pos())

        # Retrieve ALL items under cursor to avoid inadvertently grabbing the border
        items_under_cursor = self.scene().items(scene_pos)

        target_item = None
        for item in items_under_cursor:
            # Ignore page borders and background when searching for a clickable item
            top_item = item
            while top_item.parentItem() is not None:
                top_item = top_item.parentItem()

            data_type = str(top_item.data(0)) if top_item.data(0) is not None else ""
            if data_type != "borderGroup":
                target_item = top_item
                break  # Found a priority element (text, stamp, image...)

        # If no priority item is found, take the first one if available
        if not target_item and items_under_cursor:
            target_item = items_under_cursor[0]
            while target_item.parentItem() is not None:
                target_item = target_item.parentItem()

        if target_item:
            data_type = str(target_item.data(0)) if target_item.data(0) is not None else ""
            if data_type != "borderGroup":
                if hasattr(self.scene(), "editObject"):
                    self.scene().editObject(target_item)
                    event.accept()
                    return

        super().mouseDoubleClickEvent(event)

    def mouseDoubleClickEvent(self, event: QtGui.QMouseEvent):
        """Intercept double clicks at the viewport level before Qt unselects text items."""
        scene_pos = self.mapToScene(event.pos())
        items_under_cursor = self.scene().items(scene_pos)

        target_item = None
        for item in items_under_cursor:
            top_item = item
            while top_item.parentItem() is not None:
                top_item = top_item.parentItem()

            data_type = str(top_item.data(0)) if top_item.data(0) is not None else ""
            if data_type != "borderGroup":
                target_item = top_item
                break

        if target_item:
            if hasattr(self.scene(), "editObject"):
                self.scene().editObject(target_item)
                event.accept()
                return

        super().mouseDoubleClickEvent(event)

    def dragEnterEvent(self, event: QtGui.QDragEnterEvent):
        """Accept drag if contents contain a valid image file."""
        if event.mimeData().hasUrls():
            for url in event.mimeData().urls():
                ext = url.toLocalFile().lower()
                if ext.endswith(('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.tiff', '.tif')):
                    event.acceptProposedAction()
                    return
        event.ignore()

    def dragMoveEvent(self, event: QtGui.QDragMoveEvent):
        """Maintain drag authorization while hovering."""
        if event.mimeData().hasUrls():
            event.acceptProposedAction()
        else:
            event.ignore()

    def dropEvent(self, event: QtGui.QDropEvent):
        """Drop the image onto the scene at mouse position."""
        if event.mimeData().hasUrls():
            scene_pos = self.mapToScene(event.position().toPoint())
            dropped = False
            for url in event.mimeData().urls():
                file_path = url.toLocalFile()
                if file_path.lower().endswith(('.png', '.jpg', '.jpeg', '.bmp', '.webp', '.tiff', '.tif')):
                    scene = self.scene()
                    if hasattr(scene, "addImageAt"):
                        scene.addImageAt(file_path, scene_pos.x(), scene_pos.y())
                        dropped = True
            if dropped:
                event.acceptProposedAction()
                return
        event.ignore()

class GuideLineItem(QtWidgets.QGraphicsLineItem):
    """Non-printable visual marker (guideline), movable along a single axis."""

    def __init__(self, orientation, pos_val):
        super().__init__()
        self.orientation = orientation
        self.setData(0, "guideLine")

        # Guideline style (dashed cyan)
        pen = QtGui.QPen(QtGui.QColor(0, 200, 255, 200), 1.5, Qt.PenStyle.DashLine)
        pen.setCosmetic(True)  # Always remains thin regardless of zoom level
        self.setPen(pen)
        self.setZValue(1000)  # Always above other items

        self.setFlags(QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsMovable |
                      QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemIsSelectable |
                      QtWidgets.QGraphicsItem.GraphicsItemFlag.ItemSendsGeometryChanges)

        # Arbitrary pseudo-infinite dimensions
        if orientation == Qt.Orientation.Horizontal:
            self.setLine(-10000, 0, 10000, 0)
            self.setPos(0, pos_val)
            self.setCursor(Qt.CursorShape.SplitVCursor)
        else:
            self.setLine(0, -10000, 0, 10000)
            self.setPos(pos_val, 0)
            self.setCursor(Qt.CursorShape.SplitHCursor)

    def itemChange(self, change, value):
        """Constrain movement on the opposite axis."""
        if change == QtWidgets.QGraphicsItem.GraphicsItemChange.ItemPositionChange:
            new_pos = value
            if self.orientation == Qt.Orientation.Horizontal:
                return QtCore.QPointF(self.pos().x(), new_pos.y())
            else:
                return QtCore.QPointF(new_pos.x(), self.pos().y())
        return super().itemChange(change, value)

    def shape(self):
        """Enlarge hit-test area to grab the line more easily with the mouse."""
        path = QtGui.QPainterPath()
        if self.orientation == Qt.Orientation.Horizontal:
            path.addRect(-10000, -5, 20000, 10)
        else:
            path.addRect(-5, -10000, 10, 20000)
        return path


class RulerWidget(QtWidgets.QWidget):
    """Millimeter ruler that dynamically adjusts to zoom and scrolling."""

    def __init__(self, view, orientation, parent=None):
        super().__init__(parent)
        self.view = view
        self.orientation = orientation
        if self.orientation == Qt.Orientation.Horizontal:
            self.setFixedHeight(20)
        else:
            self.setFixedWidth(20)

        self.setMouseTracking(True)
        # Refresh rulers on viewport scroll
        self.view.verticalScrollBar().valueChanged.connect(self.update)
        self.view.horizontalScrollBar().valueChanged.connect(self.update)

    def paintEvent(self, event):
        painter = QtGui.QPainter(self)
        painter.fillRect(self.rect(), QtGui.QColor("#f4f4f4"))
        painter.setPen(Qt.GlobalColor.black)
        painter.setFont(QtGui.QFont("Sans", 7))

        viewport_rect = self.view.viewport().rect()
        px_per_mm = 96.0 / 25.4

        if self.orientation == Qt.Orientation.Horizontal:
            start_scene = self.view.mapToScene(viewport_rect.topLeft()).x()
            end_scene = self.view.mapToScene(viewport_rect.topRight()).x()
        else:
            start_scene = self.view.mapToScene(viewport_rect.topLeft()).y()
            end_scene = self.view.mapToScene(viewport_rect.bottomLeft()).y()

        mm_start = int(start_scene / px_per_mm) - 1
        mm_end = int(end_scene / px_per_mm) + 1

        for mm in range(mm_start, mm_end):
            scene_pos = mm * px_per_mm

            if self.orientation == Qt.Orientation.Horizontal:
                screen_pos = self.view.mapFromScene(QtCore.QPointF(scene_pos, 0)).x()
            else:
                screen_pos = self.view.mapFromScene(QtCore.QPointF(0, scene_pos)).y()

            if mm % 10 == 0:
                length = 10
                if self.orientation == Qt.Orientation.Horizontal:
                    painter.drawText(int(screen_pos + 2), 10, str(mm))
                else:
                    painter.save()
                    painter.translate(10, int(screen_pos - 2))
                    painter.rotate(-90)
                    painter.drawText(0, 0, str(mm))
                    painter.restore()
            elif mm % 5 == 0:
                length = 7
            else:
                length = 4

            if self.orientation == Qt.Orientation.Horizontal:
                painter.drawLine(int(screen_pos), 20 - length, int(screen_pos), 20)
            else:
                painter.drawLine(20 - length, int(screen_pos), 20, int(screen_pos))

    def mousePressEvent(self, event):
        """Create a new guideline on the scene upon clicking the ruler."""
        if event.button() == Qt.MouseButton.LeftButton:
            # Retrieve visual viewport origin in scene coordinates
            scene_pt = self.view.mapToScene(0, 0)

            if self.orientation == Qt.Orientation.Horizontal:
                guide = GuideLineItem(Qt.Orientation.Horizontal, scene_pt.y() + 10)
            else:
                guide = GuideLineItem(Qt.Orientation.Vertical, scene_pt.x() + 10)

            self.view.scene().addItem(guide)
            self.view.scene().clearSelection()
            guide.setSelected(True)
            self.view.scene().update()
