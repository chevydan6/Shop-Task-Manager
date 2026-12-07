# Grab Bag

Unlock the Grab Bag tab with the manager password. Enter your MAN number,
set **Daily limits — ALL pools combined**, and click **Save daily shift limits**. For example, Day 2 / Swing 2 / Mids 10 means at most 14 new jobs
per day TOTAL, regardless of how many pools are active. Zero pauses a shift.

Create each pool with a start date and **Working days to complete** (1–3660,
default 22), add/import its jobs, then activate it. Multiple pools can be active.
A shorter pool and longer pool mix jobs in the same daily draw. The program
randomizes job choices and receiving shift slots, while pacing each pool toward
its deadline. Daily limits are ceilings; fewer jobs are issued when that is enough
to maintain the pace. Earlier deadlines win when daily demand exceeds limits.

Daily target is ceiling(available jobs × today's eligible slots / eligible slots
remaining before the deadline), capped by available jobs. Overdue pools request
all available jobs, subject to the same shared daily limits. Assignments do not
guarantee completion; Airmen still sign off. Issued work remains pinned to its
assigned shift and carries over independently of the next day's new jobs.

A warning appears if combined pending demand exceeds shared capacity or a pool
is past deadline with unfinished work. **Unfinished pools stay active until
finished**, including continued assignment after deadline. The original deadline
remains visible. An optional automatic reset waits until both the deadline has
passed and all work is resolved (completed or explicitly cancelled). A delayed
reset starts on the actual reset day, with no missed-cycle backfill. Legacy monthly
anchors are retained for on-time resets; delayed resets use their new start date.

There is one atomic daily draw across all pools. Restarting, changing limits, or
activating another pool after a draw cannot create another batch that day. Empty
or all-shifts-off days do not consume the daily draw. Opening after missed days
creates only today's batch. Each assignment releases at its shift start and is due
at shift end; issued task deadlines and history never change with pool settings.

Calendar days marked off are excluded, including overnight shifts by shift-start
date. The original period's participating shifts are retained as a calendar
snapshot; global limit edits do not change that pool's deadline. Explicit changes
to its duration or calendar days off still adjust the deadline. After the deadline,
all working shifts with positive shared limits can receive remaining jobs. Retired
shifts lose future capacity; their limits are not silently added to another shift.
Managers can redistribute the daily limits, while existing work follows explicit
shift-replacement rules.

Copying a pool retains task roots. A job still open in another pool waits until
that assignment closes. The same root cannot be issued twice in a mixed draw.
Importing CSV into a new pool creates new roots; use Copy to preserve that linkage.

**Archive pool** stops new assignments/resets and keeps the pool available under
Show archived pools. **Delete pool** removes it from manager lists, even if it has
issued tasks. Both require a MAN number and confirmation. Issued work, sign-offs,
progress, daily-draw guards and private audit history remain. Neither action
silently cancels assignments.

Only issued jobs appear in public checklists/history/reports. Management locks
when leaving the tab or app, or after five minutes. The password is salted PBKDF2;
this is an application access lock, not database encryption. Restore locks the tab.

Schema v5 removes the one-active-pool index and stores global limits in settings.
A verified pre-upgrade backup is made first. Existing active pool limits are used;
otherwise the newest visible draft supplies defaults. Closed pools are not
reactivated. Versions 1–5 restore and upgrade automatically; v5 is rejected by
older app builds. Pool/item/issue records and all history remain intact.

To edit a draft, select it, change **Pool name**, **Start date**, **Working days to complete**, or the reset option, enter your MAN number, and click **Save pool settings**. Select a job and choose **Edit unissued task** to change its instructions. Active pools can be renamed; their original start date is retained.
