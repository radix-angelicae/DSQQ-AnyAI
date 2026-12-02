import io
import json
import ssl
import socket
import tempfile
import unittest
import urllib.error
from pathlib import Path

import checks


def fake_opener(status, body):
    """返回一个替身 urlopen：成功时给 body，status>=400 时抛 HTTPError。"""
    calls = []

    def opener(req, timeout=None):
        calls.append(req)
        data = json.dumps(body).encode() if not isinstance(body, bytes) else body
        if status >= 400:
            raise urllib.error.HTTPError(req.full_url, status, "err", {}, io.BytesIO(data))
        return _Resp(data, status)

    opener.calls = calls
    return opener


class _Resp(io.BytesIO):
    def __init__(self, data, status):
        super().__init__(data)
        self.status = status

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


def raising_opener(req, timeout=None):
    raise urllib.error.URLError("no route")


class PathTest(unittest.TestCase):
    def test_path_rules(self):
        self.assertIsNotNone(checks.check_install_path("D:\\QQBotAI"))
        self.assertIsNotNone(checks.check_install_path("D:\\Da Fei"))
        self.assertIsNotNone(checks.check_install_path("relative\\dir"))
        self.assertIsNotNone(checks.check_install_path(""))
        with tempfile.TemporaryDirectory() as d:
            target = Path(d) / "QQBotAI"
            if str(target).isascii() and " " not in str(target):
                self.assertIsNone(checks.check_install_path(str(target), min_free_gb=0))

    def test_nonempty_foreign_dir_rejected(self):
        with tempfile.TemporaryDirectory() as d:
            (Path(d) / "x.txt").write_text("x")
            if str(d).isascii() and " " not in str(d):
                self.assertIn("已经有", checks.check_install_path(d, min_free_gb=0))
                (Path(d) / "state.json").write_text("{}")
                self.assertIsNone(checks.check_install_path(d, min_free_gb=0))

    def test_disk_space(self):
        with tempfile.TemporaryDirectory() as d:
            if str(d).isascii() and " " not in str(d):
                self.assertIn("空间", checks.check_install_path(str(Path(d) / "a"), min_free_gb=10**9))

    def test_existing_install_with_missing_state_can_reach_recovery(self):
        with tempfile.TemporaryDirectory() as d:
            root = Path(d)
            backup = root / 'state.json.bak'
            backup.write_text('{}', encoding='utf-8')
            self.assertIsNone(checks.check_install_path(d, min_free_gb=0))
            backup.unlink()
            config = root / 'astrbot' / 'data' / 'cmd_config.json'
            config.parent.mkdir(parents=True)
            config.write_text('{}', encoding='utf-8')
            self.assertIsNone(checks.check_install_path(d, min_free_gb=0))


class PortTest(unittest.TestCase):
    def test_free_port_skips_busy(self):
        s = socket.socket()
        s.bind(("127.0.0.1", 0))
        s.listen()
        busy = s.getsockname()[1]
        try:
            port = checks.free_port(busy)
            self.assertNotEqual(port, busy)
            t = socket.socket()
            t.bind(("127.0.0.1", port))
            t.close()
        finally:
            s.close()


