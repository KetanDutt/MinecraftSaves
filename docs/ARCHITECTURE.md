# Architecture & API Reference

See [`API.md`](API.md) for the endpoint reference and [`SECURITY.md`](SECURITY.md)
for the threat model. This document describes how the pieces fit together.

## Components

1. **`app/config.py`** — Centralized environment & path configuration
   (`MC_BACKUP_HOST` default `127.0.0.1`, `PORT` default `8765`,
   `MC_DIR_SIZE_TTL` default `30.0`, `VERSION`, paths, ignored temp files).
   Invalid numeric env values fall back to defaults instead of crashing import.
2. **`nbt_analyzer.py`** — Zero-dependency binary NBT reader supporting
   gzip-compressed and raw `level.dat` files, both classic 1.x (`region/`,
   `DIM-1/`, `DIM1/`, `stats/`, `advancements/`) and **Minecraft 26.x**
   (`dimensions/minecraft/*/region/`, `players/data/`, `players/stats/`,
   `players/advancements/`, `difficulty_settings`, `spawn` compound) layouts,
   multi-player summaries, and explored region coordinates. Hardened against
   hostile files: nesting depth ≤ 128, decompressed size ≤ 32 MiB, negative
   lengths rejected, and each zip section (level/stats/advancements) parsed in
   isolation so one corrupt entry cannot mask the others.
3. **`server.py`** — `ThreadingHTTPServer` (binds `HOST:PORT` from config)
   with:
   - `_STATE_LOCK` (`threading.RLock`-style `threading.Lock`) protecting
     `manifest.json`, `config.json`, the caches, and the job table.
   - **Atomic state writes**: `save_json` writes a temp file in the same
     directory and `os.replace`s it; unreadable state files are preserved as
     `*.corrupt` by `load_json` before defaults are returned.
   - **World cache** keyed by a cheap signature (`level.dat` mtime +
     mtime/entry-count of region, playerdata, stats, and advancements
     directories) so new region files or player saves invalidate correctly
     without re-walking hundreds of MB per refresh.
   - **ZIP cache** keyed by `(mtime_ns, size)`; **dir-size cache** with
     `MC_DIR_SIZE_TTL`.
   - **Backup jobs** (`/api/jobs/backup` + polling) used by the UI so large
     backups report progress (`files_done`/`total_files`) instead of one long
     request. Job table is pruned to the newest 50 finished jobs. Failed
     backups delete their partial archive; cloud-sync copy failures are logged
     but never fail the backup itself.
   - **Staged restores** (zip, repo-world, `git archive`): content is written
     to `.restore-staging-*` in the saves folder, verified to contain
     `level.dat`, then swapped into place — after an optional safety backup of
     the previous target. Failures leave the existing world untouched and clean
     up staging. Git restores error clearly when the world is absent from the
     commit instead of creating an empty folder.
   - **Auto-backup scheduler** thread: config is re-read each cycle with safe
     coercion/clamping; a bad config can never kill the loop. Retention keeps
     the newest N backups **by `created_at`**, not manifest position.
   - Archive/file parameters are resolved through `_resolve_direct_child`
     (direct children of `backups/` / `eaglercraft_backups/` only, suffix
     checked); restore targets through `_validate_target_name`.
   - Static dashboard files are served with `Last-Modified` +
     `Cache-Control: no-cache` (304 support), so `--reload` always picks up
     fresh UI assets.
4. **`cli.py`** — Headless CLI mirroring every API operation, `--json` output,
   non-zero exit on error. Config writes take the same state lock as the server.
5. **`dashboard/`** — Vanilla HTML/CSS/JS frontend, zero build step, zero
   external requests. Each section loads independently
   (`Promise.allSettled` over per-resource loaders), so one failing endpoint
   degrades one panel instead of blanking the page. Design system notes live
   at the top of `styles.css`.

## Storage layout

| Path | Contents |
|---|---|
| `backups/*.zip` | Compressed world backups (git-ignored; store in Releases/cloud) |
| `backups/manifest.json` | Backup index: id (= archive filename), world, source, timestamps, size, note, cloud target, GitHub release tag, embedded zip analysis |
| `backups/config.json` | Scheduler (`enabled`, `interval_minutes`, `max_backups`, `source`, `world_name`), `saves_dir`, `cloud_sync_dir` overrides |
| `eaglercraft_backups/*.zip` / `*.epk` | Web/Eaglercraft exports (git-ignored) |
| `{saves}/.restore-staging-*` | Transient restore staging; removed on success (renamed) or failure |

## Known limitations

- **No authentication by design** — loopback-only tool; see `SECURITY.md`.
- **Backups taken while Minecraft is running** skip `session.lock` but copy
  other files live; a world being actively saved may back up inconsistently.
  The UI flags locked worlds. (Lock *detection*: rename probe on Windows,
  `flock` probe on POSIX.)
- In-process caches/jobs live in memory; a server restart clears them (the
  manifest on disk is the durable index).
- Retention applies to scheduled backups only; manual backups are never pruned
  automatically.

## Extending

- **New endpoint**: add the route in `Handler.do_GET`/`do_POST`, keep JSON
  errors as `{"ok": false, "error": ...}`, validate file parameters with
  `_resolve_direct_child`, and document it in `API.md`.
- **New analyzer fields**: extend `nbt_analyzer.py`, surface through the
  existing summary dicts, and cover with a fixture in
  `tests/test_backup_manager.py`.
- **Checks are local only** (no CI — see `NO_CI.md`):
  `python -m py_compile ...`, `python -m unittest tests/test_backup_manager.py -v`,
  `node --check dashboard/app.js`.
