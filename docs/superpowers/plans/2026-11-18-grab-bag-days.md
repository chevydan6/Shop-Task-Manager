# Custom Grab Bag Days Implementation Plan

> Execute inline. User replaced fixed 3-/6-month choices with an entered number of days.

**Goal:** New and existing Grab Bag pools accept 1–3660 working days, with an adjusted end date, fixed shift quantities and optional reset.
**Architecture:** DAYS duration plus target_days field; retain existing WEEK/MONTH behavior until explicitly converted by saving a day count. Schema v4 upgrades with backup and preserves parent IDs, child foreign keys, audit/history. Existing working-day extension logic reuses nominal span.
**Tech Stack:** Python/PySide6/SQLite, no dependencies.

- [x] Failing tests for count validation, days-off extension, reset/restore, existing-pool conversion and UI numeric input.
- [x] Version4 migration, DAYS scheduling/create/configure/reset; preserve old formats.
- [x] Replace period dropdown with working-day spinbox and adjusted end preview; editable count in manager panel.
- [x] Full suite, review migration/reset, live-copy upgrade, packaged smoke and desktop install.

Defaults: 22 working days for new pools. Explicitly marked calendar days off excluded; weekdays/weekends are not inferred. Count is from the pool start date. Daily quantities are not automatically changed. Already issued tasks/history remain when changing length. Existing periods stay unchanged until Save pool settings is used.

Verification: 108 tests passed. Populated v3 migration regression and live-copy upgrade preserve pools/jobs/assignments/history; integrity/FK checks pass and enforcement remains on. Review fixes: untouched legacy activation preserved and closed pool end-date snapshot corrected, both RED→GREEN. History accuracy treated as required, not deferred. Screenshots inspected. Package details in PACKAGE_VERIFICATION.txt.
