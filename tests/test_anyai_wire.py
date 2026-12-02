"""安装程序源头改造的回归：默认解决「模型收不到 user 信息」、运行时代理、丰富 AI 预设。

不 import installer / server（它们依赖 Windows msvcrt），只测 configs / checks
和用 ast 检查源码里的关键常量。
"""
import ast
import io
import json
import sys
import tempfile
import unittest
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import checks  # noqa: E402
import configs  # noqa: E402

SECRETS = {"dashboard_password": "Aa1" + "x" * 17,
           "jwt_secret": "ab" * 16,
           "onebot_token": "tok",
           "napcat_webui_token": "web"}
PORTS = {"dashboard": 6185, "onebot": 6199, "napcat_webui": 6099}


def fresh_config(**kw):
    d = Path(tempfile.mkdtemp()) / "astrbot" / "data"
    d.mkdir(parents=True)
    configs.write_astrbot_config(d, ports=PORTS, secrets=SECRETS,
                                 ai_key="sk-test", ai_preset="groq", **kw)
    return d, json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))


class ProxyTest(unittest.TestCase):
    def test_blank_is_direct(self):
        for v in (None, "", "  ", "0", "off", "none", "直连"):
            self.assertEqual(configs.normalize_proxy(v), "", v)

    def test_port_only(self):
        self.assertEqual(configs.normalize_proxy("10808"), "http://127.0.0.1:10808")
        self.assertEqual(configs.normalize_proxy(" 7890 "), "http://127.0.0.1:7890")

    def test_host_port_and_full_url(self):
        self.assertEqual(configs.normalize_proxy("127.0.0.1:10808"),
                         "http://127.0.0.1:10808")
        self.assertEqual(configs.normalize_proxy("http://127.0.0.1:10808"),
                         "http://127.0.0.1:10808")
        self.assertEqual(configs.normalize_proxy("https://proxy.local:8443/"),
                         "https://proxy.local:8443")

    def test_bad_values_rejected(self):
        for v in ("99999", "socks5://127.0.0.1:1080", "http://a b", "abc", "x" * 400):
            with self.subTest(v=v), self.assertRaises(ValueError):
                configs.normalize_proxy(v)

    def test_local_service_forces_direct(self):
        d, cfg = fresh_config(ai_proxy="10808", ai_base_url="http://127.0.0.1:11434/v1",
                              ai_model="qwen2.5:7b", ai_provider="ollama")
        self.assertEqual(cfg["provider_sources"][0]["proxy"], "")


