# Shop Task Manager — UI Design

## Main window

Qt Widgets desktop interface, minimum usable size 1024×768, scalable fonts and native controls. Left navigation: Today's Tasks, Task Management, Monthly Calendar, Task History, Reports. Settings is a persistent bottom navigation action. Main pane uses a table/list and details panel; narrower windows open details in a dialog. Status bar shows saved/error status and backup warnings. No login screen.

```text
Shop Task Manager                          Settings
Today's Tasks | Date [Nov 17, 2026] [Today] Shift [Day v]
              | Day: Nov 17 07:00–15:00   [Search tasks]
Task Mgmt     | 4 outstanding · 2 overdue · 3 completed
Calendar      | DAILY                                      
History       | [ ] Inspect tools   SGT: Davis   Due 15:00
Reports       |     Outstanding from Nov 16 · Overdue
              | WEEKLY / MONTHLY / CARRYOVER
              | [ ] Repair cabinet SGT: Lee     In progress
              |     GOAL: Repair damaged storage cabinet
              |     STILL NEEDED: Install hinges; verify alignment
              | [View / Update progress]       [View history]
```

Date selection refers to shift start date. Display the full start/end dates for overnight shifts. On startup select the actual running shift, including previous-date Night where appropriate. Date/shift browsing does not change sign-off time or performing shift. A persistent Past / Planned banner makes read-only views obvious. “Today” returns to the actual active shift instance.

Checklist category sections: Daily, Weekly, Monthly, Carryover. Each section sorts by director priority then urgency per scheduling rules. Show count of hidden outstanding items when searching/filtering. Include optional “All outstanding” view across shifts for discovery; actions still enforce actual shift eligibility. Completed rows remain available in a collapsed section with signer/time. Never use color alone: labeled Sgt-directed/Airman-directed badges, Overdue icon/text, and state labels accompany color.

## Routine sign-off

Click a row checkbox to open a compact inline sign-off editor: task title, original scheduled date, actual performing shift, Name field, Submit and Cancel. Checkbox remains pending until successful commit. Keyboard sequence: select row, Space, type name, Enter. Do not prefill names from the previous person or provide bulk sign-off in v1. Disable Submit during save; retain text after failure; successful commit shows checked row, name and time. Names may include rank but rank is not required or parsed. Form footer: “Typed names are operational sign-offs; they are not authenticated digital signatures.”

An ineligible shift sees “Assigned to [shift]; reassignment required” with a link to details, not an enabled completion control. Reassignment requires typed name and reason. Upcoming unreleased items have no completion controls. A stale dialog preserves text and prompts reload rather than silently changing ownership.

## Carryover detail and shift turnover

Top of panel: title, prominent GOAL, director badge/name, created date, original assignment, current owner/eligible shifts, deadline, state. Immediately below: “Still needs to be done” with latest remaining text, last updater, shift and timestamp. Then accomplished summary and chronological progress history, oldest first with latest scrolled into view. Show one separate card per Airman's update.

Update form:

1. What was accomplished this shift? (required)
2. What still needs to be completed? (required unless completing; “None” allowed)
3. Your name (required)
4. `[ ] The overall GOAL is completed` (always starts unchecked)
5. Button reads “Submit progress” or, when explicitly checked, “Complete GOAL.”

Checking completion changes button text and explains that the goal will leave outstanding work. No additional modal is needed. A remaining-text value never sets the checkbox. Routine completion checkbox on a carryover row opens this full form. Multiple people can submit separate updates without reopening the task between updates. Completion writes progress and sign-off together.

Timeline displays accomplished, remaining, name, full local date/time, and shift for every entry, with transfers between cards. Corrections show original and correction together, labeled; “Correct entry” requires replacement text/name and reason. More menu: Reopen, Cancel, Amend task, Reassign. These ask for name and reason and show their effect. Reopen additionally requires remaining-work text. Original goal is always available beside an amended goal.

## Task Management

Master list columns: title, category, directing authority, schedule summary, shifts, shared/per-shift scope, transfer policy, active/archived/pending revision. Search title/director; filter category/state. Carryover goals appear here too, with no recurrence editor. Buttons: Add task, Edit selected, Archive template, Open occurrences. Archive summary explicitly lists remaining open occurrences and does not auto-cancel them.

Task editor sections:

