"""Calendar holiday/day-off editor."""

from PySide6.QtCore import QDate
from PySide6.QtWidgets import (
    QDialog,
    QFormLayout,
    QLabel,
    QDateEdit,
    QCheckBox,
    QLineEdit,
    QDialogButtonBox,
    QPushButton,
)


class DaysOffDialog(QDialog):
    def __init__(self, store, selected, parent=None):
        super().__init__(parent)
        self.setWindowTitle("Calendar — days off / holidays")
        self.resize(560, 520)
        form = QFormLayout(self)
        self.start = QDateEdit(selected)
        self.end = QDateEdit(selected)
        for field in (self.start, self.end):
            field.setCalendarPopup(True)
            field.setDisplayFormat("yyyy-MM-dd")
        form.addRow("From date *", self.start)
        form.addRow("Through date *", self.end)
        self.start.dateChanged.connect(
            lambda day: self.end.setDate(day) if self.end.date() < day else None
        )
        self.weekends = QCheckBox("Only Saturdays and Sundays in this range")
        form.addRow(self.weekends)
        rows = store.day_off_rows(selected.toString("yyyy-MM-dd"))
        marked = {r["shift_id"] for r in rows}
        self.shifts = []
        form.addRow(
            QLabel("Checked shifts will be OFF. Uncheck all to mark working days.")
        )
        for shift in store.shifts():
            check = QCheckBox(shift["name"])
            check.setProperty("shift_id", shift["id"])
            check.setChecked(not rows or 0 in marked or shift["id"] in marked)
            form.addRow(check)
            self.shifts.append((shift["id"], check))
        working = QPushButton("Mark all shifts working")
        working.clicked.connect(lambda: [c.setChecked(False) for _, c in self.shifts])
        form.addRow(working)
        self.reason = QLineEdit(rows[0]["reason"] if rows else "Day off")
        self.actor = QLineEdit()
        form.addRow("Holiday / reason *", self.reason)
        form.addRow("MAN number *", self.actor)
        note = QLabel(
            "* Required. Dates use the shift START date: a Sunday 11 PM shift belongs to Sunday.\n\nDays off skip new assignments and extend Grab Bag periods. Already issued tasks and their history remain. Fixed-date recurring tasks on days off are skipped; tasks with a completion window use the first working date in that window.\n\nSaving replaces the days-off selection for the chosen dates."
        )
        note.setWordWrap(True)
        form.addRow(note)
        self.error = QLabel()
        self.error.setStyleSheet("color:#b00020")
        self.error.setWordWrap(True)
        form.addRow(self.error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        form.addRow(buttons)
        buttons.rejected.connect(self.reject)

        def save():
            try:
                if not self.reason.text().strip():
                    raise ValueError("Holiday / reason is required.")
                if not self.actor.text().strip():
                    raise ValueError("MAN number is required.")
                store.save_days_off(
                    self.start.date().toString("yyyy-MM-dd"),
                    self.end.date().toString("yyyy-MM-dd"),
                    [sid for sid, c in self.shifts if c.isChecked()],
                    self.reason.text(),
                    self.actor.text(),
                    self.weekends.isChecked(),
                )
                self.accept()
            except Exception as exc:
                self.error.setText(str(exc))

        buttons.accepted.connect(save)
