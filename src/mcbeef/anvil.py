"""Direct read/write engine for Minecraft Java 26.3+ (DataVersion 5023) Anvil (.mca) worlds."""
from __future__ import annotations

from collections import defaultdict
import gzip
from pathlib import Path
import struct
from typing import Any
import zlib

import numpy as np

from .nbt import (
    Byte,
    Float,
    Int,
    IntArray,
    ListTag,
    Long,
    LongArray,
    TAG_COMPOUND,
    TAG_INT,
    TAG_LIST,
    TAG_STRING,
    dumps_nbt,
    loads_nbt,
    read_gzip_nbt,
    write_gzip_nbt,
)

DATA_VERSION_26_3 = 5023

# Blocks that require a minimal block_entities compound when written directly to chunks
AUTO_BLOCK_ENTITIES = {
    "minecraft:chest",
    "minecraft:trapped_chest",
    "minecraft:barrel",
    "minecraft:lectern",
    "minecraft:hopper",
    "minecraft:dispenser",
    "minecraft:dropper",
    "minecraft:furnace",
    "minecraft:blast_furnace",
    "minecraft:smoker",
    "minecraft:shulker_box",
    "minecraft:decorated_pot",
    "minecraft:chiseled_bookshelf",
    "minecraft:bell",
    "minecraft:beacon",
    "minecraft:ender_chest",
}

NON_MOTION_BLOCKING = {
    "minecraft:air",
    "minecraft:cave_air",
    "minecraft:void_air",
    "minecraft:short_grass",
    "minecraft:tall_grass",
    "minecraft:fern",
    "minecraft:dead_bush",
    "minecraft:stone_button",
    "minecraft:oak_button",
    "minecraft:birch_button",
    "minecraft:torch",
    "minecraft:wall_torch",
    "minecraft:red_banner",
    "minecraft:blue_banner",
    "minecraft:white_banner",
    "minecraft:red_wall_banner",
    "minecraft:blue_wall_banner",
    "minecraft:white_wall_banner",
    "minecraft:tube_coral_fan",
    "minecraft:brain_coral_fan",
    "minecraft:bubble_coral_fan",
    "minecraft:horn_coral_fan",
    "minecraft:fire_coral_fan",
    "minecraft:tube_coral_wall_fan",
    "minecraft:brain_coral_wall_fan",
    "minecraft:bubble_coral_wall_fan",
    "minecraft:horn_coral_wall_fan",
    "minecraft:fire_coral_wall_fan",
}


def parse_block_spec(spec: str) -> tuple[str, dict[str, str]]:
    """Parse 'cut_sandstone' or 'minecraft:stone_button[face=wall,facing=south]' -> (id, props)."""
    s = spec.strip()
    props: dict[str, str] = {}
    if "[" in s and s.endswith("]"):
        base, p_raw = s[:-1].split("[", 1)
        for part in p_raw.split(","):
            part = part.strip()
            if "=" in part:
                k, v = part.split("=", 1)
                props[k.strip()] = v.strip()
    else:
        base = s
    if ":" not in base:
        base = f"minecraft:{base}"
    return base, props


def format_block_spec(block_id: str, props: dict[str, str] | None = None) -> str:
    if ":" not in block_id:
        block_id = f"minecraft:{block_id}"
    if not props:
        return block_id
    p_str = ",".join(f"{k}={props[k]}" for k in sorted(props))
    return f"{block_id}[{p_str}]"


def _encode_palette_26_3(specs: list[str]) -> ListTag:
    parsed = [parse_block_spec(s) for s in specs]
    if all(not p for _, p in parsed):
        return ListTag(TAG_STRING, [bid for bid, _ in parsed])
    # Minecraft 26.3 heterogeneous NbtOps list encoding:
    # simple blocks -> {"": "minecraft:..."}, blocks with properties -> {"id": "...", "properties": {...}}
    items: list[dict[str, Any]] = []
    for bid, props in parsed:
        if props:
            items.append({"id": bid, "properties": dict(props)})
        else:
            items.append({"": bid})
    return ListTag(TAG_COMPOUND, items)


