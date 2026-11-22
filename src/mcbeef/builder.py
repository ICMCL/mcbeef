"""Procedural VoxelBuilder DSL, architectural helpers, and anti-clipping entity helpers."""
from __future__ import annotations

from contextlib import contextmanager
import json
import math
from pathlib import Path
from typing import Any, Iterator


class VoxelBuilder:
    """In-memory `(x, y, z) -> block_spec` voxel canvas that can also emit volume-safe `.mcfunction` slices."""

    def __init__(self) -> None:
        self.voxels: dict[tuple[int, int, int], str] = {}
        self.cmds: list[str] = []
        self._recording: bool = False

    @contextmanager
    def record_commands(self) -> Iterator[None]:
        """Record all `fill`/`setblock` calls inside this block into `self.cmds` in addition to `self.voxels`."""
        prev = self._recording
        self._recording = True
        try:
            yield
        finally:
            self._recording = prev

    def fill(
        self,
        x1: int,
        y1: int,
        z1: int,
        x2: int,
        y2: int,
        z2: int,
        block: str,
        record_cmd: bool | None = None,
    ) -> None:
        xa, xb = min(x1, x2), max(x1, x2)
        ya, yb = min(y1, y2), max(y1, y2)
        za, zb = min(z1, z2), max(z1, z2)
        do_rec = self._recording if record_cmd is None else record_cmd
        if do_rec:
            vol = (xb - xa + 1) * (yb - ya + 1) * (zb - za + 1)
            if vol <= 30000:
                if xa == xb and ya == yb and za == zb:
                    self.cmds.append(f"setblock {xa} {ya} {za} {block}")
                else:
                    self.cmds.append(f"fill {xa} {ya} {za} {xb} {yb} {zb} {block}")
            else:
                dx, dy, dz = xb - xa, yb - ya, zb - za
                if dx >= dy and dx >= dz:
                    xm = (xa + xb) // 2
                    self.fill(xa, ya, za, xm, yb, zb, block, record_cmd=True)
                    self.fill(xm + 1, ya, za, xb, yb, zb, block, record_cmd=True)
                elif dy >= dz:
                    ym = (ya + yb) // 2
                    self.fill(xa, ya, za, xb, ym, zb, block, record_cmd=True)
                    self.fill(xa, ym + 1, za, xb, yb, zb, block, record_cmd=True)
                else:
                    zm = (za + zb) // 2
                    self.fill(xa, ya, za, xb, yb, zm, block, record_cmd=True)
                    self.fill(xa, ya, zm + 1, xb, yb, zb, block, record_cmd=True)
                return

        base = block.split("[", 1)[0].replace("minecraft:", "")
        if base in ("air", "cave_air", "void_air"):
            for x in range(xa, xb + 1):
                for y in range(ya, yb + 1):
                    for z in range(za, zb + 1):
                        self.voxels.pop((x, y, z), None)
        else:
            for x in range(xa, xb + 1):
                for y in range(ya, yb + 1):
                    for z in range(za, zb + 1):
                        self.voxels[(x, y, z)] = block

    def setblock(self, x: int, y: int, z: int, block: str, record_cmd: bool | None = None) -> None:
        self.fill(x, y, z, x, y, z, block, record_cmd=record_cmd)

    def clear_cmds(self) -> list[str]:
        out = list(self.cmds)
        self.cmds.clear()
        return out

    def write_mcfunction(self, path: Path, lines: list[str] | None = None, header: str | None = None) -> Path:
        cmds = lines if lines is not None else self.clear_cmds()
        body = ([f"# {header}"] if header else []) + cmds
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text("\n".join(body) + "\n", encoding="utf-8")
        return path

    def walls_rect(
        self,
        x1: int,
        y1: int,
        z1: int,
        x2: int,
        y2: int,
        z2: int,
        block: str,
        record_cmd: bool | None = None,
    ) -> None:
        """Build 4 vertical perimeter walls around `(x1..x2, z1..z2)` spanning `y1..y2`."""
        xa, xb = min(x1, x2), max(x1, x2)
        za, zb = min(z1, z2), max(z1, z2)
        self.fill(xa, y1, za, xb, y2, za, block, record_cmd=record_cmd)
        self.fill(xa, y1, zb, xb, y2, zb, block, record_cmd=record_cmd)
        self.fill(xa, y1, za, xa, y2, zb, block, record_cmd=record_cmd)
        self.fill(xb, y1, za, xb, y2, zb, block, record_cmd=record_cmd)

    def tapered_island(
        self,
        center_x: float,
        center_z: float,
        y_bottom: int,
        y_top: int,
        rx_bottom: float,
        rz_bottom: float,
        rx_top: float,
        rz_top: float,
        layer_materials: list[str] | None = None,
        wave_amp: float = 0.06,
    ) -> None:
        """Generate an organic wave-modulated floating cliff island."""
        total_h = max(1, y_top - y_bottom)
        default_mats = ["terracotta", "sandstone", "smooth_sandstone", "cut_sandstone", "sand"]
        mats = layer_materials or default_mats

        for y in range(y_bottom, y_top + 1):
            t = (y - y_bottom) / total_h
            curve = t ** 0.62
            rx = rx_bottom + (rx_top - rx_bottom) * curve
            rz = rz_bottom + (rz_top - rz_bottom) * curve
            m_idx = min(len(mats) - 1, int(round(t * (len(mats) - 1))))
            mat = mats[m_idx]

            z_lo = int(math.floor(center_z - rz - 2))
            z_hi = int(math.ceil(center_z + rz + 2))
            for z in range(z_lo, z_hi + 1):
                dz = (z - center_z) / max(rz, 0.01)
                if abs(dz) > 1.05:
                    continue
                wobble = wave_amp * math.sin(z * 0.45) + (wave_amp * 0.65) * math.cos(z * 0.8)
                rem = max(0.0, 1.0 + wobble - dz * dz)
                if rem <= 0.0:
                    continue
                half_x = int(math.floor(rx * math.sqrt(rem)))
                if half_x >= 1:
                    xa = int(round(center_x - half_x))
                    xb = int(round(center_x + half_x))
                    self.fill(xa, y, z, xb, y, z, mat)

    def add_palm_tree(self, bx: int, by: int, bz: int, lean_x: int, lean_z: int, height: int = 7) -> None:
        """Build a curved tropical palm tree with stripped_jungle_log, froglight coconuts, and azalea fronds."""
        self.fill(bx - 1, by - 1, bz - 1, bx + 1, by - 1, bz + 1, "moss_block")
        top_x, top_y, top_z = bx, by + height, bz
        for step in range(height):
            t = (step / max(height - 1, 1)) ** 1.45
            tx = int(round(bx + lean_x * t))
            tz = int(round(bz + lean_z * t))
            ty = by + step
            self.setblock(tx, ty, tz, "stripped_jungle_log")
            top_x, top_y, top_z = tx, ty, tz

        for dx, dz in ((1, 0), (-1, 0), (0, 1), (0, -1)):
            if (dx + dz + bx) % 2 == 0:
                self.setblock(top_x + dx, top_y - 1, top_z + dz, "ochre_froglight")

        self.fill(top_x - 1, top_y + 1, top_z - 1, top_x + 1, top_y + 1, top_z + 1, "azalea_leaves[persistent=true]")
        self.setblock(top_x, top_y + 1, top_z, "flowering_azalea_leaves[persistent=true]")
        directions = [(1, 0), (-1, 0), (0, 1), (0, -1), (1, 1), (1, -1), (-1, 1), (-1, -1)]
        for i, (dx, dz) in enumerate(directions):
            reach = 3 if dx == 0 or dz == 0 else 2
            for r in range(1, reach + 1):
                fx = top_x + dx * r
                fz = top_z + dz * r
                fy = top_y + (1 if r == 1 else (0 if r == 2 else -1))
                leaf = (
                    "flowering_azalea_leaves[persistent=true]"
                    if (r == 2 and i % 2 == 0)
                    else "azalea_leaves[persistent=true]"
                )
                self.setblock(fx, fy, fz, leaf)


