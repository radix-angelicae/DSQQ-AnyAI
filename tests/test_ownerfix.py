"""「把群友当主人」回归。

01:16 诊断包：人设写了「群聊叫你、私聊才叫主人」，模型仍在群聊里
回「主人，如果你对数学感兴趣…」「主人就是那个跟我聊天的人呀~」。
根因是模型拿不到会话类型，也看不到 admins_id；静态规则无法执行。
"""
import asyncio
import ast
import importlib.util
import io
import json
import sys
import tempfile
import threading
import http.server
import socketserver
import contextlib
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

OWNER = "F202C69033545C502C10918A7136F77A"
GROUP = "450B4259E8BA1935D3B9F8B44CA07F9C"


LEGACY_SRC = ROOT / "archive" / "legacy-tools" / "fix_owner.py"
LEGACY_PRESENT = LEGACY_SRC.is_file()


def load_fix_owner():
    spec = importlib.util.spec_from_file_location("fix_owner_under_test", LEGACY_SRC)
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


def exec_plugin(m, ids=None):
    """用假 astrbot 模块执行生成的插件源码，返回命名空间。"""
    t = m.build_plugin_text(ids if ids is not None else [OWNER])
    ast.parse(t, feature_version=(3, 11))
    logs = []
    ab = __import__("types").ModuleType("astrbot")
    ab.logger = __import__("types").SimpleNamespace(
        info=lambda *a, **k: logs.append("INFO " + (a[0] % a[1:] if len(a) > 1 else str(a[0]))),
        warning=lambda *a, **k: logs.append("WARN " + (a[0] % a[1:] if len(a) > 1 else str(a[0]))),
    )
    ev = __import__("types").ModuleType("astrbot.api.event")

    class _F:
        def __getattr__(self, n):
            return lambda *a, **k: (lambda f: f)

    ev.AstrMessageEvent = object
    ev.filter = _F()
    api = __import__("types").ModuleType("astrbot.api")
    star = __import__("types").ModuleType("astrbot.api.star")

    class _Ctx:
        pass

    class _Star:
        def __init__(self, c):
            self.context = c

    star.Context = _Ctx
    star.Star = _Star
    saved = {k: sys.modules.get(k) for k in
             ("astrbot", "astrbot.api", "astrbot.api.event", "astrbot.api.star")}
    sys.modules.update({"astrbot": ab, "astrbot.api": api,
                        "astrbot.api.event": ev, "astrbot.api.star": star})
    ns = {"__name__": "ownerfix"}
    exec(t, ns)
    for k, v in saved.items():
        if v is None:
            sys.modules.pop(k, None)
        else:
            sys.modules[k] = v
    return ns, logs


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class ScrubTest(unittest.TestCase):
    def setUp(self):
        self.m = load_fix_owner()
        self.ns, _ = exec_plugin(self.m)
        self.scrub = self.ns["scrub"]

    def test_real_log_cases(self):
        cases = [
            ("4 + 464 = 468\n\n主人，还有什么可以帮您的吗？", "4 + 464 = 468\n\n还有什么可以帮你的吗？"),
            ("主人，还需要帮忙吗？", "还需要帮忙吗？"),
            ("主人就是那个跟我聊天的人呀~", "这个不告诉你哦"),
            ("原神最新版本号是4.7。主人，还有什么需要帮忙的吗？",
             "原神最新版本号是4.7。还有什么需要帮忙的吗？"),
            ("黎曼猜想很难。主人，如果你对数学感兴趣，可以试试哦！",
             "黎曼猜想很难。如果你对数学感兴趣，可以试试哦！"),
            ("好的主人，我帮你看看", "好的我帮你看看"),
            ("没事的，有我在呢", "没事的，有我在呢"),
            ("", ""),
            (None, None),
        ]
        for inp, exp in cases:
            with self.subTest(inp=inp):
                out = self.scrub(inp)
                self.assertEqual(out, exp)
                self.assertEqual(self.scrub(out), out, "必须幂等")
                if isinstance(out, str) and out:
                    self.assertNotIn("您", out)
                    self.assertFalse("主人" in out and "我主人" not in out)

    def test_possessive_master_is_kept(self):
        """「我主人不在这个群里」是陈述事实，不是称呼群友，不能误改。"""
        self.assertEqual(self.scrub("我主人不在这个群里"), "我主人不在这个群里")


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class SessionTest(unittest.TestCase):
    def setUp(self):
        self.m = load_fix_owner()
        self.ns, _ = exec_plugin(self.m)
        self.judge = self.ns["is_owner_turn"]

    def test_group_is_never_owner(self):
        sid = "dafeiyu:GroupMessage:" + GROUP
        self.assertFalse(self.judge(E(sid), R(sid)))

    def test_owner_private_is_owner(self):
        sid = "dafeiyu:FriendMessage:" + OWNER
        self.assertTrue(self.judge(E(sid), R(sid)))

    def test_unknown_defaults_to_non_owner(self):
        self.assertFalse(self.judge(E(""), R("")))

    def test_group_with_owner_id_still_not_owner(self):
        sid = "dafeiyu:GroupMessage:" + OWNER
        self.assertFalse(self.judge(E(sid), R(sid)))

    def test_no_owner_ids_conservative(self):
        ns, _ = exec_plugin(self.m, [])
        sid = "dafeiyu:FriendMessage:" + OWNER
        self.assertFalse(ns["is_owner_turn"](E(sid), R(sid)))


