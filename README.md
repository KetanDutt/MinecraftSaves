# Minecraft Saves Backup Manager

A local, zero-dependency **Minecraft backup dashboard, CLI, NBT world analyzer, and safe restore system** supporting **Minecraft 1.x**, **Minecraft 26.x (`26.4.1`)**, **TLauncher**, and **Eaglercraft / Web (`lemon-web.net` `.epk` & `.zip`)**.

## Quick Start (Windows One-Click)
Double-click **`install_and_run.bat`** — it locates your Windows Python (`py -3`), creates `.venv`, installs dependencies (if any), opens `http://127.0.0.1:8765`, and starts the server with `--reload` auto-restart.

## Features
- **World Content Analyzer (`nbt_analyzer.py`)** — Pure-Python NBT parser supporting both classic 1.x (`level.dat` `Player`, `region/`, `DIM-1/`, `DIM1/`, `stats/`, `advancements/`) and **Minecraft 26.x** (`players/data/*.dat`, `dimensions/minecraft/*/region/`, `players/stats/`, `players/advancements/`, `difficulty_settings`, `spawn` compound) plus **Eaglercraft 1.8.x** (`RandomSeed`, `eaglerVersionSerial`).
- **Eaglercraft / Web Backups (`eaglercraft_backups/`)** — Detects `.epk` (`ver2.0`) and `.zip` pairs, parses world/player/inventory metadata, caches ZIP scans, and provides one-click **Download `.zip`** and **Download `.epk`** buttons.
- **Compressed Backups (`backups/`)** — Uses `ZIP_STORED` for already-compressed `*.mca` files and `compresslevel=1` for other files, skips `session.lock` / `*.dat_old`, and tracks metadata in `backups/manifest.json`.
- **World Diff** — Compare any two backups side-by-side in the **Backups** tab or via `python cli.py diff`.
- **Safe Restore** — Restore from repo world folders, compressed `.zip` archives (with automatic pre-restore safety backup), or any legacy Git commit via streaming `git archive` (without switching branches).
- **Auto-Backup Scheduler & Cloud Sync Hook** — Background scheduler with configurable interval, retention (`max_backups`), custom TLauncher/Minecraft saves path, and optional post-backup copy to Google Drive / OneDrive.
- **Headless CLI (`cli.py`)** — Agent-friendly CLI with `--json` output covering all dashboard operations.
- **GitHub Releases Upload** — One-click upload via `gh release create` (`scripts/upload_release.ps1`).
- **Dark-Mode Liquid Glass UI** — Floating scroll-reactive glass header (bottom tab bar on mobile), sliding segmented tabs with keyboard support, SVG Overworld region heatmaps as the signature visual, in-page focus-trapped glass modals, and a single glass toast system (no CDN dependencies).

## CLI Examples
```powershell
python cli.py --json status
python cli.py --json worlds
python cli.py backup --source repo --world "My New World" --note "Snapshot"
python cli.py verify --archive "<file>.zip"
python cli.py diff --a "<id1>" --b "<id2>" --json
python cli.py git-restore --commit 1e2efd7 --world "My New World"
python cli.py config --enable-auto true --interval 30 --max-backups 10
```

## Project Structure
- `app/config.py` — Centralized environment and directory config (`MC_BACKUP_HOST`, `PORT`, `MC_DIR_SIZE_TTL`)
- `server.py` — `ThreadingHTTPServer` API, caching, auto-backup scheduler, and `--reload` watcher
- `nbt_analyzer.py` — Pure-Python NBT parser & analyzer (1.x, 26.x, Eaglercraft)
- `cli.py` — Headless CLI for automation & AI agents
- `dashboard/` — Dark-mode web UI (`index.html`, `styles.css`, `app.js`)
- `scripts/` — `upload_release.ps1` and `shrink_git_history.md`
- `docs/` — `ARCHITECTURE.md` and `NO_CI.md`
- `tests/` — `test_backup_manager.py` (stdlib `unittest`)
- `install_and_run.bat` — Windows one-click setup & launcher

## Local Checks
```powershell
python -m py_compile app/config.py nbt_analyzer.py server.py cli.py
python -m unittest tests/test_backup_manager.py -v
```

## No CI / No GitHub Workflows Policy
See [`docs/NO_CI.md`](docs/NO_CI.md). **Do not add GitHub Actions workflows or CI pipelines to this repository.**
