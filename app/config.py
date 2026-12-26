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

HOST = os.environ.get("MC_BACKUP_HOST", "127.0.0.1")
PORT = int(os.environ.get("PORT", "8765"))
DIR_SIZE_TTL = float(os.environ.get("MC_DIR_SIZE_TTL", "30.0"))

IGNORED_FILES = frozenset({"session.lock", "level.dat_old"})
IGNORED_SUFFIXES = (".dat_old",)
