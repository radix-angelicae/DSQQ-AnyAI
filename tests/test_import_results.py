"""安装向导「正在安装」卡在表情包失败的回归。

用户截图：前 5 项全绿，导入步骤红框报三套表情包没装好，
installer.py 对任何 ok=false 都 raise，后面的登录永不执行。
"""
import ast
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import import_results  # noqa: E402

LEGACY = ROOT / "archive" / "legacy-tools"
if LEGACY.is_dir():
    sys.path.insert(0, str(LEGACY))
try:
    import unblock_import  # noqa: E402
    LEGACY_PRESENT = True
except ImportError:
    unblock_import = None
    LEGACY_PRESENT = False


class ClassifyTest(unittest.TestCase):
    def test_core_failure_still_blocks(self):
        rows = [
            {"name": "人格", "ok": True},
            {"name": "插件 astrbot_plugin_livingmemory", "ok": False, "optional": False},
            {"name": "全局设置", "ok": False, "optional": False},
        ]
        fatal, optional = import_results.classify(rows)
        self.assertEqual(fatal, ["插件 astrbot_plugin_livingmemory", "全局设置"])
        self.assertEqual(optional, [])

    def test_user_screenshot_case_becomes_warning_only(self):
        """截图里那三项：只警告，不中断。"""
        rows = [
            {"name": "表情包 blue-fat-fish-meme-pack", "ok": False, "optional": True},
            {"name": "表情包 deepseek-fanart-meme-pack", "ok": False, "optional": True},
            {"name": "表情包默认用的几套", "ok": False, "optional": True},
            {"name": "人格", "ok": True},
            {"name": "全局设置", "ok": True},
        ]
        fatal, optional = import_results.classify(rows)
        self.assertEqual(fatal, [])
        self.assertEqual(len(optional), 3)

    def test_legacy_rows_without_optional_field(self):
        """旧版导入工具没写 optional，按名字前缀兜底。"""
        rows = [
            {"name": "表情包 blue-fat-fish-meme-pack", "ok": False},
            {"name": "语音", "ok": False},
            {"name": "插件 astrbot_plugin_qzone", "ok": False},
            {"name": "插件 astrbot_plugin_qqprofile", "ok": False},
            {"name": "记忆", "ok": False},
        ]
        fatal, optional = import_results.classify(rows)
        self.assertEqual(fatal, ["记忆"])
        self.assertEqual(len(optional), 4)

    def test_optional_flag_false_keeps_core_blocking(self):
        rows = [{"name": "表情包 x", "ok": False, "optional": False}]
        fatal, optional = import_results.classify(rows)
        self.assertEqual(fatal, ["表情包 x"])
        self.assertEqual(optional, [])

    def test_prefix_constants_match_import_tool(self):
        """两份常量必须一致：app/import_results.py 与 pack/tools/import_dafeiyu.py。"""
        src = (ROOT / "vendor" / "dafeiyu-config-pack" / "tools" /
               "import_dafeiyu.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        found = None
        for node in tree.body:
            if isinstance(node, ast.Assign) and any(
                    isinstance(t, ast.Name) and t.id == "OPTIONAL_PREFIXES"
                    for t in node.targets):
                found = ast.literal_eval(node.value)
        self.assertIsNotNone(found, "导入工具里没找到 OPTIONAL_PREFIXES")
        self.assertEqual(tuple(found), import_results.OPTIONAL_PREFIXES)


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class PatchToolTest(unittest.TestCase):
    """验证给【旧实例】打的补丁真能让旧 installer（只看 ok）放行。"""

    TEMPLATE = '''import json
import sys
RESULTS = []
def say(m=""):
    print(m)
if __name__ == "__main__":
    result_path = sys.argv[1]
    RESULTS = %s
    fatal = None
    finally_label = None
    try:
        pass
    finally:
        if result_path:
            with open(result_path, "w", encoding="utf-8") as f:
                json.dump({"fatal": fatal, "results": [{"name": n, "ok": bool(ok)} for n, ok in RESULTS]},
                          f, ensure_ascii=False)
'''

    ROWS = [
        ["表情包 blue-fat-fish-meme-pack", False],
        ["表情包 deepseek-fanart-meme-pack", False],
        ["表情包默认用的几套", False],
        ["语音", False],
        ["人格", True],
        ["全局设置", True],
        ["记忆", False],
    ]

    def run_case(self, patched, tmp):
        src = self.TEMPLATE % repr(self.ROWS)
        p = Path(tmp) / "import_dafeiyu.py"
        p.write_text(src, encoding="utf-8")
        if patched:
            state, msg = unblock_import.patch_import_tool(p)
            self.assertEqual(state, "patched", msg)
            self.assertIn(unblock_import.MARK, p.read_text(encoding="utf-8"))
            ast.parse(p.read_text(encoding="utf-8"), feature_version=(3, 11))
            # 幂等
            self.assertEqual(unblock_import.patch_import_tool(p)[0], "already")
        out = Path(tmp) / "result.json"
        import subprocess
        r = subprocess.run([sys.executable, str(p), str(out)],
                           capture_output=True, text=True, timeout=30)
        self.assertEqual(r.returncode, 0, r.stderr)
        return json.loads(out.read_text(encoding="utf-8")), r.stdout

    def test_unpatched_reproduces_block(self):
        with tempfile.TemporaryDirectory() as d:
            data, _ = self.run_case(False, d)
        bad = [x["name"] for x in data["results"] if not x["ok"]]
        self.assertIn("表情包默认用的几套", bad)
        self.assertIn("记忆", bad)

    def test_patched_only_blocks_core(self):
        with tempfile.TemporaryDirectory() as d:
            data, out = self.run_case(True, d)
        bad = [x["name"] for x in data["results"] if not x["ok"]]
        self.assertEqual(bad, ["记忆"], "核心项失败必须仍然阻塞")
        self.assertIn("不阻塞安装", out)
        self.assertIn("表情包默认用的几套", out)

    def test_patch_refuses_unrelated_file(self):
        with tempfile.TemporaryDirectory() as d:
            p = Path(d) / "random.py"
            p.write_text("print(1)\n", encoding="utf-8")
            state, _ = unblock_import.patch_import_tool(p)
            self.assertEqual(state, "failed")
            self.assertNotIn(unblock_import.MARK, p.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
