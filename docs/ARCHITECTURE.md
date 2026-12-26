# Architecture & API Reference

## Components
1. **`app/config.py`** — Centralized environment & path configuration (`MC_BACKUP_HOST`, `PORT`, `MC_DIR_SIZE_TTL`, paths, ignored temp files).
2. **`nbt_analyzer.py`** — Zero-dependency binary NBT reader supporting gzip-compressed and raw `level.dat` files, both classic 1.x (`region/`, `DIM-1/`, `DIM1/`, `stats/`, `advancements/`) and **Minecraft 26.x** (`dimensions/minecraft/*/region/`, `players/stats/`, `players/advancements/`) layouts, multi-player summaries, and explored region coordinates.
3. **`server.py`** — `ThreadingHTTPServer` bound to `127.0.0.1:8765` (configurable via `PORT` env var) with:
   - `_STATE_LOCK` (`threading.Lock`) protecting concurrent reads/writes to `manifest.json`, `config.json`, and `_WORLD_CACHE`.
   - `_WORLD_CACHE` keyed by `(resolved_path, level.dat mtime)` to avoid re-scanning hundreds of MB of `.mca` files on every refresh.
   - Daemon auto-backup loop honoring `interval_minutes` and `max_backups` retention.
3. **`dashboard/`** — Vanilla HTML/CSS/JS frontend with zero build step.

## API Endpoints
| Method | Path | Description |
|---|---|---|
| `GET` | `/api/status` | Repo/backup sizes, Minecraft saves path, auto-backup config |
| `GET` | `/api/worlds` | Analyzed live & repo worlds (cached) |
| `GET` | `/api/worlds/:source/:name/icon` | Serves the world's `icon.png` |
| `GET` | `/api/backups` | Lists backups from `backups/manifest.json` |
| `GET` | `/api/backups/download/:file` | Streams the `.zip` archive |
| `GET` | `/api/backups/verify/:file` | Runs ZIP CRC integrity check (`testzip()`) |
| `GET` | `/api/git/history` | Recent legacy Git commits |
| `POST` | `/api/backups/create` | Creates a compressed `.zip` backup and updates manifest |
| `POST` | `/api/backups/restore` | Safely extracts a backup into Minecraft `saves/` |
| `POST` | `/api/backups/delete` | Removes a backup archive and manifest entry |
| `POST` | `/api/backups/upload-release` | Uploads an archive to GitHub Releases via `gh` CLI |
| `POST` | `/api/autobackup` | Saves auto-backup schedule and retention settings |

## Security Notes
- Server binds to `127.0.0.1` only.
- All file paths (`resolve_world_path`, `restore_backup`, `delete`, `download`, `verify`, `upload-release`) validate containment with `Path.resolve().relative_to(...)` to prevent path traversal.
- ZIP extraction strips top-level prefix and rejects absolute paths or `..` segments.