class E:
    def __init__(self, umo):
        self.unified_msg_origin = umo


class R:
    def __init__(self, sid):
        self.session_id = sid


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class RuleHookTest(unittest.TestCase):
    def setUp(self):
        self.m = load_fix_owner()
        self.ns, _ = exec_plugin(self.m)
        self.append = self.ns["_append_rule"]
        self.C = self.ns["DafeiyuOwnerfix"]

    def test_append_is_idempotent_and_keeps_persona(self):
        class Req:
            system_prompt = "你是酒狐，536字人格……"

        r = Req()
        self.append(r, False)
        first = r.system_prompt
        self.assertEqual(first.count("__DAFEIYU_TURN_RULE__"), 1)
        self.assertIn("本轮是群聊", first)
        self.assertTrue(first.startswith("你是酒狐"))
        self.append(r, False)
        self.assertEqual(r.system_prompt, first)
        self.append(r, True)
        self.assertEqual(r.system_prompt.count("__DAFEIYU_TURN_RULE__"), 1)
        self.assertIn("本轮是主人本人的私聊", r.system_prompt)

    def test_outbound_llm_scrub(self):
        inst = self.C(type("Ctx", (), {})())

        class Resp:
            completion_text = "4 + 464 = 468\n\n主人，还有什么可以帮您的吗？"

        class Ev:
            _dafeiyu_owner_turn = False

        r = Resp()
        asyncio.run(inst.scrub_llm(Ev(), r))
        self.assertNotIn("主人", r.completion_text)
        self.assertNotIn("您", r.completion_text)

        class EvOwner:
            _dafeiyu_owner_turn = True

        r2 = Resp()
        asyncio.run(inst.scrub_llm(EvOwner(), r2))
        self.assertIn("主人", r2.completion_text, "主人私聊必须原样放行")

    def test_outbound_chain_scrub(self):
        inst = self.C(type("Ctx", (), {})())

        class Plain:
            def __init__(self, t):
                self.text = t

        class Ev:
            _dafeiyu_owner_turn = False
            chain = [Plain("主人，还需要帮忙吗？")]

            def get_result(self):
                return type("Res", (), {"chain": self.chain})()

        e = Ev()
        asyncio.run(inst.scrub_result(e))
        self.assertEqual(e.chain[0].text, "还需要帮忙吗？")


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class ConfigTest(unittest.TestCase):
    def test_segmented_switch_only(self):
        m = load_fix_owner()
        cfg = {"config_version": 5,
               "platform_settings": {"segmented_reply": {"enable": True, "regex": "x"},
                                     "enable_id_white_list": True,
                                     "id_whitelist": ["a", "b"]},
               "provider": [{"id": "p", "model": "glm-4-flash-250414", "modalities": []}],
               "provider_sources": [{"api_base": "https://open.bigmodel.cn/api/paas/v4"}]}
        before = json.loads(json.dumps(cfg))
        ch = m.set_segmented_off(cfg)
        self.assertEqual(ch, [True])
        self.assertFalse(cfg["platform_settings"]["segmented_reply"]["enable"])
        # 只改这一个字段
        cfg["platform_settings"]["segmented_reply"]["enable"] = True
        self.assertEqual(cfg, before)

    def test_owner_ids_from_admins_and_whitelist(self):
        m = load_fix_owner()
        cfg = {"admins_id": [OWNER],
               "platform_settings": {"id_whitelist": [
                   "dafeiyu:FriendMessage:" + OWNER,
                   "dafeiyu:GroupMessage:" + GROUP]}}
        self.assertEqual(m.owner_ids(cfg), [OWNER])

    def test_configs_writes_segmented_off(self):
        """向导源头必须写死，否则重跑 step_configs 又写回 true。"""
        src = (ROOT / "app" / "configs.py").read_text(encoding="utf-8")
        self.assertIn('seg["enable"] = False', src)
        self.assertIn('ps["reply_with_quote"] = False', src)
        self.assertIn('ps["empty_mention_waiting_need_reply"] = False', src)


