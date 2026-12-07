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


class Scheduling:
    def candidate(self, d, day):
        c = d["category"]
        s = d["schedule"]
        mode = s["mode"]
        end = day
        if c == "DAILY":
            return day.isoformat(), end
        if c in MANUAL_CATEGORIES:
            return None
        if c == "WEEKLY":
            if mode == "WEEKDAYS":
                return (day.isoformat(), end) if day.isoweekday() in s["days"] else None
            if day.isoweekday() != s["start"]:
                return None
            return (day - timedelta(days=day.weekday())).isoformat(), day + timedelta(
                days=s["end"] - s["start"]
            )
        last = calendar.monthrange(day.year, day.month)[1]
        if mode == "DATES":
            return (
                (day.isoformat(), end)
                if day.day in {min(x, last) for x in s["days"]}
                else None
            )
        if day.day != min(s["start"], last):
            return None
        return day.replace(day=1).isoformat(), day.replace(day=min(s["end"], last))

    def candidate_for_revision(self, revision, day):
        """A newly activated window starts on activation if already in range."""
        activation = date.fromisoformat(revision["effective"])
        if day < activation:
            return None
        task = revision["data"]
        candidate = self.candidate(task, day)
        if candidate or task["schedule"]["mode"] != "WINDOW":
            return candidate
        schedule = task["schedule"]
        if task["category"] == "WEEKLY":
            anchor = day - timedelta(days=day.weekday())
            window_start = anchor + timedelta(days=schedule["start"] - 1)
            window_end = anchor + timedelta(days=schedule["end"] - 1)
        elif task["category"] == "MONTHLY":
            anchor = day.replace(day=1)
            last = calendar.monthrange(day.year, day.month)[1]
            window_start = day.replace(day=min(schedule["start"], last))
            window_end = day.replace(day=min(schedule["end"], last))
        else:
            return None
        return (
            (anchor.isoformat(), window_end)
            if window_start <= day <= window_end
            else None
        )

    def recurrence_slots(self, revision, day):
        candidate = self.candidate_for_revision(revision, day)
        if not candidate:
            return []
        key, end = candidate
        d = revision["data"]
        assigned = [
            s for s in self.shifts(self.boundary(day, 0)) if s["id"] in d["shifts"]
        ]
        groups = [[s] for s in assigned] if d["scope"] == "PER_SHIFT" else [assigned]
        result = []
        for group in groups:
            working = [s for s in group if self.is_working_day(day, s["id"])]
            if not working:
                continue
            if d["schedule"]["mode"] == "WINDOW":
                sch = d["schedule"]
                start = (
                    date.fromisoformat(key) + timedelta(days=sch["start"] - 1)
                    if d["category"] == "WEEKLY"
                    else day.replace(
                        day=min(
                            sch["start"], calendar.monthrange(day.year, day.month)[1]
                        )
                    )
                )
                start = max(start, date.fromisoformat(revision["effective"]))
                earlier = any(
                    self.working_dates(start, day - timedelta(days=1), s["id"])
                    for s in group
                )
                if earlier:
                    continue
            eligible = (
                [s for s in group if self.working_dates(day, end, s["id"])]
                if d["schedule"]["mode"] == "WINDOW"
                else working
            )
            ends = []
            for shift in eligible:
                last = end
                while last > day and not self.is_working_day(last, shift["id"]):
                    last -= timedelta(days=1)
                ends.append(
                    parse(self.instance(self.boundary(last, shift["start"]))["end"])
                )
            scope = (
                "shift:" + str(group[0]["id"])
                if d["scope"] == "PER_SHIFT"
                else "shared"
            )
            result.append(
                dict(
                    key=key,
                    scope=scope,
                    data=dict(d, shifts=[s["id"] for s in eligible]),
                    initial_owner=working[0]["id"],
                    release=self.boundary(day, working[0]["start"]),
                    due=max(ends),
                )
            )
        return result

    def insert_occ(
        self, tid, rid, key, scope, day, d, release, due, actor=None, initial_owner=None
    ):
        shifts = [s for s in self.shifts(release) if s["id"] in d["shifts"]]
        owner = (
            (initial_owner if initial_owner is not None else shifts[0]["id"])
            if d["transfer"]
            else None
        )
        owner_end = self.instance(release)["end"] if owner else None
        cur = self.db.execute(
            "INSERT INTO occurrences(task_id,revision_id,period,scope,scheduled,data,release,due,original_due,state,owner,owner_end,remaining) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,?) ON CONFLICT(task_id,period,scope) DO NOTHING",
            (
                tid,
                rid,
                key,
                scope,
                day.isoformat(),
                json.dumps(d),
                stamp(release),
                stamp(due) if due else None,
                stamp(due) if due else None,
                "OPEN",
                owner,
                owner_end,
                d["objective"],
            ),
        )
        if cur.rowcount:
            oid = cur.lastrowid
            self.event(
                (
                    (
                        "TASK_CREATED"
                        if d["category"] == "SINGLE_SHIFTER"
                        else "GOAL_CREATED"
                    )
                    if actor
                    else "GENERATED"
                ),
                oid,
                tid,
                actor,
                self.get(oid),
                stamp(release),
            )
            return oid

    def reconcile(self):
        now = self.now()
        last = self.setting("last_reconciled")
        if last and parse(last) > now:
            raise ValueError(
                "Computer clock moved backwards. Correct the clock before changing records."
            )
        self.apply_plan()
        with self.tx():
            for t in self.templates():
                if not t["active"] or t["data"]["category"] in MANUAL_CATEGORIES:
                    continue
                revs = self.revisions_for(t["task_id"])
                day = date.fromisoformat(
                    self.setting("cursor:" + str(t["task_id"]), revs[0]["effective"])
                )
                while day <= self.today():
                    eligible = [r for r in revs if r["effective"] <= day.isoformat()]
                    if eligible:
                        r = eligible[-1]
                        d = dict(r["data"])
                        for event in self.history():
                            if (
                                event["kind"] == "SHIFT_PLAN_APPLIED"
                                and parse(event["effective"])
                                .astimezone(self.zone)
                                .date()
                                <= day
                            ):
                                mappings = {
                                    int(k): v
                                    for k, v in event["data"]["replacements"].items()
                                }
                                d["shifts"] = list(
                                    dict.fromkeys(
                                        mappings.get(x, x) for x in d["shifts"]
                                    )
                                )
                        for slot in self.recurrence_slots(dict(r, data=d), day):
                            self.insert_occ(
                                t["task_id"],
                                r["id"],
                                slot["key"],
                                slot["scope"],
                                day,
                                slot["data"],
                                slot["release"],
                                slot["due"],
                                initial_owner=slot["initial_owner"],
                            )
                    day += timedelta(days=1)
                self.set("cursor:" + str(t["task_id"]), day.isoformat())
            self.grab_reconcile()
            self.advance_transfers(now)
            self.set("last_reconciled", stamp(now))

    def advance_transfers(self, now):
        for o in self.occurrences():
            while (
                o["state"] in OPEN and o["owner_end"] and parse(o["owner_end"]) <= now
            ):
                boundary = parse(o["owner_end"])
                nxt = self.next_working_instance(boundary)
                if parse(nxt["begin"]) > boundary:
                    boundary = parse(nxt["begin"])
                    if boundary > now:
                        self.db.execute(
                            "UPDATE occurrences SET owner_end=? WHERE id=?",
                            (stamp(boundary), o["id"]),
                        )
                        break
                self.db.execute(
                    "UPDATE occurrences SET owner=?,owner_end=?,version=version+1 WHERE id=?",
                    (nxt["id"], nxt["end"], o["id"]),
                )
                self.event(
                    "TRANSFERRED",
                    o["id"],
                    o["task_id"],
                    data={"from": o["owner"], "to": nxt, "remaining": o["remaining"]},
                    effective=stamp(boundary),
                    token=f"transfer:{o['id']}:{stamp(boundary)}",
                )
                o = self.get(o["id"])

    def preview(self, day):
        day = date.fromisoformat(day)
        rows = []
        for t in self.templates():
            if not t["active"]:
                continue
            eligible = [
                r
                for r in self.revisions_for(t["task_id"])
                if r["effective"] <= day.isoformat()
            ]
            if not eligible:
                continue
            revision = eligible[-1]
            d = revision["data"]
            if d["category"] in MANUAL_CATEGORIES:
                continue
            for slot in self.recurrence_slots(revision, day):
                exists = self.db.execute(
                    "SELECT 1 FROM occurrences WHERE task_id=? AND period=? AND scope=?",
                    (t["task_id"], slot["key"], slot["scope"]),
                ).fetchone()
                if not exists:
                    rows.append(
                        {
                            "title": d["title"],
                            "scheduled": day.isoformat(),
                            "data": slot["data"],
                            "state": "PLANNED",
                            "due": stamp(slot["due"]),
                        }
                    )
        return rows

    def next_reset_date(self, task_id, after=None):
        """Read-only next fresh occurrence after today (or a supplied date).

        Initial activation isn't a reset. Pending revisions participate only
        once effective, and an existing period is never reported as a new reset.
        """
        revisions = self.revisions_for(task_id)
        if not revisions or revisions[-1]["data"]["category"] in MANUAL_CATEGORIES:
            return None
        reference = max(
            after or self.today(), date.fromisoformat(revisions[0]["effective"])
        )
        for offset in range(1, 63):
            day = reference + timedelta(days=offset)
            eligible = [r for r in revisions if r["effective"] <= day.isoformat()]
            if not eligible:
                continue
            for slot in self.recurrence_slots(eligible[-1], day):
                exists = self.db.execute(
                    "SELECT 1 FROM occurrences WHERE task_id=? AND period=? AND scope=?",
                    (task_id, slot["key"], slot["scope"]),
                ).fetchone()
                if not exists:
                    return day
        return None
