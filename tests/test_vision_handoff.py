"""v1.4.5 带图自动接管回归（B 本地为主 / A 云端兜底）。

只测纯逻辑 + 网关调度（mock 掉网络与 Windows 专有的 store），不依赖 Win32。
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

import ai_router  # noqa: E402
import configs  # noqa: E402
import quota_ledger as ql  # noqa: E402
import route_select  # noqa: E402
import vision_handoff as vh  # noqa: E402

LOCAL_PRESET = "local_qwen3_vl_8b_instruct"
CLOUD_PRESET = "zhipu_vl"


def cfg(**kw):
    c = vh.default_config()
    c.update(kw)
    return vh.normalize(c)


def text_body(text="1+1"):
    return {"model": "x", "messages": [{"role": "user", "content": text}]}


def image_body():
    return {"model": "x", "messages": [{"role": "user", "content": [
        {"type": "text", "text": "这题怎么做"},
        {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]}]}


def base_candidates(*, vision=False):
    return [{"id": "primary", "label": "主模型", "preset": "deepseek",
             "base_url": "https://cloud.example.com/v1", "model": "deepseek-flash",
             "provider": "openai", "type": "openai_chat_completion", "protocol": "openai",
             "proxy": "", "vision": vision, "tools": True, "context": "64K",
             "quota_scope": "per_account", "reset_rule": "", "account_tag": "cloud",
             "key": "sk-primary"}]


class ConfigTest(unittest.TestCase):
    def test_default_is_off_and_sane(self):
        c = vh.default_config()
        self.assertFalse(c["enable"])
        self.assertEqual(c["local_preset"], LOCAL_PRESET)
        self.assertEqual(c["cloud_preset"], CLOUD_PRESET)
        self.assertEqual(c["idle_unload_seconds"], 60)
        self.assertTrue(c["cloud_fallback"])

    def test_normalize_illegal_preset_falls_back(self):
        c = vh.normalize({"local_preset": "__nope__", "cloud_preset": LOCAL_PRESET,
                          "idle_unload_seconds": "999999", "enable": "true"})
        self.assertEqual(c["local_preset"], LOCAL_PRESET)
        self.assertEqual(c["cloud_preset"], CLOUD_PRESET)
        self.assertEqual(c["idle_unload_seconds"], 3600)
        self.assertTrue(c["enable"])

    def test_cloud_only_and_text_only_presets_rejected(self):
        self.assertEqual(vh.normalize({"local_preset": CLOUD_PRESET})["local_preset"],
                         LOCAL_PRESET)
        self.assertEqual(vh.normalize({"cloud_preset": LOCAL_PRESET})["cloud_preset"],
                         CLOUD_PRESET)

    def test_public_config_never_leaks_key(self):
        pub = vh.public_config({"vision_handoff": {"enable": True},
                                "secrets": {vh.SECRET_NAME: "sk-secret"}})
        self.assertTrue(pub["cloud_key_saved"])
        self.assertNotIn("sk-secret", json.dumps(pub))

    def test_choices_split_local_and_cloud(self):
        ch = vh.choices()
        self.assertTrue(any(x["id"] == LOCAL_PRESET for x in ch["local"]))
        self.assertTrue(any(x["id"] == CLOUD_PRESET for x in ch["cloud"]))
        self.assertFalse(any(x["region"] == "local" for x in ch["cloud"] if "region" in x))


class RouteShapeTest(unittest.TestCase):
    def test_descriptive_context_is_not_misparsed_as_tiny_limit(self):
        # 智谱 GLM-4.6V-Flash 的 context 文案含「GLM-4.7」，以前会被读成 4 token，
        # 导致 A 兜底被 capable() 以「上下文不够」踢掉。
        self.assertIsNone(ql.parse_context_tokens(configs.preset(CLOUD_PRESET)["context"]))
        self.assertEqual(ql.parse_context_tokens("1M"), 1_000_000)
        self.assertTrue(route_select.capable(vh.cloud_route(cfg(), "sk-c"),
                                             route_select.capabilities_from_body(image_body())))

    def test_local_route_is_vision_and_quota_free(self):
        r = vh.local_route(cfg())
        self.assertEqual(r["id"], vh.LOCAL_ROUTE_ID)
        self.assertTrue(r["vision"])
        self.assertEqual(r["quota_scope"], "none")
        self.assertEqual(r["key"], "ollama")
        self.assertTrue(vh._is_local_route(r))
        self.assertTrue(r["on_demand"])

    def test_cloud_route_uses_preset_and_given_key(self):
        r = vh.cloud_route(cfg(), "sk-cloud")
        self.assertEqual(r["id"], vh.CLOUD_ROUTE_ID)
        self.assertEqual(r["model"], configs.preset(CLOUD_PRESET)["model"])
        self.assertTrue(r["vision"])
        self.assertEqual(r["key"], "sk-cloud")
        self.assertFalse(vh._is_local_route(r))

    def test_local_route_not_in_ledger(self):
        ledger = ql.Ledger(Path(tempfile.mkdtemp()) / "ledger.json")
        r = vh.local_route(cfg())
        ledger.note_failure(r, ql.CONFIG, message="bad key")
        ledger.note_success(r, {})
        due, _ = ledger.refresh_due([r])
        self.assertEqual(due, [])
        self.assertTrue(ledger.available(r))


class EnsureLocalTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def test_service_and_weight_present(self):
        with mock.patch.object(vh.local_model, "service_alive", return_value=True), \
             mock.patch.object(vh.local_model, "model_present", return_value=True):
            route, ok, hint = vh.ensure_local(cfg(), self.root)
        self.assertTrue(ok)
        self.assertEqual(route["id"], vh.LOCAL_ROUTE_ID)
        self.assertIn("整轮由它直接作答", hint)

    def test_no_ollama_falls_back_to_cloud(self):
        with mock.patch.object(vh.local_model, "service_alive", return_value=False), \
             mock.patch.object(vh.local_model, "find_ollama", return_value=None):
            _, ok, hint = vh.ensure_local(cfg(), self.root)
        self.assertFalse(ok)
        self.assertIn("云端看图", hint)

    def test_service_start_failure_falls_back(self):
        with mock.patch.object(vh.local_model, "service_alive", return_value=False), \
             mock.patch.object(vh.local_model, "find_ollama", return_value="ollama.exe"), \
             mock.patch.object(vh.local_model, "ensure_service",
                               return_value=(False, "port busy")):
            _, ok, hint = vh.ensure_local(cfg(), self.root)
        self.assertFalse(ok)
        self.assertIn("Ollama 没起来", hint)

    def test_missing_weight_is_not_downloaded_at_request_time(self):
        with mock.patch.object(vh.local_model, "service_alive", return_value=True), \
             mock.patch.object(vh.local_model, "model_present", return_value=False), \
             mock.patch.object(vh.local_model, "pull_model") as pull:
            _, ok, hint = vh.ensure_local(cfg(), self.root)
        self.assertFalse(ok)
        self.assertFalse(pull.called)
        self.assertIn("改 AI 设置", hint)

    def test_spawn_records_only_our_own_service(self):
        def fake_ensure(ollama, base, **kw):
            kw["on_spawn"](4321, "C:/ollama/ollama.exe")
            return True, "ok"

        with mock.patch.object(vh.local_model, "service_alive", return_value=False), \
             mock.patch.object(vh.local_model, "find_ollama", return_value="ollama.exe"), \
             mock.patch.object(vh.local_model, "ensure_service", side_effect=fake_ensure), \
             mock.patch.object(vh.local_model, "model_present", return_value=True):
            _, ok, _ = vh.ensure_local(cfg(), self.root)
        self.assertTrue(ok)
        rec = vh.read_pid(self.root)
        self.assertEqual(rec["pid"], 4321)
        self.assertEqual(rec["exe"], "C:/ollama/ollama.exe")


class PrepareTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())

    def _patch_local(self, ok=True):
        route = vh.local_route(cfg())
        return mock.patch.object(vh, "ensure_local",
                                 return_value=(route, ok, "ok" if ok else "本地没起"))

    def test_local_first_cloud_tail(self):
        with self._patch_local():
            head, tail, _ = vh.prepare(cfg(), base_candidates(), self.root, cloud_key="sk-c")
        self.assertEqual([r["id"] for r in head], [vh.LOCAL_ROUTE_ID])
        self.assertEqual([r["id"] for r in tail], [vh.CLOUD_ROUTE_ID])
        self.assertEqual(tail[0]["key"], "sk-c")

    def test_existing_cloud_vision_backup_wins(self):
        with self._patch_local():
            head, tail, _ = vh.prepare(cfg(), base_candidates(vision=True), self.root,
                                       cloud_key="sk-c")
        self.assertEqual(len(head), 1)
        self.assertEqual(tail, [])

    def test_local_down_still_has_cloud_tail(self):
        with self._patch_local(ok=False):
            head, tail, _ = vh.prepare(cfg(), base_candidates(), self.root, cloud_key="sk-c")
        self.assertEqual(head, [])
        self.assertEqual([r["id"] for r in tail], [vh.CLOUD_ROUTE_ID])

    def test_cloud_fallback_can_be_turned_off(self):
        with self._patch_local(ok=False):
            head, tail, _ = vh.prepare(cfg(cloud_fallback=False), base_candidates(),
                                       self.root)
        self.assertEqual(head, [])
        self.assertEqual(tail, [])


class ReleaseTest(unittest.TestCase):
    def test_release_unloads_kills_and_clears_pid(self):
        root = Path(tempfile.mkdtemp())
        vh.write_pid(root, 999, "C:/ollama/ollama.exe")
        killed = []
        with mock.patch.object(vh.local_model, "unload_model", return_value=True) as un:
            res = vh.release(root, cfg(), kill=lambda pid, exe: killed.append((pid, exe)) or True)
        self.assertTrue(res["unloaded"])
        self.assertTrue(res["terminated"])
        self.assertEqual(killed, [(999, "C:/ollama/ollama.exe")])
        self.assertEqual(un.call_count, 1)
        self.assertEqual(vh.read_pid(root), {})

    def test_release_never_kills_user_tray_service(self):
        root = Path(tempfile.mkdtemp())  # 没有 pid 文件 = 服务不是本项目起的
        killed = []
        with mock.patch.object(vh.local_model, "unload_model", return_value=True):
            res = vh.release(root, cfg(), kill=lambda pid, exe: killed.append(pid) or True)
        self.assertTrue(res["unloaded"])
        self.assertFalse(res["terminated"])
        self.assertEqual(killed, [])


class IdleReleaserTest(unittest.TestCase):
    def test_unload_after_idle_and_only_once(self):
        import threading
        import time
        root = Path(tempfile.mkdtemp())
        clock = {"t": 0.0}
        calls = []
        done = threading.Event()

        def unload(base, model, **kw):
            calls.append(model)
            done.set()
            return True

        r = vh.IdleReleaser(root, cfg(idle_unload_seconds=10), interval=0.01,
                            monotonic=lambda: clock["t"], unload=unload)
        r.start()
        try:
            r.note_used()
            clock["t"] = 3.0
            time.sleep(0.05)
            self.assertEqual(calls, [])
            clock["t"] = 12.0
            # 全量回归时 CPU 负载高，别用固定 sleep 赌线程调度；等真实事件，
            # 再轮询计数（unload 回调先 set，计数在随后加锁写入）。
            self.assertTrue(done.wait(3.0), "空闲到点后没有触发卸载")
            deadline = time.time() + 3.0
            while r.unload_count < 1 and time.time() < deadline:
                time.sleep(0.01)
            self.assertEqual(r.unload_count, 1)
            time.sleep(0.05)
            self.assertEqual(r.unload_count, 1)  # 卸载后解除 armed，不重复卸
            self.assertEqual(len(calls), 1)
        finally:
            r.stop()

    def test_rearms_when_unload_failed(self):
        root = Path(tempfile.mkdtemp())
        clock = {"t": 0.0}
        r = vh.IdleReleaser(root, cfg(idle_unload_seconds=10), interval=0.01,
                            monotonic=lambda: clock["t"],
                            unload=lambda base, model, **kw: False)
        r.start()
        try:
            r.note_used()
            clock["t"] = 20.0
            import time
            time.sleep(0.05)
            self.assertEqual(r.unload_count, 0)
        finally:
            r.stop()


class RouterIntegrationTest(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        ai_router.write_config(self.root, {"enable": False})
        self.router = ai_router.Router(self.root, 8318)

    def test_plain_text_never_touches_local_model(self):
        with mock.patch.object(self.router, "load_candidates",
                               return_value=base_candidates()), \
             mock.patch.object(vh, "prepare") as prep:
            cands, prefer, injected = self.router.candidates_for_chat(text_body())
        self.assertEqual([r["id"] for r in cands], ["primary"])
        self.assertFalse(prefer)
        self.assertFalse(injected)
        self.assertFalse(prep.called)

    def test_switch_off_keeps_original_candidates(self):
        with mock.patch.object(self.router, "load_candidates",
                               return_value=base_candidates()), \
             mock.patch.object(self.router, "_vision_config",
                               return_value=(vh.default_config(), "")), \
             mock.patch.object(vh, "prepare") as prep:
            cands, prefer, injected = self.router.candidates_for_chat(image_body())
        self.assertEqual([r["id"] for r in cands], ["primary"])
        self.assertFalse(injected)
        self.assertFalse(prep.called)

    def test_image_injects_local_first_and_cloud_last(self):
        head = [vh.local_route(cfg())]
        tail = [vh.cloud_route(cfg(), "sk-c")]
        with mock.patch.object(self.router, "load_candidates",
                               return_value=base_candidates()), \
             mock.patch.object(self.router, "_vision_config",
                               return_value=(cfg(enable=True), "sk-c")), \
             mock.patch.object(vh, "prepare", return_value=(head, tail, "")):
            cands, prefer, injected = self.router.candidates_for_chat(image_body())
        self.assertEqual([r["id"] for r in cands],
                         [vh.LOCAL_ROUTE_ID, "primary", vh.CLOUD_ROUTE_ID])
        self.assertTrue(prefer)
        self.assertTrue(injected)

    def test_local_down_prefers_first_is_false(self):
        with mock.patch.object(self.router, "load_candidates",
                               return_value=base_candidates()), \
             mock.patch.object(self.router, "_vision_config",
                               return_value=(cfg(enable=True), "sk-c")), \
             mock.patch.object(vh, "prepare",
                               return_value=([], [vh.cloud_route(cfg(), "sk-c")], "本地没起")):
            cands, prefer, injected = self.router.candidates_for_chat(image_body())
        self.assertFalse(prefer)
        self.assertTrue(injected)
        self.assertEqual(cands[-1]["id"], vh.CLOUD_ROUTE_ID)

    def test_handle_chat_refreshes_idle_timer_only_for_images(self):
        class Idle:
            def __init__(self):
                self.calls = 0

            def note_used(self):
                self.calls += 1

        idle = Idle()
        self.router.idle_releaser = idle
        with mock.patch.object(self.router, "_handle_chat_impl",
                               return_value=(200, {"ok": True}, None)) as impl:
            with mock.patch.object(self.router, "candidates_for_chat",
                                   return_value=(base_candidates(), False, False)):
                self.router.handle_chat(text_body(), {})
            self.assertEqual(idle.calls, 0)
            with mock.patch.object(self.router, "candidates_for_chat",
                                   return_value=(base_candidates(), True, True)):
                self.router.handle_chat(image_body(), {})
            self.assertEqual(idle.calls, 1)
            self.assertEqual(impl.call_count, 2)


class SelectPreferFirstTest(unittest.TestCase):
    def test_prefer_first_ignores_sticky(self):
        ledger = ql.Ledger(Path(tempfile.mkdtemp()) / "ledger.json")
        local = vh.local_route(cfg())
        cloud = vh.cloud_route(cfg(), "sk-c")
        body = image_body()
        sid = route_select.session_id_from_body({}, body)
        ledger.set_sticky(sid, vh.CLOUD_ROUTE_ID)
        picked, _ = route_select.select([local, cloud], body, ledger, {},
                                        prefer_first=True)
        self.assertEqual(picked["id"], vh.LOCAL_ROUTE_ID)
        picked2, _ = route_select.select([local, cloud], body, ledger, {})
        self.assertEqual(picked2["id"], vh.CLOUD_ROUTE_ID)


class WiringTest(unittest.TestCase):
    """接线断言：服务/安装/向导里必须真的调用，防止日后改丢。"""
    def test_stop_all_releases_vision(self):
        src = (ROOT / "app" / "services.py").read_text(encoding="utf-8")
        self.assertIn("import vision_handoff", src)
        self.assertIn("vision_handoff.release(", src)
        self.assertIn("stop_local_model_process", src)

    def test_installer_has_step_and_default_steps_entry(self):
        src = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("def step_vision_handoff", src)
        self.assertIn('Step("vision_handoff"', src)
        self.assertIn("pull_model", src)
        self.assertIn("vision_handoff.release", src)

    def test_server_forces_l3_when_vision_on(self):
        src = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn('if vision_cfg["enable"] and not router_cfg["enable"]:', src)
        self.assertIn("vision_handoff.SECRET_NAME", src)
        self.assertIn('"vision_handoff"', src)

    def test_gateway_starts_idle_releaser(self):
        src = (ROOT / "app" / "ai_router.py").read_text(encoding="utf-8")
        self.assertIn("IdleReleaser(root, vcfg", src)
        self.assertIn("idle.stop()", src)
        self.assertIn("prefer_first=prefer_first", src)

    def test_no_autostart_words_in_new_module(self):
        src = (ROOT / "app" / "vision_handoff.py").read_text(encoding="utf-8")
        self.assertNotIn("startup", src.lower().replace("启动", ""))
        self.assertIn("不写开机自启动", src)


if __name__ == "__main__":
    unittest.main()
