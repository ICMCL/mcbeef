# mcbeef 🥩

> **Meatier than `beet`**: Native Minecraft Java **26.3+** (`DataVersion 5023`) **Bound World (`.mca`) + Datapack** builder, interactive **`deepslate` WebGL 3D map viewer**, 1-second 3D raytraced previewer, two-way Creative save syncer, and headless vanilla GameTest runner.

[![Python 3.11+](https://img.shields.io/badge/python-3.11%2B-blue.svg)](#installation)
[![Minecraft 26.3+](https://img.shields.io/badge/minecraft-26.3%2B-brightgreen.svg)](#why-mcbeef)
[![License: MIT](https://img.shields.io/badge/license-MIT-yellow.svg)](./LICENSE)

---

## Why `mcbeef`?

In the Minecraft mapmaking ecosystem, tooling has traditionally been split into two disconnected halves:
1. **Datapack build tools** (like [`beet`](https://github.com/mcbeet/beet)) manage `data/` and `assets/`, but know nothing about generating playable `level.dat` void saves, writing `.mca` chunks, pulling Creative-mode map edits back from `.minecraft/saves/`, or rendering 3D map previews.
2. **World / chunk libraries** (`Amulet`, `mcapy`) target older `1.18–1.21` world layouts and lag behind **Minecraft 26.1–26.3+ (`DataVersion 5023`)**, where Mojang moved overworld regions to `dimensions/minecraft/overworld/region/*.mca`, split gamerules/clocks/worldgen into `data/minecraft/*.dat`, and introduced heterogeneous block-state `palette` encoding.

**`mcbeef`** welds **Map (`.mca`) + Datapack** together into a single lightweight workflow (`numpy` + `Pillow` only), while remaining **100% compatible with `beet` and `structura-render`** when you want them:

- **Direct `26.3+` Anvil `.mca` Read & Write (`< 0.1s`)** — Write floating islands, stadiums, and lobbies straight into `.mca` chunks (`minecraft:warm_ocean` pure void preset). Players open the save and play immediately with **zero `/function <ns>:install` lag or block-placing bloat**.
- **Two-Way Creative Mode Sync (`--pull-map`)** — Default `mcbeef deploy` hot-updates your datapack while **preserving hand-made Creative-mode block edits** in `.minecraft/.../saves/<slug>`. Run `mcbeef deploy <project> --pull-map` to pull your in-game `.mca` edits back into Git and re-render previews.
- **Interactive 60 FPS WebGL 3D Map Viewer (`mcbeef web`)** — Powered by [`misode/deepslate`](https://github.com/misode/deepslate) (bundled offline in `src/mcbeef/web/static/`, declared in `web/package.json`). Streams `.mca` chunks + local `.jar` blockstates/models/textures directly into your browser with exact non-cube 3D models (stairs, slabs, angled lecterns, wall buttons, fences), 360° orbit/pan/zoom + `WASD` fly camera, Y-layer cross-section slicers, live rebuild button, and mouse-hover `(x, y, z)` blockstate inspector.
- **1-Second 3D Raytraced Previews from Real `.jar` Assets** — Automatically walks `assets/minecraft/blockstates/*.json → models/block/*.json` inside any local Minecraft `.jar` (zero hardcoded block tables; instant support for new `26.3` blocks like `polished_sulfur` and `sulfur_bricks`), rendering sunny hard shadows, ambient occlusion, and turquoise water refraction.
- **Ecosystem Bridges Built In** — Includes a native **`beet` plugin** (`mcbeef.beet_plugin`), vanilla **Java Structure `.nbt` export** (`mcbeef export-nbt`), and an optional **`structura-render` backend** (`--engine structura` for exact stair/slab/banner geometry, SVG floorplans, and `.glb` 3D exports).
- **Headless Vanilla `26.3` GameTest Runner** — Boots the real Minecraft `26.3` server (`GameTestMainUtil`) directly on your pre-built `.mca` world to verify both chunk geometry and gameplay state machines in ~1 second.
- **Bundled AI Agent Skill ([`skills/mcbeef/SKILL.md`](./skills/mcbeef/SKILL.md))** — Ready for GitHub Copilot / Claude Code (`npx skills add ICMCL/mcbeef`) so AI agents design maps visually in a closed **Build → Render → View PNG → Refine → GameTest** loop.

---

## Installation

```bash
# Lightweight core (only numpy + Pillow)
pip install -e .

# Optional: enable beet pipeline plugin & structura-render (.glb / SVG / exact non-cube models)
pip install -e ".[all]"
```

*(You can also invoke `python -m mcbeef` directly without installing if cloned alongside your projects.)*

---

## CLI Quick Start

```bash
# 1. Scaffold a new bound Map + Datapack minigame (generates .mca world, 26.3 Dialog menu, previews & tests)
mcbeef init sky-volley --ns sv --title "晴空排球"
cd sky-volley

# 2. Rebuild .mca chunks from Python VoxelBuilder + render 3D PNG previews & 64x64 save icon.png
#    (Target defaults to current directory `.`, or pass a folder explicitly from anywhere: `mcbeef build sky-volley`)
mcbeef build

# 3. Open interactive 60 FPS WebGL 3D viewer in browser (orbit, WASD fly, Y-slice, hover coords, live rebuild)
mcbeef web

# 4. Run headless vanilla Minecraft 26.3 GameTest directly against pre-built .mca chunks
mcbeef test

# 5. Sync to local .minecraft (auto-detects version-isolated saves/, preserves Creative edits by default)
mcbeef deploy

# 6. Export standalone shareable world archive dist/<slug>-26.3-world.zip (without touching .minecraft)
mcbeef package

# 6. Pull hand-edited Creative chunks from .minecraft saves/ back into repo world/ & refresh previews
mcbeef deploy --pull-map

# 7. Render 3D previews or open interactive 3D WebGL viewer for ANY existing Minecraft world save folder
mcbeef preview "~/.minecraft/saves/MyWorld" -o previews
mcbeef web "~/.minecraft/saves/MyWorld"

# 8. Export .mca world bounds to vanilla Structure .nbt (for Litematica / Misode / /place template)
mcbeef export-nbt dist/island.nbt

# 9. Inspect auto-discovered Minecraft/Java paths, or save custom portable paths once to ~/.mcbeef/config.json
mcbeef config
mcbeef config --mc-root "/path/to/.minecraft" --java "/path/to/jdk-25/bin/java"
```

---

## Standard Bound Project Architecture

Every `mcbeef` minigame separates **static architecture** (stored in `world/` `.mca` chunks, never overwritten at runtime) from **dynamic match blocks** (recorded via `with b.record_commands():` for round resets):

```text
my-game/
├── map_project.json             # Declarative slug, namespace, spawn, biome & preview camera shots
├── pack.mcmeta                  # Datapack manifest (pack_format [121, 0])
├── DESIGN.md                    # Gameplay rules & static vs. dynamic coordinate zones
├── data/<ns>/function/
│   ├── load.mcfunction          # Scoreboards, teams, #lobby_synced = 0
│   ├── tick.mcfunction          # Auto-runs internal/world_boot on first loaded tick (zero /install!)
│   ├── internal/world_boot.mcfunction
│   ├── lobby/                   # Non-clipping wall_signboard_cmd labels, team pads, start button
│   └── arena/                   # ONLY inner dynamic match reset (e.g. floor.mcfunction)
├── world/                       # Native 26.3 Anvil world (.mca + level.dat + data/minecraft/*.dat + icon.png)
├── previews/                    # 3D raytraced PNGs rendered directly from world/ .mca
├── tools/
│   └── build_map.py             # VoxelBuilder script generating world/ .mca + dynamic mcfunctions
└── tests/
    └── match_rules.mcfunction   # Vanilla 26.3 GameTest assertions (+ optional *Test.java)
```

---

## Using with `beet` (Optional)

Add `"mcbeef"` (or `"mcbeef.beet_plugin"`) to your `beet.json` pipeline:

```json
{
  "data_pack": { "load": ["."] },
  "pipeline": ["mcbeef.beet_plugin"],
  "meta": {
    "mcbeef": { "render_previews": true }
  }
}
```

---

## Bundled AI Skill

This repository ships an Agent Skill at [`skills/mcbeef/SKILL.md`](./skills/mcbeef/SKILL.md) (with progressive aesthetic reference [`skills/mcbeef/references/map-aesthetics.md`](./skills/mcbeef/references/map-aesthetics.md)) encoding:
- Anti-shoebox procedural architecture laws (tapered cliff islands, sightline-first open-air overlooks, `60/25/10/5` material hierarchy, and 5 curated non-repeating theme palettes);
- Closed-loop visual verification (`mcbeef build` / `mcbeef web` → inspect 3 camera angles → refine);
- `26.3` UI anti-pitfalls (`wall_signboard_cmd` `billboard:"fixed"` anti-wall-clipping & `interpret:true` quote-free NBT text);
- Mandatory headless vanilla `26.3` `mcbeef test` verification.