class KeyTest(unittest.TestCase):
    def test_deepseek_ok(self):
        op = fake_opener(200, {"is_available": True, "balance_infos": [{"currency": "CNY", "total_balance": "9.50"}]})
        ok, msg = checks.check_deepseek("sk-x", opener=op)
        self.assertTrue(ok)
        self.assertIn("9.50", msg)
        self.assertEqual(op.calls[0].get_header("Authorization"), "Bearer sk-x")

    def test_deepseek_invalid_key(self):
        ok, msg = checks.check_deepseek("sk-x", opener=fake_opener(401, {"error": {}}))
        self.assertFalse(ok)
        self.assertIn("key 不对", msg)

    def test_deepseek_no_balance(self):
        ok, msg = checks.check_deepseek("sk-x", opener=fake_opener(200, {"is_available": False, "balance_infos": []}))
        self.assertFalse(ok)
        self.assertIn("充值", msg)

    def test_siliconflow(self):
        self.assertTrue(checks.check_siliconflow("k", opener=fake_opener(200, {"data": [{"embedding": [0.1]}]}))[0])
        ok, msg = checks.check_siliconflow("k", opener=fake_opener(401, {"message": "Invalid token"}))
        self.assertFalse(ok)
        self.assertIn("key 不对", msg)

    def test_doubao_ok_returns_audio(self):
        op = fake_opener(200, {"audio": "QUJD", "subtitle": {"text": "你好呀"}})
        ok, msg, audio = checks.check_doubao("app", "tok", opener=op)
        self.assertTrue(ok)
        self.assertEqual(audio, "QUJD")
        self.assertEqual(op.calls[0].get_header("X-api-app-id"), "app")
        self.assertEqual(op.calls[0].get_header("X-api-resource-id"), "seed-audio-1.0")

    def test_doubao_not_granted(self):
        ok, msg, _ = checks.check_doubao("a", "t", opener=fake_opener(403, {"code": 45000030, "message": "requested resource not granted"}))
        self.assertFalse(ok)
        self.assertIn("试用", msg)

    def test_doubao_bad_credentials(self):
        ok, msg, _ = checks.check_doubao("a", "t", opener=fake_opener(401, {"message": "invalid auth"}))
        self.assertFalse(ok)
        self.assertIn("APP ID 或 Access Token 不对", msg)

    def test_network_error(self):
        ok, msg = checks.check_deepseek("sk", opener=raising_opener)
        self.assertFalse(ok)
        self.assertIn("连不上", msg)
        self.assertFalse(checks.check_doubao("a", "t", opener=raising_opener)[0])


class AnyAITest(unittest.TestCase):
    def test_openai_compatible_ok(self):
        op = fake_opener(200, {"choices": [{"message": {"content": "pong"}}]})
        ok, msg = checks.check_ai("https://example.com/v1", "my-model", "sk-x", opener=op)
        self.assertTrue(ok)
        self.assertIn("my-model", msg)
        self.assertTrue(op.calls[0].full_url.endswith("/chat/completions"))
        self.assertEqual(op.calls[0].get_header("Authorization"), "Bearer sk-x")
        body = json.loads(op.calls[0].data.decode())
        self.assertEqual(body["model"], "my-model")
        # 只设上限、不是实际消耗；必须容得下「思考 + 正文」，否则推理型模型
        # 会被截在思考开头、content 为空，误报「接口没返回内容」。
        self.assertEqual(body["max_tokens"], checks.PROBE_MAX_TOKENS)
        self.assertGreaterEqual(body["max_tokens"], 1024)

    def test_local_service_without_key(self):
        op = fake_opener(200, {"choices": [{"message": {"content": "pong"}}]})
        ok, _ = checks.check_ai("http://127.0.0.1:11434/v1", "qwen2.5:7b", "", opener=op)
        self.assertTrue(ok)
        self.assertIsNone(op.calls[0].get_header("Authorization"))

    def test_vision_uses_content_array(self):
        op = fake_opener(200, {"choices": [{"message": {"content": "pong"}}]})
        ok, _ = checks.check_ai("http://127.0.0.1:11434/v1", "qwen3-vl:8b", "",
                                vision=True, opener=op)
        self.assertTrue(ok)
        body = json.loads(op.calls[0].data.decode())
        self.assertIsInstance(body["messages"][0]["content"], list)
        self.assertEqual(body["messages"][0]["content"][0]["type"], "text")

    def test_default_still_uses_plain_string(self):
        op = fake_opener(200, {"choices": [{"message": {"content": "pong"}}]})
        ok, _ = checks.check_ai("http://127.0.0.1:11434/v1", "qwen3:8b", "", opener=op)
        self.assertTrue(ok)
        body = json.loads(op.calls[0].data.decode())
        self.assertEqual(body["messages"][0]["content"], "ping")

    def test_anthropic_protocol(self):
        op = fake_opener(200, {"content": [{"text": "pong"}]})
        ok, _ = checks.check_ai("https://api.anthropic.com", "claude-3-5-haiku-latest",
                                "sk-ant-x", protocol="anthropic", opener=op)
        self.assertTrue(ok)
        self.assertTrue(op.calls[0].full_url.endswith("/v1/messages"))
        self.assertEqual(op.calls[0].get_header("X-api-key"), "sk-ant-x")

    def test_error_codes_are_human(self):
        cases = [(401, "Key 不对"), (403, "Key 不对"), (404, "404"), (429, "额度")]
        for status, word in cases:
            with self.subTest(status=status):
                ok, msg = checks.check_ai("https://x.com/v1", "m", "k", opener=fake_opener(status, {}))
                self.assertFalse(ok)
                self.assertIn(word, msg)

    def test_bad_base_url_and_network(self):
        ok, msg = checks.check_ai("not-a-url", "m", "k", opener=fake_opener(200, {}))
        self.assertFalse(ok)
        self.assertIn("http", msg)
        ok, msg = checks.check_ai("https://x.com/v1", "m", "k", opener=raising_opener)
        self.assertFalse(ok)
        self.assertIn("连不上", msg)




