"""Local HTTP server streaming Minecraft 26.3 `.jar` block models/textures + `.mca` voxels to `deepslate` WebGL."""
from __future__ import annotations

import base64
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import threading
from typing import Any
import webbrowser
import zipfile

from PIL import Image

from ..anvil import parse_block_spec, read_voxels_from_world
from ..preview import find_default_jar
from ..project import MapProjectConfig, run_project_map_builder

STATIC_DIR = Path(__file__).resolve().parent / "static"
_JAR_CACHE_LOCK = threading.Lock()
_JAR_CACHE: dict[tuple[Path, float], dict[str, dict[str, Any]]] = {}


def _get_jar_cache(jar_path: Path) -> dict[str, dict[str, Any]]:
    rp = jar_path.resolve()
    key = (rp, rp.stat().st_mtime)
    with _JAR_CACHE_LOCK:
        if key not in _JAR_CACHE:
            _JAR_CACHE.clear()
            _JAR_CACHE[key] = {"bs": {}, "props": {}, "defaults": {}, "models": {}, "textures": {}}
        return _JAR_CACHE[key]

NON_OPAQUE_KEYWORDS = (
    "air",
    "water",
    "lava",
    "glass",
    "leaves",
    "barrier",
    "button",
    "lectern",
    "chest",
    "coral",
    "pickle",
    "slab",
    "stairs",
    "fence",
    "wall",
    "banner",
    "torch",
    "lantern",
    "rod",
    "bars",
    "pane",
    "trapdoor",
    "door",
    "sign",
    "carpet",
    "lily_pad",
    "vine",
    "grass",
    "fern",
    "flower",
    "bush",
    "sapling",
    "bamboo",
    "candle",
    "amethyst_cluster",
)

SEMI_TRANSPARENT_KEYWORDS = (
    "water",
    "stained_glass",
    "tinted_glass",
    "ice",
    "slime_block",
    "honey_block",
)


def _norm_id(ref: str, default_prefix: str = "") -> str:
    s = ref.strip()
    if ":" in s:
        ns, path = s.split(":", 1)
    else:
        ns, path = "minecraft", s
    if default_prefix and not path.startswith(default_prefix):
        path = f"{default_prefix}{path}"
    return f"{ns}:{path}"


def _infer_block_props_and_defaults(bs_json: dict[str, Any]) -> tuple[dict[str, list[str]], dict[str, str]]:
    prop_vals: dict[str, list[str]] = {}

    def record(k: str, v: str) -> None:
        for sub_v in v.split("|"):
            sub_v = sub_v.strip()
            if not sub_v:
                continue
            lst = prop_vals.setdefault(k, [])
            if sub_v not in lst:
                lst.append(sub_v)

    variants = bs_json.get("variants")
    if isinstance(variants, dict):
        for vk in variants:
            for part in vk.split(","):
                if "=" in part:
                    k, v = part.split("=", 1)
                    record(k.strip(), v.strip())

    multipart = bs_json.get("multipart")
    if isinstance(multipart, list):
        def walk_when(w: Any) -> None:
            if isinstance(w, dict):
                for k, v in w.items():
                    if k in ("OR", "AND") and isinstance(v, list):
                        for item in v:
                            walk_when(item)
                    elif isinstance(v, (str, int, bool)):
                        record(k, str(v).lower())

        for part in multipart:
            if isinstance(part, dict) and "when" in part:
                walk_when(part["when"])

    defaults: dict[str, str] = {}
    preferred_order = ("false", "0", "y", "bottom", "north", "straight", "none", "floor", "single", "normal")
    for k, vals in prop_vals.items():
        chosen = vals[0]
        for pref in preferred_order:
            if pref in vals:
                chosen = pref
                break
        defaults[k] = chosen
    return prop_vals, defaults


def _collect_models_from_apply(apply_obj: Any, out_models: set[str]) -> None:
    if isinstance(apply_obj, list):
        for item in apply_obj:
            _collect_models_from_apply(item, out_models)
    elif isinstance(apply_obj, dict) and isinstance(apply_obj.get("model"), str):
        out_models.add(_norm_id(apply_obj["model"], "block/"))


def _compute_block_flags(full_id: str) -> dict[str, bool]:
    base = full_id.split(":", 1)[-1]
    opaque = not any(kw in base for kw in NON_OPAQUE_KEYWORDS)
    semi = any(kw in base for kw in SEMI_TRANSPARENT_KEYWORDS)
    self_cull = base in ("water", "lava", "glass", "ice") or "stained_glass" in base
    return {
        "opaque": opaque,
        "semi_transparent": semi,
        "self_culling": self_cull,
    }


