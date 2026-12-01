"""L1「多模型自动切换」回归：数据结构与 AstrBot 回退链生成。

只测 configs / ai_catalog / ai_routes，不 import server / installer / services
（它们依赖 Windows msvcrt + ctypes.WinDLL）。向导落盘的集成测试在
tests/test_z_ai_routes_server.py，放在最后加载以免污染其它测试模块的桩。

覆盖用户点名的三个场景：
  1) 一个 Key 调多种模型、每种模型额度分开算（同 source + 多 provider）
  2) 同厂商多模型排队
  3) 一个厂商用完自动换另一个厂商（多 source + 有序 fallback）
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import ai_routes  # noqa: E402
import configs  # noqa: E402

SECRETS = {"dashboard_password": "Aa1" + "x" * 17,
           "jwt_secret": "ab" * 16,
           "onebot_token": "tok",
           "napcat_webui_token": "web"}
PORTS = {"dashboard": 6185, "onebot": 6199, "napcat_webui": 6099}


def route(rid, *, preset="gemini", base_url="https://generativelanguage.googleapis.com/v1beta/openai",
          model="gemini-2.5-flash", key="AIza-one", proxy="", vision=False):
    return {"id": rid, "preset": preset, "label": f"备用 {rid}",
            "base_url": base_url, "model": model, "key": key,
            "proxy": proxy, "vision": vision}


def write(d, routes, **kw):
    configs.write_astrbot_config(d, ports=PORTS, secrets=SECRETS,
                                 ai_key="sk-primary", ai_preset="gemini",
                                 ai_routes=routes, **kw)
    return json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))


class RouteNormalizeTest(unittest.TestCase):
    def test_empty_and_none(self):
        self.assertEqual(ai_routes.normalize_routes(None), [])
        self.assertEqual(ai_routes.normalize_routes([]), [])

    def test_too_many_routes_rejected(self):
        raw = [route(f"r{i + 2}") for i in range(ai_routes.MAX_ROUTES + 1)]
        with self.assertRaisesRegex(ai_routes.RouteError, "最多"):
            ai_routes.normalize_routes(raw)

    def test_bad_address_or_model_rejected(self):
        for bad in (route("r2", base_url="not-a-url"), route("r2", model="")):
            with self.subTest(bad=bad):
                with self.assertRaises(ai_routes.RouteError):
                    ai_routes.normalize_routes([bad])

    def test_account_preset_and_disabled_and_local_model_rejected(self):
        for pid in ("account_gemini", "github_models", "local_qwen3_8b"):
            with self.subTest(pid=pid):
                with self.assertRaises(ai_routes.RouteError):
                    ai_routes.normalize_routes([route("r2", preset=pid)])

    def test_protocol_fields_come_from_preset_not_from_client(self):
        raw = route("r2")
        raw.update(ai_provider="evil", ai_type="evil", ai_protocol="evil")
        out = ai_routes.normalize_routes([raw])[0]
        p = configs.preset("gemini")
        self.assertEqual((out["provider"], out["type"], out["protocol"]),
                         (p["provider"], p["type"], p["protocol"]))

    def test_same_preset_different_model_is_allowed(self):
        """用户点名的场景：一个 Key 多种模型，各自独立额度。"""
        out = ai_routes.normalize_routes([
            route("r2", model="gemini-2.5-flash"),
            route("r3", model="gemini-2.5-flash-lite"),
        ])
        self.assertEqual([r["model"] for r in out],
                         ["gemini-2.5-flash", "gemini-2.5-flash-lite"])
        self.assertEqual([r["quota_scope"] for r in out], ["per_model", "per_model"])
        self.assertTrue(all(r["reset_rule"] for r in out))

    def test_local_url_forces_direct_and_needs_no_key(self):
        out = ai_routes.normalize_routes([
            route("r2", base_url="http://127.0.0.1:11434/v1", model="qwen2.5:7b",
                  key="", proxy="10808")])[0]
        self.assertEqual(out["proxy"], "")
        self.assertEqual(out["key"], "ollama")

    def test_local_bridge_reuses_bridge_api_key(self):
        out = ai_routes.normalize_routes([
            route("r2", base_url="http://127.0.0.1:8317/v1", model="gpt-5", key="")],
            bridge_api_key="bridge-secret")[0]
        self.assertEqual(out["key"], "bridge-secret")

    def test_blank_key_reuses_saved_secret(self):
        out = ai_routes.normalize_routes(
            [route("r2", key="")],
            saved_keys=lambda name: {"route_r2": "stored-key"}.get(name, ""))[0]
        self.assertEqual(out["key"], "stored-key")

    def test_missing_key_is_an_error(self):
        with self.assertRaisesRegex(ai_routes.RouteError, "需要填 API Key"):
            ai_routes.normalize_routes([route("r2", key="")])

    def test_vendor_change_never_reuses_the_old_key(self):
        """改设置时把备用从 Gemini 换成 Groq，旧 Key 绝不能被捞回来用。"""
        existing = [{"id": "r2", "preset": "gemini", "model": "gemini-2.5-flash"}]
        raw = route("r2", preset="groq", base_url="https://api.groq.com/openai/v1",
                    model="openai/gpt-oss-20b", key="")
        with self.assertRaisesRegex(ai_routes.RouteError, "换了服务商"):
            ai_routes.normalize_routes([raw], existing=existing,
                                       saved_keys=lambda name: "AIza-old")

    def test_vendor_change_with_new_key_is_fine(self):
        existing = [{"id": "r2", "preset": "gemini", "model": "gemini-2.5-flash"}]
        raw = route("r2", preset="groq", base_url="https://api.groq.com/openai/v1",
                    model="openai/gpt-oss-20b", key="gsk-new")
        out = ai_routes.normalize_routes([raw], existing=existing,
                                         saved_keys=lambda name: "AIza-old")[0]
        self.assertEqual(out["key"], "gsk-new")

    def test_unreadable_saved_key_has_actionable_hint(self):
        def broken(name):
            raise ValueError("DPAPI failed")
        with self.assertRaisesRegex(ai_routes.RouteError, "无法解密"):
            ai_routes.normalize_routes([route("r2", key="")], saved_keys=broken)

    def test_vision_defaults_to_preset_metadata(self):
        out = ai_routes.normalize_routes([route("r2", preset="zhipu_vl")])[0]
        self.assertTrue(out["vision"])

    def test_duplicate_id_and_bad_id_rejected(self):
        with self.assertRaisesRegex(ai_routes.RouteError, "重复"):
            ai_routes.normalize_routes([route("r2"), route("r2")])
        with self.assertRaisesRegex(ai_routes.RouteError, "不合法"):
            ai_routes.normalize_routes([route("../evil")])

    def test_ids_are_generated_when_missing(self):
        out = ai_routes.normalize_routes([{"preset": "gemini", "key": "k",
                                           "base_url": "https://example.com/v1",
                                           "model": "m"}])
        self.assertEqual(out[0]["id"], "r2")

    def test_take_secrets_strips_plaintext(self):
        routes = ai_routes.normalize_routes([route("r2"), route("r3", key="AIza-two")])
        pairs = ai_routes.take_secrets(routes)
        self.assertEqual(pairs, [("route_r2", "AIza-one"), ("route_r3", "AIza-two")])
        self.assertFalse(any("key" in r for r in routes))
        self.assertNotIn("AIza-one", json.dumps(routes, ensure_ascii=False))

    def test_public_routes_never_leaks_keys(self):
        routes = ai_routes.normalize_routes([route("r2")])
        pub = ai_routes.public_routes(routes, saved={"route_r2"})
        self.assertTrue(pub[0]["key_saved"])
        self.assertNotIn("key", pub[0])
        self.assertNotIn("AIza-one", json.dumps(pub, ensure_ascii=False))

    def test_log_line_has_no_key(self):
        r = ai_routes.normalize_routes([route("r2")])[0]
        line = ai_routes.log_line(r)
        self.assertNotIn("AIza-one", line)
        self.assertIn("scope=per_model", line)


class ConfigChainTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name) / "astrbot" / "data"
        self.d.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def test_no_routes_is_exactly_the_old_shape(self):
        c = write(self.d, None)
        self.assertEqual(len(c["provider_sources"]), 1)
        self.assertEqual(len(c["provider"]), 1)
        self.assertEqual(c["provider_sources"][0]["id"], configs.SOURCE_ID)
        self.assertEqual(c["provider"][0]["id"], configs.CHAT_PROVIDER_ID)
        self.assertEqual(c["provider"][0]["provider_source_id"], configs.SOURCE_ID)
        self.assertEqual(c["agent_runner"]["config"]["model"]["provider_id"],
                         configs.CHAT_PROVIDER_ID)
        self.assertEqual(c["agent_runner"]["config"]["model"]["fallback_provider_ids"], [])

    def test_one_key_multiple_models_share_one_source(self):
        """一个 Gemini Key 跑多种模型：1 个 source + 3 个 provider。"""
        c = write(self.d, [route("r2", model="gemini-2.5-flash", key="sk-primary"),
                           route("r3", model="gemini-2.5-flash-lite", key="sk-primary")])
        self.assertEqual(len(c["provider_sources"]), 1)
        self.assertEqual(c["provider_sources"][0]["id"], configs.SOURCE_ID)
        self.assertEqual(c["provider_sources"][0]["key"], ["sk-primary"])
        self.assertEqual(len(c["provider"]), 3)
        self.assertEqual([p["model"] for p in c["provider"]],
                         ["gemini-4-hydrogen", "gemini-2.5-flash", "gemini-2.5-flash-lite"])
        self.assertEqual(len(c["agent_runner"]["config"]["model"]["fallback_provider_ids"]), 2)
        self.assertTrue(all(p["provider_source_id"] == configs.SOURCE_ID
                            for p in c["provider"]))

    def test_cross_vendor_creates_separate_sources(self):
        """一家用完自动换另一家：各自的 base_url / Key / 代理独立。"""
        c = write(self.d, [
            route("r2", key="AIza-one"),
            route("r3", preset="groq", base_url="https://api.groq.com/openai/v1",
                  model="openai/gpt-oss-20b", key="gsk-two", proxy="10808"),
        ])
        self.assertEqual(len(c["provider_sources"]), 3)
        self.assertEqual(len(c["provider"]), 3)
        groq = next(s for s in c["provider_sources"] if "groq" in s["api_base"])
        self.assertEqual(groq["key"], ["gsk-two"])
        self.assertEqual(groq["proxy"], "http://127.0.0.1:10808")
        self.assertEqual(len(c["agent_runner"]["config"]["model"]["fallback_provider_ids"]), 2)

    def test_fallback_order_matches_user_order(self):
        c = write(self.d, [route("r2", model="m2", key="k2"),
                           route("r3", model="m3", key="k3")])
        ids = c["agent_runner"]["config"]["model"]["fallback_provider_ids"]
        self.assertEqual(ids, [configs.route_provider_id("r2", "m2"),
                               configs.route_provider_id("r3", "m3")])

    def test_each_provider_has_its_own_capabilities(self):
        c = write(self.d, [
            route("r2", model="glm-4.6v-flash", key="k2", vision=True),
            route("r3", base_url="http://127.0.0.1:11434/v1",
                  model="qwen3:8b", key="ollama"),
        ])
        by_id = {p["id"]: p for p in c["provider"]}
        self.assertEqual(by_id[configs.CHAT_PROVIDER_ID]["modalities"], [])
        vision = by_id[configs.route_provider_id("r2", "glm-4.6v-flash")]
        self.assertEqual(vision["modalities"], ["text", "image", "tool_use"])
        local = by_id[configs.route_provider_id("r3", "qwen3:8b")]
        src = next(s for s in c["provider_sources"] if s["id"] == local["provider_source_id"])
        self.assertEqual(src["proxy"], "")   # 本机地址不会被代理劫走
        self.assertEqual(vision["custom_extra_body"], {})

    def test_local_thinking_model_gets_its_own_max_tokens(self):
        c = write(self.d, [route("r2", base_url="http://127.0.0.1:11434/v1",
                                 model="qwen3:8b", key="ollama")])
        by_id = {p["id"]: p for p in c["provider"]}
        main = by_id[configs.CHAT_PROVIDER_ID]
        local = by_id[configs.route_provider_id("r2", "qwen3:8b")]
        self.assertEqual(main.get("custom_extra_body"), {})
        self.assertEqual(local["custom_extra_body"], {"max_tokens": configs.LOCAL_THINKING_MAX_TOKENS})

    def test_deleting_routes_cleans_up_stale_entries(self):
        write(self.d, [route("r2", model="m2", key="k2"),
                       route("r3", model="m3", key="k3")])
        c = write(self.d, [route("r2", model="m2", key="k2")])
        self.assertEqual(len(c["provider"]), 2)
        self.assertFalse(any(p["id"] == configs.route_provider_id("r3", "m3")
                             for p in c["provider"]))
        self.assertEqual(len(c["agent_runner"]["config"]["model"]["fallback_provider_ids"]), 1)

    def test_rewrite_is_idempotent(self):
        routes = [route("r2", key="k2"), route("r3", key="k3")]
        first = write(self.d, routes)
        second = write(self.d, routes)
        self.assertEqual(len(first["provider_sources"]), len(second["provider_sources"]))
        self.assertEqual(len(first["provider"]), len(second["provider"]))
        self.assertEqual(first["agent_runner"]["config"]["model"]["fallback_provider_ids"],
                         second["agent_runner"]["config"]["model"]["fallback_provider_ids"])

    def test_user_created_provider_is_preserved(self):
        p = self.d / "cmd_config.json"
        c = json.loads(p.read_text(encoding="utf-8")) if p.exists() else {}
        c["provider"] = [{"id": "mine", "model": "x"}]
        p.write_text(json.dumps(c), encoding="utf-8")
        out = write(self.d, [route("r2", key="k2")])
        self.assertIn("mine", [x["id"] for x in out["provider"]])

    def test_verify_wire_defaults_repairs_fallback_chain(self):
        routes = ai_routes.normalize_routes([route("r2", key="k2")])
        ai_routes.take_secrets(routes)
        c = write(self.d, routes)
        c["agent_runner"]["config"]["model"]["fallback_provider_ids"] = []
        (self.d / "cmd_config.json").write_text(json.dumps(c), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.d, ai_routes=routes)
        self.assertFalse(bad, bad)
        self.assertIn("agent_runner.config.model.fallback_provider_ids", fixed)
        again, bad2 = configs.verify_wire_defaults(self.d, ai_routes=routes)
        self.assertEqual(again, [])
        self.assertFalse(bad2)

    def test_verify_fixes_each_route_modalities_independently(self):
        routes = ai_routes.normalize_routes([route("r2", key="k2", vision=True)])
        ai_routes.take_secrets(routes)
        c = write(self.d, routes)
        for p in c["provider"]:
            p["modalities"] = ["text"]
        (self.d / "cmd_config.json").write_text(json.dumps(c), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.d, ai_routes=routes)
        self.assertFalse(bad, bad)
        self.assertIn("provider.modalities", fixed)
        after = json.loads((self.d / "cmd_config.json").read_text(encoding="utf-8"))
        by_id = {p["id"]: p["modalities"] for p in after["provider"]}
        self.assertEqual(by_id[configs.CHAT_PROVIDER_ID], [])
        self.assertEqual(by_id[configs.route_provider_id("r2", "gemini-2.5-flash")],
                         ["text", "image", "tool_use"])

    def test_verify_without_routes_leaves_chain_alone(self):
        """旧调用方不传 ai_routes 时行为完全不变。"""
        c = write(self.d, [route("r2", key="k2")])
        fallback = c["agent_runner"]["config"]["model"]["fallback_provider_ids"]
        fixed, bad = configs.verify_wire_defaults(self.d)
        self.assertFalse(bad, bad)
        after = json.loads((self.d / "cmd_config.json").read_text(encoding="utf-8"))
        self.assertEqual(after["agent_runner"]["config"]["model"]["fallback_provider_ids"], fallback)


if __name__ == "__main__":
    unittest.main()
