"""L3 智能额度路由回归：额度账本、错误分类、选择算法、协议转换、网关调度。

只测纯逻辑模块 + ai_router 的配置/调度（用 mock 顶掉 Windows 专有的 store），
不 inject 任何全局 ctypes / msvcrt 桩，避免污染其它测试模块。
"""
import io
import json
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import ai_router  # noqa: E402
import configs  # noqa: E402
import protocol_adapter  # noqa: E402
import quota_ledger as ql  # noqa: E402
import route_select  # noqa: E402

PORTS = {"dashboard": 6185, "onebot": 6199, "napcat_webui": 6099}
SECRETS = {"dashboard_password": "Aa1" + "x" * 17, "jwt_secret": "ab" * 16,
           "onebot_token": "tok", "napcat_webui_token": "web"}


def rt(rid, *, preset="gemini", model="gemini-2.5-flash", key="AIza-one",
       scope="per_model", vision=False, tools=True, context="1M", port=0):
    return {"id": rid, "label": f"备用 {rid}", "preset": preset,
            "base_url": f"https://{preset}.example.com/v1", "model": model,
            "provider": "openai", "type": "openai_chat_completion", "protocol": "openai",
            "proxy": "", "vision": vision, "tools": tools, "context": context,
            "quota_scope": scope, "reset_rule": "每日 UTC 00:00 重置",
            "account_tag": preset, "key": key}


def fresh_ledger():
    d = Path(tempfile.mkdtemp())
    return ql.Ledger(d / "ledger.json")


class ClassifyTest(unittest.TestCase):
    def test_success(self):
        self.assertEqual(ql.classify(200, {}, b'{"choices":[]}')[0], ql.SUCCESS)

    def test_short_rate_limit_does_not_exhaust(self):
        cls, msg, retry, _ = ql.classify(429, {"Retry-After": "20"}, b'{"error":{"message":"Too Many Requests"}}')
        self.assertEqual(cls, ql.RATE_LIMIT)
        self.assertAlmostEqual(retry, 20)

    def test_429_with_quota_words_is_exhausted(self):
        cls, _, _, _ = ql.classify(429, {}, b'{"error":{"message":"RESOURCE_EXHAUSTED quota exceeded"}}')
        self.assertEqual(cls, ql.EXHAUSTED_ERR)

    def test_429_without_retry_is_exhausted(self):
        self.assertEqual(ql.classify(429, {}, b'{}')[0], ql.EXHAUSTED_ERR)

    def test_gemini_retry_delay(self):
        cls, _, retry, _ = ql.classify(429, {}, b'{"error":{"details":[{"retryDelay":"37s"}]}}')
        self.assertEqual(cls, ql.RATE_LIMIT)
        self.assertAlmostEqual(retry, 37)

    def test_billing_and_config_are_terminal(self):
        self.assertEqual(ql.classify(402, {}, b'{"error":"insufficient_quota"}')[0], ql.BILLING)
        for code in (401, 403, 404):
            self.assertEqual(ql.classify(code, {}, b'{}')[0], ql.CONFIG)

    def test_5xx_is_transient(self):
        self.assertEqual(ql.classify(503, {}, b'{}')[0], ql.TRANSIENT)

    def test_context_is_context(self):
        self.assertEqual(ql.classify(400, {}, b'{"error":"maximum context length exceeded"}')[0],
                         ql.CONTEXT)

    def test_http_200_quota_body_is_silent_fail(self):
        self.assertEqual(ql.classify(200, {}, b'{"error":{"message":"quota exceeded"}}')[0],
                         ql.SILENT_FAIL)

    def test_reset_header_epoch_and_delta(self):
        _, _, _, reset = ql.classify(429, {"x-ratelimit-reset": "60"}, b'quota')
        self.assertGreater(reset, 0)
        _, _, _, reset2 = ql.classify(429, {"x-ratelimit-reset": "4102444800"}, b'quota')
        self.assertGreater(reset2, 1_000_000_000)

    def test_context_parser(self):
        self.assertEqual(ql.parse_context_tokens("1M"), 1_000_000)
        self.assertEqual(ql.parse_context_tokens("128K"), 128000)
        self.assertEqual(ql.parse_context_tokens("32768"), 32768)
        self.assertIsNone(ql.parse_context_tokens("随模型而异"))

    def test_reset_rule_pacific_is_conservative(self):
        import time
        now = 1_700_000_000
        t = ql.next_reset_from_rule({"reset_rule": "太平洋时间 00:00（项目级 RPD）"}, now)
        self.assertGreater(t, now)
        self.assertLessEqual(t, now + 86400 + 600)

    def test_one_time_grant_does_not_auto_reset(self):
        import time
        now = 1_700_000_000
        t = ql.next_reset_from_rule({"reset_rule": "一次性赠额 90 天有效，用完即止"}, now)
        self.assertGreaterEqual(t, now + 29 * 86400)


