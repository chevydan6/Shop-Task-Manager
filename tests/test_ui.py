import unittest, tempfile, os
from unittest.mock import patch

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from datetime import datetime, timezone
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication, QDialog, QMessageBox
from shop_tasks.core import Store
from shop_tasks.ui import Window, Editor, WorkDialog


class UIWorkflow(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_create_signoff_and_goal(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            w = Window(s)
            e = Editor(s, w)
            e.title.setText("Daily tools")
            e.goal.setPlainText("Inspect tools")
            e.director.setText("Davis")
            e.name.setText("Admin")
            e.activation.setDate(w.day.date())
            e.save()
            self.assertEqual(e.result(), 1)
            w.refresh()
            self.assertEqual(w.today.rowCount(), 1)
            d = WorkDialog(s, s.occurrences()[0]["id"], w)
            d.name.setText("Smith")
            d.complete()
            self.assertEqual(d.result(), 1)
            self.assertEqual(s.occurrences()[0]["state"], "COMPLETED")
            e = Editor(s, w)
            e.title.setText("Cabinet")
            e.goal.setPlainText("Repair cabinet")
            e.category.setCurrentText("CARRYOVER")
            e.director.setText("Lee")
            e.name.setText("Admin")
            e.save()
            self.assertEqual(e.result(), 1)
            o = s.occurrences()[-1]
            d = WorkDialog(s, o["id"], w)
            d.name.setText("Jones")
            d.accomplished.setPlainText("Got hinges")
            d.remaining.setPlainText("Install")
            self.assertFalse(d.goal_done.isChecked())
            d.progress()
            self.assertEqual(d.result(), 1)
            self.assertEqual(s.get(o["id"])["state"], "IN_PROGRESS")
            w.close()
            s.close()

    def test_three_shifts_goal_through_widgets(self):
        from PySide6.QtWidgets import QPushButton
        from PySide6.QtTest import QTest
        from PySide6.QtCore import Qt

        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 17, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            w = Window(s)
            e = Editor(s, w)
            e.title.setText("Repair cabinet")
            e.goal.setPlainText("Replace hinges")
            e.director.setText("Lee")
            e.category.setCurrentText("CARRYOVER")
            e.name.setText("Admin")
            for sid, checkbox in e.shifts:
                checkbox.setChecked(False)
            e.save()
            self.assertEqual(e.result(), 1)
            oid = s.occurrences()[0]["id"]
            for hour, name, done in [
                (8, "Smith", False),
                (16, "Jones", False),
                (23, "Brown", True),
            ]:
                now[0] = now[0].replace(hour=hour)
                w.go_today()
                d = WorkDialog(s, oid, w)
                d.show()
                self.app.processEvents()
                d.name.setText(name)
                d.accomplished.setPlainText(
                    "Installed hinges" if done else "Worked on cabinet"
                )
                d.remaining.setPlainText("None" if done else "Install hinges")
                self.assertFalse(d.goal_done.isChecked())
                d.goal_done.setChecked(done)
                submit = next(
                    b
                    for b in d.findChildren(QPushButton)
                    if b.text() == "Submit progress"
                )
                QTest.mouseClick(submit, Qt.MouseButton.LeftButton)
                self.app.processEvents()
                self.assertEqual(d.result(), 1, d.error.text())
                self.assertEqual(
                    s.get(oid)["state"], "COMPLETED" if done else "IN_PROGRESS"
                )
            self.assertEqual(
                len([e for e in s.history() if e["kind"] == "PROGRESS"]), 3
            )
            w.close()
            s.close()
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            self.assertEqual(s.get(oid)["state"], "COMPLETED")
            s.close()

    def test_window_editor_preserves_saved_schedule(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(Path(folder) / "db.sqlite3")
            tid = s.save_task(
                dict(
                    title="Weekly",
                    objective="Inspect",
                    director_type="AIRMAN",
                    director_name="Jones",
                    category="WEEKLY",
                    shifts=[1],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "WINDOW", "start": 1, "end": 5},
                ),
                "Admin",
                start="2026-11-16",
            )
            e = Editor(s, template=s.latest(tid))
            self.assertEqual(e.mode.currentData(), "WINDOW")
            e.close()
            s.close()

    def test_weekly_named_days_and_ranges(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(Path(folder) / "db.sqlite3")
            e = Editor(s)
            e.category.setCurrentText("WEEKLY")
            e.mode.setCurrentIndex(e.mode.findData("WEEKDAYS"))
            self.assertEqual(
                [box.text() for box in e.weekday_checks],
                [
                    "Monday",
                    "Tuesday",
                    "Wednesday",
                    "Thursday",
                    "Friday",
                    "Saturday",
                    "Sunday",
                ],
            )
            for box in e.weekday_checks:
                box.setChecked(box.text() in ("Monday", "Tuesday"))
            e.title.setText("Inspect tools")
            e.goal.setPlainText("Inspect tools")
            e.director.setText("Davis")
            e.name.setText("Admin")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            saved = s.templates()[0]
            self.assertEqual(
                saved["data"]["schedule"], {"mode": "WEEKDAYS", "days": [1, 2]}
            )
            restored = Editor(s, template=saved)
            self.assertEqual(
                [b.text() for b in restored.weekday_checks if b.isChecked()],
                ["Monday", "Tuesday"],
            )
            restored.close()
            for end_name, end_number in [("Friday", 5), ("Thursday", 4)]:
                e = Editor(s)
                e.category.setCurrentText("WEEKLY")
                e.mode.setCurrentIndex(e.mode.findData("WINDOW"))
                e.week_start.setCurrentText("Monday")
                e.week_end.setCurrentText(end_name)
                self.assertIn("Monday through " + end_name, e.schedule_key.text())
                e.title.setText("Weekly inspection " + end_name)
                e.goal.setPlainText("Inspect")
                e.director.setText("Davis")
                e.name.setText("Admin")
                e.save()
                self.assertEqual(e.result(), 1, e.error.text())
                saved = s.templates()[-1]
                self.assertEqual(
                    saved["data"]["schedule"],
                    {"mode": "WINDOW", "start": 1, "end": end_number},
                )
                restored = Editor(s, template=saved)
                self.assertEqual(restored.week_start.currentText(), "Monday")
                self.assertEqual(restored.week_end.currentText(), end_name)
                restored.close()
            e = Editor(s)
            e.category.setCurrentText("MONTHLY")
            self.assertEqual(e.mode.currentData(), "START_DATE")
            e.close()
            s.close()

    def test_single_shifter_editor(self):
        with tempfile.TemporaryDirectory() as folder:
            now = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now)
            e = Editor(s)
            e.category.setCurrentText("SINGLE SHIFTER TASKER")
            self.assertEqual(e.category.currentData(), "SINGLE_SHIFTER")
            self.assertFalse(e.transfer.isEnabled())
            self.assertFalse(e.transfer.isChecked())
            self.assertFalse(e.scope.isEnabled())
            self.assertFalse(e.activation.isEnabled())
            e.single_shift.setCurrentIndex(e.single_shift.findData(1))
            e.title.setText("Sort shift tools")
            e.goal.setPlainText("Sort tools")
            e.director.setText("Davis")
            e.name.setText("Admin")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            o = s.occurrences()[0]
            self.assertEqual(o["data"]["category"], "SINGLE_SHIFTER")
            self.assertEqual(o["data"]["shifts"], [1])
            self.assertFalse(o["data"]["transfer"])
            w = Window(s)
            self.assertTrue(
                any(
                    w.today.item(r, 2).text() == "SINGLE SHIFTER TASKER"
                    for r in range(w.today.rowCount())
                )
            )
            d = WorkDialog(s, o["id"], w)
            d.name.setText("Smith")
            d.complete()
            self.assertEqual(d.result(), 1, d.error.text())
            w.close()
            s.close()

    def test_goal_deadline_presets_save_fixed_deadline(self):
        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 17, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            for preset, expected in [
                ("SHIFT_END", "2026-11-17T15:00"),
                ("WEEK_END", "2026-11-23T00:00"),
                ("MONTH_END", "2026-12-01T00:00"),
                ("CUSTOM", "2026-11-26T00:00"),
            ]:
                e = Editor(s)
                e.category.setCurrentText("SINGLE SHIFTER TASKER")
                e.single_shift.setCurrentIndex(e.single_shift.findData(1))
                e.deadline.setCurrentIndex(e.deadline.findData(preset))
                if preset == "CUSTOM":
                    from PySide6.QtCore import QDate

                    e.deadline_date.setDate(QDate(2026, 11, 25))
                e.title.setText("Deadline " + preset)
                e.goal.setPlainText("Inspect")
                e.director.setText("Davis")
                e.name.setText("Admin")
                e.save()
                self.assertEqual(e.result(), 1, e.error.text())
                self.assertTrue(s.occurrences()[-1]["due"].startswith(expected))
            e = Editor(s)
            e.category.setCurrentText("CARRYOVER")
            e.deadline.setCurrentIndex(e.deadline.findData("MONTH_END"))
            e.category.setCurrentText("DAILY")
            e.title.setText("Recurring")
            e.goal.setPlainText("Inspect")
            e.director.setText("Davis")
            e.name.setText("Admin")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            self.assertNotIn("deadline", s.templates()[-1]["data"])
            original = s.occurrences()[0]["due"]
            now[0] = now[0].replace(hour=16)
            s.reconcile()
            self.assertEqual(s.occurrences()[0]["due"], original)
            s.close()

    def test_required_fields_explain_what_is_missing(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            e = Editor(s)
            e.save()
            self.assertEqual(e.error.text(), "Title is required.")
            self.assertEqual(s.templates(), [])
            e.title.setText("Inspect")
            e.goal.setPlainText("Inspect tools")
            e.director.setText("Davis")
            e.save()
            self.assertEqual(e.error.text(), "MAN number is required.")
            self.assertEqual(s.templates(), [])
            e.name.setText("Smith")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            s.reconcile()
            o = s.occurrences()[0]
            d = WorkDialog(s, o["id"])
            d.complete()
            self.assertEqual(d.error.text(), "MAN number is required.")
            self.assertEqual(s.get(o["id"])["state"], "OPEN")
            d.name.setText("Smith")
            d.complete()
            self.assertEqual(d.result(), 1, d.error.text())
            self.assertEqual(s.get(o["id"])["state"], "COMPLETED")
            d.close()
            e.close()
            s.close()

    def test_progress_required_remaining_is_conditional(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            tid = s.save_task(
                dict(
                    title="Cabinet",
                    objective="Repair",
                    director_type="SGT",
                    director_name="Davis",
                    category="CARRYOVER",
                    shifts=[],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "EVERY_DAY"},
                ),
                "Admin",
            )
            o = s.occurrences()[0]
            d = WorkDialog(s, o["id"])
            d.name.setText("Smith")
            d.progress()
            self.assertEqual(d.error.text(), "Accomplished this shift is required.")
            d.accomplished.setPlainText("Installed hinges")
            d.remaining.clear()
            d.progress()
            self.assertEqual(d.error.text(), "Still needs to be completed is required.")
            self.assertEqual(s.get(o["id"])["state"], "OPEN")
            d.goal_done.setChecked(True)
            self.assertIn("optional", d.remaining_label.text().lower())
            d.progress()
            self.assertEqual(d.result(), 1, d.error.text())
            self.assertEqual(s.get(o["id"])["state"], "COMPLETED")
            d.close()
            s.close()

    def test_shift_colors_follow_checklist_and_transfer(self):
        from shop_tasks.shift_colors import shift_style

        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 17, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            s.save_task(
                dict(
                    title="Transfer task",
                    objective="Inspect",
                    director_type="SGT",
                    director_name="Davis",
                    category="DAILY",
                    shifts=[1],
                    scope="SHARED",
                    transfer=True,
                    schedule={"mode": "EVERY_DAY"},
                ),
                "Smith",
                start="2026-11-17",
            )
            w = Window(s)
            self.assertEqual(
                w.today.item(0, 3).background().color().name(),
                shift_style(1)["background"],
            )
            self.assertIn("Day Shift", w.shift_legend.text())
            now[0] = now[0].replace(hour=16)
            w.go_today()
            self.assertEqual(
                w.today.item(0, 3).background().color().name(),
                shift_style(2)["background"],
            )
            self.assertNotEqual(
                shift_style(1)["background"], shift_style(2)["background"]
            )
            self.assertNotEqual(
                shift_style(2)["background"], shift_style(3)["background"]
            )
            s.complete(s.occurrences()[0]["id"], "Jones", s.occurrences()[0]["version"])
            w.refresh()
            last = w.history_table.rowCount() - 1
            self.assertEqual(w.history_table.item(last, 7).text(), "Swing Shift")
            self.assertEqual(
                w.history_table.item(last, 7).background().color().name(),
                shift_style(2)["background"],
            )
            w.close()
            s.close()

    def test_multiple_shift_assignments_are_labeled_without_single_shift_color(self):
        from shop_tasks.shift_colors import shift_style

        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            s.save_task(
                dict(
                    title="Shared task",
                    objective="Inspect",
                    director_type="SGT",
                    director_name="Davis",
                    category="DAILY",
                    shifts=[1, 2],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "EVERY_DAY"},
                ),
                "Smith",
                start="2026-11-17",
            )
            w = Window(s)
            names = w.tasks.item(1, 6).text()
            self.assertIn("Day Shift", names)
            self.assertIn("Swing Shift", names)
            self.assertIn("Gray = Multiple or all shifts", w.shift_legend.text())
            self.assertIn(shift_style(None)["background"], w.shift_legend.text())
            task_page = w.tasks.parentWidget()
            self.assertEqual(task_page.layout().indexOf(w.task_shift_legend), 0)
            self.assertEqual(w.task_shift_legend.text(), w.shift_legend.text())
            w.tabs.setCurrentWidget(task_page)
            self.assertTrue(w.shift_legend.isHidden())
            self.assertTrue(w.task_shift_legend.isVisibleTo(w))
            w.tabs.setCurrentWidget(w.today_page)
            self.assertFalse(w.shift_legend.isHidden())
            self.assertEqual(
                w.tasks.item(1, 6).background().color().name(),
                shift_style(None)["background"],
            )
            w.close()
            s.close()

    def test_all_shifts_selector_shows_colored_rows_and_survives_refresh(self):
        from shop_tasks.shift_colors import shift_style

        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            for sid in (1, 2, 3):
                s.save_task(
                    dict(
                        title=f"Shift {sid} work",
                        objective="Inspect",
                        director_type="SGT",
                        director_name="Davis",
                        category="SINGLE_SHIFTER",
                        shifts=[sid],
                        scope="SHARED",
                        transfer=False,
                        schedule={"mode": "ONCE"},
                    ),
                    "Smith",
                )
            s.save_task(
                dict(
                    title="Shared work",
                    objective="Inspect",
                    director_type="SGT",
                    director_name="Davis",
                    category="DAILY",
                    shifts=[1, 2, 3],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "EVERY_DAY"},
                ),
                "Smith",
                start="2026-11-17",
            )
            w = Window(s)
            all_index = w.shift.findText("All shifts")
            self.assertGreaterEqual(all_index, 0)
            w.shift.setCurrentIndex(all_index)
            self.assertEqual(w.today.rowCount(), 4)
            for row in range(w.today.rowCount()):
                o = s.get(int(w.today.item(row, 0).text()))
                ids = o["data"]["shifts"]
                sid = ids[0] if len(ids) == 1 else None
                self.assertEqual(
                    w.today.item(row, 3).background().color().name(),
                    shift_style(sid)["background"],
                )
                for assigned in ids:
                    self.assertIn(
                        next(sh["name"] for sh in s.shifts() if sh["id"] == assigned),
                        w.today.item(row, 9).text(),
                    )
            w.refresh()
            self.assertEqual(w.shift.currentText(), "All shifts")
            self.assertEqual(w.today.rowCount(), 4)
            w.shift.setCurrentIndex(w.shift.findData(1))
            self.assertEqual(w.today.rowCount(), 2)
            w.shift.setCurrentIndex(w.shift.findText("All shifts"))
            w.go_today()
            self.assertEqual(w.shift.currentData(), 1)
            w.close()
            s.close()

    def test_edit_monthly_start_date_is_saved_and_task_appears_today(self):
        from PySide6.QtCore import QDate

        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            draft = dict(
                title="Print 180 Days",
                objective="Print reports",
                director_type="SGT",
                director_name="Davis",
                category="MONTHLY",
                shifts=[3],
                scope="SHARED",
                transfer=False,
                schedule={"mode": "WINDOW", "start": 1, "end": 31},
            )
            tid = s.save_task(draft, "Smith", start="2026-12-01")
            s.reconcile()
            e = Editor(s, template=s.latest(tid))
            self.assertEqual(e.activation.date(), QDate(2026, 12, 1))
            e.activation.setDate(QDate(2026, 11, 17))
            e.name.setText("Smith")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            w = Window(s)
            w.shift.setCurrentIndex(w.shift.findText("All shifts"))
            self.assertEqual(w.today.rowCount(), 1)
            self.assertEqual(w.today.item(0, 3).text(), "Print 180 Days")
            w.close()
            s.close()

    def test_start_dates_show_automatic_weekly_and_monthly_resets(self):
        from PySide6.QtCore import QDate

        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 10, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            for category, expected in [
                ("WEEKLY", "2026-11-17"),
                ("MONTHLY", "2026-12-10"),
            ]:
                e = Editor(s)
                e.category.setCurrentText(category)
                self.assertEqual(e.mode.currentData(), "START_DATE")
                e.activation.setDate(QDate(2026, 11, 10))
                self.assertIn(expected, e.reset_date.text())
                e.title.setText(category + " inspection")
                e.goal.setPlainText("Inspect")
                e.director.setText("Davis")
                e.name.setText("Smith")
                e.save()
                self.assertEqual(e.result(), 1, e.error.text())
            s.reconcile()
            self.assertEqual(len(s.occurrences()), 2)
            for o in s.occurrences():
                self.assertTrue(o["due"].startswith("2026-11-10T15:00"))
            now[0] = datetime(2026, 11, 17, 8, tzinfo=timezone.utc)
            s.reconcile()
            weekly = [o for o in s.occurrences() if o["data"]["category"] == "WEEKLY"]
            self.assertEqual(
                [o["scheduled"] for o in weekly], ["2026-11-10", "2026-11-17"]
            )
            self.assertEqual(
                sum(o["data"]["category"] == "MONTHLY" for o in s.occurrences()), 1
            )
            weekly_template = next(
                t for t in s.templates() if t["data"]["category"] == "WEEKLY"
            )
            e = Editor(s, template=weekly_template)
            self.assertEqual(e.activation.date(), QDate(2026, 11, 10))
            self.assertIn("2026-11-24", e.reset_date.text())
            e.title.setText("Updated weekly")
            e.name.setText("Smith")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            s.reconcile()
            self.assertEqual(len(s.occurrences()), 3)
            s.close()

    def test_monthly_reset_clamps_but_keeps_original_day(self):
        from PySide6.QtCore import QDate

        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2027, 1, 31, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            e = Editor(s)
            e.category.setCurrentText("MONTHLY")
            e.activation.setDate(QDate(2027, 1, 31))
            self.assertIn("2027-02-28", e.reset_date.text())
            e.title.setText("Monthly")
            e.goal.setPlainText("Inspect")
            e.director.setText("Davis")
            e.name.setText("Smith")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            s.reconcile()
            now[0] = datetime(2027, 2, 28, 8, tzinfo=timezone.utc)
            s.reconcile()
            editor = Editor(s, template=s.templates()[0])
            self.assertEqual(editor.activation.date(), QDate(2027, 1, 31))
            editor.name.setText("Smith")
            editor.save()
            self.assertEqual(editor.result(), 1, editor.error.text())
            self.assertEqual(s.templates()[0]["data"]["schedule"]["days"], [31])
            now[0] = datetime(2027, 3, 31, 8, tzinfo=timezone.utc)
            s.reconcile()
            self.assertEqual(
                [o["scheduled"] for o in s.occurrences()],
                ["2027-01-31", "2027-02-28", "2027-03-31"],
            )
            s.close()

    def test_daily_start_date_waits_until_selected_day(self):
        from PySide6.QtCore import QDate

        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 17, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            e = Editor(s)
            e.activation.setDate(QDate(2026, 11, 20))
            self.assertTrue(e.reset_date.isHidden())
            e.title.setText("Daily")
            e.goal.setPlainText("Inspect")
            e.director.setText("Davis")
            e.name.setText("Smith")
            e.save()
            self.assertEqual(e.result(), 1, e.error.text())
            s.reconcile()
            self.assertEqual(s.occurrences(), [])
            now[0] = datetime(2026, 11, 20, 8, tzinfo=timezone.utc)
            s.reconcile()
            self.assertEqual([o["scheduled"] for o in s.occurrences()], ["2026-11-20"])
            s.close()

    def test_task_management_edits_the_full_form_for_a_one_time_job(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            tid = s.save_task(
                dict(
                    title="Swing job",
                    objective="Inspect",
                    director_type="SGT",
                    director_name="Davis",
                    category="SINGLE_SHIFTER",
                    shifts=[2],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "ONCE"},
                    deadline="2026-11-20T00:00:00+00:00",
                    deadline_preset="CUSTOM",
                ),
                "123",
            )
            (original,) = s.occurrences()
            w = Window(s)
            self.assertEqual(w.today.rowCount(), 0)
            w.tasks.selectRow(1)
            self.assertEqual(w.selected(w.tasks), tid)

            def save_job(dialog):
                self.assertEqual(dialog.title.text(), "Swing job")
                self.assertEqual(dialog.deadline_date.date().toString("yyyy-MM-dd"), "2026-11-19")
                dialog.title.setText("Updated job")
                dialog.goal.setPlainText("Inspect and record")
                dialog.authority.setCurrentText("AIRMAN")
                dialog.director.setText("Lewis")
                dialog.single_shift.setCurrentIndex(dialog.single_shift.findData(1))
                dialog.deadline_date.setDate(dialog.deadline_date.date().addDays(1))
                dialog.name.setText("123")
                dialog.reason.setText("Update job instructions")
                dialog.save()
                self.assertEqual(dialog.result(), QDialog.DialogCode.Accepted, dialog.error.text())

            with patch.object(QDialog, "exec", save_job):
                w._edit_task()
            (updated,) = s.occurrences()
            self.assertEqual(updated["id"], original["id"])
            self.assertEqual(updated["remaining"], original["remaining"])
            self.assertEqual(updated["data"]["shifts"], [1])
            self.assertEqual(updated["data"]["objective"], "Inspect and record")
            self.assertEqual(updated["data"]["director_type"], "AIRMAN")
            self.assertEqual(updated["data"]["director_name"], "Lewis")
            self.assertEqual(updated["due"], "2026-11-21T00:00:00.000000+00:00")
            self.assertEqual(updated["original_due"], original["original_due"])
            self.assertEqual(w.tasks.item(1, 1).text(), "Updated job")
            self.assertEqual(w.tasks.item(1, 6).text(), "Day Shift")
            self.assertEqual(w.today.rowCount(), 1)
            self.assertEqual(s.history()[-1]["kind"], "OCCURRENCE_AMENDED")
            w.close()
            s.close()

    def test_task_management_divides_recurring_and_one_time_tasks(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            ids = {}
            for category, schedule in [
                ("SINGLE_SHIFTER", {}),
                ("MONTHLY", {"mode": "DATES", "days": [17]}),
                ("CARRYOVER", {"mode": "ONGOING"}),
                ("WEEKLY", {"mode": "WEEKDAYS", "days": [2]}),
                ("DAILY", {"mode": "EVERY_DAY"}),
            ]:
                ids[category] = s.save_task(
                    dict(
                        title=category,
                        objective="Inspect",
                        director_type="SGT",
                        director_name="Davis",
                        category=category,
                        shifts=[1],
                        scope="SHARED",
                        transfer=False,
                        schedule=schedule,
                    ),
                    "123",
                )
            w = Window(s)
            table = w.tasks
            self.assertEqual(table.rowCount(), 7)
            self.assertEqual(
                [table.item(row, 1).text() for row in [1, 2, 3, 5, 6]],
                ["DAILY", "WEEKLY", "MONTHLY", "CARRYOVER", "SINGLE_SHIFTER"],
            )
            for row, label in [(0, "Recurring Tasks"), (4, "Non-Recurring Tasks")]:
                self.assertEqual(table.item(row, 0).text(), label)
                self.assertEqual(table.columnSpan(row, 0), table.columnCount())
                self.assertFalse(table.item(row, 0).flags() & Qt.ItemFlag.ItemIsSelectable)
            table.selectRow(5)
            self.assertEqual(w.selected(table), ids["CARRYOVER"])
            popups = []
            with patch.object(QMessageBox, "exec", lambda popup: popups.append(popup)):
                table.cellClicked.emit(5, 1)
                table.cellDoubleClicked.emit(4, 0)
                self.assertEqual(popups, [])
                table.cellDoubleClicked.emit(6, 6)
                (popup,) = popups
                self.assertEqual(popup.windowTitle(), "SINGLE_SHIFTER")
                self.assertIn("GOAL: Inspect", popup.text())
                self.assertIn("Assigned shifts: Day Shift", popup.text())
            s.delete_task(ids["DAILY"], "123")
            w.refresh()
            self.assertEqual(w.selected(table), ids["CARRYOVER"])
            w.close()
            s.close()

    def test_task_management_reset_column_shows_real_dates_for_older_tasks(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            s.save_task(
                dict(
                    title="Monthly legacy task",
                    objective="Inspect",
                    director_type="SGT",
                    director_name="Davis",
                    category="MONTHLY",
                    shifts=[3],
                    scope="SHARED",
                    transfer=False,
                    schedule={"mode": "WINDOW", "start": 1, "end": 31},
                ),
                "Smith",
                start="2026-11-17",
            )
            w = Window(s)
            self.assertEqual(w.tasks.horizontalHeaderItem(8).text(), "Reset date")
            self.assertIn("2026-12-01", w.tasks.item(1, 8).text())
            self.assertNotIn("See schedule", w.tasks.item(1, 8).text())
            w.close()
            s.close()
