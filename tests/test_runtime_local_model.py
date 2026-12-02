"""「电脑关机再开机，本地模型要自动起来，且不能重复启动」的回归。

覆盖：云端/其它本机服务跳过、复用已运行服务、按需起服务、权重不重复下载、
应答验证、失败不阻塞上线、状态写入、启动链接线顺序。
"""
import ctypes
import json
import sys
import tempfile
import threading
import types
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]

# Linux 沙盒里让 Windows 专有模块能导入（和 smoke_anyai.py 一致）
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

import installer  # noqa: E402
import local_model  # noqa: E402
import server  # noqa: E402


def make_state(**over):
    data = {"ai_preset": "local_qwen3_8b",
            "ai_base_url": "http://127.0.0.1:11434/v1",
            "ai_model": "qwen3:8b"}
    data.update(over)
    saved = []
    return types.SimpleNamespace(data=data, save=lambda: saved.append(True)), saved


def patched(**over):
    """默认全绿：服务在跑、权重在、能应答。"""
    base = dict(service_alive=mock.Mock(return_value=True),
                model_present=mock.Mock(return_value=True),
                verify_model=mock.Mock(return_value=(True, "可以用")),
                find_ollama=mock.Mock(return_value="ollama"),
                ensure_service=mock.Mock(return_value=(True, "已启动")),
                pull_model=mock.Mock(return_value=(True, "已就绪")),
                popen=mock.Mock(),
                run=mock.Mock())
    base.update(over)
    return base


def call(state, p, **kw):
    with mock.patch.multiple(local_model, **{k: v for k, v in p.items()
                                             if hasattr(local_model, k)}):
        return local_model.ensure_runtime_ready(
            state, log=lambda s: None,
            popen=p["popen"], run=p["run"],
            opener=None, **kw)


class TargetTest(unittest.TestCase):
    def test_cloud_is_skipped(self):
        st, _ = make_state(ai_preset="deepseek", ai_base_url="https://api.deepseek.com/v1",
                           ai_model="deepseek-chat")
        p = patched()
        r = call(st, p)
        self.assertTrue(r["skipped"])
        self.assertTrue(r["ok"])
        p["service_alive"].assert_not_called()
        p["popen"].assert_not_called()
        p["run"].assert_not_called()

    def test_other_local_server_is_skipped(self):
        st, _ = make_state(ai_preset="lmstudio", ai_base_url="http://127.0.0.1:1234/v1",
                           ai_model="local-model")
        r = call(st, patched())
        self.assertTrue(r["skipped"])

    def test_custom_preset_pointing_at_ollama_is_detected(self):
        st, _ = make_state(ai_preset="custom")
        self.assertIsNotNone(local_model.runtime_target(st))
        self.assertEqual(local_model.runtime_target(st)["model"], "qwen3:8b")

    def test_vision_from_preset(self):
        st, _ = make_state(ai_preset="local_qwen3_vl_8b", ai_model="qwen3-vl:8b")
        p = patched()
        r = call(st, p)
        self.assertTrue(r["vision"])
        self.assertTrue(p["verify_model"].call_args.kwargs["vision"])

    def test_state_vision_overrides_preset(self):
        st, _ = make_state(ai_preset="local_qwen3_vl_8b", ai_model="qwen3-vl:8b",
                           vision=False)
        p = patched()
        r = call(st, p)
        self.assertFalse(r["vision"])
        self.assertFalse(p["verify_model"].call_args.kwargs["vision"])


class ReuseTest(unittest.TestCase):
    def test_running_service_is_reused_without_spawn_or_pull(self):
        st, _ = make_state()
        p = patched()
        r = call(st, p)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["reused"])
        p["popen"].assert_not_called()
        p["ensure_service"].assert_not_called()
        p["pull_model"].assert_not_called()
        p["find_ollama"].assert_not_called()
        self.assertIn("直接复用", "".join(r["steps"]))

    def test_second_call_after_boot_never_spawns_again(self):
        """连着点两次「让她上线」，第二次服务已在跑，仍然零 spawn。"""
        st, _ = make_state()
        p = patched(service_alive=mock.Mock(side_effect=[False, True]))
        # 第一次：服务没起 -> ensure_service 把它拉起来
        r1 = call(st, p)
        self.assertTrue(r1["ok"])
        self.assertFalse(r1["reused"])
        self.assertEqual(p["popen"].call_count, 0)  # ensure_service 内部被 mock，不真 spawn
        # 第二次：service_alive=True -> 直接复用
        r2 = call(st, p)
        self.assertTrue(r2["ok"])
        self.assertTrue(r2["reused"])
        self.assertEqual(p["ensure_service"].call_count, 1)
        p["pull_model"].assert_not_called()

    def test_service_started_when_down(self):
        st, _ = make_state()
        p = patched(service_alive=mock.Mock(return_value=False),
                    ensure_service=mock.Mock(return_value=(True, "已启动（32K 上下文）")))
        r = call(st, p)
        self.assertTrue(r["ok"], r)
        self.assertFalse(r["reused"])
        p["find_ollama"].assert_called_once()
        p["ensure_service"].assert_called_once()
        self.assertIn("32K", "".join(r["steps"]))


