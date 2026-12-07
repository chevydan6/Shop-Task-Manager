import csv, tempfile, unittest
from pathlib import Path
from datetime import datetime, timezone
from shop_tasks.core import Store


class GrabCSV(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.folder = Path(self.tmp.name)
        self.s = Store(
            self.folder / "db.sqlite3",
            clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc),
        )
        self.token = self.s.grab_setup("test password")
        self.pid = self.s.grab_create(
            self.token, "Pool", "2026-11-18", "WEEK", {1: 2}, "00123"
        )

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def sheet(self, rows, delimiter=","):
        path = self.folder / "jobs.csv"
        with path.open("w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f, delimiter=delimiter)
            w.writerow(
                ["Task title", "GOAL / Instructions", "Directed by", "Director name"]
            )
            w.writerows(rows)
        return path

    def test_template_import_export_roundtrip(self):
        template = self.folder / "template.csv"
        self.s.grab_csv_template(self.token, template)
        with template.open(encoding="utf-8-sig") as source:
            self.assertEqual(len(list(csv.reader(source))), 1)
        path = self.sheet(
            [
                ["Inspect cabinet", "Line one, tools\nLine two 日本語", "SGT", "Smith"],
                ["Clean floor", "Mop floor", "AIRMAN", "Jones"],
            ]
        )
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertEqual(preview["errors"], [])
        self.assertEqual(len(preview["rows"]), 2)
        result = self.s.grab_import_rows(self.token, self.pid, preview["rows"], "00017")
        self.assertEqual(result["added"], 2)
        out = self.folder / "export.csv"
        self.s.grab_csv_export(self.token, self.pid, out)
        second = self.s.grab_create(
            self.token, "Other", "2026-11-18", "WEEK", {1: 2}, "00123"
        )
        preview = self.s.grab_csv_preview(self.token, second, out)
        self.s.grab_import_rows(self.token, second, preview["rows"], "00123")
        self.assertEqual(
            self.s.grab_items(self.token, second)[0]["objective"],
            "Line one, tools\nLine two 日本語",
        )
        self.assertEqual(self.s.history(), [])

    def test_duplicate_and_different_instructions_preview(self):
        path = self.sheet(
            [
                ["Inspect", "Check it", "SGT", "Smith"],
                ["Inspect", "Check it", "SGT", "Smith"],
            ]
        )
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertEqual(len(preview["rows"]), 1)
        self.assertEqual(preview["skipped"], 1)
        self.s.grab_import_rows(self.token, self.pid, preview["rows"], "00123")
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertEqual(preview["rows"], [])
        self.assertEqual(preview["skipped"], 2)
        path = self.sheet([["Inspect", "Different work", "SGT", "Smith"]])
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertEqual(preview["errors"], [])
        self.assertEqual(len(preview["rows"]), 1)

    def test_invalid_batch_is_atomic(self):
        rows = [
            dict(
                title="Valid",
                objective="Work",
                director_type="SGT",
                director_name="Smith",
            ),
            dict(title="Bad", objective="", director_type="SGT", director_name="Smith"),
        ]
        with self.assertRaises(ValueError):
            self.s.grab_import_rows(self.token, self.pid, rows, "00123")
        self.assertEqual(self.s.grab_items(self.token, self.pid), [])
        preview = self.s.grab_csv_preview(
            self.token, self.pid, self.sheet([["Job", "", "SGT", "Smith"]])
        )
        self.assertIn("Row 2", preview["errors"][0])

    def test_formula_safe_roundtrip(self):
        for title in ["=1+2", "+SUM(A1)", "@test", "'literal"]:
            self.s.grab_save_item(
                self.token, self.pid, title, "=CMD()", "SGT", "-Jones", "00123"
            )
        path = self.folder / "safe.csv"
        self.s.grab_csv_export(self.token, self.pid, path)
        with path.open(encoding="utf-8-sig") as f:
            rows = list(csv.reader(f))
        self.assertTrue(all(row[0].startswith("'") for row in rows[1:]))
        other = self.s.grab_create(
            self.token, "Other", "2026-11-18", "WEEK", {1: 2}, "00123"
        )
        preview = self.s.grab_csv_preview(self.token, other, path)
        self.assertEqual(
            [r["title"] for r in preview["rows"]],
            ["=1+2", "+SUM(A1)", "@test", "'literal"],
        )

    def test_lock_and_closed_pool_guard(self):
        path = self.sheet([["Job", "Work", "SGT", "Smith"]])
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.s.grab_lock()
        with self.assertRaises(ValueError):
            self.s.grab_import_rows(self.token, self.pid, preview["rows"], "00123")
        with self.assertRaises(ValueError):
            self.s.grab_csv_export(self.token, self.pid, self.folder / "no.csv")
        self.assertFalse((self.folder / "no.csv").exists())
        self.token = self.s.grab_unlock("test password")
        self.s.db.execute(
            "UPDATE grab_pools SET status='CLOSED' WHERE id=?", (self.pid,)
        )
        with self.assertRaises(ValueError):
            self.s.grab_import_rows(self.token, self.pid, preview["rows"], "00123")

    def test_semicolon_headers_validation_and_commit_recheck(self):
        path = self.sheet([["Job", "Work", "sgt-directed", "Smith"]], ";")
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertFalse(preview["errors"])
        self.s.grab_save_item(
            self.token, self.pid, "Job", "Work", "SGT", "Smith", "00123"
        )
        result = self.s.grab_import_rows(self.token, self.pid, preview["rows"], "00123")
        self.assertEqual(result, {"added": 0, "skipped": 1})
        path.write_text("Wrong,Columns\nOne,Two\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            self.s.grab_csv_preview(self.token, self.pid, path)

    def test_utf16_tab_and_limits(self):
        path = self.folder / "utf16.csv"
        path.write_text(
            "Task title\tGOAL / Instructions\tDirected by\tDirector name\nJob\tWork\tAIRMAN\tJones\n",
            encoding="utf-16",
        )
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertEqual(len(preview["rows"]), 1)
        path.write_bytes(b"x" * (10 * 1024 * 1024 + 1))
        with self.assertRaisesRegex(ValueError, "10 MB"):
            self.s.grab_csv_preview(self.token, self.pid, path)
        with self.assertRaisesRegex(ValueError, "5000"):
            self.s.grab_import_rows(self.token, self.pid, [{}] * 5001, "00123")
        self.assertEqual(self.s.grab_items(self.token, self.pid), [])

    def test_audit_failure_rolls_back_all_imports(self):
        from unittest.mock import patch

        rows = [
            dict(
                title="Job " + str(i),
                objective="Work",
                director_type="SGT",
                director_name="Smith",
            )
            for i in range(3)
        ]
        original = self.s._grab_audit
        calls = []

        def fail(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise RuntimeError("write failed")
            return original(*args, **kwargs)

        with patch.object(self.s, "_grab_audit", side_effect=fail):
            with self.assertRaises(RuntimeError):
                self.s.grab_import_rows(self.token, self.pid, rows, "00123")
        self.assertEqual(self.s.grab_items(self.token, self.pid), [])
        self.assertEqual(
            self.s.db.execute(
                "SELECT COUNT(*) FROM grab_audit WHERE action='ITEM_IMPORTED'"
            ).fetchone()[0],
            0,
        )

    def test_every_export_cell_is_quoted_to_protect_spaces(self):
        template = self.folder / "quoted-template.csv"
        self.s.grab_csv_template(self.token, template)
        self.assertEqual(
            template.read_text(encoding="utf-8-sig").splitlines()[0],
            '"Task title","GOAL / Instructions","Directed by","Director name"',
        )
        self.s.grab_save_item(
            self.token,
            self.pid,
            "Clean cabinet",
            "Wipe all shelves",
            "SGT",
            "Sam Smith",
            "00123",
        )
        exported = self.folder / "quoted-jobs.csv"
        self.s.grab_csv_export(self.token, self.pid, exported)
        self.assertEqual(
            exported.read_text(encoding="utf-8-sig").splitlines()[1],
            '"Clean cabinet","Wipe all shelves","SGT","Sam Smith"',
        )

    def test_bulk_same_title_distinct_bin_jobs_and_repeat_import(self):
        path = self.sheet(
            [
                [
                    "De-Co-mingle Parts Bins",
                    f"De-Co-Mingle Bins {n},{n+1}",
                    "SGT",
                    "Smith",
                ]
                for n in range(1, 848)
            ]
        )
        preview = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertEqual(preview["errors"], [])
        self.assertEqual(len(preview["rows"]), 847)
        result = self.s.grab_import_rows(self.token, self.pid, preview["rows"], "00123")
        self.assertEqual(result, {"added": 847, "skipped": 0})
        again = self.s.grab_csv_preview(self.token, self.pid, path)
        self.assertEqual(again, {"rows": [], "errors": [], "skipped": 847})
        self.assertEqual(len(self.s.grab_items(self.token, self.pid)), 847)
