"""Generic headless Minecraft 26.3 GameTest runner for bound World + Datapack projects."""
from __future__ import annotations

import json
import os
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

from .project import MapProjectConfig, detect_minecraft_env

DEFAULT_JAVA_HARNESS = """import com.mojang.authlib.GameProfile;
import io.netty.channel.embedded.EmbeddedChannel;
import java.nio.file.Files;
import java.nio.file.Path;
import java.nio.file.StandardCopyOption;
import net.minecraft.SharedConstants;
import net.minecraft.core.registries.Registries;
import net.minecraft.gametest.framework.GameTestHelper;
import net.minecraft.gametest.framework.GameTestMainUtil;
import net.minecraft.gametest.framework.TestFunctionLoader;
import net.minecraft.network.Connection;
import net.minecraft.network.protocol.PacketFlow;
import net.minecraft.network.protocol.game.ServerboundPlayerLoadedPacket;
import net.minecraft.resources.Identifier;
import net.minecraft.resources.ResourceKey;
import net.minecraft.server.level.ServerPlayer;
import net.minecraft.server.network.CommonListenerCookie;
import net.minecraft.world.level.GameType;
import net.minecraft.world.scores.ScoreHolder;

public class BoundWorldGameTest {
    static void copyTree(Path src, Path dst) {
        try (var stream = Files.walk(src)) {
            for (var p : stream.toList()) {
                var target = dst.resolve(src.relativize(p));
                if (Files.isDirectory(p)) {
                    Files.createDirectories(target);
                } else {
                    Files.createDirectories(target.getParent());
                    Files.copy(p, target, StandardCopyOption.REPLACE_EXISTING);
                }
            }
        } catch (Exception e) {
            throw new RuntimeException(e);
        }
    }

    static void command(ServerPlayer p, String line) {
        var server = p.level().getServer();
        server.getCommands().performPrefixedCommand(
            server.createCommandSourceStack().withEntity(p).withPosition(p.position()).withSuppressedOutput(), line);
    }

    static int varScore(ServerPlayer p, String objName, String holder) {
        var board = p.level().getScoreboard();
        var obj = board.getObjective(objName);
        if (obj == null) return -999999;
        var info = board.getPlayerScoreInfo(ScoreHolder.forNameOnly(holder), obj);
        return info == null ? 0 : info.value();
    }

    static void run(GameTestHelper h) {
        var ns = System.getProperty("mc.ns", "mg");
        var testNs = ns + "_test";
        var varObj = ns + "_var";
        var p = (ServerPlayer) h.makeMockServerPlayer(GameType.ADVENTURE);
        var connection = new Connection(PacketFlow.SERVERBOUND);
        new EmbeddedChannel(connection);
        h.getLevel().getServer().getPlayerList().placeNewPlayer(
            connection, p, CommonListenerCookie.createInitial(p.getGameProfile(), false));
        p.connection.handleAcceptPlayerLoad(new ServerboundPlayerLoadedPacket());
        p.setGameMode(GameType.ADVENTURE);

        h.runAfterDelay(5, () -> {
            command(p, "execute in minecraft:overworld run function " + testNs + ":rules");
            int errs = varScore(p, varObj, "#errors");
            if (errs != 0) {
                command(p, "say MC_RULES_FAILED");
                throw h.assertionException(testNs + ":rules assertions failed: errors=" + errs);
            }
            command(p, "say MC_RULES_OK");
            h.succeed();
        });
    }

    public static void main(String[] args) throws Exception {
        SharedConstants.tryDetectVersion();
        var ns = System.getProperty("mc.ns", "mg");
        var testId = ns + "_test:player";
        TestFunctionLoader.registerLoader(register -> register.accept(
            ResourceKey.create(Registries.TEST_FUNCTION, Identifier.parse(testId)), BoundWorldGameTest::run));
        var templateProp = System.getProperty("mc.templateWorld");
        GameTestMainUtil.runGameTestServer(args, universe -> {
            if (templateProp != null && !templateProp.isEmpty()) {
                copyTree(Path.of(templateProp), Path.of(universe, "gametestworld"));
            }
        });
    }
}
"""


