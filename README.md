# Astro File Organizer

A preview-first Windows desktop organizer made for astrophotography files and workflows using tools such as N.I.N.A. and Siril.

![Astro File Organizer interface](InterfacePreview.png)

> **Important:** Always test a new release on copied sample data first. Copy
> mode is the default. Confirm the selected mode and preview every destination
> before organizing irreplaceable files.

Version 0.7.1 adds Clear Current List and a preview-first Smart Telescope Import wizard for USB storage, exported folders, and Windows network shares. The import window now sizes and centers itself from the available display area so its action buttons remain visible under Windows display scaling. It keeps the existing target/session structure, standardizes imported filenames, and retains the v0.6 star field, naming fixes, and safe exact-duplicate deletion. Copy mode is the default on every launch.

## Start it on Windows

1. Install Python 3 from <https://www.python.org/downloads/windows/> if it is not already installed. Select **Add Python to PATH** during setup.
2. Double-click **Launch Astro File Organizer.bat**.

The app itself uses only Python's built-in libraries. It does not require Astropy, N.I.N.A., Siril, or an internet connection.

## Highlights

- Preview every destination before a file operation begins.
- Organize targets by name and dated session for multi-night stacking.
- Build a reusable calibration library from FITS metadata.
- Stop active work and undo completed Move or Copy batches.
- Route ambiguous captures to Needs Review instead of guessing silently.
- Import DWARF, Seestar, Vaonis, and generic smart-telescope exports.
- Find exact SHA-256 duplicates and quarantine them with a recovery manifest.
- Analyze clutter without permanently deleting cleanup candidates.

To make a single portable `.exe`, double-click **Build Windows EXE.bat**. The finished program will be placed in the `dist` folder. This build step downloads PyInstaller and only needs to be done once.

## How it organizes files

The app scans `.fits`, `.fit`, `.fts`, `.xisf`, `.tif`, `.tiff`, `.png`, `.jpg`, and `.jpeg` files. FITS files are classified using their header metadata when available; filenames and parent folders are used as fallbacks.

```text
Organized Astrophotography/
├── Targets/
│   └── Cygnus Loop/
│       └── 2026-08-23/
│           ├── Lights/
│           └── Processed/
└── Calibration Library/
    ├── Darks/
    │   └── SVBONY SV405CC - Gain 200 - Offset 50 - Temp -5C - 60s/
    ├── Flats/
    ├── Dark Flats/
    └── Bias/
```

Recognized FITS fields include target/object, frame type, capture date, exposure, gain, offset, sensor temperature, filter, and camera.

## Safety behavior

- Scanning and previewing never changes a file.
- You see the planned destination for every file before organizing.
- The app never overwrites an existing file. It adds `(2)`, `(3)`, and so on.
- **Move files** and **Copy files** are separate modes.
- Each completed batch creates an undo log inside the organized library.
- **Undo Last Batch** restores moves and removes copies, but stops rather than overwriting an existing original.
- The organizer does not delete empty source folders.
- **Stop** works during scanning, organizing, duplicate analysis, and multi-session project copies.
- Copying stops between chunks and removes the incomplete destination, so a partial FITS file is never retained.
- A stopped organizing batch still logs every completed file and can be undone normally.

## Interface

Version 0.5 uses a balanced deep-space design with a navy workspace, cyan primary actions, a persistent status deck, clearer statistics, a light high-contrast file table, and an unmistakable red Stop control. Path fields, selectors, filenames, and metadata remain black on white for maximum legibility on Windows.

Version 0.6 adds a code-rendered star field across the app header. It does not require an image file or internet connection.

## Suggested first test

Make a temporary folder and copy a few lights, darks, flats, and processed images into it. Scan that folder, inspect the preview, then use **Copy files** for the first run. Once the layout looks right, use it on a full imaging session.

## Starting a new group

Click **Clear Current List** to remove the current scan results from the window, reset filters, statistics, and progress, and start another group. This is an interface-only reset: it never moves, deletes, copies, or changes files, and it keeps the remembered source and organized-library paths.

## Smart Telescope Import

Click **Import Smart Telescope** to select Auto-detect, DWARF Mini, DWARF 3, DWARF II, Seestar, Vaonis, or a generic smart telescope. The source can be:

