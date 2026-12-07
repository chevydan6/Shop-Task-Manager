# Start and automatic reset dates

User clarification: weekly/monthly tasks happen once each week/month. A reset is the next scheduled occurrence, not a completion window. For start November 10, weekly first reset is November 17 and monthly first reset is December 10.

New weekly/monthly tasks default to a schedule based on the selected Start date. The read-only Task reset date shows the first repeat; the note states that the pattern keeps repeating. Weekly repeats every seven days; monthly repeats on the original day of month, clamping short months without losing the original day (January 31 → February 28 → March 31). Each occurrence has its normal assigned-shift deadline, not the next reset date as its deadline. Daily tasks have a Start date and repeat daily.

Use the existing WEEKDAYS/DATES recurrence engine and immutable revisions. Save start-derived schedule metadata (`based_on_start_date`, `anchor_date`) in the existing schedule JSON so editors can restore the date pattern. Existing individual-day, date-list, and window schedules keep their behavior; they remain selectable. No live task schedules are silently converted. New occurrences have separate sign-offs; unfinished older work and history remain intact.

Editing an anchored task preserves its original anchor when only instructions change. Such an edit takes effect today or later without backdating past records. Changing an existing anchor into the past is rejected. The Start date shown for existing anchored tasks is its original selected anchor, not a fabricated next Monday.

Implementation sequence:

1. Add failing tests for visible start/reset dates, actual weekly/monthly occurrences with shift-end deadlines, month-end clamping, daily future activation and anchored edit round trips.
2. Implement a small calendar helper; add the start-derived schedule choice and reset preview; map it onto existing recurrence modes. Show Start/first reset in Task Management. Preserve legacy choices.
3. Run the full suite; inspect weekly/monthly forms; review the changes; package/smoke-test and update the existing desktop shortcut target while retaining any running app.
