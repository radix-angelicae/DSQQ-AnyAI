"""构建脚本的预热失败分级与 stage 复用决策（纯函数，Linux 也能跑）。"""
import importlib.util
import json
import shutil
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location("dsqq_build", ROOT / "build" / "build.py")
build = importlib.util.module_from_spec(spec)
spec.loader.exec_module(build)


def result(*failed, fatal=None):
    """构造 --result-json：failed 里的名字 ok=False，其余给几个成功项打底。"""
    items = [{"name": n, "ok": False} for n in failed]
    items += [{"name": "人格", "ok": True}, {"name": "全局设置", "ok": True}]
    return {"fatal": fatal, "results": items}


class ImportVerdictTest(unittest.TestCase):
    def test_user_case_two_optional_plugins_and_voice_are_tolerated(self):
        res = result("插件 astrbot_plugin_qzone", "插件 astrbot_plugin_qqprofile", "语音")
        v = build.evaluate_import_result(res)
        self.assertIsNone(v["fatal"])
        self.assertEqual(v["hard"], [])          # 不再中断构建
        self.assertEqual(set(v["soft"]), set(res["results"][i]["name"] for i in range(3)))

    def test_core_plugin_failure_still_hard(self):
        v = build.evaluate_import_result(result("插件 meme_manager"))
        self.assertEqual(v["hard"], ["插件 meme_manager"])
        self.assertEqual(v["soft"], [])

    def test_meme_pack_is_soft_but_global_settings_is_hard(self):
        # 表情包是可选素材：跳过完整性检验，GitHub 抽风不中断构建。
        v = build.evaluate_import_result(result("表情包 blue-fat-fish-meme-pack", "全局设置"))
        self.assertEqual(v["soft"], ["表情包 blue-fat-fish-meme-pack"])
        self.assertEqual(v["hard"], ["全局设置"])
        v2 = build.evaluate_import_result(result("表情包默认用的几套", "表情包"), strict=True)
        self.assertEqual(len(v2["soft"]), 2)
        self.assertEqual(v2["hard"], [])

    def test_fatal_from_importer_stops_build(self):
        v = build.evaluate_import_result(result(fatal="RuntimeError: 后台没起来"))
        self.assertEqual(v["fatal"], "RuntimeError: 后台没起来")

    def test_disable_incompatible_plugin_failure_tolerated(self):
        v = build.evaluate_import_result(result("关闭不兼容插件 astrbot_plugin_qzone"))
        self.assertEqual(v["hard"], [])
        self.assertEqual(v["soft"], ["关闭不兼容插件 astrbot_plugin_qzone"])

    def test_strict_makes_optional_plugins_hard_but_never_voice(self):
        res = result("插件 astrbot_plugin_qzone", "语音")
        v = build.evaluate_import_result(res, strict=True)
        self.assertEqual(v["hard"], ["插件 astrbot_plugin_qzone"])
        self.assertEqual(v["soft"], ["语音"])

    def test_all_ok(self):
        v = build.evaluate_import_result(result())
        self.assertEqual(v, {"fatal": None, "hard": [], "soft": []})

    def test_json_roundtrip(self):
        raw = json.dumps(result("插件 astrbot_plugin_qzone", "语音"), ensure_ascii=False)
        self.assertEqual(build.evaluate_import_result(json.loads(raw))["hard"], [])


