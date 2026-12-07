import os, tempfile, unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from datetime import datetime, timezone, timedelta
from PySide6.QtWidgets import QApplication, QPushButton
from shop_tasks.core import Store
from shop_tasks.ui import Window, WorkDialog


class TaskLockUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_night_task_shows_lock_and_unlocks_at_shift_start(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 17, 12, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            s.save_task(
                dict(
                    title="Print 180 Days",
                    objective="Print report",
                    director_type="SGT",
                    director_name="Smith",
                    category="DAILY",
                    shifts=[3],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "EVERY_DAY"},
                ),
                "00123",
            )
            w = Window(s)
            w.shift.setCurrentIndex(w.shift.findData(3))
            w.refresh()
            o = s.occurrences()[0]
            d = WorkDialog(s, o["id"], w)
            self.assertIn("Job locked", w.today.item(0, 7).text())
            self.assertIn("11:00 PM", d.lock_notice.text())
            self.assertIn("Night Shift", d.lock_notice.text())
            complete = next(
                b for b in d.findChildren(QPushButton) if b.text() == "Complete task"
            )
            self.assertFalse(complete.isEnabled())
            now[0] = now[0].replace(hour=23)
            d.refresh_access()
            self.assertTrue(complete.isEnabled())
            self.assertEqual(d.lock_notice.text(), "")
            d.name.setText("00123")
            d.complete()
            self.assertEqual(s.get(o["id"])["state"], "COMPLETED")
            w.close()
            s.close()

    def test_overdue_pinned_task_explains_current_shift(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 17, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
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
            s.reconcile()
            now[0] = now[0].replace(hour=16)
            o = s.occurrences()[0]
            reason = s.work_lock_reason(o)
            self.assertIn("Day Shift", reason)
            self.assertIn("Swing Shift", reason)
            d = WorkDialog(s, o["id"])
            self.assertIn("Job locked", d.lock_notice.text())
            self.assertFalse(
                next(
                    b
                    for b in d.findChildren(QPushButton)
                    if b.text() == "Submit progress"
                ).isEnabled()
            )
            d.close()
            s.close()
