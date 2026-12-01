"""本地小模型自动部署的回归：plan / 找 Ollama / 起服务 / pull / 验证 / 失败兜底。

全部用注入的假 runner，不在沙盒里真跑 ollama。
"""
import json
import subprocess
import sys
import types
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import configs  # noqa: E402
import local_model  # noqa: E402


def ai_for(pid):
    p = configs.preset(pid)
    return configs.normalize_ai(preset_id=pid)


class Resp:
    status = 200

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def read(self):
        return json.dumps(self.payload, ensure_ascii=False).encode("utf-8")


class OkOpener:
    """前 fail_first 次抛连接错误，之后一律 200；记录所有请求体。"""

    def __init__(self, *, fail_first=0, chat_text="pong"):
        self.fail_first = fail_first
        self.calls = []
        self.bodies = []
        self.chat_text = chat_text

    def __call__(self, req, timeout=3):
        url = getattr(req, "full_url", str(req))
        self.calls.append(url)
        raw = getattr(req, "data", None)
        if raw:
            self.bodies.append(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw))
        if self.fail_first > 0:
            self.fail_first -= 1
            raise OSError("connection refused")
        if url.endswith("/chat/completions"):
            return Resp({"choices": [{"message": {"content": self.chat_text}}]})
        return Resp({"data": [{"id": "local"}]})


class FakeState:
    """够 local_model 用的最小 state：data + save()。"""

    def __init__(self, data=None):
        self.data = dict(data or {})
        self.saves = 0

    def save(self, **kw):
        self.saves += 1


def local_state(**over):
    data = {"ai_preset": "local_qwen3_8b",
            "ai_base_url": "http://127.0.0.1:11434/v1",
            "ai_model": "qwen3:8b"}
    data.update(over)
    return FakeState(data)


def pid_popen(pid=4242, sink=None):
    """返回带 pid 的假进程，模拟 detached 起的 ollama serve。"""
    def _popen(*a, **k):
        if sink is not None:
            sink.append((a, k))
        return types.SimpleNamespace(pid=pid)
    return _popen


class FakeRun:
    def __init__(self, *, rc=0, stdout="pull ok", stderr="", raises=None):
        self.rc, self.stdout, self.stderr = rc, stdout, stderr
        self.raises = raises
        self.commands = []

    def __call__(self, cmd, **kw):
        self.commands.append(list(cmd))
        if self.raises:
            raise self.raises
        return subprocess.CompletedProcess(cmd, self.rc, self.stdout, self.stderr)


class PlanTest(unittest.TestCase):
    def test_cloud_presets_skip(self):
        for pid in ("deepseek", "groq", "openrouter", "gemini", "zhipu"):
            with self.subTest(pid=pid):
                self.assertIsNone(local_model.plan(configs.preset(pid), ai_for(pid)))

    def test_ollama_model_presets_auto(self):
        models = [p for p in configs.AI_PRESETS if p.get("group") == "model"]
        self.assertGreaterEqual(len(models), 9)
        for p in models:
            with self.subTest(pid=p["id"]):
                pl = local_model.plan(p, ai_for(p["id"]))
                self.assertIsNotNone(pl)
                self.assertTrue(pl["auto"])
                self.assertEqual(pl["model"], p["model"])
                self.assertTrue(pl["pull"].startswith("ollama pull "))
                self.assertEqual(pl["vision"], bool(p.get("vision", False)))
        vl = next(p for p in models if p["id"] == "local_qwen3_vl_8b")
        self.assertTrue(vl["vision"])
        self.assertEqual(vl["model"], "qwen3-vl:8b")
        # 新增的 Instruct 看图档与 8G 小模型也必须全自动部署
        for pid in ("local_qwen3_vl_8b_instruct", "local_qwen3_vl_4b_instruct",
                    "local_qwen3_4b_instruct", "local_qwen25_3b", "local_qwen3_0_6b"):
            with self.subTest(pid=pid):
                p = configs.preset(pid)
                pl = local_model.plan(p, ai_for(pid))
                self.assertIsNotNone(pl)
                self.assertTrue(pl["auto"])
                self.assertEqual(pl["model"], p["model"])
                self.assertEqual(pl["vision"], bool(p.get("vision", False)))
        small = [p for p in models if p.get("size_class") == "small"]
        self.assertEqual(len(small), 12)
        self.assertTrue(all(local_model.plan(p, ai_for(p["id"]))["auto"] for p in small))
        self.assertTrue(local_model.plan(configs.preset("ollama"), ai_for("ollama"))["auto"])

    def test_other_local_servers_manual(self):
        for pid in ("lmstudio", "local_vllm", "local_llamacpp"):
            with self.subTest(pid=pid):
                pl = local_model.plan(configs.preset(pid), ai_for(pid))
                self.assertIsNotNone(pl)
                self.assertFalse(pl["auto"])
                self.assertIn("自己先启动服务", pl["hint"])

    def test_endpoint_detection(self):
        for u in ("http://127.0.0.1:11434/v1", "http://localhost:11434/v1",
                  "http://[::1]:11434/v1/", "http://127.0.0.1:11434"):
            self.assertTrue(local_model.is_ollama_endpoint(u), u)
        for u in ("http://127.0.0.1:1234/v1", "https://api.openai.com/v1", ""):
            self.assertFalse(local_model.is_ollama_endpoint(u), u)


