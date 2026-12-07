# Shop Task Manager — Database Schema

## Conventions and connection policy

SQLite database file: `shop_tasks.sqlite3`. Set SQLite `application_id` to decimal 1398033741 and `user_version` to the applied migration number. Use transactions, parameterized SQL, `foreign_keys=ON`, DELETE journaling, `synchronous=EXTRA`, and `busy_timeout=5000` on every connection. All application writes go through services.

Below, PK means primary key, FK means foreign key, `?` means nullable. All other fields are NOT NULL. IDs are INTEGER PRIMARY KEY unless specified. Booleans are INTEGER constrained to 0/1. Dates are canonical `YYYY-MM-DD` TEXT; timestamps are UTC TEXT of fixed format `YYYY-MM-DDTHH:MM:SS.ffffffZ` for sortable comparisons. Validate real dates in domain code. Enums are TEXT with CHECK constraints. JSON fields are TEXT validated by application code and SQLite `json_valid`; require a SQLite build providing JSON functions during startup validation. JSON is for small schedule specifications and audit payloads, not occurrence joins.

Use RESTRICT foreign-key deletion everywhere. No cascade deletion of operational records. Database triggers reject UPDATE/DELETE on events and saved revision/plan entries. Administrative migrations are the only mechanism permitted to change schema, never a user-facing history deletion feature. Mutable projection rows are always updated with their associated audit event in one transaction.

## Tables

### `app_settings` (singleton)

`id` PK CHECK=1; `shop_timezone` TEXT; `backup_directory` TEXT?; `last_reconciled_at` timestamp?; `created_at` timestamp. Timezone becomes immutable after first task record. Paths are host-local settings: restoring on a different host resets an inaccessible backup path to the local default and records the change. Do not store user credentials.

### `shifts`

`id` PK; `created_at` timestamp. Stable identity only. Names and retirement state come from effective shift-plan membership, not mutable labels here. IDs are never reused.

### `shift_plans`

`id` PK; `effective_date` date UNIQUE; `created_at` timestamp; `created_by` TEXT; `reason` TEXT. Saved plans are immutable. V1 allows only one saved pending plan; it must take effect before another is saved. The first plan applies immediately during setup before any tasks exist; later plans apply next midnight. This avoids replacement of timetable versions that already have pending reassignment actions.

### `shift_plan_entries`

`plan_id` FK shift_plans; `shift_id` FK shifts; `name` TEXT; `start_minute` INTEGER CHECK 0..1439. Composite PK `(plan_id,shift_id)`; UNIQUE `(plan_id,start_minute)`. Case-folded trimmed names unique within plan via a stored `name_key` TEXT and UNIQUE `(plan_id,name_key)`. At least one entry per plan, checked by service before commit. End times derive from the next start. Absence from a later plan retires a shift. New shifts have new IDs; renames retain IDs. History references plan entries so old names remain available.

### `tasks`

`id` PK; `kind` TEXT enum RECURRING/CARRYOVER; `created_at` timestamp; `created_by` TEXT; `row_version` INTEGER default 1 positive. Identity of a master task or one manual goal. Do not store mutable instruction text here.

### `task_revisions`

`id` PK; `task_id` FK tasks; `revision_number` positive INTEGER; `effective_date` date; `category` enum DAILY/WEEKLY/MONTHLY; `title` TEXT; `objective` TEXT; `director_type` enum SGT/AIRMAN; `director_name` TEXT; `transfer_policy` enum NON_TRANSFERABLE/TRANSFERABLE; `completion_scope` enum SHARED/PER_SHIFT; `schedule_json` TEXT; `created_at` timestamp; `created_by` TEXT; `reason` TEXT. UNIQUE `(task_id,revision_number)` and UNIQUE `(task_id,id)` for composite occurrence FK. Recurring tasks only, checked in service. Required text is nonblank after trimming. Each revision is immutable.

Schedule payloads, with no arbitrary recurrence strings:

| Category | Payload fields |
|---|---|
| DAILY | `mode: EVERY_DAY` |
| WEEKLY | `mode: WEEKDAYS`, `weekdays: [1..7]` unique nonempty; or `mode: WINDOW`, `start_weekday`, `end_weekday` with start <= end |
| MONTHLY | `mode: DATES`, `days: [1..31]` unique nonempty; or `mode: WINDOW`, `start_day`, `end_day` with start <= end |

### `revision_shifts`

`revision_id` FK task_revisions; `shift_id` FK shifts; PK `(revision_id,shift_id)`. Nonempty selection required. Saved selection rows are immutable, with retirement mappings applied during generation as specified below.

### `revision_supersessions`

`old_revision_id` PK/FK task_revisions; `new_revision_id` UNIQUE FK task_revisions; `event_id` UNIQUE FK events. Only pending revisions of the same task can be replaced. Immutable rows. Active revision lookup ignores old_revision_id values present here. Effective date uniqueness is checked among non-superseded revisions in the transaction. A revision already used by an occurrence cannot be superseded.

### `task_active_intervals`

