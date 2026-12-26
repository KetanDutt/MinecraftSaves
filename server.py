"""Zero-dependency Minecraft Backup Manager backend and web dashboard server."""

from __future__ import annotations

import json
import logging
import mimetypes
import os
import shutil
import subprocess
import sys
import tarfile
import tempfile
import threading
import time
import urllib.parse
import uuid
import zipfile
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from email.utils import formatdate, parsedate_to_datetime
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
    VERSION,
)
from nbt_analyzer import analyze_world_dir, analyze_world_zip

logging.basicConfig(level=logging.INFO, format="[%(asctime)s] %(levelname)s %(message)s")
log = logging.getLogger("mc-backup")

_STATE_LOCK = threading.Lock()
_WORLD_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_ZIP_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_DIR_SIZE_CACHE: dict[str, tuple[float, float]] = {}
_JOBS: dict[str, dict[str, Any]] = {}
MAX_JSON_BODY_BYTES = 1_000_000
_MAX_JOBS = 50


def load_manifest() -> list[dict[str, Any]]:
    data = load_json(MANIFEST_PATH, [])
    if not isinstance(data, list):
        return []
    return [m for m in data if isinstance(m, dict)]


def _resolve_direct_child(base: Path, filename: str, suffixes: tuple[str, ...] | None = None) -> Path:
    name = (filename or "").strip()
    if not name or name in (".", "..") or "/" in name or "\\" in name or "\x00" in name:
        raise ValueError("Invalid file name")
    if suffixes and not name.lower().endswith(suffixes):
        raise ValueError("Invalid file type")
    resolved_base = base.resolve()
    candidate = (resolved_base / name).resolve()
    if candidate.parent != resolved_base:
        raise ValueError("Invalid file path")
    return candidate


def _validate_target_name(name: str | None) -> str:
    dest = (name or "").strip()
    if not dest or dest in (".", "..") or "/" in dest or "\\" in dest or "\x00" in dest:
        raise ValueError("Invalid target world name")
    return dest


def _unique_archive_name(safe_name: str, ts: str) -> str:
    candidate = f"{safe_name}__{ts}.zip"
    n = 2
    while (BACKUPS_DIR / candidate).exists():
        candidate = f"{safe_name}__{ts}-{n}.zip"
        n += 1
    return candidate


def _safe_member_rel(rel: str) -> str | None:
    rel = (rel or "").replace("\\", "/").strip()
    if not rel or rel.startswith(("/", "\\")):
        return None
    if len(rel) >= 2 and rel[1] == ":" and rel[0].isalpha():
        return None
    parts = [part for part in Path(rel).parts if part not in ("", ".")]
    if not parts or any(part == ".." for part in parts):
        return None
    return "/".join(parts)


def _finalize_restore(staged: Path, saves_dir: Path, dest_name: str, safety_backup: bool, safety_note: str) -> tuple[Path, str | None]:
    # Stage was fully written+verified by caller. Only now may the old world go.
    dest_dir = saves_dir / dest_name
    try:
        pre_backup_id = None
        if dest_dir.is_symlink() or dest_dir.is_file():
            dest_dir.unlink()
        elif dest_dir.exists():
            if safety_backup and (dest_dir / "level.dat").is_file():
                pre_backup_id = create_backup("live", dest_name, note=safety_note)["id"]
            shutil.rmtree(dest_dir)
        os.replace(staged, dest_dir)
        return dest_dir, pre_backup_id
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise


def _prune_jobs_locked() -> None:
    if len(_JOBS) <= _MAX_JOBS:
        return
    for job_id in list(_JOBS.keys()):
        if len(_JOBS) <= _MAX_JOBS:
            break
        if _JOBS[job_id].get("status") in ("done", "error"):
            del _JOBS[job_id]


_WORLD_SIGNATURE_DIRS = (
    "region", "DIM-1/region", "DIM1/region",
    "dimensions/minecraft/overworld/region",
    "dimensions/minecraft/the_nether/region",
    "dimensions/minecraft/the_end/region",
    "players/data", "playerdata",
    "stats", "players/stats", "advancements", "players/advancements",
)


def _world_cache_signature(path: Path) -> tuple:
    level_dat = path / "level.dat"
    try:
        level_ns = level_dat.stat().st_mtime_ns
    except OSError:
        level_ns = 0
    parts = []
    for rel in _WORLD_SIGNATURE_DIRS:
        d = path / rel
        try:
            count = len(os.listdir(d)) if d.is_dir() else -1
            parts.append((rel, d.stat().st_mtime_ns, count))
        except OSError:
            parts.append((rel, 0, -1))
    return (level_ns, tuple(parts))