@unittest.skipUnless(LEGACY_PRESENT, "归档诊断脚本不在交付包内")
class ScriptE2ETest(unittest.TestCase):
    def test_script_end_to_end(self):
        """生成的插件落盘、分段开关文件+后台双写、其它字段零改动。"""
        m = load_fix_owner()
        cfg = {"config_version": 5,
               "admins_id": [OWNER],
               "platform_settings": {"segmented_reply": {"enable": True},
                                     "enable_id_white_list": True,
                                     "id_whitelist": ["dafeiyu:FriendMessage:" + OWNER]},
               "provider": [{"id": "p", "model": "glm-4-flash-250414", "modalities": []}],
               "provider_sources": [{"api_base": "https://open.bigmodel.cn/api/paas/v4", "key": ["k"]}]}
        store = {"cfg": json.loads(json.dumps(cfg))}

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
                self._s(200, {"status": "ok", "data": {"config": json.loads(json.dumps(store["cfg"]))}})

            def do_PUT(self):
                store["cfg"] = json.loads(self.rfile.read(int(self.headers.get("Content-Length", "0"))) or b"{}")
                self._s(200, {"status": "ok"})

        srv = socketserver.ThreadingTCPServer(("127.0.0.1", 0), Bk)
        threading.Thread(target=srv.serve_forever, daemon=True).start()
        try:
            root = Path(tempfile.mkdtemp()) / "QQBotAI"
            root.mkdir(parents=True)
            data = root / "astrbot" / "data"
            data.mkdir(parents=True)
            cp = data / "cmd_config.json"
            cp.write_text(json.dumps(cfg, ensure_ascii=False, indent=2), encoding="utf-8")
            (root / "我的信息.txt").write_text(
                "地址：http://127.0.0.1:%d\n账号：a\n密码：b\n" % srv.server_address[1], encoding="utf-8")
            m.find_root = lambda: root
            m.time.sleep = lambda t: None
            buf = io.StringIO()
            with contextlib.redirect_stdout(buf):
                m.main()
            out = buf.getvalue()
            f = json.loads(cp.read_text(encoding="utf-8"))
            self.assertFalse(f["platform_settings"]["segmented_reply"]["enable"])
            self.assertFalse(store["cfg"]["platform_settings"]["segmented_reply"]["enable"])
            self.assertEqual(f["provider_sources"][0]["api_base"], "https://open.bigmodel.cn/api/paas/v4")
            self.assertEqual(f["admins_id"], [OWNER])
            # 其它字段零改动
            f2 = json.loads(json.dumps(f))
            f2["platform_settings"]["segmented_reply"]["enable"] = True
            self.assertEqual(f2, cfg)
            p = data / "plugins" / "astrbot_plugin_dafeiyu_ownerfix" / "main.py"
            self.assertTrue(p.is_file())
            ast.parse(p.read_text(encoding="utf-8"), feature_version=(3, 11))
            self.assertIn(OWNER, p.read_text(encoding="utf-8"))
            self.assertTrue((data / "cmd_config.json.dsqq_before_ownerfix").is_file())
            for k in ("读到主人 ID", "彻底重启", "/reset", "这个不告诉你哦", "插件语法 OK"):
                self.assertIn(k, out, k)
            # 幂等
            with contextlib.redirect_stdout(io.StringIO()):
                m.main()
        finally:
            srv.shutdown()
            srv.server_close()


if __name__ == "__main__":
    unittest.main()