- telescope storage accessible through a USB data connection;
- a mounted drive or previously exported folder;
- a Windows network/SMB share entered as a UNC path;
- Seestar's direct Wi-Fi share through the included `10.0.0.1` shortcut.

The wizard reads the device structure and FITS metadata, forces Copy mode, and fills the normal preview table before transferring anything. Review the target, session date, frame type, and destination, then click **Organize Files**. A target override is available for device sessions whose files lack a trustworthy object name.

Imported files use readable deterministic names such as:

```text
DWARF-Mini_Cygnus-Loop_2026-08-26_Light_60s_Dual-Band_0001.fits
Seestar_M-42_2026-08-26_Light_10s_0001.fit
```

Original device files and image data are not renamed or modified. Only the organized copies receive standardized names. Existing collision protection, Stop, batch logs, and Undo remain active.

## Combining multiple nights

Each target has one folder with separate dated sessions. After organizing two or more nights:

1. Click **Prepare Multi-Session Stack**.
2. Choose the target.
3. Select the nights to include. All available nights are selected initially.
4. Click **Create Stacking Project**.

The app copies the selected light frames into a new working project under `Stacking Projects`, with each night preserved separately. It also creates a CSV manifest and short stacking guide. Your organized originals are never moved or changed. Calibrate each night's raw lights with that night's matching flats before combining calibrated results across sessions.

## Cleanup Analyzer

Click **Cleanup Analyzer** and choose a folder. The analyzer performs a read-only scan for:

- exact byte-for-byte duplicates (verified with SHA-256 hashes);
- Siril/stacking intermediates in registered, calibrated, converted, or process folders;
- sequence files, old logs, previews, and thumbnails;
- empty files and unusually small raw images that may be corrupt;
- empty folders (reported in the summary only).

Nothing is selected automatically. Review the results, select only the files you want to set aside, and click **Quarantine Selected**. Files are moved into a dated `Cleanup Quarantine` folder with their original folder structure and a JSON manifest. The app never permanently deletes cleanup candidates.

After analysis, **Delete Exact Duplicates** acts only on byte-for-byte duplicates verified with SHA-256. The analyzer chooses and preserves one matching file, then moves only the extra copies into a dated `Astro Trash` folder with a recovery manifest. Astro Trash is excluded from later duplicate scans. No permanent deletion is performed.

## Needs Review

Files inside a `SNAPSHOT` folder are isolated under `Needs Review` rather than mixed into normal target lights. Light or processed files with generic labels such as `Snapshot`, `Target`, or `FlatWizard`, and files whose target label contradicts their detected type, are handled the same way. The preview and CSV report explain why each file was flagged.

```text
Needs Review/
└── Cygnus Loop/
    └── 2026-08-26/
        └── Lights/
```

Calibration frames are not flagged merely because their OBJECT field contains `FlatWizard` or another generic acquisition label. When a dated NINA session folder conflicts with the UTC FITS date, the local session-folder date is used.

When rescanning an existing `Targets/TARGET/DATE/Processed` structure, the app preserves `TARGET` instead of treating filenames such as `Autosave.tif` as new target names. Timestamps, Autosave variants, Siril/process labels, starless/starmask working names, and exposure-only labels such as `120s` are routed to Needs Review when no trustworthy target structure exists.

After **Undo Last Batch**, affected rows and subsequently exported reports now show `Undone` instead of retaining the stale `Moved` or `Copied` status.

## Current limitations

- XISF metadata is not parsed yet; XISF classification uses names and folders.
- TIFF/JPEG/PNG files are treated as processed images.
- Files with missing or unusual target metadata may need to be renamed before scanning for the cleanest target grouping.
- The current release has one built-in folder template; customizable templates are planned for a later version.

## Tests

Run the automated regression suite from the project folder:

```bash
python -m unittest discover -s tests -p "*_test.py"
```

The detailed simulated-workflow results are in [SIMULATION_REPORT.md](SIMULATION_REPORT.md).

## Privacy and data safety

The app runs locally and does not upload images or metadata. Reports and FITS
headers can still reveal target names, capture times, equipment, observer
details, or file paths, so inspect them before sharing publicly.

## License

Astro File Organizer is available under the [MIT License](LICENSE).
