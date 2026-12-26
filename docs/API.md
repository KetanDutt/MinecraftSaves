# API Reference

The dashboard server (`server.py`, stdlib `ThreadingHTTPServer`) exposes a JSON API
for the web UI and operators. All endpoints are unauthenticated and intended for
localhost use — see [`SECURITY.md`](SECURITY.md) before changing the bind address.

- Base URL: `http://127.0.0.1:8765` (configurable via `MC_BACKUP_HOST` / `PORT`)
- JSON request bodies must be objects and are capped at 1 MB.
- Errors return `{"ok": false, "error": "..."}` with HTTP 400 for validation and
  runtime failures on POST endpoints; download endpoints use 403 (invalid path)
  and 404 (missing file).

## Status & worlds

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/status` | `server_version`, repo root, saves dir + detected saves dirs, Git/backups sizes (cached), auto-backup config, `cloud_sync_dir` |
| `GET` | `/api/worlds` | Analyzed live + repo worlds (`level`, `stats`, `advancements`, `regions`, `region_coords`, `locked`, `source`). Cached; invalidated when `level.dat` or region/player/stats directories change |
| `GET` | `/api/worlds/{source}/{name}/icon` | Streams the world's `icon.png` (`source` is `live` or `repo`) |

## Backups

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/backups` | Manifest entries from `backups/manifest.json`, each with `exists_locally` |
| `POST` | `/api/backups/create` | Create a compressed `.zip` backup. Body: `{source, world_name, note}`. Skips `session.lock` / `*.dat_old`; `.mca` files stored uncompressed |
| `POST` | `/api/jobs/backup` | Async variant of create. Returns `{job_id}` immediately |
| `GET` | `/api/jobs/{job_id}` | Job state: `queued`/`running` (`files_done`, `total_files`), `done` (`result`), or `error` (`error`) |
| `GET` | `/api/backups/download/{file}` | Streams a `.zip` from `backups/` (direct children only) |
| `GET` | `/api/backups/verify/{file}` | ZIP CRC check: `{valid, corrupt_entry, entry_count}` |
| `POST` | `/api/backups/restore` | Restore into Minecraft saves. Body: `{archive_file, target_name?, safety_backup?=true}`. Extracts to a staging folder and only replaces the target after `level.dat` is verified |
| `POST` | `/api/backups/delete` | Delete the archive file and its manifest entry |
| `POST` | `/api/backups/upload-release` | Upload via `gh release create`; stores the tag as `github_release` in the manifest |
| `GET` | `/api/diff?a={id}&b={id}` | Deltas between two manifest entries (playtime, days, deaths, kills, blocks mined, advancements, regions, size) |

Backup IDs are the archive filenames, e.g. `My New World__20261226-083337.zip`
(a `-2`, `-3`… suffix is added if that name already exists).

## Restore (worlds & Git)

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/worlds/restore` | Copy a repo world into Minecraft saves. Body: `{world_name, target_name?, safety_backup?=true}` |
| `GET` | `/api/git/worlds/{commit}` | World folders present in a commit |
| `GET` | `/api/git/history` | Recent commits (`hash`, `date`, `message`) |
| `POST` | `/api/git/restore` | Stream a world out of any commit via `git archive` (branch untouched). Body: `{commit_hash, world_name, target_name?, safety_backup?=true}` |

All restores are staged: data is written to `.restore-staging-*` inside the saves
folder first, verified to contain `level.dat`, and only then is any existing
target replaced — after an optional safety backup of that target. A failed or
corrupt restore leaves the existing world untouched.

## Settings & system

| Method | Path | Description |
|---|---|---|
| `POST` | `/api/autobackup` | Save scheduler config. Body: `{enabled, interval_minutes (1–1440), max_backups (0–1000; 0 = keep all), source, world_name}` |
| `POST` | `/api/settings/paths` | Save `{saves_dir?, cloud_sync_dir?}` (`saves_dir` blank = auto-detect) |
| `POST` | `/api/system/open-folder` | Open `{kind: "saves" \| "backups"}` in the OS file manager (Windows `startfile`, macOS `open`, Linux `xdg-open`) |

## Eaglercraft / web backups

| Method | Path | Description |
|---|---|---|
| `GET` | `/api/eaglercraft` | `.zip`/`.epk` pairs from `eaglercraft_backups/` with parsed metadata (engine, seed, mode, spawn, inventory), sizes, and `.epk` version |
| `GET` | `/api/eaglercraft/download/{file}` | Streams a `.zip` or `.epk` (direct children only) |

## Static dashboard

| Method | Path | Description |
|---|---|---|
| `GET` | `/` | `dashboard/index.html` |
| `GET` | `/styles.css`, `/app.js` | Dashboard assets, served with `Last-Modified` + `Cache-Control: no-cache` (conditional GET returns 304) |

## CLI parity

Every operation above is also available headlessly via `python cli.py`
(`status`, `worlds`, `backup`, `restore`, `restore-repo`, `git-restore`,
`verify`, `backups`, `diff`, `config`, `upload-release`), with `--json` for
machine-readable output. Run `python cli.py --help` for details.
