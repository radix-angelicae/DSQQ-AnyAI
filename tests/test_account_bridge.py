"""「账号登录」模式的回归：三家订阅 OAuth、凭据防呆、本机桥接配置与探测、全链接线。

沙盒是 Linux，本文件不 import server / installer / services（它们依赖 msvcrt），
只测纯逻辑模块 account_bridge / configs，再用源码断言锁住接线。
"""
import io
import json
import sys
import tempfile
import unittest
import urllib.error
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for p in (ROOT, ROOT / "app", ROOT / "build"):
    if str(p) not in sys.path:
        sys.path.insert(0, str(p))

import account_bridge as bridge  # noqa: E402
import configs  # noqa: E402

GOOD_CRED = json.dumps({"access_token": "ya29.x", "refresh_token": "1//0x",
                        "token_type": "Bearer", "expiry_date": 1790000000000,
                        "email": "me@example.com"})


def src(rel):
    return (ROOT / rel).read_text(encoding="utf-8")


class Resp:
    def __init__(self, status, payload):
        self.status, self.payload = status, payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.payload).encode("utf-8")


def fake_opener(*, get_status=200, get_payload=None, chat_status=200,
                chat_payload=None, raise_first=None, chat_http_error=None):
    """返回 (opener, calls)。第一次调用是 /v1/models，第二次是 /v1/chat/completions。"""
    calls = []

    def opener(req, timeout=None):
        calls.append((req.full_url, req.get_method(), timeout))
        if raise_first is not None and len(calls) == 1:
            raise raise_first
        is_chat = req.full_url.endswith("/chat/completions")
        if is_chat and chat_http_error:
            raise urllib.error.HTTPError(req.full_url, chat_http_error, "err", {}, None)
        return Resp(chat_status if is_chat else get_status,
                    chat_payload if is_chat else (get_payload if get_payload is not None
                                                  else {"data": [{"id": "gemini-2.5-flash"}]}))
    return opener, calls


class ProvidersTest(unittest.TestCase):
    def test_three_mainstream_providers(self):
        self.assertEqual(set(bridge.PROVIDERS), {"gemini", "claude", "codex"})
        for key, info in bridge.PROVIDERS.items():
            with self.subTest(key=key):
                for field in ("label", "default_model", "login_cmd", "callback_port",
                              "auth_prefix", "steps", "caveat"):
                    self.assertIn(field, info)
                    self.assertTrue(info[field], (key, field))
                self.assertIn("--", info["login_cmd"])
                self.assertIsInstance(info["callback_port"], int)

    def test_urls_and_default_port(self):
        self.assertEqual(bridge.DEFAULT_PORT, 8317)
        self.assertEqual(bridge.base_url(), "http://127.0.0.1:8317/v1")
        self.assertEqual(bridge.models_url(9000), "http://127.0.0.1:9000/v1/models")
        self.assertEqual(bridge.chat_url(9000), "http://127.0.0.1:9000/v1/chat/completions")

    def test_normalize_port(self):
        self.assertEqual(bridge.normalize_port("8317"), 8317)
        self.assertEqual(bridge.normalize_port(9000), 9000)
        for bad in ("", "abc", "80", "99999", "70000", "8317; rm -rf", None):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                bridge.normalize_port(bad)

    def test_disclaimer_covers_terms_and_local_storage(self):
        for word in ("服务条款", "吊销", "本机", "卸载", "个人"):
            self.assertIn(word, bridge.DISCLAIMER)