- Basics: title; GOAL / Objective; Sgt-directed or Airman-directed; director name. “Priority: Sgt-directed first / Airman-directed second” is derived and read-only. Explain this identifies who issued the task. No unrelated urgency rank dropdown.
- Category: Daily, Weekly, Monthly, Carryover.
- Schedule: daily every day; weekly weekday checkboxes or one start/end weekday window; monthly day-number selection or one start/end day window. Display short-month clamping note.
- Assignment: named shift checkboxes, Select all, Shared completion (default) / Separate completion each shift. “All” applies to current shifts; adding a shift later requires updating selections.
- Unfinished work: Keep assigned shifts (default) / Transfer to next shift. Transfer explanation: “Unfinished work passes through every active shop shift.”
- Carryover only: optional assigned shifts (blank means all-shift pool), optional deadline, initial remaining work; hide recurrence and separate-completion controls.
- Effective date and next six occurrence previews, showing exact shifts, release/deadline, scope and any cutover gap. Current-period activation is an explicit creation option with a missed-task count.
- Save, Cancel. Required fields have inline errors. Edits state “Existing occurrences retain their instructions and schedule.” Offer a separate current-occurrence amendment action.

Changing goal instructions, director or deadline of existing work uses an amendment with name/reason, not a template edit disguised as a historical change.

## Monthly Calendar

Month navigation plus Today. Each day shows scheduled count, complete count, and overdue/outstanding count, with a text legend. Count distinct occurrence IDs; shared tasks are never counted twice for multiple shifts. Clicking a date opens the dated checklist with shift filter. Distinguish scheduled-on-day from carried-in work. Past days show status at local end of that civil date (which differs from end of an overnight shift); show the cutoff label. Future dates show “Planned” and “Outstanding if still open,” without saved future rows. Editing a template updates previews immediately.

## Task History

Filters: date range and date basis (Activity time default / Original scheduled date), task/title, shift (Activity shift default / Original assignment), typed name, directing authority type/name, and status at selected cutoff. Default cutoff now. Combine filters with AND; selected multiple values within a field use OR. Name search includes original and corrected values. Display filter chips and Reset.

Results: time, task, scheduled date, event, actor, activity shift, status at cutoff. Select for full timeline including template revisions, automatic generation, original assignments, progress, sign-offs, transfer, correction, cancellation and reopen. Export filtered events as CSV. An original-assignment filter uses creation snapshots; an activity-shift filter uses event context, so transfers do not erase provenance.

## Reports and CSV definitions

All reports show generation timestamp, shop timezone, date basis, cutoff and applied filters. Default monthly cutoff is now for the current month and end of the selected month for a completed month. Provide explicit “As of now” to include later resolution of old obligations. Historical status is reconstructed from events at cutoff.

| Report | Formula / rows |
|---|---|
| Monthly recurring completion | Cohort = recurring occurrences whose original scheduled_date is in month and release <= cutoff. Show total, completed, open, cancelled separately. Completion rate = completed / (total - cancelled); denominator 0 displays N/A. On-time subset uses original deadline; late completion is distinct. Reopened at cutoff counts open. |
| Outstanding goals | CARRYOVER occurrences OPEN/IN_PROGRESS at cutoff, with goal, current remaining, last updater, owner and deadline. No arbitrary denominator. |
| Overdue tasks | All categories open at cutoff and cutoff >= effective due. Show original and amended deadlines and original scheduled date. |
| Shift completion summary | Count distinct occurrences currently completed at cutoff whose effective current completion event is within selected activity-date interval (local calendar date of the completion timestamp); group by performing shift, not original shift. Show optional separate progress-update counts. No per-shift completion rate for shared work. |

Report counts do not increase merely because a task transfers or receives a correction. For completion/reopen/recompletion, only the effective final completion at cutoff enters completion totals. Timeline export still contains every sign-off.

CSV export uses native Save dialog, UTF-8 with BOM, standard CSV quoting and CRLF rows; ISO dates and explicit timezone/UTC timestamp columns. Include stable task/occurrence/event IDs where relevant. One export per visible report/table, with named columns and no merged cells. Escape user-controlled fields whose first non-whitespace character is =, +, -, or @ by prefixing an apostrophe to prevent spreadsheet formula execution; stored text stays unchanged. Empty results export headers. Confirm before overwriting a file. Export failure preserves the chosen filters and shows the error.

## Settings and first run

First run asks shop timezone and presents editable sample shifts. Settings exposes Add shift, Rename, start time, and Retire; show the 24-hour timetable and next-midnight effective date. Names are not restricted to Day/Swing/Night. Retirement shows affected templates/open tasks and one replacement selector per retiring shift; that replacement applies across all its references. Save is blocked until every retiring referenced shift has a replacement. A saved pending plan and mappings take effect next midnight; allow only one pending plan at a time. Historical shift names remain unchanged. Require typed name and reason for saved shift changes; no passwords or roles.

Settings also shows data location, backup location, last backup, Back up now, Restore backup, and application/schema versions. Restore preview and confirmation explain which database will replace the active file. During backup/restore or catch-up show progress and block conflicting commands. Dialogs warn about unsaved form changes. All actions have keyboard focus order, visible labels, adequate contrast, and readable validation errors.
