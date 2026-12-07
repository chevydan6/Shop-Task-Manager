# Shop Task Manager — Implementation Plan for Sol 6.1

> For the next implementation mission: use the executing-plans workflow to implement these milestones in order. This mission produces specifications only; no product implementation is authorized by this document alone.

**Goal:** Deliver a reliable offline shop checklist and carryover application for Windows and Linux.

**Architecture:** Qt Widgets calls small Python services backed by one SQLite database. Immutable template revisions create unique scheduled occurrences; transactions append history alongside current-state updates.

**Stack:** Python 3.12+, PySide6/Qt6, standard-library sqlite3/unittest, tzdata; PyInstaller for packaging only.

**Read first:** [Architecture](ARCHITECTURE.md), [Schema](DATABASE_SCHEMA.md), [Scheduling rules](SCHEDULING_RULES.md), [UI design](UI_DESIGN.md). These specifications travel with the implementation.

## Global constraints

- No application accounts, passwords, PINs, server, cloud service or network dependency.
- Windows and Linux are equally required; initial test targets are Windows 11 x64 and Ubuntu 24.04 LTS x86_64.
- Shift names/count/times are configurable data; retired shifts and historical names remain recoverable.
- Goal progress never completes a task without explicit completion intent.
- Preserve all historical occurrences and events. No silent deletion, rescheduling, merging or replacement of old work.
- One shared completion and separate-per-shift completion are distinct modes.
- Use database transactions, foreign keys, immutable audit entries, and natural-key uniqueness.
- No speculative features. Keep SQL and services explicit; test behavior, not copies of implementation internals.

## Implementation contracts

Types below are Python domain types/dataclasses to define in `domain.py`; signatures describe interfaces, not application code. `Instant` is a timezone-aware UTC datetime, `LocalDate` a date, `Id` an integer. `Clock.now()` returns Instant and is injectable. `CommandContext` contains UUID command_id, actor_name, now and expected_row_version when updating; actual shift is resolved by service, never trusted from UI input. `Result` contains saved IDs/new row version or a typed validation/conflict/storage error.

| Service entry point | Contract |
|---|---|
| `save_template(draft: TemplateDraft, context: CommandContext) -> Result` | Validate schedule/shift selection; create identity/revision/activation or future revision; preserve old records |
| `create_goal(draft: GoalDraft, context: CommandContext) -> Result` | One manual occurrence with full initial event |
| `enumerate_candidates(template: TemplateHistory, start: LocalDate, end: LocalDate, plans: ShiftHistory) -> list[Candidate]` | Pure deterministic recurrence computation; Candidate contains natural key, revision, scheduled date, release/due, original shifts and scope |
| `reconcile(now: Instant) -> ReconcileResult` | Generate missing occurrences and advance transfers in bounded atomic batches; return counts/errors |
| `resolve_shift(now: Instant, plans: ShiftHistory) -> ShiftInstance` | Actual shift ID, plan ID, start date, start/end UTC, name |
| `complete(occurrence_id: Id, context: CommandContext) -> Result` | Routine recurring sign-off; reject carryover shortcut |
| `submit_progress(occurrence_id: Id, update: ProgressDraft, context: CommandContext) -> Result` | Accomplished/remaining plus explicit goal_completed boolean; atomic events and state |
| `reopen`, `cancel`, `amend`, `reassign` | Each accepts occurrence_id, operation-specific draft, CommandContext; requires reason and expected version |
| `correct(event_id: Id, draft: CorrectionDraft, context: CommandContext) -> Result` | Append correction chain; only permitted narrative/name fields |
| `save_shift_plan(draft: ShiftPlanDraft, context: CommandContext) -> Result` | Include replacement resolutions; effective next midnight; preserve history |
| `get_checklist(date: LocalDate, shift_id: Id, now: Instant) -> Checklist` | Current actionable rows or explicitly read-only historical/planned rows |
| `get_timeline(filters: HistoryFilter, cursor: PageCursor?) -> EventPage` | Stable 100-row pages, composed filters |
| `build_report(kind: ReportKind, filters: ReportFilter, cutoff: Instant) -> ReportTable` | UI and export share rows/formulas; no separate CSV business rules |
| `backup(destination: Path) -> BackupResult`, `restore(source: Path) -> RestoreResult` | Validated offline artifacts and safe replacement |

