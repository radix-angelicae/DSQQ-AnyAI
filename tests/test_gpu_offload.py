"""CPU 满载 / GPU 不动的回归：/api/ps 判定权重落点 + 服务环境变量可被覆盖。

真机场景：RTX 5070 Ti Laptop 12GB，Qwen3-VL-8B 跑在 CPU 上。
Ollama 不报错，只在 ollama ps 的 PROCESSOR 列显示 100% CPU；
/api/ps 的 size_vram=0 是等价的结构化证据。
"""
import json
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import local_model  # noqa: E402

LOCAL = "http://127.0.0.1:11434/v1"


class _PsOpener:
    """所有请求都返回同一份 /api/ps payload，方便注入整条上线流程。"""

    def __init__(self, payload, *, raises=False):
        self.payload = payload
        self.raises = raises
        self.urls = []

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


def _ps(*, size=6_500_000_000, vram=6_500_000_000, ctx=32768, name="qwen3-vl:8b"):
    return {"models": [{"name": name, "size": size, "size_vram": vram,
                        "context_length": ctx}]}


class OffloadProbeTest(unittest.TestCase):
    def test_full_gpu(self):
        r = local_model.ollama_gpu_offload(LOCAL, opener=_PsOpener(_ps()))
        self.assertEqual(r["status"], "gpu")
        self.assertEqual(r["ratio"], 1.0)

    def test_full_cpu(self):
        r = local_model.ollama_gpu_offload(LOCAL, opener=_PsOpener(_ps(vram=0)))
        self.assertEqual(r["status"], "cpu")
        self.assertEqual(r["ratio"], 0.0)
        self.assertEqual(r["size_vram"], 0)

    def test_partial_offload(self):
        r = local_model.ollama_gpu_offload(
            LOCAL, opener=_PsOpener(_ps(vram=3_000_000_000)))
        self.assertEqual(r["status"], "partial")
        self.assertAlmostEqual(r["ratio"], 0.462, delta=0.01)

    def test_vram_is_clamped_to_size(self):
        r = local_model.ollama_gpu_offload(
            LOCAL, opener=_PsOpener(_ps(vram=99_000_000_000)))
        self.assertEqual(r["status"], "gpu")
        self.assertEqual(r["ratio"], 1.0)

    def test_uses_native_ps_endpoint(self):
        op = _PsOpener(_ps())
        local_model.ollama_gpu_offload(LOCAL, opener=op)
        self.assertTrue(op.urls[0].endswith("/api/ps"))
        self.assertNotIn("/v1/api/ps", op.urls[0])

    def test_matches_requested_model(self):
        payload = {"models": [
            {"name": "qwen3-vl:8b", "size": 6_000_000_000, "size_vram": 0},
            {"name": "qwen2.5:7b", "size": 5_000_000_000, "size_vram": 5_000_000_000},
        ]}
        r = local_model.ollama_gpu_offload(LOCAL, "qwen2.5:7b",
                                           opener=_PsOpener(payload))
        self.assertEqual(r["status"], "gpu")

    def test_unknown_when_no_model_or_dead_service(self):
        for payload, raises in (({"models": []}, False), ({}, False),
                                ({"models": [{"name": "x"}]}, False),
                                ({}, True)):
            with self.subTest(payload=payload, raises=raises):
                r = local_model.ollama_gpu_offload(
                    LOCAL, opener=_PsOpener(payload, raises=raises))
                self.assertEqual(r["status"], "unknown")
                self.assertIsNone(r["ratio"])


