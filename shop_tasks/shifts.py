import calendar, csv, json, os, sqlite3, uuid
from contextlib import contextmanager, closing
from datetime import datetime, date, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from .domain import UTC, OPEN, stamp, parse, required


class ShiftManagement:
    def shifts(self, at=None):
        if at is None:
            return [
                dict(r)
                for r in self.db.execute(
                    "SELECT * FROM shifts WHERE active=1 ORDER BY start"
                )
            ]
        entries = json.loads(self.setting("base_plan"))
        for row in self.db.execute(
            "SELECT data,effective FROM events WHERE kind='SHIFT_PLAN_APPLIED' ORDER BY effective,id"
        ):
            if parse(row["effective"]) <= at:
                entries = json.loads(row["data"])["entries"]
        pending = self.setting("pending_plan")
        if pending and parse(json.loads(pending)["effective"]) <= at:
            entries = json.loads(pending)["entries"]
        return sorted(entries, key=lambda s: s["start"])

    def boundary(self, d, minute):
        t = datetime.combine(d, time(minute // 60, minute % 60), self.zone)
        return t.astimezone(UTC)

    def instance(self, instant):
        local = instant.astimezone(self.zone).date()
        bounds = []
        for delta in (-2, -1, 0, 1, 2):
            d = local + timedelta(days=delta)
            for s in self.shifts(self.boundary(d, 0)):
                bounds.append((self.boundary(d, s["start"]), s, d))
        plans = [
            json.loads(row["data"])
            for row in self.db.execute(
                "SELECT data FROM events WHERE kind='SHIFT_PLAN_APPLIED'"
            )
        ]
        pending = self.setting("pending_plan")
        if pending:
            plans.append(json.loads(pending))
        for plan in plans:
            cutover = parse(plan["effective"])
            entries = sorted(plan["entries"], key=lambda s: s["start"])
            if not any(boundary[0] == cutover for boundary in bounds):
                prior_date = cutover.astimezone(self.zone).date() - timedelta(days=1)
                bounds.append((cutover, entries[-1], prior_date))
        bounds.sort(key=lambda x: x[0])
        for a, b in zip(bounds, bounds[1:]):
            if a[0] <= instant < b[0]:
                return dict(
                    a[1], date=a[2].isoformat(), begin=stamp(a[0]), end=stamp(b[0])
                )
        raise ValueError("Cannot resolve shift")

    def editable_shifts(self):
        raw = self.setting("pending_plan")
        return (
            sorted(json.loads(raw)["entries"], key=lambda e: e["start"])
            if raw
            else self.shifts()
        )

    def save_shift_plan(self, entries, replacements, name, reason, expected_plan=None):
        required(name)
        required(reason)
        self.apply_plan()
        raw = self.setting("pending_plan") or ""
        if expected_plan is not None and expected_plan != raw:
            raise ValueError(
                "The shift plan changed while this form was open. Reopen it and try again."
            )
        previous = json.loads(raw) if raw else None
        if (
            not entries
            or len({s["id"] for s in entries}) != len(entries)
            or len({s["start"] for s in entries}) != len(entries)
            or len({s["name"].strip().casefold() for s in entries}) != len(entries)
        ):
            raise ValueError(
                "Need unique names and start times, and at least one shift"
            )
        for s in entries:
            required(s["name"])
            if not 0 <= s["start"] < 1440:
                raise ValueError("Invalid shift start")
        retired = {s["id"] for s in self.shifts()} - {e["id"] for e in entries}
        mappings = (
            {int(k): v for k, v in previous["replacements"].items()} if previous else {}
        )
        mappings.update(replacements)
        resolved = {}
        for old in retired:
            target = old
            seen = set()
            while target in mappings:
                if target in seen:
                    raise ValueError("Shift replacements cannot form a loop.")
                seen.add(target)
                target = mappings[target]
            if target not in {e["id"] for e in entries}:
                raise ValueError("Choose an active replacement for every retired shift")
            resolved[old] = target
        cutover = (
            parse(previous["effective"])
            if previous
            else self.boundary(self.today() + timedelta(days=1), 0)
        )
        with self.tx():
            data = {
                "entries": entries,
                "replacements": resolved,
                "effective": stamp(cutover),
            }
            self.set("pending_plan", json.dumps(data))
            self.event(
                "SHIFT_PLAN_UPDATED" if previous else "SHIFT_PLAN_CREATED",
                actor=name,
                data=(
                    dict(data, reason=reason, previous=previous)
                    if previous
                    else dict(data, reason=reason)
                ),
            )

    def apply_plan(self):
        raw = self.setting("pending_plan")
        if not raw:
            return
        p = json.loads(raw)
        if parse(p["effective"]) > self.now():
            return
        replacements = {int(k): v for k, v in p["replacements"].items()}
        with self.tx():
            self.reassign_days_off(replacements, parse(p["effective"]))
            self.advance_transfers(parse(p["effective"]))
            self.db.execute("UPDATE shifts SET active=0")
            for e in p["entries"]:
                self.db.execute(
                    "INSERT INTO shifts(id,name,start,active) VALUES(?,?,?,1) ON CONFLICT(id) DO UPDATE SET name=excluded.name,start=excluded.start,active=1",
                    (e["id"], e["name"], e["start"]),
                )
            for old, new in replacements.items():
                self.set("replacement:" + str(old), str(new))
            for o in self.occurrences():
                if o["state"] not in OPEN:
                    continue
                d = o["data"]
                d["shifts"] = list(
                    dict.fromkeys(replacements.get(x, x) for x in d["shifts"])
                )
                owner = replacements.get(o["owner"], o["owner"])
                self.db.execute(
                    "UPDATE occurrences SET data=?,owner=?,owner_end=?,version=version+1 WHERE id=?",
                    (
                        json.dumps(d),
                        owner,
                        self.instance(parse(p["effective"]))["end"] if owner else None,
                        o["id"],
                    ),
                )
                self.event(
                    "ASSIGNMENT_CHANGED",
                    o["id"],
                    o["task_id"],
                    data={"plan": p, "shifts": d["shifts"], "owner": owner},
                    effective=p["effective"],
                )
            self.set("pending_plan", "")
            self.event("SHIFT_PLAN_APPLIED", data=p, effective=p["effective"])

    def resolve_deadline(self, preset, assigned_shifts=None, custom_date=None):
        """Resolve relative presets once, when saving, in the shop timezone.

        Day/week/month deadlines are exclusive midnight boundaries. Shift
        deadlines use the current or next eligible shift, including overnight.
        """
        now = self.now()
        today = now.astimezone(self.zone).date()
        if preset == "NONE":
            return None
        if preset == "SHIFT_END":
            eligible = set(assigned_shifts or [])
            probe = now
            while probe < now + timedelta(days=3):
                shift = self.instance(probe)
                end = parse(shift["end"])
                if not eligible or shift["id"] in eligible:
                    return end
                probe = end
            raise ValueError(
                "No upcoming assigned shift is available. Choose another deadline or shift."
            )
        if preset == "WEEK_END":
            end_date = today + timedelta(days=7 - today.weekday())
        elif preset == "MONTH_END":
            end_date = (today.replace(day=28) + timedelta(days=4)).replace(day=1)
        elif preset == "CUSTOM":
            if custom_date is None:
                raise ValueError("Choose a deadline date.")
            end_date = custom_date + timedelta(days=1)
        else:
            raise ValueError("Unknown deadline preset.")
        deadline = self.boundary(end_date, 0)
        if deadline <= now:
            raise ValueError("Choose today or a future deadline date.")
        return deadline
