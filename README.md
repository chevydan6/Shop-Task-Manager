# Shop Task Manager

Offline Python / Qt desktop application for one shared shop computer. Source runs on Windows and Linux.

## Start

Use Python 3.12 or newer. From this folder:

```sh
python -m venv .venv
# Linux
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m shop_tasks
```

On Windows use `.venv\Scripts\python.exe` in place of `.venv/bin/python`.
Optional: `python -m shop_tasks --data-dir /path/to/local/data`. Use one writable local folder on the shared shop OS account, not a network/synchronized drive. The normal folder is selected by Qt for the operating system. First run asks for an IANA timezone, for example `Asia/Tokyo` or `America/Chicago`.

## Fedora graphical installation

Download `ShopTaskManager-Fedora-Installer-1.0.0-x86_64.run`. If Fedora's file manager does not launch it, open the file's properties, allow it to execute as a program, then double-click it. In the installer window, click **Install** and approve Fedora's system authentication prompt. After installation, open **Shop Task Manager** from the applications menu.

The installer uses Fedora's PolicyKit authentication and DNF; it does not ask you to type an administrator password into the app. DNF may need access to enabled Fedora repositories and the internet to fetch system-library dependencies. The bundled application includes Python, PySide6/Qt, and timezone data. This build targets Fedora 44 x86_64.

To build the installer on Fedora, install the `rpm-build` and `binutils` packages, set up the repository's Python build requirements, then run:

```sh
.venv/bin/python -m pip install -r requirements-build.txt
packaging/build-installer.sh
```

The resulting one-file installer is written to `dist/ShopTaskManager-Fedora-Installer-1.0.0-x86_64.run`.

## Everyday use

Create instructions in Task Management. Enter who directed the work, selected shifts, recurrence, and GOAL. For weekly/monthly tasks choose a weekday/date list or inclusive window. Weekly schedules show named day checkboxes (Monday, Tuesday, etc.) or named start/end days (Monday through Friday, for example). Individual days require separate completions; a weekly window requires one completion during the range. Monthly dates clamp to the final day of short months. Use a period-start activation date to include the current week or month. Daily tasks activate on the selected date. Template edits apply at the next period boundary and preserve old occurrences.

Today's Tasks lists work by category, director priority and deadline. Double-click a task to sign it off with a typed name. For ongoing goals enter accomplished and remaining work; explicitly check GOAL completed only when the objective is achieved. Each update is retained. A completion can be reopened with a name and reason. History supports text search including dates, shifts, names and authority. Reports export CSV.

**Single Shifter Tasker** creates one task assigned to exactly one shift. It stays on that shift's checklist across days until completed; other shifts cannot work or complete it. It never generates recurring copies or transfers automatically. Select it under Category, choose its shift, and enter the task and typed directing authority.

SHARED needs one sign-off across selected shifts. PER_SHIFT creates a separate obligation per shift. Transferable work advances through every shop shift, retaining one occurrence and timeline. Non-transferable work remains with the assigned shifts. Older unfinished recurring occurrences remain independently open when the next recurrence is generated.

Settings adds/names/renames shifts, changes start times and retires shifts with replacements. Plans apply at the next midnight; only one pending plan may exist. Do not change the operating-system clock to simulate shifts in a real database.

Backups are placed beside the database in `backups/`, with 30 automatic daily copies retained. Use Back up now to save to removable storage. Restore validates the selected database and preserves a pre-restore copy. Restoring replaces active records; it does not merge later work. Typed names are operational sign-offs, not authenticated signatures.

## Tests and builds

```sh
QT_QPA_PLATFORM=offscreen .venv/bin/python -m unittest discover -s tests -v
.venv/bin/python -m pip install -r requirements-build.txt
.venv/bin/python -m PyInstaller --noconfirm --clean ShopTaskManager.spec
```

Set `QT_QPA_PLATFORM=offscreen` through the Windows environment for headless tests. Build Windows on Windows and Linux on Linux. The output is `dist/ShopTaskManager/`. Keep the complete output folder together. No installed Python is required for a packaged build. Build output and databases are not source files. See `IMPLEMENTATION_NOTES.md` for verification status and differences from the design.

Goal deadline presets for carryover and Single Shifter Tasker: No deadline, End of shift, End of week (Sunday), End of month, or Choose a date. The selected date is inclusive: a custom deadline becomes overdue at midnight after that date. The exact shop-local deadline is shown before saving. End of shift uses the current or next eligible assigned shift (all-shift pool uses the current shift). Presets resolve to fixed timestamps at save and do not roll forward when the task remains unfinished.

