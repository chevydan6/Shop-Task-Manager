# Calendar Days Off Implementation Plan

> Execute inline using superpowers:executing-plans. User explicitly authorized implementation and chose extending pool periods.

**Goal:** Calendar day-off entries exclude nonworking shifts from assignments and extend Grab Bag periods.
**Architecture:** WorkDays Store mixin; per-shift working-date budgets for Grab Bag; existing scheduler and calendar UI integration.
**Tech Stack:** Python / SQLite / PySide6.
**Spec:** docs/CALENDAR_DAYS_OFF.md

- [x] Failing tests for calendar closures, filtered recurrence, window deferral, shift transfers and locks, weekly/monthly extension, reset, undo, restoration.
- [x] Implement schema migration, date validation, day-off audit and workday helpers.
- [x] Integrate recurrence generation/preview and Grab Bag working allowances/capacity/reset.
- [x] Calendar marks and date/range dialog with selected shifts, reason, MAN number, weekends-only option; tests through widgets.
- [x] Full suite, independent review, live-copy upgrade rehearsal, packaged smoke test; install without closing running app.

Final review: fixed shared-window shift eligibility (test_shared_window_retains_shifts_working_later_in_window RED→GREEN), initial working owner (test_transfer_window_initial_owner_is_first_working_shift RED→GREEN), and replacement closure inheritance (test_future_holiday_follows_replacement_shift RED→GREEN). Suite89 passed. No deferred findings. Live-copy migration and screenshots verified; package details in PACKAGE_VERIFICATION.txt.
