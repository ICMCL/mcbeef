"""Bridge between `mcbeef` voxels/.mca worlds and vanilla Java Structure `.nbt` + `structura-render`."""
from __future__ import annotations

import os
from pathlib import Path
import tempfile
from typing import Any

from .anvil import (
    DATA_VERSION_26_3,
    _decode_palette_entry,
    format_block_spec,
    parse_block_spec,
    read_voxels_from_world,
)
from .nbt import Int, ListTag, TAG_COMPOUND, TAG_INT, read_gzip_nbt, write_gzip_nbt


def export_voxels_to_structure_nbt(
    voxels: dict[tuple[int, int, int], str],
    out_nbt_path: Path,
    data_version: int = DATA_VERSION_26_3,
    skip_air: bool = True,
) -> Path:
    """Export `(x, y, z) -> block_spec` to a standard Minecraft Java Structure `.nbt` file.

    Compatible with `/place template`, Structure Blocks, Litematica, Misode (`deepslate`),
    and `structura-render`.
    """
    filtered = {
        pos: spec
        for pos, spec in voxels.items()
        if not (skip_air and parse_block_spec(spec)[0] in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air"))
    }
    if not filtered:
        raise ValueError("Cannot export empty voxel dictionary to Structure .nbt")

    xs = [p[0] for p in filtered]
    ys = [p[1] for p in filtered]
    zs = [p[2] for p in filtered]
    xmin, ymin, zmin = min(xs), min(ys), min(zs)
    sx, sy, sz = max(xs) - xmin + 1, max(ys) - ymin + 1, max(zs) - zmin + 1

    palette_compounds: list[dict[str, Any]] = []
    pal_map: dict[str, int] = {}
    blocks_list: list[dict[str, Any]] = []

    for (x, y, z), raw_spec in sorted(filtered.items(), key=lambda kv: (kv[0][1], kv[0][2], kv[0][0])):
        bid, props = parse_block_spec(raw_spec)
        norm = format_block_spec(bid, props)
        state_idx = pal_map.get(norm)
        if state_idx is None:
            state_idx = len(palette_compounds)
            pal_map[norm] = state_idx
            # Write both 26.3 (`id`/`properties`) and 1.20+ (`Name`/`Properties`) keys or native 26.3 format
            if data_version >= 5000:
                entry: dict[str, Any] = {"id": bid}
                if props:
                    entry["properties"] = dict(props)
            else:
                entry = {"Name": bid}
                if props:
                    entry["Properties"] = dict(props)
            palette_compounds.append(entry)

        blocks_list.append(
            {
                "pos": ListTag(TAG_INT, [Int(x - xmin), Int(y - ymin), Int(z - zmin)]),
                "state": Int(state_idx),
            }
        )

    root = {
        "DataVersion": Int(data_version),
        "size": ListTag(TAG_INT, [Int(sx), Int(sy), Int(sz)]),
        "palette": ListTag(TAG_COMPOUND, palette_compounds),
        "blocks": ListTag(TAG_COMPOUND, blocks_list),
        "entities": ListTag(TAG_COMPOUND, []),
    }
    write_gzip_nbt(out_nbt_path, root)
    return out_nbt_path


def read_voxels_from_structure_nbt(nbt_path: Path, origin: tuple[int, int, int] = (0, 0, 0)) -> dict[tuple[int, int, int], str]:
    """Read a Java Structure `.nbt` file into `(x, y, z) -> block_spec` voxels."""
    data = read_gzip_nbt(nbt_path)
    ox, oy, oz = origin
    palette = [_decode_palette_entry(entry) for entry in data.get("palette", [])]

    voxels: dict[tuple[int, int, int], str] = {}
    for blk in data.get("blocks", []):
        pos = blk["pos"]
        state = int(blk["state"])
        if 0 <= state < len(palette):
            spec = palette[state]
            if not spec.endswith(":air"):
                voxels[(ox + int(pos[0]), oy + int(pos[1]), oz + int(pos[2]))] = spec
    return voxels


def render_with_structura(
    voxels_or_world: dict[tuple[int, int, int], str] | Path,
    out_path: Path,
    jar_path: Path | None = None,
    orthographic: bool = False,
) -> Path:
    """Render high-precision block-model PNG or export `.glb`/`.usdz`/`.svg` via `structura-render`.

    Requires `pip install "mcbeef[structura]"` (`structura-render[hero,gltf]`).
    """
    try:
        from structura_render import export_structure, render_hero, render_svg  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError(
            "structura-render is not installed. Install it via: pip install \"mcbeef[structura]\""
        ) from exc

    voxels = (
        read_voxels_from_world(voxels_or_world)
        if isinstance(voxels_or_world, Path)
        else voxels_or_world
    )
    out_path.parent.mkdir(parents=True, exist_ok=True)

    prev_env = os.environ.get("STRUCTURA_MINECRAFT_ASSETS")
    if jar_path is not None:
        os.environ["STRUCTURA_MINECRAFT_ASSETS"] = str(jar_path.resolve())
    try:
        with tempfile.TemporaryDirectory(prefix="mcbeef-structura-") as tmp:
            tmp_nbt = Path(tmp) / "scene.nbt"
            export_voxels_to_structure_nbt(voxels, tmp_nbt)
            ext = out_path.suffix.lower()
            if ext == ".svg":
                render_svg(str(tmp_nbt), str(out_path), view="top")
            elif ext in (".glb", ".gltf", ".obj", ".stl", ".usdz", ".usd", ".usdc", ".vox"):
                export_structure(str(tmp_nbt), str(out_path))
            else:
                render_hero(str(tmp_nbt), str(out_path), orthographic=orthographic)
    finally:
        if jar_path is not None:
            if prev_env is None:
                os.environ.pop("STRUCTURA_MINECRAFT_ASSETS", None)
            else:
                os.environ["STRUCTURA_MINECRAFT_ASSETS"] = prev_env

    return out_path
