"""Excel-compatible Grab Bag CSV exchange; private, validated, append-only import."""

import csv
import io
import os
import secrets
import tempfile
from pathlib import Path
from .domain import required

HEADERS = ("Task title", "GOAL / Instructions", "Directed by", "Director name")
FIELDS = ("title", "objective", "director_type", "director_name")
MAX_ROWS = 5000
MAX_BYTES = 10 * 1024 * 1024


def spreadsheet_text(value):
    # Excel interprets these prefixes as formulas. Escape apostrophes too so
    # exports can be read back without losing a literal leading apostrophe.
    value = str(value)
    return (
        "'" + value
        if value
        and (
            value[0] == "'"
            or value.lstrip().startswith(("=", "+", "-", "@"))
            or value[0] in "\t\r\n"
        )
        else value
    )


def unescape_text(value):
    if value.startswith("'"):
        rest = value[1:]
        if (
            rest.startswith("'")
            or rest.lstrip().startswith(("=", "+", "-", "@"))
            or (rest and rest[0] in "\t\r\n")
        ):
            return rest
    return value


def normalized(row):
    result = {field: required(row.get(field, "")) for field in FIELDS}
    authority = result["director_type"].upper().replace("-DIRECTED", "").strip()
    if authority not in ("SGT", "AIRMAN"):
        raise ValueError("Directed by must be SGT or AIRMAN.")
    result["director_type"] = authority
    if len(result["title"]) > 200:
        raise ValueError("Task title must be 200 characters or fewer.")
    if len(result["director_name"]) > 100:
        raise ValueError("Director name must be 100 characters or fewer.")
    return result


def identity(row):
    return (
        row["title"].casefold(),
        row["objective"],
        row["director_type"],
        row["director_name"].casefold(),
    )


class GrabBagCSV:
    def _grab_csv_check(self, token, pid):
        self._grab_require(token)
        pool = self._grab_pool(pid)
        if pool["status"] == "CLOSED":
            raise ValueError("Create a new pool period before importing jobs.")
        return pool

    def _grab_csv_validate(self, token, pid, rows):
        self._grab_csv_check(token, pid)
        if len(rows) > MAX_ROWS:
            raise ValueError("Import at most 5000 jobs at a time.")
        current = self.grab_items(token, pid)
        seen = {identity(row) for row in current}
        accepted = []
        errors = []
        skipped = 0
        labels = dict(zip(FIELDS, HEADERS))
        for index, raw in enumerate(rows, 2):
            row_number = raw.get("_row", index)
            try:
                for field in FIELDS:
                    if not str(raw.get(field, "")).strip():
                        raise ValueError(labels[field] + " is required.")
                row = normalized(raw)
                key = identity(row)
                if key in seen:
                    skipped += 1
                    continue
                seen.add(key)
                accepted.append(row)
            except ValueError as exc:
                errors.append(f"Row {row_number}: {exc}")
        return {"rows": accepted, "errors": errors, "skipped": skipped}

    def grab_csv_preview(self, token, pid, path):
        self._grab_csv_check(token, pid)
        path = Path(path)
        if path.suffix.lower() != ".csv":
            raise ValueError("Choose a CSV file. In Excel use Save As → CSV UTF-8.")
        with path.open("rb") as source:
            raw = source.read(MAX_BYTES + 1)
        if len(raw) > MAX_BYTES:
            raise ValueError("CSV file must be 10 MB or smaller.")
        try:
            text = raw.decode(
                "utf-16" if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else "utf-8-sig"
            )
        except UnicodeError:
            raise ValueError(
                "Save the spreadsheet as CSV UTF-8, then import it."
            ) from None
        first = text.splitlines()[0] if text.splitlines() else ""
        delimiter = max((",", ";", "\t"), key=first.count)
        reader = csv.reader(
            io.StringIO(text, newline=""), delimiter=delimiter, strict=True
        )
        try:
            header = next(reader, [])
            if [v.strip().casefold() for v in header] != [
                h.casefold() for h in HEADERS
            ]:
                raise ValueError("Use the CSV template columns: " + ", ".join(HEADERS))
            rows = []
            for record, values in enumerate(reader, 2):
                if not any(value.strip() for value in values):
                    continue
                if len(rows) >= MAX_ROWS:
                    raise ValueError("Import at most 5000 jobs at a time.")
                if len(values) != len(FIELDS):
                    raise ValueError(
                        f"Row {record}: expected four columns; use the CSV template."
                    )
                rows.append(
                    dict(
                        zip(
                            FIELDS,
                            [unescape_text(v).replace("\r\n", "\n") for v in values],
                        ),
                        _row=record,
                    )
                )
        except csv.Error as exc:
            raise ValueError(
                f"CSV formatting problem near line {reader.line_num}: {exc}"
            ) from None
        return self._grab_csv_validate(token, pid, rows)

    def grab_import_rows(self, token, pid, rows, actor):
        self._grab_csv_check(token, pid)
        actor = required(actor)
        if len(actor) > 100:
            raise ValueError("MAN number must be 100 characters or fewer.")
        with self.tx():
            preview = self._grab_csv_validate(token, pid, rows)
            if preview["errors"]:
                raise ValueError("\n".join(preview["errors"]))
            for row in preview["rows"]:
                iid = self.db.execute(
                    "INSERT INTO grab_items(pool_id,root,title,objective,director_type,director_name) VALUES(?,?,?,?,?,?)",
                    (pid, secrets.token_hex(16), *(row[field] for field in FIELDS)),
                ).lastrowid
                self._grab_audit(actor, "ITEM_IMPORTED", dict(row, pool=pid, item=iid))
            self._grab_audit(
                actor,
                "CSV_IMPORTED",
                {
                    "pool": pid,
                    "added": len(preview["rows"]),
                    "skipped": preview["skipped"],
                },
            )
        return {"added": len(preview["rows"]), "skipped": preview["skipped"]}

    def _grab_write_csv(self, token, path, rows):
        self._grab_require(token)
        path = Path(path)
        if path.suffix.lower() != ".csv":
            raise ValueError("Save the file with a .csv extension.")
        if path.resolve() == self.path.resolve():
            raise ValueError("Choose a spreadsheet destination, not the database.")
        temp = None
        try:
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8-sig",
                newline="",
                dir=path.parent,
                prefix=".grab-csv-",
                suffix=".tmp",
                delete=False,
            ) as out:
                temp = Path(out.name)
                writer = csv.writer(out, quoting=csv.QUOTE_ALL)
                writer.writerow(HEADERS)
                for row in rows:
                    writer.writerow([spreadsheet_text(row[field]) for field in FIELDS])
                out.flush()
                os.fsync(out.fileno())
            self._grab_require(token)
            os.replace(temp, path)
        finally:
            if temp and temp.exists():
                temp.unlink()

    def grab_csv_template(self, token, path):
        self._grab_write_csv(token, path, [])

    def grab_csv_export(self, token, pid, path):
        self._grab_require(token)
        rows = self.grab_items(token, pid)
        self._grab_write_csv(token, path, rows)
        return len(rows)
