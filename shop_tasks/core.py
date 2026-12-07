"""SQLite connection, task templates, and transactional task commands."""

import calendar, csv, json, os, sqlite3, uuid
from contextlib import contextmanager, closing
from datetime import datetime, date, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from .domain import (
    UTC,
    OPEN,
    stamp,
    parse,
    required,
    CATEGORIES,
    MANUAL_CATEGORIES,
    category_label,
)
from .scheduling import Scheduling
from .shifts import ShiftManagement
from .reports import Reporting
from .backup import Backup
from .grab_distribution import GrabDistribution
from .grab_bag import GrabBag
from .work_days import WorkDays
from .grab_bag_csv import GrabBagCSV
from .pool_periods import upgrade_grab_days, upgrade_shared_grab


class Store(
    Scheduling,
    ShiftManagement,
    Reporting,
    Backup,
    GrabBag,
    GrabDistribution,
    WorkDays,
    GrabBagCSV,
):
    def __init__(self, path, zone="UTC", clock=None, *, grab_password_required=True):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.clock = clock or (lambda: datetime.now(UTC))
        self.grab_password_required = grab_password_required
        self.connect()
        existing = self.db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'"
        ).fetchall()
        if existing and (
            self.db.execute("PRAGMA application_id").fetchone()[0] != 1398033741
            or self.db.execute("PRAGMA user_version").fetchone()[0]
            not in (1, 2, 3, 4, 5)
        ):
            self.close()
            raise ValueError(
                "Unrecognized or unsupported database; original file was not changed"
            )
        self.db.executescript("""
  CREATE TABLE IF NOT EXISTS settings(key TEXT PRIMARY KEY,value TEXT NOT NULL);
  CREATE TABLE IF NOT EXISTS shifts(id INTEGER PRIMARY KEY,name TEXT NOT NULL,start INTEGER NOT NULL CHECK(start BETWEEN 0 AND 1439),active INTEGER NOT NULL DEFAULT 1);
  CREATE TABLE IF NOT EXISTS tasks(id INTEGER PRIMARY KEY,active INTEGER NOT NULL DEFAULT 1);
  CREATE TABLE IF NOT EXISTS revisions(id INTEGER PRIMARY KEY,task_id INTEGER NOT NULL REFERENCES tasks(id),effective TEXT NOT NULL,data TEXT NOT NULL CHECK(json_valid(data)));
  CREATE TABLE IF NOT EXISTS occurrences(id INTEGER PRIMARY KEY,task_id INTEGER NOT NULL REFERENCES tasks(id),revision_id INTEGER REFERENCES revisions(id),period TEXT NOT NULL,scope TEXT NOT NULL,scheduled TEXT NOT NULL,data TEXT NOT NULL CHECK(json_valid(data)),release TEXT NOT NULL,due TEXT,original_due TEXT,state TEXT NOT NULL CHECK(state IN ('OPEN','IN_PROGRESS','COMPLETED','CANCELLED')),owner INTEGER REFERENCES shifts(id),owner_end TEXT,remaining TEXT NOT NULL,accomplished TEXT NOT NULL DEFAULT '',version INTEGER NOT NULL DEFAULT 1,UNIQUE(task_id,period,scope));
  CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY AUTOINCREMENT,occurrence_id INTEGER REFERENCES occurrences(id),task_id INTEGER REFERENCES tasks(id),kind TEXT NOT NULL,actor TEXT,at TEXT NOT NULL,effective TEXT NOT NULL,shift_id INTEGER REFERENCES shifts(id),shift_name TEXT,data TEXT NOT NULL CHECK(json_valid(data)),token TEXT UNIQUE);
  CREATE TRIGGER IF NOT EXISTS events_no_update BEFORE UPDATE ON events BEGIN SELECT RAISE(ABORT,'History is immutable'); END;
  CREATE TRIGGER IF NOT EXISTS events_no_delete BEFORE DELETE ON events BEGIN SELECT RAISE(ABORT,'History is immutable'); END;
  CREATE TRIGGER IF NOT EXISTS revisions_no_update BEFORE UPDATE ON revisions BEGIN SELECT RAISE(ABORT,'Revisions are immutable'); END;
  CREATE TRIGGER IF NOT EXISTS revisions_no_delete BEFORE DELETE ON revisions BEGIN SELECT RAISE(ABORT,'Revisions are immutable'); END;
  CREATE INDEX IF NOT EXISTS event_occ ON events(occurrence_id,effective,id);
  CREATE INDEX IF NOT EXISTS occurrence_state ON occurrences(state,due);
  PRAGMA application_id=1398033741;
  """)
        if not self.db.execute('SELECT 1 FROM settings WHERE key="zone"').fetchone():
            with self.tx():
                self.set("zone", zone)
                for name, start in [
                    ("Day Shift", 420),
                    ("Swing Shift", 900),
                    ("Night Shift", 1380),
                ]:
                    self.db.execute(
                        "INSERT INTO shifts(name,start) VALUES(?,?)", (name, start)
                    )
        if not self.setting("base_plan"):
            self.set(
                "base_plan",
                json.dumps(
                    [
                        dict(r)
                        for r in self.db.execute("SELECT * FROM shifts ORDER BY start")
                    ]
                ),
            )
        self.zone = ZoneInfo(self.setting("zone"))
        if (
            self.db.execute("PRAGMA quick_check").fetchone()[0] != "ok"
            or self.db.execute("PRAGMA foreign_key_check").fetchall()
        ):
            raise ValueError("Database check failed; restore a backup")

        self.init_grab()
        self.init_work_days()
        upgrade_grab_days(self)
        upgrade_shared_grab(self)

    def connect(self):
        self.grab_lock()
        self.db = sqlite3.connect(self.path, isolation_level=None)
        self.db.row_factory = sqlite3.Row
        self.db.execute("PRAGMA foreign_keys=ON")
        self.db.execute("PRAGMA journal_mode=DELETE")
        self.db.execute("PRAGMA synchronous=EXTRA")
        self.db.execute("PRAGMA busy_timeout=5000")

    def close(self):
        self.db.close()

    @contextmanager
    def tx(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
            self.db.commit()
        except BaseException:
            self.db.rollback()
            raise

    def setting(self, k, default=None):
        r = self.db.execute("SELECT value FROM settings WHERE key=?", (k,)).fetchone()
        return r[0] if r else default

    def set(self, k, v):
        self.db.execute(
            "INSERT INTO settings VALUES(?,?) ON CONFLICT(key) DO UPDATE SET value=excluded.value",
            (k, v),
        )

    def now(self):
        return self.clock().astimezone(UTC)

    def today(self):
        return self.now().astimezone(self.zone).date()

    def event(
        self,
        kind,
        oid=None,
        tid=None,
        actor=None,
        data=None,
        effective=None,
        token=None,
    ):
        sh = self.instance(self.now())
        payload = data or {}
        self.db.execute(
            "INSERT INTO events(occurrence_id,task_id,kind,actor,at,effective,shift_id,shift_name,data,token) VALUES(?,?,?,?,?,?,?,?,?,?)",
            (
                oid,
                tid,
                kind,
                actor,
                stamp(self.now()),
                effective or stamp(self.now()),
                sh["id"],
                sh["name"],
                json.dumps(payload),
                token,
            ),
        )

    def validate_task_details(self, d, actor):
        d = dict(d)
        actor = required(actor)
        for key in ("title", "objective", "director_name"):
            d[key] = required(d[key])
        if len(d["title"]) > 200 or len(d["director_name"]) > 100 or len(actor) > 100:
            raise ValueError("Title limit is 200; name limit is 100 characters")
        if d["category"] not in CATEGORIES or d["director_type"] not in (
            "SGT",
            "AIRMAN",
        ):
            raise ValueError("Invalid category or authority")
        if d["category"] != "CARRYOVER" and not d["shifts"]:
            raise ValueError("Select shifts")
        if d["transfer"] and not d["shifts"]:
            raise ValueError("Transfer requires an initial shift")
        if d["category"] == "SINGLE_SHIFTER":
            if len(d["shifts"]) != 1 or d["transfer"]:
                raise ValueError(
                    "SINGLE SHIFTER TASKER requires exactly one shift and cannot transfer."
                )
            d["scope"] = "SHARED"
            d["schedule"] = {"mode": "ONCE"}
        active = {s["id"] for s in self.shifts()}
        if not set(d["shifts"]) <= active:
            raise ValueError("Inactive shift selected")
        return d, actor

    def save_task(self, d, actor, task_id=None, start=None):
        if task_id and self.setting("task_deleted:" + str(task_id)):
            raise ValueError("This task was deleted. Create a new task instead.")
        d, actor = self.validate_task_details(d, actor)
        if task_id and self.latest(task_id)["data"]["category"] in MANUAL_CATEGORIES:
            raise ValueError(
                "Use the existing task details to amend this one-time task."
            )
        sch = d["schedule"]
        mode = sch["mode"]
        if d["category"] == "WEEKLY":
            vals = (
                sch.get("days", [])
                if mode == "WEEKDAYS"
                else [sch.get("start", 0), sch.get("end", 0)]
            )
            if not vals or any(not 1 <= x <= 7 for x in vals):
                raise ValueError("Weekdays must be 1–7")
        if d["category"] == "MONTHLY":
            vals = (
                sch.get("days", [])
                if mode == "DATES"
                else [sch.get("start", 0), sch.get("end", 0)]
            )
            if not vals or any(not 1 <= x <= 31 for x in vals):
                raise ValueError("Month days must be 1–31")
        if mode == "WINDOW" and sch["start"] > sch["end"]:
            raise ValueError("Window cannot wrap")
        effective = (
            date.fromisoformat(start).isoformat() if start else self.today().isoformat()
        )
        if task_id:
            if start:
                if date.fromisoformat(effective) < self.today():
                    raise ValueError(
                        "Changes must start today or later; existing records are preserved."
                    )
            else:
                effective = self.default_revision_start(
                    self.latest(task_id)["data"]["category"]
                ).isoformat()
        with self.tx():
            previous = self.revisions_for(task_id) if task_id else []
            if task_id is None:
                task_id = self.db.execute("INSERT INTO tasks DEFAULT VALUES").lastrowid
            rid = self.db.execute(
                "INSERT INTO revisions(task_id,effective,data) VALUES(?,?,?)",
                (task_id, effective, json.dumps(d)),
            ).lastrowid
            for old_revision in previous:
                pending = old_revision["effective"] > self.today().isoformat() or (
                    old_revision["effective"] == self.today().isoformat()
                    and effective <= old_revision["effective"]
                )
                used = self.db.execute(
                    "SELECT 1 FROM occurrences WHERE revision_id=? LIMIT 1",
                    (old_revision["id"],),
                ).fetchone()
                if pending and not used:
                    self.event(
                        "REVISION_SUPERSEDED",
                        tid=task_id,
                        actor=actor,
                        data={
                            "old_revision_id": old_revision["id"],
                            "new_revision_id": rid,
                            "reason": "Replaced pending schedule with the selected start date.",
                        },
                    )
            cursor = self.setting("cursor:" + str(task_id))
            if cursor and effective < cursor:
                self.set("cursor:" + str(task_id), effective)
            self.event(
                "REVISION_CREATED",
                tid=task_id,
                actor=actor,
                data=dict(d, effective=effective),
            )
            if d["category"] in MANUAL_CATEGORIES:
                current_shift = self.instance(self.now())
                scheduled_day = (
                    date.fromisoformat(current_shift["date"])
                    if not d["shifts"] or current_shift["id"] in d["shifts"]
                    else self.today()
                )
                self.insert_occ(
                    task_id,
                    rid,
                    "manual",
                    "shared",
                    scheduled_day,
                    d,
                    self.now(),
                    parse(d["deadline"]) if d.get("deadline") else None,
                    actor,
                )
        return task_id

    def default_revision_start(self, category):
        day = self.today() + timedelta(days=1)
        if category == "WEEKLY":
            day += timedelta(days=(-day.weekday()) % 7)
        if category == "MONTHLY":
            day = (self.today().replace(day=28) + timedelta(days=4)).replace(day=1)
        return day

    def revisions_for(self, tid):
        superseded = {
            json.loads(row["data"])["old_revision_id"]
            for row in self.db.execute(
                "SELECT data FROM events WHERE task_id=? AND kind='REVISION_SUPERSEDED'",
                (tid,),
            )
        }
        return [
            self.unpack(row)
            for row in self.db.execute(
                "SELECT * FROM revisions WHERE task_id=? ORDER BY effective,id", (tid,)
            )
            if row["id"] not in superseded
        ]

    def latest(self, tid):
        return self.revisions_for(tid)[-1]

    def templates(self):
        return [
            dict(self.latest(r["id"]), active=r["active"])
            for r in self.db.execute(
                "SELECT * FROM tasks WHERE id NOT IN (SELECT task_id FROM grab_issues) "
                "AND NOT EXISTS (SELECT 1 FROM settings WHERE key='task_deleted:' || tasks.id)"
            )
        ]

    def delete_task(self, tid, actor):
        actor = required(actor)
        with self.tx():
            row = self.db.execute(
                "SELECT id FROM tasks WHERE id=? AND EXISTS(SELECT 1 FROM revisions WHERE task_id=tasks.id)",
                (tid,),
            ).fetchone()
            if not row or self.setting("task_deleted:" + str(tid)):
                raise ValueError("Select a task that has not already been deleted.")
            job = self.one_time_occurrences().get(tid) or self.latest(tid)
            title = job["data"]["title"]
            self.db.execute("UPDATE tasks SET active=0 WHERE id=?", (tid,))
            self.set("task_deleted:" + str(tid), stamp(self.now()))
            self.event(
                "TASK_DELETED",
                tid=tid,
                actor=actor,
                data={"title": title, "issued_tasks_preserved": True},
            )

    def deactivate(self, tid, actor):
        self.reconcile()
        with self.tx():
            self.db.execute("UPDATE tasks SET active=0 WHERE id=?", (tid,))
            self.event("TASK_ARCHIVED", tid=tid, actor=required(actor))

    def unpack(self, r):
        d = dict(r)
        d["data"] = json.loads(d["data"])
        return d

    def occurrences(self):
        return [
            self.unpack(r)
            for r in self.db.execute("SELECT * FROM occurrences ORDER BY scheduled,id")
        ]

    def one_time_occurrences(self):
        return {
            row["task_id"]: self.unpack(row)
            for row in self.db.execute("SELECT * FROM occurrences WHERE period='manual'")
        }

    def get(self, oid):
        return self.unpack(
            self.db.execute("SELECT * FROM occurrences WHERE id=?", (oid,)).fetchone()
        )

    def checklist(self, day, sid):
        rows = []
        current = self.instance(self.now())
        historical = day < current["date"]
        if day > self.today().isoformat():
            return []
        cutoff = self.boundary(
            date.fromisoformat(day) + timedelta(days=1), 0
        ) - timedelta(microseconds=1)
        for original in self.occurrences():
            o = self.as_of(original, cutoff) if historical else original
            if o is None:
                continue
            d = o["data"]
            # None is a viewing filter only; command eligibility still uses
            # the actual active shift in check_command.
            eligible = sid is None or (
                o["owner"] == sid
                if o["owner"]
                else (not d["shifts"] or sid in d["shifts"])
            )
            if (
                eligible
                and o["scheduled"] <= day
                and (o["state"] in OPEN or o["scheduled"] == day)
            ):
                rows.append(o)
        return sorted(
            rows,
            key=lambda o: (
                CATEGORIES.index(o["data"]["category"]),
                o["data"]["director_type"] != "SGT",
                not bool(o["due"] and parse(o["due"]) <= self.now()),
                o["due"] or "Z",
                o["id"],
            ),
        )

    def work_lock_reason(self, o):
        """Explain sign-off availability using the same rules as completion."""
        if o["state"] not in OPEN:
            return "Job locked — this task is closed."
        now = self.now()
        shift = self.instance(now)
        if not self.is_working_day(shift["date"], shift["id"]):
            return f"Job locked — {shift['name']} is marked as a day off / holiday for {shift['date']}."
        assigned = [o["owner"]] if o["owner"] else o["data"]["shifts"]
        names = ", ".join(s["name"] for s in self.shifts(now) if s["id"] in assigned)
        if parse(o["release"]) > now:
            available = (
                parse(o["release"])
                .astimezone(self.zone)
                .strftime("%I:%M %p on %b %d, %Y")
                .lstrip("0")
            )
            return f"Job locked — not available yet. {names or 'Assigned shift'} starts at {available} (shop time). Current shift: {shift['name']}."
        if assigned and shift["id"] not in assigned:
            return f"Job locked — outside assigned shift hours. Complete during {names or 'the assigned shift'}. Current shift: {shift['name']}."
        return ""

    def check_command(self, oid, name, version):
        name = required(name)
        o = self.get(oid)
        if len(name) > 100:
            raise ValueError("Name limit is 100 characters")
        if o["version"] != version:
            raise ValueError("Task changed. Reload before submitting.")
        reason = self.work_lock_reason(o)
        if reason:
            raise ValueError(reason)
        return o, name

    def complete(self, oid, name, version, command_id=None):
        self.reconcile()
        with self.tx():
            if (
                command_id
                and self.db.execute(
                    "SELECT 1 FROM events WHERE token=?", (command_id,)
                ).fetchone()
            ):
                return
            o, name = self.check_command(oid, name, version)
            if o["data"]["category"] == "CARRYOVER":
                raise ValueError("Use the goal progress form")
            self.db.execute(
                "UPDATE occurrences SET state='COMPLETED',version=version+1 WHERE id=?",
                (oid,),
            )
            self.event("COMPLETED", oid, o["task_id"], name, token=command_id)

    def progress(
        self, oid, name, accomplished, remaining, done, version, command_id=None
    ):
        accomplished = required(accomplished)
        remaining = required(remaining) if not done else remaining.strip() or "None"
        self.reconcile()
        with self.tx():
            if (
                command_id
                and self.db.execute(
                    "SELECT 1 FROM events WHERE token=?", (command_id,)
                ).fetchone()
            ):
                return
            o, name = self.check_command(oid, name, version)
            self.db.execute(
                "UPDATE occurrences SET accomplished=?,remaining=?,state=?,version=version+1 WHERE id=?",
                (accomplished, remaining, "COMPLETED" if done else "IN_PROGRESS", oid),
            )
            self.event(
                "PROGRESS",
                oid,
                o["task_id"],
                name,
                {
                    "accomplished": accomplished,
                    "remaining": remaining,
                    "goal_completed": done,
                },
                token=command_id,
            )
            if done:
                self.event("COMPLETED", oid, o["task_id"], name)

    def change_state(self, oid, state, name, reason, remaining=""):
        required(reason)
        required(name)
        with self.tx():
            o = self.get(oid)
            if state == "IN_PROGRESS":
                root = self.db.execute(
                    "SELECT i.root FROM grab_items i JOIN grab_issues g ON g.item_id=i.id WHERE g.occurrence_id=?",
                    (oid,),
                ).fetchone()
                if (
                    root
                    and o["state"] not in OPEN
                    and self._grab_open_root(root["root"])
                ):
                    raise ValueError(
                        "This Grab Bag task already has an open assignment in another period."
                    )
                required(remaining)
                d = o["data"]
                for event in self.history():
                    if event["kind"] == "SHIFT_PLAN_APPLIED":
                        mappings = {
                            int(k): v for k, v in event["data"]["replacements"].items()
                        }
                        d["shifts"] = list(
                            dict.fromkeys(mappings.get(x, x) for x in d["shifts"])
                        )
                owner = self.instance(self.now()) if d["transfer"] else None
                self.db.execute(
                    "UPDATE occurrences SET data=?,owner=?,owner_end=? WHERE id=?",
                    (
                        json.dumps(d),
                        owner["id"] if owner else None,
                        owner["end"] if owner else None,
                        oid,
                    ),
                )
                self.event(
                    "ASSIGNMENT_CHANGED",
                    oid,
                    o["task_id"],
                    name,
                    {"shifts": d["shifts"], "owner": owner["id"] if owner else None},
                )
            self.db.execute(
                "UPDATE occurrences SET state=?,remaining=?,version=version+1 WHERE id=?",
                (state, remaining or o["remaining"], oid),
            )
            self.event(
                "REOPENED" if state == "IN_PROGRESS" else "CANCELLED",
                oid,
                o["task_id"],
                name,
                {"reason": reason, "remaining": remaining},
            )

    def correct(self, event_id, name, reason, replacement):
        required(name)
        required(reason)
        if set(replacement) - {"accomplished", "remaining", "actor"}:
            raise ValueError("Only narrative and typed name can be corrected")
        events = self.history()
        target = next(e for e in events if e["id"] == event_id)
        if target["kind"] not in ("PROGRESS", "COMPLETED", "CORRECTED"):
            raise ValueError("This event cannot be corrected")
        if any(
            e["kind"] == "CORRECTED" and e["data"]["corrects"] == event_id
            for e in events
        ):
            raise ValueError("Correct the most recent correction instead")
        with self.tx():
            self.event(
                "CORRECTED",
                target["occurrence_id"],
                target["task_id"],
                name,
                {"corrects": event_id, "replacement": replacement, "reason": reason},
            )
            later = [
                e
                for e in events
                if e["occurrence_id"] == target["occurrence_id"]
                and e["id"] > event_id
                and e["kind"] in ("PROGRESS", "REOPENED", "OCCURRENCE_AMENDED")
            ]
            if not later and "remaining" in replacement:
                self.db.execute(
                    "UPDATE occurrences SET remaining=?,version=version+1 WHERE id=?",
                    (required(replacement["remaining"]), target["occurrence_id"]),
                )

    def edit_one_time_task(self, oid, fields, actor, reason, *, expected_version):
        reason = required(reason)
        with self.tx():
            job = self.get(oid)
            if job["version"] != expected_version:
                raise ValueError("Task changed. Reopen the editor before saving.")
            if self.setting("task_deleted:" + str(job["task_id"])):
                raise ValueError("This task was deleted.")
            previous = job["data"]
            if (
                job["period"] != "manual"
                or previous["category"] not in MANUAL_CATEGORIES
                or fields["category"] != previous["category"]
            ):
                raise ValueError("This form applies to the existing one-time job.")
            fields, actor = self.validate_task_details(fields, actor)
            data = dict(previous)
            data.pop("deadline", None)
            if not fields.get("deadline"):
                data.pop("deadline_preset", None)
            data.update(fields)
            data["schedule"] = previous["schedule"]
            due = fields.get("deadline")
            if due:
                due = stamp(parse(due))
            after = {"data": data, "due": due}
            if job["owner"] and set(data["shifts"]) != set(previous["shifts"]):
                owner = data["shifts"][0]
                after.update(owner=owner, owner_end=self.reassigned_shift_end(job, owner))
            if all(job[key] == value for key, value in after.items()):
                return
            self.db.execute(
                "UPDATE occurrences SET data=?,due=?,owner=?,owner_end=?,version=version+1 WHERE id=?",
                (
                    json.dumps(data),
                    due,
                    after.get("owner", job["owner"]),
                    after.get("owner_end", job["owner_end"]),
                    oid,
                ),
            )
            self.event(
                "OCCURRENCE_AMENDED",
                oid,
                job["task_id"],
                actor,
                {"before": job, "after": after, "reason": reason},
            )

    def reassigned_shift_end(self, job, owner):
        slot = self.next_working_instance(max(self.now(), parse(job["release"])))
        while slot["id"] != owner:
            if owner not in {s["id"] for s in self.shifts(parse(slot["begin"]))}:
                raise ValueError("Selected shift has no upcoming assignment.")
            slot = self.next_working_instance(parse(slot["end"]))
        return slot["end"]

    def amend(self, oid, name, reason, field, value, *, expected_version=None):
        name = required(name)
        reason = required(reason)
        if field != "shifts" or value.strip():
            value = required(value)
        with self.tx():
            o = self.get(oid)
            if expected_version is not None and o["version"] != expected_version:
                raise ValueError("Task changed. Reopen the editor before saving.")
            d = dict(o["data"])
            after = {}
            if field in ("title", "objective", "director_name"):
                d[field] = value
                after["data"] = d
            elif field == "due":
                parse(value)
                after["due"] = stamp(parse(value))
            elif field == "shifts":
                selected = [int(x.strip()) for x in value.split(",")] if value.strip() else []
                if (d["category"] == "SINGLE_SHIFTER" or d.get("grab_bag")) and len(
                    selected
                ) != 1:
                    raise ValueError(
                        "SINGLE SHIFTER TASKER must stay assigned to exactly one shift."
                    )
                if not set(selected) <= {s["id"] for s in self.shifts()}:
                    raise ValueError("Unknown shift")
                if not selected and (d["category"] != "CARRYOVER" or d["transfer"] or o["owner"]):
                    raise ValueError("Select at least one shift.")
                d["shifts"] = selected
                after["data"] = d
                after["owner"] = selected[0] if o["owner"] else None
                if o["owner"] and after["owner"] != o["owner"]:
                    after["owner_end"] = self.reassigned_shift_end(o, after["owner"])
            else:
                raise ValueError("Unsupported amendment")
            for k, v in after.items():
                self.db.execute(
                    f"UPDATE occurrences SET {k}=?,version=version+1 WHERE id=?",
                    (json.dumps(v) if k == "data" else v, oid),
                )
            self.event(
                "OCCURRENCE_AMENDED",
                oid,
                o["task_id"],
                name,
                {"before": o, "after": after, "reason": reason},
            )
