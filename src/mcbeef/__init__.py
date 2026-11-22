"""mcbeef — Meatier than beet: Minecraft 26.3+ bound World (.mca) + Datapack toolchain."""
from .anvil import (
    DATA_VERSION_26_3,
    format_block_spec,
    parse_block_spec,
    read_voxels_from_world,
    write_voxels_to_regions,
    write_world_save,
)
from .builder import VoxelBuilder, nbt_text_ref, wall_signboard_cmd
from .gametest import run_project_gametest
from .preview import auto_camera_shots, generate_world_icon, render_voxel_shots, render_world_previews
from .project import (
    MapProjectConfig,
    deploy_project,
    detect_minecraft_env,
    export_project_zip,
    render_project_previews,
    run_project_map_builder,
)
from .scaffold import scaffold_bound_project
from .structure import export_voxels_to_structure_nbt, read_voxels_from_structure_nbt, render_with_structura
from .web import serve_interactive_viewer

__version__ = "0.1.0"

__all__ = [
    "__version__",
    "DATA_VERSION_26_3",
    "VoxelBuilder",
    "MapProjectConfig",
    "parse_block_spec",
    "format_block_spec",
    "wall_signboard_cmd",
    "nbt_text_ref",
    "read_voxels_from_world",
    "write_voxels_to_regions",
    "write_world_save",
    "export_voxels_to_structure_nbt",
    "read_voxels_from_structure_nbt",
    "render_with_structura",
    "auto_camera_shots",
    "generate_world_icon",
    "render_voxel_shots",
    "render_world_previews",
    "detect_minecraft_env",
    "run_project_map_builder",
    "render_project_previews",
    "deploy_project",
    "export_project_zip",
    "run_project_gametest",
    "scaffold_bound_project",
    "serve_interactive_viewer",
]