def build_scene_payload(
    target_path: Path,
    jar_path: Path,
    dimension: str = "minecraft:overworld",
    bounds: tuple[int, int, int, int, int, int] | None = None,
) -> dict[str, Any]:
    t = target_path.resolve()
    cfg: MapProjectConfig | None = None
    if (t / "map_project.json").is_file():
        cfg = MapProjectConfig.load(t)
        world_dir = t / "world"
        title = cfg.title
        extra = cfg.extra_preview_voxels
        shots = [
            {"label": s[4].split("·")[-1].strip() or s[0], "cam": list(s[1]), "look_at": list(s[2]), "fov": s[3]}
            for s in (cfg.preview_shots or [])
        ]
    else:
        world_dir = t
        title = t.name
        extra = {}
        shots = []

    voxels = read_voxels_from_world(world_dir, dimension=dimension, bounds=bounds)
    if extra:
        voxels = dict(voxels)
        voxels.update(extra)

    if not voxels:
        raise ValueError(f"No non-air blocks found in {world_dir}")

    xs = [p[0] for p in voxels]
    ys = [p[1] for p in voxels]
    zs = [p[2] for p in voxels]
    xmin, ymin, zmin = min(xs), min(ys), min(zs)
    sx, sy, sz = max(xs) - xmin + 1, max(ys) - ymin + 1, max(zs) - zmin + 1

    palette: list[dict[str, Any]] = []
    pal_index: dict[str, int] = {}
    unique_block_ids: set[str] = {"minecraft:barrier"}
    flat_blocks: list[int] = []

    for (x, y, z), raw_spec in voxels.items():
        bid, props = parse_block_spec(raw_spec)
        if bid in ("minecraft:air", "minecraft:cave_air", "minecraft:void_air"):
            continue
        unique_block_ids.add(bid)
        key = f"{bid}|{','.join(f'{k}={props[k]}' for k in sorted(props))}"
        pidx = pal_index.get(key)
        if pidx is None:
            pidx = len(palette)
            pal_index[key] = pidx
            palette.append({"name": bid, "props": props})
        flat_blocks.extend((x - xmin, y - ymin, z - zmin, pidx))

    # Extract exact blockstates, models, and textures from local Minecraft `.jar`
    blockstates: dict[str, Any] = {}
    block_props: dict[str, dict[str, list[str]]] = {}
    default_props: dict[str, dict[str, str]] = {}
    block_flags: dict[str, dict[str, bool]] = {}
    models: dict[str, Any] = {}
    needed_models: set[str] = set()
    needed_textures: set[str] = {
        "minecraft:block/water_still",
        "minecraft:block/water_flow",
        "minecraft:entity/chest/normal",
        "minecraft:entity/banner_base",
        "minecraft:item/barrier",
    }

    jcache = _get_jar_cache(jar_path)
    with zipfile.ZipFile(jar_path, "r") as zf:
        for bid in sorted(unique_block_ids):
            bname = bid.split(":", 1)[-1]
            block_flags[bid] = _compute_block_flags(bid)
            if bid in jcache["bs"]:
                bs_data = jcache["bs"][bid]
                p_map = jcache["props"][bid]
                d_map = jcache["defaults"][bid]
            else:
                entry = f"assets/minecraft/blockstates/{bname}.json"
                try:
                    bs_data = json.loads(zf.read(entry).decode("utf-8"))
                except KeyError:
                    continue
                p_map, d_map = _infer_block_props_and_defaults(bs_data)
                jcache["bs"][bid] = bs_data
                jcache["props"][bid] = p_map
                jcache["defaults"][bid] = d_map
            blockstates[bid] = bs_data
            block_props[bid] = p_map
            default_props[bid] = d_map

            if isinstance(bs_data.get("variants"), dict):
                for v in bs_data["variants"].values():
                    _collect_models_from_apply(v, needed_models)
            if isinstance(bs_data.get("multipart"), list):
                for part in bs_data["multipart"]:
                    if isinstance(part, dict) and "apply" in part:
                        _collect_models_from_apply(part["apply"], needed_models)

        queue = list(needed_models)
        visited_models: set[str] = set()
        while queue:
            mid = queue.pop()
            if mid in visited_models:
                continue
            visited_models.add(mid)
            if mid in jcache["models"]:
                m_data = jcache["models"][mid]
            else:
                mpath = mid.split(":", 1)[-1]
                entry = f"assets/minecraft/models/{mpath}.json"
                try:
                    m_data = json.loads(zf.read(entry).decode("utf-8"))
                except KeyError:
                    continue
                jcache["models"][mid] = m_data
            models[mid] = m_data

            parent = m_data.get("parent")
            if isinstance(parent, str) and not parent.startswith("builtin/") and not parent.startswith("minecraft:builtin/"):
                queue.append(_norm_id(parent))

            tex_dict = m_data.get("textures")
            if isinstance(tex_dict, dict):
                for tv in tex_dict.values():
                    t_str = tv.get("sprite") if isinstance(tv, dict) else tv
                    if isinstance(t_str, str) and not t_str.startswith("#"):
                        needed_textures.add(_norm_id(t_str))

        textures_b64: dict[str, str] = {}
        for tid in sorted(needed_textures):
            if tid in jcache["textures"]:
                textures_b64[tid] = jcache["textures"][tid]
                continue
            tpath = tid.split(":", 1)[-1]
            entry = f"assets/minecraft/textures/{tpath}.png"
            try:
                raw_png = zf.read(entry)
            except KeyError:
                continue
            img = Image.open(io.BytesIO(raw_png)).convert("RGBA")
            if img.height > img.width:
                img = img.crop((0, 0, img.width, img.width))
            buf = io.BytesIO()
            img.save(buf, format="PNG")
            b64_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode("ascii")
            jcache["textures"][tid] = b64_url
            textures_b64[tid] = b64_url

    return {
        "title": title,
        "can_rebuild": cfg is not None,
        "origin": [xmin, ymin, zmin],
        "size": [sx, sy, sz],
        "shots": shots,
        "palette": palette,
        "blocks": flat_blocks,
        "blockstates": blockstates,
        "blockProps": block_props,
        "defaultProps": default_props,
        "blockFlags": block_flags,
        "models": models,
        "textures": textures_b64,
    }


