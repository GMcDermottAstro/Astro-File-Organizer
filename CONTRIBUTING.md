# Contributing

Thanks for helping improve Astro File Organizer.

## Before changing code

- Open an issue describing the bug or proposed feature.
- Never attach private imaging data unless you intend to share it publicly.
- Remove location, observer, equipment serial-number, and network-share details
  from sample FITS headers and logs.

## Development

The application supports Python 3 and uses only the standard library at
runtime. Run the regression suite from the repository root:

```bash
python -m unittest discover -s tests -p "*_test.py"
```

Keep file operations preview-first and recoverable. New organization behavior
should include a regression test covering Copy, Move, Stop, and Undo where
applicable.

## Pull requests

Keep each pull request focused, explain the user-visible effect, and include
the test result. Do not commit captured astrophotography data, generated build
folders, local settings, or undo/cleanup manifests.

