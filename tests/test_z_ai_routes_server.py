"""L1 向导落盘集成测试：Key 单独加密、state.json 无明文、/api/info 只回显标记。

文件名故意以 z 开头，让它在 unittest discover 里最后加载：
import server 需要 Windows 的 msvcrt 与 ctypes.WinDLL 桩，如果早加载，
注入的假 DLL 会让其它测试模块能 import 却在调用 DPAPI 时炸掉，凭空多出
一堆平台基线错误。放到最后，前面的 test_runtime_local_model.py 已经把桩
准备好了；单独运行本文件时也自己补一份。
"""
import ctypes
import json
import shutil
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

if "msvcrt" not in sys.modules:
    try:
        import msvcrt  # noqa: F401
    except ImportError:
        _msv = types.ModuleType("msvcrt")
        _msv.locking = lambda *a: None
        _msv.LK_LOCK, _msv.LK_NBLCK, _msv.LK_UNLCK = 1, 2, 3
        sys.modules["msvcrt"] = _msv
if not hasattr(ctypes, "WinDLL"):
    class _FakeDLL:
        def __getattr__(self, name):
            obj = types.SimpleNamespace()
            setattr(self, name, obj)
            return obj
    ctypes.WinDLL = lambda *a, **k: _FakeDLL()

import server  # noqa: E402
from installer import Step  # noqa: E402

PACK = ROOT / "vendor" / "dafeiyu-config-pack"


def route(rid, *, preset="gemini", base_url="https://generativelanguage.googleapis.com/v1beta/openai",
          model="gemini-2.5-flash", key="AIza-one", proxy="", vision=False):
    return {"id": rid, "preset": preset, "label": f"备用 {rid}",
            "base_url": base_url, "model": model, "key": key,
            "proxy": proxy, "vision": vision}


class FakeChecks:
    @staticmethod
    def check_deepseek(key):
        return ("bad" not in key, "ds")

    @staticmethod
    def check_siliconflow(key):
        return ("bad" not in key, "sf")

    check_doubao = staticmethod(lambda app_id, token, voice=None, text=None:
                                ("bad" not in app_id + token, "db", "QUJD"))
    check_official = staticmethod(lambda app_id, secret: ("bad" not in app_id + secret, "x"))
    check_install_path = staticmethod(lambda p: None if p.isascii() and " " not in p else "路径不能有中文和空格")
    default_install_path = staticmethod(lambda: "D:\\QQBotAI")


class ServerRouteTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.boot = Path(self.tmp.name) / "boot"
        shutil.copytree(PACK, self.boot / "pack")
        self.home = Path(self.tmp.name) / "home"
        self.patches = [mock.patch("store.protect", lambda s: "E" + s),
                        mock.patch("store.unprotect", lambda s: s[1:])]
        for p in self.patches:
            p.start()
        # 空步骤表：handle_path 起的线程会立刻收尾，tearDown 不用等 5 秒
        self.app = server.App("install", boot=self.boot, home=self.home, checks_mod=FakeChecks,
                              steps_factory=lambda: [])
        self.app.handle_path({"path": str(Path(self.tmp.name) / "QQBotAI")})
        self.app.state.data["ports"] = {"dashboard": 6185, "onebot": 6199, "napcat_webui": 6099}
        for k in ("dashboard_password", "onebot_token", "napcat_webui_token", "jwt_secret"):
            self.app.state.set_secret(k, "test-" + k)

    def tearDown(self):
        # handle_path 会起一个安装线程；等它收尾再停桩、删临时目录
        t = getattr(getattr(self.app, "installer", None), "_thread", None)
        if t is not None and t.is_alive():
            t.join(timeout=5)
        for p in self.patches:
            p.stop()
        self.tmp.cleanup()

    def keys(self, **over):
        k = {"owner_qq": "123456", "deepseek": "sk-1"}
        k.update(over)
        return k

    def test_handle_info_reports_routes_without_keys(self):
        info = self.app.handle_info({})
        self.assertEqual(info["ai_routes"], [])
        self.assertTrue(info["max_ai_routes"] >= 4)

    def test_handle_keys_saves_routes_and_separate_dpapi_secrets(self):
        r = self.app.handle_keys(self.keys(ai_routes=[
            route("r2", key="AIza-one"),
            route("r3", preset="groq", base_url="https://api.groq.com/openai/v1",
                  model="openai/gpt-oss-20b", key="gsk-two"),
        ]))
        self.assertTrue(r["ok"], r)
        saved = self.app.state.data["ai_routes"]
        self.assertEqual([x["id"] for x in saved], ["r2", "r3"])
        self.assertEqual(self.app.state.get_secret("route_r2"), "AIza-one")
        self.assertEqual(self.app.state.get_secret("route_r3"), "gsk-two")
        # state.json 的 ai_routes 段必须是纯配置，不含任何明文 Key
        blob = json.dumps(self.app.state.data["ai_routes"], ensure_ascii=False)
        self.assertNotIn("AIza-one", blob)
        self.assertNotIn("gsk-two", blob)
        info = self.app.handle_info({})
        self.assertEqual([x["key_saved"] for x in info["ai_routes"]], [True, True])
        self.assertFalse(any("key" in x for x in info["ai_routes"]))

    def test_blank_key_reuses_saved_one_on_edit(self):
        self.assertTrue(self.app.handle_keys(self.keys(ai_routes=[route("r2", key="AIza-one")]))["ok"])
        r = self.app.handle_keys(self.keys(ai_routes=[route("r2", key="", model="gemini-2.5-pro")]))
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.app.state.get_secret("route_r2"), "AIza-one")
        self.assertEqual(self.app.state.data["ai_routes"][0]["model"], "gemini-2.5-pro")

    def test_routes_can_be_cleared(self):
        self.assertTrue(self.app.handle_keys(self.keys(ai_routes=[route("r2", key="AIza-one")]))["ok"])
        r = self.app.handle_keys(self.keys(ai_routes=[]))
        self.assertTrue(r["ok"], r)
        self.assertEqual(self.app.state.data["ai_routes"], [])
        self.assertEqual(self.app.handle_info({})["ai_routes"], [])

    def test_invalid_route_is_reported(self):
        r = self.app.handle_keys(self.keys(ai_routes=[route("r2", key="AIza-one", base_url="oops")]))
        self.assertFalse(r["ok"])
        self.assertIn("ai_routes", r["errors"])

    def test_missing_key_is_reported(self):
        r = self.app.handle_keys(self.keys(ai_routes=[route("r2", key="")]))
        self.assertFalse(r["ok"])
        self.assertIn("ai_routes", r["errors"])

    def test_handle_check_route_goes_through_generic_probe(self):
        good = self.app.handle_check({"field": "route", "value": "AIza-good",
                                      "ai_preset": "gemini",
                                      "ai_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                                      "ai_model": "gemini-2.5-flash", "ai_proxy": ""})
        self.assertTrue(good["ok"], good)
        bad = self.app.handle_check({"field": "route", "value": "bad-key",
                                     "ai_preset": "gemini",
                                     "ai_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                                     "ai_model": "gemini-2.5-flash"})
        self.assertFalse(bad["ok"])

    def test_installer_step_configs_receives_routes_with_keys(self):
        """step_configs 必须把每条备用连同自己的 Key 交给配置写入。"""
        import installer
        self.assertTrue(self.app.handle_keys(self.keys(ai_routes=[route("r2", key="AIza-one")]))["ok"])
        with mock.patch.object(installer.configs, "write_astrbot_config") as w, \
             mock.patch.object(installer.configs, "write_napcat_config"):
            with mock.patch.object(installer.Ctx, "wait_for", return_value={"owner_qq": "123456"}):
                installer.step_configs(installer.Ctx(self.app.installer))
        self.assertTrue(w.called)
        got = w.call_args.kwargs["ai_routes"]
        self.assertEqual(got[0]["id"], "r2")
        self.assertEqual(got[0]["key"], "AIza-one")


class L3ServerTest(unittest.TestCase):
    """L3 开关落盘、手动启动约束、网关步骤接线。复用同一套临时安装目录 fixture。"""
    setUp = ServerRouteTest.setUp
    tearDown = ServerRouteTest.tearDown
    keys = ServerRouteTest.keys

    def test_info_reports_router_off_by_default(self):
        cfg = self.app.handle_info({})["smart_quota_router"]
        self.assertFalse(cfg["enable"])
        self.assertEqual(cfg["port"], 8318)
        self.assertTrue(cfg["sticky_session"])

    def test_keys_saves_router_switch_and_validates_port(self):
        r = self.app.handle_keys(self.keys(smart_quota_router={
            "enable": True, "port": 9001, "sticky_session": False,
            "max_upstream_attempts": 99, "probe_max_tokens": 999}))
        self.assertTrue(r["ok"], r)
        cfg = self.app.state.data["smart_quota_router"]
        self.assertTrue(cfg["enable"])
        self.assertEqual(cfg["port"], 9001)
        self.assertFalse(cfg["sticky_session"])
        self.assertEqual(cfg["max_upstream_attempts"], 20)
        self.assertEqual(cfg["probe_max_tokens"], 64)
        bad = self.app.handle_keys(self.keys(smart_quota_router={"enable": True, "port": "80"}))
        self.assertFalse(bad["ok"])
        self.assertIn("smart_quota_router", bad["errors"])

    def test_keys_without_field_keeps_saved_switch(self):
        self.assertTrue(self.app.handle_keys(self.keys(smart_quota_router={"enable": True}))["ok"])
        self.assertTrue(self.app.handle_keys(self.keys())["ok"])
        self.assertTrue(self.app.state.data["smart_quota_router"]["enable"])

    def test_router_status_disabled_is_offline(self):
        r = self.app.handle_router_status({})
        self.assertFalse(r["enabled"])
        self.assertTrue(r["offline"])

    def test_manual_start_is_required(self):
        # 双击图标 / 打开状态页 / 开机都不能隐式启动任何服务
        r = self.app.handle_start({})
        self.assertFalse(r["ok"])
        self.assertIn("让她上线", r["message"])
        r2 = self.app.handle_start({"manual": False})
        self.assertFalse(r2["ok"])

    def test_step_ai_router_disabled_stops_old_gateway(self):
        import installer
        cfg = self.app.state.data["smart_quota_router"] = {"enable": False, "port": 8318}
        with mock.patch.object(installer.services, "stop") as stop:
            with mock.patch.object(installer.Ctx, "log", lambda self, m: None):
                installer.step_ai_router(installer.Ctx(self.app.installer))
        stop.assert_called_once()
        self.assertEqual(stop.call_args.args[1], "router")
        self.assertFalse(self.app.state.data["router_status"]["enabled"])

    def test_step_ai_router_enabled_starts_gateway(self):
        import installer
        self.app.state.data["smart_quota_router"] = {"enable": True, "port": 9001,
                                                     "sticky_session": True}
        with mock.patch.object(installer.services, "start_ai_router", return_value=4242), \
             mock.patch.object(installer.services, "stop") as stop, \
             mock.patch.object(installer.services, "wait_http", return_value=True), \
             mock.patch.object(installer.ai_router, "router_status",
                               return_value={"ok": True, "summary": {}}), \
             mock.patch.object(installer.Ctx, "log", lambda self, m: None):
            installer.step_ai_router(installer.Ctx(self.app.installer))
        self.assertEqual(stop.call_args.args[1], "router")
        self.assertTrue(self.app.state.data["router_status"]["ok"])
        self.assertEqual(self.app.state.data["router_status"]["port"], 9001)
        cfg = installer.ai_router.load_config(self.app.root)
        self.assertTrue(cfg["enable"])
        self.assertEqual(cfg["port"], 9001)
        self.assertNotIn("AIza", json.dumps(cfg, ensure_ascii=False))

    def test_step_configs_writes_router_mode(self):
        import installer
        self.app.state.data["smart_quota_router"] = {"enable": True, "port": 9001}
        with mock.patch.object(installer.configs, "write_astrbot_config") as w, \
             mock.patch.object(installer.configs, "write_napcat_config"):
            with mock.patch.object(installer.Ctx, "wait_for", return_value={"owner_qq": "123456"}):
                installer.step_configs(installer.Ctx(self.app.installer))
        self.assertTrue(w.call_args.kwargs["router_mode"])
        self.assertEqual(w.call_args.kwargs["router_port"], 9001)

    def test_apply_chain_includes_ai_router(self):
        self.app.installer.redo = mock.Mock(return_value=None)
        self.app._stop_runtime = mock.Mock(return_value=None)
        self.app.state.data["smart_quota_router"] = {"enable": True, "port": 8318}
        with mock.patch.object(server.services, "allow_start"):
            self.assertTrue(self.app.handle_apply({})["ok"])
        keys = self.app.installer.redo.call_args.args[0]
        self.assertIn("ai_router", keys)
        self.assertLess(keys.index("ai_router"), keys.index("astrbot"))

    def test_no_autostart_source_strings(self):
        js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("canAutoStart: false", js)
        self.assertNotIn("if (view.canAutoStart)", js)
        self.assertIn('path === "/api/start" ? { manual: true }', js)
        self.assertNotIn("shell:startup", (ROOT / "README.md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
