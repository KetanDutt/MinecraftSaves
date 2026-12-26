"""Zero-dependency Minecraft Backup Manager backend and web dashboard server."""

from __future__ import annotations

import io
import json
import logging
import mimetypes
import os
import shutil
import subprocess
import sys
import tarfile
import threading
import time
import urllib.parse
import uuid
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import Any

from app.config import (
    BACKUPS_DIR,
    CONFIG_PATH,
    DASHBOARD_DIR,
    DIR_SIZE_TTL as _DIR_SIZE_TTL,
    EAGLERCRAFT_DIR,
    HOST,
    IGNORED_FILES,
    IGNORED_SUFFIXES,
    MANIFEST_PATH,
    PORT,
    REPO_ROOT,
)
from nbt_analyzer import analyze_world_dir, analyze_world_zip

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(message)s")
log = logging.getLogger("mc-backup")

_STATE_LOCK = threading.Lock()
_WORLD_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_ZIP_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_DIR_SIZE_CACHE: dict[str, tuple[float, float]] = {}
_JOBS: dict[str, dict[str, Any]] = {}


def get_cached_zip_analysis(path: Path) -> dict[str, Any]:
    """Cache ZIP metadata analysis keyed by file mtime."""
    try:
        mtime = path.stat().st_mtime
    except OSError:
        mtime = 0.0
    key = str(path.resolve())
    with _STATE_LOCK:
        cached = _ZIP_CACHE.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    analysis = analyze_world_zip(path)
    with _STATE_LOCK:
        _ZIP_CACHE[key] = (mtime, analysis)
    return analysis


def get_cached_dir_size_mb(path: Path, force: bool = False) -> float:
    key = str(path.resolve()) if path.exists() else str(path)
    now = time.monotonic()
    with _STATE_LOCK:
        cached = _DIR_SIZE_CACHE.get(key)
        if not force and cached and (now - cached[0]) < _DIR_SIZE_TTL:
            return cached[1]
    val = get_dir_size_mb(path)
    with _STATE_LOCK:
        _DIR_SIZE_CACHE[key] = (now, val)
    return val


def is_world_locked(world_path: Path) -> bool:
    """Return True if session.lock appears to be held by a running Minecraft process."""
    lock_file = world_path / "session.lock"
    if not lock_file.is_file():
        return False
    try:
        # On Windows, Minecraft holds an exclusive/write lock preventing rename or exclusive open
        tmp_name = lock_file.with_suffix(".lock.check")
        os.rename(lock_file, tmp_name)
        os.rename(tmp_name, lock_file)
        return False
    except OSError:
        return True


def list_worlds_in_commit(commit_hash: str) -> list[str]:
    if not commit_hash or not all(c in "0123456789abcdefABCDEF" for c in commit_hash):
        return []
    try:
        out = subprocess.check_output(
            ["git", "ls-tree", "-d", "--name-only", commit_hash],
            cwd=str(REPO_ROOT),
            text=True,
            stderr=subprocess.DEVNULL,
        )
        ignore = {"dashboard", "docs", "scripts", "backups", ".github", "tests"}
        return [name.strip() for name in out.splitlines() if name.strip() and name.strip() not in ignore]
    except Exception:
        return []


