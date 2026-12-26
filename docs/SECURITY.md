# Security Model

Minecraft Saves Backup Manager is a **local, single-user tool**. Its security
model is built around that assumption; please read this before exposing it to
anyone else.

## Trust boundary

- The server binds to `127.0.0.1` by default (`MC_BACKUP_HOST`). There is **no
  authentication or authorization** on any endpoint, including destructive ones
  (restore, delete, upload-release).
- Any process or user that can reach the port can call every API. Binding to
  `0.0.0.0` (or any non-loopback interface) exposes backup/restore/delete to
  your whole network. **Do not port-forward or expose this dashboard to the
  internet.** If you must use it remotely, put it behind an authenticated
  reverse proxy / VPN on a trusted network only.

## What the code protects against

- **Path traversal** — backup/world/file operations resolve paths and require
  containment. Archive downloads, deletes, restores, verifies, and uploads only
  accept direct-child `.zip` files in `backups/` (`.zip`/`.epk` for Eaglercraft);
  names like `../manifest.json` or `sub/dir.zip` are rejected.
- **Zip/tar slip** — restore extraction rejects absolute paths, Windows drive
  paths (`C:\…`), and any `..` segment. Extraction happens in a staging folder
  inside the saves directory; the existing world is only replaced after the
  staged copy is verified to contain `level.dat` (and after an optional safety
  backup). A corrupt archive therefore cannot delete your current world.
- **Target-name escapes** — restore target names reject path separators, NUL
  bytes, `.`, and `..`.
- **Command injection** — all subprocess calls (`git`, `gh`, folder openers)
  use argv arrays without a shell. Commit hashes are restricted to hex;
  `git archive` pathspecs are passed after `--`.
- **Resource exhaustion (local)** — JSON request bodies are capped at 1 MB and
  must be objects. The NBT parser caps nesting depth (128) and decompressed
  `level.dat` size (32 MiB), and rejects negative array/list lengths.
- **State corruption** — `manifest.json` / `config.json` writes are atomic
  (temp file + `os.replace`) under a lock. If a state file is found unreadable,
  it is preserved as `*.corrupt` next to the original before defaults are used,
  so a later save does not silently destroy the only copy.

## Residual risks (accepted, by design)

- **Backing up a world while Minecraft is running** copies files live (the lock
  file itself is skipped). A mid-write region file can produce an inconsistent
  backup; the UI flags worlds that are open in Minecraft. Prefer pausing or
  closing the game for critical backups.
- `--reload` auto-restart and the scheduler run in the same process; whoever
  can write `server.py` already owns the machine account, so no extra boundary
  is claimed there.
- Downloads/uploads are driven by your own `gh` CLI authentication; release
  assets are as public/private as your GitHub repository settings.

## Reporting

This is a personal project. If you find a security issue, open a GitHub issue
**without** attaching world saves, manifests, or config files (they contain
local paths and play data).
