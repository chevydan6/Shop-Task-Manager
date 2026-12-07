from .pool_periods import upgrade_grab_days, upgrade_shared_grab
import calendar, csv, json, os, sqlite3, uuid
from contextlib import contextmanager, closing
from datetime import datetime, date, time, timedelta, timezone
from pathlib import Path
from zoneinfo import ZoneInfo
from .domain import UTC, OPEN, stamp, parse, required


class Backup:
    def backup(self, dest):
        dest = Path(dest)
        if dest.resolve() == self.path.resolve():
            raise ValueError("Choose another backup file")
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_suffix(".partial")
        with closing(sqlite3.connect(tmp)) as out:
            self.db.backup(out)
            if out.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Backup verification failed")
        os.replace(tmp, dest)

    def restore(self, source):
        if Path(source).resolve() == self.path.resolve():
            raise ValueError("Select a backup, not the active database")
        if not Path(source).is_file():
            raise ValueError("Backup file does not exist")
        with closing(sqlite3.connect(source)) as c:
            if (
                c.execute("PRAGMA application_id").fetchone()[0] != 1398033741
                or c.execute("PRAGMA user_version").fetchone()[0] not in (1, 2, 3, 4, 5)
                or c.execute("PRAGMA integrity_check").fetchone()[0] != "ok"
                or c.execute("PRAGMA foreign_key_check").fetchall()
            ):
                raise ValueError("Invalid or unsupported backup")
        self.backup(
            self.path.with_name(
                "pre-restore-" + self.now().strftime("%Y%m%d%H%M%S%f") + ".sqlite3"
            )
        )
        temp = self.path.with_suffix(".restore")
        with closing(sqlite3.connect(source)) as c, closing(
            sqlite3.connect(temp)
        ) as out:
            c.backup(out)
        self.close()
        os.replace(temp, self.path)
        self.connect()
        self.zone = ZoneInfo(self.setting("zone"))
        self.init_grab()
        self.init_work_days()
        upgrade_grab_days(self)
        upgrade_shared_grab(self)
        with self.tx():
            self.event("RESTORED", data={"source": str(source)})
