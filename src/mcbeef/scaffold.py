"""Project scaffolder (`mcbeef init`) for bound Minecraft 26.3+ Map + Datapack minigames."""
from __future__ import annotations

import json
from pathlib import Path

from .builder import wall_signboard_cmd
from .project import MapProjectConfig, render_project_previews, run_project_map_builder


def _write(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text.strip("\n") + "\n", encoding="utf-8")


def _write_json(path: Path, obj: object) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def scaffold_bound_project(
    target_dir: Path,
    slug: str,
    namespace: str,
    title: str,
    biome: str = "minecraft:warm_ocean",
    build_initial_world: bool = True,
) -> Path:
    """Create a complete bound World + Datapack starter project and optionally build its `.mca` world & previews."""
    root = target_dir.resolve()
    if root.exists() and any(root.iterdir()):
        raise FileExistsError(f"Target directory already exists and is not empty: {root}")

    ns = namespace.lower()
    root.mkdir(parents=True, exist_ok=True)

    # 1. Manifests & gitignore
    _write_json(
        root / "pack.mcmeta",
        {
            "pack": {
                "description": f"{title} · Minecraft Java 26.3",
                "min_format": [121, 0],
                "max_format": [121, 0],
            }
        },
    )
    _write_json(
        root / "map_project.json",
        {
            "slug": slug,
            "namespace": ns,
            "title": title,
            "description": f"{title}（地图与数据包强绑定小游戏）",
            "biome": biome,
            "spawn": {"pos": [0, 70, -15], "yaw": 0.0, "pitch": 18.0},
            "build_script": "tools/build_map.py",
            "preview_shots": [
                {
                    "file": "preview_overview.png",
                    "cam": [-34.0, 92.0, 30.0],
                    "look_at": [0.0, 66.0, -3.0],
                    "fov": 45.0,
                    "title": f"{title} · 全景鸟瞰",
                    "subtitle": "26.3 存档 .mca 直读光追预览 · 浮空竞技岛与二层观景大厅",
                },
                {
                    "file": "preview_arena.png",
                    "cam": [0.5, 79.0, -15.5],
                    "look_at": [0.5, 64.8, 1.5],
                    "fov": 54.0,
                    "title": f"{title} · 露天赛场俯视",
                    "subtitle": "大厅前排无遮挡直视内场动态区域",
                },
                {
                    "file": "preview_lobby.png",
                    "cam": [0.5, 78.0, -5.0],
                    "look_at": [0.5, 70.5, -18.5],
                    "fov": 52.0,
                    "title": f"{title} · 二层选队与规则大厅",
                    "subtitle": "红蓝选队区 · 壁挂规则牌 · 讲台设置与开赛按钮",
                },
            ],
        },
    )
    _write(
        root / ".gitignore",
        """/dist/
/previews/
*.zip
__pycache__/
*.py[cod]
.venv/
/world/players/
/world/session.lock
/logs/""",
    )

    # 2. Docs
    _write(
        root / "DESIGN.md",
        f"""# {title} — 游戏设计文档

- **目标版本**：Minecraft Java Edition **26.3**（`pack_format`: `[121, 0]`）
- **项目标识**：`{slug}`（命名空间：`{ns}`，地图与数据包强绑定）

## 1. 核心玩法与胜负规则
- 待补充核心对抗机制、道具/状态机与回合结算条件。

## 2. 空间分区（静态 `.mca` 景观 vs 动态赛场重置）
- **静态建筑（直接写入 `world/` 的 `.mca` 区块，运行期永不覆盖，支持游戏内创造模式手改）**：
  - 浮空岛体与自然景观（`y = 56..63`）
  - 北侧二层观赛选队大厅（甲板 `y = 68`，出生点 `(0.5, 70.0, -15.0)`，红队区 `x=-11..-8, z=-17..-14`，蓝队区 `x=8..11, z=-17..-14`，观战区 `x=13..14, z=-17..-15`，开赛按钮 `(-3, 70, -20)`，设置讲台 `(3, 69, -20)`）
- **动态赛场区（仅 `x = -12..12, y = 64..70, z = -10..10`，由 `{ns}:arena/reset_round` 每局刷新）**：
  - 对局中会发生破坏、机关变化或方块生成的内场区域。""",
    )
    _write(
        root / "README.md",
        f"""# {title}（Minecraft Java 26.3 绑定地图小游戏）

本项目基于 `mcbeef` 标准工作流构建，地图静态建筑直接存储在 `world/` 的 `.mca` 区块中并与数据包强绑定，进入存档**无需手动执行 `install` 指令**即可直接游玩。

## 常用开发命令

```powershell
cd {slug}

# 1. 构建 .mca 地图并渲染 3D 预览图
mcbeef build

# 2. 打开 60 FPS 网页 3D 交互预览器（基于 misode/deepslate）
mcbeef web

# 3. 跑原版 26.3 无头服务端自动化验证
mcbeef test

# 4. 同步到本机启动器 saves/{slug}（默认保留游戏内手工改图，加 --overwrite-map 强制覆盖地图）
mcbeef deploy

# 5. 导出独立可分享的完整存档压缩包 dist/{slug}-26.3-world.zip
mcbeef package
```""",
    )

    # 3. Map builder
    _write(
        root / "tools" / "build_map.py",
        f'''"""Procedural map builder for {title} (`{slug}`)."""
from __future__ import annotations

from pathlib import Path
import sys

ROOT = Path(__file__).resolve().parents[1]
for _cand in (ROOT.parent / "mcbeef" / "src", ROOT.parent / "mcbeef", ROOT.parent):
    if (_cand / "mcbeef" / "__init__.py").is_file() and str(_cand) not in sys.path:
        sys.path.insert(0, str(_cand))

from mcbeef.anvil import write_world_save
from mcbeef.builder import VoxelBuilder


def build_voxel_world() -> tuple[VoxelBuilder, list[str]]:
    b = VoxelBuilder()

    # 1. Floating island base (static .mca)
    b.tapered_island(0.0, -2.5, y_bottom=56, y_top=63, rx_bottom=15.0, rz_bottom=13.5, rx_top=25.0, rz_top=22.5)
    b.fill(-20, 63, -22, 20, 63, 15, "smooth_sandstone")
    b.setblock(0, 58, 0, "chest")
    for px, pz, lx, lz in ((-21, -18, -2, -2), (21, -18, 2, -2), (-21, 13, -2, 2), (21, 13, 2, 2)):
        b.add_palm_tree(px, 64, pz, lx, lz, height=7)

    # 2. Low open-sightline court perimeter (static .mca)
    b.walls_rect(-13, 64, -11, 13, 66, 11, "cut_sandstone")
    b.walls_rect(-13, 67, -11, 13, 67, 11, "polished_sulfur")
    b.walls_rect(-13, 68, -11, 13, 70, 11, "barrier")

    # 3. Dynamic inner arena floor (recorded to arena/floor.mcfunction AND written to .mca)
    with b.record_commands():
        b.fill(-12, 64, -10, 12, 64, 10, "smooth_sandstone")
        b.fill(-1, 64, -10, 1, 64, 10, "polished_sulfur")
        b.setblock(0, 64, 0, "ochre_froglight")
    floor_cmds = b.clear_cmds()

    # 4. Elevated North overlook lobby (static .mca, deck y=68, standing Y=69/70)
    b.fill(-15, 64, -22, 15, 67, -12, "smooth_sandstone")
    b.fill(-15, 68, -22, 15, 68, -12, "cut_sandstone")
    b.fill(-14, 68, -13, 14, 68, -12, "bamboo_mosaic")
    b.fill(-1, 69, -16, 1, 69, -14, "smooth_sandstone")
    b.setblock(0, 69, -15, "chiseled_sandstone")

    b.fill(-11, 68, -17, -8, 68, -14, "red_concrete")
    b.fill(8, 68, -17, 11, 68, -14, "blue_concrete")
    b.fill(13, 68, -17, 14, 68, -15, "light_gray_concrete")

    b.fill(-15, 69, -21, 15, 74, -21, "smooth_sandstone")
    b.fill(-15, 72, -21, 15, 72, -21, "chiseled_sandstone")
    for px in (-10, -5, 5, 10):
        b.setblock(px, 73, -20, "ochre_froglight")
    b.fill(-15, 75, -22, 15, 75, -20, "yellow_terracotta")
    b.walls_rect(-15, 69, -22, 15, 74, -11, "barrier")

    b.setblock(-3, 70, -21, "emerald_block")
    b.setblock(-3, 70, -20, "stone_button[face=wall,facing=south]")
    b.setblock(3, 69, -20, "lectern[facing=south]")

    return b, floor_cmds


def build_template_world(world_dir: Path | None = None, cfg=None) -> Path:
    from mcbeef.project import MapProjectConfig

    proj = cfg or MapProjectConfig.load(ROOT)
    target = world_dir or (ROOT / "world")
    builder, floor_cmds = build_voxel_world()
    builder.write_mcfunction(
        ROOT / "data" / proj.namespace / "function" / "arena" / "floor.mcfunction",
        floor_cmds,
        header="动态赛场地面刷新",
    )
    write_world_save(
        target,
        builder.voxels,
        level_name=proj.title,
        spawn_pos=proj.spawn_pos,
        spawn_yaw=proj.spawn_yaw,
        spawn_pitch=proj.spawn_pitch,
        biome=proj.biome,
        datapack_names=[proj.slug],
    )
    return target


if __name__ == "__main__":
    out = build_template_world()
    print(f"Generated 26.3 Anvil world at {{out}}")
''',
    )

    # 4. Datapack tags, dialog, and bound lifecycle functions
    _write_json(root / "data" / "minecraft" / "tags" / "function" / "load.json", {"values": [f"{ns}:load"]})
    _write_json(root / "data" / "minecraft" / "tags" / "function" / "tick.json", {"values": [f"{ns}:tick"]})
    _write_json(
        root / "data" / ns / "dialog" / "settings.json",
        {
            "type": "minecraft:multi_action",
            "title": {"text": f"{title} · 比赛菜单", "color": "gold", "bold": True},
            "external_title": {"text": title},
            "can_close_with_escape": True,
            "pause": False,
            "after_action": "close",
            "body": [{"type": "minecraft:plain_message", "contents": {"text": "站在大厅红/蓝区域选队，按绿宝石按钮开始比赛。"}, "width": 300}],
            "columns": 2,
            "actions": [
                {"label": {"text": "恢复默认设置", "color": "yellow"}, "width": 140, "action": {"type": "minecraft:run_command", "command": f"trigger {ns}_cfg set 3"}},
                {"label": {"text": "查看玩法说明", "color": "aqua"}, "width": 140, "action": {"type": "minecraft:run_command", "command": f"trigger {ns}_cfg set 2"}},
            ],
            "exit_action": {"label": {"text": "关闭"}},
        },
    )

    board_cmd = wall_signboard_cmd(
        x=0.5,
        y=71.55,
        wall_block_coord=-21,
        facing="south",
        tags=[f"{ns}_lobby", f"{ns}_cfg_board"],
        text={"text": title, "color": "gold"},
        scale=0.78,
    )
    start_sign_cmd = wall_signboard_cmd(
        x=-2.5,
        y=71.08,
        wall_block_coord=-21,
        facing="south",
        tags=[f"{ns}_lobby"],
        text={"text": "▶ 开始比赛", "color": "green", "bold": True},
        scale=0.85,
        line_width=140,
    )

    fn_dir = root / "data" / ns / "function"
    _write(
        fn_dir / "load.mcfunction",
        f"""scoreboard objectives add {ns}_var dummy
scoreboard objectives add {ns}_const dummy
scoreboard objectives add {ns}_id dummy
scoreboard objectives add {ns}_team dummy
scoreboard objectives add {ns}_cfg trigger
scoreboard objectives add {ns}_left minecraft.custom:minecraft.leave_game

scoreboard players set #20 {ns}_const 20
execute unless score #o_dur {ns}_var matches 0..2 run scoreboard players set #o_dur {ns}_var 1
execute unless score #state {ns}_var matches 0..2 run scoreboard players set #state {ns}_var 0

team add red {{text:"红队",color:"red"}}
team add blue {{text:"蓝队",color:"blue"}}
team modify red color red
team modify blue color blue
team modify red friendlyFire false
team modify blue friendlyFire false

execute in minecraft:overworld run forceload add -48 -48 47 47
scoreboard players set #lobby_synced {ns}_var 0""",
    )
    _write(
        fn_dir / "util" / "item.mcfunction",
        f"""execute unless data entity @s Item.components."minecraft:custom_data".{ns}_kit run return 0
kill @s""",
    )
    _write(
        fn_dir / "tick.mcfunction",
        f"""execute unless score #lobby_synced {ns}_var matches 1 in minecraft:overworld if loaded 0 64 0 run function {ns}:internal/world_boot

scoreboard players add #gt {ns}_var 1
execute as @a[tag=!{ns}_seen] run function {ns}:lobby/welcome
scoreboard players enable @a[tag=!{ns}_ingame] {ns}_cfg
execute as @a[scores={{{ns}_cfg=1..}}] run function {ns}:cfg/open
execute as @e[type=item] run function {ns}:util/item

execute in minecraft:overworld run function {ns}:lobby/tick
execute if score #state {ns}_var matches 1..2 in minecraft:overworld run function {ns}:game/tick""",
    )
    _write(
        fn_dir / "install.mcfunction",
        f"""execute in minecraft:overworld run forceload add -48 -48 47 47
function {ns}:internal/world_boot
execute in minecraft:overworld as @a run function {ns}:lobby/arrive""",
    )
    _write(fn_dir / "menu.mcfunction", f"dialog show @s {ns}:settings")
    _write(
        fn_dir / "internal" / "world_boot.mcfunction",
        f"""scoreboard players set #lobby_synced {ns}_var 1
execute in minecraft:overworld run function {ns}:lobby/build
execute unless score #world_ready {ns}_var matches 1 in minecraft:overworld run function {ns}:arena/reset_round
scoreboard players set #world_ready {ns}_var 1""",
    )
    _write(
        fn_dir / "lobby" / "build.mcfunction",
        f"""setworldspawn 0 70 -15 0 18
kill @e[tag={ns}_lobby]
{board_cmd}
function {ns}:cfg/lobby_board
{start_sign_cmd}
summon text_display -9.0 70.6 -15.0 {{Tags:["{ns}_lobby"],billboard:"center",brightness:{{sky:15,block:15}},text:[{{text:"🔴 红队区\\n",color:"red",bold:true}},{{text:"走入加入",color:"white",bold:false}}]}}
summon text_display 10.0 70.6 -15.0 {{Tags:["{ns}_lobby"],billboard:"center",brightness:{{sky:15,block:15}},text:[{{text:"🔵 蓝队区\\n",color:"aqua",bold:true}},{{text:"走入加入",color:"white",bold:false}}]}}
summon text_display 14.0 70.4 -15.5 {{Tags:["{ns}_lobby"],billboard:"center",brightness:{{sky:15,block:15}},text:[{{text:"👁 观战席\\n",color:"gray",bold:true}},{{text:"取消选队",color:"white",bold:false}}]}}
summon interaction 3.5 69.0 -19.5 {{Tags:["{ns}_lobby","{ns}_cfgnpc"],width:1.1f,height:1.4f,response:1b}}
summon text_display 3.5 70.65 -19.25 {{Tags:["{ns}_lobby"],billboard:"center",brightness:{{sky:15,block:15}},text:{{text:"⚙ 比赛设置（右键）",color:"yellow",bold:true}}}}""",
    )
    _write(fn_dir / "lobby" / "arrive.mcfunction", "execute in minecraft:overworld run tp @s 0.5 70 -15.0 0 18")
    _write(
        fn_dir / "lobby" / "welcome.mcfunction",
        f"""tag @s add {ns}_seen
execute unless entity @s[tag={ns}_ingame] run function {ns}:lobby/arrive
gamemode adventure @s""",
    )
    _write(
        fn_dir / "lobby" / "tick.mcfunction",
        f"""execute as @a[tag=!{ns}_ingame,x=-11,y=68,z=-17,dx=3,dy=3,dz=3] unless score @s {ns}_team matches 1 run function {ns}:lobby/join_red
execute as @a[tag=!{ns}_ingame,x=8,y=68,z=-17,dx=3,dy=3,dz=3] unless score @s {ns}_team matches 2 run function {ns}:lobby/join_blue
execute as @a[tag=!{ns}_ingame,x=13,y=68,z=-17,dx=1,dy=3,dz=2] if score @s {ns}_team matches 1.. run function {ns}:lobby/leave
execute if block -3 70 -20 stone_button[powered=true] if score #state {ns}_var matches 0 run function {ns}:game/start
execute as @e[type=interaction,tag={ns}_cfgnpc] on target run function {ns}:cfg/npc""",
    )
    _write(
        fn_dir / "lobby" / "join_red.mcfunction",
        f"""scoreboard players set @s {ns}_team 1
team join red @s
title @s actionbar {{text:"已加入红队",color:"red"}}""",
    )
    _write(
        fn_dir / "lobby" / "join_blue.mcfunction",
        f"""scoreboard players set @s {ns}_team 2
team join blue @s
title @s actionbar {{text:"已加入蓝队",color:"aqua"}}""",
    )
    _write(
        fn_dir / "lobby" / "leave.mcfunction",
        f"""scoreboard players set @s {ns}_team 0
team leave @s
title @s actionbar {{text:"已切换为观战",color:"gray"}}""",
    )
    _write(
        fn_dir / "cfg" / "lobby_board.mcfunction",
        f"""data modify storage {ns}:cfg txt.status set value "等待开赛"
execute as @e[type=text_display,tag={ns}_cfg_board] run data modify entity @s text set value [{{text:"★ {title} ★\\n",color:"gold",bold:true}},{{text:"站上红/蓝区域选队，灰区旁观\\n",color:"white",bold:false}},{{text:"当前状态: ",color:"gray"}},{{nbt:"txt.status",storage:"{ns}:cfg",interpret:true,color:"green"}}]""",
    )
    _write(
        fn_dir / "cfg" / "npc.mcfunction",
        f"""dialog show @s {ns}:settings
execute as @e[type=interaction,tag={ns}_cfgnpc] run data remove entity @s interaction""",
    )
    _write(
        fn_dir / "cfg" / "open.mcfunction",
        f"""execute if score @s {ns}_cfg matches 2 run tellraw @s [{{text:"[{title}] ",color:"gold"}},{{text:"站红/蓝区选队，按绿宝石按钮开赛。",color:"white"}}]
execute if score @s {ns}_cfg matches 3 run scoreboard players set #o_dur {ns}_var 1
scoreboard players set @s {ns}_cfg 0""",
    )
    _write(
        fn_dir / "arena" / "reset_round.mcfunction",
        f"""fill -12 65 -10 12 70 10 air
function {ns}:arena/floor""",
    )
    _write(
        fn_dir / "game" / "start.mcfunction",
        f"""function {ns}:arena/reset_round
scoreboard players set #state {ns}_var 2""",
    )
    _write(fn_dir / "game" / "tick.mcfunction", "# 对局主循环逻辑")
    _write(
        fn_dir / "game" / "stop.mcfunction",
        f"""scoreboard players set #state {ns}_var 0
execute as @a[tag={ns}_ingame] run tag @s remove {ns}_ingame
execute as @a run function {ns}:lobby/arrive""",
    )

    # 5. Baseline vanilla 26.3 GameTest rules
    _write(
        root / "tests" / "match_rules.mcfunction",
        f"""scoreboard players set #errors {ns}_var 0
execute unless block 0 56 0 terracotta run scoreboard players add #errors {ns}_var 1
execute unless block 0 58 0 chest run scoreboard players add #errors {ns}_var 1
execute unless block -3 70 -21 emerald_block run scoreboard players add #errors {ns}_var 1
execute unless block -3 70 -20 stone_button run scoreboard players add #errors {ns}_var 1
execute unless block 3 69 -20 lectern run scoreboard players add #errors {ns}_var 1
execute unless block -9 68 -15 red_concrete run scoreboard players add #errors {ns}_var 1
execute unless block 9 68 -15 blue_concrete run scoreboard players add #errors {ns}_var 1
execute unless score #world_ready {ns}_var matches 1 run scoreboard players add #errors {ns}_var 1
execute unless entity @e[type=text_display,tag={ns}_cfg_board,limit=1] run scoreboard players add #errors {ns}_var 1
execute store result score #board_zm {ns}_var run data get entity @n[type=text_display,tag={ns}_cfg_board] Pos[2] 1000
execute unless score #board_zm {ns}_var matches -19950..-19500 run scoreboard players add #errors {ns}_var 1""",
    )

    if build_initial_world:
        cfg = MapProjectConfig.load(root)
        wdir = run_project_map_builder(cfg)
        render_project_previews(cfg, wdir)

    return root
