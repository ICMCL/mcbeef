# Procedural Minecraft Map Aesthetics & Architectural Playbook (`mcbeef`)

Use these rules whenever generating or redesigning a Minecraft minigame map in Python (`VoxelBuilder`). They prevent the classic AI "floating concrete shoebox" look and produce sunlit, readable, handcrafted-feeling arenas.

---

## 1. Anti-Patterns to Never Generate

- **No 1-block-thick floating slabs**: Every floating arena must sit on a tapered organic island or a stepped multi-tier architectural plinth (`6..10` blocks of vertical under-structure).
- **No sealed glass boxes or flat glass ceilings**: Unless gameplay explicitly requires an indoor ceiling, keep the sky **100% open** so directional sunlight casts diagonal shadows across walls, bleachers, and water. Use invisible `barrier` blocks above low (`2..3` block) decorative perimeter walls to contain players and projectiles.
- **No generic white-quartz cubes or concrete floods**: High-saturation `*concrete` blocks lack surface texture and look flat under shaders/raytracing. Keep pure concrete under **5%** of total blocks (strictly for team pads, striped awnings, and active objective walls).
- **No torch spam**: Never scatter `torch` on floors. Embed flush light blocks (`ochre_froglight`, `verdant_froglight`, `pearlescent_froglight`, `sea_lantern`, `shroomlight`, `copper_bulb[lit=true]`) at regular intervals (`every 4..6 blocks`) along walkways, court centerlines, or pavilion cornices.

---

## 2. Sightline-First Elevation Section

Design the vertical cross-section (`Y` coordinates) around **what a waiting/spectating player sees**:

```text
North Pavilion Backwall (y=69..76, z=-21) + Striped Roof Eave
       │  Signboard proud of wall (z=-19.88, billboard:"fixed")
       ▼
Elevated Lobby Deck & Boardwalk Overlook (y=68..69, standing y=69..70, z=-20..-12)
       │  Open sightline! Only invisible `barrier` at z=-11 (no glass wall!)
       ▼  (~18° natural downward viewing angle)
Low Court Side-Board (y=65..66 solid + y=67..71 `barrier`, z=-11)
       ▼
Open-Air Arena Court Floor (y=64, z=-10..+10) + Flanking Team Towers (x=±16)
       ▼
South Bleachers / Awning / Lagoon Rim (y=63..69, z=+11..+18)
       ▼
Tapered Cliff Island Base (y=56..63, power-curve silhouette + wave wobble)
```

- **Key math**: With the court at `y = 64` and the lobby boardwalk at `y = 68` (player eye `y ≈ 70.6`), a `2`-block solid court side-board (`y = 65..66`) leaves **100% of the near court floor (`z = -10..+10`) unobstructed** from the lobby railing!

---

## 3. The 60 / 25 / 10 / 5 Material Hierarchy & Framing Modulus

Every structure should combine at least 4 coordinated materials:

| Share | Role | Architectural Rule |
|---|---|---|
| **60%** | **Primary Base** | Textured stone/wood (`smooth_sandstone`, `tuff_bricks`, `pale_oak_planks`, `polished_blackstone_bricks`). |
| **25%** | **Structural Trim & Coping** | Frame every floor edge, wall top, and corner; insert vertical pilasters every `4..5` blocks (`cut_sandstone`, `chiseled_*`, `stripped_*_log`, `prismarine_bricks`). Never leave a flat wall wider than 5 blocks uninterrupted. |
| **10%** | **Flush Lighting, Water & Foliage** | Recessed `water` moats/lagoons (depth `2` blocks so turquoise water tint develops, dotted with coral/sea pickles/lily pads), custom trees/planters, and flush lamps. |
| **≤ 5%** | **High-Contrast Team & UI Accents** | Two-tone alternating awning stripes (`(x // 2) % 2 == 0`), team selection pads, emerald start button, and destructible/objective blocks. |

---

## 4. Five Curated Theme Palettes (Avoid Repeating Styles Across Games)

Check sibling projects in the workspace first so each minigame gets its own distinct atmosphere:

### Theme A — Sunny Coast Resort (`晴空海岸礁岛`, used by `sulfur-breach`)
- **Void Biome**: `minecraft:warm_ocean` (vivid turquoise water)
- **Island Strata (`y_bottom -> y_top`)**: `["terracotta", "sandstone", "smooth_sandstone", "cut_sandstone", "sand"]`
- **Court & Trim**: `smooth_sandstone` + `bamboo_mosaic` + `birch_planks` + `prismarine_bricks` + `26.3` `sulfur_bricks` / `polished_sulfur` / `chiseled_sulfur`
- **Scenery & Lights**: Recessed turquoise coral lagoons (`brain_coral_block`, `tube_coral_block`, `sea_pickle[pickles=3,waterlogged=true]`), curved `jungle_log` + `jungle_leaves[persistent=true]` palm trees (`b.add_palm_tree`), striped beach cabanas, `ochre_froglight`

