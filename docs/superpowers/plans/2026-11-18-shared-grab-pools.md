# Shared Grab Bag Pools Implementation Plan

> **For agentic workers:** Use superpowers:executing-plans task by task.

**Goal:** Random mixed daily assignments under shared shift limits, paced by pool deadline and extended until finished.
**Architecture:** Existing SQLite/Store and Qt; add focused grab_distribution.py for shared quotas and pacing. Schema v5 removes single-active index. Keep one atomic daily draw.
**Tech Stack:** Python, PySide6, SQLite.
**Spec:** docs/superpowers/specs/2026-11-18-shared-grab-pools.md

## Constraints and review focus
Preserve history, issued work, locked private management, calendars, restore support.
Exercise copied-root collisions, overdue repeating pools, quota edits mid-day,
future start dates and partial shift closures, populated v4 upgrades/restarts.

## Tasks
- [x] Add tests in tests/test_grab_distribution.py for multiple active pools, shared limits, mixed pace over full periods, expiry extension and deferred reset, days off, duplicates, authorization, upgrade and restore. Run and observe missing behavior failures.
- [x] Add v5 upgrade in pool_periods.py and core/backup hooks. Add GrabDistribution mixin for quota commands, availability, capacity and paced slot allocation. Refactor grab_reconcile to loop pool lifecycles then draw once; extract occurrence insertion unchanged. Test new workflows.
- [x] Separate global limits in grab_bag_ui.py; remove New pool quotas, update activation text, show combined and overdue warnings. Update UI tests and legacy tests where expectations changed; run full suite.
- [x] Request independent review, fix findings, repeat relevant tests; build, smoke test, install Linux desktop package without killing running app. Record results and restart instruction.

Ruling: Continue in existing shared workspace because all prior application work is here and not committed; do not discard it or invent git author credentials. User has authorized implementation in-session.

Verification: 126 workflow/UI tests passed; live-database-copy upgrade preserved every pool, item, issue, run, occurrence and history row. Independent review completed; both findings fixed and covered by regression tests. Packaged smoke passed (7 screens); desktop build installed.
