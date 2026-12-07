"""Explicit calendar closures and working-date calculations."""

import json
from datetime import date, timedelta
from .domain import required, stamp, parse


class WorkDays:
    def init_work_days(self):
        if self.db.execute("PRAGMA user_version").fetchone()[0] >= 3:
            return
        self.backup(
            self.path.with_name(
                "pre-calendar-days-off-"
                + self.now().strftime("%Y%m%d%H%M%S%f")
                + ".sqlite3"
            )
        )
        with self.tx():
            self.db.execute(
                """CREATE TABLE work_days_off(day TEXT NOT NULL,shift_id INTEGER NOT NULL CHECK(shift_id>=0),reason TEXT NOT NULL,PRIMARY KEY(day,shift_id))"""
            )
            self.db.execute("ALTER TABLE grab_pools ADD COLUMN nominal_end TEXT")
            self.db.execute("UPDATE grab_pools SET nominal_end=end")
            self.db.execute("PRAGMA user_version=3")

    def day_off_rows(self, day):
        day = day.isoformat() if isinstance(day, date) else day
        return [
            dict(r)
            for r in self.db.execute(
                "SELECT * FROM work_days_off WHERE day=? ORDER BY shift_id", (day,)
            )
        ]

    def is_working_day(self, day, sid):
        day = day.isoformat() if isinstance(day, date) else day
        return not self.db.execute(
            "SELECT 1 FROM work_days_off WHERE day=? AND shift_id IN (0,?) LIMIT 1",
            (day, sid),
        ).fetchone()

    def working_dates(self, start, end, sid):
        start = date.fromisoformat(start) if isinstance(start, str) else start
        end = date.fromisoformat(end) if isinstance(end, str) else end
        if end < start:
            return 0
        off = self.db.execute(
            "SELECT COUNT(DISTINCT day) FROM work_days_off WHERE day BETWEEN ? AND ? AND shift_id IN (0,?)",
            (start.isoformat(), end.isoformat(), sid),
        ).fetchone()[0]
        return (end - start).days + 1 - off

    def working_end(self, start, count, sid):
        start = date.fromisoformat(start) if isinstance(start, str) else start
        end = start + timedelta(days=count - 1)
        while True:
            missing = count - self.working_dates(start, end, sid)
            if not missing:
                return end
            end += timedelta(days=missing)

    def save_days_off(self, start, end, shift_ids, reason, actor, weekends_only=False):
        start = date.fromisoformat(start)
        end = date.fromisoformat(end)
        reason = required(reason)
        actor = required(actor)
        if start < self.today():
            raise ValueError(
                "Past dates cannot be changed. Existing history is preserved."
            )
        if (
            end < start
            or (end - start).days > 365
            or end > self.today() + timedelta(days=3660)
        ):
            raise ValueError(
                "Choose a range of up to 366 dates within the next ten years."
            )
        active = {s["id"] for s in self.shifts()}
        ids = set(shift_ids)
        if not ids <= active:
            raise ValueError("Select active shifts.")
        stored = [0] if ids == active else sorted(ids)
        with self.tx():
            day = start
            while day <= end:
                if not weekends_only or day.weekday() >= 5:
                    before = self.day_off_rows(day)
                    self.db.execute(
                        "DELETE FROM work_days_off WHERE day=?", (day.isoformat(),)
                    )
                    for sid in stored:
                        self.db.execute(
                            "INSERT INTO work_days_off VALUES(?,?,?)",
                            (day.isoformat(), sid, reason),
                        )
                    self.event(
                        "DAY_OFF_UPDATED",
                        actor=actor,
                        data={
                            "day": day.isoformat(),
                            "off_shifts": sorted(ids),
                            "all_shifts": stored == [0],
                            "reason": reason,
                            "previous": before,
                        },
                    )
                day += timedelta(days=1)
            # Revisit unmaterialized recurring work for today; natural keys protect existing rows.
            for t in self.templates():
                key = "cursor:" + str(t["task_id"])
                cursor = self.setting(key)
                if cursor and cursor > start.isoformat():
                    self.set(key, start.isoformat())

    def reassign_days_off(self, replacements, cutover):
        """Apply explicit shift replacements without losing future closures."""
        local_day = cutover.astimezone(self.zone).date()
        overnight = self.instance(cutover)
        for old, new in replacements.items():
            first = (
                min(local_day, date.fromisoformat(overnight["date"]))
                if new == overnight["id"]
                else local_day
            )
            rows = self.db.execute(
                "SELECT * FROM work_days_off WHERE shift_id=? AND day>=?",
                (old, first.isoformat()),
            ).fetchall()
            for row in rows:
                prior = self.db.execute(
                    "SELECT reason FROM work_days_off WHERE day=? AND shift_id=?",
                    (row["day"], new),
                ).fetchone()
                reason = row["reason"]
                if prior and prior["reason"] != reason:
                    reason = prior["reason"] + "; " + reason
                self.db.execute(
                    "INSERT INTO work_days_off VALUES(?,?,?) ON CONFLICT(day,shift_id) DO UPDATE SET reason=excluded.reason",
                    (row["day"], new, reason),
                )
                # Retain yesterday's original mark for history/overnight attribution.
                if row["day"] >= local_day.isoformat():
                    self.db.execute(
                        "DELETE FROM work_days_off WHERE day=? AND shift_id=?",
                        (row["day"], old),
                    )
                self.event(
                    "DAY_OFF_SHIFT_REASSIGNED",
                    data={"day": row["day"], "from": old, "to": new, "reason": reason},
                    effective=stamp(cutover),
                )

    def next_working_instance(self, instant):
        while True:
            shift = self.instance(instant)
            if self.is_working_day(shift["date"], shift["id"]):
                return shift
            instant = parse(shift["end"])

    def grab_shift_end(self, pool, sid):
        nominal = date.fromisoformat(pool.get("nominal_end") or pool["end"])
        start = date.fromisoformat(pool["start"])
        return self.working_end(start, (nominal - start).days + 1, sid)

    def grab_adjusted_pool(self, pool):
        if pool["status"] == "CLOSED":
            return pool
        active = {s["id"] for s in self.shifts()}
        ends = [
            self.grab_shift_end(pool, int(sid))
            for sid, n in pool["quotas"].items()
            if n and int(sid) in active
        ]
        if ends:
            pool["end"] = max(ends).isoformat()
        return pool

    def grab_shift_eligible(self, pool, day, sid):
        return (
            pool["start"] <= day.isoformat()
            and self.is_working_day(day, sid)
            and (day.isoformat() > pool["end"] or day <= self.grab_shift_end(pool, sid))
        )
