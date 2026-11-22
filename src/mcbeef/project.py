"""Declarative project config, environment auto-discovery, and two-way bound world deployment."""
from __future__ import annotations

from dataclasses import dataclass, field
import importlib.util
import inspect
import json
from pathlib import Path
import shutil
from typing import Any
import zipfile

from .env import MinecraftEnv, detect_minecraft_env
from .preview import generate_world_icon, render_world_previews


@dataclass
class MapProjectConfig:
    root: Path
    slug: str
    namespace: str
    title: str
    description: str = ""
    biome: str = "minecraft:warm_ocean"
    spawn_pos: tuple[int, int, int] = (0, 70, -15)
    spawn_yaw: float = 0.0
    spawn_pitch: float = 18.0
    build_script: str = "tools/build_map.py"
    preview_shots: list[tuple[str, tuple[float, float, float], tuple[float, float, float], float, str, str]] | None = None
    extra_preview_voxels: dict[tuple[int, int, int], str] = field(default_factory=dict)

    @classmethod
    def load(cls, project_dir: Path) -> "MapProjectConfig":
        pdir = project_dir.resolve()
        cfg_file = pdir / "map_project.json"
        if not cfg_file.is_file():
            raise FileNotFoundError(f"Missing map_project.json in {pdir}")
        raw: dict[str, Any] = json.loads(cfg_file.read_text(encoding="utf-8"))

        shots = None
        if "preview_shots" in raw and raw["preview_shots"]:
            shots = [
                (
                    s["file"],
                    tuple(s["cam"]),  # type: ignore[arg-type]
                    tuple(s["look_at"]),  # type: ignore[arg-type]
                    float(s.get("fov", 46.0)),
                    str(s.get("title", "")),
                    str(s.get("subtitle", "")),
                )
                for s in raw["preview_shots"]
            ]

        extra_vox: dict[tuple[int, int, int], str] = {}
        for item in raw.get("extra_preview_voxels", []):
            pos = tuple(int(v) for v in item["pos"])
            extra_vox[pos] = str(item["block"])  # type: ignore[index]

        sp = raw.get("spawn", {})
        spos = tuple(int(v) for v in sp.get("pos", [0, 70, -15]))
        return cls(
            root=pdir,
            slug=raw["slug"],
            namespace=raw["namespace"],
            title=raw["title"],
            description=raw.get("description", raw["title"]),
            biome=raw.get("biome", "minecraft:warm_ocean"),
            spawn_pos=spos,  # type: ignore[arg-type]
            spawn_yaw=float(sp.get("yaw", 0.0)),
            spawn_pitch=float(sp.get("pitch", 18.0)),
            build_script=raw.get("build_script", "tools/build_map.py"),
            preview_shots=shots,
            extra_preview_voxels=extra_vox,
        )


