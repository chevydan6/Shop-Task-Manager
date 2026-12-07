# Shared Grab Bag assignment limits

User-approved behavior: multiple active pools mix their jobs into one daily draw.
Daily limits per shift apply across every pool combined. Jobs and shift slots are
randomized, but each pool's remaining work and deadline determine its daily pace.
If a deadline is missed, the pool remains active until its work is finished and
shows a warning. Repeating pools must finish before resetting. No history is erased.

Approach: replace the single-active constraint with independent pool lifecycles
and a single shop-wide quota setting. Per-pool limits would multiply daily work
and are explicitly rejected by the user. Uniform random pool selection would
ignore deadlines, so use paced requests with earlier deadlines first on contention.

Implementation decisions: daily target = ceiling(available jobs * today's eligible
slots / eligible slots remaining through the original working deadline). Overdue
pools request all remaining available jobs. Randomize ties, jobs, and eligible shift
slots. Never exceed global limits; issue at most one atomic daily batch. This is
pacing, not a guarantee of human completion. Blocked duplicate roots remain waiting.
Days marked off remain excluded. Original deadline remains visible; overdue pools
can issue on any subsequent working date. Original occurrence deadlines stay intact.
A pool finishes when no active unissued items and no open issued items remain;
cancelled assignments count as resolved. Repeat starts a new period only after
both deadline and completion, starting today (no backfilled cycles). Nonrepeat
finished pools close after their period; unfinished pools never silently expire.

UI: separate shared daily limits from selected pool settings, explicit Save daily
limits, no quota fields in New pool. Activate keeps other pools active. Capacity
warnings include combined competing demand, plus overdue/unfinished counts.

Schema v5: verified pre-upgrade backup, drop unique-active index, initialize global
limits from existing active pool, otherwise newest visible draft; do not reactivate
closed pools. Retain legacy quotas as historical snapshots. Existing issued records,
archive/delete metadata, daily draw guards, backups and restores are preserved.

Review rulings: calendar participants are snapshotted in legacy pool quotas; they are not live daily limits. Limit edits cannot move deadlines. Retired shift limits are ignored, not added to another shift; managers redistribute explicitly. New zero-limit pools use all active shifts for calendar calculations. On-time legacy monthly resets preserve their original anchor; delayed resets anchor to their new start day.