def _open_folder_native(target: Path) -> str:
    if hasattr(os, "startfile"):
        os.startfile(str(target))  # type: ignore[attr-defined]
        return "startfile"
    opener = "open" if sys.platform == "darwin" else "xdg-open"
    if shutil.which(opener) is None:
        raise RuntimeError(f"No folder opener available on this system (missing '{opener}')")
    subprocess.Popen([opener, str(target)], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return opener


def _safe_int(value: Any, default: int, lo: int, hi: int) -> int:
    try:
        n = int(value)
    except (TypeError, ValueError):
        return default
    return max(lo, min(hi, n))


def _content_disposition(filename: str) -> str:
    ascii_name = "".join(c if 32 <= ord(c) < 127 and c not in '"\\' else "_" for c in filename) or "download"
    encoded = urllib.parse.quote(filename, safe="")
    return f"attachment; filename=\"{ascii_name}\"; filename*=UTF-8''{encoded}"


def get_cached_zip_analysis(path: Path) -> dict[str, Any]:
    """Cache ZIP metadata analysis keyed by file mtime."""
    try:
        st = path.stat()
        stamp = (st.st_mtime_ns, st.st_size)
    except OSError:
        stamp = (0, 0)
    key = str(path.resolve())
    with _STATE_LOCK:
        cached = _ZIP_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
    analysis = analyze_world_zip(path)
    with _STATE_LOCK:
        _ZIP_CACHE[key] = (stamp, analysis)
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
    lock_file = world_path / "session.lock"
    if not lock_file.is_file():
        return False
    if os.name == "nt":
        # Windows/Minecraft: an actively-held lock blocks rename.
        tmp_name = lock_file.with_suffix(".lock.check")
        try:
            os.rename(lock_file, tmp_name)
            os.rename(tmp_name, lock_file)
            return False
        except OSError:
            return True
    try:
        import fcntl
    except ImportError:
        return False
    try:
        with open(lock_file, "r+b") as fh:
            try:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except OSError:
                return True
            fcntl.flock(fh, fcntl.LOCK_UN)
            return False
    except OSError:
        return False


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
    manifest = load_manifest()
    by_id = {m.get("id"): m for m in manifest if m.get("id")}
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
        "a": {"id": a.get("id"), "world_name": a.get("world_name"), "created_at": a.get("created_at"), "size_mb": a.get("archive_size_mb")},
        "b": {"id": b.get("id"), "world_name": b.get("world_name"), "created_at": b.get("created_at"), "size_mb": b.get("archive_size_mb")},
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
            # Preserve the unreadable file before any later save overwrites it.
            try:
                shutil.copy2(path, path.with_name(path.name + ".corrupt"))
            except OSError:
                pass
            return default
    return default


def save_json(path: Path, data: Any) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=path.name + ".", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(data, fh, indent=2)
        os.replace(tmp_name, path)
    except Exception:
        try:
            os.unlink(tmp_name)
        except OSError:
            pass
        raise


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
    archive_name = _unique_archive_name(safe_name, ts)
    archive_path = BACKUPS_DIR / archive_name

    file_list: list[Path] = []
    skipped = 0
    for root, _dirs, files in os.walk(world_path):
        for fname in files:
            if fname in IGNORED_FILES or fname.endswith(IGNORED_SUFFIXES):
                skipped += 1
                continue
            file_list.append(Path(root) / fname)
    file_list.sort(key=str)

    total = len(file_list)
    if job_id:
        with _STATE_LOCK:
            _JOBS[job_id] = {"status": "running", "files_done": 0, "total_files": total, "error": None, "result": None}

    recorded = False
    entry: dict[str, Any] = {}
    try:
        # .mca region files are already zlib-compressed by Minecraft, so store them without re-compressing
        with zipfile.ZipFile(archive_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=1) as zf:
            for idx, fpath in enumerate(file_list, start=1):
                arcname = f"{world_name}/{fpath.relative_to(world_path).as_posix()}"
                comp = zipfile.ZIP_STORED if fpath.suffix.lower() == ".mca" else zipfile.ZIP_DEFLATED
                zf.write(fpath, arcname, compress_type=comp)
                if job_id and (idx % 10 == 0 or idx == total):
                    with _STATE_LOCK:
                        if job_id in _JOBS:
                            _JOBS[job_id]["files_done"] = idx

        # Optional post-backup cloud sync copy hook (best-effort: never fail the backup)
        cfg = load_json(CONFIG_PATH, {})
        cloud_dir_str = (cfg.get("cloud_sync_dir") or "").strip() if isinstance(cfg, dict) else ""
        cloud_synced_to = None
        if cloud_dir_str:
            cloud_dir = Path(cloud_dir_str)
            if cloud_dir.is_dir():
                try:
                    dest_zip = cloud_dir / archive_name
                    shutil.copy2(archive_path, dest_zip)
                    cloud_synced_to = str(dest_zip)
                except OSError as exc:
                    log.warning("Cloud sync copy failed for %s: %s", archive_name, exc)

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
            manifest = load_manifest()
            manifest.insert(0, entry)
            save_json(MANIFEST_PATH, manifest)
            recorded = True
            _DIR_SIZE_CACHE.pop(str(BACKUPS_DIR.resolve()), None)
            if job_id and job_id in _JOBS:
                _JOBS[job_id]["status"] = "done"
                _JOBS[job_id]["result"] = entry
    except Exception as exc:
        if not recorded:
            try:
                archive_path.unlink(missing_ok=True)
            except OSError:
                pass
        if job_id:
            with _STATE_LOCK:
                job = _JOBS.get(job_id)
                if job:
                    job["status"] = "error"
                    job["error"] = str(exc)
        raise
    log.info("Backup created: %s (%.2f MB, %d files)", archive_name, entry.get("archive_size_mb", 0), total)
    return entry


def restore_backup(archive_file: str, target_name: str | None = None, safety_backup: bool = True) -> dict[str, Any]:
    archive_path = _resolve_direct_child(BACKUPS_DIR, archive_file, (".zip",))
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_file}")

    saves_dir = get_mc_saves_dir()
    saves_dir.mkdir(parents=True, exist_ok=True)

    with zipfile.ZipFile(archive_path, "r") as zf:
        names = zf.namelist()
        if not names:
            raise ValueError("Backup archive is empty")
        first_seg = names[0].replace("\\", "/").split("/")[0]
        top_prefix = first_seg if any(n.replace("\\", "/").startswith(first_seg + "/") for n in names) else ""
        dest_name = _validate_target_name(target_name or top_prefix or "Restored World")

        staged = Path(tempfile.mkdtemp(prefix=".restore-staging-", dir=str(saves_dir)))
        try:
            for member in zf.infolist():
                rel = member.filename.replace("\\", "/")
                if top_prefix:
                    if rel == top_prefix:
                        continue
                    if not rel.startswith(top_prefix + "/"):
                        continue
                    rel = rel[len(top_prefix) + 1:]
                safe = _safe_member_rel(rel)
                if safe is None:
                    continue
                target_path = staged / safe
                if member.is_dir():
                    target_path.mkdir(parents=True, exist_ok=True)
                else:
                    target_path.parent.mkdir(parents=True, exist_ok=True)
                    with zf.open(member) as src, open(target_path, "wb") as dst:
                        shutil.copyfileobj(src, dst)
            if not (staged / "level.dat").is_file():
                raise ValueError("Backup archive does not contain a level.dat at the world root")
        except Exception:
            shutil.rmtree(staged, ignore_errors=True)
            raise

    dest_dir, pre_backup_id = _finalize_restore(
        staged, saves_dir, dest_name, safety_backup,
        f"Auto safety backup before restoring {archive_file}",
    )
    log.info("Restored backup %s -> %s", archive_file, dest_dir)
    return {
        "restored_to": str(dest_dir),
        "world_name": dest_name,
        "safety_backup": pre_backup_id,
    }