def run_project_map_builder(cfg: MapProjectConfig) -> Path:
    """Execute the project's `build_script` (`build_template_world(world_dir)` or `main()`)."""
    script_path = (cfg.root / cfg.build_script).resolve()
    if not script_path.is_file():
        raise FileNotFoundError(f"Project map build script not found: {script_path}")

    spec = importlib.util.spec_from_file_location(f"{cfg.namespace}_map_builder", script_path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Unable to load {script_path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)

    world_dir = cfg.root / "world"
    if hasattr(mod, "build_template_world"):
        fn = mod.build_template_world
        if len(inspect.signature(fn).parameters) >= 2:
            fn(world_dir, cfg)
        else:
            fn(world_dir)
    elif hasattr(mod, "main"):
        mod.main()
    else:
        raise AttributeError(f"{script_path} must define `build_template_world(world_dir)` or `main()`")
    return world_dir


def render_project_previews(cfg: MapProjectConfig, world_dir: Path | None = None, jar_path: Path | None = None) -> list[Path]:
    src_world = world_dir or (cfg.root / "world")
    out_dir = cfg.root / "previews"
    paths = render_world_previews(
        src_world,
        out_dir=out_dir,
        shots=cfg.preview_shots,
        jar_path=jar_path,
        extra_voxels=cfg.extra_preview_voxels or None,
    )
    if paths:
        generate_world_icon(paths[0], src_world / "icon.png")
    return paths


def sync_datapack_into_save(cfg: MapProjectConfig, save_dir: Path) -> Path:
    dp_dest = save_dir / "datapacks" / cfg.slug
    if dp_dest.exists():
        shutil.rmtree(dp_dest)
    dp_dest.mkdir(parents=True, exist_ok=True)
    for fname in ("pack.mcmeta", "README.md", "DESIGN.md"):
        src = cfg.root / fname
        if src.is_file():
            shutil.copy2(src, dp_dest / fname)
    shutil.copytree(cfg.root / "data", dp_dest / "data")
    return dp_dest


def deploy_project(
    cfg: MapProjectConfig,
    dest_save: Path | None = None,
    mc_root: Path | None = None,
    overwrite_map: bool = False,
    pull_map: bool = False,
    render_previews: bool = False,
    export_zip: bool = False,
) -> Path:
    env = detect_minecraft_env(mc_root_hint=mc_root)
    target_save = dest_save or (env.saves_dir / cfg.slug)
    template_world = cfg.root / "world"

    if pull_map:
        src_dims = sorted((target_save / "dimensions").glob("*/*/region"))
        if not src_dims:
            raise FileNotFoundError(f"Live save region folders not found under: {target_save / 'dimensions'}")
        for src_reg in src_dims:
            rel = src_reg.relative_to(target_save)
            dst_reg = template_world / rel
            if dst_reg.exists():
                shutil.rmtree(dst_reg)
            dst_reg.parent.mkdir(parents=True, exist_ok=True)
            shutil.copytree(src_reg, dst_reg)
        render_project_previews(cfg, template_world, jar_path=env.client_jar)
        if (template_world / "icon.png").is_file():
            shutil.copy2(template_world / "icon.png", target_save / "icon.png")
        print(f"Pulled edited .mca chunks from {target_save} -> {template_world} and refreshed previews/")
        return target_save

    need_template = overwrite_map or not (template_world / "level.dat").exists()
    if need_template:
        run_project_map_builder(cfg)
        print(f"Built 26.3 Anvil template world -> {template_world}")

    if render_previews or need_template:
        render_project_previews(cfg, template_world, jar_path=env.client_jar)
    elif not (template_world / "icon.png").exists() and (cfg.root / "previews" / "preview_overview.png").exists():
        generate_world_icon(cfg.root / "previews" / "preview_overview.png", template_world / "icon.png")

    had_existing_map = (target_save / "level.dat").exists()

    if not had_existing_map or overwrite_map:
        target_save.mkdir(parents=True, exist_ok=True)
        shutil.copy2(template_world / "level.dat", target_save / "level.dat")
        if (template_world / "icon.png").is_file():
            shutil.copy2(template_world / "icon.png", target_save / "icon.png")
        for rel_dir in ("data", "dimensions"):
            s_dir = template_world / rel_dir
            d_dir = target_save / rel_dir
            if s_dir.exists():
                if d_dir.exists():
                    shutil.rmtree(d_dir)
                shutil.copytree(s_dir, d_dir)
        sb_dat = target_save / "data" / "minecraft" / "scoreboard.dat"
        if sb_dat.exists():
            sb_dat.unlink()

    sync_datapack_into_save(cfg, target_save)
    if had_existing_map and not overwrite_map:
        print(f"Synced datapack -> {target_save / 'datapacks' / cfg.slug} (in-game .mca map edits preserved)")
    else:
        print(f"Deployed full 26.3 world save + datapack -> {target_save}")

    if export_zip:
        zp = export_project_zip(cfg)
        print(f"Exported shareable world archive -> {zp}")

    return target_save


def export_project_zip(cfg: MapProjectConfig, zip_path: Path | None = None) -> Path:
    template_world = cfg.root / "world"
    out_zip = zip_path or (cfg.root / "dist" / f"{cfg.slug}-26.3-world.zip")
    out_zip.parent.mkdir(parents=True, exist_ok=True)
    prefix = cfg.slug
    with zipfile.ZipFile(out_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for f in sorted(template_world.rglob("*")):
            if f.is_file():
                zf.write(f, f"{prefix}/{f.relative_to(template_world).as_posix()}")
        for fname in ("pack.mcmeta", "README.md", "DESIGN.md"):
            src = cfg.root / fname
            if src.is_file():
                zf.write(src, f"{prefix}/datapacks/{cfg.slug}/{fname}")
        for f in sorted((cfg.root / "data").rglob("*")):
            if f.is_file():
                zf.write(f, f"{prefix}/datapacks/{cfg.slug}/{f.relative_to(cfg.root).as_posix()}")
    return out_zip
