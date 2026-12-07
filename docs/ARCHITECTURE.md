# Shop Task Manager — Architecture

Design specification, 17 November 2026. Implementation handoff to Sol 6.1. No application code is part of this mission.

## Scope and decisions

One offline desktop application on one shared shop computer, usable on Windows and Linux. It generates recurring checklists, records typed sign-offs, and carries goals and unfinished work across shifts. No accounts, authentication, network service, cloud storage, telemetry, synchronization, or background operating-system service.

Use Python 3.12 or newer, PySide6/Qt6 Widgets, and the standard-library SQLite driver. Pin tested Python and PySide6 versions when implementing; package and test separately on Windows and Linux. Use ordinary Python classes, dataclasses, parameterized SQL, and numbered SQL migrations. No ORM or web frontend. Runtime dependencies are PySide6 and packaged timezone data (`tzdata`) for consistent IANA timezone support on Windows and Linux. Tests use standard-library unittest; deployment tooling is build-only.

Considered: a local browser application adds server/process lifecycle work; a spreadsheet lacks reliable occurrence identity and transactional history. A Qt desktop application with SQLite best fits the requested stack and one-computer workflow. These are architect-selected defaults, not additional user requirements.

## Core concepts

| Concept | Responsibility |
|---|---|
| Task template | Stable identity of a recurring instruction; may be archived |
| Template revision | Immutable instructions, director, schedule, shift choices, and transfer policy effective from a date |
| Occurrence | One independently accountable obligation; preserves the revision that generated it |
| Carryover goal | One manually created occurrence with category CARRYOVER and no recurring template |
| Event | Append-only activity with actor, actual timestamp, shift, and change details |
| Shift | Stable identity with configurable name; retired rather than deleted |
| Shift plan | Effective-dated, immutable daily timetable, preserving historical names/times |

Daily, weekly, monthly, and carryover are categories, not states. States are OPEN, IN_PROGRESS, COMPLETED, CANCELLED. Overdue is calculated from deadline and state. Sgt-directed sorts before Airman-directed; urgency is shown separately. Do not infer the performer's rank from either classification.

Multiple selected shifts have an explicit completion scope: SHARED (one occurrence per recurrence, default), or PER_SHIFT (one occurrence per selected shift per recurrence). Carryover goals are always shared. Transfer changes ownership of one occurrence; it never creates another occurrence. A new recurrence never closes an older unfinished one.

## Modules and intended files

| Files under `src/shop_tasks/` | Responsibilities |
|---|---|
| `app.py`, `paths.py` | Startup, single-instance lock, data location, wiring |
| `domain.py`, `clock.py` | Value objects, validation, injectable clock, timezone conversions |
| `db/connection.py`, `db/migrations/001_initial.sql`, `db/repository.py` | Connection policy, schema upgrades, explicit SQL queries and transactions |
| `services/tasks.py` | Template revisions and occurrence commands, sign-offs, corrections, reopen/cancel |
| `services/scheduling.py` | Pure recurrence enumeration, previews, idempotent materialization |
| `services/shifts.py` | Shift plans, shift resolution, ownership advancement and retirement validation |
| `services/history.py`, `services/reports.py` | Timeline/filter queries, historical state, report formulas, CSV |
| `services/backup.py` | Verified backups, restore and recovery |
| `ui/main_window.py`, `ui/today.py`, `ui/task_editor.py` | Navigation, checklist, task management |
| `ui/progress.py`, `ui/calendar.py`, `ui/history.py`, `ui/reports.py`, `ui/settings.py` | Remaining screens and dialogs |

UI calls services; services own transaction boundaries and call repositories. UI never writes SQL or computes recurrence. Scheduling and shift calculations accept explicit inputs and a clock, without Qt dependencies. Avoid a generic event bus, dependency-injection framework, plugin system, or full event-sourced database. Store current state for ordinary reads and append history in the same transaction.

```mermaid
flowchart LR
  UI[Qt screens] --> CMD[Application services]
  CMD --> RULES[Schedule and shift rules]
  CMD --> DB[(SQLite current state and history)]
  DB --> READ[History and report queries]
  READ --> UI
  DB --> BACKUP[Verified local backups]
```

## Execution and data flow

1. Acquire a Qt local lock for the chosen data directory. A second instance explains that the application is already running and exits.
2. Open SQLite, apply connection settings, perform recovery/checks, and migrate after a verified backup when necessary.
3. Capture one UTC instant. Reconcile all missing scheduled dates through the current shop date, then advance open transferable assignments through elapsed shift boundaries.
4. Present today's date and actual current shift. Repeat reconciliation on app activation, at boundaries, before commands, and on a one-minute timer. The process need not remain running overnight.
5. A completion validates occurrence version, active state, current shift eligibility, and nonblank typed name. In one transaction update state, append sign-off event, and commit. Only then show success.
6. A progress command appends a progress event and updates the current progress summary. Completion requires a separate explicit GOAL-completed choice, unchecked by default.

