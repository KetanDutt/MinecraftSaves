"""Centralized environment and runtime configuration.

Override defaults via environment variables:
  MC_BACKUP_HOST   (default: 127.0.0.1)
  PORT             (default: 8765)
  MC_DIR_SIZE_TTL  (default: 30.0 seconds)
"""

from __future__ import annotations

import os
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parent.parent
BACKUPS_DIR = REPO_ROOT / "backups"
EAGLERCRAFT_DIR = REPO_ROOT / "eaglercraft_backups"
MANIFEST_PATH = BACKUPS_DIR / "manifest.json"
CONFIG_PATH = BACKUPS_DIR / "config.json"
DASHBOARD_DIR = REPO_ROOT / "dashboard"

VERSION = "1.1.0"


def _env_int(name: str, default: int) -> int:
    try:
        return int(os.environ.get(name, str(default)))
    except ValueError:
        return default


def _env_float(name: str, default: float) -> float:
    try:
        return float(os.environ.get(name, str(default)))
    except ValueError:
        return default


HOST = os.environ.get("MC_BACKUP_HOST", "127.0.0.1")
PORT = _env_int("PORT", 8765)
DIR_SIZE_TTL = _env_float("MC_DIR_SIZE_TTL", 30.0)

IGNORED_FILES = frozenset({"session.lock", "level.dat_old"})
IGNORED_SUFFIXES = (".dat_old",)
