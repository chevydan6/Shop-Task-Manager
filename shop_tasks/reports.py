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


class Reporting:
    def history(self):
        return [
            self.unpack(r) for r in self.db.execute("SELECT * FROM events ORDER BY id")
        ]

    def export(self, path, headers, rows):
        def safe(v):
            v = str(v if v is not None else "")
            return "'" + v if v.lstrip().startswith(("=", "+", "-", "@")) else v

        with open(path, "w", encoding="utf-8-sig", newline="") as f:
            w = csv.writer(f)
            w.writerow(headers)
            w.writerows([[safe(v) for v in row] for row in rows])

    def as_of(self, o, cutoff):
        result = None
        summary_id = None
        for e in sorted(
            (
                e
                for e in self.history()
                if e["occurrence_id"] == o["id"] and parse(e["effective"]) <= cutoff
            ),
            key=lambda e: (e["effective"], e["id"]),
        ):
            d = e["data"]
            k = e["kind"]
            if k in ("GENERATED", "GOAL_CREATED", "TASK_CREATED"):
                result = dict(d)
            if result is None:
                continue
            if k in ("PROGRESS", "REOPENED", "OCCURRENCE_AMENDED"):
                summary_id = e["id"]
            if k == "PROGRESS":
                result.update(
                    remaining=d["remaining"],
                    accomplished=d["accomplished"],
                    state="COMPLETED" if d["goal_completed"] else "IN_PROGRESS",
                )
            if k == "COMPLETED":
                result["state"] = "COMPLETED"
            if k == "CANCELLED":
                result["state"] = "CANCELLED"
            if k == "REOPENED":
                result.update(state="IN_PROGRESS", remaining=d["remaining"])
            if k == "TRANSFERRED":
                result["owner"] = d["to"]["id"]
            if k == "ASSIGNMENT_CHANGED":
                result["owner"] = d["owner"]
                result["data"] = dict(result["data"], shifts=d["shifts"])
            if k == "OCCURRENCE_AMENDED":
                result.update(d["after"])
            if k == "CORRECTED" and d["corrects"] == summary_id:
                result.update(
                    {
                        key: value
                        for key, value in d["replacement"].items()
                        if key in ("remaining", "accomplished")
                    }
                )
                summary_id = e["id"]
        return result

    def report(self, kind, month, cutoff):
        rows = []
        for original in self.occurrences():
            o = self.as_of(original, cutoff)
            if o is None:
                continue
            d = o["data"]
            if kind == "Monthly completion" and (
                not o["scheduled"].startswith(month)
                or d["category"] in MANUAL_CATEGORIES
            ):
                continue
            if kind == "Outstanding goals" and (
                d["category"] != "CARRYOVER" or o["state"] not in OPEN
            ):
                continue
            if kind == "Overdue tasks" and (
                o["state"] not in OPEN or not o["due"] or parse(o["due"]) > cutoff
            ):
                continue
            rows.append(o)
        completed = sum(o["state"] == "COMPLETED" for o in rows)
        cancelled = sum(o["state"] == "CANCELLED" for o in rows)
        den = len(rows) - cancelled
        on_time = 0
        shifts = {}
        for o in rows:
            if o["state"] != "COMPLETED":
                continue
            events = [
                e
                for e in self.history()
                if e["occurrence_id"] == o["id"]
                and e["kind"] == "COMPLETED"
                and parse(e["effective"]) <= cutoff
            ]
            if not events:
                continue
            e = events[-1]
            if o["original_due"] and parse(e["effective"]) < parse(o["original_due"]):
                on_time += 1
            if parse(e["effective"]).astimezone(self.zone).strftime("%Y-%m") == month:
                shifts.setdefault(e["shift_name"], set()).add(o["id"])
        return dict(
            rows=rows,
            completed=completed,
            cancelled=cancelled,
            rate=100 * completed / den if den else None,
            on_time=on_time,
            shifts={k: len(v) for k, v in shifts.items()},
        )
