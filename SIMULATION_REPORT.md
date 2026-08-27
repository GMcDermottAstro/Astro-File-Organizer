# Astro File Organizer v0.7.0 — Simulation Report

## v0.7 smart-import validation

All 25 automated tests pass. New coverage verifies that:

- DWARF Mini, Seestar, Vaonis, and explicitly selected device profiles resolve correctly;
- standardized filenames are readable and deterministic;
- a simulated Seestar `MyWorks` session preserves target metadata and previews the existing target/session structure;
- smart-import items remain Copy-only and use existing collision protection, logging, Stop, and Undo behavior;
- Clear Current List is an interface reset with no filesystem mutation attached.

## v0.6 naming and duplicate-deletion validation

All 22 automated tests pass. New coverage verifies that:

- rescanning `Targets/Soul Nebula/DATE/Processed/Autosave.tif` preserves Soul Nebula;
- timestamps such as `2024-08-24T18.56.02.png` never become target folders;
- Autosave, starless/starmask working names, processing labels, and exposure-only labels go to Needs Review without a trustworthy target;
- Delete Exact Duplicates moves only one SHA-256-confirmed extra copy into Astro Trash;
- the preserved matching file remains in place and Astro Trash is excluded from later scans.

## v0.5 stop-control validation

All 19 automated tests pass. The new stop test verifies that interrupting a chunked copy preserves the source and removes the incomplete destination. Long operations share one Stop control, and mutually conflicting action buttons are disabled while work is running.

## v0.4 review-routing validation

All 18 automated tests pass. New coverage verifies that:

- every file inside a `SNAPSHOT` folder is routed to `Needs Review`;
- generic Light/Processed targets and calibration-like target contradictions are isolated;
- legitimate calibration frames with `FlatWizard` metadata remain calibration frames;
- local dated NINA session folders take priority over next-day UTC FITS dates;
- a successful Undo changes the in-memory and exported status to `Undone`.

## v0.3 cleanup validation

All 14 automated tests pass. The new tests verify that:

- only extra copies of byte-for-byte identical files are flagged as duplicates;
- same-sized files with different contents are not treated as duplicates;
- Siril intermediates, logs, previews, empty files, and suspiciously small raw files are classified separately;
- existing Cleanup Quarantine folders are excluded from later analyses;
- cleanup analysis itself is read-only.

The analyzer never permanently deletes files. Reviewed selections are moved into a dated quarantine folder with their original relative paths and a JSON manifest.

Tested on August 26, 2026.

## Automated regression suite

All 11 tests passed:

1. FITS metadata extraction and light/dark/flat/dark-flat/bias classification.
2. Multiple nights grouped beneath one target folder.
3. Processed TIFF target inference from its session folder.
4. Output-library exclusion when the organized library is inside the scan root.
5. Repeat-safe Copy mode.
6. Existing different files are never overwritten.
7. Multi-session project creation preserves every organized original.
8. Move logs contain enough information to restore every source.
9. Undo removes an unchanged copied file safely.
10. Undo refuses to delete a copied file that the user modified afterward.
11. Long camera/filter names produce Windows-safe calibration folder lengths.

## Stress simulation

- 1,000 synthetic FITS files
- 5 targets
- 4 imaging nights per target
- 50 lights per target per night
- Initial scan: passed
- Copy organization: passed
- Repeat scan: all 1,000 files recognized as already organized
- Duplicate copies created: 0

The synthetic FITS files contain realistic NINA-style headers but small image payloads, so the test validates classification and file behavior rather than real-disk transfer speed for 47 MB frames.

## Bugs found and fixed

- Copy mode previously offered to copy the same source again on a later scan, producing `(2)` duplicates.
- Processed TIFF/PNG/JPEG files without FITS headers could miss the target name even when they were inside a correctly named target folder.
- Undo could delete an organized copy that had been edited after the copy operation.
- A partially successful Undo retained already-undone actions, making a retry unsafe.
- Very long camera and filter names could create oversized calibration folder names on Windows.
- Two batches completed in the same second could receive the same log filename.
- The Organize button remained available when every scanned file was already organized.

## Remaining verification

The organization engine, metadata handling, safety rules, and project creation were exercised automatically. A final Windows smoke test should still confirm that the launcher opens and the interface scales correctly on the user's particular Windows display.
