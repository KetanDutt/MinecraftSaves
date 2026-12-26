"""Automated tests for nbt_analyzer and server safety helpers (stdlib unittest)."""

from __future__ import annotations

import datetime as dt_module
import gzip
import io
import os
import shutil
import struct
import subprocess
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import nbt_analyzer
import server


def _nbt_string(s: str) -> bytes:
    b = s.encode("utf-8")
    return struct.pack(">H", len(b)) + b


def _build_minimal_level_dat(name: str = "TestWorld") -> bytes:
    # TAG_Compound "" { TAG_Compound "Data" { TAG_String "LevelName" name, TAG_Int "GameType" 0 } }
    inner = (
        bytes([nbt_analyzer.TAG_STRING]) + _nbt_string("LevelName") + _nbt_string(name)
        + bytes([nbt_analyzer.TAG_INT]) + _nbt_string("GameType") + struct.pack(">i", 0)
        + bytes([nbt_analyzer.TAG_END])
    )
    root = (
        bytes([nbt_analyzer.TAG_COMPOUND]) + _nbt_string("")
        + bytes([nbt_analyzer.TAG_COMPOUND]) + _nbt_string("Data") + inner
        + bytes([nbt_analyzer.TAG_END])
    )
    return gzip.compress(root)


class TestNBTAnalyzer(unittest.TestCase):
    def test_parse_minimal_nbt(self) -> None:
        parsed = nbt_analyzer.parse_nbt_bytes(_build_minimal_level_dat("MyTest"))
        self.assertEqual(parsed["Data"]["LevelName"], "MyTest")
        self.assertEqual(parsed["Data"]["GameType"], 0)

    def test_parse_region_coord(self) -> None:
        self.assertEqual(nbt_analyzer._parse_region_coord("r.-3.12.mca"), [-3, 12])
        self.assertIsNone(nbt_analyzer._parse_region_coord("invalid.mca"))

    def test_corrupt_bytes_raises(self) -> None:
        with self.assertRaises(Exception):
            nbt_analyzer.parse_nbt_bytes(b"\x0a\x00\x00\x08\x00\x10short")