class LedgerTest(unittest.TestCase):
    def test_pool_key_per_model_and_shared(self):
        a = rt("r2", model="m1")
        b = rt("r3", model="m2", key=a["key"])
        c = rt("r4", model="m3", key="other-key")
        self.assertNotEqual(ql.pool_key(a), ql.pool_key(b))   # 各模型独立
        self.assertEqual(ql.pool_key(a), ql.pool_key(rt("r5", model="m1", key=a["key"])))
        self.assertNotEqual(ql.pool_key(a), ql.pool_key(c))
        g1 = rt("r2", preset="groq", scope="per_org", key="k1")
        g2 = rt("r3", preset="groq", model="other", scope="per_org", key="k2")
        self.assertEqual(ql.pool_key(g1), ql.pool_key(g2))   # 多建 Key 也不翻倍
        self.assertNotEqual(ql.key_fp("k1"), "k1")           # 日志里不出现明文

    def test_local_scope_never_blocked(self):
        r = rt("r2", scope="none")
        led = fresh_ledger()
        led.note_failure(r, ql.EXHAUSTED_ERR, message="x")
        self.assertTrue(led.available(r))

    def test_exhausted_marks_the_whole_pool(self):
        led = fresh_ledger()
        a, b = rt("r2", model="m1"), rt("r3", model="m2", key="AIza-one")
        # 同 Key 但 per_model → 不同池；改成 per_account 则共享
        a["quota_scope"] = b["quota_scope"] = "per_account"
        led.note_failure(a, ql.EXHAUSTED_ERR)
        self.assertFalse(led.available(a))
        self.assertFalse(led.available(b))
        self.assertEqual(led.pool(a)["state"], ql.EXHAUSTED)

    def test_short_rate_limit_auto_recovers(self):
        led = fresh_ledger()
        r = rt("r2")
        now = 1_700_000_000
        led.note_failure(r, ql.RATE_LIMIT, retry_after=20, now=now)
        self.assertFalse(led.available(r, now))
        self.assertTrue(led.available(r, now + 21))
        led.refresh_due([r], now + 21)
        self.assertEqual(led.pool(r)["state"], ql.ACTIVE)

    def test_exhausted_goes_to_probe_at_reset(self):
        led = fresh_ledger()
        r = rt("r2")
        now = 1_700_000_000
        led.note_failure(r, ql.EXHAUSTED_ERR, reset_at=now + 100, now=now)
        self.assertFalse(led.available(r, now))
        due, earliest = led.refresh_due([r], now + 101)
        self.assertEqual(led.pool(r)["state"], ql.PROBE)
        self.assertEqual([x["id"] for x in due], ["r2"])
        # reset_at 已过期，不再计入「最早恢复时间」；进入 PROBE 等探测即可
        self.assertEqual(earliest, 0)

    def test_probe_backoff_is_exponential_and_bounded(self):
        led = fresh_ledger()
        r = rt("r2")
        led.note_failure(r, ql.EXHAUSTED_ERR, reset_at=1)
        for _ in range(8):
            led.note_probe_result(r, False, message="still dead")
        self.assertLessEqual(led.pool(r)["probe_backoff"], 1800)
        led.note_probe_result(r, True)
        self.assertEqual(led.pool(r)["state"], ql.ACTIVE)
        self.assertEqual(led.pool(r)["probe_backoff"], 60)

    def test_config_error_is_dead_and_not_probed(self):
        led = fresh_ledger()
        r = rt("r2")
        led.note_failure(r, ql.CONFIG, message="401")
        self.assertFalse(led.available(r))
        due, _ = led.refresh_due([r], 1_700_000_000 + 10 ** 8)
        self.assertEqual(due, [])

    def test_success_records_remaining_headers(self):
        led = fresh_ledger()
        r = rt("r2")
        led.note_failure(r, ql.RATE_LIMIT, retry_after=1)
        led.note_success(r, {"x-ratelimit-remaining-requests": "42",
                             "x-ratelimit-limit-requests": "100"})
        p = led.pool(r)
        self.assertEqual((p["remaining"], p["limit"]), (42, 100))
        self.assertEqual(p["state"], ql.ACTIVE)

    def test_sticky_and_rotation_persist(self):
        led = fresh_ledger()
        led.set_sticky("s1", "r2")
        self.assertEqual(led.sticky("s1"), "r2")
        led.bump_rotation(rt("r2"))
        led2 = ql.Ledger(led.path)
        self.assertEqual(led2.sticky("s1"), "r2")
        self.assertEqual(led2.rotation(rt("r2")), 1)

    def test_summary_has_no_keys(self):
        led = fresh_ledger()
        led.note_failure(rt("r2", key="AIza-secret"), ql.EXHAUSTED_ERR)
        blob = json.dumps(led.summary([rt("r2", key="AIza-secret")]), ensure_ascii=False)
        self.assertNotIn("AIza-secret", blob)
        self.assertIn("EXHAUSTED", blob)


