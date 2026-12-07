"""Qt desktop screens. Domain behavior is delegated to Store."""

import json, uuid
from datetime import date, datetime, timedelta
from pathlib import Path
from PySide6.QtGui import QColor, QTextCharFormat
from PySide6.QtCore import Qt, QDate, QTimer, QTime
from PySide6.QtWidgets import (
    QApplication,
    QMainWindow,
    QWidget,
    QDialog,
    QVBoxLayout,
    QHBoxLayout,
    QGridLayout,
    QFormLayout,
    QLineEdit,
    QPlainTextEdit,
    QComboBox,
    QCheckBox,
    QPushButton,
    QLabel,
    QDateEdit,
    QTimeEdit,
    QTableWidget,
    QTableWidgetItem,
    QTabWidget,
    QCalendarWidget,
    QMessageBox,
    QFileDialog,
    QInputDialog,
    QDialogButtonBox,
    QSpinBox,
)
from .core import OPEN, parse, stamp
from .grab_bag_ui import GrabBagTab
from .work_days_ui import DaysOffDialog
from .domain import CATEGORIES, MANUAL_CATEGORIES, category_label, automatic_reset_date
from .shift_colors import (
    shift_style,
    shift_icon,
    tint_shift_combo,
    assignment_ids,
    assignment_text,
    paint_shift_row,
    shift_legend_text,
)


def button(text, fn, layout):
    b = QPushButton(text)
    b.clicked.connect(fn)
    layout.addWidget(b)
    return b


def table(headers):
    t = QTableWidget(0, len(headers))
    t.setHorizontalHeaderLabels(headers)
    t.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
    t.setSelectionBehavior(QTableWidget.SelectionBehavior.SelectRows)
    t.horizontalHeader().setStretchLastSection(True)
    return t


def fill(t, rows):
    t.setRowCount(len(rows))
    for i, row in enumerate(rows):
        for j, value in enumerate(row):
            t.setItem(i, j, QTableWidgetItem(str(value if value is not None else "")))
    t.resizeColumnsToContents()


def require_form_fields(*fields):
    """Identify the missing entry and focus it before any write occurs."""
    for label, widget in fields:
        value = (
            widget.toPlainText()
            if isinstance(widget, QPlainTextEdit)
            else widget.text()
        )
        if not value.strip():
            widget.setFocus()
            raise ValueError(f"{label} is required.")


def display_time(value, zone):
    """Readable shop-local timestamp; stored UTC precision is unchanged."""
    if not value:
        return "—"
    local = (parse(value) if isinstance(value, str) else value).astimezone(zone)
    clock = local.strftime("%I:%M %p").lstrip("0")
    return f"{local.strftime('%b')} {local.day}, {local.year} — {clock}"


def readable_event(event):
    d = event["data"]
    kind = event["kind"]
    if kind == "PROGRESS":
        return f"Accomplished: {d['accomplished']}\nRemaining: {d['remaining']}\nGOAL completed: {'Yes' if d['goal_completed'] else 'No'}"
    if kind == "TRANSFERRED":
        return f"Transferred to {d['to']['name']}; remaining: {d['remaining']}"
    if kind in ("GENERATED", "GOAL_CREATED", "TASK_CREATED"):
        task = d["data"]
        return f"{task['title']}\nGOAL: {task['objective']}\nDirected by {task['director_type']}: {task['director_name']}"
    if kind == "REVISION_CREATED":
        return f"{d['title']} · {d['category']} · effective {d['effective']}"
    if kind == "CORRECTED":
        return f"Correction to entry #{d['corrects']}: {d['replacement']}\nReason: {d['reason']}"
    if kind in ("REOPENED", "CANCELLED"):
        return f"Reason: {d['reason']}\nRemaining: {d.get('remaining','')}"
    return d.get("reason", "") or "Recorded in task history"


WEEKDAY_NAMES = (
    "Monday",
    "Tuesday",
    "Wednesday",
    "Thursday",
    "Friday",
    "Saturday",
    "Sunday",
)


def schedule_description(task):
    category = task["category"]
    schedule = task["schedule"]
    mode = schedule["mode"]
    if schedule.get("based_on_start_date"):
        if category == "WEEKLY":
            return "Every " + WEEKDAY_NAMES[schedule["days"][0] - 1]
        if category == "MONTHLY":
            return "Every month on day " + str(schedule["days"][0])
    if category == "DAILY":
        return "Every day"
    if category == "CARRYOVER":
        return "Ongoing goal until completed"
    if category == "SINGLE_SHIFTER":
        return "One task; stays with its assigned shift until completed"
    if category == "WEEKLY":
        if mode == "WEEKDAYS":
            return "Each " + ", ".join(WEEKDAY_NAMES[n - 1] for n in schedule["days"])
        return (
            "Once per week: "
            + WEEKDAY_NAMES[schedule["start"] - 1]
            + " through "
            + WEEKDAY_NAMES[schedule["end"] - 1]
        )
    if mode == "DATES":
        return "Monthly dates: " + ", ".join(map(str, schedule["days"]))
    return f"Once per month: day {schedule['start']} through day {schedule['end']}"


