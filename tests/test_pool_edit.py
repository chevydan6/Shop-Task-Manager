import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path
from shop_tasks.core import Store


class PoolEdit(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.s = Store(
            Path(self.tmp.name) / "db.sqlite3",
            clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc),
        )
        self.token = self.s.grab_setup("test password")
        self.pid = self.s.grab_create(
            self.token, "Old", "2026-11-18", "DAYS", {1: 2}, "123", target_days=7
        )
        self.s.grab_save_item(
            self.token, self.pid, "Job", "Instructions", "SGT", "Smith", "123"
        )

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def test_draft_edit_keeps_items_and_audits_before_after(self):
        before = self.s.grab_items(self.token, self.pid)
        self.s.grab_configure(
            self.token,
            self.pid,
            {1: 2},
            True,
            "123",
            target_days=30,
            name="New",
            start="2026-11-20",
        )
        p = self.s._grab_pool(self.pid)
        self.assertEqual(
            (p["name"], p["start"], p["end"], p["repeat"]),
            ("New", "2026-11-20", "2026-12-19", 1),
        )
        self.assertEqual(self.s.grab_items(self.token, self.pid), before)
        import json

        event = json.loads(
            self.s.db.execute(
                "SELECT data FROM grab_audit WHERE action='POOL_CONFIGURED' ORDER BY id DESC LIMIT 1"
            ).fetchone()[0]
        )
        self.assertEqual(event["before"]["name"], "Old")
        self.assertEqual(event["after"]["name"], "New")

    def test_invalid_edit_atomic_and_active_start_locked(self):
        for kwargs in [dict(name=" "), dict(start="2026-11-17")]:
            with self.assertRaises(ValueError):
                self.s.grab_configure(
                    self.token, self.pid, {1: 2}, False, "123", **kwargs
                )
        self.assertEqual(self.s._grab_pool(self.pid)["name"], "Old")
        self.s.grab_activate(self.token, self.pid, "123")
        self.s.reconcile()
        before = self.s.occurrences()
        with self.assertRaises(ValueError):
            self.s.grab_configure(
                self.token, self.pid, {1: 2}, False, "123", start="2026-11-20"
            )
        self.s.grab_configure(
            self.token, self.pid, {1: 2}, False, "123", name="Renamed"
        )
        self.assertEqual(self.s.occurrences(), before)

    def test_draft_edit_widgets_and_save(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QApplication, QMessageBox
        from PySide6.QtCore import QDate
        from shop_tasks.ui import Window

        app = QApplication.instance() or QApplication([])
        w = Window(self.s)
        tab = w.grab_tab
        w.tabs.setCurrentWidget(tab)
        tab.show_unlocked(self.token)
        self.assertTrue(tab.pool_name.isEnabled())
        self.assertTrue(tab.pool_start.isEnabled())
        tab.pool_name.setText("Edited draft")
        tab.pool_start.setDate(QDate(2026, 11, 21))
        tab.period_days.setValue(10)
        tab.actor.setText("123")
        with patch.object(QMessageBox, "information"):
            tab.save_config()
        self.assertEqual(self.s._grab_pool(self.pid)["name"], "Edited draft")
        self.assertEqual(self.s._grab_pool(self.pid)["start"], "2026-11-21")
        self.assertIn("Edited draft", tab.pools.currentText())
        w.close()
