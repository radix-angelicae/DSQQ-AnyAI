"""版本号回归：升级到 1.4.1，且以后只改 app/version.py 一处，别再到处写死。"""
import re
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import version  # noqa: E402


def src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class VersionTest(unittest.TestCase):
    def test_version_bumped_and_semver(self):
        self.assertEqual(version.APP_VERSION, "1.4.1")
        self.assertRegex(version.APP_VERSION, r"^\d+\.\d+\.\d+$")
        self.assertEqual(version.EXE_NAME, f"QQBotAI-v{version.APP_VERSION}.exe")
        self.assertEqual(version.BUILD_UA, f"QQBotAI-Build/{version.APP_VERSION}")

    def test_no_stale_1_2_0_in_delivered_sources(self):
        """交付包里的源码与文档不能再出现 1.2.0；archive/ 是排障历史，不随包分发。"""
        bad = []
        for p in sorted(ROOT.rglob("*")):
            if not p.is_file() or any(x in p.parts for x in (".git", "__pycache__", "archive", ".tmp", "dist")):
                continue
            if p.resolve() == Path(__file__).resolve():
                continue  # 本文件的说明文字里就带着被检查的旧版本号字面量
            if p.suffix.lower() not in (".py", ".md", ".js", ".html", ".bat", ".txt", ".json", ".cjs"):
                continue
            for i, line in enumerate(p.read_text(encoding="utf-8", errors="replace").splitlines(), 1):
                if "1.2.0" in line:
                    bad.append(f"{p.relative_to(ROOT)}:{i}")
        self.assertEqual(bad, [], "旧版本号残留：\n" + "\n".join(bad))

    def test_exe_name_is_single_sourced(self):
        b = src("build/build.py")
        self.assertIn("import version as app_version", b)
        self.assertIn("default=app_version.EXE_NAME", b)
        self.assertIn("headers={\"User-Agent\": app_version.BUILD_UA}", b)
        # 构建脚本里不许再出现写死的 exe 文件名
        self.assertNotIn('default="QQBotAI-v', b)
        # 打包测试也从版本模块读名字
        self.assertIn("build.app_version.EXE_NAME", src("tests/test_build_prewarm.py"))

    def test_docs_and_ui_show_current_version(self):
        for rel in ("README.md", "安装程序优化说明.md", "改造与构建说明.md"):
            self.assertIn(version.APP_VERSION, src(rel), rel)
        # 向导标题不再写死在 HTML 里：服务端下发版本号，前端动态拼 document.title
        self.assertIn('"app_version": app_version.APP_VERSION', src("app/server.py"))
        js = src("app/web/app.js")
        self.assertIn("S.info?.app_version", js)
        self.assertIn("document.title", js)
        self.assertNotIn("v1.3.0", src("app/web/index.html"))

    def test_server_sends_version_to_wizard(self):
        self.assertIn('"app_version": app_version.APP_VERSION', src("app/server.py"))


if __name__ == "__main__":
    unittest.main()