class SelectTest(unittest.TestCase):
    def body(self, *, images=False, tools=False, text="你好"):
        content = text
        msgs = [{"role": "system", "content": "你是小Q"}]
        if images:
            content = [{"type": "text", "text": text},
                       {"type": "image_url", "image_url": {"url": "https://x/a.png"}}]
        msgs.append({"role": "user", "content": content})
        b = {"model": "any", "messages": msgs}
        if tools:
            b["tools"] = [{"type": "function", "function": {"name": "send_meme"}}]
        return b

    def test_capability_detection(self):
        cap = route_select.capabilities_from_body(self.body(images=True, tools=True))
        self.assertTrue(cap["images"])
        self.assertTrue(cap["tools"])
        self.assertGreater(cap["approx_tokens"], 0)

    def test_vision_filter_never_downgrades(self):
        led = fresh_ledger()
        plain, vision = rt("r2", vision=False), rt("r3", vision=True, key="k2")
        got, diag = route_select.select([plain, vision], self.body(images=True), led, {})
        self.assertEqual(got["id"], "r3")
        self.assertEqual(diag["capabilities"]["images"], True)

    def test_tools_filter(self):
        led = fresh_ledger()
        weak = rt("r2", tools=False)
        got, _ = route_select.select([weak], self.body(tools=True), led, {})
        self.assertIsNone(got)

    def test_context_filter(self):
        led = fresh_ledger()
        small = rt("r2", context="8K")
        big = {"model": "any", "messages": [{"role": "user", "content": "x" * 40000}]}
        got, _ = route_select.select([small], big, led, {})
        self.assertIsNone(got)

    def test_sticky_wins_over_order(self):
        led = fresh_ledger()
        a, b = rt("r2"), rt("r3", key="k2")
        body = self.body()
        sid = route_select.session_id_from_body({}, body)
        led.set_sticky(sid, "r3")
        got, diag = route_select.select([a, b], body, led, {})
        self.assertEqual(got["id"], "r3")
        self.assertEqual(diag["reason"], "会话粘性")

    def test_user_order_respected_across_vendors(self):
        led = fresh_ledger()
        a = rt("r2", preset="gemini")
        b = rt("r3", preset="groq", key="k2", scope="per_org")
        got, _ = route_select.select([b, a], self.body(), led, {})
        self.assertEqual(got["id"], "r3")

    def test_rotation_spreads_same_pool(self):
        led = fresh_ledger()
        a = rt("r2", preset="gemini", model="m1", scope="per_account", key="K")
        b = rt("r3", preset="gemini", model="m2", scope="per_account", key="K")
        body = self.body()
        # 每次新会话清空粘性
        seen = set()
        for i in range(4):
            led.data["sessions"] = {}
            got, _ = route_select.select([a, b], body, led, {}, now=1000 + i)
            seen.add(got["id"])
        self.assertEqual(seen, {"r2", "r3"})

    def test_exclude_skips_tried_route(self):
        led = fresh_ledger()
        got, _ = route_select.select([rt("r2")], self.body(), led, {}, exclude={"r2"})
        self.assertIsNone(got)

    def test_session_id_stable_across_growing_history(self):
        b1 = self.body()
        b2 = json.loads(json.dumps(b1))
        b2["messages"].append({"role": "assistant", "content": "嗯"})
        self.assertEqual(route_select.session_id_from_body({}, b1),
                         route_select.session_id_from_body({}, b2))
        self.assertEqual(route_select.session_id_from_body({"X-Session-Id": "abc"}, b1),
                         "explicit:abc")


