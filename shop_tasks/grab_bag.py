"""Private pool management and atomic daily draws; no Qt dependencies."""

import calendar
import hashlib
import hmac
import json
import secrets
import time
from datetime import date, timedelta
from .domain import required, stamp, parse, OPEN


def period_end(start, duration, anchor=None, target_days=None):
    if duration == "DAYS":
        if type(target_days) is not int or not 1 <= target_days <= 3660:
            raise ValueError("Enter 1 to 3660 working days.")
        return start + timedelta(days=target_days)
    if duration == "WEEK":
        return start + timedelta(days=7)
    if duration != "MONTH":
        raise ValueError("Choose a valid pool duration.")
    nxt = (start.replace(day=28) + timedelta(days=4)).replace(day=1)
    return nxt.replace(
        day=min(anchor or start.day, calendar.monthrange(nxt.year, nxt.month)[1])
    )


class GrabBag:
    def init_grab(self):
        self.grab_lock()
        if self.db.execute("PRAGMA user_version").fetchone()[0] == 1:
            self.backup(
                self.path.with_name(
                    "pre-grab-bag-" + self.now().strftime("%Y%m%d%H%M%S%f") + ".sqlite3"
                )
            )
        self.db.executescript("""
        BEGIN IMMEDIATE;
        CREATE TABLE IF NOT EXISTS grab_pools(
          id INTEGER PRIMARY KEY, name TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
          duration TEXT NOT NULL CHECK(duration IN ('WEEK','MONTH')), anchor INTEGER NOT NULL,
          quotas TEXT NOT NULL CHECK(json_valid(quotas)), repeat INTEGER NOT NULL DEFAULT 0,
          status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','ACTIVE','CLOSED')));
        CREATE TABLE IF NOT EXISTS grab_items(
          id INTEGER PRIMARY KEY, pool_id INTEGER NOT NULL REFERENCES grab_pools(id), root TEXT NOT NULL,
          title TEXT NOT NULL, objective TEXT NOT NULL, director_type TEXT NOT NULL, director_name TEXT NOT NULL,
          active INTEGER NOT NULL DEFAULT 1, UNIQUE(pool_id,root));
        CREATE TABLE IF NOT EXISTS grab_issues(
          item_id INTEGER PRIMARY KEY REFERENCES grab_items(id), occurrence_id INTEGER NOT NULL UNIQUE REFERENCES occurrences(id),
          task_id INTEGER NOT NULL UNIQUE REFERENCES tasks(id));
        CREATE TABLE IF NOT EXISTS grab_runs(
          pool_id INTEGER NOT NULL REFERENCES grab_pools(id), day TEXT NOT NULL, PRIMARY KEY(pool_id,day));
        CREATE TABLE IF NOT EXISTS grab_audit(
          id INTEGER PRIMARY KEY, at TEXT NOT NULL, actor TEXT NOT NULL, action TEXT NOT NULL, data TEXT NOT NULL);
        CREATE TRIGGER IF NOT EXISTS grab_audit_no_update BEFORE UPDATE ON grab_audit BEGIN SELECT RAISE(ABORT,'History is immutable'); END;
        CREATE TRIGGER IF NOT EXISTS grab_audit_no_delete BEFORE DELETE ON grab_audit BEGIN SELECT RAISE(ABORT,'History is immutable'); END;
        COMMIT;
        """)

        if self.db.execute("PRAGMA user_version").fetchone()[0] < 2:
            self.db.execute("PRAGMA user_version=2")

    def grab_lock(self):
        self._grab_token = None
        self._grab_until = 0

    def grab_authorized(self, token):
        if not self.grab_password_required:
            return True
        return bool(
            token
            and self._grab_token
            and hmac.compare_digest(token, self._grab_token)
            and time.monotonic() < self._grab_until
        )

    def _grab_require(self, token):
        if not self.grab_authorized(token):
            raise ValueError("Grab Bag is locked. Enter your password.")

    def _grab_hash(self, password, salt):
        return hashlib.pbkdf2_hmac(
            "sha256", password.encode(), bytes.fromhex(salt), 600000
        ).hex()

    def _grab_password(self, password):
        if len(password) < 8 or len(password) > 256:
            raise ValueError("Use a password of 8 to 256 characters.")
        salt = secrets.token_hex(16)
        return json.dumps({"salt": salt, "hash": self._grab_hash(password, salt)})

    def grab_setup(self, password):
        if self.setting("grab_password"):
            raise ValueError("A password is already set.")
        value = self._grab_password(password)
        with self.tx():
            self.set("grab_password", value)
        return self.grab_unlock(password)

    def grab_unlock(self, password):
        raw = self.setting("grab_password")
        if not raw:
            raise ValueError("Set a Grab Bag password first.")
        if len(password) > 256:
            raise ValueError("Incorrect password.")
        value = json.loads(raw)
        if not hmac.compare_digest(
            value["hash"], self._grab_hash(password, value["salt"])
        ):
            raise ValueError("Incorrect password.")
        self._grab_token = secrets.token_hex(32)
        self._grab_until = time.monotonic() + 300
        return self._grab_token

    def grab_change_password(self, token, old, new):
        self._grab_require(token)
        value = json.loads(self.setting("grab_password"))
        if not hmac.compare_digest(value["hash"], self._grab_hash(old, value["salt"])):
            raise ValueError("Incorrect current password.")
        encoded = self._grab_password(new)
        with self.tx():
            self.set("grab_password", encoded)
        self.grab_lock()

    def _grab_audit(self, actor, action, data):
        self.db.execute(
            "INSERT INTO grab_audit(at,actor,action,data) VALUES(?,?,?,?)",
            (stamp(self.now()), required(actor), action, json.dumps(data)),
        )

    def grab_retire(self, token, pid, actor, delete=False):
        """Remove a pool from management without erasing issued work or history."""
        self._grab_require(token)
        actor = required(actor)
        with self.tx():
            pool = self._grab_pool(pid)
            lifecycle = "DELETED" if delete else "ARCHIVED"
            self.db.execute(
                "UPDATE grab_pools SET status='CLOSED',repeat=0,end=? WHERE id=?",
                (pool["end"], pid),
            )
            self.set(f"grab_pool_lifecycle_{pid}", lifecycle)
            self._grab_audit(
                actor, "POOL_" + lifecycle, {"pool": pid, "name": pool["name"]}
            )

    def grab_pools(self, token, include_archived=False):
        self._grab_require(token)
        result = []
        for r in self.db.execute("SELECT * FROM grab_pools ORDER BY id DESC"):
            lifecycle = self.setting(f"grab_pool_lifecycle_{r['id']}")
            if lifecycle == "DELETED" or (
                lifecycle == "ARCHIVED" and not include_archived
            ):
                continue
            result.append(
                self.grab_adjusted_pool(
                    dict(r, quotas=json.loads(r["quotas"]), lifecycle=lifecycle)
                )
            )
        return result

    def _grab_pool(self, pid):
        row = self.db.execute("SELECT * FROM grab_pools WHERE id=?", (pid,)).fetchone()
        if not row or self.setting(f"grab_pool_lifecycle_{pid}") == "DELETED":
            raise ValueError("Select a pool that has not been deleted.")
        return self.grab_adjusted_pool(dict(row, quotas=json.loads(row["quotas"])))

    def grab_items(self, token, pid):
        self._grab_require(token)
        rows = self.db.execute(
            """SELECT i.*, o.id AS occurrence_id,o.state FROM grab_items i
          LEFT JOIN grab_issues g ON g.item_id=i.id LEFT JOIN occurrences o ON o.id=g.occurrence_id
          WHERE i.pool_id=? AND i.active=1 ORDER BY i.id""",
            (pid,),
        )
        result = []
        for row in rows:
            item = dict(row)
            if not item["state"]:
                item["state"] = (
                    "WAITING ON PRIOR TASK"
                    if self._grab_open_root(item["root"])
                    else "AVAILABLE"
                )
            result.append(item)
        return result

    def _grab_open_root(self, root):
        return (
            self.db.execute(
                """SELECT 1 FROM grab_items i JOIN grab_issues g ON g.item_id=i.id
          JOIN occurrences o ON o.id=g.occurrence_id WHERE i.root=? AND o.state IN ('OPEN','IN_PROGRESS') LIMIT 1""",
                (root,),
            ).fetchone()
            is not None
        )

    def _grab_quotas(self, quotas):
        active = {s["id"] for s in self.shifts()}
        result = {}
        for sid, n in quotas.items():
            if int(sid) not in active or type(n) is not int or not 0 <= n <= 1000:
                raise ValueError("Use active shifts and quantities from 0 to 1000.")
            result[str(int(sid))] = n
        return result

    def _grab_create(
        self,
        name,
        start,
        duration,
        quotas,
        repeat,
        copy_from=None,
        anchor=None,
        target_days=None,
    ):
        end = period_end(start, duration, anchor, target_days)
        # Legacy column now records the calendar participants, not assignment limits.
        calendar_quotas = (
            quotas if any(quotas.values()) else {str(s["id"]): 1 for s in self.shifts()}
        )
        pid = self.db.execute(
            "INSERT INTO grab_pools(name,start,end,duration,anchor,quotas,repeat,nominal_end,target_days) VALUES(?,?,?,?,?,?,?,?,?)",
            (
                required(name),
                start.isoformat(),
                (end - timedelta(days=1)).isoformat(),
                duration,
                anchor or start.day,
                json.dumps(calendar_quotas),
                int(bool(repeat)),
                (end - timedelta(days=1)).isoformat(),
                target_days,
            ),
        ).lastrowid
        if copy_from:
            self.db.execute(
                """INSERT INTO grab_items(pool_id,root,title,objective,director_type,director_name)
              SELECT ?,root,title,objective,director_type,director_name FROM grab_items WHERE pool_id=? AND active=1""",
                (pid, copy_from),
            )
        return pid

    def grab_create(
        self,
        token,
        name,
        start,
        duration,
        quotas,
        actor,
        copy_from=None,
        repeat=False,
        target_days=None,
    ):
        self._grab_require(token)
        required(actor)
        start = date.fromisoformat(start)
        if start < self.today():
            raise ValueError("Start date must be today or later.")
        quotas = self._grab_quotas(quotas)
        if copy_from:
            self._grab_pool(copy_from)
        with self.tx():
            if not self.setting("grab_daily_limits"):
                self.set("grab_daily_limits", json.dumps(quotas))
            pid = self._grab_create(
                name,
                start,
                duration,
                quotas,
                repeat,
                copy_from,
                target_days=target_days,
            )
            self._grab_audit(
                actor, "POOL_CREATED", {"pool": pid, "copy_from": copy_from}
            )
        return pid

    def grab_configure(
        self, token, pid, quotas, repeat, actor, target_days=None, name=None, start=None
    ):
        self._grab_require(token)
        actor = required(actor)
        pool = self._grab_pool(pid)
        if pool["status"] == "CLOSED":
            raise ValueError("Create a new period to edit a closed pool.")
        next_name = pool["name"] if name is None else name.strip()
        if not next_name:
            raise ValueError("Pool name is required.")
        next_start = date.fromisoformat(start or pool["start"])
        changed_start = next_start.isoformat() != pool["start"]
        if changed_start:
            if pool["status"] != "DRAFT":
                raise ValueError("Only a draft pool's start date can be changed.")
            if next_start < self.today():
                raise ValueError("Start date must be today or later.")
        duration = "DAYS" if target_days is not None else pool["duration"]
        count = target_days if target_days is not None else pool["target_days"]
        anchor = next_start.day if changed_start else pool["anchor"]
        nominal = (
            period_end(next_start, duration, anchor, count) - timedelta(days=1)
        ).isoformat()
        self._grab_quotas(quotas)
        with self.tx():
            self.db.execute(
                "UPDATE grab_pools SET name=?,start=?,anchor=?,duration=?,target_days=?,nominal_end=?,repeat=? WHERE id=?",
                (
                    next_name,
                    next_start.isoformat(),
                    anchor,
                    duration,
                    count,
                    nominal,
                    int(bool(repeat)),
                    pid,
                ),
            )
            adjusted = self._grab_pool(pid)
            self.db.execute(
                "UPDATE grab_pools SET end=? WHERE id=?", (adjusted["end"], pid)
            )
            self._grab_audit(
                actor,
                "POOL_CONFIGURED",
                {
                    "pool": pid,
                    "repeat": bool(repeat),
                    "target_days": count,
                    "before": pool,
                    "after": adjusted,
                },
            )

    def grab_save_item(
        self,
        token,
        pid,
        title,
        objective,
        director_type,
        director_name,
        actor,
        item_id=None,
    ):
        self._grab_require(token)
        pool = self._grab_pool(pid)
        if pool["status"] == "CLOSED":
            raise ValueError("Start a new period to edit this pool.")
        title = required(title)
        objective = required(objective)
        director_name = required(director_name)
        if len(title) > 200 or len(director_name) > 100:
            raise ValueError("Title limit is 200; director limit is 100 characters.")
        if director_type not in ("SGT", "AIRMAN"):
            raise ValueError("Select directing authority.")
        with self.tx():
            if item_id:
                row = self.db.execute(
                    "SELECT * FROM grab_items WHERE id=? AND pool_id=?", (item_id, pid)
                ).fetchone()
                if (
                    not row
                    or self.db.execute(
                        "SELECT 1 FROM grab_issues WHERE item_id=?", (item_id,)
                    ).fetchone()
                ):
                    raise ValueError("Only unissued tasks can be edited.")
                self.db.execute(
                    "UPDATE grab_items SET title=?,objective=?,director_type=?,director_name=? WHERE id=?",
                    (title, objective, director_type, director_name, item_id),
                )
            else:
                item_id = self.db.execute(
                    "INSERT INTO grab_items(pool_id,root,title,objective,director_type,director_name) VALUES(?,?,?,?,?,?)",
                    (
                        pid,
                        secrets.token_hex(16),
                        title,
                        objective,
                        director_type,
                        director_name,
                    ),
                ).lastrowid
            self._grab_audit(
                actor,
                "ITEM_SAVED",
                {
                    "pool": pid,
                    "item": item_id,
                    "title": title,
                    "objective": objective,
                    "director_type": director_type,
                    "director_name": director_name,
                },
            )
        return item_id

    def grab_remove_item(self, token, item_id, actor):
        self._grab_require(token)
        if self.db.execute(
            "SELECT 1 FROM grab_issues WHERE item_id=?", (item_id,)
        ).fetchone():
            raise ValueError(
                "Issued tasks retain their history and cannot be removed from the pool."
            )
        with self.tx():
            self.db.execute("UPDATE grab_items SET active=0 WHERE id=?", (item_id,))
            self._grab_audit(actor, "ITEM_REMOVED", {"item": item_id})

    def grab_activate(self, token, pid, actor):
        self._grab_require(token)
        pool = self._grab_pool(pid)
        if pool["status"] != "DRAFT":
            raise ValueError("Only a draft pool can be activated.")
        if pool["end"] < self.today().isoformat():
            raise ValueError("This period has ended. Create a new period.")
        if not self.grab_items(token, pid):
            raise ValueError("Add tasks before activating the pool.")
        with self.tx():
            self.db.execute("UPDATE grab_pools SET status='ACTIVE' WHERE id=?", (pid,))
            self._grab_audit(actor, "POOL_ACTIVATED", {"pool": pid})

    def grab_reconcile(self):
        """Pool lifecycles and one mixed draw, inside the scheduler transaction."""
        today = self.today()
        active = self.db.execute(
            "SELECT id FROM grab_pools WHERE status='ACTIVE'"
        ).fetchall()
        for row in active:
            p = self._grab_pool(row["id"])
            self.db.execute(
                "UPDATE grab_pools SET end=? WHERE id=?", (p["end"], p["id"])
            )
            if today.isoformat() <= p["end"] or self._grab_unfinished(p["id"]):
                continue
            self.db.execute(
                "UPDATE grab_pools SET status='CLOSED' WHERE id=?", (p["id"],)
            )
            if p["repeat"]:
                anchor = (
                    p["anchor"]
                    if p["end"] == p["nominal_end"]
                    and today == date.fromisoformat(p["end"]) + timedelta(days=1)
                    else today.day
                )
                pid = self._grab_create(
                    p["name"],
                    today,
                    p["duration"],
                    self._grab_limits(),
                    True,
                    p["id"],
                    anchor=anchor,
                    target_days=p["target_days"],
                )
                self.db.execute(
                    "UPDATE grab_pools SET status='ACTIVE' WHERE id=?", (pid,)
                )
                self._grab_audit(
                    "System", "POOL_AUTO_RESET", {"previous": p["id"], "pool": pid}
                )
        # Includes legacy batches; editing limits/activating a pool cannot double issue.
        if self.db.execute(
            "SELECT 1 FROM grab_runs WHERE day=?", (today.isoformat(),)
        ).fetchone():
            return
        pools = [
            self._grab_pool(r["id"])
            for r in self.db.execute("SELECT id FROM grab_pools WHERE status='ACTIVE'")
        ]
        assignments = self._grab_assignments(pools, today)
        if not assignments:
            return
        counts = {}
        for item, shift in assignments:
            counts[item["pool_id"]] = counts.get(item["pool_id"], 0) + 1
            self._grab_issue(item, shift, today)
        for pid, count in counts.items():
            self.db.execute(
                "INSERT INTO grab_runs VALUES(?,?)", (pid, today.isoformat())
            )
            self._grab_audit(
                "System",
                "DAILY_DRAW",
                {"pool": pid, "date": today.isoformat(), "issued": count},
            )

    def _grab_issue(self, item, shift, today):
        data = {
            "category": "DAILY",
            "title": "GRAB BAG: " + item["title"],
            "objective": item["objective"],
            "director_type": item["director_type"],
            "director_name": item["director_name"],
            "shifts": [shift["id"]],
            "scope": "PER_SHIFT",
            "transfer": False,
            "schedule": {"mode": "ONCE"},
            "grab_bag": True,
        }
        tid = self.db.execute("INSERT INTO tasks(active) VALUES(0)").lastrowid
        release = self.boundary(today, shift["start"])
        due = parse(self.instance(release)["end"])
        oid = self.insert_occ(
            tid,
            None,
            "grab:" + str(item["id"]),
            "shift:" + str(shift["id"]),
            today,
            data,
            release,
            due,
        )
        self.db.execute("INSERT INTO grab_issues VALUES(?,?,?)", (item["id"], oid, tid))
