# Minecraft Backup Manager

A local, zero-dependency **Minecraft backup dashboard, world analyzer, and safe restore system** designed to keep your worlds backed up as compressed `.zip` archives (and optional **GitHub Releases**) instead of bloating Git history with raw `.mca` region files.

## Features
- **World Content Analyzer (`nbt_analyzer.py`)** — Pure-Python NBT parser that reads `level.dat`, `stats/*.json`, `advancements/*.json`, and region files to display playtime, Minecraft days, seed, player coordinates, XP level, inventory preview, deaths, mob kills, top mined blocks, and Overworld/Nether/End region counts.
- **Compressed Backups (`backups/`)** — Creates timestamped `.zip` archives while skipping `session.lock`, `level.dat_old`, and `*.dat_old`. Tracks lightweight metadata in `backups/manifest.json`.
- **Safe Restore** — Restores any archive into `%APPDATA%\.minecraft\saves` with an automatic pre-restore safety backup if the target world already exists.
- **Auto-Backup Scheduler** — Background thread with configurable interval (minutes) and retention policy (`max_backups`, keeping the newest N archives).
- **Backup Integrity Verification & Download** — Verify any `.zip` archive with `testzip()` or download it directly from the dashboard.
- **GitHub Releases Upload** — One-click upload of compressed backups via `gh release create` (see `scripts/upload_release.ps1`).
- **Cached World Analysis** — Caches directory scans keyed by `level.dat` mtime for fast dashboard refreshes.

## Quick Start (Windows One-Click)
Double-click **`install_and_run.bat`** — it checks Python, creates `.venv`, installs dependencies from `requirements.txt`, opens `http://127.0.0.1:8765`, and starts the server.

Or run manually:
```powershell
python server.py
```

## Headless CLI (Agent & Automation Friendly)
```powershell
python cli.py status --json
python cli.py worlds --json
python cli.py backup --source repo --world "My New World" --note "Pre-dragon"
python cli.py restore-repo --world "My New World"
python cli.py git-restore --commit 1e2efd7 --world "My New World"
python cli.py verify --archive "<file>.zip"
python cli.py config --enable-auto true --interval 30 --max-backups 10
```

## No CI / No GitHub Workflows Policy
See [`docs/NO_CI.md`](docs/NO_CI.md). **Do not add GitHub Actions workflows or CI pipelines to this repository.**

## Project Structure
- `server.py` — HTTP API server, background auto-backup scheduler, ZIP backup/restore, GitHub Release upload
- `nbt_analyzer.py` — Pure-Python NBT parser and world/ZIP analyzer
- `dashboard/` — Static web UI (`index.html`, `styles.css`, `app.js`)
- `scripts/upload_release.ps1` — CLI helper to upload `.zip` backups to GitHub Releases
- `scripts/shrink_git_history.md` — Safe guide for archiving and shrinking the legacy 1.70 GB `.git` folder
- `docs/ARCHITECTURE.md` — System design and API reference
- `.gitignore` / `.gitattributes` — Excludes Minecraft lock/temp files and large `.zip` archives from Git

## Version Info
- Minecraft Version: **1.21.5** (Vanilla, no mods)
- Existing legacy Git history (**19 commits**) is fully preserved.