def _decode_palette_entry(entry: Any) -> str:
    if isinstance(entry, str):
        return entry if ":" in entry else f"minecraft:{entry}"
    if isinstance(entry, dict):
        if "" in entry:
            return str(entry[""])
        if "id" in entry:
            return format_block_spec(str(entry["id"]), entry.get("properties") or {})
        if "Name" in entry:
            return format_block_spec(str(entry["Name"]), entry.get("Properties") or {})
    return "minecraft:air"


def _pack_indices_u64(indices: np.ndarray, bits: int) -> LongArray:
    per_long = 64 // bits
    n_items = indices.size
    n_longs = (n_items + per_long - 1) // per_long
    padded = np.zeros(n_longs * per_long, dtype=np.uint64)
    padded[:n_items] = indices.astype(np.uint64)
    mat = padded.reshape(n_longs, per_long)
    shifts = (np.arange(per_long, dtype=np.uint64) * np.uint64(bits))[None, :]
    packed_i64 = np.bitwise_or.reduce(mat << shifts, axis=1).view(np.int64)
    return LongArray(raw_be=packed_i64.astype(">i8", copy=False).tobytes())


def _unpack_indices_u64(longs: LongArray | list[int], n_items: int, bits: int) -> np.ndarray:
    per_long = 64 // bits
    raw_b = getattr(longs, "raw_be", None)
    if raw_b is not None:
        arr_u64 = np.frombuffer(raw_b, dtype=">u8")
    else:
        arr_u64 = np.array(longs, dtype=np.int64).view(np.uint64)
    shifts = (np.arange(per_long, dtype=np.uint64) * np.uint64(bits))[None, :]
    mask = np.uint64((1 << bits) - 1)
    unpacked = ((arr_u64[:, None] >> shifts) & mask).reshape(-1)
    return unpacked[:n_items].astype(np.int32)


def _compute_heightmaps(chunk_blocks: dict[tuple[int, int, int], str], min_y: int = -64) -> dict[str, LongArray]:
    ws = np.zeros(256, dtype=np.uint64)
    mb = np.zeros(256, dtype=np.uint64)
    mb_nl = np.zeros(256, dtype=np.uint64)
    of = np.zeros(256, dtype=np.uint64)

    for (lx, y, lz), spec in chunk_blocks.items():
        bid, _ = parse_block_spec(spec)
        if bid in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air"):
            continue
        col = lz * 16 + lx
        h_val = np.uint64((y + 1) - min_y)
        if h_val > ws[col]:
            ws[col] = h_val
        if bid not in NON_MOTION_BLOCKING:
            if h_val > mb[col]:
                mb[col] = h_val
            if "leaves" not in bid and h_val > mb_nl[col]:
                mb_nl[col] = h_val
            if bid != "minecraft:water" and h_val > of[col]:
                of[col] = h_val

    return {
        "WORLD_SURFACE": _pack_indices_u64(ws, 9),
        "MOTION_BLOCKING": _pack_indices_u64(mb, 9),
        "MOTION_BLOCKING_NO_LEAVES": _pack_indices_u64(mb_nl, 9),
        "OCEAN_FLOOR": _pack_indices_u64(of, 9),
    }


