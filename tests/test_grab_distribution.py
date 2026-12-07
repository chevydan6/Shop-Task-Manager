"""Whole-period mixed-pool assignment workflows."""

import tempfile
import unittest
from datetime import datetime, timezone, timedelta
from pathlib import Path
from shop_tasks.core import Store


class SharedPools(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "db.sqlite3"
        self.now = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
        self.s = Store(self.path, clock=lambda: self.now)
        self.token = self.s.grab_setup("test password")

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def pool(self, name, count, days, repeat=False, copy=None):
        pid = self.s.grab_create(
            self.token,
            name,
            self.s.today().isoformat(),
            "DAYS",
            {1: 2, 2: 2, 3: 10},
            "123",
            copy_from=copy,
            repeat=repeat,
            target_days=days,
        )
        for n in range(count):
            self.s.grab_save_item(
                self.token, pid, f"{name} {n}", "Inspect", "SGT", "Smith", "123"
            )
        self.s.grab_activate(self.token, pid, "123")
        return pid

    def counts(self):
        return dict(
            self.s.db.execute(
                "SELECT i.pool_id,COUNT(*) FROM grab_issues g JOIN grab_items i ON i.id=g.item_id GROUP BY i.pool_id"
            )
        )

    def test_mixed_pace_and_global_limits_across_periods(self):
        week = self.pool("Week", 35, 7)
        month = self.pool("Month", 60, 30)
        self.s.grab_set_limits(self.token, {1: 2, 2: 2, 3: 10}, "123")
        self.assertEqual(
            sum(p["status"] == "ACTIVE" for p in self.s.grab_pools(self.token)), 2
        )
        for day in range(30):
            self.s.reconcile()
            rows = [
                o
                for o in self.s.occurrences()
                if o["scheduled"] == self.s.today().isoformat()
            ]
            self.assertLessEqual(len(rows), 14)
            for sid, limit in [(1, 2), (2, 2), (3, 10)]:
                self.assertLessEqual(
                    sum(o["data"]["shifts"] == [sid] for o in rows), limit
                )
            if day == 0:
                self.assertEqual(self.counts(), {week: 5, month: 2})
            if day == 6:
                self.assertEqual(self.counts()[week], 35)
                self.assertLess(self.counts()[month], 60)
            before = self.counts()
            self.s.reconcile()
            self.assertEqual(self.counts(), before)
            self.now += timedelta(days=1)
        self.assertEqual(self.counts(), {week: 35, month: 60})

    def test_overdue_pool_keeps_issuing_and_warns(self):
        pid = self.pool("Large", 5, 1)
        self.s.grab_set_limits(self.token, {1: 1}, "123")
        self.assertTrue(self.s.grab_capacity(self.token, pid)["warning"])
        for _ in range(5):
            self.s.reconcile()
            self.now += timedelta(days=1)
        self.assertEqual(self.counts()[pid], 5)
        self.assertEqual(self.s._grab_pool(pid)["status"], "ACTIVE")
        self.assertTrue(self.s.grab_capacity(self.token, pid)["overdue"])
        self.assertEqual(self.s._grab_pool(pid)["end"], "2026-11-18")

    def test_repeating_pool_waits_for_completion_before_reset(self):
        pid = self.pool("Repeat", 2, 1, repeat=True)
        self.s.grab_set_limits(self.token, {1: 1}, "123")
        self.s.reconcile()
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(len(self.s.grab_pools(self.token)), 1)
        for o in self.s.occurrences():
            self.s.complete(o["id"], "123", o["version"])
        self.now += timedelta(days=1)
        self.s.reconcile()
        pools = self.s.grab_pools(self.token)
        self.assertEqual(len(pools), 2)
        self.assertEqual(pools[0]["start"], self.s.today().isoformat())
        self.assertEqual(pools[1]["status"], "CLOSED")
        self.assertEqual(len(self.s.occurrences()), 3)

    def test_copied_roots_cannot_issue_twice_in_one_draw(self):
        pid = self.pool("Original", 1, 1)
        self.pool("Copy", 0, 1, copy=pid)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)

    def test_limits_auth_restart_restore_and_same_day_change(self):
        pid = self.pool("Work", 40, 1)
        with self.assertRaises(ValueError):
            self.s.grab_set_limits("bad", {1: 8}, "123")
        with self.assertRaises(ValueError):
            self.s.grab_set_limits(self.token, {1: 8}, "")
        self.s.grab_set_limits(self.token, {1: 2}, "123")
        self.s.reconcile()
        self.s.grab_set_limits(self.token, {1: 8}, "123")
        self.s.reconcile()
        self.assertEqual(self.counts()[pid], 2)
        backup = Path(self.tmp.name) / "backup.sqlite3"
        self.s.backup(backup)
        self.s.restore(backup)
        self.token = self.s.grab_unlock("test password")
        self.assertEqual(self.s.grab_limits(self.token), {"1": 8})
        self.s.close()
        self.s = Store(self.path, clock=lambda: self.now)
        self.s.reconcile()
        self.assertEqual(self.counts()[pid], 2)
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(self.counts()[pid], 10)

    def test_days_off_and_zero_limits_pause(self):
        self.pool("Work", 5, 2)
        self.s.grab_set_limits(self.token, {1: 2}, "123")
        self.s.save_days_off(
            self.s.today().isoformat(), self.s.today().isoformat(), [1], "Off", "123"
        )
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 0)
        self.s.grab_set_limits(self.token, {1: 0}, "123")
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 0)
        self.s.grab_set_limits(self.token, {1: 2}, "123")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 2)

    def test_combined_shortage_warning_and_earlier_deadline_precedence(self):
        first = self.pool("Urgent", 2, 1)
        later = self.pool("Later", 3, 2)
        self.s.grab_set_limits(self.token, {1: 2}, "123")
        self.assertIn(
            "shared slots", self.s.grab_capacity(self.token, later)["warning"]
        )
        self.s.reconcile()
        self.assertEqual(self.counts(), {first: 2})
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(self.counts()[later], 2)
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(self.counts()[later], 3)

    def test_future_pool_stays_unissued_until_start_and_does_not_replace_active(self):
        first = self.pool("Current", 10, 2)
        start = (self.s.today() + timedelta(days=2)).isoformat()
        future = self.s.grab_create(
            self.token, "Future", start, "DAYS", {1: 9}, "123", target_days=1
        )
        self.s.grab_save_item(
            self.token, future, "Future job", "Do work", "SGT", "Smith", "123"
        )
        self.s.grab_activate(self.token, future, "123")
        self.s.grab_set_limits(self.token, {1: 2}, "123")
        self.s.reconcile()
        self.assertNotIn(future, self.counts())
        self.assertEqual(self.s._grab_pool(first)["status"], "ACTIVE")
        self.assertEqual(self.s.grab_limits(self.token), {"1": 2})

    def test_populated_v4_upgrade_and_v4_restore_preserve_records(self):
        import sqlite3

        pid = self.pool("Legacy", 20, 7)
        self.s.reconcile()
        tables = [
            "grab_pools",
            "grab_items",
            "grab_issues",
            "grab_runs",
            "grab_audit",
            "occurrences",
            "events",
        ]
        before = {
            t: [tuple(r) for r in self.s.db.execute("SELECT * FROM " + t)]
            for t in tables
        }
        backup = Path(self.tmp.name) / "v4.sqlite3"
        self.s.backup(backup)
        with sqlite3.connect(backup) as c:
            c.execute('DELETE FROM settings WHERE key="grab_daily_limits"')
            c.execute(
                "CREATE UNIQUE INDEX grab_one_active ON grab_pools(status) WHERE status='ACTIVE'"
            )
            c.execute("PRAGMA user_version=4")
        self.s.restore(backup)
        self.token = self.s.grab_unlock("test password")
        self.assertEqual(self.s.grab_limits(self.token), {"1": 2, "2": 2, "3": 10})
        for t in tables:
            if t == "events":  # restore adds its own immutable event
                after = [
                    tuple(r)
                    for r in self.s.db.execute("SELECT * FROM events ORDER BY id")
                ][:-1]
            else:
                after = [tuple(r) for r in self.s.db.execute("SELECT * FROM " + t)]
            self.assertEqual(after, before[t], t)
        self.assertEqual(self.s.db.execute("PRAGMA user_version").fetchone()[0], 5)
        self.assertEqual(self.s.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.assertTrue(list(Path(self.tmp.name).glob("pre-shared-grab-*.sqlite3")))
        self.pool("Additional", 2, 7)
        self.s.close()
        self.s = Store(self.path, clock=lambda: self.now)
        self.token = self.s.grab_unlock("test password")
        self.assertEqual(
            sum(p["status"] == "ACTIVE" for p in self.s.grab_pools(self.token)), 2
        )

    def test_limit_edit_does_not_move_existing_deadline(self):
        self.s.grab_set_limits(self.token, {1: 1}, "123")
        self.s.save_days_off("2026-11-18", "2026-11-20", [2], "Off", "123")
        pid = self.s.grab_create(
            self.token, "One day", "2026-11-18", "DAYS", {1: 1}, "123", target_days=1
        )
        self.s.grab_save_item(self.token, pid, "Work", "Work", "SGT", "Smith", "123")
        self.s.grab_activate(self.token, pid, "123")
        self.now += timedelta(days=1)
        self.assertTrue(self.s.grab_capacity(self.token, pid)["overdue"])
        self.s.grab_set_limits(self.token, {1: 1, 2: 1}, "123")
        self.assertEqual(self.s._grab_pool(pid)["end"], "2026-11-18")
        self.assertTrue(self.s.grab_capacity(self.token, pid)["overdue"])
        self.s.grab_configure(
            self.token, pid, self.s.grab_limits(self.token), False, "123", target_days=1
        )
        self.assertEqual(self.s._grab_pool(pid)["end"], "2026-11-18")

    def test_retired_shift_does_not_block_pool_creation_or_edit(self):
        pid = self.pool("Existing", 2, 7)
        self.s.grab_set_limits(self.token, {1: 2, 2: 3}, "123")
        self.s.save_shift_plan(
            [s for s in self.s.shifts() if s["id"] != 2], {2: 1}, "123", "Retire"
        )
        self.now += timedelta(days=1)
        self.s.reconcile()
        limits = self.s.grab_limits(self.token)
        self.assertNotIn("2", limits)
        self.assertEqual(limits["1"], 2)
        self.s.grab_configure(self.token, pid, limits, False, "123")
        new = self.s.grab_create(
            self.token,
            "New",
            self.s.today().isoformat(),
            "DAYS",
            limits,
            "123",
            target_days=10,
        )
        self.assertIsNotNone(new)

    def test_pool_created_before_limits_still_excludes_days_off(self):
        self.s.save_days_off("2026-11-18", "2026-11-18", [1, 2, 3], "Holiday", "123")
        pid = self.s.grab_create(
            self.token, "Setup", "2026-11-18", "DAYS", {}, "123", target_days=2
        )
        self.assertEqual(self.s._grab_pool(pid)["end"], "2026-11-20")
        self.assertEqual(self.s.grab_limits(self.token), {})

    def test_on_time_monthly_reset_preserves_original_month_anchor(self):
        self.now = datetime(2027, 1, 31, 8, tzinfo=timezone.utc)
        pid = self.s.grab_create(
            self.token, "Month end", "2027-01-31", "MONTH", {1: 1}, "123", repeat=True
        )
        self.s.grab_save_item(
            self.token, pid, "Inspect", "Inspect", "SGT", "Smith", "123"
        )
        self.s.grab_activate(self.token, pid, "123")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.s.complete(o["id"], "123", o["version"])
        self.now = datetime(2027, 2, 28, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(self.s.grab_pools(self.token)[0]["end"], "2027-03-30")