Use one dedicated serialized database worker with a connection created in that worker. Qt signals return results to the GUI thread. Long catch-up, exports and backups show progress; cancellation occurs between committed batches. Do not pass SQLite connections across threads. Commands are serialized and use optimistic row versions so a stale open dialog cannot overwrite newer state.

## Durability and recovery

Use a local filesystem, SQLite foreign keys enabled on every connection, `journal_mode=DELETE`, `synchronous=EXTRA`, and a 5-second busy timeout. Rollback journaling is deliberately sufficient for a single writer. Verify pragmas after setting them. Explicit write transactions contain state changes, their events, and any generation cursor advancement together. SQLite documents EXTRA's additional directory synchronization for DELETE journaling; storage hardware must still honor writes. [SQLite pragma reference](https://www.sqlite.org/pragma.html#pragma_synchronous).

After an unexpected shutdown, let SQLite recover its journal; never delete a journal by hand. Run `quick_check` and `foreign_key_check` at startup. On failure, stop writes and offer backup restore; preserve the damaged files. Full `integrity_check` is required for backups/restores. Disk-full, failed commit, and lock errors leave the form intact and show failure, never a success checkmark. Application logs contain technical errors and IDs, not progress narratives or typed names.

Make a backup after the first successful mutation of each shop date, on demand, and before migrations/restores. Retry failures visibly without discarding successfully committed task data. Use Python's SQLite backup API to write a temporary destination; validate, close, flush, then rename to a timestamped `.sqlite3` file. Never copy a live database file directly. The online backup API creates a consistent snapshot. [SQLite backup API](https://www.sqlite.org/backup.html).

Keep the latest 30 successful automatic daily backups. Never automatically prune manual or pre-restore/pre-migration backups. A backup failure leaves existing backups intact and displays a persistent notice. Settings exposes the backup folder and last successful backup. Default backups are on the local disk; provide manual destination selection for removable storage because a same-disk backup cannot survive disk failure.

Restore: select file; validate application ID, schema version, integrity and foreign keys; display backup date and replacement warning; require confirmation; make and verify a pre-restore backup; stop worker and close all connections; stage the validated copy beside the live database; atomically replace the live file; reopen, migrate supported older schemas if necessary, check, append RESTORED event, reconcile, and refresh. Reject newer unsupported schemas. Never delete the old database before replacement. Restart safely recognizes/discards uncommitted staging files. A failed pre-restore backup aborts restoration; restoring a known damaged database instead preserves its original files separately. Explain that activity after the selected backup is no longer in the active database but remains in the preserved copy; do not merge databases.

## Windows and Linux delivery

Use Qt standard writable application-data paths and `pathlib`; no hardcoded drive letters or Unix paths. The shared shop OS account owns the data folder. A supported launch option may choose another writable local data folder; network and cloud-synced folders are outside scope. Executables, data, backups, and logs occupy separate locations. Upgrades must not overwrite data.

Produce a Windows package and a Linux package independently using PyInstaller as build-only tooling. Include Qt platform plugins, timezone data, and license notices; validate offline startup on clean target systems without Python installed. Use native dialogs, scalable fonts, keyboard access, and no shell-dependent runtime commands. The Qt deployment documentation covers deployment alternatives; this design chooses one packaging path. [Qt for Python deployment](https://doc.qt.io/qtforpython-6/deployment/index.html).

Target Windows 11 x64 and Ubuntu 24.04 LTS x86_64 initially; test Linux X11 and Wayland sessions. These are the initial validation matrix, not permission to use platform-specific application logic. The database and backup format must be portable between platforms. Only one active database is used at a time; portability does not mean synchronization.

## Assumptions and limits

No holidays or exceptions calendar in v1: daily means every day. Weekly periods begin Monday. A shop timezone is chosen during first-run setup and fixed once task records exist. The shop day begins at local midnight; a night shift starting before midnight belongs to its start date even if it ends the following day. Historical sign-offs use actual action time, never a manually selected past date. The machine clock is the operational time source. Typed names are operational sign-offs, not authenticated signatures; this is an application audit trail, not tamper-proof evidence against someone editing the database externally.

The other four documents are normative: [database](DATABASE_SCHEMA.md), [scheduling](SCHEDULING_RULES.md), [UI](UI_DESIGN.md), [implementation](IMPLEMENTATION_PLAN.md). Scheduling rules govern temporal behavior; schema governs storage; UI governs presentation. Resolve discrepancies before coding.
