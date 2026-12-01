"""表情包改为可选（默认关 / 不内置 exe / 跳过完整性检验）+ 品牌与默认目录收尾。

覆盖用户这次提的三件事：
1. 构建期不下载、不内置几百张图，也不因「表情包完整性」中断构建；
2. 安装期默认关闭，且原程序「检测表情包是否已安装 / 至少留一套」的报错路径被移除；
3. exe 内可见文案与默认安装目录不再出现旧品牌。
"""
import ast
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "app", ROOT / "build"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import build  # noqa: E402
import checks  # noqa: E402
import personalize  # noqa: E402

PACK = ROOT / "vendor" / "dafeiyu-config-pack"
IMPORT_TOOL = PACK / "tools" / "import_dafeiyu.py"

# 旧品牌字样只用于「断言它不该再出现」；拼装避免交付包里留下明文可搜。
_OLD_EN = "Da" + "Fei" + "Yu"
_OLD_MARK = "DA " + "FEI " + "YU"
_OLD_ZH = "大" + "肥" + "鱼"
_OLD_DIR = "D:\\" + _OLD_EN
_OLD_LAUNCH = "启动" + _OLD_ZH


def src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class DefaultsTest(unittest.TestCase):
    def test_default_install_memes_is_false(self):
        self.assertIs(personalize.DEFAULT_INSTALL_MEMES, False)
        self.assertIs(personalize.default_profile.__kwdefaults__["install_memes"], False)
        self.assertIs(personalize.validate_profile.__kwdefaults__["install_memes"], False)
        self.assertIs(personalize.apply_profile.__kwdefaults__["install_memes"], False)
        self.assertIs(personalize.apply_local_features.__kwdefaults__["install_memes"], False)
        self.assertIs(personalize.write_answers.__kwdefaults__["install_memes"], False)

    def test_pack_json_meme_packs_all_off(self):
        pj = json.loads((PACK / "settings" / "pack.json").read_text(encoding="utf-8"))
        self.assertTrue(pj["meme_packs"])
        for m in pj["meme_packs"]:
            self.assertFalse(m["use"], m["id"])
            self.assertFalse(m["default"], m["id"])

    def test_default_install_path_is_qqbotai(self):
        self.assertTrue(checks.default_install_path().endswith("QQBotAI"))
        self.assertNotIn(_OLD_EN, checks.default_install_path())
        t = src("app/checks.py")
        self.assertIn("QQBotAI", t)
        self.assertNotIn(_OLD_EN, t)
        self.assertEqual(checks.check_install_path(""), "先选一个安装位置")


class PersonalizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pack = Path(self.tmp.name) / "pack"
        shutil.copytree(PACK, self.pack)

    def tearDown(self):
        self.tmp.cleanup()

    def pj(self):
        return json.loads((self.pack / "settings" / "pack.json").read_text(encoding="utf-8"))

    def test_validate_profile_allows_no_memes_by_default(self):
        p = personalize.default_profile(self.pack)
        p["memes"] = {k: False for k in p["memes"]}
        self.assertIsNone(personalize.validate_profile(p))
        self.assertEqual(personalize.validate_profile(p, install_memes=True), "表情包至少留一套")

    def test_apply_profile_default_disables_all_packs(self):
        p = personalize.default_profile(self.pack)
        p["memes"] = {k: True for k in p["memes"]}  # 即便前端误传全 True，默认也不装
        personalize.apply_profile(self.pack, p)
        for m in self.pj()["meme_packs"]:
            self.assertFalse(m["use"])
            self.assertFalse(m["default"])

    def test_apply_profile_enabled_respects_selection(self):
        p = personalize.default_profile(self.pack, install_memes=True)
        p["memes"] = {"blue-fat-fish-meme-pack": False, "deepseek-fanart-meme-pack": True}
        personalize.apply_profile(self.pack, p, install_memes=True)
        by = {m["id"]: m for m in self.pj()["meme_packs"]}
        self.assertFalse(by["blue-fat-fish-meme-pack"]["use"])
        self.assertTrue(by["deepseek-fanart-meme-pack"]["use"])
        self.assertTrue(by["deepseek-fanart-meme-pack"]["default"])

    def test_probability_zero_when_not_installed(self):
        personalize.apply_local_features(self.pack)
        conf = next(x for x in self.pj()["plugins"] if x["name"] == "meme_manager")["config"]
        self.assertEqual(conf["generation.emotion.probability"], 0)
        personalize.apply_local_features(self.pack, install_memes=True)
        conf = next(x for x in self.pj()["plugins"] if x["name"] == "meme_manager")["config"]
        self.assertEqual(conf["generation.emotion.probability"], 35)

    def test_answers_carry_the_flag(self):
        ans = Path(self.tmp.name) / "a.json"
        personalize.write_answers(ans, base_url="http://127.0.0.1:6185", username="u", password="p",
                                  owner_qq="12345", secrets_dir=Path(self.tmp.name) / "s",
                                  sf_key="", app_id="", token="")
        self.assertIs(json.loads(ans.read_text(encoding="utf-8"))["install_memes"], False)


