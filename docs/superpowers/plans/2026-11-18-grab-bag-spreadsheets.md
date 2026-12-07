# Grab Bag Spreadsheet Implementation Plan

> Execute inline using superpowers:executing-plans. User requested bulk spreadsheet import/export; proceed without another approval round.

**Goal:** Excel-compatible CSV template, validated bulk import preview, and export of selected pool definitions.
**Architecture:** Separate grab_bag_csv.py parser/export and Store mixin; Qt dialog and buttons in locked tab.
**Tech Stack:** Python csv/stdlib, SQLite, PySide6; no new dependencies.
**Spec:** docs/GRAB_BAG_SPREADSHEETS.md

- [x] Failing tests: Unicode/multiline roundtrip, duplicate/conflict handling, atomic invalid import, lock/rollover guards, spreadsheet formulas and delimiter variants.
- [x] Implement CSV service with shared limits, private audit and atomic append/export.
- [x] Qt file controls and preview with named columns, row errors and MAN number; test actual form confirmation and locked behavior.
- [x] Full suite, independent review, packaged smoke, update desktop build and archive. Preserve live data.

Verification: full suite100 passing, screenshots inspected. Independent review found no important service defects; duplicate wording and apostrophe convention clarified, file-picker import integration tested. Save-picker suffix/overwrite flow regression RED→GREEN. No deferred findings. Package verification recorded in PACKAGE_VERIFICATION.txt.
