"""General-purpose 3D raytraced preview renderer for Minecraft (.mca world saves & voxel grids).

Automatically resolves 1000+ block textures directly from any local Minecraft `.jar` via
`assets/minecraft/blockstates/*.json` -> `assets/minecraft/models/block/*.json` inheritance.
"""
from __future__ import annotations

import io
import json
import os
from pathlib import Path
import sys
from typing import Any
import zipfile

import numpy as np
from PIL import Image, ImageDraw, ImageFont

from .anvil import parse_block_spec, read_voxels_from_world
from .env import find_default_jar

SKIP_RENDER_BLOCKS = {
    "air",
    "cave_air",
    "void_air",
    "barrier",
    "light",
    "structure_void",
    "stone_button",
    "oak_button",
    "birch_button",
    "spruce_button",
    "polished_blackstone_button",
    "tripwire",
    "lily_pad",
    "pink_petals",
}

FOLIAGE_TINT_TEXTURES = {
    "grass_block_top",
    "oak_leaves",
    "jungle_leaves",
    "acacia_leaves",
    "dark_oak_leaves",
    "mangrove_leaves",
    "spruce_leaves",
    "birch_leaves",
    "vine",
    "lily_pad",
    "short_grass",
    "tall_grass_top",
    "tall_grass_bottom",
    "fern",
    "large_fern_top",
    "large_fern_bottom",
    "sugar_cane",
}

DYE_COLORS = (
    "white",
    "light_gray",
    "gray",
    "black",
    "brown",
    "red",
    "orange",
    "yellow",
    "lime",
    "green",
    "cyan",
    "light_blue",
    "blue",
    "purple",
    "magenta",
    "pink",
)


