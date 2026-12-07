"""Grab Bag administration. Issued tasks use the normal task screens."""

from PySide6.QtCore import QDate, QTimer, Qt
from PySide6.QtWidgets import (
    QApplication,
    QWidget,
    QVBoxLayout,
    QHBoxLayout,
    QFormLayout,
    QLabel,
    QPushButton,
    QLineEdit,
    QPlainTextEdit,
    QComboBox,
    QCheckBox,
    QSpinBox,
    QDateEdit,
    QDialog,
    QDialogButtonBox,
    QInputDialog,
    QMessageBox,
    QTableWidget,
    QTableWidgetItem,
    QAbstractItemView,
    QScrollArea,
)
from .grab_bag import period_end
from .grab_bag_csv_ui import save_template, import_jobs, export_jobs
from datetime import date, timedelta


def action(layout, text, callback):
    button = QPushButton(text)
    button.clicked.connect(callback)
    layout.addWidget(button)
    return button


class GrabBagTab(QWidget):
    def __init__(self, store, window):
        super().__init__(window)
        self.s = store
        self.window = window
        self.token = None
        self.private = None
        self.root = QVBoxLayout(self)
        if not store.grab_password_required:
            self.show_unlocked(None)
            return
        self.locked = QWidget()
        layout = QVBoxLayout(self.locked)
        title = QLabel("GRAB BAG — Locked")
        title.setStyleSheet("font-size: 22px; font-weight: bold;")
        layout.addWidget(title)
        note = QLabel(
            "Only the manager can view the pool or change its settings.\nIssued tasks appear in Today’s Tasks for Airmen to complete using their MAN number."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        self.unlock_button = action(layout, "Set password / Unlock", self.unlock)
        layout.addStretch()
        self.root.addWidget(self.locked)
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.check_lock)
        self.timer.start(1000)
        QApplication.instance().applicationStateChanged.connect(self.app_state)

    def app_state(self, state):
        if state != Qt.ApplicationState.ApplicationActive:
            self.lock()

    def check_lock(self):
        if self.token and not self.s.grab_authorized(self.token):
            self.lock()

    def lock(self):
        if not self.s.grab_password_required:
            return
        self.s.grab_lock()
        self.token = None
        for dialog in self.findChildren(QDialog):
            dialog.reject()
        if self.private:
            self.private.hide()
            self.root.removeWidget(self.private)
            self.private.setParent(None)
            self.private.deleteLater()
            self.private = None
        self.locked.show()

    def run(self, fn):
        try:
            self.s._grab_require(self.token)
            fn()
        except Exception as exc:
            self.check_lock()
            QMessageBox.warning(self, "Grab Bag", str(exc))

    def password(self, label):
        return QInputDialog.getText(
            self, "Grab Bag password", label, QLineEdit.EchoMode.Password
        )

    def unlock(self):
        try:
            setup = not self.s.setting("grab_password")
            password, ok = self.password(
                "Create password (at least 8 characters)" if setup else "Password"
            )
            if not ok:
                return
            if setup:
                again, ok = self.password("Confirm password")
                if not ok:
                    return
                if password != again:
                    raise ValueError("Passwords do not match.")
                token = self.s.grab_setup(password)
            else:
                token = self.s.grab_unlock(password)
            self.show_unlocked(token)
        except Exception as exc:
            QMessageBox.warning(self, "Grab Bag", str(exc))

    def show_unlocked(self, token):
        self.s._grab_require(token)
        self.token = token
        if self.s.grab_password_required:
            self.locked.hide()
        self.private = QWidget()
        layout = QVBoxLayout(self.private)
        self.root.addWidget(self.private)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        title = "GRAB BAG — Manager access" if self.s.grab_password_required else "GRAB BAG"
        bar.addWidget(QLabel(title))
        bar.addStretch()
        access_note = ""
        if self.s.grab_password_required:
            action(bar, "Change password", lambda: self.run(self.change_password))
            action(bar, "Lock", self.lock)
            access_note = "Locks when you leave this tab, switch away from the app, or after 5 minutes.\n"
        note = QLabel(
            access_note
            + "Daily limits apply across ALL active pools combined. Jobs and receiving shifts are randomized, paced by each pool’s deadline. Unfinished jobs stay assigned."
        )
        note.setWordWrap(True)
        layout.addWidget(note)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.pools = QComboBox()
        bar.addWidget(self.pools, 1)
        action(bar, "New pool / period", lambda: self.run(self.new_pool))
        self.copy_button = action(
            bar, "Copy into new period", lambda: self.run(lambda: self.new_pool(True))
        )
        self.show_archived = QCheckBox("Show archived pools")
        bar.addWidget(self.show_archived)
        self.show_archived.toggled.connect(lambda *_: self.run(self.refresh_data))
        self.archive_button = action(
            bar, "Archive pool", lambda: self.run(self.retire_pool)
        )
        self.delete_button = action(
            bar, "Delete pool", lambda: self.run(lambda: self.retire_pool(True))
        )
        self.form = QFormLayout()
        layout.addLayout(self.form)
        self.pool_name = QLineEdit()
        self.form.addRow("Pool name *", self.pool_name)
        self.pool_start = QDateEdit()
        self.pool_start.setDisplayFormat("yyyy-MM-dd")
        self.pool_start.setCalendarPopup(True)
        self.pool_start.setToolTip(
            "Draft pools can change their start date. Active pools retain their original start date."
        )
        self.form.addRow("Start date *", self.pool_start)
        self.period_label = QLabel()
        self.form.addRow("Period", self.period_label)
        self.period_days = QSpinBox()
        self.period_days.setRange(1, 3660)
        self.period_days.setSuffix(" working days")
        self.period_days.setToolTip(
            "Counted from the pool start date. Calendar days marked off do not count."
        )
        self.form.addRow("Working days to complete", self.period_days)
        self.quota_box = QWidget()
        self.quota_layout = QHBoxLayout(self.quota_box)
        self.quotas = {}
        self.form.addRow("Daily limits — ALL pools combined", self.quota_box)
        self.limits_button = QPushButton("Save daily shift limits")
        self.limits_button.clicked.connect(lambda: self.run(self.save_limits))
        self.form.addRow(self.limits_button)
        self.repeat = QCheckBox(
            "Automatically reset after the period ends AND all jobs are finished"
        )
        self.form.addRow(self.repeat)
        self.actor = QLineEdit()
        self.actor.setPlaceholderText("Required to save changes")
        self.form.addRow("MAN number *", self.actor)
        self.capacity = QLabel()
        self.capacity.setWordWrap(True)
        layout.addWidget(self.capacity)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.save_button = action(
            bar, "Save pool settings", lambda: self.run(self.save_config)
        )
        self.activate_button = action(
            bar, "Activate pool", lambda: self.run(self.activate)
        )
        action(bar, "Refresh", lambda: self.run(self.refresh_data))
        self.items = QTableWidget(0, 4)
        self.items.setHorizontalHeaderLabels(["ID", "Task", "Status", "Issued task ID"])
        self.items.horizontalHeader().setStretchLastSection(True)
        self.items.setSelectionBehavior(QAbstractItemView.SelectionBehavior.SelectRows)
        self.items.setEditTriggers(QAbstractItemView.EditTrigger.NoEditTriggers)
        self.items.cellDoubleClicked.connect(
            lambda *_: self.run(lambda: self.edit_item(True))
        )
        layout.addWidget(self.items, 1)
        bar = QHBoxLayout()
        layout.addLayout(bar)
        self.add_button = action(bar, "Add task", lambda: self.run(self.edit_item))
        self.edit_button = action(
            bar, "Edit unissued task", lambda: self.run(lambda: self.edit_item(True))
        )
        self.remove_button = action(
            bar, "Remove unissued task", lambda: self.run(self.remove_item)
        )
        bar = QHBoxLayout()
        layout.addLayout(bar)
        action(bar, "Save CSV template", lambda: self.run(lambda: save_template(self)))
        self.import_button = action(
            bar, "Import jobs CSV", lambda: self.run(lambda: import_jobs(self))
        )
        self.export_button = action(
            bar, "Export jobs CSV", lambda: self.run(lambda: export_jobs(self))
        )
        csv_note = QLabel(
            "Excel / LibreOffice: use CSV UTF-8."
        )
        csv_note.setWordWrap(True)
        layout.addWidget(csv_note)
        self.pools.currentIndexChanged.connect(lambda *_: self.run(self.load_pool))
        self.refresh_data()

    def pool_id(self):
        pid = self.pools.currentData()
        if pid is None:
            raise ValueError("Create a pool first.")
        return pid

    def refresh_data(self, selected=None):
        self.s._grab_require(self.token)
        self.load_limits()
        old = selected or self.pools.currentData()
        self.pools.blockSignals(True)
        self.pools.clear()
        pools = self.s.grab_pools(
            self.token, include_archived=self.show_archived.isChecked()
        )
        self.pool_statuses = {(p["id"], p["status"], p["end"]) for p in pools}
        for pool in pools:
            self.pools.addItem(
                f"{pool['name']} — {pool['start']} to {pool['end']} — {pool.get('lifecycle') or pool['status']}",
                pool["id"],
            )
        index = self.pools.findData(old)
        if index >= 0:
            self.pools.setCurrentIndex(index)
        self.pools.blockSignals(False)
        self.load_pool()

    def load_limits(self):
        while self.quota_layout.count():
            item = self.quota_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()
        self.quotas = {}
        self.shift_snapshot = [
            (s["id"], s["name"], s["start"]) for s in self.s.shifts()
        ]
        limits = self.s.grab_limits(self.token)
        for shift in self.s.shifts():
            self.quota_layout.addWidget(QLabel(shift["name"]))
            spin = QSpinBox()
            spin.setObjectName("grab_global_quota_" + str(shift["id"]))
            spin.setRange(0, 1000)
            spin.setValue(limits.get(str(shift["id"]), 0))
            self.quota_layout.addWidget(spin)
            self.quotas[shift["id"]] = spin

    def save_limits(self):
        self.s.grab_set_limits(
            self.token,
            {sid: spin.value() for sid, spin in self.quotas.items()},
            self.actor.text(),
        )
        self.refresh_data()
        QMessageBox.information(
            self,
            "Daily limits saved",
            "These limits apply across all pools combined. If today's batch was already issued, changes apply to the next daily batch.",
        )

    def load_pool(self):
        pid = self.pools.currentData()
        for widget in [
            self.archive_button,
            self.delete_button,
            self.copy_button,
            self.import_button,
            self.export_button,
            self.save_button,
            self.activate_button,
            self.add_button,
            self.edit_button,
            self.remove_button,
            self.repeat,
            self.period_days,
            self.pool_name,
            self.pool_start,
        ]:
            widget.setEnabled(pid is not None)
        if pid is None:
            self.pool_name.clear()
            self.period_label.setText("Create a new pool, add tasks, then activate it.")
            self.capacity.clear()
            self.items.setRowCount(0)
            return
        pool = next(
            p
            for p in self.s.grab_pools(
                self.token, include_archived=self.show_archived.isChecked()
            )
            if p["id"] == pid
        )
        self.pool_name.setText(pool["name"])
        self.pool_name.setEnabled(pool["status"] != "CLOSED")
        self.pool_start.setDate(QDate.fromString(pool["start"], "yyyy-MM-dd"))
        self.pool_start.setEnabled(pool["status"] == "DRAFT")
        self.repeat.setEnabled(pool["status"] != "CLOSED")
        self.period_label.setText(
            f"{pool['start']} through {pool['end']} (inclusive) — {pool.get('lifecycle') or pool['status']}"
        )
        self.period_days.setValue(
            pool["target_days"]
            or (
                date.fromisoformat(pool["nominal_end"])
                - date.fromisoformat(pool["start"])
            ).days
            + 1
        )
        self.archive_button.setEnabled(pool.get("lifecycle") != "ARCHIVED")
        self.remove_button.setEnabled(pool["status"] != "CLOSED")
        self.period_days.setEnabled(pool["status"] != "CLOSED")
        self.save_button.setEnabled(pool["status"] != "CLOSED")
        self.repeat.setChecked(bool(pool["repeat"]))
        self.activate_button.setEnabled(pool["status"] == "DRAFT")
        self.add_button.setEnabled(pool["status"] != "CLOSED")
        self.import_button.setEnabled(pool["status"] != "CLOSED")
        self.edit_button.setEnabled(pool["status"] != "CLOSED")
        self.refresh_stats()

    def refresh_stats(self):
        pid = self.pools.currentData()
        if pid is None:
            return
        rows = self.s.grab_items(self.token, pid)
        self.items.setRowCount(len(rows))
        for r, item in enumerate(rows):
            for c, value in enumerate(
                [item["id"], item["title"], item["state"], item["occurrence_id"] or ""]
            ):
                self.items.setItem(r, c, QTableWidgetItem(str(value)))
        self.items.resizeColumnsToContents()
        cap = self.s.grab_capacity(self.token, pid)
        completed = sum(i["state"] == "COMPLETED" for i in rows)
        outstanding = sum(
            i["state"] in ("OPEN", "IN_PROGRESS", "WAITING ON PRIOR TASK") for i in rows
        )
        warning = cap["warning"]
        self.capacity.setText(
            f"{cap['available']} available • {outstanding} outstanding / waiting • {completed} completed\n"
            f"{cap['daily']} maximum new tasks/day across ALL pools combined. "
            f"{cap['capacity']} slots before this pool's deadline are shared with other pools.\n"
            + (
                warning
                or "Assignments are paced toward the deadline; completion requires sign-off."
            )
        )
        self.capacity.setStyleSheet(
            "color: #a32b00; font-weight: bold" if warning else ""
        )

    def refresh_if_unlocked(self):
        self.check_lock()
        if self.private is not None:
            # Refresh pool labels when an automatic rollover has created a period.
            pools = self.s.grab_pools(
                self.token, include_archived=self.show_archived.isChecked()
            )
            statuses = {(p["id"], p["status"], p["end"]) for p in pools}
            shifts = [(s["id"], s["name"], s["start"]) for s in self.s.shifts()]
            if statuses != self.pool_statuses or shifts != self.shift_snapshot:
                active = next((p["id"] for p in pools if p["status"] == "ACTIVE"), None)
                self.refresh_data(active)
            else:
                self.refresh_stats()

    def retire_pool(self, delete=False):
        pid = self.pool_id()
        actor = self.actor.text().strip()
        if not actor:
            raise ValueError("Enter your MAN number before changing a pool.")
        pool = self.s._grab_pool(pid)
        verb = "Delete" if delete else "Archive"
        detail = (
            "The pool will be removed from the manager list."
            if delete
            else "The pool will remain available under Show archived pools."
        )
        answer = QMessageBox.question(
            self,
            verb + " pool",
            f"{verb} {pool['name']}?\n\n{detail}\n"
            "New assignments and automatic resets will stop. Already-issued tasks "
            "will remain on checklists, and sign-offs and progress history will be preserved.",
            QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No,
            QMessageBox.StandardButton.No,
        )
        if answer != QMessageBox.StandardButton.Yes:
            return
        self.s.grab_retire(self.token, pid, actor, delete=delete)
        self.refresh_data()

    def save_config(self):
        self.save_pool_form()
        self.refresh_data()
        QMessageBox.information(
            self,
            "Saved",
            "Pool settings saved. Daily limits are shared and saved separately.",
        )

    def activate(self):
        if (
            QMessageBox.question(
                self,
                "Activate pool",
                "Add this pool to the mixed daily draw? Other active pools stay active. All pools share the same daily shift limits.",
            )
            != QMessageBox.StandardButton.Yes
        ):
            return
        self.save_pool_form()
        self.s.grab_activate(self.token, self.pool_id(), self.actor.text())
        self.window.refresh()
        self.refresh_data()

    def save_pool_form(self):
        pool = self.s._grab_pool(self.pool_id())
        original_days = (
            pool["target_days"]
            or (
                date.fromisoformat(pool["nominal_end"])
                - date.fromisoformat(pool["start"])
            ).days
            + 1
        )
        custom_days = (
            self.period_days.value()
            if pool["duration"] == "DAYS" or self.period_days.value() != original_days
            else None
        )
        self.s.grab_configure(
            self.token,
            self.pool_id(),
            self.s.grab_limits(self.token),
            self.repeat.isChecked(),
            self.actor.text(),
            target_days=custom_days,
            name=self.pool_name.text(),
            start=self.pool_start.date().toString("yyyy-MM-dd"),
        )

    def new_pool(self, copy=False):
        previous = self.s._grab_pool(self.pool_id()) if copy else None
        dialog = QDialog(self)
        dialog.setWindowTitle("New Grab Bag pool / period")
        form = QFormLayout(dialog)
        name = QLineEdit(previous["name"] if previous else "")
        start = QDateEdit(QDate.fromString(self.s.today().isoformat(), "yyyy-MM-dd"))
        start.setDisplayFormat("yyyy-MM-dd")
        start.setCalendarPopup(True)
        duration = QSpinBox()
        duration.setObjectName("grab_working_days")
        duration.setRange(1, 3660)
        duration.setValue(
            (
                previous["target_days"]
                or (
                    date.fromisoformat(previous["nominal_end"])
                    - date.fromisoformat(previous["start"])
                ).days
                + 1
            )
            if previous
            else 22
        )
        duration.setSuffix(" working days")
        end = QLabel()
        quotas = self.s.grab_limits(self.token)

        def show_end():
            try:
                day = date.fromisoformat(start.date().toString("yyyy-MM-dd"))
                ends = [
                    self.s.working_end(day, duration.value(), int(sid))
                    for sid, quantity in (
                        quotas
                        if any(quotas.values())
                        else {str(s["id"]): 1 for s in self.s.shifts()}
                    ).items()
                    if quantity > 0
                ]
                end.setText(
                    max(ends).isoformat() + " (days off excluded)"
                    if ends
                    else "No shifts available."
                )
            except (ValueError, OverflowError):
                end.setText("Choose an earlier start date or fewer working days.")

        start.dateChanged.connect(show_end)
        duration.valueChanged.connect(show_end)
        repeat = QCheckBox(
            "Automatically reset after the period ends AND all jobs are finished"
        )
        repeat.setChecked(bool(previous and previous["repeat"]))
        form.addRow("Pool name *", name)
        form.addRow("Start date *", start)
        form.addRow("Working days to complete *", duration)
        form.addRow("Last working day", end)
        form.addRow(repeat)
        form.addRow(
            QLabel(
                "Uses the shared daily limits for all pools. Change them on the main Grab Bag screen."
            )
        )
        show_end()
        actor = QLineEdit(self.actor.text())
        form.addRow("MAN number *", actor)
        note = QLabel(
            "* Required. Days marked off on the calendar do not count. Daily limits are shared across all pools. This creates a draft; activate it after adding tasks."
        )
        note.setWordWrap(True)
        form.addRow(note)
        error = QLabel()
        error.setWordWrap(True)
        error.setStyleSheet("color: #b00020")
        form.addRow(error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        form.addRow(buttons)
        result = []

        def save():
            try:
                pid = self.s.grab_create(
                    self.token,
                    name.text(),
                    start.date().toString("yyyy-MM-dd"),
                    "DAYS",
                    quotas,
                    actor.text(),
                    previous["id"] if previous else None,
                    repeat.isChecked(),
                    target_days=duration.value(),
                )
                result.append(pid)
                dialog.accept()
            except Exception as exc:
                error.setText(str(exc))

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.actor.setText(actor.text())
            self.refresh_data(result[0])

    def selected_item(self):
        row = self.items.currentRow()
        if row < 0:
            raise ValueError("Select a task first.")
        iid = int(self.items.item(row, 0).text())
        return next(
            i for i in self.s.grab_items(self.token, self.pool_id()) if i["id"] == iid
        )

    def edit_item(self, edit=False):
        pool_id = self.pool_id()
        item = self.selected_item() if edit else None
        if item and item["occurrence_id"]:
            raise ValueError("Issued tasks are viewed and updated in Today’s Tasks.")
        dialog = QDialog(self)
        dialog.setWindowTitle("Edit Grab Bag task" if edit else "Add Grab Bag task")
        dialog.resize(500, 380)
        form = QFormLayout(dialog)
        title = QLineEdit(item["title"] if item else "")
        objective = QPlainTextEdit(item["objective"] if item else "")
        authority = QComboBox()
        authority.addItems(["SGT", "AIRMAN"])
        if item:
            authority.setCurrentText(item["director_type"])
        director = QLineEdit(item["director_name"] if item else "")
        actor = QLineEdit(self.actor.text())
        for label, widget in [
            ("Task title *", title),
            ("Instructions / GOAL *", objective),
            ("Directed by", authority),
            ("Director name *", director),
            ("MAN number *", actor),
        ]:
            form.addRow(label, widget)
        form.addRow(QLabel("* Required. A task is drawn only once per pool period."))
        error = QLabel()
        error.setWordWrap(True)
        error.setStyleSheet("color: #b00020")
        form.addRow(error)
        buttons = QDialogButtonBox(
            QDialogButtonBox.StandardButton.Save
            | QDialogButtonBox.StandardButton.Cancel
        )
        form.addRow(buttons)

        def save():
            try:
                for label, field in [
                    ("Task title", title),
                    ("Director name", director),
                    ("MAN number", actor),
                ]:
                    if not field.text().strip():
                        raise ValueError(label + " is required.")
                if not objective.toPlainText().strip():
                    raise ValueError("Instructions / GOAL is required.")
                self.s.grab_save_item(
                    self.token,
                    pool_id,
                    title.text(),
                    objective.toPlainText(),
                    authority.currentText(),
                    director.text(),
                    actor.text(),
                    item["id"] if item else None,
                )
                dialog.accept()
            except Exception as exc:
                error.setText(str(exc))

        buttons.accepted.connect(save)
        buttons.rejected.connect(dialog.reject)
        if dialog.exec() == QDialog.DialogCode.Accepted:
            self.actor.setText(actor.text())
            self.refresh_stats()

    def remove_item(self):
        item = self.selected_item()
        if (
            QMessageBox.question(
                self, "Remove task", f"Remove {item['title']} from this pool?"
            )
            == QMessageBox.StandardButton.Yes
        ):
            self.s.grab_remove_item(self.token, item["id"], self.actor.text())
            self.refresh_stats()

    def change_password(self):
        old, ok = self.password("Current password")
        if not ok:
            return
        new, ok = self.password("New password (at least 8 characters)")
        if not ok:
            return
        again, ok = self.password("Confirm new password")
        if not ok:
            return
        if new != again:
            raise ValueError("Passwords do not match.")
        self.s.grab_change_password(self.token, old, new)
        self.lock()