class ProtocolTest(unittest.TestCase):
    def test_openai_endpoint_and_headers(self):
        url, h, payload = protocol_adapter.build_request(rt("r2"), {"model": "old", "messages": []})
        self.assertTrue(url.endswith("/chat/completions"))
        self.assertEqual(h["Authorization"], "Bearer AIza-one")
        self.assertEqual(json.loads(payload)["model"], "gemini-2.5-flash")

    def test_anthropic_payload_conversion(self):
        r = rt("r2", preset="anthropic")
        r.update(protocol="anthropic", type="anthropic_chat_completion",
                 base_url="https://api.anthropic.com", model="claude-3-5-haiku-latest")
        body = {"model": "old", "max_tokens": 512, "messages": [
            {"role": "system", "content": "你是小Q"},
            {"role": "user", "content": [{"type": "text", "text": "hi"}]},
            {"role": "tool", "tool_call_id": "t1", "content": "done"}],
            "tools": [{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}]}
        url, h, payload = protocol_adapter.build_request(r, body)
        self.assertTrue(url.endswith("/v1/messages"))
        self.assertIn("x-api-key", h)
        self.assertNotIn("Authorization", h)
        p = json.loads(payload)
        self.assertEqual(p["system"], "你是小Q")
        self.assertEqual(p["max_tokens"], 512)
        self.assertEqual(p["tools"][0]["name"], "f")
        self.assertEqual(p["messages"][-1]["content"][0]["type"], "tool_result")

    def test_anthropic_response_to_openai(self):
        r = rt("r2", preset="anthropic")
        r.update(protocol="anthropic", model="claude-x")
        data = {"id": "msg_1", "stop_reason": "tool_use", "content": [
            {"type": "text", "text": "好"},
            {"type": "tool_use", "id": "t1", "name": "send_meme", "input": {"a": 1}}]}
        out = protocol_adapter.response_to_openai(r, data)
        self.assertEqual(out["object"], "chat.completion")
        self.assertEqual(out["choices"][0]["message"]["content"], "好")
        self.assertEqual(out["choices"][0]["finish_reason"], "tool_calls")
        self.assertEqual(json.loads(out["choices"][0]["message"]["tool_calls"][0]["function"]["arguments"]),
                         {"a": 1})

    def test_plain_text_array_is_flattened(self):
        r = rt("r2")
        _, _, payload = protocol_adapter.build_request(r, {"messages": [
            {"role": "user", "content": [{"type": "text", "text": "你好"}]}]})
        self.assertEqual(json.loads(payload)["messages"][0]["content"], "你好")

    def test_image_array_is_kept(self):
        r = rt("r2", vision=True)
        _, _, payload = protocol_adapter.build_request(r, {"messages": [
            {"role": "user", "content": [{"type": "text", "text": "看图"},
                                        {"type": "image_url", "image_url": {"url": "https://x/a.png"}}]}]})
        self.assertIsInstance(json.loads(payload)["messages"][0]["content"], list)

    def test_openai_stream_adapter(self):
        r = rt("r2")
        sse = ('data: {"choices":[{"delta":{"role":"assistant"}}]}\n\n'
               'data: {"choices":[{"delta":{"content":"你"}}]}\n\n'
               'data: {"choices":[{"delta":{},"finish_reason":"stop"}]}\n\n'
               'data: [DONE]\n\n').encode("utf-8")
        out = b"".join(protocol_adapter.adapt_stream(r, io.BytesIO(sse)))
        self.assertIn('"content":"你"'.encode("utf-8"), out)
        self.assertIn(b"[DONE]", out)

    def test_anthropic_stream_adapter(self):
        r = rt("r2", preset="anthropic")
        r.update(protocol="anthropic")
        sse = ('event: content_block_delta\ndata: {"delta":{"text":"你"}}\n\n'
               'event: content_block_delta\ndata: {"delta":{"text":"好"}}\n\n'
               'event: message_delta\ndata: {"delta":{"stop_reason":"end_turn"}}\n\n'
               'event: message_stop\ndata: {}\n\n').encode("utf-8")
        out = b"".join(protocol_adapter.adapt_stream(r, io.BytesIO(sse)))
        self.assertEqual(out.count(b"[DONE]"), 1)
        self.assertIn(b'"finish_reason":"stop"', out)

    def test_sse_quota_error_before_first_chunk_raises(self):
        r = rt("r2")
        sse = b'data: {"error":{"status":429,"message":"quota exceeded"}}\n\n'
        with self.assertRaises(ql.UpstreamFailure) as cm:
            list(protocol_adapter.adapt_stream(r, io.BytesIO(sse)))
        self.assertEqual(cm.exception.error_class, ql.EXHAUSTED_ERR)


class RouterConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_port_validation(self):
        self.assertEqual(ai_router.normalize_port(""), ai_router.DEFAULT_PORT)
        self.assertEqual(ai_router.normalize_port(9000), 9000)
        self.assertEqual(ai_router.normalize_port("http://127.0.0.1:9001"), 9001)
        for bad in ("80", "abc", "70000"):
            with self.subTest(bad=bad):
                with self.assertRaises(ValueError):
                    ai_router.normalize_port(bad)

    def test_config_defaults_off_and_roundtrip(self):
        self.assertFalse(ai_router.default_config()["enable"])
        cfg = {"enable": True, "port": 9001, "sticky_session": False,
               "max_upstream_attempts": 99, "probe_max_tokens": 999}
        ai_router.write_config(self.root, cfg)
        got = ai_router.load_config(self.root)
        self.assertTrue(got["enable"])
        self.assertEqual(got["port"], 9001)
        self.assertFalse(got["sticky_session"])
        self.assertEqual(got["max_upstream_attempts"], 20)
        self.assertEqual(got["probe_max_tokens"], 64)
        blob = (self.root / "ai_router" / "config.json").read_text(encoding="utf-8")
        self.assertNotIn("AIza", blob)

    def test_router_status_offline(self):
        r = ai_router.router_status(65534, timeout=0.01)
        self.assertTrue(r.get("offline"))

    def test_load_candidates_from_fake_state(self):
        fake_store = types.ModuleType("store")

        class FakeState:
            @classmethod
            def load(cls, root):
                return cls()

            data = {"ai_preset": "gemini", "ai_base_url": "https://generativelanguage.googleapis.com/v1beta/openai",
                    "ai_model": "gemini-4-hydrogen", "ai_provider": "openai",
                    "ai_type": "openai_chat_completion", "ai_protocol": "openai",
                    "ai_proxy": "", "vision": False,
                    "ai_routes": [{"id": "r2", "preset": "groq", "label": "Groq",
                                   "base_url": "https://api.groq.com/openai/v1",
                                   "model": "openai/gpt-oss-20b", "proxy": "", "vision": False,
                                   "quota_scope": "per_org", "reset_rule": "按组织每日"}]}
            secrets = {"deepseek": "AIza-primary", "route_r2": "gsk-two",
                       "bridge_api_key": "bridge-key"}

            def get_secret(self, name):
                return self.secrets.get(name, "")

        fake_store.State = FakeState
        with mock.patch.dict(sys.modules, {"store": fake_store}):
            out = ai_router.load_candidates(self.root)
        self.assertEqual([r["id"] for r in out], ["primary", "r2"])
        self.assertEqual(out[0]["key"], "AIza-primary")
        self.assertEqual(out[1]["key"], "gsk-two")
        self.assertTrue(all("tools" in r and "context" in r for r in out))

    def test_load_candidates_skips_self_loop(self):
        fake_store = types.ModuleType("store")

        class FakeState:
            @classmethod
            def load(cls, root):
                return cls()

            data = {"ai_preset": "custom", "ai_base_url": ai_router.base_url(),
                    "ai_model": "x", "ai_provider": "openai", "ai_type": "openai_chat_completion",
                    "ai_protocol": "openai", "ai_proxy": "", "vision": False, "ai_routes": []}
            secrets = {"deepseek": "k"}

            def get_secret(self, name):
                return self.secrets.get(name, "")

        fake_store.State = FakeState
        with mock.patch.dict(sys.modules, {"store": fake_store}):
            out = ai_router.load_candidates(self.root)
        self.assertEqual(out, [])

    def test_handle_chat_switches_after_exhaustion(self):
        router = ai_router.Router(self.root, 8318, ai_router.default_config())
        a = rt("r2", key="K1", scope="per_account")
        b = rt("r3", preset="groq", key="K2", scope="per_org")
        router.load_candidates = lambda: [a, b]
        router.refresh_due = lambda candidates: 0
        router.log = lambda *a, **k: None
        calls = []

        def fake_request(route, body, *, stream, timeout=None):
            calls.append(route["id"])
            if route["id"] == "r2":
                raise ql.UpstreamFailure(ql.EXHAUSTED_ERR, 429, "quota", body=b'quota')

            class Resp:
                headers = {"x-ratelimit-remaining-requests": "9"}
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self):
                    return json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
            return Resp()

        router.request = fake_request
        status, payload, _ = router.handle_chat({"model": "x", "messages": [{"role": "user", "content": "hi"}]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(payload["choices"][0]["message"]["content"], "ok")
        self.assertEqual(calls, ["r2", "r3"])
        self.assertEqual(router.ledger.pool(a)["state"], ql.EXHAUSTED)

    def test_handle_chat_short_rate_limit_retries_in_place(self):
        router = ai_router.Router(self.root, 8318, ai_router.default_config())
        a = rt("r2")
        router.load_candidates = lambda: [a]
        router.refresh_due = lambda candidates: 0
        router.log = lambda *a, **k: None
        calls = []

        def fake_request(route, body, *, stream, timeout=None):
            calls.append(route["id"])
            if len(calls) == 1:
                raise ql.UpstreamFailure(ql.RATE_LIMIT, 429, "slow down", retry_after=0.01)
            class Resp:
                headers = {}
                def __enter__(self): return self
                def __exit__(self, *a): return False
                def read(self):
                    return json.dumps({"choices": [{"message": {"content": "ok"}}]}).encode()
            return Resp()
        router.request = fake_request
        with mock.patch.object(ql.time, "sleep", lambda *a: None):
            status, payload, _ = router.handle_chat({"model": "x", "messages": [{"role": "user", "content": "hi"}]}, {})
        self.assertEqual(status, 200)
        self.assertEqual(calls, ["r2", "r2"])
        self.assertEqual(router.ledger.pool(a)["state"], ql.ACTIVE)

    def test_handle_chat_all_dead_reports_earliest(self):
        router = ai_router.Router(self.root, 8318, ai_router.default_config())
        a = rt("r2")
        router.load_candidates = lambda: [a]
        router.log = lambda *a, **k: None
        router.ledger.note_failure(a, ql.EXHAUSTED_ERR, reset_at=ql.time.time() + 3600)
        status, payload, _ = router.handle_chat({"model": "x", "messages": [{"role": "user", "content": "hi"}]}, {})
        self.assertEqual(status, 503)
        self.assertIn("额度", payload["error"]["message"])


class RouterChainConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.d = Path(self.tmp.name) / "astrbot" / "data"
        self.d.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, **kw):
        configs.write_astrbot_config(self.d, ports=PORTS, secrets=SECRETS,
                                     ai_key="sk-primary", ai_preset="gemini", **kw)
        return json.loads((self.d / "cmd_config.json").read_text(encoding="utf-8"))

    def test_router_mode_points_at_gateway_and_keeps_fail_open(self):
        c = self.write(ai_routes=[rt("r2", key="K2")], router_mode=True, router_port=9001)
        model = c["agent_runner"]["config"]["model"]
        self.assertEqual(model["provider_id"], configs.ROUTER_PROVIDER_ID)
        gw = next(p for p in c["provider"] if p["id"] == configs.ROUTER_PROVIDER_ID)
        self.assertEqual(gw["provider_source_id"], configs.ROUTER_SOURCE_ID)
        src = next(s for s in c["provider_sources"] if s["id"] == configs.ROUTER_SOURCE_ID)
        self.assertEqual(src["api_base"], "http://127.0.0.1:9001/v1")
        self.assertEqual(src["proxy"], "")
        # 主 provider 与备用都在 fallback 里，网关挂了 AstrBot 仍能直连
        self.assertIn(configs.CHAT_PROVIDER_ID, model["fallback_provider_ids"])
        self.assertEqual(len(model["fallback_provider_ids"]), 2)

    def test_switching_back_to_l1_removes_gateway_entries(self):
        self.write(ai_routes=[rt("r2", key="K2")], router_mode=True)
        c = self.write(ai_routes=[rt("r2", key="K2")], router_mode=False)
        model = c["agent_runner"]["config"]["model"]
        self.assertEqual(model["provider_id"], configs.CHAT_PROVIDER_ID)
        self.assertFalse(any(p["id"] == configs.ROUTER_PROVIDER_ID for p in c["provider"]))
        self.assertFalse(any(s["id"] == configs.ROUTER_SOURCE_ID for s in c["provider_sources"]))
        self.assertEqual(len(model["fallback_provider_ids"]), 1)

    def test_verify_repairs_router_provider_id(self):
        routes = [rt("r2", key="K2")]
        c = self.write(ai_routes=routes, router_mode=True)
        c["agent_runner"]["config"]["model"]["provider_id"] = configs.CHAT_PROVIDER_ID
        (self.d / "cmd_config.json").write_text(json.dumps(c), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.d, ai_routes=routes, router_mode=True)
        self.assertFalse(bad, bad)
        self.assertIn("agent_runner.config.model.provider_id", fixed)
        again, bad2 = configs.verify_wire_defaults(self.d, ai_routes=routes, router_mode=True)
        self.assertEqual(again, [])
        self.assertFalse(bad2)


if __name__ == "__main__":
    unittest.main()