Drafts contain exactly the editable fields in UI_DESIGN; persistence fields and timestamps are service-derived. History DTOs carry snapshots and IDs. Repository functions may be chosen during implementation; keep transaction ownership at the service boundary.

## Review focus

Five risk areas requiring explicit tests: template revision cutovers; recurrence/command retries after interruption; shift retirement and overnight/DST boundaries; correction/reopen report counts; backup replacement across platforms. Each is assigned below. Use a frozen clock and temporary database directories. Avoid real waiting in tests.

## Milestone 1 — Durable records and task commands

Files: `src/shop_tasks/domain.py`, `clock.py`, `paths.py`, `db/connection.py`, `db/repository.py`, `db/migrations/001_initial.sql`, `services/tasks.py`; tests `tests/test_database.py`, `tests/test_task_commands.py`.

- [ ] Define schema and domain types against DATABASE_SCHEMA; create temporary-database tests for FK rejection, duplicate occurrence keys, enum/text checks and immutable events/revisions.
- [ ] Run `python -m unittest discover -s tests -v`; verify the new tests initially fail for the intended absent behavior.
- [ ] Implement migrations, connection configuration and task commands, including idempotent command UUIDs and optimistic version checks.
- [ ] Test cabinet goal with Smith/Jones/Brown: three independent updates; first two leave IN_PROGRESS; third explicit completion closes; all three remain queryable after reopen/restart.
- [ ] Test empty names, duplicate submission UUID, stale dialog, cancellation/reopen, and correction of an older progress entry without replacing current remaining work, including after a reopen supplies a new remaining description.
- [ ] Inject an exception between event insert and projection update; reopening DB must show neither half of the failed command. Run tests and commit only when passing.

Acceptance: accountable changes persist atomically; no UI or scheduler is needed to exercise them.

## Milestone 2 — Shift configuration and deterministic recurrence

Files: `services/scheduling.py`, `services/shifts.py`; tests `tests/test_scheduling.py`, `tests/test_shifts.py`.

- [ ] Write table-driven cases for daily, selected weekdays, weekly/monthly windows, leap February, 30/31 date clamping/deduplication, and separate/shared shift scope.
- [ ] Write frozen-clock cases for repeated checklist reconciliation, reopening after 40 offline days, interrupted date-batch retry, and unchanged old occurrences after future revision edits.
- [ ] Implement the pure enumerator and shift resolver, then reconciliation with database natural keys and event dedupe keys.
- [ ] Test shared Day/Swing yields one row; PER_SHIFT yields two. Unfinished Monday and newly scheduled Tuesday remain separate. Completing one leaves the other open.
- [ ] Test transferable Day→Swing→Night stays one occurrence with two transfer events; non-transferable stays pinned. Reopening a completed transferable task starts ownership at the actual current instance.
- [ ] Test Night 23:00–07:00 start-date labels, exact boundary ownership, DST spring/fall, single-shift operation and next-midnight plan changes.
- [ ] Test create/rename/retire custom shifts; require replacement of pinned work, preserve old names, deduplicate future per-shift mappings and reject unresolved retirement. Save a retirement before midnight and confirm current work stays assigned until cutover; retry cutover after interruption and confirm exactly one reassignment. Regenerate a pre-cutover date after retirement and confirm its original natural key remains unchanged.
- [ ] Test archived gaps, pending revision supersession, category-change cutover, backward clock suspension and future previews making no writes.
- [ ] Run `python -m unittest discover -s tests -v`, resolve failures and commit.

Acceptance: all scheduling examples in SCHEDULING_RULES are proven with exact occurrence/event counts and timestamps, including restart paths.

## Milestone 3 — Usable task entry and daily workflow

Files: `app.py`, `ui/main_window.py`, `ui/today.py`, `ui/task_editor.py`, `ui/progress.py`, `ui/settings.py`; tests `tests/test_ui_workflows.py` using Qt's supplied QtTest where practical.