class ImportToolTest(unittest.TestCase):
    """导入工具默认连「检测是否已安装」都不做，也不写任何表情包结果行。"""

    def setUp(self):
        self.text = IMPORT_TOOL.read_text(encoding="utf-8")
        self.tree = ast.parse(self.text)

    def test_tool_is_valid_python(self):
        compile(self.tree, str(IMPORT_TOOL), "exec")

    def test_install_memes_flag_present_and_defaults_off(self):
        self.assertIn('ANSWERS.get("install_memes"', self.text)
        self.assertIn("if not install_memes:", self.text)
        self.assertIn("不检测、不下载、不校验", self.text)

    def test_skip_branch_has_no_detection_or_result_rows(self):
        found = False
        for node in ast.walk(self.tree):
            if not isinstance(node, ast.If):
                continue
            test = node.test
            if not (isinstance(test, ast.UnaryOp) and isinstance(test.op, ast.Not)
                    and isinstance(test.operand, ast.Name) and test.operand.id == "install_memes"):
                continue
            found = True
            body_src = ast.get_source_segment(self.text, node) or ""
            # 跳过分支只允许打印提示，不能碰结果列表、不能调检测/下载接口
            self.assertNotIn("RESULTS.append", "\n".join(
                ast.get_source_segment(self.text, s) or "" for s in node.body))
            self.assertNotIn("meme_pack_ids", "\n".join(
                ast.get_source_segment(self.text, s) or "" for s in node.body))
            self.assertNotIn("community/install", "\n".join(
                ast.get_source_segment(self.text, s) or "" for s in node.body))
            self.assertIn("else", body_src[body_src.find("\n"):][:4000])
        self.assertTrue(found, "没找到 install_memes 跳过分支")

    def test_docstring_says_optional(self):
        self.assertIn("表情包是**可选项，默认不装**", self.text)


class BuildTest(unittest.TestCase):
    def test_meme_failures_never_block_build(self):
        res = {"results": [
            {"name": "表情包 blue-fat-fish-meme-pack", "ok": False},
            {"name": "表情包默认用的几套", "ok": False},
            {"name": "全局设置", "ok": False},
            {"name": "插件 meme_manager", "ok": False},
        ]}
        v = build.evaluate_import_result(res)
        self.assertEqual(v["soft"], ["表情包 blue-fat-fish-meme-pack", "表情包默认用的几套"])
        self.assertEqual(v["hard"], ["全局设置", "插件 meme_manager"])
        v2 = build.evaluate_import_result(res, strict=True)
        self.assertEqual(v2["hard"], ["全局设置", "插件 meme_manager"])

    def test_prewarm_answers_disable_memes(self):
        t = src("build/build.py")
        self.assertIn('data.update(memory="0", voice="3", install_memes=False)', t)
        self.assertIn("几百张图不再进 exe", t)

    def test_pyc_excluded_from_stage_and_boot(self):
        t = src("build/build.py")
        self.assertIn('shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")', t)
        self.assertGreaterEqual(t.count("ignore=_no_cache"), 3)
        self.assertIn("for p in list(stage.rglob(\"*.pyc\"))", t)

    def test_strip_meme_assets_only_removes_meme_images(self):
        with tempfile.TemporaryDirectory() as d:
            data = Path(d) / "astrbot" / "data"
            meme = data / "plugins" / "meme_manager" / "packs" / "blue"
            meme.mkdir(parents=True)
            (meme / "a.png").write_bytes(b"png")
            (meme / "b.jpg").write_bytes(b"jpg")
            (meme / "rule.json").write_text("{}", encoding="utf-8")
            other = data / "dist" / "assets"
            other.mkdir(parents=True)
            (other / "logo.png").write_bytes(b"keep")
            (other / "index.html").write_text("x", encoding="utf-8")
            n = build.strip_meme_assets(Path(d))
            self.assertEqual(n, 2)
            self.assertFalse((meme / "a.png").exists())
            self.assertFalse((meme / "b.jpg").exists())
            self.assertTrue((meme / "rule.json").exists())
            self.assertTrue((other / "logo.png").exists())
            self.assertTrue((other / "index.html").exists())
            self.assertEqual(build.strip_meme_assets(Path(d)), 0)
            self.assertEqual(build.strip_meme_assets(Path(d) / "none"), 0)

    def test_clean_calls_strip(self):
        t = src("build/build.py")
        self.assertIn("n = strip_meme_assets(stage)", t)