def diff_backups(id_a: str, id_b: str) -> dict[str, Any]:
    """Compare two backup manifest entries side-by-side."""
    manifest = load_json(MANIFEST_PATH, [])
    by_id = {m.get("id"): m for m in manifest}
    a = by_id.get(id_a)
    b = by_id.get(id_b)
    if not a or not b:
        raise FileNotFoundError("One or both backup IDs not found in manifest")

    st_a = (a.get("analysis") or {}).get("stats") or {}
    st_b = (b.get("analysis") or {}).get("stats") or {}
    lv_a = (a.get("analysis") or {}).get("level") or {}
    lv_b = (b.get("analysis") or {}).get("level") or {}
    reg_a = (a.get("analysis") or {}).get("regions") or {}
    reg_b = (b.get("analysis") or {}).get("regions") or {}
    adv_a = (a.get("analysis") or {}).get("advancements") or {}
    adv_b = (b.get("analysis") or {}).get("advancements") or {}

    return {
        "a": {"id": a["id"], "world_name": a.get("world_name"), "created_at": a.get("created_at"), "size_mb": a.get("archive_size_mb")},
        "b": {"id": b["id"], "world_name": b.get("world_name"), "created_at": b.get("created_at"), "size_mb": b.get("archive_size_mb")},
        "deltas": {
            "play_time_ticks": (st_b.get("play_time_ticks", 0) or 0) - (st_a.get("play_time_ticks", 0) or 0),
            "minecraft_days": (lv_b.get("minecraft_days", 0) or 0) - (lv_a.get("minecraft_days", 0) or 0),
            "deaths": (st_b.get("deaths", 0) or 0) - (st_a.get("deaths", 0) or 0),
            "mob_kills": (st_b.get("mob_kills", 0) or 0) - (st_a.get("mob_kills", 0) or 0),
            "blocks_mined": (st_b.get("blocks_mined_total", 0) or 0) - (st_a.get("blocks_mined_total", 0) or 0),
            "advancements": (adv_b.get("completed_count", 0) or 0) - (adv_a.get("completed_count", 0) or 0),
            "regions_overworld": (reg_b.get("overworld", 0) or 0) - (reg_a.get("overworld", 0) or 0),
            "regions_nether": (reg_b.get("nether", 0) or 0) - (reg_a.get("nether", 0) or 0),
            "regions_end": (reg_b.get("end", 0) or 0) - (reg_a.get("end", 0) or 0),
            "size_mb": round((b.get("archive_size_mb", 0) or 0) - (a.get("archive_size_mb", 0) or 0), 2),
        },
    }


def detect_saves_dirs() -> list[dict[str, Any]]:
    """Detect standard Minecraft and TLauncher saves directories on Windows/macOS/Linux."""
    candidates: list[tuple[str, Path]] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        mc_root = Path(appdata) / ".minecraft"
        candidates.append(("Minecraft / TLauncher (default)", mc_root / "saves"))
        candidates.append(("TLauncher (.tlauncher)", Path(appdata) / ".tlauncher" / "saves"))
        versions_dir = mc_root / "versions"
        if versions_dir.is_dir():
            for v in sorted(versions_dir.iterdir()):
                if v.is_dir() and (v / "saves").is_dir():
                    candidates.append((f"TLauncher ({v.name})", v / "saves"))
    else:
        candidates.append(("Minecraft (default)", Path.home() / ".minecraft" / "saves"))

    found: list[dict[str, Any]] = []
    seen: set[str] = set()
    for label, p in candidates:
        key = str(p.resolve()) if p.exists() else str(p)
        if key in seen:
            continue
        seen.add(key)
        world_count = 0
        if p.is_dir():
            world_count = sum(1 for e in p.iterdir() if e.is_dir() and (e / "level.dat").is_file())
        if p.is_dir() or len(found) == 0:
            found.append({"label": label, "path": str(p), "exists": p.is_dir(), "world_count": world_count})
    return found


def get_mc_saves_dir() -> Path:
    cfg = load_json(CONFIG_PATH, {})
    custom = cfg.get("saves_dir")
    if custom:
        return Path(custom)
    detected = detect_saves_dirs()
    for d in detected:
        if d["exists"] and d["world_count"] > 0:
            return Path(d["path"])
    appdata = os.environ.get("APPDATA")
    if appdata:
        return Path(appdata) / ".minecraft" / "saves"
    return Path.home() / ".minecraft" / "saves"


def load_json(path: Path, default: Any) -> Any:
    if path.is_file():
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return default
    return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2), encoding="utf-8")


def get_dir_size_mb(path: Path) -> float:
    if not path.exists():
        return 0.0
    total = 0
    for root, _dirs, files in os.walk(path):
        for f in files:
            try:
                total += (Path(root) / f).stat().st_size
            except OSError:
                pass
    return round(total / (1024 * 1024), 2)


def list_repo_worlds() -> list[Path]:
    worlds: list[Path] = []
    for entry in REPO_ROOT.iterdir():
        if entry.is_dir() and (entry / "level.dat").is_file():
            worlds.append(entry)
    return sorted(worlds, key=lambda p: p.name.lower())