class CredentialTest(unittest.TestCase):
    def test_valid(self):
        self.assertEqual(bridge.parse_credential(GOOD_CRED)["email"], "me@example.com")

    def test_empty_and_invalid_json(self):
        for bad in ("", "   ", "sk-ant-oat01-xxxx", "{not json", "[1,2,3]", '"just a string"', "{}"):
            with self.subTest(bad=bad[:20]), self.assertRaises(ValueError):
                bridge.parse_credential(bad)

    def test_native_codex_auth_json_rejected(self):
        """最常见的粘错：Codex CLI 原生的 ~/.codex/auth.json 是嵌套 tokens 结构。"""
        native = json.dumps({"auth_mode": "chatgpt", "tokens": {"access_token": "x",
                                                                "refresh_token": "y"}})
        with self.assertRaises(ValueError) as e:
            bridge.parse_credential(native)
        self.assertIn("auth.json", str(e.exception))

    def test_object_without_token_fields_rejected(self):
        with self.assertRaises(ValueError) as e:
            bridge.parse_credential(json.dumps({"email": "me@example.com", "plan": "pro"}))
        self.assertIn("token", str(e.exception))

    def test_too_large(self):
        huge = json.dumps({"access_token": "x" * (bridge.MAX_CREDENTIAL_BYTES + 10)})
        with self.assertRaises(ValueError):
            bridge.parse_credential(huge)

    def test_filename_is_sanitized(self):
        self.assertEqual(bridge.credential_filename("codex", "me@example.com"),
                         "codex-me@example.com.json")
        self.assertEqual(bridge.credential_filename("claude", ""), "claude-account.json")
        self.assertEqual(bridge.credential_filename("gemini", "../../evil\\x"),
                         "gemini-cli-oauth-evil-x.json")
        self.assertNotIn("/", bridge.credential_filename("codex", "a/b"))