def get_cached_world_analysis(path: Path) -> dict[str, Any]:
    # Keyed by level.dat mtime plus mtimes/entry-counts of the subdirectories
    # whose contents can change without level.dat changing (new region files,
    # playerdata, stats). Signature cost is a handful of stats vs a full walk.
    stamp = _world_cache_signature(path)
    key = str(path.resolve())
    with _STATE_LOCK:
        cached = _WORLD_CACHE.get(key)
        if cached and cached[0] == stamp:
            return cached[1]
    analysis = analyze_world_dir(path)
    with _STATE_LOCK:
        _WORLD_CACHE[key] = (stamp, analysis)
    return analysis


def apply_retention(world_name: str, max_backups: int) -> int:
    """Keep only the newest `max_backups` archives for a world (0 = unlimited)."""
    if max_backups <= 0:
        return 0
    with _STATE_LOCK:
        manifest = load_manifest()
        matching = [m for m in manifest if m.get("world_name") == world_name]
        matching.sort(key=lambda m: str(m.get("created_at") or ""), reverse=True)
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
    archive_path = _resolve_direct_child(BACKUPS_DIR, archive_file, (".zip",))
    if not archive_path.is_file():
        raise FileNotFoundError(f"Backup archive not found: {archive_file}")
    tag = "backup-" + datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
    try:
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
    except FileNotFoundError as exc:
        raise RuntimeError("GitHub CLI (gh) was not found on PATH. Install it from https://cli.github.com/ and run `gh auth login`.") from exc
    except subprocess.CalledProcessError as exc:
        detail = (exc.stderr or "").strip()
        raise RuntimeError(detail or f"gh release create failed (exit {exc.returncode})") from exc
    with _STATE_LOCK:
        manifest = load_manifest()
        for item in manifest:
            if item.get("archive_file") == archive_file:
                item["github_release"] = tag
                break
        save_json(MANIFEST_PATH, manifest)
    log.info("Uploaded %s as GitHub release %s", archive_file, tag)
    return {"tag": tag}