class FindOllamaTest(unittest.TestCase):
    def test_which_wins(self):
        self.assertEqual(local_model.find_ollama(which=lambda x: "C:/ollama.exe"),
                         "C:/ollama.exe")

    def test_common_install_path(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            exe = Path(d) / "Programs" / "Ollama" / "ollama.exe"
            exe.parent.mkdir(parents=True)
            exe.write_bytes(b"x")
            got = local_model.find_ollama(which=lambda x: None,
                                          environ={"LOCALAPPDATA": d, "HOME": d})
            self.assertEqual(got, str(exe))

    def test_not_found(self):
        self.assertIsNone(local_model.find_ollama(which=lambda x: None,
                                                  environ={"HOME": "/nonexistent-xyz"}))


class ServiceTest(unittest.TestCase):
    def test_alive_and_dead(self):
        self.assertTrue(local_model.service_alive("http://127.0.0.1:11434/v1",
                                                  opener=OkOpener()))
        self.assertFalse(local_model.service_alive("http://127.0.0.1:11434/v1",
                                                   opener=OkOpener(fail_first=1)))

    def test_reuse_existing_service(self):
        calls = []
        op = OkOpener()
        ok, msg = local_model.ensure_service("ollama", "http://127.0.0.1:11434/v1",
                                             popen=lambda *a, **k: calls.append(a),
                                             opener=op, sleep=lambda s: None)
        self.assertTrue(ok)
        self.assertIn("复用", msg)
        self.assertEqual(calls, [])

    def test_starts_service_when_down(self):
        popened = []
        op = OkOpener(fail_first=1)
        ok, msg = local_model.ensure_service("ollama", "http://127.0.0.1:11434/v1",
                                             popen=lambda *a, **k: popened.append((a, k)),
                                             opener=op, sleep=lambda s: None,
                                             environ={"PATH": "/bin"})
        self.assertTrue(ok, msg)
        self.assertEqual(len(popened), 1)
        self.assertEqual(popened[0][0][0], ["ollama", "serve"])
        env = popened[0][1]["env"]
        self.assertEqual(env["OLLAMA_CONTEXT_LENGTH"], "32768")
        self.assertIn("OLLAMA_KV_CACHE_TYPE", env)

    def test_popen_failure(self):
        def boom(*a, **k):
            raise OSError("no exe")
        ok, msg = local_model.ensure_service("ollama", "http://127.0.0.1:11434/v1",
                                             popen=boom, opener=OkOpener(fail_first=1),
                                             sleep=lambda s: None, environ={})
        self.assertFalse(ok)
        self.assertIn("启动 Ollama 服务失败", msg)


class PullAndVerifyTest(unittest.TestCase):
    def test_pull_command(self):
        run = FakeRun()
        ok, msg = local_model.pull_model("ollama", "qwen3:8b", run=run, log=lambda s: None)
        self.assertTrue(ok)
        self.assertEqual(run.commands, [["ollama", "pull", "qwen3:8b"]])

    def test_pull_failure(self):
        run = FakeRun(rc=1, stderr="network down")
        ok, msg = local_model.pull_model("ollama", "qwen3:8b", run=run, log=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("network down", msg)

    def test_pull_timeout(self):
        run = FakeRun(raises=subprocess.TimeoutExpired(["ollama", "pull"], 10))
        ok, msg = local_model.pull_model("ollama", "qwen3:8b", run=run, log=lambda s: None)
        self.assertFalse(ok)
        self.assertIn("超时", msg)

    def test_verify_requires_actual_text(self):
        ok, msg = local_model.verify_model("http://127.0.0.1:11434/v1", "qwen3:8b",
                                           opener=OkOpener(chat_text="pong"))
        self.assertTrue(ok, msg)
        ok, msg = local_model.verify_model("http://127.0.0.1:11434/v1", "qwen3:8b",
                                           opener=OkOpener(chat_text=""))
        self.assertFalse(ok)
        self.assertIn("没返回内容", msg)

    def test_verify_vision_uses_content_array(self):
        op = OkOpener(chat_text="pong")
        ok, msg = local_model.verify_model("http://127.0.0.1:11434/v1", "qwen3-vl:8b",
                                           vision=True, opener=op)
        self.assertTrue(ok, msg)
        self.assertTrue(op.bodies)
        body = json.loads(op.bodies[-1])
        self.assertIsInstance(body["messages"][0]["content"], list)
        self.assertEqual(body["messages"][0]["content"][0]["type"], "text")

    def test_verify_default_stays_plain_string(self):
        op = OkOpener(chat_text="pong")
        ok, msg = local_model.verify_model("http://127.0.0.1:11434/v1", "qwen3:8b",
                                           opener=op)
        self.assertTrue(ok, msg)
        body = json.loads(op.bodies[-1])
        self.assertEqual(body["messages"][0]["content"], "ping")


class DeployTest(unittest.TestCase):
    def _deploy(self, pid="local_qwen3_8b", **over):
        p = configs.preset(pid)
        ai = ai_for(pid)
        kw = dict(log=lambda s: None, which=lambda x: "ollama",
                  run=FakeRun(), popen=lambda *a, **k: None,
                  opener=OkOpener(fail_first=1), sleep=lambda s: None,
                  environ={"PATH": "/bin"})
        kw.update(over)
        return local_model.deploy(ai, p, **kw)

    def test_cloud_noop(self):
        r = local_model.deploy(ai_for("deepseek"), configs.preset("deepseek"),
                               log=lambda s: None)
        self.assertTrue(r["ok"])
        self.assertIn("云端", "".join(r["steps"]))

    def test_manual_server(self):
        r = self._deploy("local_vllm")
        self.assertTrue(r["ok"])
        self.assertIn("自己先启动服务", r["hint"])

    def test_full_success(self):
        run = FakeRun(stdout="success")
        r = self._deploy(run=run)
        self.assertTrue(r["ok"], r)
        self.assertEqual(run.commands[0][:2], ["ollama", "pull"])
        self.assertIn("找到 Ollama", r["steps"])
        self.assertIn("模型拉取完成", r["steps"])
        self.assertIn("模型应答验证通过", r["steps"])
        self.assertEqual(r["hint"], "")
        self.assertFalse(r["vision"])

    def test_vision_preset_full_success(self):
        op = OkOpener(fail_first=1, chat_text="pong")
        run = FakeRun(stdout="success")
        r = self._deploy("local_qwen3_vl_8b", run=run, opener=op)
        self.assertTrue(r["ok"], r)
        self.assertTrue(r["vision"])
        self.assertEqual(run.commands[0], ["ollama", "pull", "qwen3-vl:8b"])
        self.assertIn("模型应答验证通过", r["steps"])
        body = json.loads(op.bodies[-1])
        self.assertIsInstance(body["messages"][0]["content"], list)

    def test_no_ollama_gives_manual_hint(self):
        r = self._deploy(which=lambda x: None)
        self.assertFalse(r["ok"])
        self.assertIn("ollama.com/download", r["hint"])
        self.assertIn("ollama pull", r["hint"])

    def test_pull_failure_gives_manual_hint(self):
        r = self._deploy(run=FakeRun(rc=1, stderr="pull failed"))
        self.assertFalse(r["ok"])
        self.assertIn("手动跑", r["hint"])
        self.assertIn("ollama pull", r["hint"])

    def test_verify_failure_gives_manual_hint(self):
        r = self._deploy(opener=OkOpener(fail_first=1, chat_text=""))
        self.assertFalse(r["ok"])
        self.assertIn("ollama run", r["hint"])


class InstallerWiringTest(unittest.TestCase):
    def test_step_and_order(self):
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("def step_local_model", ins)
        self.assertIn('Step("local_model"', ins)
        self.assertIn("local_model.deploy", ins)
        self.assertIn("local_model_status", ins)
        self.assertIn('("ok", "model", "vision", "error"', ins)
        srv = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"local_model", "ai_router", "llm_wire"', srv)
        self.assertIn("manual", srv)   # 启动必须带用户亲手点击的标记
        self.assertIn('"local_model_status"', srv)
        self.assertIn('configs.preset(ai["preset_id"]).get("region") == "local"', srv)
        self.assertIn('"vision" in inspect.signature(checker).parameters', srv)
        ck = (ROOT / "app" / "checks.py").read_text(encoding="utf-8")
        self.assertIn("vision: bool = False", ck)
        self.assertIn('[{"type": "text", "text": "ping"}] if vision else "ping"', ck)
        js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("function localModelHint()", js)
        self.assertIn("点「让她上线」时会一起拉起", js)
        self.assertIn("不做开机自启动", js)
        self.assertIn("不会重复启动", js)
        self.assertIn('aiEl("ai_vision").checked = !!p.vision', js)
        self.assertIn("已自动勾上", js)


class UnloadTest(unittest.TestCase):
    def test_uses_native_generate_with_keep_alive_zero(self):
        op = OkOpener()
        ok = local_model.unload_model("http://127.0.0.1:11434/v1", "qwen3:8b", opener=op)
        self.assertTrue(ok)
        self.assertTrue(op.calls)
        self.assertTrue(op.calls[-1].endswith("/api/generate"), op.calls[-1])
        self.assertNotIn("/v1/api/generate", op.calls[-1])
        body = json.loads(op.bodies[-1])
        self.assertEqual(body["model"], "qwen3:8b")
        self.assertEqual(body["keep_alive"], 0)

    def test_dead_service_is_not_an_error(self):
        def boom(*a, **k):
            raise OSError("connection refused")
        self.assertFalse(local_model.unload_model("http://127.0.0.1:11434/v1", "qwen3:8b",
                                                  opener=boom))


class ReleaseTest(unittest.TestCase):
    def _release(self, state, *, unload_ok=True, kill_ok=True):
        calls = []

        def unload(base, model, *, opener=None):
            calls.append(("unload", base, model))
            return unload_ok

        def kill(pid, exe):
            calls.append(("kill", pid, exe))
            return kill_ok

        res = local_model.release_runtime(state, log=lambda s: None, kill=kill, unload=unload)
        return res, calls

    def test_cloud_ai_is_skipped(self):
        st = local_state(ai_preset="deepseek", ai_base_url="https://api.deepseek.com/v1",
                         ai_model="deepseek-chat")
        res, calls = self._release(st)
        self.assertTrue(res["skipped"])
        self.assertFalse(calls)
        self.assertNotIn("local_model_released", st.data)

    def test_own_service_is_unloaded_and_stopped(self):
        st = local_state(local_model_pid=4242, local_model_exe="C:/ollama.exe",
                         local_model_released=False)
        res, calls = self._release(st)
        self.assertTrue(res["ok"])
        self.assertTrue(res["unloaded"])
        self.assertTrue(res["terminated"])
        self.assertIn(("kill", 4242, "C:/ollama.exe"), calls)
        self.assertNotIn("local_model_pid", st.data)
        self.assertNotIn("local_model_exe", st.data)
        self.assertTrue(st.data["local_model_released"])
        self.assertIn("都已停止", res["hint"])

    def test_user_owned_service_is_only_unloaded(self):
        st = local_state()  # 没有 local_model_pid = 复用了用户自己的 Ollama
        res, calls = self._release(st)
        self.assertTrue(res["ok"])
        self.assertTrue(res["unloaded"])
        self.assertFalse(res["terminated"])
        self.assertFalse(any(c[0] == "kill" for c in calls))
        self.assertTrue(st.data["local_model_released"])
        self.assertIn("保留不动", res["hint"])

    def test_kill_failure_never_blocks_pause(self):
        st = local_state(local_model_pid=4242, local_model_exe="C:/ollama.exe")
        res, _ = self._release(st, kill_ok=False)
        self.assertTrue(res["ok"])
        self.assertFalse(res["terminated"])
        self.assertNotIn("local_model_pid", st.data)

    def test_spawn_recorder(self):
        st = local_state()
        rec = local_model.spawn_recorder(st)
        rec(None, "C:/ollama.exe")
        self.assertNotIn("local_model_pid", st.data)
        rec(4242, "C:/ollama.exe")
        self.assertEqual(st.data["local_model_pid"], 4242)
        self.assertEqual(st.data["local_model_exe"], "C:/ollama.exe")
        self.assertGreaterEqual(st.saves, 1)


class RuntimeReadyTest(unittest.TestCase):
    def test_starting_service_records_pid_and_clears_released(self):
        st = local_state(local_model_released=True, local_model_pid=999)
        pids = []
        # 前两次检查（runtime + ensure_service 开头）都连不上，第三次轮询才就绪，
        # 这样才会真的 spawn，on_spawn 才有机会记录 PID。
        op = OkOpener(fail_first=2, chat_text="pong")
        kw = dict(log=lambda s: None, which=lambda x: "ollama", run=FakeRun(),
                  popen=pid_popen(4242, sink=pids), opener=op,
                  sleep=lambda s: None, environ={"PATH": "/bin"})
        res = local_model.ensure_runtime_ready(st, **kw)
        self.assertTrue(res["ok"], res)
        self.assertEqual(st.data["local_model_pid"], 4242)
        self.assertEqual(st.data["local_model_exe"], "ollama")
        self.assertNotIn("local_model_released", st.data)
        self.assertFalse(res["reused"])

    def test_reused_user_service_clears_stale_pid(self):
        st = local_state(local_model_released=True, local_model_pid=999,
                         local_model_exe="C:/old.exe")
        kw = dict(log=lambda s: None, which=lambda x: "ollama", run=FakeRun(),
                  popen=pid_popen(), opener=OkOpener(chat_text="pong"),
                  sleep=lambda s: None, environ={"PATH": "/bin"})
        res = local_model.ensure_runtime_ready(st, **kw)
        self.assertTrue(res["ok"], res)
        self.assertTrue(res["reused"])
        self.assertNotIn("local_model_pid", st.data)
        self.assertNotIn("local_model_exe", st.data)
        self.assertNotIn("local_model_released", st.data)

    def test_deploy_records_pid_via_on_spawn(self):
        st = local_state()
        p = configs.preset("local_qwen3_8b")
        r = local_model.deploy(ai_for("local_qwen3_8b"), p, log=lambda s: None,
                               which=lambda x: "ollama", run=FakeRun(),
                               popen=pid_popen(4242), opener=OkOpener(fail_first=1),
                               sleep=lambda s: None, environ={"PATH": "/bin"},
                               on_spawn=local_model.spawn_recorder(st))
        self.assertTrue(r["ok"], r)
        self.assertEqual(st.data["local_model_pid"], 4242)

    def test_deploy_skips_pull_when_weights_present(self):
        class TagsOpener(OkOpener):
            def __call__(self, req, timeout=3):
                url = getattr(req, "full_url", str(req))
                self.calls.append(url)
                raw = getattr(req, "data", None)
                if raw:
                    self.bodies.append(raw.decode("utf-8", "replace") if isinstance(raw, bytes) else str(raw))
                if self.fail_first > 0:
                    self.fail_first -= 1
                    raise OSError("connection refused")
                if url.endswith("/api/tags"):
                    return Resp({"models": [{"name": "qwen3:8b"}]})
                if url.endswith("/chat/completions"):
                    return Resp({"choices": [{"message": {"content": "pong"}}]})
                return Resp({"data": [{"id": "local"}]})
        run = FakeRun()
        p = configs.preset("local_qwen3_8b")
        r = local_model.deploy(ai_for("local_qwen3_8b"), p, log=lambda s: None,
                               which=lambda x: "ollama", run=run,
                               popen=pid_popen(), opener=TagsOpener(fail_first=1),
                               sleep=lambda s: None, environ={"PATH": "/bin"})
        self.assertTrue(r["ok"], r)
        self.assertEqual(run.commands, [], "权重已在本地，不该再 pull")
        self.assertIn("模型权重已在本地，跳过下载", r["steps"])


class PauseWiringTest(unittest.TestCase):
    def test_all_restart_paths_re_enable_local_model(self):
        svc = (ROOT / "app" / "services.py").read_text(encoding="utf-8")
        self.assertIn("import local_model", svc)
        self.assertIn("local_model.release_runtime", svc)
        self.assertIn("def stop_local_model_process", svc)
        self.assertIn("kill=stop_local_model_process", svc)
        srv = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn("local_model_active", srv)
        self.assertIn("local_model_released", srv)
        self.assertIn('keys.insert(0, "local_model")', srv)
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("local_model.spawn_recorder(st)", ins)
        js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('id="lmrel"', js)
        self.assertIn("s.local_model_active && s.local_model_released", js)


if __name__ == "__main__":
    unittest.main()