class StageReuseTest(unittest.TestCase):
    def make_stage(self, root: Path) -> Path:
        stage = root / ".tmp" / "build" / "stage"
        for rel in ("runtime/python/python.exe", "astrbot/main.py",
                    "pack/tools/import_dafeiyu.py",
                    *(f"app/{name}" for name in build.APP_REQUIRED_MODULES)):
            p = stage / rel
            p.parent.mkdir(parents=True, exist_ok=True)
            p.write_text("x", encoding="utf-8")
        (stage / "napcat").mkdir(parents=True, exist_ok=True)
        for name in build.ASSEMBLE_PIP_PROBES:
            p = stage / "runtime" / "python" / "Lib" / "site-packages" / name
            p.mkdir(parents=True, exist_ok=True)
        return stage

    def test_complete_stage_is_reused(self):
        with tempfile.TemporaryDirectory() as d:
            stage = self.make_stage(Path(d))
            self.assertTrue(build.stage_is_complete(stage))
            self.assertFalse(build.should_assemble_stage(stage))

    def test_fresh_flag_forces_assemble(self):
        with tempfile.TemporaryDirectory() as d:
            stage = self.make_stage(Path(d))
            self.assertTrue(build.should_assemble_stage(stage, fresh=True))

    def test_incomplete_stage_is_rebuilt(self):
        with tempfile.TemporaryDirectory() as d:
            stage = self.make_stage(Path(d))
            (stage / "app" / "server.py").unlink()
            self.assertFalse(build.stage_is_complete(stage))
            self.assertTrue(build.should_assemble_stage(stage))

    def test_empty_dir_is_rebuilt(self):
        with tempfile.TemporaryDirectory() as d:
            self.assertTrue(build.should_assemble_stage(Path(d) / "nope"))

    def test_pip_interrupted_stage_is_rebuilt(self):
        """pip 挂掉时文件都解压好了，但依赖没装完，不能被当成完整 stage 复用。"""
        with tempfile.TemporaryDirectory() as d:
            stage = self.make_stage(Path(d))
            site = stage / "runtime" / "python" / "Lib" / "site-packages"
            shutil.rmtree(site / "fastapi")
            self.assertFalse(build.stage_is_complete(stage))
            self.assertTrue(build.should_assemble_stage(stage))


class MainFlowTest(unittest.TestCase):
    def test_optional_warnings_still_produce_exe_and_report(self):
        """复现用户现场：两个可选插件失败，仍能打出 exe 并留下警告清单。"""
        import sys
        from unittest import mock

        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            work = root / ".tmp" / "build"
            stage = work / "stage"
            for rel in ("runtime/python/python.exe", "astrbot/main.py",
                        "pack/tools/import_dafeiyu.py",
                        *(f"app/{name}" for name in build.APP_REQUIRED_MODULES)):
                p = stage / rel
                p.parent.mkdir(parents=True, exist_ok=True)
                p.write_text("x", encoding="utf-8")
            (stage / "napcat").mkdir(parents=True, exist_ok=True)
            for name in build.ASSEMBLE_PIP_PROBES:
                (stage / "runtime" / "python" / "Lib" / "site-packages" / name).mkdir(
                    parents=True, exist_ok=True)
            out = root / "dist"
            exe = out / build.app_version.EXE_NAME

            def fake_package(stage_, dl_, out_, name):
                out_.mkdir(parents=True, exist_ok=True)
                (out_ / name).write_bytes(b"MZ")
                return out_ / name

            def fake_prewarm(stage_, strict=False):
                (work / "warnings.json").write_text(
                    json.dumps(["插件 astrbot_plugin_qzone", "插件 astrbot_plugin_qqprofile", "语音"],
                               ensure_ascii=False), encoding="utf-8")
                return ["sk-build"]

            with mock.patch.multiple(
                    build, ROOT=root, WORK=work,
                    download=lambda *a, **k: None,
                    assemble=lambda *a, **k: self.fail("完整 stage 不该重新组装"),
                    clean=lambda *a, **k: None,
                    prewarm=fake_prewarm, package=fake_package,
                    sha256=lambda p: "abc123", apply_proxy=lambda p: p or "直连"), \
                 mock.patch.object(sys, "argv", ["build.py", "--out", str(out)]):
                build.main()

            self.assertTrue(exe.is_file())
            self.assertEqual((root / ".dsqq_build_ok").read_text(encoding="ascii"), "abc123")
            report = out / "BUILD-WARNINGS.txt"
            self.assertTrue(report.is_file())
            text = report.read_text(encoding="utf-8")
            self.assertIn("astrbot_plugin_qzone", text)
            self.assertIn("astrbot_plugin_qqprofile", text)


if __name__ == "__main__":
    unittest.main()