def list_live_worlds() -> list[Path]:
    saves_dir = get_mc_saves_dir()
    if not saves_dir.is_dir():
        return []
    worlds: list[Path] = []
    for entry in saves_dir.iterdir():
        if entry.is_dir() and (entry / "level.dat").is_file():
            worlds.append(entry)
    return sorted(worlds, key=lambda p: p.name.lower())


def resolve_world_path(source: str, name: str) -> Path | None:
    if source == "live":
        base = get_mc_saves_dir()
    elif source == "repo":
        base = REPO_ROOT
    else:
        return None
    candidate = (base / name).resolve()
    try:
        candidate.relative_to(base.resolve())
    except ValueError:
        return None
    if candidate.is_dir() and (candidate / "level.dat").is_file():
        return candidate
    return None


def create_backup(source: str, world_name: str, note: str = "", job_id: str | None = None) -> dict[str, Any]:
    world_path = resolve_world_path(source, world_name)
    if world_path is None:
        raise FileNotFoundError(f"World not found: {source}/{world_name}")

    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    safe_name = "".join(c if c.isalnum() or c in ("-", "_", " ") else "_" for c in world_name).strip()
    archive_name = f"{safe_name}__{ts}.zip"
    archive_path = BACKUPS_DIR / archive_name

    file_list: list[Path] = []
    skipped = 0
    for root, _dirs, files in os.walk(world_path):
        for fname in files:
            if fname in IGNORED_FILES or fname.endswith(IGNORED_SUFFIXES):
                skipped += 1
                continue
            file_list.append(Path(root) / fname)

    total = len(file_list)
    if job_id:
        with _STATE_LOCK:
            _JOBS[job_id] = {"status": "running", "files_done": 0, "total_files": total, "error": None, "result": None}

    # .mca region files are already zlib-compressed by Minecraft, so store them without re-compressing
    with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
        for idx, fpath in enumerate(file_list, start=1):
            arcname = f"{world_name}/{fpath.relative_to(world_path).as_posix()}"
            comp = zipfile.ZIP_STORED if fpath.suffix.lower() == ".mca" else zipfile.ZIP_DEFLATED
            zf.write(fpath, arcname, compress_type=comp)
            if job_id and (idx % 10 == 0 or idx == total):
                with _STATE_LOCK:
                    _JOBS[job_id]["files_done"] = idx

    # Optional post-backup cloud sync copy hook
    cfg = load_json(CONFIG_PATH, {})
    cloud_dir_str = (cfg.get("cloud_sync_dir") or "").strip()
    cloud_synced_to = None
    if cloud_dir_str:
        cloud_dir = Path(cloud_dir_str)
        if cloud_dir.is_dir():
            dest_zip = cloud_dir / archive_name
            shutil.copy2(archive_path, dest_zip)
            cloud_synced_to = str(dest_zip)

    analysis = analyze_world_zip(archive_path)
    entry = {
        "id": archive_name,
        "world_name": world_name,
        "source": source,
        "created_at": datetime.now(timezone.utc).isoformat(),
        "note": note,
        "archive_file": archive_name,
        "archive_size_mb": round(archive_path.stat().st_size / (1024 * 1024), 2),
        "skipped_temp_files": skipped,
        "cloud_synced_to": cloud_synced_to,
        "github_release": None,
        "analysis": analysis,
    }

    with _STATE_LOCK:
        manifest = load_json(MANIFEST_PATH, [])
        manifest.insert(0, entry)
        save_json(MANIFEST_PATH, manifest)
        _DIR_SIZE_CACHE.pop(str(BACKUPS_DIR.resolve()), None)
        if job_id:
            _JOBS[job_id]["status"] = "done"
            _JOBS[job_id]["result"] = entry
    return entry


