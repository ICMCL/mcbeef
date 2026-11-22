"""Cross-platform, zero-hardcoded-path discovery for Minecraft (.minecraft / .jar / saves) and Java 25+.

Resolution priority (highest -> lowest):
1. Explicit CLI / function arguments (`--mc-root`, `--jar`, `--dest`, `--java`, `--version-json`)
2. Environment variables (`MCBEEF_MC_ROOT` / `MINECRAFT_HOME`, `MCBEEF_JAR`, `MCBEEF_SAVES_DIR`, `MCBEEF_JAVA`, `JAVA_HOME`)
3. User-level config file (`~/.mcbeef/config.json` — outside Git repos, managed via `mcbeef config`)
4. Automatic OS & launcher discovery (Official Launcher, HMCL, PrismLauncher, Modrinth, MultiMC, portable `.minecraft`, sibling JDKs & `<jdk>/release`)
"""
from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import re
import shutil
import sys
from typing import Any


@dataclass
class MinecraftEnv:
    mc_root: Path
    version_json: Path
    client_jar: Path
    saves_dir: Path
    java_exe: str


def get_user_config_path() -> Path:
    override = os.environ.get("MCBEEF_CONFIG")
    if override:
        return Path(override).expanduser().resolve()
    if sys.platform.startswith("linux"):
        xdg = os.environ.get("XDG_CONFIG_HOME")
        if xdg:
            return Path(xdg).expanduser() / "mcbeef" / "config.json"
    return Path.home() / ".mcbeef" / "config.json"


