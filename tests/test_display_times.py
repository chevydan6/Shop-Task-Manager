import os, tempfile, unittest
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from datetime import datetime, timezone
from pathlib import Path
from PySide6.QtWidgets import QApplication, QMessageBox
from PySide6.QtCore import QDate, Qt
from shop_tasks.core import Store
from shop_tasks.ui import Window, WorkDialog


class DisplayTimes(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_shop_local_due_and_history_without_decimal_seconds(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                "Asia/Tokyo",
                clock=lambda: datetime(
                    2026, 11, 16, 23, 12, 34, 123456, tzinfo=timezone.utc
                ),
            )
            s.save_task(
                dict(
                    title="Inspect",
                    objective="Inspect tools",
                    director_type="SGT",
                    director_name="Smith",
                    category="DAILY",
                    shifts=[1],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "EVERY_DAY"},
                ),
                "00123",
            )
            w = Window(s)
            self.assertEqual(w.today.item(0, 6).text(), "Nov 17, 2026 — 3:00 PM")
            w.history_from.setDate(QDate(2026, 11, 17))
            w.history_to.setDate(QDate(2026, 11, 17))
            w.refresh_history()
            self.assertGreater(w.history_table.rowCount(), 0)
            self.assertEqual(w.history_table.horizontalHeaderItem(0).text(), "Job title")
            self.assertEqual(
                {
                    w.history_table.item(row, 0).text()
                    for row in range(w.history_table.rowCount())
                },
                {"Inspect"},
            )
            self.assertEqual(
                w.history_table.item(0, 3).text(), "Nov 17, 2026 — 8:12 AM"
            )
            self.assertNotIn("UTC", w.history_table.horizontalHeaderItem(3).text())
            popups = []
            with patch.object(WorkDialog, "exec", lambda popup: popups.append(popup)):
                row = next(
                    row
                    for row in range(w.history_table.rowCount())
                    if w.history_table.item(row, 2).text()
                )
                w.history_table.cellClicked.emit(row, 0)
                self.assertEqual(popups, [])
                w.history_table.cellDoubleClicked.emit(row, 1)
                self.assertEqual(popups, [])
                w.history_table.cellDoubleClicked.emit(row, 0)
                (popup,) = popups
                self.assertEqual(popup.windowTitle(), "Inspect")
                self.assertTrue(popup.timeline.isReadOnly())
                self.assertFalse(hasattr(popup, "work_buttons"))
                available = popup.screen().availableGeometry()
                self.assertGreaterEqual(popup.height(), int(available.height() * 0.9))
                self.assertLess(popup.height(), available.height())
                self.assertTrue(popup.windowFlags() & Qt.WindowType.WindowMaximizeButtonHint)
                popup.show()
                self.app.processEvents()
                self.assertGreater(popup.timeline.height(), popup.height() * 0.7)
                popup.close()
            popups.clear()
            with patch.object(QMessageBox, "exec", lambda popup: popups.append(popup)):
                w.history_table.cellDoubleClicked.emit(0, 0)
                (popup,) = popups
                self.assertIn("Inspect tools", popup.text())
            w.calendar.setSelectedDate(QDate(2026, 11, 17))
            w.calendar_day()
            self.assertEqual(w.cal_rows.item(0, 4).text(), "Nov 17, 2026 — 3:00 PM")
            d = WorkDialog(s, s.occurrences()[0]["id"], w)
            self.assertNotIn(".123456", d.timeline.toPlainText())
            self.assertIn("Nov 17, 2026", d.timeline.toPlainText())
            self.assertEqual(s.history()[0]["at"], "2026-11-16T23:12:34.123456+00:00")
            d.close()
            w.close()
            s.close()