def restore_backup(archive_file: str, target_name: str | None = None, safety_backup: bool = True) -> dict[str, Any]:
    archive_path = (BACKUPS_DIR / archive_file).resolve()
    try:
        archive_path.relative_to(BACKUPS_DIR.resolve())
    except ValueError as exc:
        raise ValueError("Invalid archive path") from exc
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_file}")

    saves_dir = get_mc_saves_dir()
    saves_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(archive_path, "r") as zf:
        names = zf.namelist()
        if not names:
            raise ValueError("Backup archive is empty")
        top_prefix = names[0].split("/")[0]
        dest_name = (target_name or top_prefix).strip()
        if not dest_name or any(sep in dest_name for sep in ("/", "\\", "..")):
            raise ValueError("Invalid target world name")

        dest_dir = saves_dir / dest_name
        pre_backup_id = None
        if dest_dir.exists():
            if safety_backup and (dest_dir / "level.dat").is_file():
                pre = create_backup("live", dest_name, note=f"Auto safety backup before restoring {archive_file}")
                pre_backup_id = pre["id"]
            shutil.rmtree(dest_dir)

        dest_dir.mkdir(parents=True, exist_ok=True)
        for member in zf.infolist():
            rel = member.filename.replace("\\", "/")
            if rel.startswith(top_prefix + "/"):
                rel = rel[len(top_prefix) + 1:]
            if not rel or rel.startswith("/") or ".." in Path(rel).parts:
                continue
            target_path = dest_dir / rel
            if member.is_dir():
                target_path.mkdir(parents=True, exist_ok=True)
            else:
                target_path.parent.mkdir(parents=True, exist_ok=True)
                with zf.open(member) as src, open(target_path, "wb") as dst:
                    shutil.copyfileobj(src, dst)

    return {
        "restored_to": str(dest_dir),
        "world_name": dest_name,
        "safety_backup": pre_backup_id,
    }


def get_cached_world_analysis(path: Path) -> dict[str, Any]:
    """Cache expensive directory walks keyed by level.dat mtime."""
    level_dat = path / "level.dat"
    try:
        mtime = level_dat.stat().st_mtime if level_dat.is_file() else 0.0
    except OSError:
        mtime = 0.0
    key = str(path.resolve())
    with _STATE_LOCK:
        cached = _WORLD_CACHE.get(key)
        if cached and cached[0] == mtime:
            return cached[1]
    analysis = analyze_world_dir(path)
    with _STATE_LOCK:
        _WORLD_CACHE[key] = (mtime, analysis)
    return analysis


def apply_retention(world_name: str, max_backups: int) -> int:
    """Keep only the newest `max_backups` archives for a world (0 = unlimited)."""
    if max_backups <= 0:
        return 0
    with _STATE_LOCK:
        manifest = load_json(MANIFEST_PATH, [])
        matching = [m for m in manifest if m.get("world_name") == world_name]
        to_remove = matching[max_backups:]
        removed_ids = set()
        for item in to_remove:
            af = item.get("archive_file", "")
            ap = (BACKUPS_DIR / af).resolve()
            try:
                ap.relative_to(BACKUPS_DIR.resolve())
                if ap.is_file():
                    ap.unlink()
            except Exception:
                pass
            removed_ids.add(item.get("id"))
        if removed_ids:
            manifest = [m for m in manifest if m.get("id") not in removed_ids]
            save_json(MANIFEST_PATH, manifest)
        return len(removed_ids)


def upload_to_github_release(archive_file: str) -> dict[str, Any]:
    archive_path = (BACKUPS_DIR / archive_file).resolve()
    archive_path.relative_to(BACKUPS_DIR.resolve())
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_file}")
    tag = "backup-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    subprocess.run(
        [
            "gh", "release", "create", tag, str(archive_path),
            "--title", f"Minecraft Backup {tag}",
            "--notes", f"Compressed backup: `{archive_file}`",
        ],
        cwd=str(REPO_ROOT),
        check=True,
        capture_output=True,
        text=True,
    )
    with _STATE_LOCK:
        manifest = load_json(MANIFEST_PATH, [])
        for item in manifest:
            if item.get("archive_file") == archive_file:
                item["github_release"] = tag
                break
        save_json(MANIFEST_PATH, manifest)
    return {"tag": tag}


def verify_backup(archive_file: str) -> dict[str, Any]:
    archive_path = (BACKUPS_DIR / archive_file).resolve()
    archive_path.relative_to(BACKUPS_DIR.resolve())
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_file}")
    with zipfile.ZipFile(archive_path, "r") as zf:
        bad = zf.testzip()
        return {"valid": bad is None, "corrupt_entry": bad, "entry_count": len(zf.namelist())}


