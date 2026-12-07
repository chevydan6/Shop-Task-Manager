import tempfile, unittest, json
from pathlib import Path
from datetime import datetime, date, timezone, timedelta
from shop_tasks.core import Store


class DaysOff(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
        self.s = Store(Path(self.tmp.name) / "db.sqlite3", clock=lambda: self.now)

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def off(self, day, shifts=(1, 2, 3)):
        self.s.save_days_off(day, day, list(shifts), "Holiday", "00123")

    def task(
        self,
        category="DAILY",
        schedule=None,
        shifts=None,
        scope="PER_SHIFT",
        transfer=False,
    ):
        return dict(
            title="Inspect",
            objective="Inspect tools",
            director_type="SGT",
            director_name="Smith",
            category=category,
            shifts=shifts or [1, 2, 3],
            scope=scope,
            transfer=transfer,
            schedule=schedule or {"mode": "EVERY_DAY"},
        )

    def pool(self, duration="WEEK", repeat=False):
        token = self.s.grab_setup("test password")
        pid = self.s.grab_create(
            token,
            "Pool",
            self.s.today().isoformat(),
            duration,
            {1: 2, 2: 2, 3: 10},
            "00123",
            repeat=repeat,
        )
        for i in range(120):
            self.s.grab_save_item(
                token, pid, "Task " + str(i), "Work", "SGT", "Smith", "00123"
            )
        self.s.grab_activate(token, pid, "00123")
        return token, pid

    def test_daily_skips_selected_shift_and_undo_is_idempotent(self):
        self.off("2026-11-17", [2])
        self.s.save_task(self.task(), "00123")
        self.s.reconcile()
        self.assertEqual(
            [o["data"]["shifts"] for o in self.s.occurrences()], [[1], [3]]
        )
        self.off("2026-11-17", [])
        self.s.reconcile()
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 3)
        self.assertTrue(any(e["kind"] == "DAY_OFF_UPDATED" for e in self.s.history()))

    def test_weekly_window_waits_for_working_day(self):
        self.off("2026-11-17")
        self.s.save_task(
            self.task(
                "WEEKLY", {"mode": "WINDOW", "start": 2, "end": 5}, scope="SHARED"
            ),
            "00123",
        )
        self.s.reconcile()
        self.assertEqual(self.s.occurrences(), [])
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.assertEqual(self.s.occurrences()[0]["scheduled"], "2026-11-18")
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)

    def test_grab_week_extends_for_weekend(self):
        self.s.save_days_off("2026-11-21", "2026-11-22", [1, 2, 3], "Weekend", "00123")
        token, pid = self.pool()
        pool = self.s.grab_pools(token)[0]
        self.assertEqual(pool["end"], "2026-11-25")
        self.assertEqual(self.s.grab_capacity(token, pid)["capacity"], 98)
        self.s.reconcile()
        count = len(self.s.occurrences())
        self.now = datetime(2026, 11, 21, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), count)
        self.now = datetime(2026, 11, 25, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), count + 14)

    def test_partial_shift_off_extends_only_its_allowance(self):
        self.off("2026-11-17", [3])
        token, pid = self.pool()
        self.assertEqual(self.s.grab_pools(token)[0]["end"], "2026-11-24")
        self.assertEqual(self.s.grab_capacity(token, pid)["capacity"], 98)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 4)
        self.now = datetime(2026, 11, 24, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        new = [o for o in self.s.occurrences() if o["scheduled"] == "2026-11-24"]
        self.assertEqual(len(new), 10)
        self.assertTrue(all(o["data"]["shifts"] == [3] for o in new))

    def test_existing_work_retained_and_locked_on_day_off(self):
        self.s.save_task(self.task(shifts=[1]), "00123")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.off("2026-11-17")
        self.assertIn("day off", self.s.work_lock_reason(o).lower())
        with self.assertRaises(ValueError):
            self.s.complete(o["id"], "00123", o["version"])
        self.assertEqual(self.s.get(o["id"])["state"], "OPEN")
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(self.s.work_lock_reason(self.s.get(o["id"])), "")

    def test_transfer_skips_off_shift(self):
        self.off("2026-11-17", [2])
        self.s.save_task(self.task(shifts=[1], scope="SHARED", transfer=True), "00123")
        self.s.reconcile()
        oid = self.s.occurrences()[0]["id"]
        self.now = self.now.replace(hour=16)
        self.s.reconcile()
        self.assertEqual(self.s.get(oid)["owner"], 1)
        self.now = self.now.replace(hour=23)
        self.s.reconcile()
        self.assertEqual(self.s.get(oid)["owner"], 3)
        self.assertFalse(
            any(
                e["kind"] == "TRANSFERRED" and e["data"]["to"]["id"] == 2
                for e in self.s.history()
            )
        )

    def test_month_extension_reset_and_restore(self):
        self.off("2026-11-18")
        token, pid = self.pool("MONTH", True)
        self.assertEqual(self.s.grab_pools(token)[0]["end"], "2026-12-17")
        backup = Path(self.tmp.name) / "backup.sqlite3"
        self.s.backup(backup)
        self.s.restore(backup)
        self.assertFalse(self.s.is_working_day("2026-11-18", 1))
        self.now = datetime(2026, 12, 18, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        token = self.s.grab_unlock("test password")
        pools = self.s.grab_pools(token)
        self.assertEqual(pools[0]["start"], "2026-11-17")
        self.assertEqual(pools[0]["end"], "2026-12-17")
        self.assertTrue(self.s.grab_capacity(token, pid)["overdue"])

    def test_no_past_dates_and_weekend_range(self):
        with self.assertRaises(ValueError):
            self.off("2026-11-16")
        self.s.save_days_off(
            "2026-11-17",
            "2026-11-30",
            [1, 2, 3],
            "Weekend",
            "00123",
            weekends_only=True,
        )
        self.assertFalse(self.s.is_working_day("2026-11-21", 1))
        self.assertTrue(self.s.is_working_day("2026-11-20", 1))

    def test_future_calendar_preview_skips_closure_and_defers_window(self):
        self.off("2026-11-18")
        self.s.save_task(self.task(), "00123")
        self.s.save_task(
            self.task(
                "WEEKLY",
                {"mode": "WINDOW", "start": 3, "end": 5},
                shifts=[1],
                scope="SHARED",
            ),
            "00123",
        )
        self.assertEqual(self.s.preview("2026-11-18"), [])
        preview = self.s.preview("2026-11-19")
        self.assertEqual(len(preview), 4)
        self.assertTrue(all("T" in row["due"] for row in preview))

    def test_fixed_weekly_and_monthly_off_dates_not_counted(self):
        self.off("2026-11-17")
        self.s.save_task(
            self.task("WEEKLY", {"mode": "WEEKDAYS", "days": [2]}), "00123"
        )
        self.s.save_task(self.task("MONTHLY", {"mode": "DATES", "days": [17]}), "00123")
        self.s.reconcile()
        self.assertEqual(self.s.occurrences(), [])

    def test_night_shift_holiday_uses_start_date_after_midnight(self):
        self.off("2026-11-17", [3])
        self.now = datetime(2026, 11, 18, 1, tzinfo=timezone.utc)
        sh = self.s.instance(self.now)
        self.assertEqual(sh["date"], "2026-11-17")
        self.assertFalse(self.s.is_working_day(sh["date"], sh["id"]))

    def test_unmark_today_all_off_allows_first_grab_draw(self):
        self.off("2026-11-17")
        token, pid = self.pool()
        self.s.reconcile()
        self.assertEqual(self.s.occurrences(), [])
        self.off("2026-11-17", [])
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 14)
        self.assertEqual(self.s.grab_pools(token)[0]["end"], "2026-11-23")

    def test_shared_window_retains_shifts_working_later_in_window(self):
        self.off("2026-11-17", [2, 3])
        self.s.save_task(
            self.task(
                "WEEKLY", {"mode": "WINDOW", "start": 2, "end": 5}, scope="SHARED"
            ),
            "00123",
        )
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.assertEqual(o["data"]["shifts"], [1, 2, 3])
        self.assertEqual(o["due"], "2026-11-21T07:00:00.000000+00:00")
        self.now = datetime(2026, 11, 18, 16, tzinfo=timezone.utc)
        self.s.reconcile()
        current = self.s.get(o["id"])
        self.s.complete(o["id"], "00123", current["version"])
        self.assertEqual(self.s.get(o["id"])["state"], "COMPLETED")

    def test_transfer_window_initial_owner_is_first_working_shift(self):
        self.off("2026-11-17", [1])
        self.s.save_task(
            self.task(
                "WEEKLY",
                {"mode": "WINDOW", "start": 2, "end": 5},
                scope="SHARED",
                transfer=True,
            ),
            "00123",
        )
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.assertEqual(o["data"]["shifts"], [1, 2, 3])
        self.assertEqual(o["owner"], 2)

    def test_future_holiday_follows_replacement_shift(self):
        self.off("2026-11-18", [2])
        shifts = [
            dict(s, id=4, name="Replacement swing") if s["id"] == 2 else s
            for s in self.s.shifts()
        ]
        self.s.save_shift_plan(shifts, {2: 4}, "00123", "Replace swing")
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertFalse(self.s.is_working_day("2026-11-18", 4))
        self.assertTrue(
            any(e["kind"] == "DAY_OFF_SHIFT_REASSIGNED" for e in self.s.history())
        )
        original = next(e for e in self.s.history() if e["kind"] == "DAY_OFF_UPDATED")
        self.assertEqual(original["data"]["off_shifts"], [2])