- [ ] Connect a serialized database worker, startup checks, instance lock and UI refresh signals.
- [ ] Implement editable shift setup, task editor with next-six previews, and current checklist with director/urgency labels and original occurrence dates.
- [ ] Implement compact routine sign-off and explicit carryover progress/GOAL completion, row-version conflicts and retry-safe command UUIDs.
- [ ] Verify a user can select task, type name, submit and see committed sign-off; failed commits preserve their input and show no false completion.
- [ ] Verify progress form starts unchecked each time and displays the next shift's current remaining work prominently.
- [ ] Verify selected historical/future date cannot backdate a sign-off; wrong-shift and unreleased tasks cannot complete.
- [ ] Verify custom shift names work everywhere, no names/ranks are hardcoded, and shift retirement preview resolves all affected work.
- [ ] Run automated tests and manually exercise keyboard-only flows at 1024×768 and scaled display settings; commit.

Acceptance: a shop user can create a template and goal, submit work, transfer between shifts and review preserved updates without developer assistance.

## Milestone 4 — Calendar, history and reports

Files: `services/history.py`, `services/reports.py`, `ui/calendar.py`, `ui/history.py`, `ui/reports.py`; tests `tests/test_history.py`, `tests/test_reports.py`.

- [ ] Implement event replay for cutoff state and historical assignments; verify projections agree with replay. Catch up after a month offline and confirm GENERATED logical release precedes its transfers and reconstructs the past month correctly.
- [ ] Implement past/current/planned calendar, timeline search and all filters, plus report tables and CSV export from the same row data.
- [ ] Use a fixture of 10 released monthly occurrences: 6 completed (4 on time), 2 open, 2 cancelled. Assert denominator 8, completion 75%, on-time count 4. Reopen one completed occurrence before cutoff: completed 5, open 3, rate 62.5%.
- [ ] Assert a shared task transferred twice counts once and credits the completing shift; correction of a signer creates no new completion. A late post-month completion appears only when cutoff includes it.
- [ ] Assert name search finds original and corrected names, original-assignment and activity-shift filters differ appropriately, and archived templates remain searchable.
- [ ] Assert CSV preserves commas/newlines/Unicode, neutralizes formula-like input, exports headers for empty results, and matches visible report counts.
- [ ] Run automated tests and inspect exported CSV in a spreadsheet; commit.

Acceptance: every requested report and search filter works with documented date/cutoff semantics; future browsing creates no records.

## Milestone 5 — Recovery, backup and platform delivery

Files: `services/backup.py`, packaging configuration, operator instructions; tests `tests/test_backup.py`, `tests/test_recovery.py`.

- [ ] Implement backup schedule/retention, manual backup and validated restore with pre-restore preservation.
- [ ] In a subprocess, terminate after uncommitted writes and separately after a committed sign-off; restart must discard only uncommitted work and preserve the committed occurrence and event.
- [ ] Test disk-full/write-denied simulation, database lock, corrupt/truncated backup, unsupported newer schema, migration failure, interruption before/after atomic replacement and unavailable restored backup path.
- [ ] Verify daily retention preserves 30 successful automatic backups and never deletes manual/pre-restore files. A failed backup does not report success or remove older good files.
- [ ] Package independently on Windows and Linux, including Qt platform plugins/timezone data. Test on clean offline machines without Python installed.
- [ ] Create a database and backup on Windows, restore on Linux and compare occurrence/history/report counts; repeat the opposite direction.
- [ ] Test Unicode paths, unwritable install folder with writable data folder, second-instance rejection, scaling, X11/Wayland, and upgrades leaving data untouched.
- [ ] Run the full suite on both platforms and record actual versions/build instructions. Provide a short operator guide for shifts, sign-off, progress, backup and restore; commit.

Acceptance: both packaged builds work offline; committed sign-offs survive process termination; validated backups restore portably; no implementation-blocking questions remain.

## Final acceptance and handoff

Sol 6.1 should report tests actually run and distinguish any untested platform from verified support. Do not claim Windows support from a Linux-only build. Deliver source, pinned dependencies, migration files, separate platform packages, test results and operator instructions. No cloud installation or credentials should be necessary. Run the cabinet example end to end in the packaged UI and confirm all three updates, one explicit completion and unchanged earlier history.

The design has no blocking unresolved questions. Before deployment, the shop configures its actual timezone, shift names/times and backup destination. These are runtime settings, not reasons to postpone implementation. Any broader OS/version support can be added after verifying the initial Windows/Linux targets.
