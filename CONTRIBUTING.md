# Contributing

## Development setup

```
python -m venv .venv
.venv/Scripts/python -m pip install pytest ruff   # macOS: .venv/bin/python
.venv/Scripts/python -m pytest
.venv/Scripts/ruff check .
```

Runtime code needs the Python standard library only (Resolve's Python has no `pip`). pytest and
ruff are dev-only. Use `from __future__ import annotations`; keep syntax compatible with Python 3.10.

`python scripts/dev_install.py` copies your checkout into the installed layout; restart Resolve
afterwards.

## Architecture rule

- `src/rf/rf_engine/`: stdlib only, no Resolve and no UI imports. Everything downloadable and testable.
- `src/rf/rf_resolve/`: the only code that touches the Resolve API (Media Pool, timeline, metadata).
- `src/rf/rf_ui/`: UIManager glue, kept thin. Behaviour lives in the controller, which is tested.

Placeholders (product name, author, GitHub repo) live only in `config.py`, `NOTICE`, installer IDs and docs.

## Tests

- Unit tests run with plain Python; no Resolve needed.
- Live tests (real downloads with the real tools) are opt-in: `RF_LIVE=1 python -m pytest -m live`.
- Resolve and UI behaviour is checked by hand with `docs/manual-test-checklist.md` on Windows and macOS.

## Building installers

- Windows (needs Inno Setup): `python scripts/build_windows_installer.py`
- macOS (needs Xcode tools; signs and notarises when credentials are set): `bash installer/macos/build_pkg.sh`
- Manual zip: `python scripts/build_manual_zip.py`

Output goes to `dist/`.

## Releasing

1. Bump `VERSION` in `src/rf/rf_engine/config.py` (and `pyproject.toml`).
2. Commit, then tag `vX.Y.Z`. The tag must match the version; the release workflow checks it.
3. Push the tag. GitHub Actions builds the installers and creates the release. macOS signing secrets
   live in the `release` environment.