class OperatorThinkingGatewayTest(unittest.TestCase):
    """运营商 / 自建 vLLM 的推理型接口：curl 能通，向导曾误报「没返回内容」。

    真因是探测请求硬编码 max_tokens=8，思考型模型把 8 个 token 全写进
    reasoning 就被截断，message.content 还是空的；curl 不带 max_tokens 所以正常。
    """
    BASE = "https://aigw-gzgy2.cucloud.cn:8443/v1"

    def test_operator_thinking_gateway_passes_and_reports_thinking(self):
        payload = {
            "choices": [{"finish_reason": "stop", "index": 0, "logprobs": None,
                         "message": {"content": "我是DeepSeek，由深度求索公司创造的AI助手……",
                                     "reasoning": "好的，用户让我用一句话介绍自己。这是一个非常简单的请求……",
                                     "role": "assistant"},
                         "stop_reason": None}],
            "created": 1796142708, "id": "chatcmpl-xxx", "model": "DeepSeek-V4-Flash",
            "object": "chat.completion", "service_tier": None,
            "system_fingerprint": "vllm-0.26.0-dp16", "usage": {
                "completion_tokens": 164, "prompt_tokens": 8, "total_tokens": 172}}
        op = fake_opener(200, payload)
        meta: dict = {}
        ok, msg = checks.check_ai(self.BASE, "DeepSeek-V4-Flash", "sk-x",
                                  opener=op, meta=meta)
        self.assertTrue(ok, msg)
        self.assertIn("已应答", msg)
        self.assertTrue(meta.get("thinking"), "带 reasoning 字段要回填给写配置用")
        self.assertFalse(meta.get("reply_empty"))
        self.assertEqual(meta.get("finish_reason"), "stop")
        body = json.loads(op.calls[0].data.decode())
        self.assertEqual(body["max_tokens"], checks.PROBE_MAX_TOKENS)
        self.assertGreaterEqual(body["max_tokens"], 1024)
        self.assertTrue(op.calls[0].full_url.endswith("/v1/chat/completions"))

    def test_truncated_thinking_gets_precise_error(self):
        payload = {"choices": [{"finish_reason": "length",
                               "message": {"content": "",
                                           "reasoning": "好的，用户让我用一句话介绍自己……"}}]}
        ok, msg = checks.check_ai(self.BASE, "DeepSeek-V4-Flash", "sk-x",
                                  opener=fake_opener(200, payload))
        self.assertFalse(ok)
        self.assertIn("思考型", msg)
        self.assertIn("finish_reason=length", msg)
        self.assertNotIn("免费额度已用完", msg)
        self.assertNotIn("换个模型名", msg)

    def test_split_reasoning_field_gets_precise_error(self):
        """Ollama 那种 content 恒空、思考放 reasoning 的字段分离型。"""
        payload = {"choices": [{"finish_reason": "stop",
                               "message": {"content": "", "reasoning": "……想完了"}}]}
        ok, msg = checks.check_ai("http://127.0.0.1:11434/v1", "qwen3:8b", "",
                                  opener=fake_opener(200, payload))
        self.assertFalse(ok)
        self.assertIn("非标准字段", msg)
        self.assertIn("AstrBot 只读 content", msg)

    def test_plain_empty_reply_no_longer_blames_quota(self):
        ok, msg = checks.check_ai(self.BASE, "m", "k",
                                  opener=fake_opener(200, {"choices": [{"message": {"content": ""}}]}))
        self.assertFalse(ok)
        self.assertIn("正文是空的", msg)
        self.assertNotIn("免费额度已用完", msg)
        self.assertNotIn("换个模型名", msg)

    def test_full_curl_url_is_normalized(self):
        op = fake_opener(200, {"choices": [{"message": {"content": "pong"}}]})
        ok, _ = checks.check_ai(self.BASE + "/chat/completions", "m", "k", opener=op)
        self.assertTrue(ok)
        self.assertEqual(op.calls[0].full_url, self.BASE + "/chat/completions")
        self.assertNotIn("/chat/completions/chat/completions", op.calls[0].full_url)

    def test_anthropic_full_url_is_normalized(self):
        op = fake_opener(200, {"content": [{"type": "text", "text": "pong"}]})
        ok, _ = checks.check_ai("https://api.anthropic.com/v1/messages",
                                "claude-x", "sk-ant", protocol="anthropic", opener=op)
        self.assertTrue(ok)
        self.assertEqual(op.calls[0].full_url, "https://api.anthropic.com/v1/messages")

    def test_normalize_base_url_is_idempotent(self):
        cases = [
            ("https://x/v1", "https://x/v1"),
            ("https://x/v1/", "https://x/v1"),
            ("https://x/v1/chat/completions", "https://x/v1"),
            ("https://x/chat/completions", "https://x"),
            ("https://x/v1/messages", "https://x"),
            ("  https://x/v1  ", "https://x/v1"),
        ]
        for raw, want in cases:
            with self.subTest(raw=raw):
                self.assertEqual(checks.normalize_base_url(raw), want)
                self.assertEqual(checks.normalize_base_url(want), want)

    def test_self_signed_certificate_gets_precise_error(self):
        """curl -k 能通、Python 走系统根证书库失败：别让用户去改地址或代理。"""
        def opener(req, timeout=None):
            raise urllib.error.URLError(
                type("CertErr", (Exception,), {})("[SSL: CERTIFICATE_VERIFY_FAILED] certificate verify failed"))
        ok, msg = checks.check_ai("https://aigw.example:8443/v1", "m", "k", opener=opener)
        self.assertFalse(ok)
        self.assertIn("证书", msg)
        self.assertIn("-k", msg)
        self.assertIn("自签 HTTPS 证书", msg, "要告诉用户勾哪个开关")
        self.assertIn("底层原因", msg, "别再吞掉底层原因")
        self.assertIn("CERTIFICATE_VERIFY_FAILED", msg)
        self.assertNotIn("检查地址、本机服务是否已启动", msg)

    def test_anthropic_probe_also_has_budget(self):
        op = fake_opener(200, {"content": [{"type": "text", "text": "pong"}]})
        ok, _ = checks.check_ai("https://api.anthropic.com", "claude-x", "sk-ant",
                                protocol="anthropic", opener=op)
        self.assertTrue(ok)
        body = json.loads(op.calls[0].data.decode())
        self.assertEqual(body["max_tokens"], checks.PROBE_MAX_TOKENS)