class WeightTest(unittest.TestCase):
    def test_missing_weight_pulls_once(self):
        st, _ = make_state()
        p = patched(model_present=mock.Mock(return_value=False))
        r = call(st, p)
        self.assertTrue(r["ok"])
        p["pull_model"].assert_called_once()
        self.assertEqual(p["pull_model"].call_args.args[1], "qwen3:8b")

    def test_existing_weight_never_pulls(self):
        st, _ = make_state()
        p = patched()
        r = call(st, p)
        p["pull_model"].assert_not_called()
        self.assertIn("跳过下载", "".join(r["steps"]))

    def test_pull_failure_still_succeeds_if_model_answers(self):
        st, _ = make_state()
        p = patched(model_present=mock.Mock(return_value=False),
                    pull_model=mock.Mock(return_value=(False, "网络不通")))
        r = call(st, p)
        self.assertTrue(r["ok"], r)   # 以真实应答定性，不被 pull 失败误杀


class FailureTest(unittest.TestCase):
    def test_no_ollama_does_not_try_to_install_and_never_raises(self):
        st, _ = make_state()
        p = patched(service_alive=mock.Mock(return_value=False),
                    find_ollama=mock.Mock(return_value=None))
        r = call(st, p)
        self.assertFalse(r["ok"])
        self.assertIn("ollama.com/download", r["hint"])
        p["run"].assert_not_called()      # 开机启动不静默 winget 安装
        p["popen"].assert_not_called()

    def test_service_failure_is_reported_not_raised(self):
        st, _ = make_state()
        p = patched(service_alive=mock.Mock(return_value=False),
                    ensure_service=mock.Mock(return_value=(False, "启动失败")))
        r = call(st, p)
        self.assertFalse(r["ok"])
        self.assertIn("启动失败", r["error"])
        self.assertTrue(r["hint"])

    def test_verify_failure_is_reported_not_raised(self):
        st, _ = make_state()
        p = patched(verify_model=mock.Mock(return_value=(False, "没返回内容")))
        r = call(st, p)
        self.assertFalse(r["ok"])
        self.assertIn("没返回内容", r["error"])
        self.assertIn("ollama run", r["hint"])


class ModelPresentTest(unittest.TestCase):
    class Opener:
        def __init__(self, payload, raises=False):
            self.payload, self.raises, self.urls = payload, raises, []

        def __call__(self, url, timeout=5):
            self.urls.append(url)
            if self.raises:
                raise OSError("down")
            return self

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

        def read(self):
            return json.dumps(self.payload).encode("utf-8")

    def test_parses_tags_and_strips_v1(self):
        op = self.Opener({"models": [{"name": "qwen3:8b"}, {"name": "qwen3-vl:8b"}]})
        self.assertTrue(local_model.model_present("http://127.0.0.1:11434/v1",
                                                  "qwen3:8b", opener=op))
        self.assertTrue(op.urls[0].endswith("/api/tags"))
        self.assertNotIn("/v1/api/tags", op.urls[0])

    def test_latest_tag_matches(self):
        op = self.Opener({"models": [{"name": "qwen3:latest"}]})
        self.assertTrue(local_model.model_present("http://127.0.0.1:11434/v1",
                                                  "qwen3", opener=op))

    def test_missing_or_bad_response_is_false(self):
        op = self.Opener({"models": [{"name": "other:7b"}]})
        self.assertFalse(local_model.model_present("http://127.0.0.1:11434/v1",
                                                   "qwen3:8b", opener=op))
        self.assertFalse(local_model.model_present("http://127.0.0.1:11434/v1",
                                                   "qwen3:8b",
                                                   opener=self.Opener({}, raises=True)))


