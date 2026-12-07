# Shop Task Manager — Scheduling Rules

## Time and shift definitions

Store instants in UTC and dates as ISO local shop dates. Use the configured IANA shop timezone. Date D means a civil calendar date. A shift instance is identified by shift ID plus its local start date; Night starting on D may end on D+1. At 01:00 the app may select the previous date's Night instance, with its end date displayed clearly.

First-run sample shifts: Day 07:00, Swing 15:00, Night 23:00. Names, count and start times are editable data, never constants in scheduler logic. A plan has at least one shift, unique start times, and covers 24 hours by making each shift end at the next start; the last ends at the first start next day. One shift means a 24-hour shift. Resolve intervals as half-open [start,end); at a boundary the next shift owns the instant. For DST ambiguity select the earlier instant; nonexistent local boundaries advance to the first valid local minute. Construct each boundary once and reuse it as both previous end and next start.

Shift plan changes become effective at the next local midnight, not during a running shift. At that instant truncate the previous plan's running instance and start a transition instance of the new plan's shift whose interval contains midnight. Attribute the transition instance to the preceding start date if its normal start is on the prior day. Subsequent boundaries follow the new plan. Store actual start/end instants and plan identity in assignment events; interval durations must stay positive. A rename uses a new plan entry with the same stable shift ID. All history keeps old names and plan IDs.

## Recurrences

Each revision contains one of the following schedules. Window endpoints are inclusive dates; due instant is exclusive end of the last assigned shift instance starting on the end date. A task becomes overdue at that instant. Release is the start of the first assigned shift instance on the start date. PER_SHIFT uses that particular shift's start/end. Shared tasks use earliest selected start and latest selected end. Non-transferable shared tasks are actionable only during selected shift instances, including on later dates while overdue.

| Category / mode | Occurrence frequency | Scheduled date and period key |
|---|---|---|
| DAILY | Every local date on/after activation | Date D; key D |
| WEEKLY / WEEKDAYS | One for each selected weekday (Mon=1..Sun=7) | Matching date D; key D |
| WEEKLY / WINDOW | One per Monday–Sunday week | Selected start weekday through end weekday; key Monday date |
| MONTHLY / DATES | One per selected distinct day number, 1..31 | Resolved date D; key D |
| MONTHLY / WINDOW | One per month | Start day through end day; key YYYY-MM-01 |
| CARRYOVER | One on explicit creation | No recurrence; key `manual` |

Weekly windows cannot wrap across weeks. Monthly windows cannot wrap across months. Users wanting the whole period choose Mon–Sun or 1–31. Monthly dates above a month's final day clamp to its final day; selections 30 and 31 in February collapse into one scheduled date. Clamp both window endpoints. February/leap years use actual calendar arithmetic. Explain clamping in the editor and preview.

For weekly rules the period anchor is Monday, including WEEKDAYS; for monthly rules it is the first, including DATES; daily anchor is D. The revision applicable at the period anchor governs the whole period. Do not generate part of the initial period before a template's activation: default first activation is tomorrow for daily, next Monday for weekly, and first of next month for monthly. An explicit “include current period” creation option sets activation to the current period anchor and generates earlier dates as overdue if applicable; show the exact preview before saving. No historical automatic catch-up before activation.

Default initial transfer policy is NON_TRANSFERABLE and scope SHARED. “All shifts” is a save-time expansion of current active shift IDs. Newly added shifts do not silently change an existing template. PER_SHIFT yields independent required completions, distinctly labeled even if transfers later bring two occurrences to the same shift.

## Idempotent generation

Occurrence identity is `(template_id, period_key, scope_key)`, with scope key `shared` or `shift:<original-shift-id>`. It deliberately excludes revision ID. For DATES/WEEKDAYS the key is the actual scheduled date, not the period anchor. Each occurrence also stores its period anchor. Carryover has one unique manual occurrence per task identity.

Maintain a processed-through local-date cursor per recurring template. In one bounded transaction per template/date batch:

1. Enumerate candidate period anchors/revisions from activation or cursor through today's date, including a window whose start is in that range.
2. Compute due candidates, scope keys and snapshots deterministically. Materialize only candidates whose scheduled start date is at most today. Within today, rows may be created before release and displayed as upcoming.
3. Insert with a conflict handler limited to the occurrence natural-key constraint. An existing row, including a cancelled row, is left unchanged. Do not broadly ignore validation errors.
4. Append GENERATED events only for successfully inserted rows, including original release/deadline and assignment. GENERATED effective_at equals logical release_at, while recorded_at is the actual generation time. This permits replay of missed obligations before their later transfers; an unreleased row already materialized today remains an Upcoming preview until release. Historical reports reconstruct obligations, including later-discovered missed work, rather than claiming that staff actually saw those rows at the time. Update cursor in the same commit.
5. Reconcile transfers through the captured current instant. Only released open occurrences advance.

Never derive the next recurrence from last completion. Reopening a checklist repeatedly or restarting mid-catch-up cannot duplicate work. After several offline weeks, generate every missed occurrence, even if now overdue. Do not cap backlog silently. Use batches (for example one calendar month) and progress UI. A generation cursor is an optimization; unique constraints provide correctness.

Browsing future dates uses the same pure enumerator but returns unsaved Planned rows. It does not advance cursors or generate real future records. Past queries reconcile only through actual today, never the viewed future date.

## Editing and archiving templates

Saved revisions are immutable. Description, director, policy, scope and schedule edits create a new revision with an effective date. Default changes take effect at the next period boundary of the old category. If the category changes, the new category begins at its first period anchor on/after that cutover; preview any gap. Do not allow backdated edits. Only one future revision is allowed; replacing a pending revision appends a supersession event and retains the old revision. The active revision lookup excludes superseded revisions.

An existing occurrence always keeps its original revision and snapshots. New revisions never rewrite already-generated work, deadlines, sign-offs, or assignments. Urgent one-off changes use occurrence amendments with a typed name and reason. Archive stops new period anchors at/after its effective boundary; it does not cancel open obligations. Offer explicit selected-occurrence cancellation separately. Unarchiving is a new effective activation interval, with no backfill of the archived gap. Generation consults activation/archive events as well as revision dates.

## Ownership, carryover and new recurrences

NON_TRANSFERABLE: retain original selected eligible shifts forever unless explicitly reassigned. PER_SHIFT retains its original one shift. An unfinished occurrence appears during that shift on subsequent days. SHARED is visible on all selected shifts and any one eligible shift can complete it once.

