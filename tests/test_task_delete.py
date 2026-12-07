import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from shop_tasks.core import Store


class TaskDelete(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "db.sqlite3"
        self.now = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
        self.s = Store(self.path, clock=lambda: self.now)
        self.data = dict(
            title="Inspect",
            objective="Inspect tools",
            director_type="SGT",
            director_name="Smith",
            category="DAILY",
            shifts=[1],
            scope="SHARED",
            transfer=False,
            schedule={"mode": "EVERY_DAY"},
        )

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def test_delete_active_preserves_work_and_prevents_new_issues(self):
        self.s.save_task(self.data, "123")
        tid = self.s.templates()[0]["task_id"]
        self.s.reconcile()
        before = self.s.occurrences()
        self.s.delete_task(tid, "123")
        self.assertEqual(self.s.templates(), [])
        self.assertEqual(self.s.occurrences(), before)
        o = before[0]
        self.s.complete(o["id"], "123", o["version"])
        self.now += timedelta(days=2)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.assertTrue(
            any(
                e["kind"] == "TASK_DELETED" and e["actor"] == "123"
                for e in self.s.history()
            )
        )
        with self.assertRaises(ValueError):
            self.s.save_task(self.data, "123", task_id=tid)
        self.s.close()
        self.s = Store(self.path, clock=lambda: self.now)
        self.assertEqual(self.s.templates(), [])
        self.assertEqual(self.s.occurrences()[0]["state"], "COMPLETED")
        self.assertEqual(self.s.db.execute("PRAGMA foreign_key_check").fetchall(), [])

    def test_inactive_future_and_blank_actor(self):
        self.s.save_task(self.data, "123", start="2026-12-01")
        tid = self.s.templates()[0]["task_id"]
        with self.assertRaises(ValueError):
            self.s.delete_task(tid, " ")
        self.assertEqual(len(self.s.templates()), 1)
        self.s.deactivate(tid, "123")
        self.s.delete_task(tid, "123")
        self.now += timedelta(days=30)
        self.s.reconcile()
        self.assertEqual(self.s.templates(), [])
        self.assertEqual(self.s.occurrences(), [])

    def test_ui_confirmation_and_remove_inactive_row(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import (
            QApplication,
            QMessageBox,
            QInputDialog,
            QPushButton,
        )
        from shop_tasks.ui import Window

        app = QApplication.instance() or QApplication([])
        self.s.save_task(self.data, "123")
        tid = self.s.templates()[0]["task_id"]
        self.s.deactivate(tid, "123")
        w = Window(self.s)
        w.tasks.selectRow(1)
        button = next(
            b for b in w.findChildren(QPushButton) if b.text() == "Delete task"
        )
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.No
        ):
            button.click()
        self.assertEqual(w.tasks.rowCount(), 2)
        with patch.object(
            QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
        ), patch.object(QInputDialog, "getText", return_value=("123", True)):
            button.click()
        self.assertEqual(w.tasks.rowCount(), 0)
        w.close()