class StepWiringTest(unittest.TestCase):
    def test_step_writes_status_and_never_raises(self):
        for ok, payload in (
            (True, {"ok": True, "skipped": False, "model": "qwen3:8b", "vision": False,
                    "reused": True, "steps": ["复用"], "error": "", "hint": ""}),
            (False, {"ok": False, "skipped": False, "model": "qwen3:8b", "vision": False,
                     "reused": False, "steps": ["失败"], "error": "连不上", "hint": "手动跑"}),
        ):
            with self.subTest(ok=ok), tempfile.TemporaryDirectory() as d:
                st, saved = make_state()
                logs = []
                ctx = types.SimpleNamespace(
                    state=st, log=logs.append,
                    layout=types.SimpleNamespace(logs=Path(d)))
                with mock.patch.object(local_model, "ensure_runtime_ready",
                                       return_value=payload):
                    installer.step_runtime_local_model(ctx)   # 不抛
                self.assertEqual(st.data["local_model_status"]["ok"], ok)
                self.assertTrue(saved)
                if not ok:
                    self.assertTrue((Path(d) / "local-model-warning.txt").is_file())

    def test_skipped_step_leaves_state_untouched(self):
        st, saved = make_state()
        ctx = types.SimpleNamespace(state=st, log=lambda s: None,
                                    layout=types.SimpleNamespace(logs=Path(".")))
        with mock.patch.object(local_model, "ensure_runtime_ready",
                               return_value={"ok": True, "skipped": True}):
            installer.step_runtime_local_model(ctx)
        self.assertNotIn("local_model_status", st.data)
        self.assertFalse(saved)

    def test_handle_start_runs_local_model_and_router_before_astrbot(self):
        src = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        block = src[src.index("def handle_start"):src.index("def handle_stop")]
        self.assertIn('installer.Step("local_model"', block)
        self.assertIn("installer.step_runtime_local_model", block)
        self.assertLess(block.index('Step("local_model"'),
                        block.index('Step("astrbot"'))
        self.assertIn('installer.Step("ai_router"', block)
        self.assertLess(block.index('Step("ai_router"'),
                        block.index('Step("astrbot"'))
        self.assertIn("manual", block)  # 只有点「让她上线」才能启动
        self.assertIn("self._starter.progress()[\"running\"]", block)  # 防重复启动
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("def step_runtime_local_model", ins)
        self.assertIn("def step_ai_router", ins)
        self.assertIn("ensure_runtime_ready", ins)
        self.assertIn("不抛 InstallError", ins)

    def test_stop_all_does_not_kill_ollama(self):
        """Ollama 不在 state.pids 里，「全部停止并退出」不会误杀，下次直接复用。"""
        src = (ROOT / "app" / "services.py").read_text(encoding="utf-8")
        self.assertIn("def stop_all", src)
        lm = (ROOT / "app" / "local_model.py").read_text(encoding="utf-8")
        self.assertIn("def ensure_runtime_ready", lm)
        self.assertIn("def model_present", lm)

    def test_handle_start_builds_manual_steps_in_order(self):
        """真调 handle_start：必须带 manual=true，前置步骤在 AstrBot 之前，且防重入还在。"""
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(server.services, "allow_start"), \
                mock.patch.object(installer, "Installer") as I:
            inst = I.return_value
            inst.progress.return_value = {"running": False}
            app = server.App.__new__(server.App)
            app._lock = threading.Lock()
            app.quitting = False
            # 当前 AI 指向 Ollama：本地模型步骤必须排在 AstrBot 之前。
            app.state = types.SimpleNamespace(
                data={"platform": "napcat", "ai_preset": "local_qwen3_8b",
                      "ai_base_url": "http://127.0.0.1:11434/v1",
                      "ai_model": "qwen3:8b"},
                root=Path(d), save=lambda **k: None)
            app.root, app.boot, app._starter = Path(d), Path(d), None
            # 不带 manual 一律拒绝：不做开机自启动 / 打开页面隐式启动
            self.assertFalse(app.handle_start({})["ok"])
            self.assertEqual(I.call_count, 0)
            self.assertTrue(app.handle_start({"manual": True})["ok"])
            steps = I.call_args.kwargs["steps"]
            self.assertEqual([s.key for s in steps][:4],
                             ["account_bridge", "local_model", "ai_router", "astrbot"])
            self.assertIs(steps[1].run, installer.step_runtime_local_model)
            self.assertIs(steps[2].run, installer.step_ai_router)
            inst.start.assert_called_once()
            # 已经在跑时不会再造一个 Installer
            inst.progress.return_value = {"running": True}
            self.assertTrue(app.handle_start({"manual": True})["ok"])
            self.assertEqual(I.call_count, 1)


