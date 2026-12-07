import unittest, tempfile
from pathlib import Path
from datetime import datetime, timezone
from shop_tasks.core import Store


class Workflow(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "db.sqlite3"
        self.now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
        self.s = Store(self.path, "UTC", lambda: self.now)

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def draft(self, category="DAILY", **kw):
        return dict(
            title="Inspect",
            objective="Inspect tools",
            director_type="SGT",
            director_name="Davis",
            category=category,
            shifts=[1],
            scope="SHARED",
            transfer=False,
            schedule={"mode": "EVERY_DAY"},
            **kw
        )

    def test_daily_signoff_restart(self):
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        self.assertEqual(len(self.s.checklist("2026-11-17", 1)), 1)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        o = self.s.occurrences()[0]
        self.s.complete(o["id"], "Smith", o["version"])
        self.s.close()
        self.s = Store(self.path, clock=lambda: self.now)
        self.assertEqual(self.s.occurrences()[0]["state"], "COMPLETED")
        self.assertEqual(self.s.history()[-1]["actor"], "Smith")

    def test_transfer_and_pinned(self):
        d = self.draft()
        d["transfer"] = True
        self.s.save_task(d, "Admin", start="2026-11-17")
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        self.now = self.now.replace(hour=16)
        self.s.reconcile()
        self.assertEqual(len(self.s.checklist("2026-11-17", 2)), 1)
        self.assertEqual(len(self.s.checklist("2026-11-17", 1)), 1)
        self.assertEqual(sum(e["kind"] == "TRANSFERRED" for e in self.s.history()), 1)

    def test_goal_three_shifts(self):
        d = self.draft("CARRYOVER")
        d["shifts"] = []
        self.s.save_task(d, "Admin")
        o = self.s.occurrences()[0]
        for hour, name, done in [
            (8, "Smith", False),
            (16, "Jones", False),
            (23, "Brown", True),
        ]:
            self.now = self.now.replace(hour=hour)
            self.s.progress(
                o["id"],
                name,
                "Worked",
                "None" if done else "Install hinges",
                done,
                self.s.get(o["id"])["version"],
            )
            self.assertEqual(
                self.s.get(o["id"])["state"], "COMPLETED" if done else "IN_PROGRESS"
            )
        self.assertEqual(sum(e["kind"] == "PROGRESS" for e in self.s.history()), 3)

    def test_short_month_and_weekly(self):
        self.now = datetime(2028, 2, 29, 8, tzinfo=timezone.utc)
        d = self.draft("MONTHLY")
        d["schedule"] = {"mode": "DATES", "days": [30, 31]}
        self.s.save_task(d, "Admin", start="2028-02-01")
        self.s.reconcile()
        self.assertEqual([o["scheduled"] for o in self.s.occurrences()], ["2028-02-29"])
        d = self.draft("WEEKLY")
        d["schedule"] = {"mode": "WEEKDAYS", "days": [1]}
        self.s.save_task(d, "Admin", start="2028-02-21")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 3)

    def test_backup_and_constraints(self):
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        p = Path(self.tmp.name) / "backup.sqlite3"
        self.s.backup(p)
        with self.assertRaises(Exception):
            self.s.db.execute("DELETE FROM events")
        self.s.restore(p)
        self.assertEqual(len(self.s.occurrences()), 1)

    def test_no_blank_signer_and_stale_update(self):
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        with self.assertRaises(ValueError):
            self.s.complete(o["id"], " ", o["version"])
        self.s.progress(o["id"], "Smith", "work", "more", False, o["version"])
        with self.assertRaises(ValueError):
            self.s.complete(o["id"], "Jones", o["version"])

    def test_future_preview_and_historical_state(self):
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.now = self.now.replace(hour=9)
        self.s.complete(o["id"], "Smith", o["version"])
        self.assertEqual(
            self.s.as_of(o, datetime(2026, 11, 17, 8, 30, tzinfo=timezone.utc))[
                "state"
            ],
            "OPEN",
        )
        self.assertEqual(self.s.as_of(o, self.now)["state"], "COMPLETED")
        count = len(self.s.occurrences())
        self.assertTrue(self.s.preview("2026-11-18"))
        self.assertEqual(len(self.s.occurrences()), count)

    def test_correction_and_reopen(self):
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.s.progress(o["id"], "Smith", "Got hinges", "Install", False, o["version"])
        event = self.s.history()[-1]
        self.s.correct(event["id"], "Brown", "Typo", {"remaining": "Align"})
        self.assertEqual(self.s.get(o["id"])["remaining"], "Align")
        self.s.change_state(o["id"], "IN_PROGRESS", "Brown", "More damage", "Paint")
        self.s.correct(
            next(
                e["id"] for e in reversed(self.s.history()) if e["kind"] == "CORRECTED"
            ),
            "Brown",
            "Typo again",
            {"remaining": "Align better"},
        )
        self.assertEqual(self.s.get(o["id"])["remaining"], "Paint")

    def test_scheduled_shift_change(self):
        self.s.save_shift_plan(
            [
                {"id": 1, "name": "Morning", "start": 360},
                {"id": 2, "name": "Late", "start": 840},
            ],
            {3: 2},
            "Admin",
            "New shifts",
        )
        self.assertEqual(self.s.shifts()[0]["name"], "Day Shift")
        self.now = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(self.s.shifts()[0]["name"], "Morning")
        self.assertEqual(len(self.s.shifts()), 2)

    def test_process_interruption_preserves_only_committed(self):
        import subprocess, sys

        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.s.complete(o["id"], "Smith", o["version"])
        self.s.close()
        subprocess.run(
            [
                sys.executable,
                "-c",
                "import sqlite3,os,sys;c=sqlite3.connect(sys.argv[1]);c.execute('BEGIN IMMEDIATE');c.execute(\"UPDATE occurrences SET state='OPEN'\");os._exit(7)",
                str(self.path),
            ],
            check=False,
        )
        self.s = Store(self.path, clock=lambda: self.now)
        self.assertEqual(self.s.get(o["id"])["state"], "COMPLETED")

    def test_revision_preserves_old_occurrence(self):
        tid = self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        d = self.draft()
        d["title"] = "New instruction"
        self.s.save_task(d, "Admin", task_id=tid)
        self.now = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(
            [o["data"]["title"] for o in self.s.occurrences()],
            ["Inspect", "New instruction"],
        )

    def test_two_retirements_and_reopen(self):
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.s.complete(o["id"], "Smith", o["version"])
        self.s.save_shift_plan(
            [
                {"id": 2, "name": "Swing", "start": 420},
                {"id": 3, "name": "Night", "start": 900},
            ],
            {1: 2},
            "Admin",
            "Retire day",
        )
        self.now = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.s.save_shift_plan(
            [{"id": 3, "name": "Only", "start": 420}], {2: 3}, "Admin", "Retire swing"
        )
        self.now = datetime(2026, 11, 19, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 3)
        self.assertEqual(self.s.occurrences()[-1]["data"]["shifts"], [3])
        self.s.change_state(o["id"], "IN_PROGRESS", "Smith", "Recheck", "Inspect")
        self.assertEqual(self.s.get(o["id"])["data"]["shifts"], [3])

    def test_offline_plan_preserves_transfers(self):
        d = self.draft()
        d["transfer"] = True
        self.s.save_task(d, "Admin", start="2026-11-17")
        self.s.reconcile()
        self.s.save_shift_plan(
            [
                {"id": 1, "name": "Day", "start": 420},
                {"id": 2, "name": "Swing", "start": 900},
                {"id": 3, "name": "Night", "start": 1380},
            ],
            {},
            "Admin",
            "Rename",
        )
        self.now = datetime(2026, 11, 18, 16, tzinfo=timezone.utc)
        self.s.reconcile()
        first = self.s.occurrences()[0]
        transfers = [
            e
            for e in self.s.history()
            if e["kind"] == "TRANSFERRED" and e["occurrence_id"] == first["id"]
        ]
        self.assertEqual(
            len(transfers), 5
        )  # Midnight plan cutover creates a transition instance.
        self.assertTrue(
            any(e["effective"].startswith("2026-11-18T00:00") for e in transfers)
        )
        self.assertEqual(first["owner"], 2)

    def test_shared_and_per_shift(self):
        d = self.draft()
        d["shifts"] = [1, 2]
        self.s.save_task(d, "Admin", start="2026-11-17")
        d["scope"] = "PER_SHIFT"
        self.s.save_task(d, "Admin", start="2026-11-17")
        self.s.reconcile()
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 3)

    def test_windows(self):
        d = self.draft("WEEKLY")
        d["schedule"] = {"mode": "WINDOW", "start": 1, "end": 5}
        self.s.save_task(d, "Admin", start="2026-11-16")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.assertTrue(self.s.occurrences()[0]["due"].startswith("2026-11-20"))

    def test_invalid_restore_does_not_modify(self):
        p = Path(self.tmp.name) / "broken.sqlite3"
        p.write_bytes(b"not a database")
        self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        with self.assertRaises(Exception):
            self.s.restore(p)
        self.assertEqual(len(self.s.occurrences()), 1)

    def test_night_shift_and_dst(self):
        self.now = datetime(2026, 11, 18, 1, tzinfo=timezone.utc)
        sh = self.s.instance(self.now)
        self.assertEqual((sh["id"], sh["date"]), (3, "2026-11-17"))
        self.assertEqual(
            self.s.instance(datetime(2026, 11, 18, 7, tzinfo=timezone.utc))["id"], 1
        )
        from zoneinfo import ZoneInfo

        self.s.zone = ZoneInfo("America/New_York")
        for instant in [
            datetime(2026, 3, 8, 7, tzinfo=timezone.utc),
            datetime(2026, 11, 1, 6, tzinfo=timezone.utc),
        ]:
            sh = self.s.instance(instant)
            self.assertLess(
                datetime.fromisoformat(sh["begin"]), datetime.fromisoformat(sh["end"])
            )

    def test_retry_progress_is_idempotent(self):
        d = self.draft("CARRYOVER")
        d["shifts"] = []
        self.s.save_task(d, "Admin")
        o = self.s.occurrences()[0]
        self.s.progress(
            o["id"], "Smith", "Work", "More", False, o["version"], command_id="retry-1"
        )
        self.s.progress(
            o["id"], "Smith", "Work", "More", False, o["version"], command_id="retry-1"
        )
        self.assertEqual(sum(e["kind"] == "PROGRESS" for e in self.s.history()), 1)

    def test_single_shifter_one_task_stays_on_original_shift(self):
        d = self.draft("SINGLE_SHIFTER")
        d["scope"] = "SHARED"
        self.s.save_task(d, "Admin")
        oid = self.s.occurrences()[0]["id"]
        self.s.reconcile()
        self.assertEqual(len(self.s.checklist("2026-11-17", 1)), 1)
        self.now = datetime(2026, 11, 17, 16, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertFalse(self.s.checklist("2026-11-17", 2))
        with self.assertRaises(ValueError):
            self.s.complete(oid, "Jones", self.s.get(oid)["version"])
        with self.assertRaises(ValueError):
            self.s.progress(
                oid, "Jones", "Work", "More", False, self.s.get(oid)["version"]
            )
        self.now = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.assertEqual(self.s.checklist("2026-11-18", 1)[0]["id"], oid)
        self.s.progress(
            oid, "Smith", "Started", "More", False, self.s.get(oid)["version"]
        )
        self.s.close()
        self.s = Store(self.path, clock=lambda: self.now)
        self.assertEqual(self.s.get(oid)["remaining"], "More")
        self.s.complete(oid, "Brown", self.s.get(oid)["version"])
        self.now = datetime(2026, 11, 19, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.assertFalse(self.s.checklist("2026-11-19", 1))
        self.assertFalse(any(e["kind"] == "TRANSFERRED" for e in self.s.history()))
        self.assertEqual(
            self.s.report("Monthly completion", "2026-11", self.now)["rows"], []
        )

    def test_single_shifter_rejects_multiple_shifts_or_transfer(self):
        d = self.draft("SINGLE_SHIFTER")
        d["shifts"] = [1, 2]
        with self.assertRaises(ValueError):
            self.s.save_task(d, "Admin")
        d["shifts"] = [1]
        d["transfer"] = True
        with self.assertRaises(ValueError):
            self.s.save_task(d, "Admin")
        self.assertEqual(self.s.occurrences(), [])

    def test_single_shifter_created_during_overnight_shift(self):
        self.now = datetime(2026, 11, 18, 1, tzinfo=timezone.utc)
        d = self.draft("SINGLE_SHIFTER")
        d["shifts"] = [3]
        self.s.save_task(d, "Admin")
        self.s.reconcile()
        shift = self.s.instance(self.now)
        self.assertEqual(shift["date"], "2026-11-17")
        self.assertEqual(len(self.s.checklist(shift["date"], 3)), 1)

    def test_all_shifts_shows_each_occurrence_once_without_changing_permissions(self):
        for sid in (1, 2, 3):
            d = self.draft("SINGLE_SHIFTER")
            d["shifts"] = [sid]
            self.s.save_task(d, "Admin")
        shared = self.draft()
        shared["shifts"] = [1, 2, 3]
        self.s.save_task(shared, "Admin", start="2026-11-17")
        self.s.reconcile()
        rows = self.s.checklist("2026-11-17", None)
        self.assertEqual(len(rows), 4)
        self.assertEqual(len({o["id"] for o in rows}), 4)
        swing = next(
            o
            for o in rows
            if o["data"]["category"] == "SINGLE_SHIFTER" and o["data"]["shifts"] == [2]
        )
        with self.assertRaises(ValueError):
            self.s.complete(swing["id"], "Smith", swing["version"])
        self.s.reconcile()
        self.assertEqual(len(self.s.checklist("2026-11-17", None)), 4)

    def test_monthly_start_changed_to_today_appears_and_pending_edits_do_not_override(
        self,
    ):
        d = self.draft("MONTHLY")
        d["shifts"] = [3]
        d["schedule"] = {"mode": "WINDOW", "start": 1, "end": 31}
        tid = self.s.save_task(d, "Admin", start="2026-12-01")
        self.s.reconcile()
        self.s.save_task(d, "Admin", task_id=tid, start="2026-11-17")
        self.s.reconcile()
        self.assertEqual(self.s.latest(tid)["effective"], "2026-11-17")
        rows = self.s.checklist("2026-11-17", None)
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["data"]["shifts"], [3])
        self.assertEqual(rows[0]["scheduled"], "2026-11-17")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.now = datetime(2026, 12, 1, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 2)
        self.assertTrue(
            any(e["kind"] == "REVISION_SUPERSEDED" for e in self.s.history())
        )

    def test_current_month_window_edit_preserves_existing_occurrence(self):
        d = self.draft("MONTHLY")
        d["schedule"] = {"mode": "WINDOW", "start": 1, "end": 31}
        tid = self.s.save_task(d, "Admin", start="2026-11-01")
        self.s.reconcile()
        o = self.s.occurrences()[0]
        self.s.complete(o["id"], "Smith", o["version"])
        d["title"] = "Updated instructions"
        self.s.save_task(d, "Admin", task_id=tid, start="2026-11-17")
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.assertEqual(self.s.get(o["id"])["state"], "COMPLETED")
        self.assertEqual(self.s.get(o["id"])["data"]["title"], "Inspect")

    def test_weekly_window_started_midweek_and_explicit_future_date(self):
        d = self.draft("WEEKLY")
        d["schedule"] = {"mode": "WINDOW", "start": 1, "end": 5}
        tid = self.s.save_task(d, "Admin", start="2026-11-23")
        self.s.reconcile()
        self.s.save_task(d, "Admin", task_id=tid, start="2026-11-18")
        self.s.reconcile()
        self.assertEqual(self.s.occurrences(), [])
        self.assertEqual(len(self.s.preview("2026-11-18")), 1)
        self.now = datetime(2026, 11, 18, 8, tzinfo=timezone.utc)
        self.s.reconcile()
        self.assertEqual(len(self.s.occurrences()), 1)
        self.assertEqual(self.s.occurrences()[0]["scheduled"], "2026-11-18")

    def test_next_reset_dates_include_existing_schedules_without_writing_records(self):
        weekly = self.draft("WEEKLY")
        weekly["schedule"] = {"mode": "WEEKDAYS", "days": [1, 4]}
        tid_week = self.s.save_task(weekly, "Admin", start="2026-11-16")
        monthly = self.draft("MONTHLY")
        monthly["schedule"] = {"mode": "WINDOW", "start": 1, "end": 31}
        tid_month = self.s.save_task(monthly, "Admin", start="2026-11-17")
        daily = self.s.save_task(self.draft(), "Admin", start="2026-11-17")
        self.s.reconcile()
        before = (len(self.s.occurrences()), len(self.s.history()))
        from datetime import date

        self.assertEqual(self.s.next_reset_date(tid_week), date(2026, 11, 19))
        self.assertEqual(self.s.next_reset_date(tid_month), date(2026, 12, 1))
        self.assertEqual(self.s.next_reset_date(daily), date(2026, 11, 18))
        self.assertEqual((len(self.s.occurrences()), len(self.s.history())), before)

    def test_next_reset_preserves_month_end_anchor_after_first_repeat(self):
        self.now = datetime(2027, 2, 28, 8, tzinfo=timezone.utc)
        monthly = self.draft("MONTHLY")
        monthly["schedule"] = {
            "mode": "DATES",
            "days": [31],
            "based_on_start_date": True,
            "anchor_date": "2027-01-31",
        }
        tid = self.s.save_task(monthly, "Admin", start="2027-01-31")
        self.s.reconcile()
        from datetime import date

        self.assertEqual(self.s.next_reset_date(tid), date(2027, 3, 31))
