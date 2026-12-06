"""
UndoCommands Module
-------------------
Implements QUndoCommand classes for adding, updating, and deleting stamps,
and for the database information (db_info).
"""

from PyQt6.QtGui import QUndoCommand


class UpdateStampCommand(QUndoCommand):
    """QUndoCommand implementation for stamp record modifications."""

    def __init__(self, main_window, stamp_key, old_data, new_data, description="Update Stamp Record"):
        super().__init__(description)
        self.main_window = main_window
        self.stamp_key = stamp_key
        self.old_data = old_data
        self.new_data = new_data

    def undo(self):
        self.main_window.apply_stamp_data(self.stamp_key, self.old_data)

    def redo(self):
        self.main_window.apply_stamp_data(self.stamp_key, self.new_data)


class AddStampCommand(QUndoCommand):
    """QUndoCommand implementation for adding a new stamp record."""

    def __init__(self, main_window, stamp_data, description="Add Stamp Record"):
        super().__init__(description)
        self.main_window = main_window
        self.stamp_data = stamp_data
        self.stamp_key = stamp_data[0]

    def undo(self):
        self.main_window.db_adapter.delete_stamp(self.stamp_key)
        self.main_window.model.remove_key(self.stamp_key)
        self.main_window.refresh_filter_lists()

    def redo(self):
        self.main_window.db_adapter.insert_stamp(self.stamp_data)
        self.main_window.model.add_record(self.stamp_data)
        self.main_window.refresh_filter_lists()
        self.main_window.select_stamp(self.stamp_key, show_hidden=True)


class ImportStampsCommand(QUndoCommand):
    """One undoable step for a whole CSV/Excel import: new records are inserted,
    records that already existed are updated (and restored on undo)."""

    def __init__(self, main_window, inserts, updates, description="Import Stamp Records"):
        super().__init__(description)
        self.main_window = main_window
        self.inserts = inserts      # [stamp_data]
        self.updates = updates      # [(old_data, new_data)]

    def undo(self):
        adapter = self.main_window.db_adapter
        for stamp_data in self.inserts:
            adapter.delete_stamp(stamp_data[0])
        for old_data, _new_data in self.updates:
            adapter.update_record(old_data)
        self.main_window.reload_filters_and_table()

    def redo(self):
        # All or nothing: if the database refuses a row, the rows already written are removed
        adapter = self.main_window.db_adapter
        inserted, updated = [], []
        try:
            for stamp_data in self.inserts:
                adapter.insert_stamp(stamp_data)
                inserted.append(stamp_data)
            for old_data, new_data in self.updates:
                adapter.update_record(new_data)
                updated.append(old_data)
        except Exception:
            for stamp_data in inserted:
                adapter.delete_stamp(stamp_data[0])
            for old_data in updated:
                adapter.update_record(old_data)
            self.inserts, self.updates = [], []     # nothing to undo
            self.setObsolete(True)                 # removed from the undo history
            self.main_window.reload_filters_and_table()
            raise
        self.main_window.reload_filters_and_table()


class DeleteStampsCommand(QUndoCommand):
    """QUndoCommand implementation for deleting one or multiple stamp records.
    The complete rows (every column of the table) are kept, so an undo gives
    back exactly what was deleted."""

    def __init__(self, main_window, stamps_list, description="Delete Stamp Record(s)"):
        super().__init__(description)
        self.main_window = main_window
        self.stamps_list = stamps_list
        adapter = main_window.db_adapter
        self.raw_rows = []
        for key in dict.fromkeys(stamp_data[0] for stamp_data in stamps_list):
            self.raw_rows.extend(adapter.get_raw_rows(key))

    def undo(self):
        for row in self.raw_rows:
            self.main_window.db_adapter.insert_raw_row(row)
        self.main_window.reload_filters_and_table()

    def redo(self):
        for stamp_data in self.stamps_list:
            self.main_window.db_adapter.delete_stamp(stamp_data[0])
            self.main_window.model.remove_key(stamp_data[0])
        self.main_window.refresh_filter_lists()


class UpdateDbInfoCommand(QUndoCommand):
    """Change of the database information: saved with the other changes, undoable."""

    def __init__(self, main_window, new_info, description="Database Information"):
        super().__init__(description)
        self.main_window = main_window
        self.new_info = new_info
        self.old_columns, self.old_rows = main_window.db_adapter.get_db_info_rows()

    def undo(self):
        self.main_window.db_adapter.restore_db_info_rows(self.old_columns, self.old_rows)
        self.main_window.refresh_db_info_views()

    def redo(self):
        self.main_window.db_adapter.update_db_info(self.new_info)
        self.main_window.refresh_db_info_views()
