"""Pure-Python Minecraft NBT parser and world content analyzer (zero external dependencies)."""

from __future__ import annotations

import gzip
import io
import json
import os
import struct
import zipfile
from pathlib import Path
from typing import Any

# NBT tag type IDs
TAG_END = 0
TAG_BYTE = 1
TAG_SHORT = 2
TAG_INT = 3
TAG_LONG = 4
TAG_FLOAT = 5
TAG_DOUBLE = 6
TAG_BYTE_ARRAY = 7
TAG_STRING = 8
TAG_LIST = 9
TAG_COMPOUND = 10
TAG_INT_ARRAY = 11
TAG_LONG_ARRAY = 12

MAX_NBT_DEPTH = 128
MAX_DECOMPRESSED_NBT_BYTES = 32 * 1024 * 1024  # level.dat / player .dat are a few KB in practice

GAME_MODES = {0: "Survival", 1: "Creative", 2: "Adventure", 3: "Spectator"}
DIFFICULTIES = {0: "Peaceful", 1: "Easy", 2: "Normal", 3: "Hard"}


class _Reader:
    def __init__(self, data: bytes) -> None:
        self.buf = io.BytesIO(data)

    def read(self, n: int) -> bytes:
        if n < 0:
            raise ValueError(f"Negative read length: {n}")
        b = self.buf.read(n)
        if len(b) < n:
            raise EOFError("Unexpected end of NBT data")
        return b

    def byte(self) -> int:
        return struct.unpack(">b", self.read(1))[0]

    def ubyte(self) -> int:
        return struct.unpack(">B", self.read(1))[0]

    def short(self) -> int:
        return struct.unpack(">h", self.read(2))[0]

    def ushort(self) -> int:
        return struct.unpack(">H", self.read(2))[0]

    def int(self) -> int:
        return struct.unpack(">i", self.read(4))[0]

    def long(self) -> int:
        return struct.unpack(">q", self.read(8))[0]

    def float(self) -> float:
        return struct.unpack(">f", self.read(4))[0]

    def double(self) -> float:
        return struct.unpack(">d", self.read(8))[0]

    def string(self) -> str:
        length = self.ushort()
        return self.read(length).decode("utf-8", errors="replace")

    def read_payload(self, tag_type: int, depth: int = 0) -> Any:
        if depth > MAX_NBT_DEPTH:
            raise ValueError("NBT nesting too deep")
        if tag_type == TAG_BYTE:
            return self.byte()
        if tag_type == TAG_SHORT:
            return self.short()
        if tag_type == TAG_INT:
            return self.int()
        if tag_type == TAG_LONG:
            return self.long()
        if tag_type == TAG_FLOAT:
            return self.float()
        if tag_type == TAG_DOUBLE:
            return self.double()
        if tag_type == TAG_BYTE_ARRAY:
            length = self.int()
            if length < 0:
                raise ValueError(f"Negative byte-array length: {length}")
            self.read(length)
            return f"<byte[{length}]>"
        if tag_type == TAG_STRING:
            return self.string()
        if tag_type == TAG_LIST:
            elem_type = self.ubyte()
            length = self.int()
            if length < 0:
                raise ValueError(f"Negative list length: {length}")
            return [self.read_payload(elem_type, depth + 1) for _ in range(length)]
        if tag_type == TAG_COMPOUND:
            out: dict[str, Any] = {}
            while True:
                t = self.ubyte()
                if t == TAG_END:
                    break
                name = self.string()
                out[name] = self.read_payload(t, depth + 1)
            return out
        if tag_type == TAG_INT_ARRAY:
            length = self.int()
            if length < 0:
                raise ValueError(f"Negative int-array length: {length}")
            return list(struct.unpack(f">{length}i", self.read(4 * length)))
        if tag_type == TAG_LONG_ARRAY:
            length = self.int()
            if length < 0:
                raise ValueError(f"Negative long-array length: {length}")
            self.read(8 * length)
            return f"<long[{length}]>"
        raise ValueError(f"Unknown NBT tag type: {tag_type}")


def parse_nbt_bytes(raw: bytes) -> dict[str, Any]:
    """Parse gzipped or uncompressed NBT bytes into a Python dict."""
    if raw[:2] == b"\x1f\x8b":
        with gzip.GzipFile(fileobj=io.BytesIO(raw)) as gz:
            raw = gz.read(MAX_DECOMPRESSED_NBT_BYTES + 1)
        if len(raw) > MAX_DECOMPRESSED_NBT_BYTES:
            raise ValueError("Decompressed NBT exceeds size limit")
    reader = _Reader(raw)
    root_type = reader.ubyte()
    if root_type != TAG_COMPOUND:
        return {}
    _root_name = reader.string()
    return reader.read_payload(TAG_COMPOUND)