Shift colors: the initial Day shift is blue, Swing is gold, and Night/Mids is green. The legend names each shift. Additional shifts receive colors by stable shift identity; colors stay attached to a shift when renamed. Shared/all-shift assignments use a neutral row and list the shift names. The current checklist uses its selected shift color; history uses the shift that recorded the activity. Task assignments and eligibility are unchanged by colors.

Choose All shifts in the Today's Tasks shift selector to see all assigned work together. Each occurrence appears once; multi-shift/shared work is listed once with its assigned shift names. Single-shift rows keep their shift color, and shared rows use the neutral color. Refresh keeps the filter; Today returns to the actual current date and shift. The combined view does not grant other shifts permission to sign off restricted tasks.

Start-date edits: Start / apply changes on honors your selected date. If a weekly/monthly completion window is already open on that date, its first task starts then and stays due at the window end. Existing scheduled occurrences and sign-offs are preserved; repeated refreshes do not duplicate the period. Task Management shows the saved start/change date. Replaced pending revisions remain in history.

Automatic reset dates: new weekly and monthly tasks use the selected Start date as their repeating schedule. Start 2026-11-10 shows first reset 2026-11-17 for weekly or 2026-12-10 for monthly. Reset means a fresh scheduled task; it does not give a week/month to complete that occurrence. Monthly repeats retain the original day across short months (January 31 → February 28 → March 31). Earlier unfinished occurrences and sign-offs remain independent. Daily tasks have a Start date and repeat each day. Existing saved schedules are preserved.

Task Management shows Reset date as the upcoming repeat date, including older saved weekly/monthly schedules. Daily tasks show their next day; one-time goals/taskers show Does not reset. The lookup does not change scheduled tasks or sign-offs.

## Grab Bag

Open **Grab Bag** and set your password on first use. Enter your MAN number, set **Daily limits — ALL pools combined** (for example Day 2, Swing 2, Mids 10), and click **Save daily shift limits**. Create pools with their own start dates and **Working days to complete**, add tasks, and activate each pool. Multiple pools mix random jobs into one daily draw, paced by deadline, within those shared shift limits. Unfinished pools extend until finished and show a warning; automatic reset waits for completion.

Check **Automatically reset pool** to repeat the list each period, or leave it unchecked to stop issuing when the period ends. Save quantities/reset settings after changing them. The capacity estimate shows whether the configured quantities can issue the list in time. Issued tasks appear in Today’s Tasks; unissued tasks stay private. Unfinished assignments remain with their shift and are not duplicated at reset.

The tab locks when you leave it, switch away from the app, or after five minutes. This password protects access through the application; it does not encrypt local database or backup files. Keep the password: changing it requires the current password.

## Days off and holidays

After reopening the updated app, open **Monthly Calendar**, select a date, then **Set days off / holidays**. Select the date range and shifts off, enter the holiday/reason and your MAN number, and save. **Only Saturdays and Sundays** marks weekends across a range. To undo, choose the date, click **Mark all shifts working**, and save with a reason.

Marked days are shaded. They skip new assignments and extend Grab Bag periods so those shifts do not spend their working-day allowance. Already issued tasks remain; dates apply to the shift start day, including overnight shifts. Holidays are entered by your shop, not automatically imported.

## Import/export Grab Bag spreadsheets

Unlock **Grab Bag** and choose a pool. **Save CSV template** creates a blank sheet to open in Excel or LibreOffice. Add one job per row under **Task title**, **GOAL / Instructions**, **Directed by** (SGT or AIRMAN), and **Director name**. Save as **CSV UTF-8**, then choose **Import jobs CSV**. Review the preview, enter your MAN number, and confirm. Errors block import; duplicates are skipped; existing jobs/history are preserved.

**Export jobs CSV** saves the selected pool’s job definitions, including completed/issued definitions, for spreadsheet editing or reuse. It is not a backup of progress, assignments, or settings. Exported files are readable outside the app without its password. Imports add definitions; use **Copy into new period** to preserve task identity and outstanding-work links between periods.

Grab Bag length is now an entered number of working days (for example 22, 66 or 132), with a preview of the last working day. Calendar dates marked off are excluded; weekends are only excluded when marked off. For an existing pool, change the count and click **Save pool settings**. Optional automatic reset reuses that count.

Grab Bag: unlock the tab, select a pool, enter your MAN number, then choose **Delete pool** or **Archive pool** and confirm. Both stop new assignments and resets; issued work and its history remain. **Show archived pools** lets you review archived pools. Delete also works after tasks have been issued.

To remove a task from Task Management, select it and click **Delete task**, confirm, and enter your MAN number. Active or deactivated tasks can be deleted. Future assignments stop; already-issued tasks and all history remain.