class ConfigTest(unittest.TestCase):
    def test_render_config_is_local_only(self):
        with tempfile.TemporaryDirectory() as d:
            text = bridge.render_config(port=8317, api_key="sk-local-abc",
                                        auth_dir=Path(d) / "auth", proxy_url="http://127.0.0.1:10808")
        for needle in ('host: "127.0.0.1"', "port: 8317", "enable: false",
                       '"sk-local-abc"', "allow-remote: false",
                       "http://127.0.0.1:10808", "auth-dir:"):
            self.assertIn(needle, text)
        self.assertIn(str((Path(d) / "auth").resolve()).replace("\\", "/"), text)

    def test_render_config_rejects_bad_port_and_quotes(self):
        with self.assertRaises(ValueError):
            bridge.render_config(port=80, api_key="k", auth_dir=Path("/tmp/a"))
        text = bridge.render_config(port=8317, api_key='sk-"evil"\n', auth_dir=Path("/tmp/a"))
        self.assertIn("sk-evil", text)

    def test_write_files_is_idempotent_and_cleans_old_credential(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            preset = {"auth_mode": "account", "bridge_provider": "codex"}
            first = bridge.write_files(root, preset=preset, credential=GOOD_CRED,
                                       label="me@example.com", port=8317, api_key="sk-local")
            self.assertTrue(first["config"].is_file())
            self.assertEqual(first["credential"].name, "codex-me@example.com.json")
            self.assertEqual(json.loads(first["credential"].read_text(encoding="utf-8"))["email"],
                             "me@example.com")
            (first["auth_dir"] / "codex-old.json").write_text("{}", encoding="utf-8")
            second = bridge.write_files(root, preset=preset, credential=GOOD_CRED,
                                        label="me@example.com", port=8317, api_key="sk-local")
            self.assertEqual(first["credential"], second["credential"])
            self.assertFalse((first["auth_dir"] / "codex-old.json").exists())
            self.assertEqual(second["port"], 8317)
            # POSIX 下收紧权限；Windows 由目录 ACL 决定
            self.assertEqual(first["credential"].stat().st_mode & 0o777, 0o600)

    def test_write_files_rejects_bad_credential(self):
        with tempfile.TemporaryDirectory() as d, self.assertRaises(ValueError):
            bridge.write_files(Path(d), preset={"bridge_provider": "claude"},
                               credential="not json", label="x", port=8317, api_key="k")


class ProbeTest(unittest.TestCase):
    def test_success_requires_real_reply(self):
        opener, calls = fake_opener(chat_payload={"choices": [{"message": {"content": "pong"}}]})
        ok, msg = bridge.probe(8317, "sk-local", "gemini-2.5-flash", opener=opener)
        self.assertTrue(ok, msg)
        self.assertIn("已应答", msg)
        self.assertEqual(len(calls), 2)
        self.assertTrue(calls[0][0].endswith("/v1/models"))
        self.assertTrue(calls[1][0].endswith("/v1/chat/completions"))

    def test_no_models(self):
        opener, _ = fake_opener(get_payload={"data": []})
        ok, msg = bridge.probe(8317, "k", "m", opener=opener)
        self.assertFalse(ok)
        self.assertIn("一个模型都没有", msg)

    def test_unreachable(self):
        opener, _ = fake_opener(raise_first=urllib.error.URLError("refused"))
        ok, msg = bridge.probe(8317, "k", "m", opener=opener)
        self.assertFalse(ok)
        self.assertIn("连不上本机桥接", msg)

    def test_models_http_error(self):
        opener, _ = fake_opener(get_status=401)
        ok, msg = bridge.probe(8317, "k", "m", opener=opener)
        self.assertFalse(ok)
        self.assertIn("HTTP 401", msg)

    def test_chat_402_means_subscription_lapsed(self):
        opener, _ = fake_opener(chat_http_error=402)
        ok, msg = bridge.probe(8317, "k", "m", opener=opener)
        self.assertFalse(ok)
        self.assertIn("重新登录", msg)

    def test_empty_reply(self):
        opener, _ = fake_opener(chat_payload={"choices": []})
        ok, msg = bridge.probe(8317, "k", "m", opener=opener)
        self.assertFalse(ok)
        self.assertIn("没返回正文", msg)

    def test_login_steps_are_actionable(self):
        steps = bridge.login_steps({"bridge_provider": "codex"})
        self.assertIn("--codex-login", steps)
        self.assertIn("1455", steps)
        self.assertIn("auth.json", steps)
        self.assertEqual(bridge.login_steps({}), "")


class WiringTest(unittest.TestCase):
    def test_presets_and_public_fields(self):
        ids = {p["id"] for p in configs.AI_PRESETS}
        self.assertTrue({"account_gemini", "account_claude", "account_codex"} <= ids)
        pub = {p["id"]: p for p in configs.ai_public()}
        for pid in ("account_gemini", "account_claude", "account_codex"):
            self.assertEqual(pub[pid]["auth_mode"], "account")
            self.assertEqual(pub[pid]["group"], "account")
            self.assertFalse(pub[pid]["need_key"])
            self.assertEqual(pub[pid]["bridge_port"], 8317)
            self.assertTrue(pub[pid]["account_steps"])
            self.assertTrue(pub[pid]["account_disclaimer"])
        self.assertEqual(configs.AI_PRESETS[-1]["id"], "custom")

    def test_server_chain(self):
        t = src("app/server.py")
        for needle in ('"ai_account_credential": "account_credential"',
                       'if field == "account":',
                       'bridge.is_account_preset(p)',
                       'ai["base_url"] = bridge.base_url(bridge_port)',
                       'self.state.set_secret("bridge_api_key"',
                       '"bridge_available": self._bridge_available()',
                       '"app_version": app_version.APP_VERSION',
                       '"account_bridge" not in keys'):
            self.assertIn(needle, t, needle)

    def test_installer_and_services_chain(self):
        ins = src("app/installer.py")
        for needle in ('Step("account_bridge"', 'def step_account_bridge(ctx: Ctx)',
                       'bridge.write_files(', 'services.start_account_bridge(',
                       'bridge.probe(', 'st.get_secret("bridge_api_key")'):
            self.assertIn(needle, ins, needle)
        svc = src("app/services.py")
        for needle in ('"bridge": layout.root / "bridge" / bridge.EXE_NAME',
                       'def start_account_bridge(', '("napcat", "astrbot", "router", "bridge")',
                       'def start_ai_router('):
            self.assertIn(needle, svc, needle)

    def test_frontend_chain(self):
        js = src("app/web/app.js")
        for needle in ('id="account-card"', 'id="ai_account_credential"',
                       'id="bridge_port"', 'const isAccount = p => p.auth_mode === "account"',
                       'ai_account_credential: val("ai_account_credential")',
                       'bridge_port: val("bridge_port")', 'field === "account"'):
            self.assertIn(needle, js, needle)

    def test_build_chain(self):
        b = src("build/build.py")
        for needle in ('def download_bridge(', 'def install_bridge(',
                       'BRIDGE_ZIP = "cliproxapi.zip"', 'install_bridge(stage)',
                       'default=app_version.EXE_NAME', '--cliproxapi-url',
                       'boot / "bridge" / BRIDGE_MARKER'):
            self.assertIn(needle, b, needle)


if __name__ == "__main__":
    unittest.main()