`id` PK; `task_id` FK tasks; `start_date` date; `end_date_exclusive` date?; `opened_event_id` FK events; `closed_event_id` FK events?. UNIQUE `(task_id,start_date)`; CHECK end > start when present. Service rejects overlapping intervals, including pending ones. Start immutable; end set once on archival, with event. Period anchors, not completion dates, determine inclusion. Carryover tasks do not use this table.

### `shift_replacements`

`id` PK; `effective_date` date; `old_shift_id` FK shifts; `new_shift_id` FK shifts; `event_id` FK events. UNIQUE `(effective_date,old_shift_id)`; CHECK old != new. Required for retiring shifts still referenced by future template selections. Map chains chronologically and reject cycles at a given cutover. Apply to recurring candidates only when scheduled_date >= effective_date, never based on generation time. At cutover, reconciliation applies the same global replacement to unfinished pinned occurrences and records assignment amendments. Mappings are immutable and saved alongside the future plan; they do not immediately change current assignments. Names and original selected IDs remain in revision history.

### `generation_state`

`task_id` PK/FK tasks; `processed_through_date` date? . Cursor changes only in the same transaction as successful materialization. It is not the last completion date. Newly introduced schedules do not move the cursor backwards because revisions are never backdated except the initial activation before the first reconciliation.

### `occurrences`

| Fields | Meaning |
|---|---|
| `id` PK, `task_id` FK tasks, `revision_id` FK task_revisions? | Recurring links to its immutable revision; carryover has null revision |
| `period_key`, `scope_key` TEXT | Natural identity; UNIQUE `(task_id,period_key,scope_key)` |
| `period_anchor` date?, `scheduled_date` date | Recurrence anchor and original starting date; manual uses created local date |
| `category` enum DAILY/WEEKLY/MONTHLY/CARRYOVER | Snapshot |
| `title`, `objective`, `director_name` TEXT, `director_type` enum SGT/AIRMAN | Current operational values; original values preserved in CREATED/GENERATED event |
| `transfer_policy` enum NON_TRANSFERABLE/TRANSFERABLE | Current operational policy |
| `assignment_mode` enum POOL/PINNED/OWNER | Pool only for unassigned carryover; owner for transferable tasks |
| `original_shift_id` FK shifts? | PER_SHIFT obligation origin; null for shared |
| `release_at` timestamp, `original_due_at` timestamp?, `effective_due_at` timestamp? | Immutable release/original deadline; editable effective deadline through amendment |
| `state` enum OPEN/IN_PROGRESS/COMPLETED/CANCELLED | Current state |
| `current_owner_shift_id` FK shifts?, `owner_plan_id` FK shift_plans?, `owner_start_date` date?, `owner_start_at`, `owner_end_at` timestamps? | All required in OWNER mode; all null otherwise |
| `latest_progress_event_id` FK events?, `current_summary_event_id` FK events?, `current_completion_event_id` FK events? | Latest progress entry, source of current work summaries, and effective completion; summary source may be creation, PROGRESS, REOPENED or an amendment; completion pointer exists iff state COMPLETED |
| `accomplished_summary`, `remaining_work` TEXT | Latest effective update; initial accomplished empty, remaining objective |
| `created_at` timestamp, `updated_at` timestamp, `row_version` positive INTEGER | Concurrency and display |

CHECK original/effective deadlines >= release when present. Recurring requires revision, period_anchor and original_due; carryover requires null revision/period_anchor. Service verifies category matches task kind. Composite FK `(task_id,revision_id)` references task_revisions `(task_id,id)` to prevent cross-task revision links. Owner plan/shift pair references shift_plan_entries. Event pointer ownership is checked by service; triggers reject pointer changes referencing a different occurrence.

### `occurrence_shifts`

`occurrence_id` FK occurrences; `shift_id` FK shifts; PK `(occurrence_id,shift_id)`. Current eligible set for PINNED mode only; nonempty. OWNER has its single owner in occurrences; POOL has no rows. Initial assignment and every amendment are preserved in events. These projection rows may change only alongside an assignment event.

### `events`

`id` INTEGER PRIMARY KEY AUTOINCREMENT; `command_id` TEXT; `command_sequence` nonnegative INTEGER; `event_type` TEXT enum below; `task_id` FK tasks?; `occurrence_id` FK occurrences?; `recorded_at` timestamp; `effective_at` timestamp; `actor_kind` enum HUMAN/SYSTEM; `actor_name` TEXT?; `actor_name_key` TEXT?; `shift_id` FK shifts?; `shift_plan_id` FK shift_plans?; `shift_start_date` date?; `corrects_event_id` FK events?; `reason` TEXT?; `payload_json` TEXT; `dedupe_key` TEXT? UNIQUE. UNIQUE `(command_id,command_sequence)`.