class Editor(QDialog):
    def __init__(self, store, parent=None, template=None, *, occurrence=None):
        super().__init__(parent)
        self.s = store
        self.occurrence = occurrence
        self.initial_deadline_selection = None
        if occurrence:
            template = {
                "data": occurrence["data"],
                "effective": occurrence["scheduled"],
                "task_id": occurrence["task_id"],
            }
        self.template = template
        self.setWindowTitle("Edit task" if template else "Create task")
        self.resize(620, 650)
        root = QVBoxLayout(self)
        f = QFormLayout()
        self.schedule_form = f
        root.addLayout(f)
        self.title = QLineEdit()
        self.goal = QPlainTextEdit()
        self.goal.setMaximumHeight(85)
        self.category = QComboBox()
        self.category.addItems(["DAILY", "WEEKLY", "MONTHLY", "CARRYOVER"])
        self.category.addItem("SINGLE SHIFTER TASKER", "SINGLE_SHIFTER")
        self.authority = QComboBox()
        self.authority.addItems(["SGT", "AIRMAN"])
        self.director = QLineEdit()
        for label, w in [
            ("Title *", self.title),
            ("GOAL / Objective *", self.goal),
            ("Category", self.category),
            ("Directed by", self.authority),
            ("Director name *", self.director),
        ]:
            f.addRow(label, w)
        self.mode = QComboBox()
        f.addRow("Schedule", self.mode)
        self.weekday_box = QWidget()
        days_layout = QGridLayout(self.weekday_box)
        days_layout.setContentsMargins(0, 0, 0, 0)
        self.weekday_checks = []
        for index, name in enumerate(WEEKDAY_NAMES):
            check = QCheckBox(name)
            days_layout.addWidget(check, index // 4, index % 4)
            self.weekday_checks.append(check)
        self.weekday_checks[0].setChecked(True)
        f.addRow("Choose days *", self.weekday_box)
        self.week_range = QWidget()
        row = QHBoxLayout(self.week_range)
        row.setContentsMargins(0, 0, 0, 0)
        self.week_start = QComboBox()
        self.week_end = QComboBox()
        for number, name in enumerate(WEEKDAY_NAMES, 1):
            self.week_start.addItem(name, number)
            self.week_end.addItem(name, number)
        self.week_end.setCurrentIndex(4)
        row.addWidget(self.week_start)
        row.addWidget(QLabel("through"))
        row.addWidget(self.week_end)
        f.addRow("Completion window", self.week_range)
        self.days = QLineEdit("1")
        self.days.setPlaceholderText("For example: 1,15 for the 1st and 15th")
        f.addRow("Dates of month *", self.days)
        self.start = QSpinBox()
        self.start.setRange(1, 31)
        self.end = QSpinBox()
        self.end.setRange(1, 31)
        self.end.setValue(31)
        self.month_range = QWidget()
        row = QHBoxLayout(self.month_range)
        row.setContentsMargins(0, 0, 0, 0)
        row.addWidget(self.start)
        row.addWidget(QLabel("through"))
        row.addWidget(self.end)
        f.addRow("Dates within month", self.month_range)
        self.schedule_key = QLabel()
        self.schedule_key.setWordWrap(True)
        f.addRow("Schedule details", self.schedule_key)
        self.shifts = []
        row = QHBoxLayout()
        for s in store.shifts():
            c = QCheckBox(s["name"])
            c.setIcon(shift_icon(s["id"]))
            row.addWidget(c)
            self.shifts.append((s["id"], c))
        self.shift_layout = row
        f.addRow("Assigned shifts", row)
        self.single_shift = QComboBox()
        for shift in store.shifts():
            self.single_shift.addItem(shift["name"], shift["id"])
        self.single_shift.setCurrentIndex(
            self.single_shift.findData(store.instance(store.now())["id"])
        )
        f.addRow("Only this shift *", self.single_shift)
        tint_shift_combo(self.single_shift)
        self.single_shift.currentIndexChanged.connect(
            lambda *_: tint_shift_combo(self.single_shift)
        )
        self.scope = QComboBox()
        self.scope.addItems(["SHARED", "PER_SHIFT"])
        f.addRow("Completion scope", self.scope)
        self.transfer = QCheckBox("Hand off to the next shop shift")
        f.addRow("Shift handoff", self.transfer)
        assignment_help = (
            "Shared: One task for the assigned shifts. One completion finishes it.\n\n"
            "Per-shift: Each assigned shift gets a separate task requiring its own completion."
        )
        handoff_help = (
            "Checked: Unfinished work and its progress pass to each next shop shift, "
            "even if that shift was not assigned.\n"
            "Unchecked: Work stays with its assigned shifts."
        )
        self.scope.setToolTip(assignment_help)
        f.labelForField(self.scope).setToolTip(assignment_help)
        self.transfer.setToolTip(handoff_help)
        f.labelForField(self.transfer).setToolTip(handoff_help)
        for index in range(self.scope.count()):
            self.scope.setItemData(index, assignment_help, Qt.ItemDataRole.ToolTipRole)
        today = store.today()
        self.activation = QDateEdit(QDate(today.year, today.month, today.day))
        self.activation.setCalendarPopup(True)
        self.activation.setDisplayFormat("yyyy-MM-dd")
        f.addRow("Start date *", self.activation)
        self.reset_date = QLabel()
        self.reset_date.setWordWrap(True)
        f.addRow("Task reset date (automatic)", self.reset_date)
        self.deadline = QComboBox()
        for label, preset in [
            ("No deadline", "NONE"),
            ("End of shift", "SHIFT_END"),
            ("End of week (Sunday)", "WEEK_END"),
            ("End of month", "MONTH_END"),
            ("Choose a date", "CUSTOM"),
        ]:
            self.deadline.addItem(label, preset)
        f.addRow("Goal deadline", self.deadline)
        today = store.today()
        self.deadline_date = QDateEdit(QDate(today.year, today.month, today.day))
        self.deadline_date.setCalendarPopup(True)
        self.deadline_date.setDisplayFormat("yyyy-MM-dd")
        f.addRow("Deadline date *", self.deadline_date)
        self.deadline_preview = QLabel()
        self.deadline_preview.setWordWrap(True)
        f.addRow("Due by", self.deadline_preview)
        self.name = QLineEdit()
        f.addRow("MAN number *", self.name)
        if occurrence:
            self.reason = QLineEdit()
            f.addRow("Reason *", self.reason)
        self.required_note = QLabel(
            "* Required fields. MAN number is required to save information or sign off."
        )
        self.required_note.setWordWrap(True)
        root.addWidget(self.required_note)
        self.note = QLabel(
            "Sgt-directed sorts first. Blank shifts on carryover means all-shift pool.\nMonth dates clamp to the last day. Changes use your selected start date; existing occurrences retain their records."
        )
        self.note.setWordWrap(True)
        root.addWidget(self.note)
        self.error = QLabel()
        self.error.setStyleSheet("color:#b71c1c")
        root.addWidget(self.error)
        self.buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        root.addWidget(self.buttons)
        self.buttons.accepted.connect(self.save)
        self.buttons.rejected.connect(self.reject)
        self.category.currentTextChanged.connect(self.category_changed)
        self.mode.currentIndexChanged.connect(self.update_schedule_key)
        self.activation.dateChanged.connect(self.update_schedule_key)
        self.days.textChanged.connect(self.update_schedule_key)
        self.start.valueChanged.connect(self.update_schedule_key)
        self.end.valueChanged.connect(self.update_schedule_key)
        self.week_start.currentIndexChanged.connect(self.update_schedule_key)
        self.week_end.currentIndexChanged.connect(self.update_schedule_key)
        for check in self.weekday_checks:
            check.toggled.connect(self.update_schedule_key)
        self.deadline.currentIndexChanged.connect(self.update_deadline_preview)
        self.deadline_date.dateChanged.connect(self.update_deadline_preview)
        self.single_shift.currentIndexChanged.connect(self.update_deadline_preview)
        for sid, check in self.shifts:
            check.toggled.connect(self.update_deadline_preview)
        if template:
            d = template["data"]
            self.title.setText(d["title"])
            self.goal.setPlainText(d["objective"])
            index = self.category.findData(d["category"])
            if index < 0:
                index = self.category.findText(d["category"])
            self.category.setCurrentIndex(index)
            self.authority.setCurrentText(d["director_type"])
            self.director.setText(d["director_name"])
            self.scope.setCurrentText(d["scope"])
            self.transfer.setChecked(d["transfer"])
            self.category_changed(d["category"])
            if occurrence:
                self.transfer.setChecked(d["transfer"])
            mode = (
                "START_DATE"
                if d["schedule"].get("based_on_start_date")
                else d["schedule"]["mode"]
            )
            mode_index = self.mode.findData(mode)
            if mode_index >= 0:
                self.mode.setCurrentIndex(mode_index)
            for number, check in enumerate(self.weekday_checks, 1):
                check.setChecked(number in d["schedule"].get("days", []))
            self.week_start.setCurrentIndex(d["schedule"].get("start", 1) - 1)
            self.week_end.setCurrentIndex(min(d["schedule"].get("end", 5), 7) - 1)
            self.days.setText(",".join(map(str, d["schedule"].get("days", [1]))))
            self.start.setValue(d["schedule"].get("start", 1))
            self.end.setValue(d["schedule"].get("end", 7))
            for sid, c in self.shifts:
                c.setChecked(sid in d["shifts"])
            if d["category"] == "SINGLE_SHIFTER":
                self.single_shift.setCurrentIndex(
                    self.single_shift.findData(d["shifts"][0])
                )
            self.category.setEnabled(False)
            effective = date.fromisoformat(
                d["schedule"].get("anchor_date", template["effective"])
            )
            if not occurrence and effective < store.today() and not d["schedule"].get(
                "based_on_start_date"
            ):
                effective = store.default_revision_start(d["category"])
            self.activation.setDate(
                QDate(effective.year, effective.month, effective.day)
            )
            if occurrence:
                self.load_existing_deadline(occurrence)
                self.note.setText("Changes apply to this job and are recorded in Task History.")
        elif self.shifts:
            self.shifts[0][1].setChecked(True)
        if not template:
            self.category_changed(self.category.currentText())
        self.update_schedule_key()
        self.update_deadline_preview()

    def load_existing_deadline(self, occurrence):
        due = occurrence["due"]
        preset = occurrence["data"].get("deadline_preset") if due else "NONE"
        if due:
            day = (parse(due) - timedelta(microseconds=1)).astimezone(self.s.zone).date()
            self.deadline_date.setDate(QDate(day.year, day.month, day.day))
            if not preset or preset == "NONE" or self.deadline.findData(preset) < 0:
                preset = "KEEP"
                self.deadline.addItem("Keep current deadline", preset)
        self.deadline.setCurrentIndex(self.deadline.findData(preset))
        self.initial_deadline_selection = (preset, self.deadline_date.date())

    def update_reset_preview(self):
        category = self.category.currentData() or self.category.currentText()
        self.schedule_form.setRowVisible(
            self.reset_date, category in ("WEEKLY", "MONTHLY")
        )
        if category not in ("WEEKLY", "MONTHLY"):
            return
        start = self.activation.date().toPython()
        mode = self.mode.currentData()
        if mode == "START_DATE":
            reset = automatic_reset_date(category, start)
            if (
                self.template
                and self.template["data"]["schedule"].get("based_on_start_date")
                and self.template["data"]["schedule"].get("anchor_date")
                == start.isoformat()
                and start <= self.s.today()
            ):
                reset = self.s.next_reset_date(self.template["task_id"]) or reset
            repeat = (
                "every seven days"
                if category == "WEEKLY"
                else f"on day {start.day} of each month (short months use their last day)"
            )
            self.reset_date.setText(
                f"{reset.isoformat()} ({reset.strftime('%A')}) — repeats {repeat}."
            )
            return
        try:
            schedule = {"mode": mode}
            if mode == "WEEKDAYS":
                schedule["days"] = [
                    n for n, c in enumerate(self.weekday_checks, 1) if c.isChecked()
                ]
            elif mode == "DATES":
                schedule["days"] = [int(v.strip()) for v in self.days.text().split(",")]
            elif mode == "WINDOW":
                schedule.update(
                    start=(
                        self.week_start.currentData()
                        if category == "WEEKLY"
                        else self.start.value()
                    ),
                    end=(
                        self.week_end.currentData()
                        if category == "WEEKLY"
                        else self.end.value()
                    ),
                )
            else:
                raise ValueError("Choose a schedule")
            for offset in range(1, 63):
                day = start + timedelta(days=offset)
                if self.s.candidate({"category": category, "schedule": schedule}, day):
                    self.reset_date.setText(
                        f"{day.isoformat()} ({day.strftime('%A')}) — next occurrence under the selected schedule."
                    )
                    return
            self.reset_date.setText("Choose at least one scheduled day.")
        except (ValueError, KeyError, TypeError):
            self.reset_date.setText(
                "Choose a valid schedule to see its next occurrence."
            )

    def selected_shifts(self):
        if self.category.currentData() == "SINGLE_SHIFTER":
            return [self.single_shift.currentData()]
        return [sid for sid, checkbox in self.shifts if checkbox.isChecked()]

    def selected_deadline(self):
        category = self.category.currentData() or self.category.currentText()
        if category not in MANUAL_CATEGORIES:
            return None
        preset = self.deadline.currentData()
        if self.occurrence and (
            preset == "KEEP"
            or self.initial_deadline_selection == (preset, self.deadline_date.date())
        ):
            due = self.occurrence["due"]
            return parse(due) if due else None
        return self.s.resolve_deadline(
            preset,
            self.selected_shifts(),
            self.deadline_date.date().toPython(),
        )

    def update_deadline_preview(self, *_):
        manual = (
            self.category.currentData() or self.category.currentText()
        ) in MANUAL_CATEGORIES
        self.schedule_form.setRowVisible(self.deadline, manual)
        self.schedule_form.setRowVisible(
            self.deadline_date, manual and self.deadline.currentData() == "CUSTOM"
        )
        self.schedule_form.setRowVisible(self.deadline_preview, manual)
        try:
            value = self.selected_deadline()
            text = (
                "No deadline"
                if value is None
                else display_time(value, self.s.zone) + " (shop time)"
            )
            if value and self.deadline.currentData() == "CUSTOM":
                text = "End of selected day (midnight): " + text
            self.deadline_preview.setText(text)
        except ValueError as error:
            self.deadline_preview.setText(str(error))

    def update_schedule_key(self, *_):
        category = self.category.currentData() or self.category.currentText()
        mode = self.mode.currentData()
        form = self.schedule_form
        form.setRowVisible(
            self.weekday_box, category == "WEEKLY" and mode == "WEEKDAYS"
        )
        form.setRowVisible(self.week_range, category == "WEEKLY" and mode == "WINDOW")
        form.setRowVisible(self.days, category == "MONTHLY" and mode == "DATES")
        form.setRowVisible(self.month_range, category == "MONTHLY" and mode == "WINDOW")
        form.labelForField(self.shift_layout).setText(
            "Assigned shifts (optional)"
            if category == "CARRYOVER"
            else "Assigned shifts *"
        )
        form.setRowVisible(self.shift_layout, category != "SINGLE_SHIFTER")
        form.setRowVisible(self.single_shift, category == "SINGLE_SHIFTER")
        for control in (self.scope, self.transfer, self.activation):
            form.setRowVisible(control, category != "SINGLE_SHIFTER")
        if category == "WEEKLY" and mode == "START_DATE":
            self.schedule_key.setText(
                "Do this task once each week on the start date's weekday. The reset date is when a fresh task appears; it is not a week-long completion window."
            )
        elif category == "MONTHLY" and mode == "START_DATE":
            self.schedule_key.setText(
                "Do this task once each month on the start date's day of the month. The reset date is when a fresh task appears; it is not a month-long completion window."
            )
        elif category == "WEEKLY":
            if mode == "WINDOW":
                self.schedule_key.setText(
                    f"Complete once during {self.week_start.currentText()} through {self.week_end.currentText()} each week. For example: Monday through Friday, or Monday through Thursday."
                )
            else:
                selected = ", ".join(
                    c.text() for c in self.weekday_checks if c.isChecked()
                )
                self.schedule_key.setText(
                    "A separate task is due each selected day: "
                    + (selected or "Choose at least one day")
                    + "."
                )
        elif category == "MONTHLY":
            self.schedule_key.setText(
                "Numbers are dates of the month. For example: 1,15 means the 1st and 15th. Dates past month-end use its last day."
            )
        elif category == "DAILY":
            self.schedule_key.setText("A new task is due every day.")
        elif category == "SINGLE_SHIFTER":
            self.schedule_key.setText(
                "One task for the selected shift only. Unfinished work returns to that same shift each day until completed. No recurring copies or automatic transfers."
            )
        else:
            self.schedule_key.setText(
                "Carry Over stays open for the assigned shifts until completed. "
                "Shift handoff is unavailable for Carry Over tasks."
            )

        self.update_reset_preview()

    def category_changed(self, c):
        c = self.category.currentData() or c
        if c == "CARRYOVER" and self.template is None:
            for _, check in self.shifts:
                check.setChecked(True)
        self.mode.blockSignals(True)
        self.mode.clear()
        options = {
            "DAILY": [("Every day", "EVERY_DAY")],
            "WEEKLY": [
                ("Every week from start date", "START_DATE"),
                ("Individual days", "WEEKDAYS"),
                ("Once during a weekly window", "WINDOW"),
            ],
            "MONTHLY": [
                ("Every month from start date", "START_DATE"),
                ("Specific dates of the month", "DATES"),
                ("Once during a monthly window", "WINDOW"),
            ],
            "CARRYOVER": [("Ongoing goal", "EVERY_DAY")],
            "SINGLE_SHIFTER": [("One task for one shift", "ONCE")],
        }
        for label, value in options[c]:
            self.mode.addItem(label, value)
        self.mode.blockSignals(False)
        self.scope.setEnabled(c not in MANUAL_CATEGORIES)
        self.transfer.setEnabled(c not in MANUAL_CATEGORIES)
        if c in MANUAL_CATEGORIES:
            self.transfer.setChecked(False)
        self.activation.setEnabled(c not in MANUAL_CATEGORIES)
        if c == "SINGLE_SHIFTER":
            self.scope.setCurrentText("SHARED")
        self.mode.setEnabled(c in ("WEEKLY", "MONTHLY"))
        self.deadline.setEnabled(c in MANUAL_CATEGORIES)
        self.update_schedule_key()
        self.update_deadline_preview()

    def save(self):
        try:
            require_form_fields(
                ("Title", self.title),
                ("GOAL / Objective", self.goal),
                ("Director name", self.director),
                ("MAN number", self.name),
            )
            mode = self.mode.currentData()
            schedule = {"mode": mode}
            if mode == "START_DATE":
                anchor = self.activation.date().toPython()
                category = self.category.currentText()
                schedule = {
                    "mode": "WEEKDAYS" if category == "WEEKLY" else "DATES",
                    "days": [
                        anchor.isoweekday() if category == "WEEKLY" else anchor.day
                    ],
                    "based_on_start_date": True,
                    "anchor_date": anchor.isoformat(),
                }
            if mode == "WEEKDAYS":
                schedule["days"] = [
                    n for n, c in enumerate(self.weekday_checks, 1) if c.isChecked()
                ]
                if not schedule["days"]:
                    raise ValueError(
                        "Choose at least one weekday, such as Monday or Tuesday."
                    )
            if mode == "DATES":
                schedule["days"] = sorted(
                    set(int(x.strip()) for x in self.days.text().split(","))
                )
            if mode == "WINDOW":
                if self.category.currentText() == "WEEKLY":
                    schedule.update(
                        start=self.week_start.currentData(),
                        end=self.week_end.currentData(),
                    )
                    if schedule["start"] > schedule["end"]:
                        raise ValueError(
                            "Choose an end day on or after the start day, such as Monday through Friday."
                        )
                else:
                    schedule.update(start=self.start.value(), end=self.end.value())
            d = dict(
                title=self.title.text(),
                objective=self.goal.toPlainText(),
                category=self.category.currentData() or self.category.currentText(),
                director_type=self.authority.currentText(),
                director_name=self.director.text(),
                shifts=self.selected_shifts(),
                scope=self.scope.currentText(),
                transfer=self.transfer.isChecked(),
                schedule=schedule,
            )
            deadline = self.selected_deadline()
            if deadline is not None:
                d["deadline"] = stamp(deadline)
                preset = self.deadline.currentData()
                if preset != "KEEP":
                    d["deadline_preset"] = preset
            if self.occurrence:
                require_form_fields(("Reason", self.reason))
                self.s.edit_one_time_task(
                    self.occurrence["id"], d, self.name.text(), self.reason.text(),
                    expected_version=self.occurrence["version"],
                )
                self.accept()
                return
            if self.template and d["category"] in MANUAL_CATEGORIES:
                raise ValueError(
                    "A recurring template cannot be saved as a one-time task."
                )
            effective = self.activation.date().toString("yyyy-MM-dd")
            if (
                self.template
                and mode == "START_DATE"
                and self.template["data"]["schedule"].get("anchor_date") == effective
                and date.fromisoformat(effective) < self.s.today()
            ):
                effective = self.s.today().isoformat()
            self.s.save_task(
                d,
                self.name.text(),
                self.template["task_id"] if self.template else None,
                effective,
            )
            self.accept()
        except Exception as e:
            self.error.setText(str(e))


class WorkDialog(QDialog):
    def __init__(self, s, oid, parent=None, *, read_only=False):
        super().__init__(parent)
        self.command_id = str(uuid.uuid4())
        self.s = s
        self.o = s.get(oid)
        o = self.o
        d = o["data"]
        self.setWindowTitle(d["title"])
        if read_only:
            self.setWindowFlag(Qt.WindowType.WindowMaximizeButtonHint)
            available = self.screen().availableGeometry()
            self.resize(
                min(1100, int(available.width() * 0.94)),
                int(available.height() * 0.94),
            )
        else:
            self.resize(650, 650)
        root = QVBoxLayout(self)
        summary = (
            f"GOAL: {d['objective']}\nDirected by {d['director_type']}: {d['director_name']}\nScheduled: {o['scheduled']} | {o['state']}\nSTILL NEEDED: {o['remaining']}"
        )
        assigned = assignment_ids(o)
        self.shift_badge = QLabel("Assigned: " + assignment_text(s, assigned))
        color = shift_style(assigned[0] if len(set(assigned)) == 1 else None)
        self.shift_badge.setStyleSheet(
            f"background-color:{color['background']};color:{color['foreground']};border-left:5px solid {color['accent']};padding:6px;"
        )
        root.addWidget(self.shift_badge)
        self.lock_notice = QLabel()
        self.lock_notice.setWordWrap(True)
        self.lock_notice.setStyleSheet(
            "background: #fff0bd; color: #503500; padding: 8px; font-weight: bold;"
        )
        root.addWidget(self.lock_notice)
        if not read_only:
            summary_label = QLabel(summary)
            summary_label.setTextFormat(Qt.TextFormat.PlainText)
            summary_label.setWordWrap(True)
            root.addWidget(summary_label)
        self.timeline = QPlainTextEdit()
        self.timeline.setReadOnly(True)
        events = [e for e in s.history() if e["occurrence_id"] == oid]
        history = "\n\n".join(
            f"#{e['id']} {display_time(e['at'], s.zone)} · {e['shift_name']} · {e['actor'] or 'System'} · {e['kind']}\n{readable_event(e)}"
            for e in events
        )
        self.timeline.setPlainText(f"{summary}\n\n{history}" if read_only else history)
        root.addWidget(self.timeline, 1)
        if read_only:
            self.lock_notice.hide()
            button("Close", self.reject, root)
            return
        f = QFormLayout()
        root.addLayout(f)
        self.name = QLineEdit()
        self.accomplished = QPlainTextEdit()
        self.remaining = QPlainTextEdit(o["remaining"])
        self.accomplished.setMaximumHeight(70)
        self.remaining.setMaximumHeight(70)
        f.addRow("MAN number *", self.name)
        f.addRow("Accomplished this shift * (for progress)", self.accomplished)
        self.remaining_label = QLabel("Still needs to be completed * (for progress)")
        f.addRow(self.remaining_label, self.remaining)
        self.goal_done = QCheckBox("The overall GOAL has been completed")
        root.addWidget(self.goal_done)
        self.goal_done.toggled.connect(
            lambda completed: self.remaining_label.setText(
                "Still needs to be completed (optional)"
                if completed
                else "Still needs to be completed * (for progress)"
            )
        )
        self.required_note = QLabel(
            "* Required for the selected action. MAN number is required to sign off or submit progress. Accomplished and remaining work are required for progress updates; remaining work is optional when the GOAL is completed."
        )
        self.required_note.setWordWrap(True)
        root.addWidget(self.required_note)
        self.error = QLabel()
        root.addWidget(self.error)
        row = QHBoxLayout()
        root.addLayout(row)
        self.work_buttons = []
        if o["state"] in OPEN:
            self.work_buttons.append(button("Submit progress", self.progress, row))
            if d["category"] != "CARRYOVER":
                self.work_buttons.append(button("Complete task", self.complete, row))
            button("Cancel task", lambda: self.state("CANCELLED"), row)
        else:
            button("Reopen", lambda: self.state("IN_PROGRESS"), row)
        button("Correct history", self.correction, row)
        button("Amend / reassign", self.amend, row)
        button("Close", self.reject, row)
        root.addWidget(
            QLabel(
                "Typed names are operational sign-offs, not authenticated digital signatures."
            )
        )

        self.refresh_access()
        self.access_timer = QTimer(self)
        self.access_timer.timeout.connect(self.refresh_access)
        self.access_timer.start(1000)
        self.finished.connect(self.access_timer.stop)

    def refresh_access(self):
        reason = (
            self.s.work_lock_reason(self.s.get(self.o["id"]))
            if self.work_buttons
            else ""
        )
        self.lock_notice.setText(reason)
        self.lock_notice.setVisible(bool(reason))
        for action in self.work_buttons:
            action.setEnabled(not reason)
            action.setToolTip(reason)

    def run(self, fn):
        try:
            require_form_fields(("MAN number", self.name))
            fn()
            self.accept()
        except Exception as e:
            self.error.setText(str(e))

    def progress(self):
        def submit():
            require_form_fields(("Accomplished this shift", self.accomplished))
            if not self.goal_done.isChecked():
                require_form_fields(("Still needs to be completed", self.remaining))
            self.s.progress(
                self.o["id"],
                self.name.text(),
                self.accomplished.toPlainText(),
                self.remaining.toPlainText(),
                self.goal_done.isChecked(),
                self.o["version"],
                command_id=self.command_id,
            )

        self.run(submit)

    def complete(self):
        self.run(
            lambda: self.s.complete(
                self.o["id"],
                self.name.text(),
                self.o["version"],
                command_id=self.command_id,
            )
        )

    def state(self, state):
        reason, ok = QInputDialog.getText(self, "Reason", "Reason for this change")
        if ok:
            self.run(
                lambda: self.s.change_state(
                    self.o["id"],
                    state,
                    self.name.text(),
                    reason,
                    self.remaining.toPlainText(),
                )
            )

    def correction(self):
        eid, ok = QInputDialog.getInt(
            self, "Correct history", "Event ID shown in timeline", 1, 1
        )
        if not ok:
            return
        if not any(
            e["id"] == eid and e["occurrence_id"] == self.o["id"]
            for e in self.s.history()
        ):
            self.error.setText("Choose an event from this task")
            return
        field, ok = QInputDialog.getItem(
            self,
            "Correction",
            "Field",
            ["remaining", "accomplished", "actor"],
            0,
            False,
        )
        if not ok:
            return
        text, ok = QInputDialog.getMultiLineText(self, "Correction", "Replacement text")
        if not ok:
            return
        reason, ok = QInputDialog.getText(self, "Correction", "Reason")
        if ok:
            self.run(
                lambda: self.s.correct(eid, self.name.text(), reason, {field: text})
            )

    def amend(self):
        field, ok = QInputDialog.getItem(
            self,
            "Amend task",
            "Field",
            ["title", "objective", "director_name", "due", "shifts"],
            0,
            False,
        )
        if not ok:
            return
        text, ok = QInputDialog.getText(
            self,
            "Amend task",
            "New value (due: ISO timestamp; shifts: comma-separated IDs)",
        )
        if not ok:
            return
        reason, ok = QInputDialog.getText(self, "Amend task", "Reason")
        if ok:
            self.run(
                lambda: self.s.amend(
                    self.o["id"], self.name.text(), reason, field, text
                )
            )


class Window(QMainWindow):
    def __init__(self, s):
        super().__init__()
        self.s = s
        self.setWindowTitle("Shop Task Manager")
        self.resize(1150, 800)
        self.tabs = QTabWidget()
        container = QWidget()
        outer = QVBoxLayout(container)
        self.shift_legend = QLabel()
        self.shift_legend.setWordWrap(True)
        outer.addWidget(self.shift_legend)
        outer.addWidget(self.tabs)
        self.setCentralWidget(container)
        self.today_page = QWidget()
        self.tabs.addTab(self.today_page, "Today's Tasks")
        layout = QVBoxLayout(self.today_page)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.day = QDateEdit(
            QDate.fromString(s.instance(s.now())["date"], "yyyy-MM-dd")
        )
        self.day.setCalendarPopup(True)
        self.day.setDisplayFormat("yyyy-MM-dd")
        bar.addWidget(self.day)
        self.shift = QComboBox()
        bar.addWidget(self.shift)
        button("Today", self.go_today, bar)
        button("Refresh", self.refresh, bar)
        self.info = QLabel()
        layout.addWidget(self.info)
        self.today = table(
            [
                "ID",
                "Done",
                "Category",
                "Task / GOAL",
                "Director",
                "Scheduled",
                "Due",
                "Status",
                "Still needed",
                "Assigned shifts",
            ]
        )
        layout.addWidget(self.today)
        button("Open / sign off / update progress", self.open_selected, layout)
        self.today.cellDoubleClicked.connect(lambda *_: self.open_selected())
        self.today.cellClicked.connect(
            lambda r, c: self.open_selected() if c == 1 else None
        )
        self.day.dateChanged.connect(lambda *_: self.refresh())
        self.shift.currentIndexChanged.connect(lambda *_: self.refresh())
        task_page = QWidget()
        self.tabs.addTab(task_page, "Task Management")
        l = QVBoxLayout(task_page)
        self.task_shift_legend = QLabel()
        self.task_shift_legend.setWordWrap(True)
        l.addWidget(self.task_shift_legend)
        self.tabs.currentChanged.connect(
            lambda _: self.shift_legend.setVisible(self.tabs.currentWidget() is not task_page)
        )
        bar = QHBoxLayout()
        l.addLayout(bar)
        button("Add task", self.add_task, bar)
        button("Edit task", self.edit_task, bar)
        button("Deactivate template", self.deactivate, bar)
        button("Delete task", self.delete_task, bar)
        self.tasks = table(
            [
                "Task ID",
                "Title",
                "Category",
                "Directed by",
                "Schedule",
                "Active",
                "Assigned shifts",
                "Start date",
                "Reset date",
            ]
        )
        l.addWidget(self.tasks)
        self.tasks.cellDoubleClicked.connect(self.open_managed_job)
        page = QWidget()
        self.tabs.addTab(page, "Monthly Calendar")
        l = QVBoxLayout(page)
        self.calendar = QCalendarWidget()
        self.calendar.setGridVisible(True)
        l.addWidget(self.calendar)
        self.calendar.selectionChanged.connect(self.calendar_day)
        self.calendar.currentPageChanged.connect(
            lambda *_: self.refresh_calendar_marks()
        )
        self.calendar_marked_dates = set()
        self.calendar_day_note = QLabel()
        self.calendar_day_note.setWordWrap(True)
        l.addWidget(self.calendar_day_note)
        self.days_off_button = button("Set days off / holidays", self.edit_days_off, l)
        l.addWidget(
            QLabel(
                "Past dates: gray • Today: green and bold • Future dates: white • Days off: amber and underlined. "
                "Selected date: blue. Dates refer to the shift’s starting day."
            )
        )
        self.cal_rows = table(
            ["ID", "Scheduled", "Title", "State", "Due", "Assigned shifts"]
        )
        l.addWidget(self.cal_rows)
        button("Open selected day in Today's Tasks", self.calendar_open, l)
        page = QWidget()
        self.tabs.addTab(page, "Task History")
        l = QVBoxLayout(page)
        bar = QHBoxLayout()
        l.addLayout(bar)
        self.search = QLineEdit()
        self.search.setPlaceholderText(
            "Search task, date, shift, MAN number, director, status or event"
        )
        bar.addWidget(self.search)
        self.search.textChanged.connect(self.refresh_history)
        button("Export history CSV", lambda: self.export(self.history_table), bar)
        filters = QHBoxLayout()
        l.addLayout(filters)
        self.history_from = QDateEdit(QDate(2000, 1, 1))
        self.history_to = QDateEdit(QDate.currentDate().addYears(1))
        self.history_name = QLineEdit()
        self.history_name.setPlaceholderText("MAN number / previous name")
        self.history_director = QLineEdit()
        self.history_director.setPlaceholderText("Directing authority")
        self.history_shift = QLineEdit()
        self.history_shift.setPlaceholderText("Shift name")
        self.history_status = QComboBox()
        self.history_status.addItems(
            ["All states", "OPEN", "IN_PROGRESS", "COMPLETED", "CANCELLED"]
        )
        for widget in [
            self.history_from,
            self.history_to,
            self.history_name,
            self.history_director,
            self.history_shift,
            self.history_status,
        ]:
            filters.addWidget(widget)
        button("Apply filters", self.refresh_history, filters)
        self.history_table = table(
            [
                "Job title",
                "Event ID",
                "Occurrence",
                "Recorded (shop time)",
                "Effective (shop time)",
                "Event",
                "MAN number / previous name",
                "Shift",
                "Details",
            ]
        )
        l.addWidget(self.history_table)
        self.history_table.cellDoubleClicked.connect(self.open_history_job)
        page = QWidget()
        self.tabs.addTab(page, "Reports")
        l = QVBoxLayout(page)
        bar = QHBoxLayout()
        l.addLayout(bar)
        self.month = QDateEdit(QDate.currentDate())
        self.month.setDisplayFormat("yyyy-MM")
        self.month.setCalendarPopup(True)
        bar.addWidget(self.month)
        self.report_kind = QComboBox()
        self.report_kind.addItems(
            [
                "Monthly completion",
                "Outstanding goals",
                "Overdue tasks",
                "Shift completions",
            ]
        )
        bar.addWidget(self.report_kind)
        button("Generate", self.reports, bar)
        button("Export CSV", lambda: self.export(self.report_table), bar)
        self.report_label = QLabel()
        l.addWidget(self.report_label)
        self.report_table = table(
            ["ID", "Title", "Category", "Scheduled", "State", "Deadline", "Remaining"]
        )
        l.addWidget(self.report_table)
        page = QWidget()
        self.tabs.addTab(page, "Settings")
        l = QVBoxLayout(page)
        self.settings_label = QLabel()
        l.addWidget(self.settings_label)
        self.shift_table = table(
            ["ID", "Name", "Shift start time", "Currently in effect"]
        )
        l.addWidget(self.shift_table)
        bar = QHBoxLayout()
        l.addLayout(bar)
        button("Add shift", self.add_shift, bar)
        button("Rename / change time", self.edit_shift, bar)
        button("Retire shift", self.retire_shift, bar)
        button("Back up now", self.backup, l)
        button("Restore backup", self.restore, l)
        l.addWidget(
            QLabel(
                "Retirement requires a replacement for open work. Historical activity retains original names."
            )
        )
        l.addStretch()
        self.grab_tab = GrabBagTab(self.s, self)
        self.tabs.addTab(self.grab_tab, "Grab Bag")
        self.tabs.currentChanged.connect(
            lambda _: (
                self.grab_tab.lock()
                if self.tabs.currentWidget() is not self.grab_tab
                else None
            )
        )
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.refresh)
        self.timer.start(60000)
        self.refresh_shifts()
        self.go_today()

    def guarded(self, fn):
        try:
            fn()
        except Exception as e:
            QMessageBox.warning(self, "Operation failed", str(e))

    def refresh_shifts(self):
        old = self.shift.currentData()
        self.shift.blockSignals(True)
        self.shift.clear()
        self.shift.addItem("All shifts", None)
        for s in self.s.shifts():
            self.shift.addItem(s["name"], s["id"])
        self.shift.setCurrentIndex(max(0, self.shift.findData(old)))
        self.shift.blockSignals(False)
        tint_shift_combo(self.shift)
        legend = shift_legend_text(self.s.shifts())
        self.shift_legend.setText(legend)
        self.task_shift_legend.setText(legend)

    def go_today(self):
        sh = self.s.instance(self.s.now())
        self.day.blockSignals(True)
        self.day.setDate(QDate.fromString(sh["date"], "yyyy-MM-dd"))
        self.day.blockSignals(False)
        self.shift.setCurrentIndex(self.shift.findData(sh["id"]))
        self.refresh()

    def refresh(self):
        self.guarded(self._refresh)

    def _refresh(self):
        self.s.reconcile()
        self.refresh_shifts()
        day = self.day.date().toString("yyyy-MM-dd")
        sh = self.s.instance(self.s.now())
        live = day == sh["date"] and self.shift.currentData() == sh["id"]
        all_shifts = self.shift.currentData() is None
        context = (
            "All shifts — sign-off uses actual current shift"
            if all_shifts
            else (
                "Current shift"
                if live
                else "Browsing — sign-off uses actual current shift"
            )
        )
        self.info.setText(
            f"{context} · Actual: {sh['name']} {sh['date']} · {self.s.now().astimezone(self.s.zone).strftime('%Y-%m-%d %H:%M')} · {self.s.zone}"
        )
        rows = self.s.checklist(day, self.shift.currentData())
        fill(
            self.today,
            [
                (
                    o["id"],
                    "☑" if o["state"] == "COMPLETED" else "☐",
                    category_label(o["data"]["category"]),
                    o["data"]["title"],
                    o["data"]["director_type"] + ": " + o["data"]["director_name"],
                    o["scheduled"],
                    display_time(o["due"], self.s.zone),
                    (
                        "OVERDUE · "
                        if o["state"] in OPEN
                        and o["due"]
                        and parse(o["due"]) <= self.s.now()
                        else ""
                    )
                    + o["state"],
                    o["remaining"],
                    assignment_text(self.s, assignment_ids(o)),
                )
                for o in rows
            ],
        )
        for row, o in enumerate(rows):
            paint_shift_row(
                self.today,
                row,
                assignment_ids(o) if all_shifts else [self.shift.currentData()],
            )
            reason = (
                self.s.work_lock_reason(o)
                if o["state"] in OPEN and day == sh["date"]
                else ""
            )
            status = self.today.item(row, 7)
            if reason:
                status.setText(status.text() + " · Job locked")
            status.setToolTip(reason)
            item = self.today.item(row, 1)
            item.setToolTip(reason or "Open task to sign off or update progress")
            item.setText("")
            item.setCheckState(
                Qt.CheckState.Checked
                if o["state"] == "COMPLETED"
                else Qt.CheckState.Unchecked
            )
        self.refresh_task_management()
        self.grab_tab.refresh_if_unlocked()
        self.refresh_history()
        self.reports()
        self.calendar_day()
        editable = self.s.editable_shifts()
        current = {s["id"]: s for s in self.s.shifts()}

        def shift_time(shift):
            return QTime(shift["start"] // 60, shift["start"] % 60).toString("h:mm AP")

        fill(
            self.shift_table,
            [
                (
                    s["id"],
                    s["name"],
                    shift_time(s),
                    (
                        shift_time(current[s["id"]])
                        if s["id"] in current
                        else "Not active yet"
                    ),
                )
                for s in editable
            ],
        )
        for row, shift in enumerate(editable):
            paint_shift_row(self.shift_table, row, [shift["id"]])
        pending = self.s.setting("pending_plan")
        plan_note = (
            "Pending changes take effect "
            + display_time(json.loads(pending)["effective"], self.s.zone)
            + " (shop time). You can keep editing these saved times."
            if pending
            else "These shift times are currently in effect. Changes take effect at the next midnight."
        )
        self.settings_label.setText(
            f"{plan_note}\nData: {self.s.path}\nTimezone: {self.s.zone}\nLast automatic backup: {self.s.setting('last_backup','None')}"
        )
        self.settings_label.setWordWrap(True)
        key = self.s.today().isoformat()
        if self.s.setting("last_backup") != key:
            folder = self.s.path.parent / "backups"
            self.s.backup(folder / (key + ".sqlite3"))
            with self.s.tx():
                self.s.set("last_backup", key)
            for p in sorted(folder.glob("????-??-??.sqlite3"))[:-30]:
                p.unlink()

    def refresh_task_management(self):
        table = self.tasks
        current = table.item(table.currentRow(), 0)
        selected_id = current.text() if current and current.isSelected() else None
        scrollbar = table.verticalScrollBar()
        scroll_position = scrollbar.value()
        templates = sorted(
            self.s.templates(), key=lambda task: CATEGORIES.index(task["data"]["category"])
        )
        one_time = self.s.one_time_occurrences()
        templates = [
            dict(t, data=one_time[t["task_id"]]["data"]) if t["task_id"] in one_time else t
            for t in templates
        ]
        assignments = [
            assignment_ids(one_time[t["task_id"]])
            if t["task_id"] in one_time
            else t["data"]["shifts"]
            for t in templates
        ]
        table.clearSpans()
        table.setRowCount(0)
        fill(
            self.tasks,
            [
                (
                    t["task_id"],
                    t["data"]["title"],
                    category_label(t["data"]["category"]),
                    t["data"]["director_type"] + ": " + t["data"]["director_name"],
                    schedule_description(t["data"]),
                    bool(t["active"]),
                    assignment_text(self.s, shifts),
                    t["data"]["schedule"].get("anchor_date", t["effective"]),
                    self.reset_date_text(t),
                )
                for t, shifts in zip(templates, assignments)
            ],
        )
        for row, shifts in enumerate(assignments):
            paint_shift_row(self.tasks, row, shifts)
            table.item(row, 1).setToolTip("Double-click to view job information")
        divider = sum(t["data"]["category"] not in MANUAL_CATEGORIES for t in templates)
        for row, end, title in (
            (divider, len(templates), "Non-Recurring Tasks"),
            (0, divider, "Recurring Tasks"),
        ):
            if row == end:
                continue
            table.insertRow(row)
            header = QTableWidgetItem(title)
            header.setFlags(Qt.ItemFlag.ItemIsEnabled)
            header.setBackground(table.palette().button())
            header.setForeground(table.palette().buttonText())
            font = header.font()
            font.setBold(True)
            header.setFont(font)
            table.setItem(row, 0, header)
            table.setSpan(row, 0, 1, table.columnCount())
        if selected_id:
            for row in range(table.rowCount()):
                if table.item(row, 0).text() == selected_id:
                    table.selectRow(row)
                    break
        scrollbar.setValue(scroll_position)

    def reset_date_text(self, template):
        if not template["active"]:
            return "Inactive"
        if template["data"]["category"] in MANUAL_CATEGORIES:
            return "Does not reset"
        reset = self.s.next_reset_date(template["task_id"])
        return (
            f"{reset.isoformat()} ({reset.strftime('%A')})"
            if reset
            else "No upcoming reset"
        )

    def selected(self, t):
        item = t.item(t.currentRow(), 0)
        if not item or not item.text() or not item.flags() & Qt.ItemFlag.ItemIsSelectable:
            raise ValueError("Select a row first")
        return int(item.text())

    def open_selected(self):
        self.guarded(lambda: self.open_work(self.selected(self.today)))

    def open_work(self, oid):
        sh = self.s.instance(self.s.now())
        if self.day.date().toString("yyyy-MM-dd") != sh["date"]:
            raise ValueError("Return to Today to act on this task")
        WorkDialog(self.s, oid, self).exec()
        self.refresh()

    def add_task(self):
        Editor(self.s, self).exec()
        self.refresh()

    def open_managed_job(self, row, _column):
        item = self.tasks.item(row, 0)
        if not item or not item.flags() & Qt.ItemFlag.ItemIsSelectable:
            return

        def open_job():
            tid = int(item.text())
            occurrence = self.s.one_time_occurrences().get(tid)
            if occurrence:
                task = dict(occurrence["data"], shifts=assignment_ids(occurrence))
            else:
                task = self.s.latest(tid)["data"]
            self.show_job_template(task["title"], task)

        self.guarded(open_job)

    def edit_task(self):
        self.guarded(lambda: self._edit_task())

    def _edit_task(self):
        tid = self.selected(self.tasks)
        template = self.s.latest(tid)
        if template["data"]["category"] in MANUAL_CATEGORIES:
            occurrence = self.s.one_time_occurrences().get(tid)
            if not occurrence:
                raise ValueError("This one-time task has no issued job to reassign.")
            Editor(self.s, self, occurrence=occurrence).exec()
        else:
            Editor(self.s, self, template).exec()
        self.refresh()

    def delete_task(self):
        def go():
            tid = self.selected(self.tasks)
            occurrence = self.s.one_time_occurrences().get(tid)
            job = occurrence or self.s.latest(tid)
            title = job["data"]["title"]
            answer = QMessageBox.question(
                self,
                "Delete task",
                f"Delete {title} from Task Management?\n\n"
                "This stops future assignments. Already-issued tasks, sign-offs, and history remain. "
                "Unfinished issued tasks can still be completed or cancelled in Today's Tasks.",
                QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
                QMessageBox.StandardButton.No,
            )
            if answer != QMessageBox.StandardButton.Yes:
                return
            actor, ok = QInputDialog.getText(self, "Delete task", "MAN number *")
            if ok:
                self.s.delete_task(tid, actor)
                self.refresh()

        self.guarded(go)

    def deactivate(self):
        def go():
            tid = self.selected(self.tasks)
            name, ok = QInputDialog.getText(
                self,
                "Deactivate",
                "MAN number (open occurrences remain)",
            )
            if ok:
                self.s.deactivate(tid, name)
                self.refresh()

        self.guarded(go)

    def edit_days_off(self):
        dialog = DaysOffDialog(self.s, self.calendar.selectedDate(), self)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.refresh()

    def day_off_summary(self, day, rows):
        names = {
            s["id"]: s["name"]
            for s in self.s.shifts(self.s.boundary(date.fromisoformat(day), 0))
        }
        parts = [
            f"{'All shifts' if r['shift_id'] == 0 else names.get(r['shift_id'], 'Shift ' + str(r['shift_id']))} off — {r['reason']}"
            for r in rows
        ]
        return day + ": " + "; ".join(parts)

    def refresh_calendar_marks(self):
        for day in self.calendar_marked_dates:
            self.calendar.setDateTextFormat(
                QDate.fromString(day, "yyyy-MM-dd"), QTextCharFormat()
            )
        rows = self.s.db.execute(
            "SELECT * FROM work_days_off ORDER BY day,shift_id"
        ).fetchall()
        grouped = {}
        for row in rows:
            grouped.setdefault(row["day"], []).append(dict(row))
        first = QDate(self.calendar.yearShown(), self.calendar.monthShown(), 1)
        # Include neighboring-month dates shown in the calendar's six-week grid.
        visible = {
            first.addDays(offset).toString("yyyy-MM-dd")
            for offset in range(-7, first.daysInMonth() + 14)
        }
        self.calendar_marked_dates = visible | set(grouped)
        today = self.s.today().isoformat()
        for day in self.calendar_marked_dates:
            entries = grouped.get(day, [])
            past = day < today
            current = day == today
            background = "#d9dde3" if past else "#ffffff"
            foreground = "#59616c" if past else "#20252b"
            if entries:
                background = "#cbbc9f" if past else "#ffe1a3"
                foreground = "#60450d"
            if current:
                background = "#73d99a"
                foreground = "#103d24"
            style = QTextCharFormat()
            style.setBackground(QColor(background))
            style.setForeground(QColor(foreground))
            style.setFontWeight(700 if current else 400)
            style.setFontUnderline(bool(entries))
            state = "Today" if current else "Past date" if past else "Future date"
            style.setToolTip(
                state + (" — " + self.day_off_summary(day, entries) if entries else "")
            )
            self.calendar.setDateTextFormat(QDate.fromString(day, "yyyy-MM-dd"), style)

    def calendar_day(self):
        if not hasattr(self, "cal_rows"):
            return
        self.refresh_calendar_marks()
        day = self.calendar.selectedDate().toString("yyyy-MM-dd")
        rows = self.s.day_off_rows(day)
        self.calendar_day_note.setText(
            self.day_off_summary(day, rows)
            if rows
            else "No days off marked for this date."
        )
        self.days_off_button.setEnabled(day >= self.s.today().isoformat())
        cutoff = self.s.boundary(
            date.fromisoformat(day) + timedelta(days=1), 0
        ) - timedelta(microseconds=1)
        if day > self.s.today().isoformat():
            entries = self.s.preview(day)
        else:
            entries = []
            for original in self.s.occurrences():
                if original["data"].get("grab_bag") and original["scheduled"] == day:
                    occurrence = original
                else:
                    occurrence = self.s.as_of(original, min(cutoff, self.s.now()))
                if occurrence and (
                    occurrence["scheduled"] == day or occurrence["state"] in OPEN
                ):
                    entries.append(occurrence)
        fill(
            self.cal_rows,
            [
                (
                    o.get("id", "Planned"),
                    o["scheduled"],
                    o["data"]["title"],
                    o["state"],
                    display_time(o["due"], self.s.zone),
                    assignment_text(self.s, assignment_ids(o), cutoff),
                )
                for o in entries
            ],
        )
        for row, o in enumerate(entries):
            paint_shift_row(self.cal_rows, row, assignment_ids(o))

    def calendar_open(self):
        self.day.setDate(self.calendar.selectedDate())
        self.tabs.setCurrentIndex(0)

    def refresh_history(self):
        if not hasattr(self, "history_table"):
            return
        q = self.search.text().casefold()
        rows = []
        events = []
        task_titles = {}
        for e in self.s.history():
            o = self.s.get(e["occurrence_id"]) if e["occurrence_id"] else None
            title = e["data"].get("title")
            if e["task_id"] is not None and title:
                task_titles[e["task_id"]] = title
            if o:
                title = o["data"]["title"]
            elif not title:
                title = task_titles.get(e["task_id"], "")
            if q and q not in title.casefold() and q not in json.dumps(
                [e, o], ensure_ascii=False
            ).casefold():
                continue
            if (
                not self.history_from.date().toString("yyyy-MM-dd")
                <= parse(e["at"]).astimezone(self.s.zone).date().isoformat()
                <= self.history_to.date().toString("yyyy-MM-dd")
            ):
                continue
            if (
                self.history_name.text().casefold()
                not in (str(e["actor"]) + json.dumps(e["data"])).casefold()
            ):
                continue
            if (
                self.history_director.text().casefold()
                not in (
                    json.dumps(o["data"]) if o else json.dumps(e["data"])
                ).casefold()
            ):
                continue
            if (
                self.history_shift.text().casefold()
                not in str(e["shift_name"]).casefold()
            ):
                continue
            if self.history_status.currentIndex() > 0 and (
                not o or o["state"] != self.history_status.currentText()
            ):
                continue
            events.append(e)
            rows.append(
                (
                    title,
                    e["id"],
                    e["occurrence_id"],
                    display_time(e["at"], self.s.zone),
                    display_time(e["effective"], self.s.zone),
                    e["kind"],
                    e["actor"],
                    e["shift_name"],
                    readable_event(e),
                )
            )
        fill(self.history_table, rows)
        for row, event in enumerate(events):
            sid = event["shift_id"]
            paint_shift_row(self.history_table, row, [sid] if sid else [])
            item = self.history_table.item(row, 0)
            if item.text() and (event["occurrence_id"] or event["task_id"]):
                item.setData(Qt.ItemDataRole.UserRole, event)
                item.setToolTip("Double-click to view job information")
                font = item.font()
                font.setUnderline(True)
                item.setFont(font)

    def open_history_job(self, row, column):
        if column != 0:
            return
        item = self.history_table.item(row, column)
        event = item.data(Qt.ItemDataRole.UserRole) if item else None
        if event:
            self.guarded(lambda: self.show_history_job(item.text(), event))

    def show_history_job(self, title, event):
        if event["occurrence_id"]:
            WorkDialog(self.s, event["occurrence_id"], self, read_only=True).exec()
            return
        task = event["data"]
        if "objective" not in task:
            task = self.s.latest(event["task_id"])["data"]
        self.show_job_template(title, task)

    def show_job_template(self, title, task):
        dialog = QMessageBox(self)
        dialog.setWindowTitle(title)
        dialog.setTextFormat(Qt.TextFormat.PlainText)
        dialog.setText(
            f"GOAL: {task['objective']}\n"
            f"Directed by {task['director_type']}: {task['director_name']}\n"
            f"Category: {category_label(task['category'])}\n"
            f"Schedule: {schedule_description(task)}\n"
            f"Assigned shifts: {assignment_text(self.s, task['shifts'])}"
        )
        dialog.setStandardButtons(QMessageBox.StandardButton.Close)
        dialog.exec()

    def reports(self):
        if not hasattr(self, "report_kind"):
            return
        kind = self.report_kind.currentText()
        month = self.month.date().toString("yyyy-MM")
        first = date.fromisoformat(month + "-01")
        end = (first.replace(day=28) + timedelta(days=4)).replace(day=1)
        cutoff = min(self.s.now(), self.s.boundary(end, 0) - timedelta(microseconds=1))
        result = self.s.report(kind, month, cutoff)
        rows = result["rows"]
        self.report_label.setText(
            f"As of {display_time(cutoff, self.s.zone)} (shop time): {len(rows)} total; {result['completed']} completed; {result['cancelled']} cancelled; {result['on_time']} on time; rate {result['rate'] if result['rate'] is not None else 'N/A'}%"
        )
        if kind == "Shift completions":
            self.report_table.setColumnCount(2)
            self.report_table.setHorizontalHeaderLabels(
                ["Performing shift", "Distinct completions"]
            )
            fill(self.report_table, result["shifts"].items())
            events = self.s.history()
            for row, name in enumerate(result["shifts"]):
                ids = {
                    e["shift_id"]
                    for e in events
                    if e["kind"] == "COMPLETED" and e["shift_name"] == name
                }
                paint_shift_row(self.report_table, row, ids)
            return
        self.report_table.setColumnCount(8)
        self.report_table.setHorizontalHeaderLabels(
            [
                "ID",
                "Title",
                "Category",
                "Scheduled",
                "State",
                "Deadline",
                "Remaining",
                "Assigned shifts",
            ]
        )
        fill(
            self.report_table,
            [
                (
                    o["id"],
                    o["data"]["title"],
                    category_label(o["data"]["category"]),
                    o["scheduled"],
                    o["state"],
                    display_time(o["due"], self.s.zone),
                    o["remaining"],
                    assignment_text(self.s, assignment_ids(o), cutoff),
                )
                for o in rows
            ],
        )
        for row, o in enumerate(rows):
            paint_shift_row(self.report_table, row, assignment_ids(o))

    def export(self, t):
        path, _ = QFileDialog.getSaveFileName(self, "Export CSV", "", "CSV (*.csv)")
        if path:
            self.guarded(
                lambda: self.s.export(
                    path,
                    [t.horizontalHeaderItem(c).text() for c in range(t.columnCount())],
                    [
                        [
                            t.item(r, c).text() if t.item(r, c) else ""
                            for c in range(t.columnCount())
                        ]
                        for r in range(t.rowCount())
                    ],
                )
            )

    def shift_values(self, s=None):
        name, ok = QInputDialog.getText(
            self, "Shift", "Shift name", text=s["name"] if s else ""
        )
        if not ok:
            return
        dialog = QDialog(self)
        dialog.setWindowTitle("Shift start time")
        layout = QFormLayout(dialog)
        minute = s["start"] if s else 420
        time_edit = QTimeEdit(QTime(minute // 60, minute % 60), dialog)
        time_edit.setDisplayFormat("h:mm AP")
        layout.addRow("Shift start time", time_edit)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Ok | QDialogButtonBox.StandardButton.Cancel
        )
        buttons.accepted.connect(dialog.accept)
        buttons.rejected.connect(dialog.reject)
        layout.addRow(buttons)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            time = time_edit.time()
            return name.strip(), time.hour() * 60 + time.minute()

    def add_shift(self):
        self.guarded(lambda: self._shift_save())

    def edit_shift(self):
        self.guarded(lambda: self._shift_save(self.selected(self.shift_table)))

    def _shift_save(self, sid=None):
        self.s.reconcile()
        expected_plan = self.s.setting("pending_plan") or ""
        entries = self.s.editable_shifts()
        old = next((s for s in entries if s["id"] == sid), None)
        if sid and not old:
            raise ValueError(
                "The shift plan changed. Refresh and select the shift again."
            )
        values = self.shift_values(old)
        if values:
            name, minute = values
            if not name:
                raise ValueError("Name required")
            if sid:
                entries = [
                    dict(e, name=name, start=minute) if e["id"] == sid else e
                    for e in entries
                ]
            else:
                saved_max = self.s.db.execute(
                    "SELECT COALESCE(MAX(id),0) FROM shifts"
                ).fetchone()[0]
                new_id = max([saved_max] + [e["id"] for e in entries]) + 1
                entries.append({"id": new_id, "name": name, "start": minute})
            actor, ok = QInputDialog.getText(self, "Save shift plan", "MAN number")
            if not ok:
                return
            reason, ok = QInputDialog.getText(
                self, "Save shift plan", "Reason (effective next midnight)"
            )
            if not ok:
                return
            self.s.save_shift_plan(
                entries, {}, actor, reason, expected_plan=expected_plan
            )
            self.refresh_shifts()
            self.refresh()

    def retire_shift(self):
        def go():
            self.s.reconcile()
            expected_plan = self.s.setting("pending_plan") or ""
            sid = self.selected(self.shift_table)
            choices = [s for s in self.s.editable_shifts() if s["id"] != sid]
            if not choices:
                raise ValueError("At least one shift must remain")
            label, ok = QInputDialog.getItem(
                self,
                "Retire shift",
                "Replacement shift",
                [s["name"] for s in choices],
                0,
                False,
            )
            if not ok:
                return
            replacement = next(s["id"] for s in choices if s["name"] == label)
            actor, ok = QInputDialog.getText(self, "Retire shift", "MAN number")
            if not ok:
                return
            reason, ok = QInputDialog.getText(
                self, "Retire shift", "Reason (effective next midnight)"
            )
            if not ok:
                return
            self.s.save_shift_plan(
                choices, {sid: replacement}, actor, reason, expected_plan=expected_plan
            )
            self.refresh_shifts()
            self.go_today()

        self.guarded(go)

    def backup(self):
        p, _ = QFileDialog.getSaveFileName(self, "Back up", "", "SQLite (*.sqlite3)")
        if p:
            self.guarded(lambda: self.s.backup(p))

    def restore(self):
        p, _ = QFileDialog.getOpenFileName(self, "Restore", "", "SQLite (*.sqlite3)")
        if (
            p
            and QMessageBox.question(
                self,
                "Replace active database?",
                "Activity after this backup will leave the active database. A pre-restore copy will be preserved. Continue?",
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.guarded(
                lambda: (self.s.restore(p), self.refresh_shifts(), self.go_today())
            )
