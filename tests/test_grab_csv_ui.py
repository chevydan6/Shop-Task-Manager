import os, tempfile, unittest, csv

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
from pathlib import Path
from datetime import datetime, timezone
from PySide6.QtWidgets import QApplication, QDialogButtonBox
from shop_tasks.core import Store
from shop_tasks.ui import Window


class GrabCSVUI(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def test_preview_and_import_from_private_tab(self):
        from shop_tasks.grab_bag_csv_ui import CSVImportDialog

        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc),
            )
            token = s.grab_setup("test password")
            pid = s.grab_create(token, "Pool", "2026-11-18", "WEEK", {1: 2}, "00123")
            w = Window(s)
            w.tabs.setCurrentWidget(w.grab_tab)
            w.grab_tab.show_unlocked(token)
            self.assertTrue(w.grab_tab.import_button.isEnabled())
            self.assertTrue(w.grab_tab.export_button.isEnabled())
            rows = [
                dict(
                    title="Inspect",
                    objective="Inspect tools",
                    director_type="SGT",
                    director_name="Smith",
                )
            ]
            d = CSVImportDialog(
                s,
                token,
                pid,
                {"rows": rows, "errors": [], "skipped": 0},
                "00123",
                w.grab_tab,
            )
            self.assertEqual(d.jobs.rowCount(), 1)
            d.import_button.click()
            self.assertEqual(d.result(), 1)
            self.assertEqual(len(s.grab_items(token, pid)), 1)
            bad = CSVImportDialog(
                s,
                token,
                pid,
                {"rows": rows, "errors": ["Row 2: missing title"], "skipped": 0},
                "00123",
                w.grab_tab,
            )
            self.assertFalse(bad.import_button.isEnabled())
            bad.reject()
            w.tabs.setCurrentIndex(0)
            self.assertIsNone(w.grab_tab.private)
            w.close()
            s.close()

    def test_file_import_wrapper_confirms_and_refreshes(self):
        from unittest.mock import patch
        from shop_tasks.grab_bag_csv_ui import import_jobs, CSVImportDialog

        with tempfile.TemporaryDirectory() as folder:
            s = Store(
                Path(folder) / "db.sqlite3",
                clock=lambda: datetime(2026, 11, 18, 8, tzinfo=timezone.utc),
            )
            token = s.grab_setup("test password")
            pid = s.grab_create(token, "Pool", "2026-11-18", "WEEK", {1: 2}, "00123")
            path = Path(folder) / "jobs.csv"
            path.write_text(
                "Task title,GOAL / Instructions,Directed by,Director name\nJob,Work,SGT,Smith\nJob,Work,SGT,Smith\n",
                encoding="utf-8",
            )
            w = Window(s)
            tab = w.grab_tab
            w.tabs.setCurrentWidget(tab)
            tab.show_unlocked(token)
            tab.actor.setText("00123")

            def confirm(dialog):
                dialog.import_button.click()
                return dialog.result()

            with patch(
                "shop_tasks.grab_bag_csv_ui.QFileDialog.getOpenFileName",
                return_value=(str(path), "CSV"),
            ), patch.object(CSVImportDialog, "exec", confirm), patch(
                "shop_tasks.grab_bag_csv_ui.QMessageBox.information"
            ) as message:
                import_jobs(tab)
            self.assertEqual(tab.items.rowCount(), 1)
            self.assertIn(
                "1 jobs added. 1 duplicates skipped.", message.call_args.args[2]
            )
            w.close()
            s.close()

    def test_save_picker_sets_suffix_before_overwrite_confirmation(self):
        from unittest.mock import patch
        from PySide6.QtWidgets import QFileDialog
        from shop_tasks.grab_bag_csv_ui import choose_csv

        seen = []

        def cancel(dialog):
            seen.append(dialog.defaultSuffix())
            self.assertEqual(dialog.acceptMode(), QFileDialog.AcceptMode.AcceptSave)
            self.assertFalse(dialog.testOption(QFileDialog.Option.DontConfirmOverwrite))
            return 0

        with patch.object(QFileDialog, "exec", cancel), patch.object(
            QFileDialog, "getSaveFileName", return_value=("", "")
        ):
            self.assertIsNone(choose_csv(None, "Export", "jobs.csv"))
        self.assertEqual(seen, ["csv"])