TRANSFERABLE: initial owner is the earliest selected shift instance on release date (or that scope's original shift for PER_SHIFT). After each owner instance ends, if still open, advance to the next chronological active shift, including shifts not initially selected. Thus selected shifts control initial distribution, while transferability authorizes subsequent shop-wide handoff. Explain this next to the setting. A transferred occurrence remains one row with unchanged original goal and deadline. Log each transfer, its effective boundary, previous/next owner instance, and current remaining-work summary reference. No deadline extension occurs automatically.

If the app was closed, compute every elapsed transfer in order from the last assignment through now. Record both historical effective time and present recording time. A unique transfer event key prevents repeats after restart. For one configured shift, the next instance is the same shift next day; record the new date. Transfers stop after COMPLETED/CANCELLED and resume from the current shift on reopen if transferable.

When the next recurrence arrives, create it independently even if older occurrences remain open. Show “Outstanding from Nov 15” and “Scheduled Nov 16” as separate rows. Completing one never completes the other. There is no automatic expiration, rollover merge, or cancellation. Explicit cancellations require a reason and typed name and remain reportable.

Carryover creation requires goal, title, director classification/name, and initial remaining-work description (default copied from goal). Optional deadline is a local date plus time, default 23:59 on the selected date, converted to UTC. Without a deadline it is never overdue. Optional shift assignment defaults to a shop-wide shared pool: all active shifts may work it and new shifts may see it. Pool tasks have no automatic transfers because there is no exclusive owner; making one transferable requires selecting an initial shift. Assigned carryover supports one or more eligible shifts and the same transfer rules as shared recurrence.

Progress requires accomplished text, remaining text, and typed name. Multiple submissions by different Airmen create separate entries. On incomplete progress, state becomes IN_PROGRESS and the latest effective remaining text is prominent. Checking GOAL completed must be explicit; an empty/“None” remaining value alone never completes. A completed update creates progress and completion events atomically; remaining text may then be “None.” Routine recurring tasks can complete without progress text. Completing a carryover goal always uses its progress form.

Reopen requires reason, typed name, and new remaining description; state becomes IN_PROGRESS. Preserve prior completion events; clear only the current completion pointer. For pinned work, resolve any previously retired shift through effective replacement mappings before reopening; record the reassignment and reopen atomically. Cancelling never implies successful completion. Reopen from CANCELLED is allowed and recorded. Undoing an accidental completion is a reopen, not event deletion.

## Shift administration

Create, name, rename, reorder by start time, and retire shifts in Settings. A shift cannot be hard-deleted once referenced. Plan editing previews every affected template and open occurrence. For each retiring shift still referenced by templates or open pinned work, require one active replacement shift that applies consistently across those references. To make task-specific exceptions, reassign or cancel that work before saving retirement. Save the future plan, replacement mappings and planning audit event atomically; do not change current assignments before the cutover. For transfers the new plan determines subsequent owners; if its current owner is retired, transfer at the plan cutover. No open assignment may refer exclusively to a retired shift after cutover.

Template shift substitutions caused by retirement take effect at the shift-plan cutover, including mid-period: apply a mapping only when candidate scheduled_date is on/after its effective_date, regardless of the date generation runs. Re-enumerating an old date must retain its old scope key. Existing unfinished occurrences get assignment amendments at the cutover. Reconciliation processes plan cutovers in chronological order, advances transfers to each cutover, applies every required pinned reassignment and owner transition in one transaction, then resumes later transfers. Each cutover amendment has a unique dedupe key containing plan ID and occurrence ID; retries cannot duplicate it. Record both effective cutover and actual recording time. New tasks, reassignments and reopen commands must account for the saved pending mapping, so they cannot introduce unresolved assignments before midnight. Do not rewrite instruction revisions or original shift snapshots. Mapping A to B when B was already selected deduplicates shared eligibility; for PER_SHIFT preserve both already-created obligations and label their origins, but future scheduled dates create only one B obligation. Apply mappings before constructing future scope keys.

## Overdue, ordering, historical views

Overdue = state OPEN/IN_PROGRESS and now >= effective due instant. Completed late = effective completion instant >= due instant. No deadline means neither overdue nor late. An extension is an explicit amendment; preserve original due and show both dates. On-time reports use original due, so extensions cannot conceal missed original deadlines.

Within each category show Sgt-directed then Airman-directed. Within each group sort overdue first, then due instant ascending (no deadline last), scheduled date/created time ascending, ID as stable tie-breaker. Show urgency with text/icon independently from director badges.

Today's checklist includes released eligible outstanding occurrences regardless of original date, occurrences scheduled for the selected shift/date, and completed/cancelled entries for that day in a collapsible section. Future unreleased entries cannot be signed. Commands always use the actual current shift instance, not the selected browsing filter. A past-day view is read-only and shows state at the end of that shift instance; “Open current task” navigates to its present state for action. Historical ownership uses effective transfer times. Calendar future cells include projected outstanding work labeled “if still open”; do not count that projection as a new occurrence.

Backward clock movement never rewinds generation or transfers. If current time is before the last reconciled instant, show a clock warning and suspend new mutations until the clock catches up or is corrected; retain read access. Forward movement legitimately catches up, so show an unusual clock-jump warning before a jump of more than seven days is accepted. Record the acknowledged jump; do not fabricate work timestamps.

## Required examples

- Daily shared Day/Swing task: one occurrence; one completion satisfies both. Daily PER_SHIFT Day/Swing: two obligations and two sign-offs.
- Day task transfers to Swing and Night: one occurrence, two transfer entries, unchanged goal and deadline.
- Non-transferable Monday task is incomplete Tuesday: Monday occurrence and Tuesday occurrence both appear for its original shift.
- Monthly 31st: February 28 (29 in leap years), April 30; selecting 30 and 31 creates one February occurrence.
- Weekly Mon–Fri window: one occurrence; Saturday is overdue, and next Monday creates another independent window.
- Cabinet goal: Smith on Nov 15, Jones on Nov 16, Brown on Nov 17 produce three preserved progress entries; only Brown's explicit GOAL-completed submission closes it.