def serve_interactive_viewer(
    target_path: Path,
    host: str = "127.0.0.1",
    port: int = 8765,
    dimension: str = "minecraft:overworld",
    bounds: tuple[int, int, int, int, int, int] | None = None,
    jar_path: Path | None = None,
    open_browser: bool = True,
) -> None:
    jar = jar_path or find_default_jar()
    target = target_path.resolve()
    scene_lock = threading.Lock()

    class ViewerHandler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return  # Keep terminal output clean

        def _send(self, status: int, content_type: str, body: bytes, cache: str = "no-store") -> None:
            self.send_response(status)
            self.send_header("Content-Type", content_type)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", cache)
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            path = self.path.split("?", 1)[0]
            if path in ("/", "/index.html"):
                self._send(HTTPStatus.OK, "text/html; charset=utf-8", (STATIC_DIR / "index.html").read_bytes())
                return
            if path in ("/deepslate.min.js", "/gl-matrix.min.js"):
                self._send(HTTPStatus.OK, "application/javascript; charset=utf-8", (STATIC_DIR / path.lstrip("/")).read_bytes(), cache="public, max-age=3600")
                return
            if path == "/api/scene":
                try:
                    with scene_lock:
                        payload = build_scene_payload(target, jar, dimension=dimension, bounds=bounds)
                    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    self._send(HTTPStatus.OK, "application/json; charset=utf-8", raw)
                except Exception as exc:
                    err = json.dumps({"error": str(exc)}).encode("utf-8")
                    self._send(HTTPStatus.INTERNAL_SERVER_ERROR, "application/json; charset=utf-8", err)
                return
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not Found")

        def do_POST(self) -> None:
            path = self.path.split("?", 1)[0]
            if path == "/api/rebuild":
                try:
                    if not (target / "map_project.json").is_file():
                        raise ValueError("Target is a standalone world save without map_project.json")
                    with scene_lock:
                        cfg = MapProjectConfig.load(target)
                        run_project_map_builder(cfg)
                        payload = build_scene_payload(target, jar, dimension=dimension, bounds=bounds)
                    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
                    self._send(HTTPStatus.OK, "application/json; charset=utf-8", raw)
                except Exception as exc:
                    err = json.dumps({"error": str(exc)}).encode("utf-8")
                    self._send(HTTPStatus.INTERNAL_SERVER_ERROR, "application/json; charset=utf-8", err)
                return
            self._send(HTTPStatus.NOT_FOUND, "text/plain; charset=utf-8", b"Not Found")

    server = ThreadingHTTPServer((host, port), ViewerHandler)
    actual_port = server.server_address[1]
    url = f"http://{host}:{actual_port}/"
    print(f"mcbeef interactive 3D WebGL viewer running at {url} (target: {target})", flush=True)
    if open_browser:
        webbrowser.open(url)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