class JarAssetResolver:
    """Resolves any `minecraft:<block>[props]` to `(top, side, bottom)` 16x16 RGB textures from a `.jar`."""

    def __init__(self, jar_path: Path) -> None:
        self.zf = zipfile.ZipFile(jar_path, "r")
        self._json_cache: dict[str, dict[str, Any]] = {}
        self._tex_cache: dict[str, np.ndarray] = {}
        self._block_faces_cache: dict[str, tuple[str, str, str]] = {}

    def close(self) -> None:
        self.zf.close()

    def _read_json(self, entry: str) -> dict[str, Any]:
        if entry in self._json_cache:
            return self._json_cache[entry]
        try:
            data = json.loads(self.zf.read(entry).decode("utf-8"))
        except KeyError:
            data = {}
        self._json_cache[entry] = data
        return data

    def _resolve_model_textures(self, model_ref: str) -> dict[str, str]:
        m = model_ref.replace("minecraft:", "")
        if not m.startswith("block/"):
            m = f"block/{m}"
        chain: list[dict[str, Any]] = []
        cur: str | None = m
        seen: set[str] = set()
        while cur and cur not in seen:
            seen.add(cur)
            j = self._read_json(f"assets/minecraft/models/{cur}.json")
            if not j:
                break
            chain.append(j)
            parent = j.get("parent")
            cur = parent.replace("minecraft:", "") if isinstance(parent, str) else None

        merged: dict[str, str] = {}
        for j in reversed(chain):
            texs = j.get("textures")
            if isinstance(texs, dict):
                for k, v in texs.items():
                    if isinstance(v, str):
                        merged[k] = v

        # Resolve `#key` texture indirections
        resolved: dict[str, str] = {}
        for k, v in merged.items():
            target = v
            hops = 0
            while target.startswith("#") and hops < 8:
                target = merged.get(target[1:], "")
                hops += 1
            if target and not target.startswith("#"):
                t_clean = target.replace("minecraft:", "")
                if t_clean.startswith("block/"):
                    t_clean = t_clean[len("block/") :]
                resolved[k] = t_clean
        return resolved

    def resolve_block_tex_names(self, base_name: str, props: dict[str, str] | None = None) -> tuple[str, str, str]:
        # Entity-rendered colored blocks (banners / beds) -> use vivid wool texture of matching dye
        for dye in DYE_COLORS:
            if base_name in (f"{dye}_banner", f"{dye}_wall_banner", f"{dye}_bed"):
                w = f"{dye}_wool"
                return (w, w, w)
        if base_name == "water":
            return ("water_still", "water_still", "water_still")
        if base_name == "lava":
            return ("lava_still", "lava_still", "lava_still")

        cache_key = f"{base_name}|{','.join(f'{k}={props[k]}' for k in sorted(props))}" if props else base_name
        if cache_key in self._block_faces_cache:
            return self._block_faces_cache[cache_key]

        bs = self._read_json(f"assets/minecraft/blockstates/{base_name}.json")
        model_ref: str | None = None
        if "variants" in bs and isinstance(bs["variants"], dict) and bs["variants"]:
            variants = bs["variants"]
            # Prefer matching `lit=true` etc. if present, otherwise first variant
            chosen_val = None
            if props:
                for vk, vv in variants.items():
                    ok = True
                    for part in vk.split(","):
                        if "=" in part:
                            pk, pv = part.split("=", 1)
                            if pk in props and props[pk] != pv:
                                ok = False
                                break
                    if ok:
                        chosen_val = vv
                        break
            if chosen_val is None:
                chosen_val = next(iter(variants.values()))
            if isinstance(chosen_val, list) and chosen_val:
                chosen_val = chosen_val[0]
            if isinstance(chosen_val, dict):
                model_ref = chosen_val.get("model")
        elif "multipart" in bs and isinstance(bs["multipart"], list) and bs["multipart"]:
            first_part = bs["multipart"][0].get("apply")
            if isinstance(first_part, list) and first_part:
                first_part = first_part[0]
            if isinstance(first_part, dict):
                model_ref = first_part.get("model")

        tex_map = self._resolve_model_textures(model_ref) if model_ref else {}

        def pick(*keys: str) -> str:
            for k in keys:
                if k in tex_map:
                    return tex_map[k]
            if tex_map:
                return next(iter(tex_map.values()))
            return base_name

        top_t = pick("top", "up", "end", "all", "texture", "wall", "side", "front", "north", "cross", "fan", "particle")
        side_t = pick("side", "front", "north", "east", "wall", "all", "texture", "cross", "fan", "stem", "top", "particle")
        bot_t = pick("bottom", "down", "end", "base", "all", "texture", "wall", "top", "side", "particle")

        res = (top_t, side_t, bot_t)
        self._block_faces_cache[cache_key] = res
        return res

    def load_rgb_tex(self, tex_name: str) -> np.ndarray:
        if tex_name in self._tex_cache:
            return self._tex_cache[tex_name]
        entry = f"assets/minecraft/textures/block/{tex_name}.png"
        try:
            data = self.zf.read(entry)
            img = Image.open(io.BytesIO(data)).convert("RGBA").crop((0, 0, 16, 16))
            arr = np.asarray(img, dtype=np.float32) / 255.0
            rgb = arr[..., :3]
            alpha = arr[..., 3:4]
            if tex_name == "water_still":
                rgb = np.clip(
                    rgb * np.array([0.16, 0.78, 0.92], dtype=np.float32)
                    + np.array([0.04, 0.14, 0.18], dtype=np.float32),
                    0.0,
                    1.0,
                )
            else:
                if tex_name in FOLIAGE_TINT_TEXTURES:
                    rgb = np.clip(rgb * np.array([0.46, 0.84, 0.34], dtype=np.float32), 0.0, 1.0)
                bg = np.array([0.20, 0.36, 0.12], dtype=np.float32) if "leaves" in tex_name else np.array([0.78, 0.74, 0.64], dtype=np.float32)
                rgb = rgb * alpha + bg * (1.0 - alpha)
        except KeyError:
            rgb = np.full((16, 16, 3), 0.82, dtype=np.float32)
        self._tex_cache[tex_name] = rgb
        return rgb


def is_emissive_block(base_name: str, props: dict[str, str] | None = None) -> bool:
    if any(k in base_name for k in ("froglight", "sea_lantern", "glowstone", "shroomlight", "magma_block", "beacon", "end_rod", "sea_pickle", "lantern", "torch")):
        return True
    if "copper_bulb" in base_name and (not props or props.get("lit", "false") == "true"):
        return True
    return False