def wall_signboard_cmd(
    x: float,
    y: float,
    wall_block_coord: int,
    facing: str = "south",
    tags: list[str] | None = None,
    text: dict[str, Any] | list[Any] | None = None,
    scale: float = 0.78,
    line_width: int = 280,
    background: int = 1073741824,
    offset: float = 0.12,
) -> str:
    """Generate a guaranteed non-clipping wall-mounted `text_display` summon command.

    Places a `billboard:"fixed"` signboard `offset` blocks proud of `wall_block_coord`'s outer face
    with full sky/block brightness so viewing from oblique angles never clips into the wall.
    """
    facing = facing.lower()
    if facing == "south":  # Wall block at z = W -> south face is W + 1.0, normal +Z, yaw = 0
        px, pz, yaw = x, float(wall_block_coord + 1) + offset, 0.0
    elif facing == "north":  # Wall block at z = W -> north face is W, normal -Z, yaw = 180
        px, pz, yaw = x, float(wall_block_coord) - offset, 180.0
    elif facing == "east":  # Wall block at x = W -> east face is W + 1.0, normal +X, yaw = -90
        px, pz, yaw = float(wall_block_coord + 1) + offset, x, -90.0
    elif facing == "west":  # Wall block at x = W -> west face is W, normal -X, yaw = 90
        px, pz, yaw = float(wall_block_coord) - offset, x, 90.0
    else:
        raise ValueError(f"Unsupported facing: {facing!r}")

    tag_str = ",".join(json.dumps(t, ensure_ascii=False) for t in (tags or ["lobby_sign"]))
    txt_json = json.dumps(text or {"text": ""}, ensure_ascii=False, separators=(",", ":"))
    return (
        f"summon text_display {px:.2f} {y:.2f} {pz:.2f} "
        f'{{Tags:[{tag_str}],billboard:"fixed",Rotation:[{yaw:.1f}f,0.0f],line_width:{line_width},'
        f"background:{background},brightness:{{sky:15,block:15}},"
        f"transformation:{{left_rotation:[0f,0f,0f,1f],right_rotation:[0f,0f,0f,1f],"
        f"translation:[0f,0f,0f],scale:[{scale:.2f}f,{scale:.2f}f,{scale:.2f}f]}},"
        f"text:{txt_json}}}"
    )


def nbt_text_ref(path: str, storage: str, color: str = "white") -> dict[str, Any]:
    """Create a 26.3+ quote-free dynamic NBT text component (`interpret: True` avoids literal SNBT quotes)."""
    return {"nbt": path, "storage": storage, "interpret": True, "color": color}
