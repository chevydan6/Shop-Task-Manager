import os

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
import tempfile
import unittest
from pathlib import Path
from datetime import datetime, timezone
from PySide6.QtWidgets import QApplication, QLabel
from shop_tasks.core import Store
from shop_tasks.ui import Window


class GrabBagUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_desktop_can_open_an_existing_grab_bag_without_a_password(self):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "db.sqlite3"
            s = Store(path)
            token = s.grab_setup("test password")
            pool = s.grab_create(
                token, "Existing pool", s.today().isoformat(), "WEEK", {1: 2}, "123"
            )
            s.close()
            s = Store(path, grab_password_required=False)
            w = Window(s)
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            self.assertEqual(tab.pool_id(), pool)
            s.grab_save_item(tab.token, pool, "Job", "Do work", "SGT", "Smith", "123")
            w.tabs.setCurrentWidget(w.today_page)
            s.grab_lock()
            w.refresh()
            w.tabs.setCurrentWidget(tab)
            self.assertEqual(tab.pool_id(), pool)
            self.assertEqual(s.grab_items(tab.token, pool)[0]["title"], "Job")
            w.close()
            s.close()

    def test_daily_limits_are_global_and_pool_switch_does_not_change_them(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as folder:
            s = Store(Path(folder) / "db.sqlite3")
            w = Window(s)
            token = s.grab_setup("test password")
            first = s.grab_create(
                token, "Week", s.today().isoformat(), "WEEK", {1: 2}, "123"
            )
            second = s.grab_create(
                token, "Month", s.today().isoformat(), "MONTH", {1: 50}, "123"
            )
            for pid in [first, second]:
                s.grab_save_item(token, pid, "Job", "Do work", "SGT", "Smith", "123")
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)
            tab.actor.setText("123")
            tab.quotas[1].setValue(3)
            tab.pools.setCurrentIndex(tab.pools.findData(first))
            self.assertEqual(tab.quotas[1].value(), 3)
            with patch.object(QMessageBox, "information"):
                tab.save_limits()
            self.assertEqual(s.grab_limits(token)["1"], 3)
            with patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                tab.activate()
                tab.pools.setCurrentIndex(tab.pools.findData(second))
                tab.activate()
            self.assertEqual(
                sum(p["status"] == "ACTIVE" for p in s.grab_pools(token)), 2
            )
            self.assertIn("ALL pools combined", tab.capacity.text())
            self.assertEqual(s.grab_limits(token)["1"], 3)
            w.close()
            s.close()

    def test_delete_and_archive_buttons(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QMessageBox

        with tempfile.TemporaryDirectory() as folder:
            s = Store(Path(folder) / "db.sqlite3")
            w = Window(s)
            tab = w.grab_tab
            token = s.grab_setup("test password")
            pid = s.grab_create(
                token, "Remove me", s.today().isoformat(), "WEEK", {1: 2}, "123"
            )
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)
            tab.actor.setText("123")
            with patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.No
            ):
                tab.delete_button.click()
            self.assertEqual(tab.pools.count(), 1)
            with patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                tab.archive_button.click()
                self.assertEqual(tab.pools.count(), 0)
                tab.show_archived.setChecked(True)
                self.assertEqual(tab.pools.count(), 1)
                self.assertIn("ARCHIVED", tab.pools.currentText())
                self.assertFalse(tab.archive_button.isEnabled())
                tab.delete_button.click()
            self.assertEqual(tab.pools.count(), 0)
            self.assertFalse(tab.delete_button.isEnabled())
            w.close()
            s.close()

    def test_locked_tab_and_pool_workflow(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            w = Window(s)
            self.assertEqual(w.tabs.count(), 7)
            tab = w.grab_tab
            self.assertIsNone(tab.token)
            token = s.grab_setup("test password")
            pid = s.grab_create(
                token,
                "Secret pool",
                "2026-11-17",
                "WEEK",
                {1: 2, 2: 2, 3: 10},
                "00123",
                repeat=True,
            )
            s.grab_save_item(
                token,
                pid,
                "Secret instruction",
                "Inspect cabinet",
                "SGT",
                "Smith",
                "00123",
            )
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)
            self.assertEqual(tab.items.rowCount(), 1)
            self.assertIn("Secret instruction", tab.items.item(0, 1).text())
            self.assertTrue(tab.repeat.isChecked())
            self.assertEqual(tab.quotas[3].value(), 10)
            s.grab_activate(token, pid, "00123")
            w.shift.setCurrentIndex(w.shift.findData(None))
            w.refresh()
            self.assertEqual(w.today.rowCount(), 1)
            w.tabs.setCurrentIndex(0)
            self.assertIsNone(tab.token)
            self.assertFalse(s.grab_authorized(token))
            self.assertTrue(tab.locked.isVisibleTo(tab))
            self.assertIsNone(tab.private)
            w.close()
            s.close()

    def test_timeout_and_restore_clear_private_screen(self):
        with tempfile.TemporaryDirectory() as folder:
            s = Store(Path(folder) / "db.sqlite3")
            w = Window(s)
            tab = w.grab_tab
            token = s.grab_setup("test password")
            tab.show_unlocked(token)
            s._grab_until = 0
            tab.check_lock()
            self.assertIsNone(tab.private)
            token = s.grab_unlock("test password")
            tab.show_unlocked(token)
            s.grab_lock()
            tab.refresh_if_unlocked()
            self.assertIsNone(tab.private)
            w.close()
            s.close()

    def test_manager_forms_to_airman_signoff(self):
        from unittest.mock import patch
        from PySide6.QtCore import QTimer, Qt
        from PySide6.QtTest import QTest
        from PySide6.QtWidgets import (
            QLineEdit,
            QSpinBox,
            QPlainTextEdit,
            QDialogButtonBox,
            QMessageBox,
            QCheckBox,
        )
        from shop_tasks.ui import WorkDialog

        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 17, 8, tzinfo=timezone.utc),
            )
            w = Window(s)
            w.show()
            self.app.processEvents()
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            with patch(
                "shop_tasks.grab_bag_ui.QInputDialog.getText",
                side_effect=[("test password", True), ("test password", True)],
            ):
                tab.unlock()
            failures = []

            s.grab_set_limits(tab.token, {1: 2}, "00123")

            def create_pool():
                d = self.app.activeModalWidget()
                try:
                    fields = d.findChildren(QLineEdit)
                    # Spin/date edits also contain line edits; use direct form fields.
                    fields = [f for f in fields if f.parent() == d]
                    fields[0].setText("Manager pool")
                    fields[1].setText("00123")
                    s.grab_set_limits(tab.token, {1: 2}, "00123")
                    d.findChild(QCheckBox).setChecked(True)
                    QTest.mouseClick(
                        d.findChild(QDialogButtonBox).button(
                            QDialogButtonBox.StandardButton.Save
                        ),
                        Qt.MouseButton.LeftButton,
                    )
                    if d.isVisible():
                        raise AssertionError("Pool form did not save")
                except Exception as exc:
                    failures.append(exc)
                    d.reject()

            QTimer.singleShot(0, create_pool)
            tab.new_pool()
            self.assertEqual(failures, [])
            self.assertEqual(tab.pools.count(), 1)

            def add_task():
                d = self.app.activeModalWidget()
                try:
                    fields = [f for f in d.findChildren(QLineEdit) if f.parent() == d]
                    fields[0].setText("Inspect drawers")
                    fields[1].setText("Smith")
                    fields[2].setText("00123")
                    d.findChild(QPlainTextEdit).setPlainText("Check each drawer")
                    QTest.mouseClick(
                        d.findChild(QDialogButtonBox).button(
                            QDialogButtonBox.StandardButton.Save
                        ),
                        Qt.MouseButton.LeftButton,
                    )
                    if d.isVisible():
                        raise AssertionError("Task form did not save")
                except Exception as exc:
                    failures.append(exc)
                    d.reject()

            QTimer.singleShot(0, add_task)
            tab.edit_item()
            self.assertEqual(failures, [])
            self.assertEqual(tab.items.rowCount(), 1)
            with patch.object(
                QMessageBox, "question", return_value=QMessageBox.StandardButton.Yes
            ):
                tab.activate()
            self.assertEqual(len(s.occurrences()), 1)
            w.tabs.setCurrentIndex(0)
            self.assertIsNone(tab.private)
            o = s.occurrences()[0]
            d = WorkDialog(s, o["id"], w)
            d.name.setText("00017")
            d.complete()
            self.assertEqual(s.get(o["id"])["state"], "COMPLETED")
            self.assertEqual(s.history()[-1]["actor"], "00017")
            w.close()
            s.close()

    def test_shift_plan_refresh_updates_quota_controls(self):
        from datetime import timedelta

        with tempfile.TemporaryDirectory() as folder:
            now = [datetime(2026, 11, 17, 8, tzinfo=timezone.utc)]
            s = Store(Path(folder) / "db.sqlite3", clock=lambda: now[0])
            w = Window(s)
            token = s.grab_setup("test password")
            s.grab_create(token, "Pool", "2026-11-17", "MONTH", {1: 1, 2: 1}, "00123")
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)
            s.save_shift_plan(
                [shift for shift in s.shifts() if shift["id"] != 2],
                {2: 1},
                "00123",
                "retire swing",
            )
            now[0] += timedelta(days=1)
            w.refresh()
            self.assertEqual(set(tab.quotas), {1, 3})
            w.close()
            s.close()

    def test_item_form_does_not_switch_destination_on_rollover(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import (
            QDialog,
            QLineEdit,
            QPlainTextEdit,
            QDialogButtonBox,
        )

        with tempfile.TemporaryDirectory() as folder:
            s = Store(Path(folder) / "db.sqlite3")
            w = Window(s)
            token = s.grab_setup("test password")
            old = s.grab_create(
                token, "Old", s.today().isoformat(), "WEEK", {1: 1}, "00123"
            )
            s.grab_save_item(token, old, "Original", "Do work", "SGT", "Smith", "00123")
            s.grab_activate(token, old, "00123")
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)
            new = []

            def modal(dialog):
                fields = [
                    f for f in dialog.findChildren(QLineEdit) if f.parent() == dialog
                ]
                fields[0].setText("Late task")
                fields[1].setText("Smith")
                fields[2].setText("00123")
                dialog.findChild(QPlainTextEdit).setPlainText("Do work")
                pid = s.grab_create(
                    token,
                    "New",
                    s.today().isoformat(),
                    "WEEK",
                    {1: 1},
                    "00123",
                    copy_from=old,
                )
                new.append(pid)
                s.grab_activate(token, pid, "00123")
                tab.refresh_data(pid)
                dialog.findChild(QDialogButtonBox).button(
                    QDialogButtonBox.StandardButton.Save
                ).click()
                return dialog.result()

            with patch.object(QDialog, "exec", modal):
                tab.edit_item()
            self.assertEqual(len(s.grab_items(token, new[0])), 1)
            self.assertEqual(len(s.grab_items(token, old)), 2)
            w.close()
            s.close()