Event types: TASK_CREATED, REVISION_CREATED, REVISION_SUPERSEDED, TASK_ACTIVATED, TASK_ARCHIVED, GENERATED, GOAL_CREATED, PROGRESS, COMPLETED, TRANSFERRED, ASSIGNMENT_CHANGED, OCCURRENCE_AMENDED, REOPENED, CANCELLED, CORRECTED, SHIFT_PLAN_CREATED, SHIFT_REPLACED, SETTINGS_CHANGED, CLOCK_ACKNOWLEDGED, RESTORED.

Human events require nonblank actor name; system events use null name and display “System.” Normalize name keys with Unicode casefold and whitespace collapse, retain original spelling for display. No identity/rank inference. Shift-linked events use a composite plan/shift FK and require start date. Administrative events may have no shift; sign-offs and progress always have actual shift context. Effective time equals recorded time for human actions; GENERATED uses release_at, and automatically replayed transfers/retirement assignments use their elapsed boundary. recorded_at always records the actual write time. IDs break timestamp ties.

Payload contract: `schema_version: 1`, event-specific `before`/`after` changed fields; creation/generation includes a complete initial occurrence snapshot and assignment; progress includes accomplished/remaining/goal_completed; completion includes effective completion timestamp; transfer includes previous/next complete owner instance and boundary; amendments include changed fields and mandatory reason. Reopen/cancel include old/new state. Shift plans include complete entry lists. No event may lack the information needed to understand its change without joining mutable text.

### `commands`

`id` TEXT PK (UUID); `command_type` TEXT; `committed_at` timestamp; `result_json` TEXT. A submitted form generates one command UUID, retained during retry. Create command result and its events/state atomically. Repeated UUID returns the previous result. This prevents duplicate progress on retry, not just duplicate completions. `events.command_id` FK commands is DEFERRABLE INITIALLY DEFERRED so result can be written at transaction end. System reconciliation uses command IDs too; each transfer additionally uses dedupe key `transfer:<occurrence-id>:<boundary-UTC>`. Retirement reassignment uses `retire:<plan-id>:<occurrence-id>`; a boundary that changes owner uses one transfer event rather than an additional duplicate transfer.

## Historical corrections and state

Events cannot be overwritten, including spelling corrections. CORRECTED references one previous effective human event, with reason and full replacement narrative/name fields. The target must belong to the same occurrence and must not already have a direct correction; subsequent corrections target the most recent correction. Show the complete chain. Correcting a progress narrative updates the current remaining-work projection only if current_summary_event_id identifies that logical progress entry (following its correction chain). Reopen and summary amendments change current_summary_event_id, so a correction to pre-reopen progress cannot overwrite the new remaining work. Correcting an older entry cannot displace later work.

Corrections cannot change timestamps, shift identity, event type, or goal-completed state. Wrong assignment is a new assignment amendment; wrong completion is a reopen followed by a new sign-off; deadline/director changes are amendments. A completion name correction replaces the effective displayed signer without changing completion instant or counting another completion. Search original and corrected names; label which matched.

Historical as-of views replay occurrence events by `(effective_at,id)` up to the selected endpoint. Corrections/amendments take effect when recorded, so they do not rewrite an earlier as-of view. Original scheduled snapshots are immutable. Reports explicitly state their as-of instant. Current projections can be rebuilt from events; include a development verification query/test comparing rebuilt projections with stored state. This is a recovery/test facility, not an extra product screen.

## Constraints, transactions and indexes

Required indexes beyond PK/UNIQUE indexes:

- task_revisions `(task_id,effective_date)`; task_active_intervals `(task_id,start_date,end_date_exclusive)`.
- occurrences `(state,effective_due_at)`, `(scheduled_date,category)`, `(task_id,scheduled_date)`, `(current_owner_shift_id,state)`, `(director_type,director_name)`.
- occurrence_shifts `(shift_id,occurrence_id)`; revision_shifts `(shift_id,revision_id)`.
- events `(occurrence_id,effective_at,id)`, `(task_id,recorded_at,id)`, `(recorded_at,event_type)`, `(actor_name_key,recorded_at)`, `(shift_id,shift_start_date)`, `(corrects_event_id)`.
- shift_replacements `(old_shift_id,effective_date)`.

Use contains searches with escaped LIKE for title/director/name where appropriate; these may scan the modest local dataset. Do not add a search server. Paginate history by timestamp/ID, 100 events per page.

A service mutation begins an IMMEDIATE transaction, reconciles prerequisites, checks row_version and legal state/eligibility, inserts command/events, updates projections with `WHERE row_version = expected`, increments version, and commits. Zero updated rows causes rollback and a reload prompt preserving form text. Completion/progress, transfer+owner update, generation+cursor, revision+activation, and shift retirement+reassignments are atomic units. Do not perform filesystem backups inside a database transaction.

Nonblank text checks: titles 1–200 characters; names 1–100; objectives, accomplishments, remaining text and reasons up to 10,000 characters. Reasons are nonblank for correction, cancellation, reopen, amendments and retirement. Allow Unicode and multiline narrative text. Domain validation supplies readable errors; SQL constraints protect persisted invariants. Migration tests exercise constraints directly as well as service validation.