def get_git_history(limit: int = 20) -> list[dict[str, str]]:
    try:
        out = subprocess.check_output(
            ["git", "log", f"-n{limit}", "--pretty=format:%h|%ad|%s", "--date=short"],
            cwd=str(REPO_ROOT),
            text=True,
            stderr=subprocess.DEVNULL,
        )
        rows = []
        for line in out.strip().splitlines():
            parts = line.split("|", 2)
            if len(parts) == 3:
                rows.append({"hash": parts[0], "date": parts[1], "message": parts[2]})
        return rows
    except Exception:
        return []


def restore_repo_world(world_name: str, target_name: str | None = None, safety_backup: bool = True) -> dict[str, Any]:
    """Copy a world folder from the repo into Minecraft saves with optional safety backup."""
    world_path = resolve_world_path("repo", world_name)
    if world_path is None:
        raise FileNotFoundError(f"Repo world not found: {world_name}")

    dest_name = (target_name or world_name).strip()
    if not dest_name or any(sep in dest_name for sep in ("/", "\\", "..")):
        raise ValueError("Invalid target folder name")

    saves_dir = get_mc_saves_dir()
    saves_dir.mkdir(parents=True, exist_ok=True)
    dest_dir = saves_dir / dest_name
    pre_backup_id = None
    if dest_dir.exists():
        if safety_backup and (dest_dir / "level.dat").is_file():
            pre = create_backup("live", dest_name, note=f"Auto safety backup before restoring repo world {world_name}")
            pre_backup_id = pre["id"]
        shutil.rmtree(dest_dir)

    shutil.copytree(
        world_path,
        dest_dir,
        ignore=shutil.ignore_patterns("session.lock", "level.dat_old", "*.dat_old"),
    )
    return {"restored_to": str(dest_dir), "world_name": dest_name, "safety_backup": pre_backup_id}


def restore_from_git_commit(commit_hash: str, world_name: str, target_name: str | None = None) -> dict[str, Any]:
    """Stream a world folder from an old Git commit into Minecraft saves without changing HEAD."""
    if not commit_hash or not all(c in "0123456789abcdefABCDEF" for c in commit_hash):
        raise ValueError("Invalid commit hash")
    dest_name = (target_name or f"{world_name} ({commit_hash})").strip()
    if not dest_name or any(sep in dest_name for sep in ("/", "\\", "..")):
        raise ValueError("Invalid target folder name")

    saves_dir = get_mc_saves_dir()
    saves_dir.mkdir(parents=True, exist_ok=True)
    dest_dir = saves_dir / dest_name
    if dest_dir.exists():
        shutil.rmtree(dest_dir)
    dest_dir.mkdir(parents=True, exist_ok=True)

    proc = subprocess.Popen(
        ["git", "archive", "--format=tar", commit_hash, "--", world_name],
        cwd=str(REPO_ROOT),
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
    )
    assert proc.stdout is not None
    prefix = f"{world_name}/"
    with tarfile.open(fileobj=proc.stdout, mode="r|") as tf:
        for member in tf:
            rel = member.name.replace("\\", "/")
            if rel.startswith(prefix):
                rel = rel[len(prefix):]
            if not rel or rel.startswith("/") or ".." in Path(rel).parts:
                continue
            target_path = dest_dir / rel
            if member.isdir():
                target_path.mkdir(parents=True, exist_ok=True)
            elif member.isfile():
                target_path.parent.mkdir(parents=True, exist_ok=True)
                src = tf.extractfile(member)
                if src:
                    with src, open(target_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)
    proc.wait()
    if proc.returncode != 0:
        err = (proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else "").strip()
        raise RuntimeError(err or "git archive failed")

    return {"restored_to": str(dest_dir), "world_name": dest_name, "commit": commit_hash}