def _build_chunk_nbt(
    cx: int,
    cz: int,
    sec_map: dict[int, dict[tuple[int, int, int], str]],
    biome: str = "minecraft:warm_ocean",
    data_version: int = DATA_VERSION_26_3,
    extra_block_entities: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    sections: list[dict[str, Any]] = []
    chunk_flat_blocks: dict[tuple[int, int, int], str] = {}
    block_entities: list[dict[str, Any]] = list(extra_block_entities or [])
    existing_be_pos = {(int(be["x"]), int(be["y"]), int(be["z"])) for be in block_entities}

    for sy in range(-4, 20):
        s_blocks = sec_map.get(sy)
        if not s_blocks:
            sections.append(
                {
                    "Y": Byte(sy),
                    "block_states": {"palette": ListTag(TAG_STRING, ["minecraft:air"])},
                    "biomes": {"palette": ListTag(TAG_STRING, [biome])},
                }
            )
            continue

        palette_list = ["minecraft:air"]
        pal_index = {"minecraft:air": 0}
        idx_arr = np.zeros(4096, dtype=np.uint64)

        for (lx, ly, lz), raw_spec in s_blocks.items():
            bid, props = parse_block_spec(raw_spec)
            norm_spec = format_block_spec(bid, props)
            if norm_spec == "minecraft:air":
                continue
            wy = sy * 16 + ly
            wx = cx * 16 + lx
            wz = cz * 16 + lz
            chunk_flat_blocks[(lx, wy, lz)] = norm_spec
            if bid in AUTO_BLOCK_ENTITIES and (wx, wy, wz) not in existing_be_pos:
                block_entities.append(
                    {
                        "id": bid,
                        "x": Int(wx),
                        "y": Int(wy),
                        "z": Int(wz),
                        "keepPacked": Byte(0),
                        "components": {},
                    }
                )
                existing_be_pos.add((wx, wy, wz))

            pidx = pal_index.get(norm_spec)
            if pidx is None:
                pidx = len(palette_list)
                pal_index[norm_spec] = pidx
                palette_list.append(norm_spec)
            idx_arr[ly * 256 + lz * 16 + lx] = pidx

        bs_compound: dict[str, Any] = {"palette": _encode_palette_26_3(palette_list)}
        if len(palette_list) > 1:
            bits = max(4, (len(palette_list) - 1).bit_length())
            bs_compound["data"] = _pack_indices_u64(idx_arr, bits)

        sections.append(
            {
                "Y": Byte(sy),
                "block_states": bs_compound,
                "biomes": {"palette": ListTag(TAG_STRING, [biome])},
            }
        )

    return {
        "DataVersion": Int(data_version),
        "xPos": Int(cx),
        "yPos": Int(-4),
        "zPos": Int(cz),
        "Status": "minecraft:full",
        "LastUpdate": Long(6000),
        "InhabitedTime": Long(0),
        "isLightOn": Byte(0),  # Starlight computes exact sky & block lighting on load!
        "sections": ListTag(TAG_COMPOUND, sections),
        "block_entities": ListTag(TAG_COMPOUND, block_entities),
        "Heightmaps": _compute_heightmaps(chunk_flat_blocks),
        "fluid_ticks": ListTag(TAG_COMPOUND, []),
        "block_ticks": ListTag(TAG_COMPOUND, []),
        "PostProcessing": ListTag(TAG_LIST, [ListTag(0, []) for _ in range(24)]),
        "structures": {"References": {}, "starts": {}},
    }


def write_voxels_to_regions(
    region_dir: Path,
    voxels: dict[tuple[int, int, int], str],
    biome: str = "minecraft:warm_ocean",
    pad_chunk_bounds: tuple[int, int, int, int] | None = (-3, -3, 2, 2),
    data_version: int = DATA_VERSION_26_3,
) -> list[Path]:
    """Write `(x, y, z) -> block_spec` directly into Anvil `r.<rx>.<rz>.mca` files."""
    region_dir.mkdir(parents=True, exist_ok=True)

    # Group voxels by chunk (cx, cz) -> section sy -> (lx, ly, lz)
    chunks: dict[tuple[int, int], dict[int, dict[tuple[int, int, int], str]]] = defaultdict(lambda: defaultdict(dict))
    for (x, y, z), spec in voxels.items():
        if y < -64 or y >= 320:
            continue
        cx, lx = divmod(x, 16)
        sy, ly = divmod(y, 16)
        cz, lz = divmod(z, 16)
        chunks[(cx, cz)][sy][(lx, ly, lz)] = spec

    if pad_chunk_bounds is not None:
        cx0, cz0, cx1, cz1 = pad_chunk_bounds
        for cx in range(cx0, cx1 + 1):
            for cz in range(cz0, cz1 + 1):
                _ = chunks[(cx, cz)]

    by_region: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
    for cx, cz in chunks:
        rx, _ = divmod(cx, 32)
        rz, _ = divmod(cz, 32)
        by_region[(rx, rz)].append((cx, cz))

    written_paths: list[Path] = []

    for (rx, rz), c_list in sorted(by_region.items()):
        mca_path = region_dir / f"r.{rx}.{rz}.mca"
        locations = [0] * 1024
        timestamps = [0] * 1024
        sector_blobs = bytearray()
        next_sector = 2  # Sector 0 = locations, Sector 1 = timestamps

        # If region file already exists, preserve untouched chunks outside c_list!
        replacing = {(cx & 31, cz & 31) for cx, cz in c_list}
        if mca_path.exists():
            old_bytes = mca_path.read_bytes()
            if len(old_bytes) >= 8192:
                for idx in range(1024):
                    loc = struct.unpack_from(">I", old_bytes, idx * 4)[0]
                    if not loc:
                        continue
                    timestamps[idx] = struct.unpack_from(">I", old_bytes, 4096 + idx * 4)[0]
                    lcx, lcz = idx & 31, idx >> 5
                    if (lcx, lcz) in replacing:
                        continue
                    off = (loc >> 8) * 4096
                    cnt = loc & 0xFF
                    raw_slice = old_bytes[off : off + cnt * 4096]
                    if len(raw_slice) == cnt * 4096:
                        locations[idx] = (next_sector << 8) | cnt
                        sector_blobs.extend(raw_slice)
                        next_sector += cnt

        for cx, cz in sorted(c_list):
            chunk_nbt = _build_chunk_nbt(cx, cz, chunks[(cx, cz)], biome=biome, data_version=data_version)
            compressed = zlib.compress(dumps_nbt(chunk_nbt), level=6)
            payload_len = len(compressed) + 1  # +1 for compression type byte (2 = zlib)
            total_bytes = 4 + payload_len
            sector_count = (total_bytes + 4095) // 4096
            padded_chunk = bytearray(sector_count * 4096)
            struct.pack_into(">IB", padded_chunk, 0, payload_len, 2)
            padded_chunk[5 : 5 + len(compressed)] = compressed

            idx = (cx & 31) + (cz & 31) * 32
            locations[idx] = (next_sector << 8) | sector_count
            sector_blobs.extend(padded_chunk)
            next_sector += sector_count

        header = bytearray(8192)
        struct.pack_into(">1024I", header, 0, *locations)
        struct.pack_into(">1024I", header, 4096, *timestamps)
        mca_path.write_bytes(bytes(header) + bytes(sector_blobs))
        written_paths.append(mca_path)

    return written_paths


def find_region_dir(world_or_region_dir: Path, dimension: str = "minecraft:overworld") -> Path:
    """Locate the `.mca` directory for either 26.x (`dimensions/<ns>/<dim>/region`) or 1.18-1.21 (`region`) saves."""
    p = world_or_region_dir.resolve()
    if p.name == "region" and list(p.glob("r.*.*.mca")):
        return p
    ns, dim = dimension.split(":", 1) if ":" in dimension else ("minecraft", dimension)
    cand_26 = p / "dimensions" / ns / dim / "region"
    if cand_26.exists():
        return cand_26
    cand_legacy = p / "region"
    if cand_legacy.exists():
        return cand_legacy
    # Fallback: search any dimension region folder with .mca files
    for sub in sorted(p.glob("dimensions/*/*/region")):
        if list(sub.glob("r.*.*.mca")):
            return sub
    raise FileNotFoundError(f"Could not find any Anvil region/*.mca folder inside {p}")


def read_voxels_from_world(
    world_or_region_dir: Path,
    dimension: str = "minecraft:overworld",
    bounds: tuple[int, int, int, int, int, int] | None = None,
) -> dict[tuple[int, int, int], str]:
    """Read non-air blocks `(x, y, z) -> block_spec` directly from a Minecraft world save's `.mca` files."""
    reg_dir = find_region_dir(world_or_region_dir, dimension=dimension)
    voxels: dict[tuple[int, int, int], str] = {}

    if bounds is not None:
        xmin, ymin, zmin, xmax, ymax, zmax = bounds
    else:
        xmin, ymin, zmin, xmax, ymax, zmax = -10_000_000, -64, -10_000_000, 10_000_000, 320, 10_000_000

    for mca_path in sorted(reg_dir.glob("r.*.*.mca")):
        parts = mca_path.stem.split(".")
        if len(parts) != 3:
            continue
        rx, rz = int(parts[1]), int(parts[2])
        if rx * 512 > xmax or (rx + 1) * 512 - 1 < xmin:
            continue
        if rz * 512 > zmax or (rz + 1) * 512 - 1 < zmin:
            continue

        raw = mca_path.read_bytes()
        if len(raw) < 8192:
            continue

        for idx in range(1024):
            loc = struct.unpack_from(">I", raw, idx * 4)[0]
            if not loc:
                continue
            cx = rx * 32 + (idx & 31)
            cz = rz * 32 + (idx >> 5)
            if cx * 16 > xmax or (cx + 1) * 16 - 1 < xmin:
                continue
            if cz * 16 > zmax or (cz + 1) * 16 - 1 < zmin:
                continue

            off = (loc >> 8) * 4096
            ln, ctype = struct.unpack_from(">IB", raw, off)
            payload = raw[off + 5 : off + 4 + ln]
            if ctype == 2:
                nbt_bytes = zlib.decompress(payload)
            elif ctype == 1:
                nbt_bytes = gzip.decompress(payload)
            elif ctype == 3:
                nbt_bytes = payload
            else:
                continue

            cnbt = loads_nbt(nbt_bytes)
            for sec in cnbt.get("sections", []):
                if "block_states" not in sec:
                    continue
                sy = int(sec["Y"])
                if sy * 16 > ymax or (sy + 1) * 16 - 1 < ymin:
                    continue
                bs = sec["block_states"]
                pal = [_decode_palette_entry(e) for e in bs.get("palette", [])]
                if not pal:
                    continue
                if len(pal) == 1:
                    if pal[0] in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air"):
                        continue
                    for ly in range(16):
                        wy = sy * 16 + ly
                        if wy < ymin or wy > ymax:
                            continue
                        for lz in range(16):
                            wz = cz * 16 + lz
                            if wz < zmin or wz > zmax:
                                continue
                            for lx in range(16):
                                wx = cx * 16 + lx
                                if xmin <= wx <= xmax:
                                    voxels[(wx, wy, wz)] = pal[0]
                else:
                    data_longs = bs.get("data")
                    if data_longs is None or (not data_longs and not getattr(data_longs, "raw_be", None)):
                        continue
                    bits = max(4, (len(pal) - 1).bit_length())
                    indices = _unpack_indices_u64(data_longs, 4096, bits)
                    is_air = np.array(
                        [p in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air") for p in pal],
                        dtype=bool,
                    )
                    solid = np.flatnonzero(~is_air[indices])
                    for flat in solid.tolist():
                        spec = pal[int(indices[flat])]
                        ly = flat >> 8
                        lz = (flat >> 4) & 15
                        lx = flat & 15
                        wx, wy, wz = cx * 16 + lx, sy * 16 + ly, cz * 16 + lz
                        if xmin <= wx <= xmax and ymin <= wy <= ymax and zmin <= wz <= zmax:
                            voxels[(wx, wy, wz)] = spec

    return voxels


def write_world_save(
    world_dir: Path,
    voxels: dict[tuple[int, int, int], str],
    level_name: str,
    spawn_pos: tuple[int, int, int] = (0, 70, -15),
    spawn_yaw: float = 0.0,
    spawn_pitch: float = 18.0,
    biome: str = "minecraft:warm_ocean",
    datapack_names: list[str] | None = None,
    noon_ticks: int = 6000,
) -> Path:
    """Create or update a complete Minecraft 26.3 (`DataVersion 5023`) void world save with pre-built `.mca` chunks."""
    world_dir.mkdir(parents=True, exist_ok=True)
    enabled_packs = ["vanilla"] + [f"file/{name}" for name in (datapack_names or [])]
    level_path = world_dir / "level.dat"
    last_played = read_gzip_nbt(level_path)["Data"].get("LastPlayed", 0) if level_path.is_file() else 0

    # 1. level.dat
    level_dat = {
        "Data": {
            "DataVersion": Int(DATA_VERSION_26_3),
            "version": Int(19133),
            "version_history": ListTag(TAG_INT, [Int(DATA_VERSION_26_3)]),
            "Version": {
                "Id": Int(DATA_VERSION_26_3),
                "Name": "26.3",
                "Series": "main",
                "Snapshot": Byte(0),
            },
            "LevelName": level_name,
            "initialized": Byte(1),
            "WasModded": Byte(0),
            "allowCommands": Byte(1),
            "GameType": Int(2),  # Adventure mode by default; commands enabled for Creative editing
            "Time": Long(noon_ticks),
            "LastPlayed": Long(last_played),
            "difficulty_settings": {
                "difficulty": "normal",
                "hardcore": Byte(0),
                "locked": Byte(0),
            },
            "spawn": {
                "pos": IntArray([int(spawn_pos[0]), int(spawn_pos[1]), int(spawn_pos[2])]),
                "yaw": Float(spawn_yaw),
                "pitch": Float(spawn_pitch),
                "dimension": "minecraft:overworld",
            },
            "DataPacks": {
                "Enabled": ListTag(TAG_STRING, enabled_packs),
                "Disabled": ListTag(
                    TAG_STRING,
                    ["minecart_improvements", "redstone_experiments", "trade_rebalance"],
                ),
            },
        }
    }
    write_gzip_nbt(level_path, level_dat)

    # 2. data/minecraft/*.dat (26.x world settings, gamerules, noon clock, clear weather)
    mc_data = world_dir / "data" / "minecraft"
    world_gen = {
        "DataVersion": Int(DATA_VERSION_26_3),
        "data": {
            "bonus_chest": Byte(0),
            "generate_structures": Byte(0),
            "seed": Long(20260326),
            "dimensions": {
                "minecraft:overworld": {
                    "type": "minecraft:overworld",
                    "generator": {
                        "type": "minecraft:flat",
                        "settings": {
                            "biome": biome,
                            "features": Byte(0),
                            "lakes": Byte(0),
                            "layers": ListTag(TAG_COMPOUND, []),  # Pure empty void outside the floating island!
                            "structure_overrides": ListTag(TAG_STRING, []),
                        },
                    },
                },
                "minecraft:the_nether": {
                    "type": "minecraft:the_nether",
                    "generator": {
                        "type": "minecraft:noise",
                        "settings": "minecraft:nether",
                        "biome_source": {"type": "minecraft:multi_noise", "preset": "minecraft:nether"},
                    },
                },
                "minecraft:the_end": {
                    "type": "minecraft:the_end",
                    "generator": {
                        "type": "minecraft:noise",
                        "settings": "minecraft:end",
                        "biome_source": {"type": "minecraft:the_end"},
                    },
                },
            },
        },
    }
    write_gzip_nbt(mc_data / "world_gen_settings.dat", world_gen)

    game_rules = {
        "DataVersion": Int(DATA_VERSION_26_3),
        "data": {
            "minecraft:keep_inventory": Byte(1),
            "minecraft:immediate_respawn": Byte(1),
            "minecraft:respawn_radius": Int(0),
            "minecraft:block_drops": Byte(0),
            "minecraft:mob_drops": Byte(0),
            "minecraft:entity_drops": Byte(0),
            "minecraft:mob_griefing": Byte(0),
            "minecraft:spawn_mobs": Byte(0),
            "minecraft:spawn_monsters": Byte(0),
            "minecraft:spawn_phantoms": Byte(0),
            "minecraft:spawn_patrols": Byte(0),
            "minecraft:spawn_wandering_traders": Byte(0),
            "minecraft:advance_time": Byte(0),
            "minecraft:advance_weather": Byte(0),
            "minecraft:fall_damage": Byte(0),
            "minecraft:fire_damage": Byte(0),
            "minecraft:drowning_damage": Byte(0),
            "minecraft:natural_health_regeneration": Byte(1),
            "minecraft:show_advancement_messages": Byte(0),
            "minecraft:send_command_feedback": Byte(0),
            "minecraft:command_block_output": Byte(0),
            "minecraft:water_source_conversion": Byte(0),
            "minecraft:max_block_modifications": Int(4000000),
            "minecraft:max_command_sequence_length": Int(65536),
        },
    }
    write_gzip_nbt(mc_data / "game_rules.dat", game_rules)

    world_clocks = {
        "DataVersion": Int(DATA_VERSION_26_3),
        "data": {
            "minecraft:overworld": {"total_ticks": Long(noon_ticks)},
        },
    }
    write_gzip_nbt(mc_data / "world_clocks.dat", world_clocks)

    weather = {
        "DataVersion": Int(DATA_VERSION_26_3),
        "data": {
            "clear_weather_time": Int(999999),
            "rain_time": Int(0),
            "raining": Byte(0),
            "thunder_time": Int(0),
            "thundering": Byte(0),
        },
    }
    write_gzip_nbt(mc_data / "weather.dat", weather)

    # 3. Pre-built overworld Anvil `.mca` region files (26.x layout: dimensions/minecraft/overworld/region/)
    overworld_region = world_dir / "dimensions" / "minecraft" / "overworld" / "region"
    write_voxels_to_regions(overworld_region, voxels, biome=biome)

    return world_dir
