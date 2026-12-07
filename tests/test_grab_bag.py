import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone, timedelta
from shop_tasks.core import Store


class GrabBagWorkflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "db.sqlite3"
        self.now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
        self.s = Store(self.path, clock=lambda: self.now)
        self.token = self.s.grab_setup("long password")

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def pool(self, n=20, quotas=None, duration="WEEK"):
        pid = self.s.grab_create(
            self.token,
            "Shop jobs",
            self.s.today().isoformat(),
            duration,
            quotas or {1: 2, 2: 2, 3: 10},
            "00123",
        )
        for i in range(n):
            self.s.grab_save_item(
                self.token,
                pid,
                f"Private job {i}",
                f"Do job {i}",
                "SGT",
                "Smith",
                "00123",
            )
        return pid

    def test_delete_issued_pool_keeps_work_and_stops_reset(self):
        pid = self.pool(100)
        self.s.grab_configure(self.token, pid, {1: 2, 2: 2, 3: 10}, True, "00123")
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        before = self.s.occurrences()
        self.s.grab_retire(self.token, pid, "00123", delete=True)
        self.assertEqual(self.s.grab_pools(self.token), [])
        self.assertEqual(self.s.grab_pools(self.token, include_archived=True), [])
        self.assertEqual(self.s.occurrences(), before)
        o = next(o for o in before if o["data"]["shifts"] == [1])
        self.s.complete(o["id"], "00123", o["version"])
        self.now += timedelta(days=10)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), len(before))
        self.assertEqual(self.s.db.execute("PRAGMA foreign_key_check").fetchall(), [])
        self.s.close()
        self.s = Store(self.path, clock=lambda: self.now)
        self.token = self.s.grab_unlock("long password")
        self.assertEqual(self.s.grab_pools(self.token), [])

    def test_archive_and_delete_draft_authorization(self):
        pid = self.pool(2)
        with self.assertRaises(ValueError):
            self.s.grab_retire("invalid", pid, "00123")
        with self.assertRaises(ValueError):
            self.s.grab_retire(self.token, pid, "")
        self.assertEqual(len(self.s.grab_pools(self.token)), 1)
        self.s.grab_retire(self.token, pid, "00123")
        self.assertEqual(self.s.grab_pools(self.token), [])
        archived = self.s.grab_pools(self.token, include_archived=True)
        self.assertEqual(archived[0]["lifecycle"], "ARCHIVED")
        self.assertEqual(len(self.s.grab_items(self.token, pid)), 2)
        self.s.grab_retire(self.token, pid, "00123", delete=True)
        self.assertEqual(self.s.grab_pools(self.token, include_archived=True), [])

    def test_password_and_private_data(self):
        pid = self.pool()
        with self.assertRaises(ValueError):
            self.s.grab_unlock("wrong")
        with self.assertRaises(ValueError):
            self.s.grab_pools("bad token")
        self.assertEqual(self.s.templates(), [])
        self.assertEqual(self.s.occurrences(), [])
        self.assertNotIn("Private job", str(self.s.history()))
        self.assertNotIn("long password", self.path.read_bytes().decode("latin1"))
        self.s.grab_lock()
        with self.assertRaises(ValueError):
            self.s.grab_activate(self.token, pid, "00123")
        self.token = self.s.grab_unlock("long password")
        self.s.grab_change_password(self.token, "long password", "new password")
        with self.assertRaises(ValueError):
            self.s.grab_unlock("long password")
        self.assertTrue(self.s.grab_unlock("new password"))

    def test_daily_draw_restart_and_completion(self):
        pid = self.pool(100)
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        rows = self.s.occurrences()
        self.assertEqual(len(rows), 14)
        self.assertEqual(
            [sum(o["data"]["shifts"] == [sid] for o in rows) for sid in [1, 2, 3]],
            [2, 2, 10],
        )
        self.assertTrue(all(not o["data"]["transfer"] for o in rows))
        self.assertEqual(self.s.templates(), [])
        o = next(o for o in rows if o["data"]["shifts"] == [1])
        self.s.complete(o["id"], "00123", o["version"])
        self.s.close()
        self.s = Store(self.path, clock=lambda: self.now)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 14)
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 28)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 28)
        self.assertEqual(self.s.get(o["id"])["state"], "COMPLETED")
        self.assertTrue(
            any(
                x["id"] != o["id"]
                for x in self.s.checklist(self.s.today().isoformat(), 1)
            )
        )

    def test_expiry_copy_and_offline_gap(self):
        pid = self.pool(30, {1: 1})
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        self.now += timedelta(days=5)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 2)
        self.now += timedelta(days=2)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 3)
        self.assertEqual(self.s._grab_pool(pid)["status"], "ACTIVE")
        new = self.s.grab_create(
            self.token,
            "Next week",
            self.s.today().isoformat(),
            "WEEK",
            {1: 1},
            "00123",
            copy_from=pid,
        )
        self.assertEqual(len(self.s.grab_items(self.token, new)), 30)
        self.assertEqual(self.s.grab_capacity(self.token, new)["available"], 27)
        self.s.grab_activate(self.token, new, "00123")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 3)

    def test_month_end_and_draft_edit(self):
        self.now = datetime(2027, 1, 31, 8, tzinfo=timezone.utc)
        pid = self.pool(1, {1: 1}, "MONTH")
        pool = self.s.grab_pools(self.token)[0]
        self.assertEqual(pool["end"], "2027-02-27")
        item = self.s.grab_items(self.token, pid)[0]
        self.s.grab_save_item(
            self.token,
            pid,
            "Updated",
            "Updated goal",
            "AIRMAN",
            "Jones",
            "00123",
            item["id"],
        )
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        self.assertEqual(self.s.occurrences()[0]["data"]["title"], "GRAB BAG: Updated")
        with self.assertRaises(ValueError):
            self.s.grab_remove_item(self.token, item["id"], "00123")

    def test_restore_locks_and_preserves_pool(self):
        self.pool(2)
        backup = Path(self.tmp.name) / "backup.sqlite3"
        self.s.backup(backup)
        self.s.restore(backup)
        with self.assertRaises(ValueError):
            self.s.grab_pools(self.token)
        self.token = self.s.grab_unlock("long password")
        self.assertEqual(len(self.s.grab_pools(self.token)), 1)

    def test_automatic_reset_toggle_and_open_work(self):
        pid = self.pool(3, {1: 1})
        self.s.grab_configure(self.token, pid, {1: 1}, True, "00123")
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.now += timedelta(days=6)
        self.s.reconcile()
        self.assertEqual(len(self.s.grab_pools(self.token)), 1)
        self.assertEqual(len(self.s.occurrences()), 3)
        for o in self.s.occurrences():
            self.s.complete(o["id"], "00123", o["version"])
        self.now += timedelta(days=1)
        self.s.reconcile()
        pools = self.s.grab_pools(self.token)
        self.assertEqual(len(pools), 2)
        self.assertEqual(pools[0]["status"], "ACTIVE")
        self.s.grab_configure(self.token, pools[0]["id"], {1: 1}, False, "00123")
        self.now += timedelta(days=7)
        self.s.reconcile()
        self.assertEqual(len(self.s.grab_pools(self.token)), 2)
        self.assertEqual(pools[0]["status"], "ACTIVE")

    def test_short_supply_and_new_pool_cannot_double_issue(self):
        pid = self.pool(3)
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        other = self.pool(10)
        self.s.grab_activate(self.token, other, "00123")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)

    def test_retired_shift_ignored_for_new_draws(self):
        pid = self.pool(10, {1: 1, 2: 1})
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        self.s.save_shift_plan(
            [s for s in self.s.shifts() if s["id"] != 2], {2: 1}, "00123", "Retired"
        )
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 3)
        self.assertEqual(self.s.occurrences()[-1]["data"]["shifts"], [1])
        self.assertEqual(self.s.grab_capacity(self.token, pid)["daily"], 1)

    def test_capacity_respects_global_daily_batch(self):
        pid = self.pool(2, {1: 1})
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        other = self.pool(10, {1: 1})
        self.assertEqual(self.s.grab_capacity(self.token, other)["days"], 6)

    def test_failed_draw_rolls_back_and_can_retry(self):
        from unittest.mock import patch

        pid = self.pool(20, {1: 2})
        self.s.grab_activate(self.token, pid, "00123")
        original = self.s.insert_occ
        calls = []

        def fail(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("disk failure")
            return original(*args, **kwargs)

        with patch.object(self.s, "insert_occ", side_effect=fail):
            with self.assertRaises(RuntimeError):
                self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 0)
        self.assertEqual(
            self.s.db.execute("SELECT COUNT(*) FROM grab_runs").fetchone()[0], 0
        )
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 2)

    def test_reopen_cannot_duplicate_open_task_after_reset(self):
        pid = self.pool(1, {1: 1})
        self.s.grab_configure(self.token, pid, {1: 1}, True, "00123")
        self.s.grab_activate(self.token, pid, "00123")
        self.s.reconcile()
        old = self.s.occurrences()[0]
        self.s.complete(old["id"], "00123", old["version"])
        self.now += timedelta(days=7)
        self.s.reconcile()
        with self.assertRaises(ValueError):
            self.s.change_state(old["id"], "IN_PROGRESS", "00123", "Reopen", "Inspect")
        self.assertEqual(self.s.get(old["id"])["state"], "COMPLETED")

    def test_legacy_restore_initializes_private_schema(self):
        import sqlite3

        backup = Path(self.tmp.name) / "old.sqlite3"
        self.s.backup(backup)
        with sqlite3.connect(backup) as c:
            for table in [
                "grab_runs",
                "grab_issues",
                "grab_items",
                "grab_pools",
                "grab_audit",
                "work_days_off",
            ]:
                c.execute("DROP TABLE " + table)
            c.execute("DELETE FROM settings WHERE key='grab_password'")
            c.execute("PRAGMA user_version=1")
        self.s.restore(backup)
        self.assertIsNone(self.s.setting("grab_password"))
        token = self.s.grab_setup("restored password")
        self.assertEqual(self.s.grab_pools(token), [])

    def test_schema_upgrade_has_new_version(self):
        self.assertEqual(self.s.db.execute("PRAGMA user_version").fetchone()[0], 5)
