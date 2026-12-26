# Minecraft Saves Backup Manager

A local, zero-dependency **Minecraft backup dashboard, CLI, NBT world analyzer, and safe restore system** supporting **Minecraft 1.x**, **Minecraft 26.x (`26.4.1`)**, **TLauncher**, and **Eaglercraft / Web (`lemon-web.net` `.epk` & `.zip`)**.

## Quick Start (Windows One-Click)
Double-click **`install_and_run.bat`** — it locates your Windows Python (`py -3`), creates `.venv`, installs dependencies (if any), opens `http://127.0.0.1:8765`, and starts the server with `--reload` auto-restart.

## Quick Start (Manual, any OS)
```bash
python3 server.py            # serves http://127.0.0.1:8765
# optional: MC_BACKUP_HOST=0.0.0.0 PORT=9000 python3 server.py --reload
```

## Configuration
Environment variables (see `app/config.py`):

| Variable | Default | Purpose |
|---|---|---|
| `MC_BACKUP_HOST` | `127.0.0.1` | Bind address. Loopback-only by default — see [`docs/SECURITY.md`](docs/SECURITY.md) before changing |
| `PORT` | `8765` | Dashboard port |
| `MC_DIR_SIZE_TTL` | `30.0` | Seconds to cache directory-size calculations |

Runtime settings (auto-backup schedule, custom saves path, cloud sync folder)
are editable in the dashboard's **Overview** tab and stored in `backups/config.json`.

## Features
- **World Content Analyzer (`nbt_analyzer.py`)** — Pure-Python NBT parser supporting both classic 1.x (`level.dat` `Player`, `region/`, `DIM-1/`, `DIM1/`, `stats/`, `advancements/`) and **Minecraft 26.x** (`players/data/*.dat`, `dimensions/minecraft/*/region/`, `players/stats/`, `players/advancements/`, `difficulty_settings`, `spawn` compound) plus **Eaglercraft 1.8.x** (`RandomSeed`, `eaglerVersionSerial`). Hardened against corrupt/hostile files (depth/size/length limits, per-section failure isolation).
- **Eaglercraft / Web Backups (`eaglercraft_backups/`)** — Detects `.epk` (`ver2.0`) and `.zip` pairs, parses world/player/inventory metadata, caches ZIP scans, and provides one-click **Download `.zip`** and **Download `.epk`** buttons.
- **Compressed Backups (`backups/`)** — Uses `ZIP_STORED` for already-compressed `*.mca` files and `compresslevel=1` for other files, skips `session.lock` / `*.dat_old`, and tracks metadata in `backups/manifest.json`. Names never collide (same-second backups get `-2`, `-3`… suffixes), failed backups clean up their partial archive, and UI backups run as pollable jobs with live progress.
- **World Diff** — Compare any two backups side-by-side in the **Backups** tab or via `python cli.py diff`.
- **Safe Restore** — Restore from repo world folders, compressed `.zip` archives, or any legacy Git commit via streaming `git archive` (without switching branches). Every restore is **staged and verified first** (`level.dat` must be present), and only then replaces the target — after an optional automatic safety backup — so a corrupt archive can never delete your current world.
- **Auto-Backup Scheduler & Cloud Sync Hook** — Background scheduler with configurable interval, retention (`max_backups`, newest by date), custom TLauncher/Minecraft saves path, and optional post-backup copy to Google Drive / OneDrive.
- **Headless CLI (`cli.py`)** — Agent-friendly CLI with `--json` output covering all dashboard operations.
- **GitHub Releases Upload** — One-click upload via `gh release create` (`scripts/upload_release.ps1`).
- **Dark-Mode Liquid Glass UI** — Floating scroll-reactive glass header (bottom tab bar on mobile), sliding segmented tabs with keyboard support, SVG Overworld region heatmaps as the signature visual, in-page focus-trapped glass modals, progressive per-section loading, and a single glass toast system (no CDN dependencies).

## CLI Examples
```powershell
python cli.py --json status
python cli.py --json worlds
python cli.py backup --source repo --world "My New World" --note "Snapshot"
python cli.py restore --archive "<file>.zip" --target "My New World"
python cli.py git-restore --commit 1e2efd7 --world "My New World"
python cli.py verify --archive "<file>.zip"
python cli.py diff --a "<id1>" --b "<id2>" --json
python cli.py config --enable-auto true --interval 30 --max-backups 10
```

## Project Structure
- `app/config.py` — Centralized environment and directory config (`MC_BACKUP_HOST`, `PORT`, `MC_DIR_SIZE_TTL`)
- `server.py` — `ThreadingHTTPServer` API, caching, backup jobs, staged restore, auto-backup scheduler, and `--reload` watcher
- `nbt_analyzer.py` — Pure-Python NBT parser & analyzer (1.x, 26.x, Eaglercraft)
- `cli.py` — Headless CLI for automation & AI agents
- `dashboard/` — Dark-mode web UI (`index.html`, `styles.css`, `app.js`)
- `docs/` — [`ARCHITECTURE.md`](docs/ARCHITECTURE.md), [`API.md`](docs/API.md), [`SECURITY.md`](docs/SECURITY.md), [`NO_CI.md`](docs/NO_CI.md)
- `scripts/` — `upload_release.ps1` and `shrink_git_history.md`
- `tests/` — `test_backup_manager.py` (stdlib `unittest`, no server needed)
- `install_and_run.bat` — Windows one-click setup & launcher

## Troubleshooting
- **"Could not bind … Is the dashboard already running?"** — another instance owns the port. Close it or start with a different `PORT=9000`. `install_and_run.bat` opens the matching URL when `PORT` is set.
- **Saves folder shows "Not found"** — set your Minecraft/TLauncher saves path in **Overview → Auto-backup schedule & paths**, or run Minecraft once so the default saves folder exists.
- **Backup seems stuck** — the UI polls the backup job and shows file progress; very large worlds can take minutes. If it reports a timeout after 30 minutes, check the **Backups** tab / `backups/` folder — the job may still finish server-side.
- **Upload to GitHub Releases fails** — install the [GitHub CLI](https://cli.github.com/), run `gh auth login`, and retry. The exact `gh` error is shown in the toast.
- **A world shows "Open in Minecraft"** — close the game (or let it autosave and quit) before backing up so files aren't copied mid-write.

## Local Checks
```powershell
python -m py_compile app/config.py nbt_analyzer.py server.py cli.py
python -m unittest tests/test_backup_manager.py -v
node --check dashboard/app.js
```

## No CI / No GitHub Workflows Policy
See [`docs/NO_CI.md`](docs/NO_CI.md). **Do not add GitHub Actions workflows or CI pipelines to this repository.**
