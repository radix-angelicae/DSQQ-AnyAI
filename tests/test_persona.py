"""酒狐完整人设回归：身份锚点、无负面素材、更新脚本端到端。"""
import ast
import contextlib
import http.server
import importlib.util
import io
import json
import socketserver
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
WORKSPACE = ROOT.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

PERSONA_MD = ROOT / "vendor" / "dafeiyu-config-pack" / "persona" / "示例-酒狐.md"
if not PERSONA_MD.is_file():
    PERSONA_MD = WORKSPACE / "酒狐-完整人设.md"

LEGACY_SRC = ROOT / "archive" / "legacy-tools" / "apply_persona.py"
LEGACY_PRESENT = LEGACY_SRC.is_file()


def load_apply():
    spec = importlib.util.spec_from_file_location("apply_persona_under_test", LEGACY_SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class PersonaTextTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.text = PERSONA_MD.read_text(encoding="utf-8").strip()

    def test_identity_anchors(self):
        """图中「我想吃酒狐了」被当成点菜，必须有三重身份锚点。"""
        for k in ("我就是酒狐本人", "不是菜名", "不是食材", "不能下锅",
                  "绝不顺着下锅", "端出去的东西里永远不会有我"):
            self.assertIn(k, self.text, k)

    def test_positive_response_lines(self):
        for k in ("我才不是吃的啦", "我是酒狐本人哦", "要吃也是我给你做番茄布丁呀"):
            self.assertIn(k, self.text, k)

    def test_no_negative_sentence_catalog(self):
        """前面证伪过：列出「不许说的句子」会变成小模型的生成素材。
        允许具体场景的概括性否定，但不允许旧客服话术整句清单。"""
        for k in ("【这些句子一个字都不许输出】", "主人，你有什么需要帮忙的吗？",
                  "有什么想聊的吗", "今天天气不错"):
            self.assertNotIn(k, self.text, k)

    def test_no_few_shot_dialogue(self):
        """对话示例会让免费小模型坍缩成固定模板。"""
        self.assertNotIn("主人：在吗", self.text)
        self.assertNotIn("群友：", self.text)

    def test_persona_facts_preserved(self):
        for k in ("大正女仆酒狐", "葡萄酒", "番茄布丁", "才不是代码呢",
                  "那个不可以碰哦，哼哼哼", "我帮上忙了吗？", "青丘"):
            self.assertIn(k, self.text, k)

    def test_reasonable_length(self):
        self.assertGreater(len(self.text), 900)
        self.assertLess(len(self.text), 3000)

    def test_no_unreplaced_placeholder(self):
        self.assertNotIn("{OWNER_QQ}", self.text)


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class PatchInboundTest(unittest.TestCase):
    def setUp(self):
        self.m = load_apply()
        self.text = PERSONA_MD.read_text(encoding="utf-8").strip()

    def test_patch_is_idempotent_and_valid(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "QQBotAI"
            p = root / "astrbot" / "data" / "plugins" / self.m.INBOUND / "main.py"
            p.parent.mkdir(parents=True)
            src = ('PERSONA = \'旧 536 字\'\n'
                   'FINAL_RULE = \'收尾规则\'\n'
                   'NEW_SYSTEM_PROMPT = PERSONA + "\\n\\n" + FINAL_RULE\n')
            p.write_text(src, encoding="utf-8")
            r1 = self.m.patch_inbound_persona(root, self.text)
            self.assertIn("已同步", r1)
            t = p.read_text(encoding="utf-8")
            ast.parse(t, feature_version=(3, 11))
            self.assertIn("我就是酒狐本人", t)
            self.assertIn(self.m.MARK, t)
            self.assertTrue((p.parent / "main.py.dsqq_before_persona").is_file())
            r2 = self.m.patch_inbound_persona(root, self.text)
            self.assertIn("幂等", r2)
            self.assertEqual(p.read_text(encoding="utf-8"), t)

    def test_unrelated_file_is_skipped(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "QQBotAI"
            r = self.m.patch_inbound_persona(root, self.text)
            self.assertIn("不存在", r)


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class ApplyE2ETest(unittest.TestCase):
    def test_api_write_and_disable(self):
        m = load_apply()
        text = PERSONA_MD.read_text(encoding="utf-8").strip()
        store = {"persona": {"persona_id": "QQBotAI",
                             "system_prompt": "You are a helpful assistant.",
                             "begin_dialogs": ["hello", "hi"],
                             "custom_error_message": "出错了"},
                 "plugins": [{"name": m.INBOUND, "enabled": True},
                             {"name": "astrbot_plugin_dafeiyu_wirefix", "enabled": True}]}

        class Bk(http.server.BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _s(self, c, o):
                b = json.dumps(o, ensure_ascii=False).encode()
                self.send_response(c)
                self.send_header("Content-Length", str(len(b)))
                self.end_headers()
                self.wfile.write(b)

            def do_POST(self):
                self.rfile.read(int(self.headers.get("Content-Length", "0")))
                self._s(200, {"status": "ok", "data": {"token": "t"}})

            def do_GET(self):
                path = self.path
                if "/personas" in path:
                    self._s(200, {"status": "ok", "data": store["persona"]})
                elif "/plugins" in path:
                    self._s(200, {"status": "ok", "data": store["plugins"]})
                else:
                    self._s(200, {"status": "ok", "data": {}})

            def do_PUT(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                for k, v in body.items():
                    store["persona"][k] = v
                self._s(200, {"status": "ok", "data": store["persona"]})

            def do_PATCH(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))))
                for p in store["plugins"]:
                    if p["name"] == body.get("plugin_id"):
                        p["enabled"] = bool(body.get("enabled"))
                self._s(200, {"status": "ok", "data": {}})

        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Bk)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            root = Path(tempfile.mkdtemp()) / "QQBotAI"
            root.mkdir(parents=True)
            data = root / "astrbot" / "data"
            data.mkdir(parents=True)
            (data / "cmd_config.json").write_text(json.dumps({
                "agent_runner": {"config": {"persona": {"persona_id": "QQBotAI"}}}},
                ensure_ascii=False), encoding="utf-8")
            (root / "我的信息.txt").write_text(
                "地址：http://127.0.0.1:%d\n账号：a\n密码：b\n" % srv.server_address[1],
                encoding="utf-8")
            (root / m.PERSONA_FILE).write_text(text, encoding="utf-8")
            plug = data / "plugins" / m.INBOUND
            plug.mkdir(parents=True)
            (plug / "main.py").write_text(
                "PERSONA = '旧 536 字'\nFINAL_RULE = 'x'\nNEW_SYSTEM_PROMPT = PERSONA + FINAL_RULE\n",
                encoding="utf-8")
            m.find_root = lambda: root
            m.time.sleep = lambda t: None
            with contextlib.redirect_stdout(io.StringIO()) as buf:
                m.main()
            out = buf.getvalue()

            self.assertEqual(store["persona"]["system_prompt"], text)
            self.assertEqual(store["persona"]["begin_dialogs"], [])
            self.assertEqual(store["persona"]["custom_error_message"], "")
            self.assertFalse(next(p for p in store["plugins"]
                                  if p["name"] == m.INBOUND)["enabled"])
            self.assertTrue(next(p for p in store["plugins"]
                                 if p["name"] == "astrbot_plugin_dafeiyu_wirefix")["enabled"])
            self.assertIn("我就是酒狐本人",
                          (plug / "main.py").read_text(encoding="utf-8"))
            self.assertTrue((data / m.PERSONA_FILE).is_file())
            for k in ("新人设已生效", "彻底重启", "/reset", "我想吃酒狐了", "身份锚点校验"):
                self.assertIn(k, out, k)
            # 幂等重跑
            with contextlib.redirect_stdout(io.StringIO()):
                m.main()
            self.assertEqual(store["persona"]["system_prompt"], text)
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