def _format_playtime(ticks: int) -> str:
    seconds = max(0, int(ticks // 20))
    hours, rem = divmod(seconds, 3600)
    minutes, _ = divmod(rem, 60)
    if hours > 0:
        return f"{hours}h {minutes}m"
    return f"{minutes}m"


def _summarize_advancements(adv_data: dict[str, Any]) -> dict[str, Any]:
    completed: list[str] = []
    for key, val in adv_data.items():
        if key == "DataVersion" or not isinstance(val, dict):
            continue
        if key.startswith("minecraft:recipes/"):
            continue
        if val.get("done"):
            completed.append(key.replace("minecraft:", ""))
    highlights = [
        a for a in completed
        if any(a.startswith(p) for p in ("story/", "nether/", "end/", "adventure/", "husbandry/"))
    ]
    return {
        "completed_count": len(completed),
        "highlights": sorted(highlights)[-12:],
    }


def _num(v: Any) -> float:
    return v if isinstance(v, (int, float)) and not isinstance(v, bool) else 0


def _summarize_stats(stats_data: dict[str, Any]) -> dict[str, Any]:
    if not isinstance(stats_data, dict):
        return {
            "play_time_ticks": 0, "play_time": "0m", "deaths": 0, "mob_kills": 0,
            "jump_count": 0, "damage_dealt": 0, "damage_taken": 0, "walk_km": 0.0,
            "sprint_km": 0.0, "blocks_mined_total": 0, "items_crafted_total": 0,
            "top_mined": [], "top_killed": [],
        }
    stats = stats_data.get("stats", {}) if isinstance(stats_data.get("stats", {}), dict) else {}
    custom = stats.get("minecraft:custom", {}) if isinstance(stats.get("minecraft:custom", {}), dict) else {}
    mined = stats.get("minecraft:mined", {}) if isinstance(stats.get("minecraft:mined", {}), dict) else {}
    killed = stats.get("minecraft:killed", {}) if isinstance(stats.get("minecraft:killed", {}), dict) else {}
    crafted = stats.get("minecraft:crafted", {}) if isinstance(stats.get("minecraft:crafted", {}), dict) else {}

    top_mined = sorted(mined.items(), key=lambda kv: _num(kv[1]), reverse=True)[:5]
    top_killed = sorted(killed.items(), key=lambda kv: _num(kv[1]), reverse=True)[:5]

    return {
        "play_time_ticks": custom.get("minecraft:play_time", 0),
        "play_time": _format_playtime(custom.get("minecraft:play_time", 0)),
        "deaths": custom.get("minecraft:deaths", 0),
        "mob_kills": custom.get("minecraft:mob_kills", 0),
        "jump_count": custom.get("minecraft:jump", 0),
        "damage_dealt": custom.get("minecraft:damage_dealt", 0),
        "damage_taken": custom.get("minecraft:damage_taken", 0),
        "walk_km": round(custom.get("minecraft:walk_one_cm", 0) / 100000, 1),
        "sprint_km": round(custom.get("minecraft:sprint_one_cm", 0) / 100000, 1),
        "blocks_mined_total": sum(_num(v) for v in mined.values()),
        "items_crafted_total": sum(_num(v) for v in crafted.values()),
        "top_mined": [{"id": k.replace("minecraft:", ""), "count": v} for k, v in top_mined],
        "top_killed": [{"id": k.replace("minecraft:", ""), "count": v} for k, v in top_killed],
    }


def _extract_level_summary(level_nbt: dict[str, Any]) -> dict[str, Any]:
    data = level_nbt.get("Data", level_nbt)
    version = data.get("Version", {})
    world_gen = data.get("WorldGenSettings", {})
    player = data.get("Player", {})
    if not isinstance(player, dict):
        player = {}

    inventory = player.get("Inventory", [])
    if not isinstance(inventory, list):
        inventory = []
    notable_items: list[dict[str, Any]] = []
    for item in inventory[:40]:
        if isinstance(item, dict) and "id" in item:
            notable_items.append({
                "id": str(item["id"]).replace("minecraft:", ""),
                "count": item.get("count", item.get("Count", 1)),
            })

    pos = player.get("Pos", [0, 0, 0])
    if isinstance(pos, list) and len(pos) >= 3:
        pos_rounded = [round(float(pos[0]), 1), round(float(pos[1]), 1), round(float(pos[2]), 1)]
    else:
        pos_rounded = None

    raw_seed = world_gen.get("seed", "") if isinstance(world_gen, dict) else ""
    if raw_seed in ("", None) and "RandomSeed" in data:
        raw_seed = data.get("RandomSeed", "")

    # Minecraft 26.x uses difficulty_settings & spawn compound
    diff_val = data.get("Difficulty")
    if diff_val is None and isinstance(data.get("difficulty_settings"), dict):
        diff_val = data["difficulty_settings"].get("difficulty", 2)
    difficulty_str = diff_val.capitalize() if isinstance(diff_val, str) else DIFFICULTIES.get(diff_val if diff_val is not None else 2, str(diff_val))

    spawn_compound = data.get("spawn")
    if isinstance(spawn_compound, dict) and isinstance(spawn_compound.get("pos"), list) and len(spawn_compound["pos"]) >= 3:
        spawn_list = [int(spawn_compound["pos"][0]), int(spawn_compound["pos"][1]), int(spawn_compound["pos"][2])]
    else:
        spawn_list = [data.get("SpawnX", 0), data.get("SpawnY", 0), data.get("SpawnZ", 0)]

    return {
        "level_name": data.get("LevelName", "Unknown"),
        "version": version.get("Name", "Unknown") if isinstance(version, dict) else (f"Eaglercraft (1.8.x / serial {data.get('eaglerVersionSerial')})" if "eaglerVersionSerial" in data else "Unknown"),
        "game_mode": GAME_MODES.get(data.get("GameType", 0), str(data.get("GameType", "?"))),
        "difficulty": difficulty_str,
        "hardcore": bool(data.get("hardcore", False)),
        "allow_commands": bool(data.get("allowCommands", False)),
        "seed": str(raw_seed),
        "day_time": data.get("DayTime", 0),
        "minecraft_days": int(data.get("DayTime", 0) // 24000) if data.get("DayTime") else 0,
        "last_played_ms": data.get("LastPlayed", 0),
        "spawn": spawn_list,
        "player_pos": pos_rounded,
        "player_dimension": str(player.get("Dimension", "minecraft:overworld")).replace("minecraft:", ""),
        "player_health": round(float(player.get("Health", 0)), 1) if "Health" in player else None,
        "player_xp_level": player.get("XpLevel", 0) if "XpLevel" in player else None,
        "inventory_count": len(inventory),
        "inventory_preview": notable_items[:12],
    }


def _parse_region_coord(filename: str) -> list[int] | None:
    """Parse 'r.X.Z.mca' into [X, Z]."""
    parts = filename.split(".")
    if len(parts) == 4 and parts[0] == "r" and parts[3] == "mca":
        try:
            return [int(parts[1]), int(parts[2])]
        except ValueError:
            return None
    return None


def analyze_world_dir(world_path: Path) -> dict[str, Any]:
    """Analyze an extracted Minecraft world folder."""
    summary: dict[str, Any] = {
        "name": world_path.name,
        "path": str(world_path),
        "size_bytes": 0,
        "size_mb": 0.0,
        "file_count": 0,
        "has_icon": (world_path / "icon.png").is_file(),
        "regions": {"overworld": 0, "nether": 0, "end": 0},
        "region_coords": {"overworld": [], "nether": [], "end": []},
        "level": {},
        "stats": {},
        "advancements": {},
        "players": [],
    }

    for root, _dirs, files in os.walk(world_path):
        rel_root = Path(root).relative_to(world_path)
        for fname in files:
            fpath = Path(root) / fname
            try:
                summary["size_bytes"] += fpath.stat().st_size
            except OSError:
                pass
            summary["file_count"] += 1
            if fname.endswith(".mca") and rel_root.name == "region":
                parts = rel_root.parts
                coord = _parse_region_coord(fname)
                if parts == ("region",) or parts == ("dimensions", "minecraft", "overworld", "region"):
                    summary["regions"]["overworld"] += 1
                    if coord:
                        summary["region_coords"]["overworld"].append(coord)
                elif parts == ("DIM-1", "region") or parts == ("dimensions", "minecraft", "the_nether", "region"):
                    summary["regions"]["nether"] += 1
                    if coord:
                        summary["region_coords"]["nether"].append(coord)
                elif parts == ("DIM1", "region") or parts == ("dimensions", "minecraft", "the_end", "region"):
                    summary["regions"]["end"] += 1
                    if coord:
                        summary["region_coords"]["end"].append(coord)

    summary["size_mb"] = round(summary["size_bytes"] / (1024 * 1024), 2)

    level_dat = world_path / "level.dat"
    if level_dat.is_file():
        try:
            summary["level"] = _extract_level_summary(parse_nbt_bytes(level_dat.read_bytes()))
        except Exception as exc:
            summary["level"] = {"error": str(exc)}

    # Minecraft 26.x stores player NBT in players/data/<uuid>.dat instead of level.dat's Player tag
    if summary["level"] and not summary["level"].get("inventory_count"):
        for pd_dir in (world_path / "players" / "data", world_path / "playerdata"):
            if not pd_dir.is_dir():
                continue
            pd_files = sorted(pd_dir.glob("*.dat"))
            if not pd_files:
                continue
            try:
                pd = parse_nbt_bytes(pd_files[0].read_bytes())
                pos = pd.get("Pos", [0, 0, 0])
                inv = pd.get("Inventory", [])
                summary["level"]["player_pos"] = [round(float(pos[0]), 1), round(float(pos[1]), 1), round(float(pos[2]), 1)] if isinstance(pos, list) and len(pos) >= 3 else None
                summary["level"]["player_dimension"] = str(pd.get("Dimension", "minecraft:overworld")).replace("minecraft:", "")
                summary["level"]["player_health"] = round(float(pd.get("Health", 0)), 1) if "Health" in pd else None
                summary["level"]["player_xp_level"] = pd.get("XpLevel", 0) if "XpLevel" in pd else None
                summary["level"]["inventory_count"] = len(inv)
                summary["level"]["inventory_preview"] = [
                    {"id": str(item["id"]).replace("minecraft:", ""), "count": item.get("count", item.get("Count", 1))}
                    for item in inv[:12]
                    if isinstance(item, dict) and "id" in item
                ]
                break
            except Exception:
                pass

    players_map: dict[str, dict[str, Any]] = {}
    for stats_dir in (world_path / "stats", world_path / "players" / "stats"):
        if stats_dir.is_dir():
            for jf in sorted(stats_dir.glob("*.json")):
                uuid = jf.stem
                try:
                    parsed = _summarize_stats(json.loads(jf.read_text(encoding="utf-8")))
                    players_map.setdefault(uuid, {"uuid": uuid})["stats"] = parsed
                    if not summary["stats"]:
                        summary["stats"] = parsed
                except Exception:
                    pass

    for adv_dir in (world_path / "advancements", world_path / "players" / "advancements"):
        if adv_dir.is_dir():
            for jf in sorted(adv_dir.glob("*.json")):
                uuid = jf.stem
                try:
                    parsed = _summarize_advancements(json.loads(jf.read_text(encoding="utf-8")))
                    players_map.setdefault(uuid, {"uuid": uuid})["advancements"] = parsed
                    if not summary["advancements"]:
                        summary["advancements"] = parsed
                except Exception:
                    pass

    summary["players"] = list(players_map.values())
    return summary


def analyze_world_zip(zip_path: Path) -> dict[str, Any]:
    """Analyze a zipped Minecraft world backup without extracting it."""
    summary: dict[str, Any] = {
        "name": zip_path.stem,
        "archive_size_bytes": zip_path.stat().st_size,
        "archive_size_mb": round(zip_path.stat().st_size / (1024 * 1024), 2),
        "regions": {"overworld": 0, "nether": 0, "end": 0},
        "level": {},
        "stats": {},
        "advancements": {},
    }
    try:
        with zipfile.ZipFile(zip_path, "r") as zf:
            names = zf.namelist()
            level_entry = None
            stats_entry = None
            adv_entry = None
            level_candidates: list[str] = []
            for n in names:
                norm = n.replace("\\", "/")
                if norm.endswith("/level.dat") or norm == "level.dat":
                    level_candidates.append(n)
                elif "/stats/" in norm and norm.endswith(".json") and stats_entry is None:
                    stats_entry = n
                elif "/advancements/" in norm and norm.endswith(".json") and adv_entry is None:
                    adv_entry = n
                elif norm.endswith(".mca") and "/region/" in norm:
                    if "/DIM-1/region/" in norm or "/the_nether/region/" in norm:
                        summary["regions"]["nether"] += 1
                    elif "/DIM1/region/" in norm or "/the_end/region/" in norm:
                        summary["regions"]["end"] += 1
                    else:
                        summary["regions"]["overworld"] += 1

            # Shallowest level.dat is the world root; deeper ones are nested copies.
            if level_candidates:
                level_entry = min(level_candidates, key=lambda n: n.replace("\\", "/").count("/"))

            # Parse each section independently so one corrupt entry cannot mask the rest.
            if level_entry:
                try:
                    summary["level"] = _extract_level_summary(parse_nbt_bytes(zf.read(level_entry)))
                except Exception as exc:
                    summary["level"] = {"error": str(exc)}
            if stats_entry:
                try:
                    summary["stats"] = _summarize_stats(json.loads(zf.read(stats_entry).decode("utf-8")))
                except Exception:
                    pass
            if adv_entry:
                try:
                    summary["advancements"] = _summarize_advancements(json.loads(zf.read(adv_entry).decode("utf-8")))
                except Exception:
                    pass
    except Exception as exc:
        summary["error"] = str(exc)

    return summary