class TestServerSafety(unittest.TestCase):
    def test_path_traversal_blocked(self) -> None:
        self.assertIsNone(server.resolve_world_path("repo", "../../etc"))
        self.assertIsNone(server.resolve_world_path("unknown", "My New World"))

    def test_is_world_locked_unlocked_file(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            p = Path(td)
            (p / "session.lock").write_bytes(b"12345")
            self.assertFalse(server.is_world_locked(p))



def _nested_nbt(depth: int) -> bytes:
    inner = b"\x00"
    for _ in range(depth):
        inner = b"\x0a\x00\x00" + inner
    return b"\x0a\x00\x00" + inner


class TestNBTRobustness(unittest.TestCase):
    def test_deep_nesting_rejected_cleanly(self) -> None:
        with self.assertRaises(ValueError):
            nbt_analyzer.parse_nbt_bytes(_nested_nbt(5000))

    def test_negative_byte_array_length_rejected(self) -> None:
        raw = (
            b"\x0a\x00\x00"
            b"\x07\x00\x01x"
            b"\xff\xff\xff\xff"
            b"\x03\x00\x01y\x00\x00\x00\x2a"
            b"\x00"
        )
        with self.assertRaises(ValueError):
            nbt_analyzer.parse_nbt_bytes(raw)

    def test_negative_list_length_rejected(self) -> None:
        raw = (
            b"\x0a\x00\x00"
            b"\x09\x00\x01x\x03\xff\xff\xff\xff"
            b"\x00"
        )
        with self.assertRaises(ValueError):
            nbt_analyzer.parse_nbt_bytes(raw)

    def test_gzip_bomb_capped(self) -> None:
        bomb = gzip.compress(b"\x00" * (nbt_analyzer.MAX_DECOMPRESSED_NBT_BYTES + 1024 * 1024))
        with self.assertRaises(ValueError):
            nbt_analyzer.parse_nbt_bytes(bomb)

    def test_stats_with_non_dict_sections(self) -> None:
        out = nbt_analyzer._summarize_stats({"stats": {"minecraft:custom": None, "minecraft:mined": {"x": "bad"}}})
        self.assertEqual(out["blocks_mined_total"], 0)
        self.assertEqual(nbt_analyzer._summarize_stats([])["deaths"], 0)


class TestZipAnalyzer(unittest.TestCase):
    def _write_zip(self, td: Path) -> Path:
        zp = td / "w26.zip"
        level = _build_minimal_level_dat("ZipWorld")
        with zipfile.ZipFile(zp, "w") as zf:
            zf.writestr("World/level.dat", level)
            zf.writestr("World/dimensions/minecraft/the_nether/region/r.0.0.mca", b"x")
            zf.writestr("World/dimensions/minecraft/the_end/region/r.0.0.mca", b"x")
            zf.writestr("World/dimensions/minecraft/overworld/region/r.0.0.mca", b"x")
            zf.writestr("World/stats/bad.json", "{not json")
            zf.writestr("World/nested/deep/level.dat", b"garbage")
        return zp

    def test_26x_region_classification_and_section_isolation(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            a = nbt_analyzer.analyze_world_zip(self._write_zip(Path(td)))
        self.assertEqual(a["regions"], {"overworld": 1, "nether": 1, "end": 1})
        self.assertEqual(a["level"]["level_name"], "ZipWorld")
        self.assertNotIn("error", a)
        self.assertEqual(a["stats"], {})


class _TmpServerPaths(unittest.TestCase):
    """Patch server path globals into a temp tree for restore/backup tests."""

    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory()
        self.addCleanup(self._td.cleanup)
        self.root = Path(self._td.name)
        self.backups_dir = self.root / "backups"
        self.saves_dir = self.root / "saves"
        self.backups_dir.mkdir()
        self.saves_dir.mkdir()
        self.manifest_path = self.backups_dir / "manifest.json"
        self.config_path = self.backups_dir / "config.json"
        self._patchers = [
            mock.patch.object(server, "BACKUPS_DIR", self.backups_dir),
            mock.patch.object(server, "MANIFEST_PATH", self.manifest_path),
            mock.patch.object(server, "CONFIG_PATH", self.config_path),
            mock.patch.object(server, "get_mc_saves_dir", lambda: self.saves_dir),
        ]
        for patcher in self._patchers:
            patcher.start()
            self.addCleanup(patcher.stop)

    def make_live_world(self, name: str = "MyWorld") -> Path:
        world = self.saves_dir / name
        world.mkdir(parents=True, exist_ok=True)
        (world / "level.dat").write_bytes(_build_minimal_level_dat(name))
        return world

    def make_zip(self, entries: dict[str, bytes], filename: str = "backup.zip") -> str:
        zp = self.backups_dir / filename
        with zipfile.ZipFile(zp, "w", compression=zipfile.ZIP_STORED) as zf:
            for arc, data in entries.items():
                zf.writestr(arc, data)
        return filename


def _fixed_datetime():
    fixed = dt_module.datetime(2026, 1, 1, tzinfo=dt_module.timezone.utc)

    class FakeDT:
        @staticmethod
        def now(tz=None):
            return fixed

    return FakeDT


class TestWorldCacheSignature(_TmpServerPaths):
    def test_new_region_file_invalidates_cache(self) -> None:
        world = self.saves_dir / "W"
        (world / "region").mkdir(parents=True)
        (world / "level.dat").write_bytes(_build_minimal_level_dat("W"))
        (world / "region" / "r.0.0.mca").write_bytes(b"x" * 10)
        server._WORLD_CACHE.clear()
        first = server.get_cached_world_analysis(world)
        self.assertIs(server.get_cached_world_analysis(world), first)
        (world / "region" / "r.5.-3.mca").write_bytes(b"y" * 10)
        second = server.get_cached_world_analysis(world)
        self.assertEqual(second["regions"]["overworld"], 2)
        server._WORLD_CACHE.clear()


class TestPathValidation(unittest.TestCase):
    def test_direct_child_rejects_traversal_and_subdirs(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            for bad in ("../secret.zip", "sub/x.zip", "x.txt", ".", "..", ""):
                with self.assertRaises(ValueError, msg=bad):
                    server._resolve_direct_child(base, bad, (".zip",))
            self.assertEqual(server._resolve_direct_child(base, "ok.zip", (".zip",)), (base / "ok.zip").resolve())

    def test_target_name_validation(self) -> None:
        for bad in (".", "..", "", "  ", "a/b", "a\\b"):
            with self.assertRaises(ValueError, msg=repr(bad)):
                server._validate_target_name(bad)
        self.assertEqual(server._validate_target_name(" My World "), "My World")

    def test_unique_archive_name(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            with mock.patch.object(server, "BACKUPS_DIR", Path(td)):
                self.assertEqual(server._unique_archive_name("W", "20260101-000000"), "W__20260101-000000.zip")
                Path(td, "W__20260101-000000.zip").write_bytes(b"x")
                self.assertEqual(server._unique_archive_name("W", "20260101-000000"), "W__20260101-000000-2.zip")


class TestCreateBackupHardening(_TmpServerPaths):
    def test_same_second_backups_do_not_collide(self) -> None:
        self.make_live_world("Collide")
        with mock.patch.object(server, "datetime", _fixed_datetime()):
            e1 = server.create_backup("live", "Collide")
            e2 = server.create_backup("live", "Collide")
        self.assertNotEqual(e1["archive_file"], e2["archive_file"])
        self.assertEqual(len(server.load_manifest()), 2)
        self.assertEqual(len(list(self.backups_dir.glob("*.zip"))), 2)

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0, "root can read chmod-0 files")
    def test_failed_backup_leaves_no_partial_archive(self) -> None:
        world = self.make_live_world("BadRead")
        secret = world / "secret.dat"
        secret.write_bytes(b"classified")
        secret.chmod(0)
        try:
            with self.assertRaises(OSError):
                server.create_backup("live", "BadRead")
        finally:
            secret.chmod(0o644)
        self.assertEqual(list(self.backups_dir.glob("*.zip")), [])
        self.assertEqual(server.load_manifest(), [])

    def test_cloud_copy_failure_does_not_fail_backup(self) -> None:
        self.make_live_world("Cloudy")
        cloud = self.root / "cloud"
        cloud.mkdir()
        # A broken symlink at the destination name makes copy2 fail.
        (cloud / "Cloudy__20260101-000000.zip").symlink_to(cloud / "missing-dir" / "x.zip")
        server.save_json(self.config_path, {"cloud_sync_dir": str(cloud)})
        with mock.patch.object(server, "datetime", _fixed_datetime()):
            entry = server.create_backup("live", "Cloudy")
        self.assertIsNone(entry["cloud_synced_to"])
        self.assertTrue((self.backups_dir / entry["archive_file"]).is_file())


class TestRetentionOrdering(_TmpServerPaths):
    def test_keeps_newest_by_created_at_not_manifest_position(self) -> None:
        entries = []
        for fn, day in [("old.zip", "2026-01-01"), ("new.zip", "2026-01-03"), ("mid.zip", "2026-01-02")]:
            (self.backups_dir / fn).write_bytes(b"x")
            entries.append({"id": fn, "world_name": "W", "archive_file": fn, "created_at": f"{day}T00:00:00+00:00"})
        server.save_json(self.manifest_path, entries)
        server.apply_retention("W", 1)
        remaining = [m["id"] for m in server.load_manifest()]
        self.assertEqual(remaining, ["new.zip"])
        self.assertTrue((self.backups_dir / "new.zip").is_file())
        self.assertFalse((self.backups_dir / "old.zip").exists())


class TestRestoreStaging(_TmpServerPaths):
    def test_restore_replaces_world_and_leaves_no_staging(self) -> None:
        name = self.make_zip({
            "MyWorld/level.dat": _build_minimal_level_dat("MyWorld"),
            "MyWorld/region/r.0.0.mca": b"chunk",
        })
        dest = self.saves_dir / "Target"
        dest.mkdir()
        (dest / "level.dat").write_bytes(b"old")
        (dest / "old.txt").write_text("stale")
        server.restore_backup(name, target_name="Target", safety_backup=False)
        self.assertTrue((dest / "level.dat").is_file())
        self.assertFalse((dest / "old.txt").exists())
        self.assertTrue((dest / "region" / "r.0.0.mca").is_file())
        self.assertEqual([p for p in self.saves_dir.iterdir() if p.name.startswith(".restore-staging-")], [])

    def test_corrupt_archive_leaves_existing_world_intact(self) -> None:
        name = self.make_zip({
            "MyWorld/level.dat": _build_minimal_level_dat("MyWorld"),
            "MyWorld/payload.bin": b"hello world hello world",
        })
        zp = self.backups_dir / name
        data = bytearray(zp.read_bytes())
        idx = data.find(b"hello world hello world")
        self.assertGreaterEqual(idx, 0)
        data[idx] ^= 0xFF
        zp.write_bytes(bytes(data))
        dest = self.saves_dir / "Target"
        dest.mkdir()
        (dest / "keep.txt").write_text("precious")
        with self.assertRaises(zipfile.BadZipFile):
            server.restore_backup(name, target_name="Target", safety_backup=False)
        self.assertEqual((dest / "keep.txt").read_text(), "precious")
        self.assertEqual([p for p in self.saves_dir.iterdir() if p.name.startswith(".restore-staging-")], [])

    def test_archive_without_level_dat_rejected_and_dest_intact(self) -> None:
        name = self.make_zip({"W/readme.txt": b"hi"})
        dest = self.saves_dir / "Target"
        dest.mkdir()
        (dest / "keep.txt").write_text("precious")
        with self.assertRaises(ValueError):
            server.restore_backup(name, target_name="Target", safety_backup=False)
        self.assertEqual((dest / "keep.txt").read_text(), "precious")

    def test_flat_zip_uses_default_folder_name(self) -> None:
        name = self.make_zip({"level.dat": _build_minimal_level_dat("Flat")})
        result = server.restore_backup(name, safety_backup=False)
        self.assertTrue((self.saves_dir / "Restored World" / "level.dat").is_file())
        self.assertEqual(result["world_name"], "Restored World")

    def test_dot_target_rejected(self) -> None:
        name = self.make_zip({"MyWorld/level.dat": _build_minimal_level_dat("MyWorld")})
        sentinel = self.saves_dir / "keep.txt"
        sentinel.write_text("precious")
        with self.assertRaises(ValueError):
            server.restore_backup(name, target_name=".", safety_backup=False)
        self.assertEqual(sentinel.read_text(), "precious")

    def test_traversal_archive_name_rejected(self) -> None:
        with self.assertRaises(ValueError):
            server.restore_backup("../manifest.json", safety_backup=False)

    def test_repo_restore_dot_target_rejected(self) -> None:
        repo = self.root / "repo"
        world = repo / "RepoW"
        world.mkdir(parents=True)
        (world / "level.dat").write_bytes(_build_minimal_level_dat("RepoW"))
        sentinel = self.saves_dir / "keep.txt"
        sentinel.write_text("precious")
        with mock.patch.object(server, "REPO_ROOT", repo):
            with self.assertRaises(ValueError):
                server.restore_repo_world("RepoW", target_name=".", safety_backup=False)
        self.assertEqual(sentinel.read_text(), "precious")


@unittest.skipUnless(shutil.which("git"), "git not available")
class TestGitRestoreStaging(_TmpServerPaths):
    def setUp(self) -> None:
        super().setUp()
        self.repo = self.root / "gitrepo"
        self.repo.mkdir()
        world = self.repo / "GitWorld"
        world.mkdir()
        (world / "level.dat").write_bytes(_build_minimal_level_dat("GitWorld"))
        (world / "note.txt").write_text("from commit")
        for cmd in (
            ["git", "init", "-q"],
            ["git", "add", "-A"],
            ["git", "-c", "user.email=t@t", "-c", "user.name=t", "commit", "-qm", "world"],
        ):
            subprocess.run(cmd, cwd=str(self.repo), check=True, capture_output=True)
        self.commit = subprocess.check_output(
            ["git", "rev-parse", "HEAD"], cwd=str(self.repo), text=True
        ).strip()

    def test_missing_world_in_commit_leaves_dest_intact(self) -> None:
        dest_name = f"NoSuchWorld ({self.commit})"
        dest = self.saves_dir / dest_name
        dest.mkdir(parents=True)
        (dest / "keep.txt").write_text("precious")
        with mock.patch.object(server, "REPO_ROOT", self.repo):
            with self.assertRaises(RuntimeError):
                server.restore_from_git_commit(self.commit, "NoSuchWorld", safety_backup=False)
        self.assertEqual((dest / "keep.txt").read_text(), "precious")

    def test_successful_git_restore_takes_safety_backup(self) -> None:
        dest = self.saves_dir / "GitWorld"
        dest.mkdir()
        (dest / "level.dat").write_bytes(_build_minimal_level_dat("GitWorld"))
        (dest / "stale.txt").write_text("old")
        with mock.patch.object(server, "REPO_ROOT", self.repo):
            result = server.restore_from_git_commit(
                self.commit, "GitWorld", target_name="GitWorld", safety_backup=True
            )
        self.assertIsNotNone(result["safety_backup"])
        self.assertTrue((dest / "note.txt").is_file())
        self.assertFalse((dest / "stale.txt").exists())
        self.assertTrue((self.backups_dir / result["safety_backup"]).is_file())


class TestRequestJsonBounds(unittest.TestCase):
    def _handler(self, headers: dict, body: bytes) -> server.Handler:
        h = server.Handler.__new__(server.Handler)
        h.headers = headers
        h.rfile = io.BytesIO(body)
        return h

    def test_oversized_body_rejected(self) -> None:
        h = self._handler({"Content-Length": str(server.MAX_JSON_BODY_BYTES + 1)}, b"")
        with self.assertRaises(ValueError):
            h._read_json()

    def test_non_object_body_rejected(self) -> None:
        h = self._handler({"Content-Length": "2"}, b"[]")
        with self.assertRaises(ValueError):
            h._read_json()

    def test_valid_object_body(self) -> None:
        body = b'{"a": 1}'
        h = self._handler({"Content-Length": str(len(body))}, body)
        self.assertEqual(h._read_json(), {"a": 1})


class TestAtomicJson(unittest.TestCase):
    def test_roundtrip_and_no_temp_leftovers(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "cfg.json"
            server.save_json(path, {"a": 1})
            self.assertEqual(server.load_json(path, {}), {"a": 1})
            self.assertEqual(list(Path(td).glob("*.tmp")), [])

    def test_corrupt_file_preserved_and_default_returned(self) -> None:
        with tempfile.TemporaryDirectory() as td:
            path = Path(td) / "manifest.json"
            path.write_text("{not json", encoding="utf-8")
            self.assertEqual(server.load_json(path, []), [])
            corrupt = Path(td) / "manifest.json.corrupt"
            self.assertTrue(corrupt.is_file())
            self.assertEqual(corrupt.read_text(encoding="utf-8"), "{not json")


@unittest.skipUnless(hasattr(os, "name") and os.name != "nt", "POSIX flock semantics")
class TestWorldLockedFlock(unittest.TestCase):
    def test_held_flock_means_locked(self) -> None:
        fcntl = __import__("fcntl")
        with tempfile.TemporaryDirectory() as td:
            world = Path(td)
            lock = world / "session.lock"
            lock.write_bytes(b"12345")
            self.assertFalse(server.is_world_locked(world))
            with open(lock, "r+b") as fh:
                fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                self.assertTrue(server.is_world_locked(world))
            self.assertFalse(server.is_world_locked(world))


class TestOpenFolderNative(unittest.TestCase):
    @unittest.skipIf(hasattr(os, "startfile"), "Windows startfile path")
    def test_opener_invoked_or_clear_error(self) -> None:
        calls = []

        def fake_popen(args, **kwargs):
            calls.append(args)
            return mock.Mock()

        with tempfile.TemporaryDirectory() as td:
            target = Path(td)
            with mock.patch.object(server.shutil, "which", return_value="/usr/bin/xdg-open"), \
                 mock.patch.object(server.subprocess, "Popen", fake_popen):
                opener = server._open_folder_native(target)
            self.assertTrue(calls and str(calls[0][-1]) == str(target))
            self.assertIn(opener, ("xdg-open", "open"))
            with mock.patch.object(server.shutil, "which", return_value=None):
                with self.assertRaises(RuntimeError):
                    server._open_folder_native(target)


if __name__ == "__main__":
    unittest.main()
