import unittest, tempfile
from pathlib import Path
from datetime import datetime, timezone
from shop_tasks.core import Store


class Reports(unittest.TestCase):
    def test_report_cohort_and_safe_csv(self):
        with tempfile.TemporaryDirectory() as d:
            s = Store(
                Path(d) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            for i in range(10):
                s.save_task(
                    dict(
                        title=f"Task {i}",
                        objective="Inspect",
                        director_type="SGT",
                        director_name="Davis",
                        category="DAILY",
                        shifts=[1],
                        scope="SHARED",
                        transfer=False,
                        schedule={"mode": "EVERY_DAY"},
                    ),
                    "Admin",
                    start="2026-11-17",
                )
            s.reconcile()
            for o in s.occurrences()[:6]:
                s.complete(o["id"], "Smith", o["version"])
            for o in s.occurrences()[-2:]:
                s.change_state(o["id"], "CANCELLED", "Smith", "Not required")
            report = s.report("Monthly completion", "2026-11", s.now())
            self.assertEqual(
                (report["completed"], report["cancelled"], report["rate"]), (6, 2, 75.0)
            )
            s.change_state(
                s.occurrences()[0]["id"],
                "IN_PROGRESS",
                "Smith",
                "Recheck",
                "Inspect again",
            )
            self.assertEqual(
                s.report("Monthly completion", "2026-11", s.now())["rate"], 62.5
            )
            path = Path(d) / "report.csv"
            s.export(path, ["Name"], [[" =CMD()"], ["Jones, Smith"]])
            text = path.read_text(encoding="utf-8-sig")
            self.assertIn("' =CMD()", text)
            self.assertIn('"Jones, Smith"', text)
            s.close()