def load_user_config() -> dict[str, str]:
    cfg_path = get_user_config_path()
    if not cfg_path.is_file():
        return {}
    try:
        raw = json.loads(cfg_path.read_text(encoding="utf-8"))
        return {str(k): str(v) for k, v in raw.items() if v} if isinstance(raw, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_user_config(updates: dict[str, str | None], reset: bool = False) -> Path:
    cfg_path = get_user_config_path()
    current = {} if reset else load_user_config()
    for k, v in updates.items():
        if v is None:
            continue
        if v == "":
            current.pop(k, None)
        else:
            current[k] = v
    cfg_path.parent.mkdir(parents=True, exist_ok=True)
    cfg_path.write_text(json.dumps(current, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return cfg_path


def _hmcl_dirs() -> list[Path]:
    dirs: list[Path] = []
    appdata = os.environ.get("APPDATA")
    if appdata:
        dirs.append(Path(appdata) / ".hmcl")
    dirs.append(Path.home() / ".hmcl")
    return [d for d in dirs if d.is_dir()]


def discover_minecraft_roots() -> list[Path]:
    """Discover candidate `.minecraft` directories across Windows, macOS, Linux, and portable launchers."""
    seen: set[Path] = set()
    roots: list[Path] = []

    def add(p: Path | str | None) -> None:
        if not p:
            return
        try:
            rp = Path(p).expanduser().resolve()
        except OSError:
            return
        if rp not in seen and rp.is_dir():
            seen.add(rp)
            roots.append(rp)

    # 1. Explicit environment variable or user config takes strict precedence when set
    ucfg = load_user_config()
    explicit_mc = os.environ.get("MCBEEF_MC_ROOT") or os.environ.get("MINECRAFT_HOME") or ucfg.get("mc_root")
    if explicit_mc:
        add(explicit_mc)
        if roots:
            return roots

    # 2. Standard OS locations
    home = Path.home()
    appdata = os.environ.get("APPDATA")
    if sys.platform == "win32" and appdata:
        add(Path(appdata) / ".minecraft")
    elif sys.platform == "darwin":
        add(home / "Library" / "Application Support" / "minecraft")
    else:
        add(home / ".minecraft")

    # 3. HMCL configured game directories
    for hmcl in _hmcl_dirs():
        ugd = hmcl / "config" / "user-game-directories.json"
        if ugd.is_file():
            try:
                data = json.loads(ugd.read_text(encoding="utf-8"))
                for entry in data.get("directories", []):
                    if isinstance(entry, dict):
                        add(entry.get("path"))
            except (OSError, json.JSONDecodeError):
                pass
        hcfg = hmcl / "config.json"
        if hcfg.is_file():
            try:
                data = json.loads(hcfg.read_text(encoding="utf-8"))
                for prof in (data.get("configurations") or {}).values():
                    if isinstance(prof, dict):
                        add(prof.get("gameDir"))
            except (OSError, json.JSONDecodeError):
                pass

    # 4. Official Launcher profiles (`launcher_profiles.json`)
    for r in list(roots):
        lp = r / "launcher_profiles.json"
        if lp.is_file():
            try:
                data = json.loads(lp.read_text(encoding="utf-8"))
                for prof in (data.get("profiles") or {}).values():
                    if isinstance(prof, dict):
                        add(prof.get("gameDir"))
            except (OSError, json.JSONDecodeError):
                pass

    # 5. PrismLauncher / MultiMC / Modrinth App instance roots
    prism_bases: list[Path] = []
    if appdata:
        prism_bases.extend([Path(appdata) / "PrismLauncher" / "instances", Path(appdata) / "ModrinthApp" / "profiles"])
    if sys.platform == "darwin":
        app_sup = home / "Library" / "Application Support"
        prism_bases.extend([app_sup / "PrismLauncher" / "instances", app_sup / "com.modrinth.theseus" / "profiles"])
    else:
        local_share = home / ".local" / "share"
        prism_bases.extend([local_share / "PrismLauncher" / "instances", local_share / "ModrinthApp" / "profiles"])
    for base in prism_bases:
        if base.is_dir():
            for child in base.iterdir():
                if (child / ".minecraft").is_dir():
                    add(child / ".minecraft")
                elif (child / "saves").is_dir():
                    add(child)

    # 6. Shallow scan for portable launchers (e.g. PCL2 / HMCL portable in ~/Desktop/<folder>/.minecraft or ~/Games)
    for folder_name in ("Games", "Desktop", "Documents", "Downloads"):
        parent = home / folder_name
        if not parent.is_dir():
            continue
        add(parent / ".minecraft")
        try:
            for sub in parent.iterdir():
                if sub.is_dir() and not sub.name.startswith("."):
                    cand = sub / ".minecraft"
                    if (cand / "versions").is_dir():
                        add(cand)
        except OSError:
            continue

    return roots


def _score_version_json(vjson: Path) -> tuple[int, int, float]:
    name = vjson.stem.lower()
    is_26_3 = int("26.3" in name)
    is_26 = int(name.startswith("26.") or " 26." in name)
    if not is_26:
        try:
            meta = json.loads(vjson.read_text(encoding="utf-8-sig"))
            ver_str = f"{meta.get('id', '')} {meta.get('inheritsFrom', '')} {meta.get('assets', '')}"
            if "26.3" in ver_str:
                is_26_3 = 1
                is_26 = 1
            elif "26." in ver_str:
                is_26 = 1
        except (OSError, json.JSONDecodeError):
            pass
    try:
        mtime = vjson.stat().st_mtime
    except OSError:
        mtime = 0.0
    return (is_26_3, is_26, mtime)


def find_default_jar(mc_root_hint: Path | None = None) -> Path:
    """Locate the best local Minecraft client `.jar` (explicit env/config -> 26.3+ profile -> newest `.jar`)."""
    ucfg = load_user_config()
    for explicit in (os.environ.get("MCBEEF_JAR"), ucfg.get("client_jar")):
        if explicit:
            p = Path(explicit).expanduser().resolve()
            if p.is_file():
                return p

    roots = [mc_root_hint.expanduser().resolve()] if mc_root_hint else discover_minecraft_roots()
    best_pair: tuple[tuple[int, int, float], Path] | None = None
    for r in roots:
        vdir = r / "versions"
        if not vdir.is_dir():
            continue
        for vjson in vdir.glob("*/*.json"):
            jar = vjson.with_suffix(".jar")
            if jar.is_file():
                sc = _score_version_json(vjson)
                if best_pair is None or sc > best_pair[0]:
                    best_pair = (sc, jar)
        if best_pair is None:
            for jar in vdir.glob("*/*.jar"):
                try:
                    sc = (int("26.3" in jar.name), int("26." in jar.name), jar.stat().st_mtime)
                except OSError:
                    sc = (0, 0, 0.0)
                if best_pair is None or sc > best_pair[0]:
                    best_pair = (sc, jar)

    if best_pair is not None:
        return best_pair[1]

    raise FileNotFoundError(
        "Could not auto-detect a local Minecraft client .jar. "
        "Pass `--jar <path>`, set `MCBEEF_JAR` / `MCBEEF_MC_ROOT`, or save once via `mcbeef config --mc-root <path>`."
    )


def _read_jdk_major(java_bin: Path) -> int:
    """Read JDK major version in <0.1 ms via `<jdk_home>/release` without spawning subprocesses."""
    try:
        jdk_home = java_bin.resolve().parents[1]
        rel = jdk_home / "release"
        if rel.is_file():
            m = re.search(r'JAVA_VERSION="(\d+)', rel.read_text(encoding="utf-8", errors="ignore"))
            if m:
                return int(m.group(1))
    except OSError:
        pass
    m2 = re.search(r"(?:jdk|zulu|temurin|graalvm|java)[-_]?(\d{2})", str(java_bin), re.IGNORECASE)
    return int(m2.group(1)) if m2 else 0


def discover_java_executable(java_hint: str | None = None, min_major: int = 25) -> str:
    """Locate a Java 25+ executable across env vars, user config, launcher caches, sibling JDKs, and OS roots."""
    ucfg = load_user_config()
    for explicit in (java_hint, os.environ.get("MCBEEF_JAVA"), ucfg.get("java_exe")):
        if explicit:
            p = Path(explicit).expanduser()
            if p.is_dir():
                bname = "java.exe" if sys.platform == "win32" else "java"
                p = p / "bin" / bname
            if p.is_file():
                return str(p.resolve())
            return explicit

    bin_name = "java.exe" if sys.platform == "win32" else "java"
    candidates: list[tuple[int, Path]] = []
    seen: set[Path] = set()

    def consider(jb: Path, known_major: int = 0) -> None:
        try:
            rp = jb.resolve()
        except OSError:
            return
        if rp in seen or not rp.is_file():
            return
        seen.add(rp)
        major = known_major or _read_jdk_major(rp)
        candidates.append((major, rp))

    # 1. JAVA_HOME and its sibling JDK installations
    java_home = os.environ.get("JAVA_HOME")
    if java_home:
        jh = Path(java_home).expanduser()
        consider(jh / "bin" / bin_name)
        if jh.parent.is_dir():
            for sib in jh.parent.iterdir():
                consider(sib / "bin" / bin_name)

    # 2. Active `java` on PATH and its sibling JDK folders (e.g. jdk-21 -> sibling jdk-25)
    which_java = shutil.which("java")
    if which_java:
        wj = Path(which_java)
        consider(wj)
        try:
            jdk_parent = wj.resolve().parents[2]
            if jdk_parent.is_dir():
                for sib in jdk_parent.iterdir():
                    consider(sib / "bin" / bin_name)
        except IndexError:
            pass

    # 3. HMCL javaCache.json
    for hmcl in _hmcl_dirs():
        jc = hmcl / "javaCache.json"
        if jc.is_file():
            try:
                data = json.loads(jc.read_text(encoding="utf-8"))
                for item in data.get("caches", []):
                    if isinstance(item, dict) and item.get("path"):
                        ver = str(item.get("java.version", ""))
                        m = re.match(r"(\d+)", ver)
                        consider(Path(item["path"]), int(m.group(1)) if m else 0)
            except (OSError, json.JSONDecodeError):
                pass

    # 4. Standard OS JDK installation directories
    home = Path.home()
    jdk_roots: list[Path] = [home / ".jdks", home / ".sdkman" / "candidates" / "java"]
    if sys.platform == "win32":
        for env_key in ("ProgramFiles", "LOCALAPPDATA"):
            base = os.environ.get(env_key)
            if base:
                bp = Path(base)
                jdk_roots.extend([
                    bp / "Java",
                    bp / "Eclipse Adoptium",
                    bp / "Zulu",
                    bp / "Microsoft",
                    bp / "BellSoft",
                    bp / "Programs" / "Eclipse Adoptium",
                ])
    elif sys.platform == "darwin":
        jvms = Path("/Library/Java/JavaVirtualMachines")
        if jvms.is_dir():
            for vm in jvms.iterdir():
                consider(vm / "Contents" / "Home" / "bin" / "java")
    else:
        jdk_roots.append(Path("/usr/lib/jvm"))

    for root in jdk_roots:
        if root.is_dir():
            try:
                for sub in root.iterdir():
                    consider(sub / "bin" / bin_name)
            except OSError:
                pass

    # Prefer highest major >= min_major, otherwise highest discovered major, otherwise "java"
    valid = [c for c in candidates if c[0] >= min_major]
    if valid:
        valid.sort(key=lambda x: x[0], reverse=True)
        return str(valid[0][1])
    if candidates:
        candidates.sort(key=lambda x: x[0], reverse=True)
        return str(candidates[0][1])
    return "java"


def detect_minecraft_env(
    mc_root_hint: Path | None = None,
    version_json_hint: Path | None = None,
    java_hint: str | None = None,
) -> MinecraftEnv:
    """Auto-detect Minecraft `.minecraft` root, `26.3+` version JSON + JAR, `saves/`, and Java 25+."""
    ucfg = load_user_config()

    vjson_override = version_json_hint or (
        Path(os.environ["MCBEEF_VERSION_JSON"]) if os.environ.get("MCBEEF_VERSION_JSON") else None
    ) or (Path(ucfg["version_json"]) if ucfg.get("version_json") else None)

    version_json: Path | None = None
    mc_root: Path | None = mc_root_hint.expanduser().resolve() if mc_root_hint else None

    if vjson_override:
        vj = vjson_override.expanduser().resolve()
        if vj.is_file() and vj.with_suffix(".jar").is_file():
            version_json = vj
            if mc_root is None and vj.parents[1].name == "versions":
                mc_root = vj.parents[2]

    if version_json is None:
        roots = [mc_root] if mc_root else discover_minecraft_roots()
        best: tuple[tuple[int, int, float], Path, Path] | None = None
        for r in roots:
            vdir = r / "versions"
            if not vdir.is_dir():
                continue
            for cand in vdir.glob("*/*.json"):
                if cand.with_suffix(".jar").is_file():
                    sc = _score_version_json(cand)
                    if best is None or sc > best[0]:
                        best = (sc, r, cand)
        if best is not None:
            _, mc_root, version_json = best

    if version_json is None or mc_root is None:
        raise FileNotFoundError(
            "Could not auto-detect a valid Minecraft version JSON + JAR. "
            "Set `MCBEEF_MC_ROOT` or configure once via `mcbeef config --mc-root <path-to-.minecraft>`."
        )

    jar_override = os.environ.get("MCBEEF_JAR") or ucfg.get("client_jar")
    client_jar = Path(jar_override).expanduser().resolve() if jar_override else version_json.with_suffix(".jar")

    saves_override = os.environ.get("MCBEEF_SAVES_DIR") or ucfg.get("saves_dir")
    if saves_override:
        saves_dir = Path(saves_override).expanduser().resolve()
    else:
        isolated_saves = version_json.parent / "saves"
        saves_dir = isolated_saves if isolated_saves.is_dir() else (mc_root / "saves")

    java_exe = discover_java_executable(java_hint=java_hint)
    return MinecraftEnv(
        mc_root=mc_root,
        version_json=version_json,
        client_jar=client_jar,
        saves_dir=saves_dir,
        java_exe=java_exe,
    )
