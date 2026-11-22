---
name: mcbeef
description: "Use when creating, designing, reconstructing, rendering 3D previews or launching the interactive WebGL viewer for, syncing/deploying, or testing a Minecraft Java 26.3+ minigame map and bound datapack using mcbeef (e.g., 新建小游戏、设计/重构地图建筑、渲染 .mca 3D 预览图、启动网页 3D 交互预览 mcbeef web、部署或拉回客户端存档、运行无头 GameTest)."
argument-hint: "<project-slug or task description>"
---

# `mcbeef` — Minecraft 26.3+ Bound Map + Datapack Workflow

Follow this standardized workflow whenever creating a new Minecraft minigame or iterating on a map/datapack. All new games bind their static map (`.mca` chunks) and pure-logic datapack together.

## 1. Scaffold or Inspect (`map_project.json`)

- **New game**:
  ```powershell
  mcbeef init <slug> --ns <2-4-char-ns> --title "<中文游戏名>"
  ```
  *(Or `python -m mcbeef init ...` when running from source without `pip install -e`.)*
- **Existing bound game**: Read `<project>/map_project.json` and `<project>/DESIGN.md` first to confirm exact coordinate boundaries separating:
  1. **Static `.mca` architecture** (island, terrain, lobby, stands — written only to `world/`, never overwritten at runtime so Creative-mode edits survive);
  2. **Dynamic match zone** (inner playable floor/destructible walls — refreshed each round via `<ns>:arena/reset_round`).

## 2. Closed-Loop 3D Visual Map Design (Build → Render → View → Refine)

Never write thousands of `fill`/`setblock` lines blindly:
1. Model static architecture in `<project>/tools/build_map.py` (or `build_script` in `map_project.json`) using `mcbeef.builder.VoxelBuilder`:
   - Use `b.tapered_island(...)`, `b.walls_rect(...)`, `b.add_palm_tree(...)`, etc. for static `.mca` geometry.
   - Wrap ONLY dynamic per-round reset blocks inside `with b.record_commands():` and export with `b.write_mcfunction(...)`.
   - Design sightlines mathematically (e.g., elevate overlook lobby decks above low 3-block court side-boards + `barrier` upper containment; avoid sealed glass-box lids unless gameplay requires a ceiling).
2. Compile `.mca` chunks and render 3D raytraced previews directly from `.mca`:
   ```powershell
   mcbeef build <project>
   ```
3. **Inspect every rendered `previews/*.png` visually** (or launch the interactive `misode/deepslate` WebGL 3D viewer via `mcbeef web <project>`) to verify proportions, exact non-cube models (stairs/slabs/lecterns/buttons), Y-layer cross sections, sun shadows, sightlines, and entity/block clearance. Refine `build_map.py` and re-render before finalizing.

## 3. Bound Datapack Conventions & `26.3` Anti-Pitfalls

- **Zero-Install Auto-Boot**: Keep `load.mcfunction` (`scoreboard players set #lobby_synced <ns>_var 0`) + `tick.mcfunction` (`unless score #lobby_synced <ns>_var matches 1 in minecraft:overworld if loaded 0 64 0 run function <ns>:internal/world_boot`). Opening the save in Singleplayer must work immediately with zero manual `/function install` commands, and `/reload` must refresh lobby `text_display` entities.
- **Non-Clipping Wall Signboards**: Never use `billboard:"center"` near walls (oblique viewing angles rotate edges into blocks) and never place coordinates inside wall block bounds (`[W, W+1]`). Always use `mcbeef.builder.wall_signboard_cmd(...)` (`billboard:"fixed"`, `0.12` blocks proud of the wall face, `brightness:{sky:15,block:15}`, positioned clear of protruding lamps/buttons/lecterns).
- **Quote-Free Dynamic NBT Text**: In `26.3+`, `{nbt:"...", storage:"..."}` renders literal `"..."` SNBT quotes around strings unless `"interpret": true` is included (use `mcbeef.builder.nbt_text_ref`).

## 4. Headless Vanilla 26.3 Verification

Add assertions in `<project>/tests/match_rules.mcfunction` covering both static `.mca` coordinates and gameplay state machines (plus optional `<project>/tests/*Test.java` for packet/entity physics), then run:

```powershell
mcbeef test <project>
```

Do not consider work complete until `mcbeef test` passes with zero errors on the pre-built `world/` `.mca` chunks.

## 5. Two-Way Client Save Sync & Export

- **Sync datapack only (default — preserves user's in-game Creative `.mca` edits)**:
  ```powershell
  mcbeef deploy <project> --zip
  ```
- **Overwrite client save map with code-generated `.mca`**:
  ```powershell
  mcbeef deploy <project> --overwrite-map --zip
  ```
- **Pull user's Creative-mode `.mca` edits from `.minecraft/.../saves/<project>` back into repo `world/` and refresh `previews/*.png`**:
  ```powershell
  mcbeef deploy <project> --pull-map
  ```
- **Export `.nbt` structure (for Litematica / Misode / `structura-render`)**:
  ```powershell
  mcbeef export-nbt <project> dist/<slug>.nbt
  ```
