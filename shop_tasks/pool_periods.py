"""Schema upgrade for explicit Grab Bag working-day counts."""


def upgrade_grab_days(store):
    if store.db.execute("PRAGMA user_version").fetchone()[0] >= 4:
        return
    store.backup(
        store.path.with_name(
            "pre-grab-days-" + store.now().strftime("%Y%m%d%H%M%S%f") + ".sqlite3"
        )
    )
    # Rebuild the parent without renaming it first, preserving child FK targets.
    store.db.execute("PRAGMA foreign_keys=OFF")
    try:
        with store.tx():
            store.db.execute(
                """CREATE TABLE grab_pools_v4(
              id INTEGER PRIMARY KEY, name TEXT NOT NULL, start TEXT NOT NULL, end TEXT NOT NULL,
              duration TEXT NOT NULL CHECK(duration IN ('WEEK','MONTH','DAYS')), anchor INTEGER NOT NULL,
              quotas TEXT NOT NULL CHECK(json_valid(quotas)), repeat INTEGER NOT NULL DEFAULT 0,
              status TEXT NOT NULL DEFAULT 'DRAFT' CHECK(status IN ('DRAFT','ACTIVE','CLOSED')),
              nominal_end TEXT, target_days INTEGER CHECK(target_days BETWEEN 1 AND 3660),
              CHECK((duration='DAYS' AND target_days IS NOT NULL) OR (duration!='DAYS' AND target_days IS NULL)))"""
            )
            store.db.execute(
                "INSERT INTO grab_pools_v4(id,name,start,end,duration,anchor,quotas,repeat,status,nominal_end) SELECT id,name,start,end,duration,anchor,quotas,repeat,status,nominal_end FROM grab_pools"
            )
            store.db.execute("DROP TABLE grab_pools")
            store.db.execute("ALTER TABLE grab_pools_v4 RENAME TO grab_pools")
            store.db.execute(
                "CREATE UNIQUE INDEX grab_one_active ON grab_pools(status) WHERE status='ACTIVE'"
            )
            if store.db.execute("PRAGMA foreign_key_check").fetchall():
                raise ValueError("Pool upgrade failed foreign-key verification.")
            store.db.execute("PRAGMA user_version=4")
    finally:
        store.db.execute("PRAGMA foreign_keys=ON")


def upgrade_shared_grab(store):
    """Keep issued work intact while allowing concurrent pools and shared limits."""
    import json

    if store.db.execute("PRAGMA user_version").fetchone()[0] >= 5:
        return
    store.backup(
        store.path.with_name(
            "pre-shared-grab-" + store.now().strftime("%Y%m%d%H%M%S%f") + ".sqlite3"
        )
    )
    with store.tx():
        store.db.execute("DROP INDEX IF EXISTS grab_one_active")
        if not store.setting("grab_daily_limits"):
            rows = store.db.execute(
                "SELECT id,quotas FROM grab_pools WHERE status IN ('ACTIVE','DRAFT') "
                "ORDER BY CASE status WHEN 'ACTIVE' THEN 0 ELSE 1 END,id DESC"
            ).fetchall()
            source = next(
                (
                    r
                    for r in rows
                    if not store.setting(f"grab_pool_lifecycle_{r['id']}")
                ),
                None,
            )
            if source:
                store.set("grab_daily_limits", source["quotas"])
        store.db.execute("PRAGMA user_version=5")
