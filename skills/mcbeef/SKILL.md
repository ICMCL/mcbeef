---
name: mcbeef
description: "Use when creating, designing, reconstructing, rendering 3D previews or launching the interactive WebGL viewer for, syncing/deploying, or testing a Minecraft Java 26.3+ minigame map and bound datapack using mcbeef (e.g., 新建小游戏、设计好看的地图建筑与浮空岛主题、渲染 .mca 3D 预览图、启动网页 3D 交互预览 mcbeef web、部署或拉回客户端存档、运行无头 GameTest)."
argument-hint: "<project-slug or task description>"
---

# `mcbeef` — Minecraft 26.3+ Bound Map + Datapack Workflow

Follow this standardized workflow whenever creating a new Minecraft minigame or iterating on a map/datapack. All new games bind their static map (`.mca` chunks) and pure-logic datapack together.

## 1. Scaffold or Inspect (`map_project.json`)

- **New game**:
  ```powershell
  mcbeef init <slug> --ns <2-4-char-ns> --title "<中文游戏名>"
  ```
- **Existing bound game**: Read `<project>/map_project.json` and `<project>/DESIGN.md` first to confirm exact coordinate boundaries separating:
  1. **Static `.mca` architecture** (island, terrain, lobby, stands — written only to `world/`, never overwritten at runtime so Creative-mode edits survive);
  2. **Dynamic match zone** (inner playable floor/destructible walls — refreshed each round via `<ns>:arena/reset_round`).

## 2. Procedural Map Architecture & Closed-Loop Visual Design

**Before writing any map builder code**, load [map-aesthetics.md](./references/map-aesthetics.md) and apply its architectural laws so generated maps never look like flat floating concrete boxes:

1. **Pick a Distinct Theme & Biome**: Choose a cohesive palette from [map-aesthetics.md](./references/map-aesthetics.md) (avoid copying quartz boxes or repeating the exact same palette across sibling games) and set the matching void `"biome"` in `map_project.json`.
2. **Enforce the 4 Structural Laws in `<project>/tools/build_map.py`** (`mcbeef.builder.VoxelBuilder`):
   - **Organic Grounding**: Support arenas on tapered cliff islands (`b.tapered_island(...)` with stratified geology) or stepped architectural plinths — never a 1-block-thick floating rectangle.
   - **Sightline-First Section**: Elevate the lobby deck `+4..+6` blocks above the arena floor; keep the front overlook open-air with **zero glass roofs or full-height glass walls**; bound the arena with `2..3`-block solid side-boards topped by invisible `barrier` blocks so directional sunlight casts crisp shadows.
   - **60 / 25 / 10 / 5 Material Hierarchy**: 60% textured natural base, 25% framing pilasters/coping trim (break up walls every `4..5` blocks), 10% flush warm lamps (`ochre_froglight` / `sea_lantern` / `copper_bulb`) + water/foliage micro-scenery, and **$\le 5\%$ saturated concrete** strictly for team pads, striped cabanas, and gameplay markers.
   - **Single Source of Reset Commands**: Wrap ONLY dynamic per-round blocks inside `with b.record_commands():` and export via `b.write_mcfunction(...)`.
3. **Compile & Audit 3 Camera Angles Visually (`Build → Render → View → Refine`)**:
   ```powershell
   mcbeef build
   ```
   Always inspect all 3 rendered PNGs (`preview_overview.png` silhouette, `preview_court.png` lobby-to-court sightline, `preview_lobby.png` signboard/control clearance) — or inspect interactively via `mcbeef web` — and refine geometry/colors before finalizing.

## 3. Bound Datapack Conventions & `26.3` Anti-Pitfalls

- **Zero-Install Auto-Boot**: Keep `load.mcfunction` (`scoreboard players set #lobby_synced <ns>_var 0`) + `tick.mcfunction` (`unless score #lobby_synced <ns>_var matches 1 in minecraft:overworld if loaded 0 64 0 run function <ns>:internal/world_boot`). Opening the save in Singleplayer must work immediately with zero manual `/function install` commands, and `/reload` must refresh lobby `text_display` entities.
- **Creative-Safe Item Cleanup**: In `util/item.mcfunction`, check `execute unless data entity @s Item.components."minecraft:custom_data".<ns>_kit run return 0` on line 1 so dropped blocks in Creative mode are never deleted.
- **Non-Clipping Wall Signboards**: Never use `billboard:"center"` near walls (oblique viewing angles rotate edges into blocks) and never place coordinates inside wall block bounds (`[W, W+1]`). Always use `mcbeef.builder.wall_signboard_cmd(...)` (`billboard:"fixed"`, `0.12` blocks proud of the wall face, `brightness:{sky:15,block:15}`, positioned clear of protruding lamps/buttons/lecterns).
- **Quote-Free Dynamic NBT Text**: In `26.3+`, `{nbt:"...", storage:"..."}` renders literal `"..."` SNBT quotes around strings unless `"interpret": true` is included (use `mcbeef.builder.nbt_text_ref`).

## 4. Headless Vanilla 26.3 Verification

Add assertions in `<project>/tests/match_rules.mcfunction` covering both static `.mca` coordinates and gameplay state machines (plus optional `<project>/tests/*Test.java` for packet/entity physics), then run inside the project directory:

```powershell
mcbeef test
```

Do not consider work complete until `mcbeef test` passes with zero errors on the pre-built `world/` `.mca` chunks.

## 5. Two-Way Client Save Sync & Packaging

All CLI commands default to the current directory `.` (or accept an explicit `<project>` path from anywhere):

- **Sync datapack only (default — preserves user's in-game Creative `.mca` edits)**:
  ```powershell
  mcbeef deploy
  ```
- **Overwrite client save map with code-generated `.mca`**:
  ```powershell
  mcbeef deploy --overwrite-map
  ```
- **Pull user's Creative-mode `.mca` edits from `.minecraft/.../saves/<slug>` back into repo `world/` and refresh `previews/*.png`**:
  ```powershell
  mcbeef deploy --pull-map
  ```
- **Package standalone shareable archive `dist/<slug>-26.3-world.zip` (without touching `.minecraft`)**:
  ```powershell
  mcbeef package
  ```
- **Export `.nbt` structure (for Litematica / Misode / `structura-render`)**:
  ```powershell
  mcbeef export-nbt dist/<slug>.nbt
  ```