def auto_backup_loop() -> None:
    while True:
        cfg = load_json(
            CONFIG_PATH,
            {"enabled": False, "interval_minutes": 30, "max_backups": 10, "source": "live", "world_name": ""},
        )
        interval_sec = max(60, int(cfg.get("interval_minutes", 30)) * 60)
        if cfg.get("enabled") and cfg.get("world_name"):
            try:
                entry = create_backup(
                    cfg.get("source", "live"),
                    cfg["world_name"],
                    note="Scheduled auto-backup",
                )
                pruned = apply_retention(cfg["world_name"], int(cfg.get("max_backups", 0)))
                log.info("Auto-backup created: %s (pruned %d old)", entry["id"], pruned)
            except Exception as exc:
                log.error("Auto-backup failed: %s", exc)
        time.sleep(interval_sec)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, format: str, *args: Any) -> None:
        pass

    def _send_json(self, payload: Any, status: int = 200) -> None:
        raw = json.dumps(payload).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _read_json(self) -> dict[str, Any]:
        length = int(self.headers.get("Content-Length", 0))
        if length == 0:
            return {}
        return json.loads(self.rfile.read(length).decode("utf-8"))

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/status":
            cfg = load_json(CONFIG_PATH, {"enabled": False, "interval_minutes": 30, "source": "live", "world_name": ""})
            self._send_json({
                "repo_root": str(REPO_ROOT),
                "mc_saves_dir": str(get_mc_saves_dir()),
                "mc_saves_exists": get_mc_saves_dir().is_dir(),
                "detected_saves_dirs": detect_saves_dirs(),
                "cloud_sync_dir": cfg.get("cloud_sync_dir", ""),
                "git_size_mb": get_cached_dir_size_mb(REPO_ROOT / ".git"),
                "backups_size_mb": get_cached_dir_size_mb(BACKUPS_DIR),
                "autobackup": cfg,
            })
            return

        if path == "/api/worlds":
            live = [get_cached_world_analysis(p) | {"source": "live", "locked": is_world_locked(p)} for p in list_live_worlds()]
            repo = [get_cached_world_analysis(p) | {"source": "repo", "locked": False} for p in list_repo_worlds()]
            self._send_json({"live": live, "repo": repo})
            return

        if path.startswith("/api/git/worlds/"):
            commit_hash = urllib.parse.unquote(path[len("/api/git/worlds/"):])
            self._send_json({"worlds": list_worlds_in_commit(commit_hash)})
            return

        if path == "/api/diff":
            qs = urllib.parse.parse_qs(parsed.query)
            id_a = (qs.get("a") or [""])[0]
            id_b = (qs.get("b") or [""])[0]
            try:
                self._send_json({"ok": True, **diff_backups(id_a, id_b)})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path.startswith("/api/jobs/"):
            job_id = urllib.parse.unquote(path[len("/api/jobs/"):])
            with _STATE_LOCK:
                job = _JOBS.get(job_id)
            if not job:
                self.send_error(404)
                return
            self._send_json({"ok": True, **job})
            return

        if path.startswith("/api/backups/download/"):
            archive_file = urllib.parse.unquote(path[len("/api/backups/download/"):])
            archive_path = (BACKUPS_DIR / archive_file).resolve()
            try:
                archive_path.relative_to(BACKUPS_DIR.resolve())
            except ValueError:
                self.send_error(403)
                return
            if not archive_path.is_file():
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", f'attachment; filename="{archive_path.name}"')
            self.send_header("Content-Length", str(archive_path.stat().st_size))
            self.end_headers()
            with open(archive_path, "rb") as f:
                shutil.copyfileobj(f, self.wfile)
            return

        if path.startswith("/api/backups/verify/"):
            archive_file = urllib.parse.unquote(path[len("/api/backups/verify/"):])
            try:
                self._send_json({"ok": True, **verify_backup(archive_file)})
            except Exception as exc:
                self._send_json({"ok": False, "error": str(exc)}, status=400)
            return

        if path.startswith("/api/worlds/") and path.endswith("/icon"):
            parts = path.split("/")
            if len(parts) == 6:
                source = urllib.parse.unquote(parts[3])
                name = urllib.parse.unquote(parts[4])
                wp = resolve_world_path(source, name)
                if wp and (wp / "icon.png").is_file():
                    data = (wp / "icon.png").read_bytes()
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                    return
            self.send_error(404)
            return

        if path == "/api/backups":
            manifest = load_json(MANIFEST_PATH, [])
            for item in manifest:
                item["exists_locally"] = (BACKUPS_DIR / item.get("archive_file", "")).is_file()
            self._send_json({"backups": manifest})
            return

        if path.startswith("/api/eaglercraft/download/"):
            fname = urllib.parse.unquote(path[len("/api/eaglercraft/download/"):])
            fpath = (EAGLERCRAFT_DIR / fname).resolve()
            try:
                fpath.relative_to(EAGLERCRAFT_DIR.resolve())
            except ValueError:
                self.send_error(403)
                return
            if not fpath.is_file():
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", f'attachment; filename="{fpath.name}"')
            self.send_header("Content-Length", str(fpath.stat().st_size))
            self.end_headers()
            with open(fpath, "rb") as f:
                shutil.copyfileobj(f, self.wfile)
            return

        if path == "/api/eaglercraft":
            items = []
            if EAGLERCRAFT_DIR.is_dir():
                seen_stems: set[str] = set()
                for zp in sorted(EAGLERCRAFT_DIR.glob("*.zip"), key=lambda p: p.stat().st_mtime, reverse=True):
                    seen_stems.add(zp.stem)
                    epk = zp.with_suffix(".epk")
                    analysis = get_cached_zip_analysis(zp)
                    epk_size_mb = round(epk.stat().st_size / (1024 * 1024), 2) if epk.is_file() else None
                    zip_size_mb = round(zp.stat().st_size / (1024 * 1024), 2)
                    epk_version = None
                    if epk.is_file():
                        try:
                            hdr = epk.read_bytes()[:24]
                            if hdr.startswith(b"EAGPKG$$"):
                                epk_version = hdr[9:15].decode("ascii", errors="ignore").strip()
                        except Exception:
                            pass
                    items.append({
                        "file": zp.name,
                        "epk_file": epk.name if epk.is_file() else None,
                        "epk_version": epk_version,
                        "epk_size_mb": epk_size_mb,
                        "zip_size_mb": zip_size_mb,
                        "size_diff_mb": round(epk_size_mb - zip_size_mb, 2) if epk_size_mb is not None else None,
                        "analysis": analysis,
                    })
                for epk in sorted(EAGLERCRAFT_DIR.glob("*.epk"), key=lambda p: p.stat().st_mtime, reverse=True):
                    if epk.stem in seen_stems:
                        continue
                    epk_version = None
                    try:
                        hdr = epk.read_bytes()[:24]
                        if hdr.startswith(b"EAGPKG$$"):
                            epk_version = hdr[9:15].decode("ascii", errors="ignore").strip()
                    except Exception:
                        pass
                    items.append({
                        "file": None,
                        "epk_file": epk.name,
                        "epk_version": epk_version,
                        "epk_size_mb": round(epk.stat().st_size / (1024 * 1024), 2),
                        "zip_size_mb": None,
                        "size_diff_mb": None,
                        "analysis": {},
                    })
            self._send_json({"backups": items})
            return

        if path == "/api/git/history":
            self._send_json({"commits": get_git_history()})
            return

        # Serve static dashboard files
        rel = "index.html" if path in ("/", "") else path.lstrip("/")
        file_path = (DASHBOARD_DIR / rel).resolve()
        try:
            file_path.relative_to(DASHBOARD_DIR.resolve())
        except ValueError:
            self.send_error(403)
            return
        if not file_path.is_file():
            self.send_error(404)
            return
        mime, _ = mimetypes.guess_type(str(file_path))
        data = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_POST(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path
        try:
            body = self._read_json()
            if path == "/api/backups/create":
                entry = create_backup(
                    source=body.get("source", "repo"),
                    world_name=body.get("world_name", ""),
                    note=body.get("note", ""),
                )
                self._send_json({"ok": True, "backup": entry})
                return

            if path == "/api/jobs/backup":
                job_id = uuid.uuid4().hex[:12]
                src = body.get("source", "repo")
                wname = body.get("world_name", "")
                note = body.get("note", "")

                def _run_job() -> None:
                    try:
                        create_backup(source=src, world_name=wname, note=note, job_id=job_id)
                    except Exception as exc:
                        with _STATE_LOCK:
                            _JOBS[job_id] = {"status": "error", "files_done": 0, "total_files": 0, "error": str(exc), "result": None}

                with _STATE_LOCK:
                    _JOBS[job_id] = {"status": "queued", "files_done": 0, "total_files": 0, "error": None, "result": None}
                threading.Thread(target=_run_job, daemon=True).start()
                self._send_json({"ok": True, "job_id": job_id})
                return

            if path == "/api/system/open-folder":
                kind = body.get("kind", "saves")
                target = get_mc_saves_dir() if kind == "saves" else BACKUPS_DIR
                target.mkdir(parents=True, exist_ok=True)
                if hasattr(os, "startfile"):
                    os.startfile(str(target))  # type: ignore[attr-defined]
                self._send_json({"ok": True, "opened": str(target)})
                return

            if path == "/api/settings/paths":
                with _STATE_LOCK:
                    cfg = load_json(CONFIG_PATH, {})
                    if "saves_dir" in body:
                        cfg["saves_dir"] = (body.get("saves_dir") or "").strip()
                    if "cloud_sync_dir" in body:
                        cfg["cloud_sync_dir"] = (body.get("cloud_sync_dir") or "").strip()
                    save_json(CONFIG_PATH, cfg)
                self._send_json({"ok": True, "config": cfg})
                return

            if path == "/api/backups/restore":
                result = restore_backup(
                    archive_file=body.get("archive_file", ""),
                    target_name=body.get("target_name") or None,
                    safety_backup=bool(body.get("safety_backup", True)),
                )
                self._send_json({"ok": True, **result})
                return

            if path == "/api/backups/delete":
                archive_file = body.get("archive_file", "")
                archive_path = (BACKUPS_DIR / archive_file).resolve()
                archive_path.relative_to(BACKUPS_DIR.resolve())
                if archive_path.is_file():
                    archive_path.unlink()
                manifest = [m for m in load_json(MANIFEST_PATH, []) if m.get("archive_file") != archive_file]
                save_json(MANIFEST_PATH, manifest)
                self._send_json({"ok": True})
                return

            if path == "/api/backups/upload-release":
                res = upload_to_github_release(body.get("archive_file", ""))
                self._send_json({"ok": True, **res})
                return

            if path == "/api/worlds/restore":
                res = restore_repo_world(
                    world_name=body.get("world_name", ""),
                    target_name=body.get("target_name") or None,
                    safety_backup=bool(body.get("safety_backup", True)),
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/git/restore":
                res = restore_from_git_commit(
                    commit_hash=body.get("commit_hash", ""),
                    world_name=body.get("world_name", "My New World"),
                    target_name=body.get("target_name") or None,
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/autobackup":
                cfg = {
                    "enabled": bool(body.get("enabled", False)),
                    "interval_minutes": max(1, int(body.get("interval_minutes", 30))),
                    "max_backups": max(0, int(body.get("max_backups", 10))),
                    "source": body.get("source", "live"),
                    "world_name": body.get("world_name", ""),
                }
                with _STATE_LOCK:
                    save_json(CONFIG_PATH, cfg)
                self._send_json({"ok": True, "autobackup": cfg})
                return

            self.send_error(404)
        except Exception as exc:
            self._send_json({"ok": False, "error": str(exc)}, status=400)


def _watch_and_reload() -> None:
    """Restart the server automatically when any .py file changes."""
    watched = [REPO_ROOT / "server.py", REPO_ROOT / "nbt_analyzer.py", REPO_ROOT / "app" / "config.py"]
    mtimes = {p: (p.stat().st_mtime if p.is_file() else 0.0) for p in watched}
    while True:
        time.sleep(1.5)
        for p in watched:
            try:
                m = p.stat().st_mtime if p.is_file() else 0.0
            except OSError:
                continue
            if m != mtimes.get(p, 0.0):
                log.info("Detected change in %s — restarting server...", p.name)
                subprocess.Popen([sys.executable, *sys.argv], cwd=str(REPO_ROOT))
                os._exit(0)


def main() -> None:
    BACKUPS_DIR.mkdir(parents=True, exist_ok=True)
    port = int(os.environ.get("PORT", "8765"))
    t = threading.Thread(target=auto_backup_loop, daemon=True)
    t.start()
    if "--reload" in sys.argv:
        threading.Thread(target=_watch_and_reload, daemon=True).start()
        log.info("Auto-reload enabled (watching server.py, nbt_analyzer.py, app/config.py)")
    server = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    print(f"Minecraft Backup Dashboard running at http://127.0.0.1:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")


if __name__ == "__main__":
    main()