class ServeEnvTest(unittest.TestCase):
    """用户/系统环境变量要能覆盖 32K 默认值，否则 12GB 卡会 offload 到 CPU。"""

    def _spawn(self, environ):
        captured = []

        def popen(*a, **k):
            captured.append(k["env"])
            return types.SimpleNamespace(pid=4242)

        with mock.patch.object(local_model, "service_alive",
                               side_effect=[False, True]):
            ok, msg = local_model.ensure_service(
                "ollama", LOCAL, popen=popen, sleep=lambda s: None,
                environ=environ)
        self.assertTrue(ok, msg)
        self.assertEqual(len(captured), 1)
        return captured[0]

    def test_external_context_wins(self):
        env = self._spawn({"PATH": "/bin", "OLLAMA_CONTEXT_LENGTH": "16384"})
        self.assertEqual(env["OLLAMA_CONTEXT_LENGTH"], "16384")
        self.assertEqual(env["OLLAMA_FLASH_ATTENTION"], "1")

    def test_default_when_absent(self):
        env = self._spawn({"PATH": "/bin"})
        self.assertEqual(env["OLLAMA_CONTEXT_LENGTH"], "32768")
        self.assertIn("OLLAMA_KV_CACHE_TYPE", env)

    def test_debug_flag_survives(self):
        env = self._spawn({"PATH": "/bin", "OLLAMA_DEBUG": "1"})
        self.assertEqual(env["OLLAMA_DEBUG"], "1")


class _State:
    def __init__(self, **over):
        data = {"ai_preset": "local_qwen3_vl_8b", "ai_base_url": LOCAL,
                "ai_model": "qwen3-vl:8b"}
        data.update(over)
        self.data = data
        self.saves = 0

    def save(self, **kw):
        self.saves += 1


class RuntimeWarningTest(unittest.TestCase):
    def _ready(self, payload):
        state = _State()
        op = _PsOpener(payload)
        with mock.patch.object(local_model, "service_alive", return_value=True), \
             mock.patch.object(local_model, "model_present", return_value=True), \
             mock.patch.object(local_model, "verify_model",
                               return_value=(True, "ok")):
            return local_model.ensure_runtime_ready(
                state, log=lambda s: None, opener=op)

    def test_cpu_warns_with_actionable_checklist(self):
        r = self._ready(_ps(vram=0))
        self.assertTrue(r["ok"])
        self.assertEqual(r["gpu_status"], "cpu")
        for needle in ("100% CPU", "nvidia-smi", "551.61", "显示卡",
                       "server.log", "cuda_v12"):
            self.assertIn(needle, r["warning"])
        self.assertTrue(any("CPU" in s for s in r["steps"]))

    def test_partial_warns_to_lower_context(self):
        r = self._ready(_ps(vram=3_000_000_000))
        self.assertEqual(r["gpu_status"], "partial")
        self.assertIn("16384", r["warning"])
        self.assertIn("CONTEXT", r["warning"])

    def test_full_gpu_has_no_warning(self):
        r = self._ready(_ps())
        self.assertEqual(r["gpu_status"], "gpu")
        self.assertEqual(r["warning"], "")
        self.assertEqual(r["context_length"], 32768)

    def test_both_warnings_coexist(self):
        r = self._ready(_ps(vram=0, ctx=4096))
        self.assertEqual(r["gpu_status"], "cpu")
        self.assertIn("4096 token", r["warning"])
        self.assertIn("100% CPU", r["warning"])
        self.assertIn("\n", r["warning"])

    def test_cloud_ai_skips_probe(self):
        state = _State(ai_preset="deepseek",
                       ai_base_url="https://api.deepseek.com/v1",
                       ai_model="deepseek-chat")
        r = local_model.ensure_runtime_ready(state, log=lambda s: None,
                                             opener=_PsOpener(_ps(vram=0)))
        self.assertTrue(r["skipped"])
        self.assertEqual(r["gpu_status"], "unknown")
        self.assertEqual(r["warning"], "")


class WiringTest(unittest.TestCase):
    def test_status_and_ui_carry_gpu_info(self):
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn('"gpu_status", "gpu_ratio"', ins)
        js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("s.warning ?", js)
        self.assertIn("replace(/\\n/g", js)
        lm = (ROOT / "app" / "local_model.py").read_text(encoding="utf-8")
        self.assertIn("def ollama_gpu_offload", lm)
        self.assertIn("env.setdefault(key, value)", lm)


if __name__ == "__main__":
    unittest.main()
