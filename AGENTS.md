## Cursor Cloud specific instructions

Live RimWorld 1.5 + RIMAPI cannot run in this Linux VM. `python -m rimplayer doctor` and `probe` report the game unreachable; that is expected. Do not write an isolated `ModsConfig.xml` into a user RimWorld profile.

The controller is the Python package in `src/rimplayer` (`python -m rimplayer`). The spectator UI is `dashboard/`. Standard install, lint, and run commands are in `README.md` and `dashboard/README.md`.

Non-obvious caveats:

- Pytest collection imports `openai` (`tests/unit/test_council_closeout.py`). `pip install -e ".[dev]"` is not enough; the startup update installs `.[dev,openai]`. `needle` and `rag` extras stay optional (RAG tests skip without ONNX).
- Use the repo venv (`.venv`). `python -m ruff check src tests` is the clean product lint. `ruff check .` also lints `scripts/hierarchy_sim` and currently fails there. `mypy src/rimplayer` reports Windows `winreg`/`ctypes` plus optional `numpy`/`tokenizers`/`PIL` imports when run on Linux.
- `pytest -q` is the suite (live markers stay opt-in). On a fresh Linux checkout, a few tests still fail because they assume Windows process launch (`WinError 740`) or gitignored files under `artifacts/`.
- Dev UI: from `dashboard/`, `npm run dev` (Vite proxies `/api` and `/ws` to `127.0.0.1:8787`). The API is `python -m rimplayer dashboard` from the repo root (binds `127.0.0.1:8787` only). Vite has no data until that process is up. `npm run build` is only needed when the Python process should serve `dashboard/dist` itself.
- `.env.example` is a Windows profile. On Linux, `RIMWORLD_SAVEDATA_DIR=runtime\rimworld_data` is one path segment that contains a backslash (`runtime\rimworld_data`), and `RIMWORLD_EXECUTABLE` points at `D:\Games\RimWorld\RimWorldWin64.exe`, so `doctor` exits 2 before it probes RIMAPI. The ledger default without that file is `runtime/data/rimplayer.sqlite3` (SQLite file, not a server).
- `python scripts/check_project_state.py` currently fails on blocker `B-HIERARCHY-STAMP` (`STATUS` `RESOLVED` is not in the canonical set). That check is independent of the venv.