def build_scene_arrays(
    voxels: dict[tuple[int, int, int], str],
    jar_path: Path,
    extra_voxels: dict[tuple[int, int, int], str] | None = None,
) -> tuple[np.ndarray, np.ndarray, np.ndarray, set[int], set[int]]:
    """Convert `(x, y, z) -> spec` into `(grid, origin_offset, atlas, emissive_ids, water_ids)`."""
    merged = dict(voxels)
    if extra_voxels:
        merged.update(extra_voxels)

    resolver = JarAssetResolver(jar_path)
    try:
        spec_to_id: dict[str, int] = {"minecraft:air": 0}
        atlas_list: list[np.ndarray] = [np.zeros((3, 16, 16, 3), dtype=np.float32)]
        emissive_ids: set[int] = set()
        water_ids: set[int] = set()

        clean: dict[tuple[int, int, int], int] = {}
        xs: list[int] = []
        ys: list[int] = []
        zs: list[int] = []

        for (x, y, z), raw_spec in merged.items():
            bid_full, props = parse_block_spec(raw_spec)
            base = bid_full.split(":", 1)[1]
            if base in SKIP_RENDER_BLOCKS:
                continue
            key = f"{base}|{','.join(f'{k}={props[k]}' for k in sorted(props))}" if props else base
            tid = spec_to_id.get(key)
            if tid is None:
                tid = len(atlas_list)
                spec_to_id[key] = tid
                t_top, t_side, t_bot = resolver.resolve_block_tex_names(base, props)
                atlas_list.append(
                    np.stack(
                        [
                            resolver.load_rgb_tex(t_top),
                            resolver.load_rgb_tex(t_side),
                            resolver.load_rgb_tex(t_bot),
                        ],
                        axis=0,
                    )
                )
                if is_emissive_block(base, props):
                    emissive_ids.add(tid)
                if base == "water":
                    water_ids.add(tid)

            clean[(x, y, z)] = tid
            xs.append(x)
            ys.append(y)
            zs.append(z)
    finally:
        resolver.close()

    if not clean:
        raise ValueError("No renderable non-air blocks found in scene!")

    xmin, xmax = min(xs) - 1, max(xs) + 2
    ymin, ymax = min(ys) - 1, max(ys) + 2
    zmin, zmax = min(zs) - 1, max(zs) + 2

    grid = np.zeros((xmax - xmin, ymax - ymin, zmax - zmin), dtype=np.int16)
    for (x, y, z), tid in clean.items():
        grid[x - xmin, y - ymin, z - zmin] = tid

    return (
        grid,
        np.array([xmin, ymin, zmin], dtype=np.float32),
        np.stack(atlas_list, axis=0),
        emissive_ids,
        water_ids,
    )