if __name__ == "__main__":
    unittest.main()


class NetworkDiagnosisTest(unittest.TestCase):
    """「连不上这个 AI 接口」这句万能话吞掉底层原因，用户只能瞎猜。

    v1.4.3 把 URLError 按证书 / DNS / 拒绝 / 超时 / 代理 / 本机服务分诊，
    并回显脱敏后的底层原因。
    """
    def _opener(self, exc):
        def opener(req, timeout=None):
            raise urllib.error.URLError(exc)
        return opener

    def _run(self, exc, url="https://aigw.example:8443/v1", proxy=""):
        return checks.check_ai(url, "m", "k", proxy=proxy,
                               opener=self._opener(exc))[1]

    def test_dns_failure(self):
        msg = self._run(socket.gaierror(11001, "getaddrinfo failed"))
        self.assertIn("域名解析不了", msg)
        self.assertIn("底层原因", msg)

    def test_connection_refused_on_local_bridge(self):
        msg = self._run(ConnectionRefusedError(10061, "拒绝连接"),
                        "http://127.0.0.1:5226/api/paas/v4")
        self.assertIn("没有服务在监听", msg)
        self.assertIn("5226", msg)

    def test_timeout_with_proxy_hints_to_clear_proxy(self):
        msg = self._run(TimeoutError("timed out"), proxy="http://127.0.0.1:10808")
        self.assertIn("超时", msg)
        self.assertIn("留空直连", msg)
        self.assertIn("10808", msg)

    def test_proxy_failure(self):
        msg = self._run(OSError("cannot connect to proxy"),
                        proxy="http://127.0.0.1:10808")
        self.assertIn("代理连不上", msg)
        self.assertIn("留空直连", msg)

    def test_unknown_error_still_shows_reason(self):
        msg = self._run(OSError("weird socket failure 0x2f"))
        self.assertIn("底层原因", msg)
        self.assertIn("weird socket failure", msg)
        self.assertNotIn("检查地址、本机服务是否已启动", msg)

    def test_reason_is_redacted(self):
        msg = self._run(OSError("connect to https://user:secret@host skipped"))
        self.assertNotIn("secret", msg)
        self.assertIn("//***@", msg)

    def test_certificate_error_mentions_switch(self):
        msg = self._run(ssl.SSLCertVerificationError(
            "certificate verify failed: self signed certificate"))
        self.assertIn("证书", msg)
        self.assertIn("自签 HTTPS 证书", msg)