class WireDefaultsTest(unittest.TestCase):
    def test_modalities_default_empty(self):
        self.assertEqual(configs._modalities_for("gpt-4o"), [])
        self.assertEqual(configs._modalities_for("gemini-2.5-flash"), [])
        self.assertEqual(configs._modalities_for("glm-4-flash-250414"), [])
        self.assertEqual(configs._modalities_for("anything", vision=True),
                         ["text", "image", "tool_use"])

    def test_config_writes_all_defaults_and_no_plugins(self):
        d, cfg = fresh_config(ai_proxy="10808")
        prov = next(p for p in cfg["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)
        self.assertEqual(prov["modalities"], [])
        self.assertEqual(prov["custom_extra_body"], {})
        self.assertEqual(cfg["provider_sources"][0]["proxy"], "http://127.0.0.1:10808")
        self.assertFalse(cfg["provider_settings"]["identifier"])
        self.assertFalse(cfg["provider_settings"]["datetime_system_prompt"])
        self.assertTrue(cfg["agent_runner"]["config"]["misc"]["sanitize_context_by_modalities"])
        self.assertFalse(cfg["platform_settings"]["segmented_reply"]["enable"])
        self.assertFalse(cfg["platform_settings"]["empty_mention_waiting_need_reply"])
        self.assertFalse(cfg["platform_settings"]["reply_with_quote"])
        self.assertFalse(cfg["platform_settings"]["reply_with_mention"])
        # 修复不依赖任何插件：配置里不该出现补丁插件字段
        self.assertNotIn("plugins", cfg.get("platform_settings", {}))
        self.assertNotIn("wirefix", json.dumps(cfg, ensure_ascii=False).lower())

    def test_vision_opt_in(self):
        d, cfg = fresh_config(vision=True)
        prov = next(p for p in cfg["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)
        self.assertEqual(prov["modalities"], ["text", "image", "tool_use"])

    def test_verify_repairs_overwritten_values(self):
        d, cfg = fresh_config()
        cfg["provider_settings"]["identifier"] = True
        cfg["provider_settings"]["datetime_system_prompt"] = True
        cfg["platform_settings"]["segmented_reply"]["enable"] = True
        cfg["provider"][0]["modalities"] = ["text", "image", "tool_use"]
        cfg["provider"][0]["custom_extra_body"] = {"thinking": {"type": "disabled"}}
        (d / "cmd_config.json").write_text(json.dumps(cfg, ensure_ascii=False, indent=2),
                                           encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(d)
        self.assertFalse(bad, bad)
        for k in ("provider_settings.identifier", "provider_settings.datetime_system_prompt",
                  "platform_settings.segmented_reply.enable",
                  "provider.modalities", "provider.custom_extra_body.thinking"):
            self.assertIn(k, fixed)
        again, bad2 = configs.verify_wire_defaults(d)
        self.assertEqual(again, [])
        self.assertFalse(bad2)
        # Key / 地址 / 模型没被动
        after = json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))
        self.assertEqual(after["provider_sources"][0]["key"], ["sk-test"])
        self.assertEqual(after["provider"][0]["model"], cfg["provider"][0]["model"])


class PresetsTest(unittest.TestCase):
    def test_public_fields(self):
        pub = configs.ai_public()
        self.assertGreaterEqual(len(pub), 30)
        for p in pub:
            for k in ("id", "label", "base_url", "model", "need_key", "key_hint",
                      "help", "protocol", "region", "free", "group", "pull",
                      "vram", "tools", "vision", "note"):
                self.assertIn(k, p, (p.get("id"), k))
            self.assertIn(p["region"], ("cn", "overseas", "local"))
            self.assertIn(p["protocol"], ("openai", "anthropic"))
            # account = 订阅账号 OAuth 登录（不用 API Key，走本机桥接）
            self.assertIn(p["group"], ("service", "model", "server", "account"))
            self.assertIsInstance(p["tools"], bool)
            self.assertIsInstance(p["vision"], bool)
        ids = [p["id"] for p in pub]
        self.assertEqual(len(ids), len(set(ids)), "预设 id 不能重复")

    def test_local_model_presets(self):
        """7B 级本地模型：不用 Key / 不走代理 / 有拉取命令 / 标出工具能力。"""
        models = [p for p in configs.ai_public() if p["group"] == "model"]
        self.assertGreaterEqual(len(models), 8)
        for p in models:
            with self.subTest(pid=p["id"]):
                self.assertEqual(p["region"], "local")
                self.assertFalse(p["need_key"])
                self.assertEqual(p["base_url"], "http://127.0.0.1:11434/v1")
                self.assertTrue(p["pull"].startswith("ollama pull "), p["pull"])
                self.assertTrue(p["vram"])
                self.assertTrue(p["note"])
                self.assertTrue(p["model"])
        tools_ok = [p for p in models if p["tools"]]
        self.assertGreaterEqual(len(tools_ok), 5)
        ids = {p["id"] for p in models}
        for must in ("local_qwen3_8b", "local_qwen3_vl_8b", "local_qwen3_vl_8b_instruct",
                     "local_qwen25_7b", "local_glm4_9b", "local_llama31_8b",
                     "local_r1_distill7b", "local_qwen3_vl_4b_instruct",
                     "local_qwen3_4b_instruct", "local_qwen25_3b", "local_qwen3_0_6b"):
            self.assertIn(must, ids, must)
        # 所有新增小模型都必须走自动部署，且带显存档标记
        for p in models:
            self.assertIn(p["size_class"], ("standard", "small"))
        # 慎选的两个要明确说不适合陪聊 / 工具弱
        by_id = {p["id"]: p for p in models}
        self.assertFalse(by_id["local_r1_distill7b"]["tools"])
        self.assertIn("慎选", by_id["local_r1_distill7b"]["label"])
        # 视觉预设：自动勾看图、仍支持工具、pull 命令和显存建议齐全
        vl = by_id["local_qwen3_vl_8b"]
        self.assertTrue(vl["vision"])
        self.assertTrue(vl["tools"])
        self.assertIn("qwen3-vl:8b", vl["model"])
        self.assertTrue(vl["pull"].startswith("ollama pull "))
        self.assertIn("0.12.7", vl["note"])
        # 6 个视觉档：Qwen3-VL 8B / 8B-Instruct / 4B-Instruct / 2B-Instruct、
        # Qwen2.5-VL-3B、Gemma 3 4B（官方标 Text+Image，本轮修正）
        self.assertEqual(sum(1 for p in models if p["vision"]), 6)

    def test_local_servers_present(self):
        servers = [p for p in configs.ai_public()
                   if p["region"] == "local" and p["group"] != "model"]
        ids = {p["id"] for p in servers}
        for must in ("ollama", "lmstudio", "local_vllm", "local_llamacpp"):
            self.assertIn(must, ids, must)

    def test_apply_local_features_is_idempotent(self):
        import personalize
        with tempfile.TemporaryDirectory() as d:
            root = Path(d) / "pack"
            (root / "settings").mkdir(parents=True)
            src = (ROOT / "vendor" / "dafeiyu-config-pack" / "settings" /
                   "pack.json").read_text(encoding="utf-8")
            path = root / "settings" / "pack.json"
            path.write_text(src, encoding="utf-8")
            changed = personalize.apply_local_features(root, meme_llm=True)
            self.assertIn("meme_manager", changed)
            cfg = json.loads(path.read_text(encoding="utf-8"))
            meme = next(p for p in cfg["plugins"] if p["name"] == "meme_manager")
            self.assertTrue(meme["config"]["generation.emotion.llm.enabled"])
            # 幂等 + 可关掉
            self.assertEqual(personalize.apply_local_features(root, meme_llm=True), [])
            personalize.apply_local_features(root, meme_llm=False)
            cfg = json.loads(path.read_text(encoding="utf-8"))
            meme = next(p for p in cfg["plugins"] if p["name"] == "meme_manager")
            self.assertFalse(meme["config"]["generation.emotion.llm.enabled"])
            # 其它字段不动
            self.assertEqual(cfg["persona"]["id"], json.loads(src)["persona"]["id"])

    def test_free_overseas_defaults(self):
        p = {x["id"]: x for x in configs.ai_public()}
        self.assertIn("free", p["openrouter"]["model"])   # openrouter/free 自动免费路由
        self.assertTrue(p["groq"]["free"])
        self.assertTrue(p["gemini"]["free"])
        self.assertEqual(p["groq"]["region"], "overseas")
        self.assertEqual(p["ollama"]["region"], "local")
        self.assertEqual(p["deepseek"]["region"], "cn")
        for name in ("groq", "openrouter", "gemini", "cloudflare", "github_models",
                     "cerebras", "mistral", "together", "huggingface", "sambanova",
                     "deepinfra", "cohere"):
            self.assertIn(name, p, name)
            self.assertEqual(p[name]["region"], "overseas", name)

    def test_every_preset_normalizes(self):
        for p in configs.AI_PRESETS:
            if not p["base_url"]:
                continue
            with self.subTest(pid=p["id"]):
                ai = configs.normalize_ai(preset_id=p["id"])
                self.assertTrue(ai["base_url"].startswith("http"))


class CheckAiProxyTest(unittest.TestCase):
    def test_proxy_opener_replaces_default(self):
        op = checks._proxy_opener("http://127.0.0.1:10808", urllib.request.urlopen)
        self.assertIsNot(op, urllib.request.urlopen)
        self.assertIs(checks._proxy_opener("", urllib.request.urlopen),
                      urllib.request.urlopen)
        injected = lambda *a, **k: None
        self.assertIs(checks._proxy_opener("http://x", injected), injected)

    def test_empty_reply_is_rejected(self):
        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": ""}}]}).encode()

        def opener(req, timeout=40):
            return Resp()

        ok, msg = checks.check_ai(base_url="https://x.example/v1", model="m", key="k",
                                  opener=opener)
        self.assertFalse(ok)
        self.assertIn("正文是空的", msg)
        # 旧文案把「额度用完 / 换个模型名」当万能解释，已按实测分诊撤掉
        self.assertNotIn("免费额度已用完", msg)
        self.assertNotIn("换个模型名", msg)

    def test_normal_reply_passes(self):
        class Resp:
            status = 200

            def __enter__(self):
                return self

            def __exit__(self, *a):
                return False

            def read(self):
                return json.dumps({"choices": [{"message": {"content": "pong"}}]}).encode()

        def opener(req, timeout=40):
            return Resp()

        ok, msg = checks.check_ai(base_url="https://x.example/v1", model="m", key="k",
                                  opener=opener)
        self.assertTrue(ok, msg)


class NoPatchPluginsTest(unittest.TestCase):
    def test_pack_plugins_have_no_patches(self):
        banned = {"astrbot_plugin_dafeiyu_wirefix", "astrbot_plugin_dafeiyu_flatten",
                  "astrbot_plugin_dafeiyu_inbound", "astrbot_plugin_dafeiyu_ownerfix"}
        d = ROOT / "vendor" / "dafeiyu-config-pack" / "plugins"
        names = {p.name for p in d.iterdir() if p.is_dir()}
        self.assertFalse(names & banned, names & banned)

    def test_pack_json_matches_configs_defaults(self):
        pack = json.loads((ROOT / "vendor" / "dafeiyu-config-pack" / "settings" /
                           "pack.json").read_text(encoding="utf-8"))
        base = pack["base"]
        self.assertFalse(base["provider_settings.identifier"])
        self.assertFalse(base["provider_settings.datetime_system_prompt"])
        self.assertTrue(base["agent_runner.config.misc.sanitize_context_by_modalities"])
        self.assertFalse(base["platform_settings.segmented_reply.enable"])
        self.assertEqual(pack["chat_model"]["modalities"], [])
        self.assertEqual(pack["chat_model"]["custom_extra_body"], {})

    def test_installer_has_wire_step(self):
        src = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        tree = ast.parse(src)
        self.assertIn("def step_llm_wire_check", src)
        self.assertIn("def step_local_model", src)
        self.assertIn('"local_model"', src)
        self.assertIn('"llm_wire"', src)
        self.assertIn("ai_proxy=opt(st.data.get(\"ai_proxy\"))", src)
        self.assertIn("vision=bool(st.data.get(\"vision\", False))", src)

    def test_build_bans_patch_plugins(self):
        src = (ROOT / "build" / "build.py").read_text(encoding="utf-8")
        self.assertIn("BANNED_PATCH_PLUGINS", src)
        self.assertIn("astrbot_plugin_dafeiyu_wirefix", src)

    def test_server_threads_proxy(self):
        src = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        for k in ('"ai_proxy": data.get("ai_proxy") or ""',
                  "configs.normalize_proxy", "proxy=proxy",
                  'proxy=ai.get("ai_proxy", "")',
                  '"local_model", "ai_router", "llm_wire"',
                  '"meme_llm": bool(data.get("meme_llm", False))',
                  "meme_llm=meme_llm"):
            self.assertIn(k, src, k)
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("apply_local_features", ins)
        self.assertIn("meme_llm", ins)


if __name__ == "__main__":
    unittest.main()


class ThinkingGatewayWiringTest(unittest.TestCase):
    """server / installer 在 Linux 沙盒里导不进来（Win32 专有），用源码断言锁住接线。

    真机侧靠 README / 更新说明里的验收步骤覆盖；这里保证以后重构不会
    悄悄把「探测 → state → 写配置」这条链拆掉。
    """
    def _src(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_probe_to_config_chain_is_wired(self):
        checks_src = self._src("app/checks.py")
        cfg_src = self._src("app/configs.py")
        srv_src = self._src("app/server.py")
        ins_src = self._src("app/installer.py")
        self.assertIn("PROBE_MAX_TOKENS", checks_src)
        self.assertIn("def normalize_base_url", checks_src)
        self.assertIn("CERTIFICATE_VERIFY_FAILED", checks_src)
        self.assertIn("meta: dict | None = None", checks_src)
        self.assertIn("thinking=bool(ai_thinking)", cfg_src)
        self.assertIn("ai_thinking: bool = False", cfg_src)
        self.assertIn("thinking: bool = False", cfg_src)
        self.assertIn("def _remember_thinking", srv_src)
        self.assertIn('accepts_meta = "meta" in inspect.signature', srv_src)
        self.assertIn('self.state.data["ai_thinking"]', srv_src)
        self.assertIn("ai_thinking=bool(st.data.get", ins_src)
        self.assertIn("ai_thinking=bool(ctx.state.data.get", ins_src)

    def test_help_mentions_operator_gateway(self):
        js = self._src("app/web/app.js")
        self.assertIn("运营商 / 自建网关", js)
        self.assertIn("curl -k", js)


class InsecureTlsWiringTest(unittest.TestCase):
    """server / services / installer 在 Linux 导不进来，用源码断言锁住接线。

    重点：向导放行之后 AstrBot 运行时也必须信任那张证书，否则会出现
    「检查饭票过了、QQ 还是连不上」的半吊子修复。
    """
    def _src(self, rel):
        return (ROOT / rel).read_text(encoding="utf-8")

    def test_probe_to_runtime_chain(self):
        checks_src = self._src("app/checks.py")
        srv = self._src("app/server.py")
        ins = self._src("app/installer.py")
        svc = self._src("app/services.py")
        js = self._src("app/web/app.js")
        self.assertIn("def _network_error_message", checks_src)
        self.assertIn("底层原因", checks_src)
        self.assertIn("def fetch_server_cert_pem", checks_src)
        self.assertIn("insecure_tls: bool = False", checks_src)
        self.assertIn('"ai_insecure_tls": bool(data.get', srv)
        self.assertIn('kw["insecure_tls"] = insecure_tls', srv)
        self.assertIn("ai_insecure_tls=insecure_tls", srv)
        self.assertIn("fetch_server_cert_pem(base, proxy=proxy)", ins)
        self.assertIn("ca.write_text(pem, encoding=\"ascii\")", ins)
        self.assertIn("gateway_ca = self.root", svc)
        self.assertIn('env["SSL_CERT_FILE"] = str(layout.gateway_ca)', svc)
        self.assertIn("ai_insecure_tls", js)
        self.assertIn('id="ai_insecure_tls"', js)
        # 不能写成全局关校验
        self.assertNotIn("ssl._create_default_https_context", checks_src)

    def test_help_no_longer_says_we_never_skip_verification(self):
        js = self._src("app/web/app.js")
        self.assertNotIn("本包不会像", js)
        self.assertIn("不关闭全局校验", js)
        self.assertIn("不关闭全局证书校验", js)
        self.assertIn("报「连不上」怎么查", js)