def verify_backup(archive_file: str) -> dict[str, Any]:
    archive_path = _resolve_direct_child(BACKUPS_DIR, archive_file, (".zip",))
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
    world_path = resolve_world_path("repo", world_name)
    if world_path is None:
        raise FileNotFoundError(f"Repo world not found: {world_name}")

    dest_name = _validate_target_name(target_name or world_name)
    saves_dir = get_mc_saves_dir()
    saves_dir.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=".restore-staging-", dir=str(saves_dir)))
    try:
        shutil.copytree(
            world_path,
            staged,
            dirs_exist_ok=True,
            ignore=shutil.ignore_patterns("session.lock", "level.dat_old", "*.dat_old"),
        )
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise
    dest_dir, pre_backup_id = _finalize_restore(
        staged, saves_dir, dest_name, safety_backup,
        f"Auto safety backup before restoring repo world {world_name}",
    )
    log.info("Restored repo world %s -> %s", world_name, dest_dir)
    return {"restored_to": str(dest_dir), "world_name": dest_name, "safety_backup": pre_backup_id}


def restore_from_git_commit(commit_hash: str, world_name: str, target_name: str | None = None, safety_backup: bool = True) -> dict[str, Any]:
    if not commit_hash or not all(c in "0123456789abcdefABCDEF" for c in commit_hash):
        raise ValueError("Invalid commit hash")
    dest_name = _validate_target_name(target_name or f"{world_name} ({commit_hash})")

    saves_dir = get_mc_saves_dir()
    saves_dir.mkdir(parents=True, exist_ok=True)
    staged = Path(tempfile.mkdtemp(prefix=".restore-staging-", dir=str(saves_dir)))
    extracted = 0
    try:
        proc = subprocess.Popen(
            ["git", "archive", "--format=tar", commit_hash, "--", world_name],
            cwd=str(REPO_ROOT),
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
        )
        assert proc.stdout is not None
        prefix = f"{world_name}/"
        tf = None
        try:
            tf = tarfile.open(fileobj=proc.stdout, mode="r|")
        except tarfile.ReadError:
            tf = None  # empty stream (e.g. pathspec not in commit); exit/output checks below decide
        if tf is not None:
            with tf:
                for member in tf:
                    rel = member.name.replace("\\", "/")
                    if rel.startswith(prefix):
                        rel = rel[len(prefix):]
                    safe = _safe_member_rel(rel)
                    if safe is None:
                        continue
                    target_path = staged / safe
                    if member.isdir():
                        target_path.mkdir(parents=True, exist_ok=True)
                    elif member.isfile():
                        target_path.parent.mkdir(parents=True, exist_ok=True)
                        src = tf.extractfile(member)
                        if src:
                            with src, open(target_path, "wb") as dst:
                                shutil.copyfileobj(src, dst)
                            extracted += 1
        proc.wait()
        if proc.returncode != 0:
            err = (proc.stderr.read().decode("utf-8", errors="replace") if proc.stderr else "").strip()
            raise RuntimeError(err or "git archive failed")
        if extracted == 0:
            raise RuntimeError(f"World '{world_name}' not found in commit {commit_hash}")
        if not (staged / "level.dat").is_file():
            raise RuntimeError(f"World '{world_name}' in commit {commit_hash} has no level.dat")
    except Exception:
        shutil.rmtree(staged, ignore_errors=True)
        raise

    dest_dir, pre_backup_id = _finalize_restore(
        staged, saves_dir, dest_name, safety_backup,
        f"Auto safety backup before restoring git commit {commit_hash} ({world_name})",
    )
    log.info("Restored git commit %s (%s) -> %s", commit_hash, world_name, dest_dir)
    return {"restored_to": str(dest_dir), "world_name": dest_name, "commit": commit_hash, "safety_backup": pre_backup_id}


