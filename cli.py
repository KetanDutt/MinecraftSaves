"""Headless CLI for Minecraft Saves Backup Manager (agent & automation friendly).

Examples:
  python cli.py status --json
  python cli.py worlds --json
  python cli.py backup --source repo --world "My New World" --note "Pre-dragon"
  python cli.py restore --archive "<file>.zip" --target "My New World"
  python cli.py git-restore --commit 1e2efd7 --world "My New World"
  python cli.py verify --archive "<file>.zip"
  python cli.py diff --a "<id1>" --b "<id2>" --json
  python cli.py config --enable-auto true --interval 30 --max-backups 10
"""

from __future__ import annotations

import argparse
import json
import sys
from typing import Any

import server


def _print(data: Any, as_json: bool) -> None:
    if as_json:
        print(json.dumps(data, indent=2))
    elif isinstance(data, dict):
        for k, v in data.items():
            print(f"{k}: {v}")
    else:
        print(data)


def main() -> int:
    parser = argparse.ArgumentParser(prog="mc-backup", description="Control Minecraft Saves Backup Manager via CLI.")
    parser.add_argument("--json", action="store_true", help="Output machine-readable JSON")
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Show repository, backup, and saves status")
    sub.add_parser("worlds", help="List and analyze live and repo worlds")

    p_bak = sub.add_parser("backup", help="Create a compressed .zip backup")
    p_bak.add_argument("--source", choices=["live", "repo"], default="repo")
    p_bak.add_argument("--world", required=True)
    p_bak.add_argument("--note", default="")

    p_res = sub.add_parser("restore", help="Restore a compressed .zip backup into Minecraft saves")
    p_res.add_argument("--archive", required=True)
    p_res.add_argument("--target", default=None)
    p_res.add_argument("--no-safety-backup", action="store_true")

    p_rrep = sub.add_parser("restore-repo", help="Restore a repo world folder directly into Minecraft saves")
    p_rrep.add_argument("--world", required=True)
    p_rrep.add_argument("--target", default=None)
    p_rrep.add_argument("--no-safety-backup", action="store_true")

    p_git = sub.add_parser("git-restore", help="Stream a world folder from an old Git commit")
    p_git.add_argument("--commit", required=True)
    p_git.add_argument("--world", required=True)
    p_git.add_argument("--target", default=None)
    p_git.add_argument("--no-safety-backup", action="store_true")

    p_ver = sub.add_parser("verify", help="Verify ZIP CRC integrity of a backup archive")
    p_ver.add_argument("--archive", required=True)

    p_list = sub.add_parser("backups", help="List compressed backups from manifest.json")
    p_list.add_argument("--limit", type=int, default=50)

    p_diff = sub.add_parser("diff", help="Compare two backup IDs side-by-side")
    p_diff.add_argument("--a", required=True)
    p_diff.add_argument("--b", required=True)

    p_cfg = sub.add_parser("config", help="Update auto-backup schedule or paths")
    p_cfg.add_argument("--enable-auto", choices=["true", "false"], default=None)
    p_cfg.add_argument("--interval", type=int, default=None)
    p_cfg.add_argument("--max-backups", type=int, default=None)
    p_cfg.add_argument("--world", default=None)
    p_cfg.add_argument("--source", choices=["live", "repo"], default=None)
    p_cfg.add_argument("--saves-dir", default=None)
    p_cfg.add_argument("--cloud-sync-dir", default=None)

    p_up = sub.add_parser("upload-release", help="Upload a backup archive to GitHub Releases")
    p_up.add_argument("--archive", required=True)

    args = parser.parse_args()

    try:
        if args.command == "status":
            cfg = server.load_json(server.CONFIG_PATH, {})
            _print({
                "server_version": server.VERSION,
                "repo_root": str(server.REPO_ROOT),
                "mc_saves_dir": str(server.get_mc_saves_dir()),
                "mc_saves_exists": server.get_mc_saves_dir().is_dir(),
                "detected_saves_dirs": server.detect_saves_dirs(),
                "git_size_mb": server.get_cached_dir_size_mb(server.REPO_ROOT / ".git"),
                "backups_size_mb": server.get_cached_dir_size_mb(server.BACKUPS_DIR),
                "config": cfg,
            }, args.json)
        elif args.command == "worlds":
            _print({
                "live": [server.get_cached_world_analysis(p) | {"source": "live", "locked": server.is_world_locked(p)} for p in server.list_live_worlds()],
                "repo": [server.get_cached_world_analysis(p) | {"source": "repo", "locked": False} for p in server.list_repo_worlds()],
            }, args.json)
        elif args.command == "backup":
            _print(server.create_backup(args.source, args.world, args.note), args.json)
        elif args.command == "restore":
            _print(server.restore_backup(args.archive, args.target, not args.no_safety_backup), args.json)
        elif args.command == "restore-repo":
            _print(server.restore_repo_world(args.world, args.target, not args.no_safety_backup), args.json)
        elif args.command == "git-restore":
            _print(server.restore_from_git_commit(args.commit, args.world, args.target, not args.no_safety_backup), args.json)
        elif args.command == "verify":
            _print(server.verify_backup(args.archive), args.json)
        elif args.command == "backups":
            _print(server.load_manifest()[: max(0, args.limit)], args.json)
        elif args.command == "diff":
            _print(server.diff_backups(args.a, args.b), args.json)
        elif args.command == "upload-release":
            _print(server.upload_to_github_release(args.archive), args.json)
        elif args.command == "config":
            cfg = server.load_json(server.CONFIG_PATH, {})
            if args.enable_auto is not None:
                cfg["enabled"] = args.enable_auto == "true"
            if args.interval is not None:
                cfg["interval_minutes"] = max(1, min(1440, args.interval))
            if args.max_backups is not None:
                cfg["max_backups"] = max(0, min(1000, args.max_backups))
            if args.world is not None:
                cfg["world_name"] = args.world
            if args.source is not None:
                cfg["source"] = args.source
            if args.saves_dir is not None:
                cfg["saves_dir"] = args.saves_dir
            if args.cloud_sync_dir is not None:
                cfg["cloud_sync_dir"] = args.cloud_sync_dir
            with server._STATE_LOCK:
                server.save_json(server.CONFIG_PATH, cfg)
            _print({"ok": True, "config": cfg}, args.json)
        return 0
    except Exception as exc:
        _print({"ok": False, "error": str(exc)}, True if args.json else False)
        return 1


if __name__ == "__main__":
    sys.exit(main())
