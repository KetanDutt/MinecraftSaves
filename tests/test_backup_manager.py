"""Automated tests for nbt_analyzer and server safety helpers (stdlib unittest)."""

from __future__ import annotations

import gzip
import struct
import sys
import tempfile
import unittest
from pathlib import Path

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


if __name__ == "__main__":
    unittest.main()
