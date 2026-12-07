"""Spreadsheet file dialogs and read-only import preview for the private pool."""

from pathlib import Path
from PySide6.QtWidgets import (
    QDialog,
    QVBoxLayout,
    QFormLayout,
    QLabel,
    QLineEdit,
    QPlainTextEdit,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QDialogButtonBox,
    QFileDialog,
    QMessageBox,
)
from .grab_bag_csv import HEADERS, FIELDS


class CSVImportDialog(QDialog):
    def __init__(self, store, token, pid, preview, actor, parent=None):
        super().__init__(parent)
        store._grab_require(token)
        pool = store._grab_pool(pid)
        self.setWindowTitle("Import Grab Bag jobs — preview")
        self.resize(850, 600)
        layout = QVBoxLayout(self)
        label = QLabel(
            f"Destination: {pool['name']}\n{len(preview['rows'])} new jobs • {preview['skipped']} exact duplicates skipped • {len(preview['errors'])} errors"
        )
        label.setWordWrap(True)
        layout.addWidget(label)
        note = QLabel(
            "One job per row. Directed by must be SGT or AIRMAN. Import adds jobs; existing tasks and history stay unchanged. Duplicate matching ignores title and director-name capitalization."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.jobs = QTableWidget(len(preview["rows"]), 4)
        self.jobs.setHorizontalHeaderLabels(HEADERS)
        self.jobs.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.jobs.horizontalHeader().setStretchLastSection(True)
        for r, row in enumerate(preview["rows"]):
            for c, field in enumerate(FIELDS):
                self.jobs.setItem(r, c, QTableWidgetItem(row[field]))
        self.jobs.resizeColumnsToContents()
        layout.addWidget(self.jobs, 1)
        if preview["errors"]:
            issues = QPlainTextEdit()
            issues.setReadOnly(True)
            issues.setPlainText("\n".join(preview["errors"]))
            issues.setMaximumHeight(160)
            layout.addWidget(issues)
            layout.addWidget(
                QLabel(
                    "Nothing will be imported until all errors are corrected in the CSV file."
                )
            )
        form = QFormLayout()
        layout.addLayout(form)
        self.actor = QLineEdit(actor)
        form.addRow("MAN number *", self.actor)
        self.error = QLabel()
        self.error.setWordWrap(True)
        self.error.setStyleSheet("color:#b00020")
        layout.addWidget(self.error)
        buttons = QDialogButtonBox(QDialogButtonBox.StandardButton.Cancel)
        layout.addWidget(buttons)
        self.import_button = buttons.addButton(
            f"Import {len(preview['rows'])} jobs",
            QDialogButtonBox.ButtonRole.AcceptRole,
        )
        self.import_button.setEnabled(bool(preview["rows"]) and not preview["errors"])
        buttons.rejected.connect(self.reject)
        self.import_result = None

        def save():
            try:
                if preview["errors"]:
                    raise ValueError("Correct the CSV errors before importing.")
                if not self.actor.text().strip():
                    raise ValueError("MAN number is required.")
                self.import_result = store.grab_import_rows(
                    token, pid, preview["rows"], self.actor.text()
                )
                self.accept()
            except Exception as exc:
                self.error.setText(str(exc))

        self.import_button.clicked.connect(save)


def choose_csv(tab, title, filename):
    dialog = QFileDialog(tab, title)
    dialog.setOption(QFileDialog.Option.DontUseNativeDialog, True)
    dialog.setAcceptMode(QFileDialog.AcceptMode.AcceptSave)
    dialog.setFileMode(QFileDialog.FileMode.AnyFile)
    dialog.setNameFilter("CSV files (*.csv)")
    dialog.setDefaultSuffix("csv")
    dialog.selectFile(filename)
    if dialog.exec() != QDialog.DialogCode.Accepted:
        return None
    return Path(dialog.selectedFiles()[0])


def save_template(tab):
    path = choose_csv(tab, "Save blank Grab Bag spreadsheet", "grab-bag-template.csv")
    if path:
        tab.s.grab_csv_template(tab.token, path)
        QMessageBox.information(
            tab,
            "Template saved",
            "Open the CSV in Excel or LibreOffice. Add one job per row, use SGT or AIRMAN for Directed by, then save as CSV UTF-8 and import it.",
        )


def export_jobs(tab):
    pid = tab.pool_id()
    path = choose_csv(tab, "Export Grab Bag job definitions", "grab-bag-jobs.csv")
    if path:
        count = tab.s.grab_csv_export(tab.token, pid, path)
        QMessageBox.information(
            tab,
            "Jobs exported",
            f"{count} job definitions exported. The CSV can be opened in Excel or LibreOffice.",
        )


def import_jobs(tab):
    pid = tab.pool_id()
    actor = tab.actor.text()
    path, _ = QFileDialog.getOpenFileName(
        tab,
        "Import Grab Bag jobs CSV",
        "",
        "CSV files (*.csv)",
        options=QFileDialog.Option.DontUseNativeDialog,
    )
    if not path:
        return
    preview = tab.s.grab_csv_preview(tab.token, pid, path)
    dialog = CSVImportDialog(tab.s, tab.token, pid, preview, actor, tab)
    if dialog.exec() == QDialog.DialogCode.Accepted:
        tab.actor.setText(dialog.actor.text())
        tab.refresh_data(pid)
        result = dialog.import_result
        QMessageBox.information(
            tab,
            "Jobs imported",
            f"{result['added']} jobs added. {preview['skipped']+result['skipped']} duplicates skipped. Jobs follow the pool's normal daily issue schedule.",
        )