def run_project_gametest(
    cfg: MapProjectConfig,
    version_json: Path | None = None,
    java_exe: str | None = None,
    publish_datapack_zip: Path | None = None,
    timeout_sec: int = 160,
) -> None:
    """Run headless vanilla Minecraft 26.3 GameTest directly against `cfg.root / 'world'`."""
    env = detect_minecraft_env(version_json_hint=version_json, java_hint=java_exe)
    meta = (version_json or env.version_json).resolve()
    java = java_exe or env.java_exe

    libdir = meta.parents[2] / "libraries"
    jars = [meta.with_suffix(".jar")]
    for lib in json.loads(meta.read_text(encoding="utf-8-sig"))["libraries"]:
        artifact = lib.get("downloads", {}).get("artifact", {}).get("path")
        if artifact and (libdir / artifact).is_file():
            jars.append(libdir / artifact)

    template_world = (cfg.root / "world").resolve()
    if not (template_world / "level.dat").is_file():
        raise FileNotFoundError(f"Missing pre-built world at {template_world}; run `build` first.")

    ns = cfg.namespace
    test_ns = f"{ns}_test"
    var_obj = f"{ns}_var"

    custom_java_files = sorted((cfg.root / "tests").glob("*Test.java"))
    custom_java = custom_java_files[0] if custom_java_files else None

    with tempfile.TemporaryDirectory(prefix=f"{cfg.slug}-gametest-") as tmp:
        work = Path(tmp)
        packs = work / "packs"
        fixture = packs / "fixture"
        f_ns = fixture / "data" / test_ns
        for folder in ("test_instance", "test_environment", "function"):
            (f_ns / folder).mkdir(parents=True)

        pack_zip = packs / f"{cfg.slug}.zip"
        with zipfile.ZipFile(pack_zip, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
            for f in [
                cfg.root / "pack.mcmeta",
                cfg.root / "README.md",
                cfg.root / "DESIGN.md",
                *sorted((cfg.root / "data").rglob("*")),
            ]:
                if f.is_file():
                    zf.write(f, f.relative_to(cfg.root).as_posix())
        with zipfile.ZipFile(pack_zip) as zf:
            if zf.testzip() is not None:
                raise ValueError(f"Invalid datapack ZIP generated for {cfg.slug}")

        shutil.copyfile(cfg.root / "pack.mcmeta", fixture / "pack.mcmeta")
        # Optional per-project overrides: tests/gametest.json = {"max_ticks": 800, "setup_ticks": 30, "timeout_sec": 300}
        overrides: dict = {}
        gt_cfg = cfg.root / "tests" / "gametest.json"
        if gt_cfg.is_file():
            overrides = json.loads(gt_cfg.read_text(encoding="utf-8"))
        (f_ns / "test_instance" / "rules.json").write_text(
            json.dumps(
                {
                    "type": "minecraft:function",
                    "environment": f"{test_ns}:rules",
                    "function": f"{test_ns}:player",
                    "structure": "minecraft:empty",
                    "max_ticks": int(overrides.get("max_ticks", 60)),
                    "setup_ticks": int(overrides.get("setup_ticks", 30)),
                }
            ),
            encoding="utf-8",
        )
        (f_ns / "test_environment" / "rules.json").write_text(
            json.dumps({"type": "minecraft:function", "setup": f"{test_ns}:setup"}),
            encoding="utf-8",
        )
        (f_ns / "function" / "setup.mcfunction").write_text(
            f"# Zero-install auto-boot from {cfg.slug}/world .mca chunks\n"
            "execute in minecraft:overworld run forceload add -48 -32 47 31\n",
            encoding="utf-8",
        )

        rules_file = cfg.root / "tests" / "match_rules.mcfunction"
        if not rules_file.is_file():
            raise FileNotFoundError(f"Missing GameTest rules file: {rules_file}")
        raw_rules = rules_file.read_text(encoding="utf-8").splitlines()
        fail_suffix = f"run scoreboard players add #errors {var_obj} 1"
        tag_upper = ns.upper()
        instrumented = [
            (line.replace(fail_suffix, f"run say {tag_upper}_ASSERT_LINE_{idx}") + "\n" if line.endswith(fail_suffix) else "")
            + line
            for idx, line in enumerate(raw_rules, 1)
        ]
        (f_ns / "function" / "rules.mcfunction").write_text("\n".join(instrumented) + "\n", encoding="utf-8")

        cp = os.pathsep.join(map(str, jars)).replace("\\", "\\\\")
        (work / "classpath.args").write_text(f'-classpath\n"{cp}"', encoding="utf-8")

        if custom_java is not None:
            java_src = custom_java
        else:
            java_src = work / "BoundWorldGameTest.java"
            java_src.write_text(DEFAULT_JAVA_HARNESS, encoding="utf-8")

        cmd = [
            java,
            "-Xmx1G",
            f"-Dmc.ns={ns}",
            f"-Dmc.templateWorld={template_world}",
            f"-D{ns}.templateWorld={template_world}",
            "@classpath.args",
            str(java_src),
            "--packs",
            str(packs),
            "--tests",
            f"{test_ns}:rules",
            "--universe",
            str(work / "world"),
        ]
        run = subprocess.run(cmd, cwd=work, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                             timeout=int(overrides.get("timeout_sec", timeout_sec)))
        log = run.stdout.decode("utf-8", errors="replace")

        has_ok = (f"{tag_upper}_RULES_OK" in log and f"{tag_upper}_PLAYER_OK" in log) if custom_java else ("MC_RULES_OK" in log)
        has_fail = (
            run.returncode != 0
            or not has_ok
            or f"{tag_upper}_RULES_FAILED" in log
            or "MC_RULES_FAILED" in log
            or "Failed to load function" in log
            or "Couldn't parse" in log
        )
        if has_fail:
            raise SystemExit(log[-12000:].encode("ascii", "backslashreplace").decode())

        if publish_datapack_zip is not None:
            publish_datapack_zip.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(pack_zip, publish_datapack_zip)

        print(f"Vanilla 26.3 GameTest PASSED for {cfg.slug} ({cfg.title}) directly on pre-built .mca world.")