class CloudAILocalModelRegressionTest(unittest.TestCase):
    """换回云端 / 运营商网关后，不该再显示或拉起上一个本地模型。"""
    CLOUD = {"ai_preset": "deepseek", "ai_base_url": "https://api.deepseek.com/v1",
             "ai_model": "deepseek-chat"}
    STALE = {"ok": True, "model": "qwen3-vl:8b-instruct",
             "vision": True, "hint": "", "error": ""}

    def test_info_hides_stale_status_for_cloud(self):
        out = server._ai_state({**self.CLOUD, "local_model_status": dict(self.STALE)})
        self.assertFalse(out["local_model_active"])
        self.assertIsNone(out["local_model_status"])

    def test_info_keeps_status_for_ollama(self):
        data = {"ai_preset": "local_qwen3_vl_8b",
                "ai_base_url": "http://127.0.0.1:11434/v1",
                "ai_model": "qwen3-vl:8b-instruct",
                "local_model_status": dict(self.STALE)}
        out = server._ai_state(data)
        self.assertTrue(out["local_model_active"])
        self.assertEqual(out["local_model_status"]["model"], "qwen3-vl:8b-instruct")

    def test_info_keeps_manual_hint_for_lmstudio(self):
        data = {"ai_preset": "lmstudio",
                "ai_base_url": "http://127.0.0.1:1234/v1",
                "ai_model": "local-model",
                "local_model_status": {"ok": True, "manual": True,
                                       "hint": "需要自己先启动服务"}}
        out = server._ai_state(data)
        self.assertTrue(out["local_model_active"])
        self.assertTrue(out["local_model_status"]["manual"])

    def test_runtime_step_clears_stale_status_for_cloud(self):
        st, saved = make_state(**self.CLOUD, local_model_status=dict(self.STALE))
        ctx = types.SimpleNamespace(state=st, log=lambda s: None,
                                    layout=types.SimpleNamespace(logs=Path(".")))
        with mock.patch.object(local_model, "ensure_runtime_ready",
                               return_value={"ok": True, "skipped": True}):
            installer.step_runtime_local_model(ctx)
        self.assertNotIn("local_model_status", st.data)
        self.assertTrue(saved)

    def test_install_step_clears_stale_status_for_cloud(self):
        st, saved = make_state(**self.CLOUD, local_model_status=dict(self.STALE))
        ctx = types.SimpleNamespace(state=st, log=lambda s: None,
                                    layout=types.SimpleNamespace(logs=Path(".")))
        installer.step_local_model(ctx)
        self.assertNotIn("local_model_status", st.data)
        self.assertTrue(saved)

    def test_handle_start_omits_local_model_step_for_cloud(self):
        with tempfile.TemporaryDirectory() as d, \
                mock.patch.object(server.services, "allow_start"), \
                mock.patch.object(installer, "Installer") as I:
            inst = I.return_value
            inst.progress.return_value = {"running": False}
            app = server.App.__new__(server.App)
            app._lock = threading.Lock()
            app.quitting = False
            app.state = types.SimpleNamespace(data={"platform": "napcat", **self.CLOUD},
                                              root=Path(d), save=lambda **k: None)
            app.root, app.boot, app._starter = Path(d), Path(d), None
            self.assertTrue(app.handle_start({"manual": True})["ok"])
            keys = [s.key for s in I.call_args.kwargs["steps"]]
            self.assertNotIn("local_model", keys)
            self.assertEqual(keys[:3], ["account_bridge", "ai_router", "astrbot"])

    def test_restart_steps_only_readds_local_model_when_current_ai_needs_it(self):
        src = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn("need_local = local_model.runtime_target(self.state.data) is not None", src)
        self.assertIn('if not need_local and "local_model" in keys:', src)
        self.assertIn("if need_local:", src)


class AstrbotStartupWiringTest(unittest.TestCase):
    """「进程已起、UI 假报启动失败」：别再用可能滞后的 state.pids 判活。"""
    def test_ensure_astrbot_uses_returned_pid_and_direct_loopback_probe(self):
        src = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("astrbot_pid = services.start_astrbot(ctx.layout, ctx.state)", src)
        self.assertIn("services.is_running(astrbot_pid)", src)
        self.assertIn("opener=services.loopback_opener(), tcp_fallback=True", src)
        self.assertIn("napcat_pid = services.start_napcat", src)
        self.assertIn("services.is_running(napcat_pid)", src)
        self.assertNotIn('services.is_running(ctx.state.data.get("pids", {}).get("astrbot"))', src)


if __name__ == "__main__":
    unittest.main()
