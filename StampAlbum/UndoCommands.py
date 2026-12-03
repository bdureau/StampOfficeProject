"""
Undo/Redo Commands Module
-------------------------
Custom QUndoCommand classes for Graphic Items manipulation.

Author: Boris du Reau
"""

from PyQt6.QtGui import QUndoCommand


class MoveCommand(QUndoCommand):
    """Command to handle moving one or multiple items."""

    def __init__(self, items, old_positions, text="Move Item(s)"):
        super().__init__(text)
        self.items = items
        self.old_positions = old_positions
        self.new_positions = [it.pos() for it in items]

    def undo(self):
        for item, pos in zip(self.items, self.old_positions):
            item.setPos(pos)

    def redo(self):
        for item, pos in zip(self.items, self.new_positions):
            item.setPos(pos)

class AddItemCommand(QUndoCommand):
    """Command to handle adding a graphic item to the scene."""

    def __init__(self, scene, item, text="Add Item", parent=None):
        super().__init__(text, parent)
        self.scene = scene
        self.item = item

    def redo(self):
        # Always use addItemNative to prevent recursion loops
        self.scene.addItemNative(self.item)

    def undo(self):
        self.scene.removeItemNative(self.item)

class DeleteItemsCommand(QUndoCommand):
    """Command to handle removing items from the scene."""

    def __init__(self, scene, items, text="Delete Item(s)"):
        super().__init__(text)
        self.scene = scene
        self.items = list(items)  # Keep the list of object references alive

    def undo(self):
        for item in self.items:
            self.scene.addItemNative(item)

    def redo(self):
        for item in self.items:
            self.scene.removeItemNative(item)

class EditTextCommand(QUndoCommand):
    """Command recording the edition of a text item (text, font, alignment, HTML).

    The item has already been modified when the command is created: the first
    redo() (called by QUndoStack.push) re-applies the new state, which is harmless.
    """

    def __init__(self, item, old_state, text="Edit Text"):
        super().__init__(text)
        self.item = item
        self.old_state = old_state
        self.new_state = text_item_state(item)

    def undo(self):
        apply_text_item_state(self.item, self.old_state)

    def redo(self):
        apply_text_item_state(self.item, self.new_state)


def text_item_state(item):
    """Snapshot of everything the text dialogs can change on a QGraphicsTextItem."""
    return (item.toHtml(), item.font(), item.textWidth())


def apply_text_item_state(item, state):
    html, font, width = state
    item.setFont(font)
    item.setHtml(html)
    item.setTextWidth(width)


class ResizeItemCommand(QUndoCommand):
    """Command to handle scaling/resizing a graphic item."""

    def __init__(self, item, old_scale, new_scale, text="Resize Image"):
        super().__init__(text)
        self.item = item
        self.old_scale = old_scale
        self.new_scale = new_scale

    def undo(self):
        self.item.prepareGeometryChange()
        self.item.setScale(self.old_scale)
        self.item.update()

    def redo(self):
        self.item.prepareGeometryChange()
        self.item.setScale(self.new_scale)
        self.item.update()