### Theme B — Sakura Cloud Courtyard (`樱庭云阶浮岛`)
- **Void Biome**: `minecraft:cherry_grove`
- **Island Strata**: `["deepslate", "tuff", "tuff_bricks", "calcite", "moss_block"]`
- **Court & Trim**: `calcite` + `pale_oak_planks` + `polished_tuff` + `stripped_cherry_log` pillars + `dark_oak_slab` upturned eaves
- **Scenery & Lights**: Koi pond moats with `lily_pad` & `sea_lantern`, gnarled cherry blossoms (`cherry_log` + `cherry_leaves[persistent=true]` canopies), `pearlescent_froglight`

### Theme C — Trial Copper Foundry (`试炼铜绿工坊`)
- **Void Biome**: `minecraft:plains`
- **Island / Plinth Strata**: `["cobbled_deepslate", "polished_deepslate", "tuff_bricks", "polished_tuff", "cut_copper"]`
- **Court & Trim**: `tuff_bricks` + `chiseled_tuff` + `waxed_oxidized_cut_copper` borders + `waxed_copper_grate` vents + `polished_deepslate` pillars
- **Scenery & Lights**: Sunken gear/lava-glass channels (`orange_stained_glass` over `lava` or `magma_block`), industrial gantry arches, `waxed_copper_bulb[lit=true]` & `shroomlight`

### Theme D — Crimson Bastion Crucible (`玄武熔岩堡垒`)
- **Void Biome**: `minecraft:basalt_deltas` or `minecraft:crimson_forest`
- **Island Strata**: `["blackstone", "basalt", "polished_basalt", "polished_blackstone_bricks", "cracked_polished_blackstone_bricks"]`
- **Court & Trim**: `polished_blackstone_bricks` + `deepslate_tiles` + `gilded_blackstone` accents + `crimson_hyphae` trim + `chiseled_polished_blackstone`
- **Scenery & Lights**: Glowing magma trenches, crenellated watchtowers with team banners, `shroomlight` & `magma_block`

### Theme E — Alpine Frost Peak (`极地冰晶雪峰`)
- **Void Biome**: `minecraft:frozen_peaks`
- **Island Strata**: `["deepslate", "stone", "andesite", "packed_ice", "snow_block"]`
- **Court & Trim**: `stone_bricks` + `spruce_planks` + `stripped_spruce_log` timber frames + `packed_ice` / `blue_ice` inlays
- **Scenery & Lights**: Frozen glacial pools, tiered spruce chalet stands, `verdant_froglight` & `sea_lantern`

---

## 5. Signature Architectural Recipes (`VoxelBuilder`)

1. **Organic Floating Island (`b.tapered_island`)**:
   - Center the island slightly toward the lobby (`center_z = -2`) so the elevated north pavilion has generous cliff support, and keep `rx_top / rz_top` `10..14` blocks wider than the arena so walkways, trees, or lagoons breathe naturally around the court.
2. **Horizon-Framing Landmarks**:
   - Place medium-height vertical accents (`6..9` blocks tall) on the left/right flanks or four corners (e.g., team bastions at `x = ±16`, corner trees, or timber bell towers) so the 45° overview silhouette has a dynamic crown rather than a flat tabletop.
3. **Striped Canopies & Cabanas**:
   - Alternate `white_concrete` with a theme/team color every 1 or 2 blocks (`"red_concrete" if x % 2 == 0 else "white_concrete"`) supported on slender `stripped_*_log` or `*fence` posts (`4` blocks clear headroom) to create instant resort/festival readability.
4. **Wall-Mounted UI Clearance (`wall_signboard_cmd`)**:
   - Leave a clean, lamp-free central bay on the lobby backwall (`x = -2..+2, y = 70..73`) for the `billboard:"fixed"` rules signboard (`0.12` blocks proud of the wall face). Place wall lamps on structural pilasters (`x = -5, +5`) and place the start button (`x = -3`) and settings lectern (`x = +3`) symmetrically on either side.

---

## 6. Mandatory 3-Shot Visual Audit Checklist

Configure `preview_shots` in `map_project.json` and inspect all 3 PNGs after `mcbeef build` (plus `mcbeef web` when checking non-cube stairs/slabs/lecterns):

1. **`preview_overview.png` (45° Bird's-Eye)**: Does the island/plinth taper naturally? Are the flanking towers/trees balanced? Is pure concrete kept minimal?
2. **`preview_court.png` (High Lobby-to-Court Sightline)**: Can players on the lobby promenade clearly see the entire arena floor, centerline, and both goals/walls with zero roof/wall occlusion?
3. **`preview_lobby.png` (Reverse Shot Facing Lobby Pavilion)**: Are team selection cabanas immediately obvious? Are wall lamps, buttons, lecterns, and signboards cleanly separated with zero block clipping?