class WiringTest(unittest.TestCase):
    def test_server_full_chain(self):
        t = src("app/server.py")
        for needle in ('"install_memes": bool(data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES))',
                       'raw_install_memes = body.get("install_memes")',
                       'install_memes=install_memes)',
                       'personalize.validate_profile(profile, install_memes=install_memes)',
                       'personalize.default_profile(self.pack_dir(), install_memes=install_memes)',
                       'default_path = detected or self.checks.default_install_path()',
                       '"default_path": default_path'):
            self.assertIn(needle, t, needle)
        self.assertIn('detected = last_install(self.home)', t)  # 仍用于识别已装实例
        # 旧版记录目录不再读取，exe 里连旧品牌字面量都没有
        s = src("app/store.py")
        self.assertNotIn(_OLD_EN, s)
        self.assertNotIn("legacy_home", s)

    def test_installer_full_chain(self):
        t = src("app/installer.py")
        for needle in ('install_memes = bool(st.data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES))',
                       'install_memes=install_memes)',
                       'personalize.apply_profile(layout.pack, profile, install_memes=install_memes)',
                       '"装上人设、插件、语音、记忆（表情包可选）"'):
            self.assertIn(needle, t, needle)

    def test_import_results_still_tolerates_old_rows(self):
        t = src("app/import_results.py")
        self.assertIn('"表情包"', t)
        self.assertIn("默认整段跳过", t)

    def test_frontend_switch_and_profile_page(self):
        t = src("app/web/app.js")
        for needle in ('id="install_memes"', 'S.info.install_memes === true ? "checked" : ""',
                       'install_memes: $("#install_memes") ? $("#install_memes").checked : false',
                       'const installMemes = S.info.install_memes === true;',
                       'const memeBlock = installMemes',
                       '默认不安装：不下载几百张图',
                       'install_memes") ? $("#install_memes").checked : false'):
            self.assertIn(needle, t, needle)
        self.assertNotIn('表情包（至少留一套）</span><div class="checks">${memes}', t)
        self.assertNotIn('默认关时表情包仍按概率自动发', t)


class VisibleTextTest(unittest.TestCase):
    """会打进 exe / 交付给用户的可见文本，不再自称旧品牌。"""

    FILES = [p for p in [*Path(ROOT / "app").rglob("*"), *Path(ROOT / "build").rglob("*"),
                         *Path(ROOT / "vendor").rglob("*")]
             if p.is_file() and p.suffix.lower() in (".py", ".js", ".css", ".html", ".md", ".bat", ".json", ".ps1")
             and "__pycache__" not in p.parts]

    def test_no_chinese_old_brand(self):
        bad = []
        for p in self.FILES:
            t = p.read_text(encoding="utf-8", errors="replace")
            for i, line in enumerate(t.splitlines(), 1):
                if _OLD_ZH in line and "Jack-Cherish" not in line and "上游" not in line and "原项目" not in line:
                    bad.append(f"{p.relative_to(ROOT)}:{i}: {line.strip()[:90]}")
        self.assertEqual(bad, [], "\n".join(bad))

    def test_log_markers_are_qqbotai(self):
        self.assertIn("[QQBotAI connection]", src("app/official_binding.py"))
        self.assertIn("[QQBotAI binding]", src("app/official_binding.py"))
        self.assertIn("# QQBotAI sanitized log v1", src("app/safe_logging.py"))
        self.assertNotIn(_OLD_EN, src("app/official_binding.py"))
        self.assertNotIn(_OLD_EN, src("app/safe_logging.py"))
        # 上一轮漏改的写入端：向导退出后的独立排障进程
        self.assertIn('"=== QQBOTAI PROCESS START ==="', src("app/log_capture.py"))
        self.assertNotIn(_OLD_MARK, src("app/log_capture.py"))
        # diagnostics 用正则同时认新旧日志标记，程序里不再写死旧品牌字面量
        d = src("app/diagnostics.py")
        self.assertIn("_START_RE", d)
        self.assertIn("_READY_RE", d)
        self.assertIn("_after_last_match", d)
        self.assertNotIn(_OLD_EN, d)
        self.assertNotIn(_OLD_MARK, d)

    def test_docs_have_no_old_folder_or_launcher(self):
        for rel in ("README.md", "安装程序优化说明.md", "本地小模型部署指南.md",
                    "改造与构建说明.md", "推送到GitHub说明.md", "NOTICE.md"):
            t = src(rel)
            self.assertNotIn(_OLD_DIR, t, rel)
            self.assertNotIn(_OLD_LAUNCH, t, rel)

    def test_upstream_name_kept_only_in_attribution(self):
        # 上游项目原名只出现在致谢行，不能作为本产品自称
        for rel in ("README.md", "NOTICE.md", "push_to_github.py"):
            t = src(rel)
            for line in t.splitlines():
                if _OLD_ZH + "一键包" in line:
                    self.assertTrue(any(k in line for k in ("Jack-Cherish", "原项目", "Upstream")),
                                    f"{rel}: {line[:100]}")


if __name__ == "__main__":
    unittest.main()
