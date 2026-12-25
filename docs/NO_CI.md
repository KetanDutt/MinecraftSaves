# Policy: No GitHub Workflows or CI

> **IMPORTANT:** Do **not** add GitHub Actions workflows (`.github/workflows/`) or any CI/CD pipelines to this repository in the future.

## Rationale
- This repository stores personal Minecraft world backups and a local desktop dashboard (`server.py` / `cli.py`).
- Automated CI runs are unnecessary and risk wasting runner minutes or exposing local backup configuration.
- Run local checks directly instead:
  ```powershell
  python -m py_compile nbt_analyzer.py server.py cli.py
  python -m unittest tests/test_backup_manager.py -v
  ```
