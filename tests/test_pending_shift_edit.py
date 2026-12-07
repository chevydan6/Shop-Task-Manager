import os, tempfile, unittest, json

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from datetime import datetime, timezone, timedelta
from unittest.mock import patch
from PySide6.QtWidgets import QApplication
from shop_tasks.core import Store
from shop_tasks.ui import Window


class PendingShiftEdit(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
        self.s = Store(Path(self.tmp.name) / "db.sqlite3", clock=lambda: self.now)

    def tearDown(self):
        self.s.close()
        self.tmp.cleanup()

    def test_correct_pending_times_preserves_other_edits_and_history(self):
        entries = [dict(e, start=480) if e["id"] == 1 else e for e in self.s.shifts()]
        self.s.save_shift_plan(entries, {}, "00123", "Correct day")
        first = self.s.setting("pending_plan")
        entries = [
            dict(e, start=960) if e["id"] == 2 else e for e in self.s.editable_shifts()
        ]
        self.s.save_shift_plan(entries, {}, "00123", "Correct swing")
        plan = json.loads(self.s.setting("pending_plan"))
        self.assertEqual([e["start"] for e in plan["entries"]], [480, 960, 1380])
        self.assertEqual(plan["effective"], json.loads(first)["effective"])
        self.assertEqual(self.s.shifts()[0]["start"], 420)
        self.assertEqual(
            len([e for e in self.s.history() if e["kind"] == "SHIFT_PLAN_CREATED"]), 1
        )
        self.assertEqual(
            len([e for e in self.s.history() if e["kind"] == "SHIFT_PLAN_UPDATED"]), 1
        )
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual([e["start"] for e in self.s.shifts()], [480, 960, 1380])

    def test_pending_retirement_survives_time_edit_and_chained_retirement(self):
        entries = [e for e in self.s.shifts() if e["id"] != 1]
        self.s.save_shift_plan(entries, {1: 2}, "00123", "Retire day")
        entries = [
            dict(e, start=1000) if e["id"] == 2 else e for e in self.s.editable_shifts()
        ]
        self.s.save_shift_plan(entries, {}, "00123", "Correct swing")
        self.assertEqual(
            json.loads(self.s.setting("pending_plan"))["replacements"], {"1": 2}
        )
        entries = [e for e in self.s.editable_shifts() if e["id"] != 2]
        self.s.save_shift_plan(entries, {2: 3}, "00123", "Retire swing")
        self.assertEqual(
            json.loads(self.s.setting("pending_plan"))["replacements"], {"1": 3, "2": 3}
        )

    def test_ui_edits_pending_values_and_new_shifts_keep_distinct_ids(self):
        self.s.save_shift_plan(
            [dict(e, start=480) if e["id"] == 1 else e for e in self.s.shifts()],
            {},
            "00123",
            "day",
        )
        w = Window(self.s)
        with patch.object(
            w, "shift_values", return_value=("Swing Shift", 960)
        ) as values, patch(
            "shop_tasks.ui.QInputDialog.getText",
            side_effect=[("00123", True), ("swing", True)],
        ):
            w._shift_save(2)
        self.assertEqual(
            [e["start"] for e in self.s.editable_shifts()], [480, 960, 1380]
        )
        for name, minute in [("Extra A", 100), ("Extra B", 200)]:
            with patch.object(w, "shift_values", return_value=(name, minute)), patch(
                "shop_tasks.ui.QInputDialog.getText",
                side_effect=[("00123", True), ("add", True)],
            ):
                w._shift_save()
        entries = self.s.editable_shifts()
        self.assertEqual(len({e["id"] for e in entries}), 5)
        self.assertIn("Pending", w.settings_label.text())
        w.close()

    def test_invalid_pending_edit_keeps_saved_plan(self):
        self.s.save_shift_plan(self.s.shifts(), {}, "00123", "first")
        before = self.s.setting("pending_plan")
        with self.assertRaises(ValueError):
            self.s.save_shift_plan(
                [dict(e, start=420) for e in self.s.shifts()], {}, "00123", "bad"
            )
        self.assertEqual(self.s.setting("pending_plan"), before)

    def test_pending_edits_survive_restart(self):
        self.s.save_shift_plan(self.s.shifts(), {}, "00123", "initial")
        entries = [
            dict(e, start=500) if e["id"] == 1 else e for e in self.s.editable_shifts()
        ]
        self.s.save_shift_plan(entries, {}, "00123", "correction")
        path = self.s.path
        self.s.close()
        self.s = Store(path, clock=lambda: self.now)
        self.assertEqual(self.s.editable_shifts()[0]["start"], 500)
        self.assertEqual(self.s.shifts()[0]["start"], 420)
        self.now += timedelta(days=1)
        self.s.reconcile()
        self.assertEqual(self.s.shifts()[0]["start"], 500)

    def test_form_open_across_midnight_cannot_overwrite_applied_plan(self):
        self.s.save_shift_plan(self.s.shifts(), {}, "00123", "initial")
        expected = self.s.setting("pending_plan")
        entries = self.s.editable_shifts()
        self.now += timedelta(days=1)
        with self.assertRaisesRegex(ValueError, "form was open"):
            self.s.save_shift_plan(
                entries, {}, "00123", "stale", expected_plan=expected
            )
        self.assertFalse(self.s.setting("pending_plan"))