def auto_backup_loop() -> None:
    interval_min = 30
    while True:
        try:
            cfg = load_json(
                CONFIG_PATH,
                {"enabled": False, "interval_minutes": 30, "max_backups": 10, "source": "live", "world_name": ""},
            )
            if not isinstance(cfg, dict):
                cfg = {}
            interval_min = _safe_int(cfg.get("interval_minutes", 30), 30, 1, 1440)
            if cfg.get("enabled") and cfg.get("world_name"):
                try:
                    entry = create_backup(
                        cfg.get("source", "live"),
                        cfg["world_name"],
                        note="Scheduled auto-backup",
                    )
                    pruned = apply_retention(cfg["world_name"], _safe_int(cfg.get("max_backups", 0), 0, 0, 100000))
                    log.info("Auto-backup created: %s (pruned %d old)", entry["id"], pruned)
                except Exception as exc:
                    log.error("Auto-backup failed: %s", exc)
        except Exception as exc:  # keep the scheduler alive on a bad config file
            log.error("Auto-backup loop error: %s", exc)
            interval_min = 30
        time.sleep(max(60, interval_min * 60))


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
        raw_length = self.headers.get("Content-Length", 0)
        try:
            length = int(raw_length)
        except (TypeError, ValueError) as exc:
            raise ValueError("Invalid Content-Length") from exc
        if length < 0 or length > MAX_JSON_BODY_BYTES:
            raise ValueError("Request body too large")
        if length == 0:
            return {}
        data = json.loads(self.rfile.read(length).decode("utf-8"))
        if not isinstance(data, dict):
            raise ValueError("JSON request body must be an object")
        return data

    def do_HEAD(self) -> None:
        # Static dashboard files only; mirrors do_GET headers without a body.
        path = urllib.parse.urlparse(self.path).path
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
        st = file_path.stat()
        self.send_response(200)
        mime, _ = mimetypes.guess_type(str(file_path))
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(st.st_size))
        self.send_header("Last-Modified", formatdate(st.st_mtime, usegmt=True))
        self.send_header("Cache-Control", "no-cache")
        self.end_headers()

    def do_GET(self) -> None:
        parsed = urllib.parse.urlparse(self.path)
        path = parsed.path

        if path == "/api/status":
            cfg = load_json(CONFIG_PATH, {"enabled": False, "interval_minutes": 30, "source": "live", "world_name": ""})
            if not isinstance(cfg, dict):
                cfg = {}
            saves_dir = get_mc_saves_dir()
            self._send_json({
                "server_version": VERSION,
                "repo_root": str(REPO_ROOT),
                "mc_saves_dir": str(saves_dir),
                "mc_saves_exists": saves_dir.is_dir(),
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
                job = dict(_JOBS[job_id]) if job_id in _JOBS else None
            if not job:
                self.send_error(404)
                return
            self._send_json({"ok": True, **job})
            return

        if path.startswith("/api/backups/download/"):
            archive_file = urllib.parse.unquote(path[len("/api/backups/download/"):])
            try:
                archive_path = _resolve_direct_child(BACKUPS_DIR, archive_file, (".zip",))
            except ValueError:
                self.send_error(403)
                return
            if not archive_path.is_file():
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/zip")
            self.send_header("Content-Disposition", _content_disposition(archive_path.name))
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
                icon_path = wp / "icon.png" if wp else None
                if icon_path and icon_path.is_file():
                    self.send_response(200)
                    self.send_header("Content-Type", "image/png")
                    self.send_header("Content-Length", str(icon_path.stat().st_size))
                    self.end_headers()
                    with open(icon_path, "rb") as f:
                        shutil.copyfileobj(f, self.wfile)
                    return
            self.send_error(404)
            return

        if path == "/api/backups":
            manifest = load_manifest()
            for item in manifest:
                item["exists_locally"] = (BACKUPS_DIR / str(item.get("archive_file", ""))).is_file()
            self._send_json({"backups": manifest})
            return

        if path.startswith("/api/eaglercraft/download/"):
            fname = urllib.parse.unquote(path[len("/api/eaglercraft/download/"):])
            try:
                fpath = _resolve_direct_child(EAGLERCRAFT_DIR, fname, (".zip", ".epk"))
            except ValueError:
                self.send_error(403)
                return
            if not fpath.is_file():
                self.send_error(404)
                return
            self.send_response(200)
            self.send_header("Content-Type", "application/octet-stream")
            self.send_header("Content-Disposition", _content_disposition(fpath.name))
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
                            with open(epk, "rb") as fh:
                                hdr = fh.read(24)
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
                        with open(epk, "rb") as fh:
                            hdr = fh.read(24)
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
        st = file_path.stat()
        last_modified = formatdate(st.st_mtime, usegmt=True)
        ims = self.headers.get("If-Modified-Since")
        if ims:
            try:
                if parsedate_to_datetime(ims).timestamp() >= int(st.st_mtime):
                    self.send_response(304)
                    self.send_header("Last-Modified", last_modified)
                    self.send_header("Cache-Control", "no-cache")
                    self.end_headers()
                    return
            except (TypeError, ValueError, OverflowError):
                pass
        mime, _ = mimetypes.guess_type(str(file_path))
        data = file_path.read_bytes()
        self.send_response(200)
        self.send_header("Content-Type", mime or "application/octet-stream")
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Last-Modified", last_modified)
        self.send_header("Cache-Control", "no-cache")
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
                            job = _JOBS.get(job_id)
                            if job:
                                job["status"] = "error"
                                job["error"] = str(exc)

                with _STATE_LOCK:
                    _prune_jobs_locked()
                    _JOBS[job_id] = {"status": "queued", "files_done": 0, "total_files": 0, "error": None, "result": None}
                threading.Thread(target=_run_job, daemon=True).start()
                self._send_json({"ok": True, "job_id": job_id})
                return

            if path == "/api/system/open-folder":
                kind = body.get("kind", "saves")
                if kind not in ("saves", "backups"):
                    raise ValueError("kind must be 'saves' or 'backups'")
                target = get_mc_saves_dir() if kind == "saves" else BACKUPS_DIR
                target.mkdir(parents=True, exist_ok=True)
                _open_folder_native(target)
                self._send_json({"ok": True, "opened": str(target)})
                return

            if path == "/api/settings/paths":
                with _STATE_LOCK:
                    cfg = load_json(CONFIG_PATH, {})
                    if not isinstance(cfg, dict):
                        cfg = {}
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
                archive_path = _resolve_direct_child(BACKUPS_DIR, archive_file, (".zip",))
                with _STATE_LOCK:
                    if archive_path.is_file():
                        archive_path.unlink()
                    manifest = [m for m in load_manifest() if m.get("archive_file") != archive_file]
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
                    safety_backup=bool(body.get("safety_backup", True)),
                )
                self._send_json({"ok": True, **res})
                return

            if path == "/api/autobackup":
                cfg = {
                    "enabled": bool(body.get("enabled", False)),
                    "interval_minutes": _safe_int(body.get("interval_minutes", 30), 30, 1, 1440),
                    "max_backups": _safe_int(body.get("max_backups", 10), 10, 0, 1000),
                    "source": body.get("source", "live") if body.get("source", "live") in ("live", "repo") else "live",
                    "world_name": body.get("world_name", ""),
                }
                with _STATE_LOCK:
                    save_json(CONFIG_PATH, cfg)
                self._send_json({"ok": True, "autobackup": cfg})
                return

            self.send_error(404)
        except Exception as exc:
            log.warning("POST %s failed: %s", path, exc)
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
    port = PORT
    t = threading.Thread(target=auto_backup_loop, daemon=True)
    t.start()
    if "--reload" in sys.argv:
        threading.Thread(target=_watch_and_reload, daemon=True).start()
        log.info("Auto-reload enabled (watching server.py, nbt_analyzer.py, app/config.py)")
    try:
        server = ThreadingHTTPServer((HOST, port), Handler)
    except OSError as exc:
        print(f"[ERROR] Could not bind {HOST}:{port} ({exc}). Is the dashboard already running? "
              "Set PORT (and MC_BACKUP_HOST if needed) to choose another address.", file=sys.stderr)
        sys.exit(1)
    print(f"Minecraft Backup Dashboard running at http://{HOST}:{port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down.")


if __name__ == "__main__":
    main()