def raytrace_scene(
    grid: np.ndarray,
    origin_offset: np.ndarray,
    atlas: np.ndarray,
    emissive_ids: set[int],
    water_ids: set[int],
    cam_pos: tuple[float, float, float],
    look_at: tuple[float, float, float],
    fov_deg: float = 46.0,
    width: int = 1440,
    height: int = 900,
) -> Image.Image:
    gx, gy, gz = grid.shape
    bmin = origin_offset.astype(np.float32)
    bmax = bmin + np.array([gx, gy, gz], dtype=np.float32)
    max_steps = int(gx + gy + gz + 16)

    cam = np.array(cam_pos, dtype=np.float32)
    tgt = np.array(look_at, dtype=np.float32)
    fwd = tgt - cam
    fwd /= np.linalg.norm(fwd)
    up_world = np.array([0.0, 1.0, 0.0], dtype=np.float32)
    if abs(float(np.dot(fwd, up_world))) > 0.99:
        up_world = np.array([0.0, 0.0, 1.0], dtype=np.float32)
    right = np.cross(fwd, up_world)
    right /= np.linalg.norm(right)
    up = np.cross(right, fwd)

    aspect = width / height
    half_h = np.tan(np.deg2rad(fov_deg) * 0.5)
    half_w = half_h * aspect

    u_scr = np.linspace(-half_w, half_w, width, dtype=np.float32)
    v_scr = np.linspace(half_h, -half_h, height, dtype=np.float32)
    uu, vv = np.meshgrid(u_scr, v_scr)

    rd = fwd[None, None, :] + uu[..., None] * right[None, None, :] + vv[..., None] * up[None, None, :]
    rd /= np.linalg.norm(rd, axis=-1, keepdims=True)

    sky_t = np.clip(rd[..., 1] * 1.8 + 0.25, 0.0, 1.0)
    zenith = np.array([0.32, 0.68, 0.98], dtype=np.float32)
    horizon = np.array([0.78, 0.93, 1.00], dtype=np.float32)
    sea_far = np.array([0.48, 0.82, 0.94], dtype=np.float32)
    bg = horizon[None, None, :] * (1.0 - sky_t[..., None]) + zenith[None, None, :] * sky_t[..., None]
    below = rd[..., 1] < -0.02
    sea_blend = np.clip((-rd[..., 1] - 0.02) * 5.0, 0.0, 1.0)[..., None]
    bg = np.where(below[..., None], bg * (1.0 - sea_blend) + sea_far * sea_blend, bg)

    inv_rd = 1.0 / np.where(np.abs(rd) < 1e-6, 1e-6, rd)
    t0s = (bmin - cam) * inv_rd
    t1s = (bmax - cam) * inv_rd
    tmin = np.maximum(0.05, np.max(np.minimum(t0s, t1s), axis=-1))
    tmax = np.min(np.maximum(t0s, t1s), axis=-1)
    hit_box = tmax > tmin

    flat_idx = np.flatnonzero(hit_box)
    if flat_idx.size == 0:
        return Image.fromarray((np.clip(bg, 0, 1) * 255).astype(np.uint8))

    rd_f = rd.reshape(-1, 3)[flat_idx]
    t_start = tmin.reshape(-1)[flat_idx] + 1e-4

    pos = cam[None, :] + rd_f * t_start[:, None]
    vox = np.floor(pos - bmin[None, :]).astype(np.int32)
    vox = np.clip(vox, 0, np.array([gx - 1, gy - 1, gz - 1], dtype=np.int32))

    step = np.where(rd_f >= 0, 1, -1).astype(np.int32)
    inv_abs = np.abs(1.0 / np.where(np.abs(rd_f) < 1e-6, 1e-6, rd_f))
    next_bound = bmin[None, :] + vox.astype(np.float32) + (rd_f >= 0).astype(np.float32)
    t_max_axis = t_start[:, None] + (next_bound - pos) / np.where(np.abs(rd_f) < 1e-6, 1e-6, rd_f)
    t_delta = inv_abs

    n_rays = flat_idx.size
    # Structure-of-Arrays (SoA) 1D active buffers for cache-friendly DDA marching
    act_idx = np.arange(n_rays, dtype=np.int32)
    vx, vy, vz = vox[:, 0].copy(), vox[:, 1].copy(), vox[:, 2].copy()
    sx, sy, sz = step[:, 0].copy(), step[:, 1].copy(), step[:, 2].copy()
    tx, ty, tz = t_max_axis[:, 0].copy(), t_max_axis[:, 1].copy(), t_max_axis[:, 2].copy()
    dx, dy, dz = t_delta[:, 0].copy(), t_delta[:, 1].copy(), t_delta[:, 2].copy()
    cur_axis = np.ones(n_rays, dtype=np.int8)
    cur_t = t_start.copy()

    hit_id = np.zeros(n_rays, dtype=np.int16)
    hit_axis = np.ones(n_rays, dtype=np.int8)
    hit_t = t_start.copy()
    water_tint_mask = np.zeros(n_rays, dtype=bool)

    max_id = atlas.shape[0]
    water_mask = np.zeros(max_id, dtype=bool)
    for wid in water_ids:
        if 0 <= wid < max_id:
            water_mask[wid] = True
    emissive_mask = np.zeros(max_id, dtype=bool)
    for eid in emissive_ids:
        if 0 <= eid < max_id:
            emissive_mask[eid] = True
    occluder_mask = np.ones(max_id, dtype=bool)
    occluder_mask[0] = False
    occluder_mask &= ~water_mask

    flat_grid = grid.ravel()
    st_x, st_y = gy * gz, gz

    for step_idx in range(max_steps):
        if act_idx.size == 0:
            break
        in_b = (vx >= 0) & (vx < gx) & (vy >= 0) & (vy < gy) & (vz >= 0) & (vz < gz)
        if not np.all(in_b):
            if not np.any(in_b):
                break
            if step_idx % 4 == 0 or np.count_nonzero(in_b) < act_idx.size * 0.85:
                act_idx = act_idx[in_b]
                vx, vy, vz = vx[in_b], vy[in_b], vz[in_b]
                sx, sy, sz = sx[in_b], sy[in_b], sz[in_b]
                tx, ty, tz = tx[in_b], ty[in_b], tz[in_b]
                dx, dy, dz = dx[in_b], dy[in_b], dz[in_b]
                cur_axis = cur_axis[in_b]
                cur_t = cur_t[in_b]
                cell = flat_grid[vx * st_x + vy * st_y + vz]
            else:
                cell = np.zeros(act_idx.size, dtype=np.int16)
                cell[in_b] = flat_grid[vx[in_b] * st_x + vy[in_b] * st_y + vz[in_b]]
        else:
            cell = flat_grid[vx * st_x + vy * st_y + vz]

        if water_ids:
            is_water = water_mask[cell]
            if np.any(is_water):
                water_tint_mask[act_idx[is_water]] = True
            solid = occluder_mask[cell]
        else:
            solid = cell > 0

        if np.any(solid):
            done = act_idx[solid]
            hit_id[done] = cell[solid]
            hit_axis[done] = cur_axis[solid]
            hit_t[done] = cur_t[solid]
            keep = ~solid
            if not np.any(keep):
                break
            if step_idx % 4 == 0 or np.count_nonzero(keep) < act_idx.size * 0.85:
                act_idx = act_idx[keep]
                vx, vy, vz = vx[keep], vy[keep], vz[keep]
                sx, sy, sz = sx[keep], sy[keep], sz[keep]
                tx, ty, tz = tx[keep], ty[keep], tz[keep]
                dx, dy, dz = dx[keep], dy[keep], dz[keep]
                cur_axis = cur_axis[keep]
                cur_t = cur_t[keep]
            else:
                # Park finished rays permanently out-of-bounds (`sx = 0`) until next compaction
                vx[solid] = -1
                sx[solid] = 0

        cx_m = (tx <= ty) & (tx <= tz)
        cy_m = (~cx_m) & (ty <= tz)
        cz_m = ~(cx_m | cy_m)
        cur_t = np.where(cx_m, tx, np.where(cy_m, ty, tz))
        cur_axis = np.where(cx_m, 0, np.where(cy_m, 1, 2)).astype(np.int8)
        vx += sx * cx_m
        vy += sy * cy_m
        vz += sz * cz_m
        tx += dx * cx_m
        ty += dy * cy_m
        tz += dz * cz_m

    valid = hit_id > 0
    if np.any(valid):
        vi = np.flatnonzero(valid)
        h_pos = cam[None, :] + rd_f[vi] * hit_t[vi, None]
        h_ax = hit_axis[vi]
        h_id = hit_id[vi]
        h_rd = rd_f[vi]

        frac = h_pos - np.floor(h_pos)
        u = np.where(h_ax == 0, frac[:, 2], frac[:, 0])
        v = np.where(h_ax == 1, frac[:, 2], 1.0 - frac[:, 1])
        ui = np.clip((u * 16.0).astype(np.int32), 0, 15)
        vi_tex = np.clip((v * 16.0).astype(np.int32), 0, 15)

        face_slot = np.where((h_ax == 1) & (h_rd[:, 1] < 0), 0, np.where(h_ax == 1, 2, 1))
        base_col = atlas[h_id, face_slot, vi_tex, ui]

        normals = np.zeros_like(h_pos)
        normals[np.arange(vi.size), h_ax] = -np.sign(h_rd[np.arange(vi.size), h_ax])

        sun_dir = np.array([0.42, 0.80, -0.43], dtype=np.float32)
        sun_dir /= np.linalg.norm(sun_dir)
        ndotl = np.clip(np.sum(normals * sun_dir[None, :], axis=1), 0.0, 1.0)

        s_orig = h_pos + normals * 0.03
        in_shadow = np.zeros(vi.size, dtype=bool)
        unlit = np.flatnonzero(ndotl > 0.0)
        for st in np.linspace(0.35, 18.0, 28, dtype=np.float32):
            if unlit.size == 0:
                break
            sp = np.floor(s_orig[unlit] + sun_dir[None, :] * st - bmin[None, :]).astype(np.int32)
            sb = (
                (sp[:, 0] >= 0)
                & (sp[:, 0] < gx)
                & (sp[:, 1] >= 0)
                & (sp[:, 1] < gy)
                & (sp[:, 2] >= 0)
                & (sp[:, 2] < gz)
            )
            if not np.any(sb):
                continue
            sub = unlit[sb]
            sc = flat_grid[sp[sb, 0] * st_x + sp[sb, 1] * st_y + sp[sb, 2]]
            occ = occluder_mask[sc]
            if np.any(occ):
                in_shadow[sub[occ]] = True
                unlit = unlit[~in_shadow[unlit]]

        ao_occ = np.zeros(vi.size, dtype=np.float32)
        for ox, oy, oz in ((0.35, 0.35, 0.0), (-0.35, 0.35, 0.0), (0.0, 0.35, 0.35), (0.0, 0.35, -0.35)):
            ap = np.floor(h_pos + normals * 0.08 + np.array([ox, oy, oz], dtype=np.float32) - bmin[None, :]).astype(
                np.int32
            )
            ab = (
                (ap[:, 0] >= 0)
                & (ap[:, 0] < gx)
                & (ap[:, 1] >= 0)
                & (ap[:, 1] < gy)
                & (ap[:, 2] >= 0)
                & (ap[:, 2] < gz)
            )
            chk = np.flatnonzero(ab)
            sc = grid[ap[chk, 0], ap[chk, 1], ap[chk, 2]]
            ao_occ[chk] += (sc > 0).astype(np.float32) * 0.065

        face_shade = np.where(h_ax == 1, np.where(h_rd[:, 1] < 0, 1.02, 0.62), np.where(h_ax == 0, 0.86, 0.92))
        sun_term = np.where(in_shadow, 0.0, ndotl * 0.52)
        sky_amb = 0.58 - ao_occ
        light_rgb = (
            sky_amb[:, None] * np.array([0.94, 0.97, 1.03], dtype=np.float32)
            + sun_term[:, None] * np.array([1.08, 1.01, 0.88], dtype=np.float32)
        ) * face_shade[:, None]

        if emissive_ids:
            em = emissive_mask[h_id]
            light_rgb[em] = np.maximum(light_rgb[em], np.array([1.15, 1.08, 0.95], dtype=np.float32))

        lit_col = np.clip(base_col * light_rgb, 0.0, 1.0)

        wt = water_tint_mask[vi]
        if np.any(wt):
            water_col = np.array([0.14, 0.76, 0.90], dtype=np.float32)
            lit_col[wt] = lit_col[wt] * 0.52 + water_col * 0.48

        out_flat = bg.reshape(-1, 3)
        out_flat[flat_idx[vi]] = lit_col
        bg = out_flat.reshape(height, width, 3)

    img_u8 = (np.clip(bg ** 0.94, 0.0, 1.0) * 255.0).astype(np.uint8)
    return Image.fromarray(img_u8)


