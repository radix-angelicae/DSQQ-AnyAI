"""本地 Qwen3 系的两个真机报错的回归：

1) /v1 端点把思考放进 message.reasoning、content 为空、finish_reason=length
   -> AstrBot 报 EmptyModelOutputError。修法：本机 thinking 模型补 max_tokens。
2) 用户自己托盘开的 Ollama 默认上下文 4096，prompt 一超就 400
   "prompt is longer than the context length currently available to the model"。
   修法：启动时读 /api/ps 探测并给明确提示。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import configs  # noqa: E402
import local_model  # noqa: E402

PORTS = {"dashboard": 6185, "onebot": 6299, "napcat_webui": 6099}
LOCAL = "http://127.0.0.1:11434/v1"


class ExtraBodyTest(unittest.TestCase):
    def test_local_qwen3_gets_budget(self):
        self.assertEqual(configs.custom_extra_body_for("qwen3:8b", LOCAL),
                         {"max_tokens": 2048})
        self.assertEqual(configs.custom_extra_body_for("qwen3-vl:8b", LOCAL),
                         {"max_tokens": 2048})
        self.assertEqual(configs.custom_extra_body_for("deepseek-r1:7b", LOCAL),
                         {"max_tokens": 2048})

    def test_non_thinking_or_cloud_untouched(self):
        for m, u in (("qwen2.5:7b", LOCAL), ("glm-4-9b:chat", LOCAL),
                     ("qwen3:8b", "https://api.deepseek.com/v1"),
                     ("qwen3:8b", ""),
                     # -instruct 是独立权重、不写思维链，别按 qwen3 前缀误补预算
                     ("qwen3-vl:8b-instruct", LOCAL),
                     ("qwen3-vl:4b-instruct", LOCAL),
                     ("qwen3:4b-instruct", LOCAL),
                     ("qwen2.5vl:3b", LOCAL)):
            with self.subTest(m=m, u=u):
                self.assertEqual(configs.custom_extra_body_for(m, u), {})

    def test_small_thinking_models_still_get_budget(self):
        """不带 -instruct 的 Qwen3 小模型仍是 thinking 版，预算要给。"""
        for m in ("qwen3:4b", "qwen3:1.7b", "qwen3:0.6b"):
            with self.subTest(m=m):
                self.assertEqual(configs.custom_extra_body_for(m, LOCAL),
                                 {"max_tokens": configs.LOCAL_THINKING_MAX_TOKENS})


class WriteAndVerifyTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.secrets = configs.new_secrets()

    def _write(self, *, preset="local_qwen3_vl_8b", vision=True):
        configs.write_astrbot_config(self.dir, ports=PORTS, secrets=self.secrets,
                                     ai_preset=preset, vision=vision, ai_key="")
        return self.dir / "cmd_config.json"

    def _provider(self, path):
        conf = json.loads(path.read_text(encoding="utf-8"))
        return next(p for p in conf["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)

    def test_written_config_has_budget(self):
        path = self._write()
        self.assertEqual(self._provider(path)["custom_extra_body"],
                         {"max_tokens": 2048})
        self.assertEqual(self._provider(path)["modalities"],
                         ["text", "image", "tool_use"])

    def test_plain_text_preset_stays_empty(self):
        path = self._write(preset="local_qwen25_7b", vision=False)
        self.assertEqual(self._provider(path)["custom_extra_body"], {})

    def test_verify_adds_budget_when_missing(self):
        path = self._write()
        conf = json.loads(path.read_text(encoding="utf-8"))
        next(p for p in conf["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)[
            "custom_extra_body"] = {}
        path.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.dir, vision=True)
        self.assertIn("provider.custom_extra_body.max_tokens", fixed)
        self.assertEqual(bad, [])
        self.assertEqual(self._provider(path)["custom_extra_body"]["max_tokens"], 2048)

    def test_verify_respects_user_larger_budget(self):
        path = self._write()
        conf = json.loads(path.read_text(encoding="utf-8"))
        next(p for p in conf["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)[
            "custom_extra_body"] = {"max_tokens": 8192, "temperature": 0.7}
        path.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.dir, vision=True)
        self.assertNotIn("provider.custom_extra_body.max_tokens", fixed)
        self.assertEqual(bad, [])
        self.assertEqual(self._provider(path)["custom_extra_body"],
                         {"max_tokens": 8192, "temperature": 0.7})

    def test_verify_cleans_legacy_thinking_key(self):
        path = self._write(preset="local_qwen25_7b", vision=False)
        conf = json.loads(path.read_text(encoding="utf-8"))
        next(p for p in conf["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)[
            "custom_extra_body"] = {"thinking": {"type": "disabled"}}
        path.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.dir, vision=False)
        self.assertIn("provider.custom_extra_body.thinking", fixed)
        self.assertEqual(bad, [])
        self.assertEqual(self._provider(path)["custom_extra_body"], {})

    def test_cloud_qwen3_is_not_forced(self):
        path = self._write(preset="local_qwen3_vl_8b", vision=True)
        conf = json.loads(path.read_text(encoding="utf-8"))
        next(s for s in conf["provider_sources"] if s["id"] == configs.SOURCE_ID)[
            "api_base"] = "https://api.siliconflow.cn/v1"
        next(p for p in conf["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)[
            "custom_extra_body"] = {}
        path.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.dir, vision=True)
        self.assertNotIn("provider.custom_extra_body.max_tokens", fixed)
        self.assertEqual(bad, [])

    def test_too_small_budget_is_raised(self):
        path = self._write()
        conf = json.loads(path.read_text(encoding="utf-8"))
        next(p for p in conf["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)[
            "custom_extra_body"] = {"max_tokens": 20}
        path.write_text(json.dumps(conf, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(self.dir, vision=True)
        self.assertIn("provider.custom_extra_body.max_tokens", fixed)
        self.assertEqual(bad, [])
        self.assertEqual(self._provider(path)["custom_extra_body"]["max_tokens"], 2048)


class _PsOpener:
    def __init__(self, payload, *, raises=False):
        self.payload, self.raises, self.urls = payload, raises, []

    def __call__(self, req, timeout=3):
        url = getattr(req, "full_url", str(req))
        self.urls.append(url)
        if self.raises:
            raise OSError("down")
        return self

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


class ContextProbeTest(unittest.TestCase):
    def test_reads_small_context(self):
        op = _PsOpener({"models": [{"name": "qwen3-vl:8b", "context_length": 4096},
                                   {"name": "qwen3:8b", "context_length": 32768}]})
        self.assertEqual(local_model.ollama_context_length(LOCAL, opener=op), 4096)
        self.assertTrue(op.urls[0].endswith("/api/ps"))
        self.assertNotIn("/v1/api/ps", op.urls[0])

    def test_missing_field_or_dead_service(self):
        self.assertIsNone(local_model.ollama_context_length(
            LOCAL, opener=_PsOpener({"models": [{"name": "x"}]})))
        self.assertIsNone(local_model.ollama_context_length(
            LOCAL, opener=_PsOpener({}, raises=True)))

    def test_runtime_ready_warns_on_small_context(self):
        class Op(_PsOpener):
            def __call__(self, req, timeout=3):
                url = getattr(req, "full_url", str(req))
                self.urls.append(url)
                if url.endswith("/api/ps"):
                    return self
                if url.endswith("/chat/completions"):
                    return _PsOpener({"choices": [{"message": {"content": "pong"}}]})
                return _PsOpener({"data": [{"id": "local"}]})
        st = local_model.runtime_target  # 只确认模块可用
        self.assertIsNotNone(st)
        import types
        state = types.SimpleNamespace(
            data={"ai_preset": "local_qwen3_vl_8b", "ai_base_url": LOCAL,
                  "ai_model": "qwen3-vl:8b"}, save=lambda: None)
        op = Op({"models": [{"name": "qwen3-vl:8b", "context_length": 4096}]})
        with mock.patch.object(local_model, "service_alive", return_value=True), \
             mock.patch.object(local_model, "model_present", return_value=True), \
             mock.patch.object(local_model, "verify_model", return_value=(True, "ok")):
            res = local_model.ensure_runtime_ready(state, log=lambda s: None, opener=op)
        self.assertTrue(res["ok"])
        self.assertEqual(res["context_length"], 4096)
        self.assertIn("4096", res["warning"])
        self.assertIn("OLLAMA_CONTEXT_LENGTH=32768", res["warning"])


class WiringTest(unittest.TestCase):
    def test_status_and_ui_carry_warning(self):
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn('"warning", "context_length"', ins)
        js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("s.warning ?", js)
        cfg = (ROOT / "app" / "configs.py").read_text(encoding="utf-8")
        self.assertIn("def custom_extra_body_for", cfg)
        self.assertIn("LOCAL_THINKING_MAX_TOKENS", cfg)


if __name__ == "__main__":
    unittest.main()


class OperatorGatewayConfigTest(unittest.TestCase):
    """运营商 / 自建 vLLM 推理型接口：探测到 reasoning 后写配置要补预算。

    不靠猜模型名（DeepSeek-V4-Flash 里没有 qwen3 / r1），全靠 check_ai
    回填的 ai_thinking；这样以后换任何厂商的推理模型都自动适配。
    """
    GATEWAY = "https://aigw-gzgy2.cucloud.cn:8443/v1"

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.dir = Path(self.tmp.name)
        self.secrets = configs.new_secrets()

    def _write(self, *, model, thinking):
        configs.write_astrbot_config(
            self.dir, ports=PORTS, secrets=self.secrets,
            ai_preset="custom", ai_base_url=self.GATEWAY, ai_model=model,
            ai_key="sk-x", ai_thinking=thinking, vision=False)
        return self.dir / "cmd_config.json"

    def _provider(self, path):
        conf = json.loads(path.read_text(encoding="utf-8"))
        return next(p for p in conf["provider"] if p["id"] == configs.CHAT_PROVIDER_ID)

    def test_thinking_flag_adds_budget_to_cloud_gateway(self):
        p = self._provider(self._write(model="DeepSeek-V4-Flash", thinking=True))
        self.assertEqual(p["custom_extra_body"],
                         {"max_tokens": configs.LOCAL_THINKING_MAX_TOKENS})
        self.assertEqual(p["modalities"], [])

    def test_without_flag_cloud_gateway_is_untouched(self):
        p = self._provider(self._write(model="DeepSeek-V4-Flash", thinking=False))
        self.assertEqual(p["custom_extra_body"], {})

    def test_instruct_checkpoint_never_gets_budget(self):
        p = self._provider(self._write(model="qwen3-vl:8b-instruct", thinking=True))
        self.assertEqual(p["custom_extra_body"], {})

    def test_verify_keeps_budget_and_reports_clean(self):
        self._write(model="DeepSeek-V4-Flash", thinking=True)
        fixed, bad = configs.verify_wire_defaults(
            self.dir, vision=False, ai_thinking=True)
        self.assertEqual(bad, [])
        conf = json.loads((self.dir / "cmd_config.json").read_text(encoding="utf-8"))
        p = next(x for x in conf["provider"] if x["id"] == configs.CHAT_PROVIDER_ID)
        self.assertGreaterEqual(p["custom_extra_body"].get("max_tokens", 0), 1024)

    def test_base_url_from_curl_is_normalized_before_writing(self):
        ai = configs.normalize_ai(preset_id="custom",
                                  base_url=self.GATEWAY + "/chat/completions",
                                  model="DeepSeek-V4-Flash")
        self.assertEqual(ai["base_url"], self.GATEWAY)
        conf = json.loads((self.dir / "cmd_config.json").read_text(encoding="utf-8")) \
            if (self.dir / "cmd_config.json").exists() else {}
        self.assertNotIn("/chat/completions/chat/completions",
                         json.dumps(conf, ensure_ascii=False))
