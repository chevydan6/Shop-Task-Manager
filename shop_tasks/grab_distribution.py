"""Shop-wide Grab Bag limits, deadline pacing, and private capacity warnings."""

import json
import math
import secrets
from datetime import date, timedelta
from .domain import required


class GrabDistribution:
    def _grab_limits(self):
        active = {str(s["id"]) for s in self.shifts()}
        return {
            sid: n
            for sid, n in json.loads(self.setting("grab_daily_limits") or "{}").items()
            if sid in active
        }

    def grab_limits(self, token):
        self._grab_require(token)
        return self._grab_limits()

    def grab_set_limits(self, token, quotas, actor):
        self._grab_require(token)
        actor = required(actor)
        active = {s["id"] for s in self.shifts()}
        result = {}
        for sid, n in quotas.items():
            if int(sid) not in active or type(n) is not int or not 0 <= n <= 1000:
                raise ValueError("Use active shifts and daily limits from 0 to 1000.")
            result[str(int(sid))] = n
        with self.tx():
            before = self._grab_limits()
            self.set("grab_daily_limits", json.dumps(result))
            self._grab_audit(
                actor, "DAILY_LIMITS_CHANGED", {"before": before, "limits": result}
            )

    def _grab_available(self, pid):
        return [
            dict(r)
            for r in self.db.execute(
                """
            SELECT i.* FROM grab_items i WHERE i.pool_id=? AND i.active=1
            AND NOT EXISTS(SELECT 1 FROM grab_issues g WHERE g.item_id=i.id)
            AND NOT EXISTS(SELECT 1 FROM grab_items prior JOIN grab_issues g ON g.item_id=prior.id
                JOIN occurrences o ON o.id=g.occurrence_id
                WHERE prior.root=i.root AND o.state IN ('OPEN','IN_PROGRESS'))
            """,
                (pid,),
            )
        ]

    def _grab_counts(self, pid):
        row = self.db.execute(
            """SELECT
            SUM(CASE WHEN g.item_id IS NULL AND i.active=1 THEN 1 ELSE 0 END) AS unissued,
            SUM(CASE WHEN o.state IN ('OPEN','IN_PROGRESS') THEN 1 ELSE 0 END) AS outstanding
            FROM grab_items i LEFT JOIN grab_issues g ON g.item_id=i.id
            LEFT JOIN occurrences o ON o.id=g.occurrence_id WHERE i.pool_id=?""",
            (pid,),
        ).fetchone()
        return (row["unissued"] or 0, row["outstanding"] or 0)

    def _grab_unfinished(self, pid):
        return sum(self._grab_counts(pid))

    def _grab_slots_remaining(self, p, start):
        limits = self._grab_limits()
        return sum(
            limits.get(str(s["id"]), 0)
            * self.working_dates(
                max(start, date.fromisoformat(p["start"])),
                min(date.fromisoformat(p["end"]), self.grab_shift_end(p, s["id"])),
                s["id"],
            )
            for s in self.shifts()
        )

    def _grab_assignments(self, pools, today):
        rng = secrets.SystemRandom()
        limits = self._grab_limits()
        slots = [
            s
            for s in self.shifts()
            if self.is_working_day(today, s["id"])
            for _ in range(limits.get(str(s["id"]), 0))
        ]
        if not slots:
            return []
        rng.shuffle(slots)
        requests = []
        for p in pools:
            if p["start"] > today.isoformat():
                continue
            items = self._grab_available(p["id"])
            eligible_ids = {
                shift["id"]
                for shift in self.shifts()
                if self.grab_shift_eligible(p, today, shift["id"])
            }
            eligible = sum(s["id"] in eligible_ids for s in slots)
            capacity = self._grab_slots_remaining(p, today)
            target = min(
                len(items), math.ceil(len(items) * eligible / max(1, capacity))
            )
            rng.shuffle(items)
            requests.append((p, items, target, eligible_ids))
        # Random ties, with earlier deadlines taking precedence when limits bind.
        rng.shuffle(requests)
        requests.sort(key=lambda request: request[0]["end"])
        assignments = []
        roots = set()
        for p, items, target, eligible_ids in requests:
            issued = 0
            for item in items:
                if issued >= target:
                    break
                if item["root"] in roots:
                    continue
                index = next(
                    (n for n, shift in enumerate(slots) if shift["id"] in eligible_ids),
                    None,
                )
                if index is None:
                    break
                assignments.append((item, slots.pop(index)))
                roots.add(item["root"])
                issued += 1
        return assignments

    def grab_capacity(self, token, pid):
        self._grab_require(token)
        p = self._grab_pool(pid)
        today = self.today()
        start = today
        if self.db.execute(
            "SELECT 1 FROM grab_runs WHERE day=?", (today.isoformat(),)
        ).fetchone():
            start += timedelta(days=1)
        available = len(self._grab_available(pid))
        unissued, outstanding = self._grab_counts(pid)
        capacity = self._grab_slots_remaining(p, start)
        limits = self._grab_limits()
        daily = sum(limits.get(str(s["id"]), 0) for s in self.shifts())
        # Count the union of eligible working dates for the selected pool.
        day = max(start, date.fromisoformat(p["start"]))
        days = 0
        ends = {
            s["id"]: self.grab_shift_end(p, s["id"])
            for s in self.shifts()
            if limits.get(str(s["id"]), 0)
        }
        off = {}
        for row in self.db.execute(
            "SELECT day,shift_id FROM work_days_off WHERE day BETWEEN ? AND ?",
            (day.isoformat(), p["end"]),
        ):
            off.setdefault(row["day"], set()).add(row["shift_id"])
        while day.isoformat() <= p["end"]:
            excluded = off.get(day.isoformat(), set())
            if 0 not in excluded and any(
                day <= end and sid not in excluded for sid, end in ends.items()
            ):
                days += 1
            day += timedelta(days=1)
        competing = [
            self._grab_pool(r["id"])
            for r in self.db.execute(
                "SELECT id FROM grab_pools WHERE status='ACTIVE' AND id!=?", (pid,)
            )
        ]
        if p["status"] != "CLOSED":
            competing.append(p)
        warning = ""
        # Shared capacity is counted once, not once per pool. Check each deadline.
        for end in sorted({q["end"] for q in competing}):
            group = [q for q in competing if q["end"] <= end]
            demand = sum(self._grab_counts(q["id"])[0] for q in group)
            earliest = max(start, min(date.fromisoformat(q["start"]) for q in group))
            slots = sum(
                limits.get(str(s["id"]), 0)
                * self.working_dates(earliest, date.fromisoformat(end), s["id"])
                for s in self.shifts()
            )
            if demand > slots:
                warning = f"WARNING: {demand} unissued jobs compete for {slots} shared slots by {end}. Pools will continue until finished."
                break
        if unissued > capacity and not warning:
            warning = f"WARNING: This pool has {unissued} unissued jobs and {capacity} slots before its deadline. It will continue until finished."
        overdue = (
            today.isoformat() > p["end"]
            and bool(unissued + outstanding)
            and p["status"] == "ACTIVE"
        )
        if overdue:
            warning = (
                f"WARNING: Past deadline — extended until finished ({unissued} unissued, {outstanding} issued and unfinished). "
                + warning
            )
        if p["status"] == "CLOSED":
            warning = ""
        return dict(
            available=available,
            unissued=unissued,
            outstanding=outstanding,
            days=days,
            daily=daily,
            capacity=capacity,
            warning=warning,
            overdue=overdue,
        )