def _load_ui_font(size: int, bold: bool = False) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    candidates: list[Path] = []
    if sys.platform == "win32":
        fdir = Path(os.environ.get("WINDIR") or os.environ.get("SystemRoot") or "/Windows") / "Fonts"
        names = ("msyhbd.ttc", "simhei.ttf", "arialbd.ttf") if bold else ("msyh.ttc", "simsun.ttc", "arial.ttf")
        candidates.extend(fdir / n for n in names)
    elif sys.platform == "darwin":
        for d in (Path("/System/Library/Fonts"), Path("/Library/Fonts")):
            candidates.extend([d / "PingFang.ttc", d / "STHeiti Medium.ttc", d / "Hiragino Sans GB.ttc"])
    else:
        for d in (Path("/usr/share/fonts"), Path.home() / ".local" / "share" / "fonts"):
            if d.is_dir():
                candidates.extend(sorted(d.rglob("*NotoSansCJK*"))[:3])
                candidates.extend(sorted(d.rglob("*DejaVuSans*"))[:2])
    for cand in candidates:
        if cand.is_file():
            try:
                return ImageFont.truetype(str(cand), size)
            except OSError:
                continue
    return ImageFont.load_default()


def annotate_banner(img: Image.Image, title: str, subtitle: str = "") -> Image.Image:
    if not title:
        return img
    out = img.convert("RGBA")
    overlay = Image.new("RGBA", out.size, (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    box_h = 96 if subtitle else 64
    draw.rounded_rectangle((24, 20, 760, 20 + box_h), radius=14, fill=(18, 28, 42, 168))
    font_lg = _load_ui_font(26, bold=True)
    font_sm = _load_ui_font(17, bold=False)
    draw.text((42, 28), title, fill=(255, 224, 110, 255), font=font_lg)
    if subtitle:
        draw.text((42, 62), subtitle, fill=(235, 245, 255, 245), font=font_sm)
    return Image.alpha_composite(out, overlay).convert("RGB")


def auto_camera_shots(
    grid: np.ndarray,
    origin_offset: np.ndarray,
    label_prefix: str = "地图预览",
) -> list[tuple[str, tuple[float, float, float], tuple[float, float, float], float, str, str]]:
    """Compute 3 well-framed camera shots automatically from the non-air bounding box."""
    gx, gy, gz = grid.shape
    cx = float(origin_offset[0] + gx * 0.5)
    cy = float(origin_offset[1] + gy * 0.45)
    cz = float(origin_offset[2] + gz * 0.5)
    span = float(max(gx, gz, 24))
    return [
        (
            "preview_overview.png",
            (cx - span * 0.72, cy + span * 0.56, cz + span * 0.72),
            (cx, cy, cz),
            45.0,
            f"{label_prefix} · 45° 全景鸟瞰",
            f"尺寸 {gx - 3} × {gz - 3} × {gy - 3} 格 · 原版贴图光追直出",
        ),
        (
            "preview_north.png",
            (cx, cy + span * 0.42, cz - span * 0.68),
            (cx, cy - span * 0.04, cz + span * 0.06),
            48.0,
            f"{label_prefix} · 北向斜俯视",
            "自动包围盒取景",
        ),
        (
            "preview_topdown.png",
            (cx, cy + span * 0.92, cz + span * 0.18),
            (cx, cy, cz),
            46.0,
            f"{label_prefix} · 高空近正射平面",
            "空间分区与整体比例检查",
        ),
    ]


def render_voxel_shots(
    voxels: dict[tuple[int, int, int], str],
    out_dir: Path,
    shots: list[tuple[str, tuple[float, float, float], tuple[float, float, float], float, str, str]] | None = None,
    jar_path: Path | None = None,
    extra_voxels: dict[tuple[int, int, int], str] | None = None,
    width: int = 1440,
    height: int = 900,
    label_prefix: str = "地图预览",
) -> list[Path]:
    jar = jar_path or find_default_jar()
    out_dir.mkdir(parents=True, exist_ok=True)
    grid, offset, atlas, emissive_ids, water_ids = build_scene_arrays(voxels, jar, extra_voxels=extra_voxels)
    use_shots = shots if shots is not None else auto_camera_shots(grid, offset, label_prefix=label_prefix)

    written: list[Path] = []
    for fname, cam, tgt, fov, title, sub in use_shots:
        img = raytrace_scene(
            grid, offset, atlas, emissive_ids, water_ids, cam, tgt, fov_deg=fov, width=width, height=height
        )
        if title:
            img = annotate_banner(img, title, sub)
        p = out_dir / fname
        img.save(p, compress_level=3)
        written.append(p)
    return written


def generate_world_icon(preview_png: Path, out_icon_path: Path) -> Path:
    """Crop a clean 64x64 Minecraft world save `icon.png` from an overview preview PNG."""
    img = Image.open(preview_png).convert("RGB")
    w, h = img.size
    side = int(min(w, h) * 0.78)
    left = int((w - side) * 0.52)
    top = int((h - side) * 0.68)
    icon = img.crop((left, top, left + side, top + side)).resize((64, 64), Image.Resampling.LANCZOS)
    out_icon_path.parent.mkdir(parents=True, exist_ok=True)
    icon.save(out_icon_path, optimize=True)
    return out_icon_path


def render_world_previews(
    world_dir: Path,
    out_dir: Path,
    dimension: str = "minecraft:overworld",
    bounds: tuple[int, int, int, int, int, int] | None = None,
    shots: list[tuple[str, tuple[float, float, float], tuple[float, float, float], float, str, str]] | None = None,
    jar_path: Path | None = None,
    extra_voxels: dict[tuple[int, int, int], str] | None = None,
    width: int = 1440,
    height: int = 900,
) -> list[Path]:
    voxels = read_voxels_from_world(world_dir, dimension=dimension, bounds=bounds)
    return render_voxel_shots(
        voxels,
        out_dir=out_dir,
        shots=shots,
        jar_path=jar_path,
        extra_voxels=extra_voxels,
        width=width,
        height=height,
        label_prefix=world_dir.name,
    )

