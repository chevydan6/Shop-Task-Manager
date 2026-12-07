import os, tempfile, unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from datetime import datetime, timezone
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QCheckBox,
    QLineEdit,
    QDialogButtonBox,
)
from shop_tasks.core import Store
from shop_tasks.ui import Window


class CalendarDaysOffUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_calendar_marks_and_clear_date_through_form(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            w = Window(s)
            w.calendar.setSelectedDate(QDate(2026, 11, 18))

            def save(dialog):
                fields = [
                    f for f in dialog.findChildren(QLineEdit) if f.parent() == dialog
                ]
                fields[0].setText("Holiday")
                fields[1].setText("00123")
                for c in dialog.findChildren(QCheckBox):
                    if c.property("shift_id") is not None:
                        c.setChecked(True)
                dialog.findChild(QDialogButtonBox).button(
                    QDialogButtonBox.StandardButton.Save
                ).click()
                return dialog.result()

            with patch.object(QDialog, "exec", save):
                w.edit_days_off()
            self.assertFalse(s.is_working_day("2026-11-18", 1))
            self.assertIn("Holiday", w.calendar_day_note.text())
            self.assertIn(
                "off", w.calendar.dateTextFormat(QDate(2026, 11, 18)).toolTip().lower()
            )

            def clear(dialog):
                fields = [
                    f for f in dialog.findChildren(QLineEdit) if f.parent() == dialog
                ]
                fields[0].setText("Working again")
                fields[1].setText("00123")
                for c in dialog.findChildren(QCheckBox):
                    c.setChecked(False)
                dialog.findChild(QDialogButtonBox).button(
                    QDialogButtonBox.StandardButton.Save
                ).click()
                return dialog.result()

            with patch.object(QDialog, "exec", clear):
                w.edit_days_off()
            self.assertTrue(s.is_working_day("2026-11-18", 1))
            w.close()
            s.close()