class InsecureTlsTest(unittest.TestCase):
    """用户勾了「自签 HTTPS 证书」后，探测要用不校验的 opener 且能成功。"""

    def test_insecure_tls_flag_is_passed_to_opener(self):
        # 注入 opener 时 _proxy_opener 原样返回，但 check_ai 仍要接受参数不报错
        op = fake_opener(200, {"choices": [{"message": {"content": "pong"}}]})
        ok, msg = checks.check_ai("https://aigw.example:8443/v1", "m", "k",
                                  opener=op, insecure_tls=True)
        self.assertTrue(ok, msg)

    def test_real_opener_is_unverified_only_when_asked(self):
        normal = checks._proxy_opener("", urllib.request.urlopen)
        loose = checks._proxy_opener("", urllib.request.urlopen, insecure_tls=True)
        self.assertIs(normal, urllib.request.urlopen)
        self.assertIsNot(loose, urllib.request.urlopen)
        # 只影响构造出来的 opener，不改全局默认 context
        self.assertTrue(ssl.create_default_context().verify_mode & ssl.CERT_REQUIRED)

    def test_non_https_url_cert_fetch_is_noop(self):
        pem, err = checks.fetch_server_cert_pem("http://127.0.0.1:8163/v1")
        self.assertEqual(pem, "")
        self.assertIn("https", err)

    def test_unreachable_host_returns_soft_error(self):
        pem, err = checks.fetch_server_cert_pem("https://127.0.0.1:1/v1")
        self.assertEqual(pem, "")
        self.assertIn("抓取网关证书失败", err)
