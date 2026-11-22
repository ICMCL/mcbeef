"""Unified CLI for `mcbeef`: `init`, `build`, `preview`, `export-nbt`, `deploy`, `test` (`gametest`)."""
from __future__ import annotations

import argparse
from pathlib import Path
import sys

from .anvil import read_voxels_from_world
from .env import detect_minecraft_env, find_default_jar, get_user_config_path, load_user_config, save_user_config
from .gametest import run_project_gametest
from .preview import render_world_previews
from .project import (
    MapProjectConfig,
    deploy_project,
    export_project_zip,
    render_project_previews,
    run_project_map_builder,
)
from .scaffold import scaffold_bound_project
from .structure import export_voxels_to_structure_nbt, render_with_structura
from .web import serve_interactive_viewer


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="mcbeef",
        description="mcbeef — Meatier than beet: Minecraft 26.3+ Bound World (.mca) + Datapack Toolchain",
    )
    sub = parser.add_subparsers(dest="cmd", required=True)

    # 1. init
    p_init = sub.add_parser("init", help="Scaffold a new bound Map + Datapack minigame project")
    p_init.add_argument("slug", help="Project folder / save slug (e.g. sky-volley)")
    p_init.add_argument("--ns", required=True, help="Short datapack namespace (e.g. sv)")
    p_init.add_argument("--title", required=True, help="Display title of the minigame")
    p_init.add_argument("--biome", default="minecraft:warm_ocean", help="Void world biome (default: minecraft:warm_ocean)")
    p_init.add_argument("--dest-root", type=Path, default=Path("."), help="Parent directory for the new project")
    p_init.add_argument("--no-build", action="store_true", help="Skip initial .mca build & 3D preview render")

    # 2. build
    p_build = sub.add_parser("build", help="Run project map builder (.mca) and render 3D previews + icon.png")
    p_build.add_argument("project", nargs="?", type=Path, default=Path("."), help="Project folder containing map_project.json (default: .)")
    p_build.add_argument("--no-preview", action="store_true", help="Skip 3D preview rendering")

    # 3. deploy
    p_dep = sub.add_parser("deploy", help="Sync bound world + datapack with local .minecraft saves/")
    p_dep.add_argument("project", nargs="?", type=Path, default=Path("."), help="Project folder containing map_project.json (default: .)")
    p_dep.add_argument("--dest", type=Path, default=None, help="Explicit target save path override")
    p_dep.add_argument("--mc-root", type=Path, default=None, help="Explicit .minecraft root override")
    p_dep.add_argument("--overwrite-map", action="store_true", help="Rebuild .mca from code and overwrite target save chunks")
    p_dep.add_argument("--pull-map", action="store_true", help="Pull Creative-edited .mca chunks from save back into repo world/ & re-render previews")
    p_dep.add_argument("--render-previews", action="store_true", help="Force re-rendering 3D preview PNGs")
    p_dep.add_argument("--zip", action="store_true", help="Export shareable dist/<slug>-26.3-world.zip")

    # 3b. package (standalone shareable .zip without requiring .minecraft)
    p_pkg = sub.add_parser("package", help="Export shareable dist/<slug>-26.3-world.zip without deploying to .minecraft")
    p_pkg.add_argument("project", nargs="?", type=Path, default=Path("."), help="Project folder containing map_project.json (default: .)")
    p_pkg.add_argument("-o", "--out", type=Path, default=None, help="Explicit output .zip path")

    # 4. preview
    p_prev = sub.add_parser("preview", help="Render 3D previews from a project or any Minecraft save folder")
    p_prev.add_argument("target", nargs="?", type=Path, default=Path("."), help="Project directory OR Minecraft world save folder (default: .)")
    p_prev.add_argument("-o", "--out", type=Path, default=None, help="Output directory (or output file for --engine structura)")
    p_prev.add_argument("--engine", choices=["raytrace", "structura"], default="raytrace", help="Render backend: built-in fast raytracer or structura-render")
    p_prev.add_argument("--dimension", default="minecraft:overworld")
    p_prev.add_argument("--bounds", type=int, nargs=6, metavar=("X1", "Y1", "Z1", "X2", "Y2", "Z2"))
    p_prev.add_argument("--jar", type=Path, default=None)

    # 5. web (interactive 3D WebGL viewer powered by misode/deepslate)
    p_web = sub.add_parser("web", help="Launch interactive 3D WebGL viewer (misode/deepslate) in browser")
    p_web.add_argument("target", nargs="?", type=Path, default=Path("."), help="Project directory OR Minecraft world save folder (default: .)")
    p_web.add_argument("--host", default="127.0.0.1")
    p_web.add_argument("--port", type=int, default=8765, help="Local HTTP port (0 for random free port)")
    p_web.add_argument("--dimension", default="minecraft:overworld")
    p_web.add_argument("--bounds", type=int, nargs=6, metavar=("X1", "Y1", "Z1", "X2", "Y2", "Z2"))
    p_web.add_argument("--jar", type=Path, default=None)
    p_web.add_argument("--no-open", action="store_true", help="Do not auto-launch external browser")

    # 6. export-nbt
    p_nbt = sub.add_parser("export-nbt", help="Export a bound project or .mca save region to a vanilla Structure .nbt file")
    p_nbt.add_argument("pos_args", nargs="*", metavar="[TARGET] [OUTPUT]", help="Optional project/save folder (default: .) and output .nbt path")
    p_nbt.add_argument("-o", "--out", type=Path, default=None, help="Explicit destination .nbt file path")
    p_nbt.add_argument("--dimension", default="minecraft:overworld")
    p_nbt.add_argument("--bounds", type=int, nargs=6, metavar=("X1", "Y1", "Z1", "X2", "Y2", "Z2"))

    # 7. test / gametest
    for tname in ("test", "gametest"):
        p_gt = sub.add_parser(tname, help="Run headless vanilla Minecraft 26.3 GameTest against the pre-built .mca world")
        p_gt.add_argument("project", nargs="?", type=Path, default=Path("."), help="Project folder containing map_project.json (default: .)")
        p_gt.add_argument("--version-json", type=Path, default=None, help="Optional launcher version JSON override")
        p_gt.add_argument("--java", default=None, help="Optional Java 25 executable override")
        p_gt.add_argument("--publish", type=Path, default=None, help="Optional datapack ZIP output path")

    # 8. config (inspect or persist machine-local paths outside Git)
    p_cfg = sub.add_parser("config", help="Inspect or save machine-local Minecraft / Java paths in ~/.mcbeef/config.json")
    p_cfg.add_argument("--mc-root", default=None, help="Persist custom .minecraft directory")
    p_cfg.add_argument("--jar", default=None, help="Persist custom client .jar path")
    p_cfg.add_argument("--saves", default=None, help="Persist custom saves/ directory")
    p_cfg.add_argument("--java", default=None, help="Persist custom Java 25+ executable path")
    p_cfg.add_argument("--reset", action="store_true", help="Clear saved ~/.mcbeef/config.json overrides")

    args = parser.parse_args(argv)

    if args.cmd == "init":
        out = scaffold_bound_project(
            args.dest_root / args.slug,
            slug=args.slug,
            namespace=args.ns,
            title=args.title,
            biome=args.biome,
            build_initial_world=not args.no_build,
        )
        print(f"Scaffolded new bound Map + Datapack project -> {out}")
        return 0

    if args.cmd == "build":
        cfg = MapProjectConfig.load(args.project)
        wdir = run_project_map_builder(cfg)
        print(f"Built 26.3 Anvil world -> {wdir}")
        if not args.no_preview:
            paths = render_project_previews(cfg, wdir)
            for p in paths:
                print(f"Rendered: {p}")
        return 0

    if args.cmd == "deploy":
        cfg = MapProjectConfig.load(args.project)
        deploy_project(
            cfg,
            dest_save=args.dest,
            mc_root=args.mc_root,
            overwrite_map=args.overwrite_map,
            pull_map=args.pull_map,
            render_previews=args.render_previews,
            export_zip=args.zip,
        )
        return 0

    if args.cmd == "package":
        cfg = MapProjectConfig.load(args.project)
        if not (cfg.root / "world" / "level.dat").is_file():
            run_project_map_builder(cfg)
        zp = export_project_zip(cfg, zip_path=args.out)
        print(f"Packaged shareable world archive -> {zp}")
        return 0

    if args.cmd == "preview":
        t = args.target.resolve()
        is_proj = (t / "map_project.json").is_file()
        cfg_prev = MapProjectConfig.load(t) if is_proj else None
        world_dir = (t / "world") if is_proj else t
        b_tuple = tuple(args.bounds) if args.bounds else None
        if args.engine == "structura":
            out_file = args.out or ((t / "previews" / "structura_hero.png") if is_proj else Path("previews/structura_hero.png"))
            jar = args.jar or find_default_jar()
            vox = read_voxels_from_world(world_dir, dimension=args.dimension, bounds=b_tuple)  # type: ignore[arg-type]
            rendered = render_with_structura(vox, out_file, jar_path=jar)
            print(f"Rendered (structura): {rendered}")
            return 0

        if cfg_prev is not None and args.out is None and b_tuple is None and args.dimension == "minecraft:overworld":
            paths = render_project_previews(cfg_prev, jar_path=args.jar)
        else:
            out_dir = args.out or ((t / "previews") if is_proj else Path("previews"))
            paths = render_world_previews(
                world_dir,
                out_dir=out_dir,
                shots=cfg_prev.preview_shots if (cfg_prev and b_tuple is None) else None,
                dimension=args.dimension,
                bounds=b_tuple,  # type: ignore[arg-type]
                jar_path=args.jar,
                extra_voxels=cfg_prev.extra_preview_voxels if (cfg_prev and b_tuple is None) else None,
            )
        for p in paths:
            print(f"Rendered: {p}")
        return 0

    if args.cmd == "web":
        b_tuple = tuple(args.bounds) if args.bounds else None
        serve_interactive_viewer(
            args.target,
            host=args.host,
            port=args.port,
            dimension=args.dimension,
            bounds=b_tuple,  # type: ignore[arg-type]
            jar_path=args.jar,
            open_browser=not args.no_open,
        )
        return 0

    if args.cmd == "export-nbt":
        pos = args.pos_args
        if len(pos) > 2:
            p_nbt.error("export-nbt accepts at most [TARGET] [OUTPUT].")
        if len(pos) == 0:
            raw_target = Path(".")
            out_path = args.out
        elif len(pos) == 1:
            cand = Path(pos[0])
            if args.out is not None or (cand.exists() and cand.is_dir()):
                raw_target = cand
                out_path = args.out
            else:
                raw_target = Path(".")
                out_path = cand
        else:
            raw_target = Path(pos[0])
            out_path = args.out or Path(pos[1])

        t = raw_target.resolve()
        is_proj = (t / "map_project.json").is_file()
        world_dir = (t / "world") if is_proj else t
        if out_path is None:
            slug = MapProjectConfig.load(t).slug if is_proj else t.name
            out_path = (t / "dist" / f"{slug}.nbt") if is_proj else Path(f"{slug}.nbt")
        b_tuple = tuple(args.bounds) if args.bounds else None
        vox = read_voxels_from_world(world_dir, dimension=args.dimension, bounds=b_tuple)  # type: ignore[arg-type]
        out_p = export_voxels_to_structure_nbt(vox, out_path)
        print(f"Exported Structure NBT -> {out_p} ({len(vox)} blocks)")
        return 0

    if args.cmd in ("test", "gametest"):
        cfg = MapProjectConfig.load(args.project)
        run_project_gametest(
            cfg,
            version_json=args.version_json,
            java_exe=args.java,
            publish_datapack_zip=args.publish,
        )
        return 0

    if args.cmd == "config":
        updates = {
            "mc_root": args.mc_root,
            "client_jar": args.jar,
            "saves_dir": args.saves,
            "java_exe": args.java,
        }
        if args.reset or any(v is not None for v in updates.values()):
            cfg_path = save_user_config(updates, reset=args.reset)
            print(f"Updated user config -> {cfg_path}")
        else:
            print(f"User config file: {get_user_config_path()} (saved={load_user_config() or 'none'})")
        try:
            env = detect_minecraft_env()
            print(f"Resolved mc_root     : {env.mc_root}")
            print(f"Resolved version_json: {env.version_json}")
            print(f"Resolved client_jar  : {env.client_jar}")
            print(f"Resolved saves_dir   : {env.saves_dir}")
            print(f"Resolved java_exe    : {env.java_exe}")
        except FileNotFoundError as exc:
            print(f"Auto-detection status: {exc}")
        return 0

    return 1


if __name__ == "__main__":
    raise SystemExit(main())
