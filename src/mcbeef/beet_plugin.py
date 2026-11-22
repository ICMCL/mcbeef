"""Native `beet` (mcbeet) pipeline plugin for `mcbeef`.

Allows existing `beet` projects to add `"mcbeef.beet_plugin"` to `beet.json`'s `pipeline`
so `beet build` / `beet watch` automatically compiles `.mca` world chunks, syncs dynamic
`.mcfunction` slices into `ctx.data`, and renders 3D previews.
"""
from __future__ import annotations

from pathlib import Path
from typing import Any

from .project import MapProjectConfig, render_project_previews, run_project_map_builder


def beet_default(ctx: Any) -> None:
    """Entry point invoked by `beet` when `"mcbeef"` or `"mcbeef.beet_plugin"` is in `pipeline`."""
    try:
        from beet import Function  # type: ignore[import-not-found]
    except ImportError as exc:
        raise RuntimeError("`beet` is required to run `mcbeef.beet_plugin`: pip install \"mcbeef[beet]\"") from exc

    project_dir = Path(ctx.directory).resolve()
    opts: dict[str, Any] = dict(ctx.meta.get("mcbeef", {}))
    cfg = MapProjectConfig.load(project_dir)

    world_dir = run_project_map_builder(cfg)
    if opts.get("render_previews", False):
        render_project_previews(cfg, world_dir)

    # Mirror any generated functions under `<project>/data/<ns>/function/` into `ctx.data`
    fn_root = project_dir / "data" / cfg.namespace / "function"
    if fn_root.is_dir():
        for mf in sorted(fn_root.rglob("*.mcfunction")):
            rel = mf.relative_to(fn_root).with_suffix("").as_posix()
            ctx.data[f"{cfg.namespace}:{rel}"] = Function(mf.read_text(encoding="utf-8").splitlines())
