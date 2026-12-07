import unittest, tempfile
from pathlib import Path
from datetime import date, datetime, timezone, timedelta
from shop_tasks.core import Store
from shop_tasks.grab_bag import period_end


class GrabDayPeriods(unittest.TestCase):
    def test_day_arithmetic_and_validation(self):
        self.assertEqual(
            period_end(date(2026, 11, 18), "DAYS", target_days=22), date(2026, 12, 10)
        )
        self.assertEqual(
            period_end(date(2026, 11, 18), "DAYS", target_days=132), date(2027, 3, 30)
        )
        for value in [0, -1, 3661, 1.5, None, True]:
            with self.assertRaises(ValueError):
                period_end(date(2026, 11, 18), "DAYS", target_days=value)

    def test_day_pool_create_reset_restore_and_days_off(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 18, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            token = s.grab_setup("test password")
            s.save_days_off("2026-11-19", "2026-11-19", [1, 2, 3], "Holiday", "00123")
            pid = s.grab_create(
                token,
                "Custom jobs",
                "2026-11-18",
                "DAYS",
                {1: 1},
                "00123",
                repeat=True,
                target_days=3,
            )
            self.assertEqual(s.grab_pools(token)[0]["end"], "2026-11-21")
            s.grab_save_item(
                token, pid, "Inspect", "Inspect tools", "SGT", "Smith", "00123"
            )
            s.grab_activate(token, pid, "00123")
            s.reconcile()
            o = s.occurrences()[0]
            s.complete(o["id"], "00123", o["version"])
            backup = Path(folder) / "backup.sqlite3"
            s.backup(backup)
            s.restore(backup)
            now[0] = datetime(2026, 11, 22, 8, tzinfo=timezone.utc)
            s.reconcile()
            token = s.grab_unlock("test password")
            pool = s.grab_pools(token)[0]
            self.assertEqual(pool["duration"], "DAYS")
            self.assertEqual(pool["target_days"], 3)
            self.assertEqual(pool["start"], "2026-11-22")
            self.assertEqual(pool["end"], "2026-11-24")
            self.assertEqual(len(s.occurrences()), 2)
            s.close()

    def test_existing_pool_can_change_to_custom_days_without_changing_jobs(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc),
            )
            token = s.grab_setup("test password")
            pid = s.grab_create(token, "Pool", "2026-11-18", "MONTH", {1: 2}, "00123")
            s.grab_save_item(
                token, pid, "Inspect", "Inspect tools", "SGT", "Smith", "00123"
            )
            s.grab_activate(token, pid, "00123")
            s.reconcile()
            before = s.occurrences()
            s.grab_configure(token, pid, {1: 2}, True, "00123", target_days=66)
            pool = s.grab_pools(token)[0]
            self.assertEqual(pool["target_days"], 66)
            self.assertEqual(pool["duration"], "DAYS")
            self.assertEqual(s.occurrences(), before)
            self.assertEqual(s.grab_capacity(token, pid)["capacity"], 65 * 2)
            s.close()

    def test_ui_custom_day_entry_and_edit(self):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from unittest.mock import patch
        from PySide6.QtWidgets import (
            QApplication,
            QDialog,
            QSpinBox,
            QLineEdit,
            QDialogButtonBox,
            QMessageBox,
        )
        from shop_tasks.ui import Window

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc),
            )
            token = s.grab_setup("test password")
            w = Window(s)
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)

            s.grab_set_limits(token, {1: 2}, "00123")

            def save(dialog):
                fields = [
                    f for f in dialog.findChildren(QLineEdit) if f.parent() == dialog
                ]
                fields[0].setText("Custom")
                fields[1].setText("00123")
                days = dialog.findChild(QSpinBox, "grab_working_days")
                self.assertIsNotNone(days)
                days.setValue(66)
                s.grab_set_limits(token, {1: 2}, "00123")
                dialog.findChild(QDialogButtonBox).button(
                    QDialogButtonBox.StandardButton.Save
                ).click()
                return dialog.result()

            with patch.object(QDialog, "exec", save):
                tab.new_pool()
            self.assertEqual(s.grab_pools(token)[0]["target_days"], 66)
            self.assertEqual(tab.period_days.value(), 66)
            tab.period_days.setValue(132)
            with patch.object(QMessageBox, "information"):
                tab.save_config()
            self.assertEqual(s.grab_pools(token)[0]["target_days"], 132)
            w.close()
            s.close()

    def test_v3_upgrade_preserves_pool_items_issues_and_history(self):
        import sqlite3

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db.sqlite3"
            s = Store(
                path, clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
            )
            token = s.grab_setup("test password")
            pid = s.grab_create(token, "Legacy", "2026-11-18", "MONTH", {1: 1}, "00123")
            s.grab_save_item(
                token, pid, "Inspect", "Inspect tools", "SGT", "Smith", "00123"
            )
            s.grab_activate(token, pid, "00123")
            s.reconcile()
            tables = [
                "grab_items",
                "grab_issues",
                "grab_runs",
                "grab_audit",
                "occurrences",
                "events",
            ]
            before = {
                t: [tuple(r) for r in s.db.execute("SELECT * FROM " + t)]
                for t in tables
            }
            s.close()
            with sqlite3.connect(path) as c:
                c.execute(
                    "CREATE TABLE old_pools(id INTEGER PRIMARY KEY,name TEXT NOT NULL,start TEXT NOT NULL,end TEXT NOT NULL,duration TEXT NOT NULL CHECK(duration IN ('WEEK','MONTH')),anchor INTEGER NOT NULL,quotas TEXT NOT NULL,repeat INTEGER NOT NULL,status TEXT NOT NULL,nominal_end TEXT)"
                )
                c.execute(
                    "INSERT INTO old_pools SELECT id,name,start,end,duration,anchor,quotas,repeat,status,nominal_end FROM grab_pools"
                )
                c.execute("DROP TABLE grab_pools")
                c.execute("ALTER TABLE old_pools RENAME TO grab_pools")
                c.execute(
                    "CREATE UNIQUE INDEX grab_one_active ON grab_pools(status) WHERE status='ACTIVE'"
                )
                c.execute("PRAGMA user_version=3")
            s = Store(
                path, clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
            )
            self.assertEqual(
                before,
                {
                    t: [tuple(r) for r in s.db.execute("SELECT * FROM " + t)]
                    for t in tables
                },
            )
            self.assertEqual(s.db.execute("PRAGMA user_version").fetchone()[0], 5)
            self.assertEqual(s.db.execute("PRAGMA foreign_keys").fetchone()[0], 1)
            self.assertEqual(s.db.execute("PRAGMA foreign_key_check").fetchall(), [])
            self.assertTrue(list(Path(folder).glob("pre-grab-days-*.sqlite3")))
            token = s.grab_unlock("test password")
            self.assertEqual(s.grab_pools(token)[0]["duration"], "MONTH")
            s.close()

    def test_activating_untouched_legacy_draft_preserves_month_rule(self):
        import os

        os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication, QMessageBox
        from shop_tasks.ui import Window

        app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2027, 1, 31, 8, tzinfo=timezone.utc),
            )
            token = s.grab_setup("test password")
            pid = s.grab_create(
                token, "Legacy", "2027-01-31", "MONTH", {1: 1}, "00123", repeat=True
            )
            s.grab_save_item(
                token, pid, "Inspect", "Inspect tools", "SGT", "Smith", "00123"
            )
            w = Window(s)
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)
            tab.actor.setText("00123")
            with patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                tab.activate()
            self.assertEqual(s.grab_pools(token)[0]["duration"], "MONTH")
            w.close()
            s.close()

    def test_changed_end_date_is_retained_when_pool_is_closed(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc),
            )
            token = s.grab_setup("test password")
            pid = s.grab_create(
                token, "First", "2026-11-18", "DAYS", {1: 1}, "00123", target_days=3
            )
            s.grab_save_item(
                token, pid, "Inspect", "Inspect tools", "SGT", "Smith", "00123"
            )
            s.grab_activate(token, pid, "00123")
            s.grab_configure(token, pid, {1: 1}, False, "00123", target_days=30)
            other = s.grab_create(
                token,
                "Other",
                "2026-11-18",
                "DAYS",
                {1: 1},
                "00123",
                copy_from=pid,
                target_days=30,
            )
            s.grab_activate(token, other, "00123")
            s.grab_retire(token, pid, "00123")
            old = s._grab_pool(pid)
            self.assertEqual(old["status"], "CLOSED")
            self.assertEqual(old["end"], "2026-12-17")
            s.close()
