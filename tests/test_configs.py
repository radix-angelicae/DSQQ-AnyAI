import hashlib
import json
import os
import re
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import configs

PORTS = {"dashboard": 6185, "onebot": 6299, "napcat_webui": 6099}


class ConfigsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.secrets = configs.new_secrets()

    def tearDown(self):
        self.tmp.cleanup()

    def test_new_secrets(self):
        s = self.secrets
        self.assertGreaterEqual(len(s["onebot_token"]), 20)
        pw = s["dashboard_password"]
        self.assertGreaterEqual(len(pw), 16)
        self.assertTrue(re.search("[A-Z]", pw) and re.search("[a-z]", pw) and re.search(r"\d", pw))
        self.assertNotEqual(configs.new_secrets()["onebot_token"], s["onebot_token"])

    def test_password_hash_matches_astrbot(self):
        pbkdf2, md5 = configs.hash_dashboard_password("Abc12345xyz")
        algo, iters, salt, digest = pbkdf2.split("$")
        self.assertEqual((algo, iters), ("pbkdf2_sha256", "600000"))
        again = hashlib.pbkdf2_hmac("sha256", b"Abc12345xyz", bytes.fromhex(salt), 600000).hex()
        self.assertEqual(again, digest)
        self.assertEqual(md5, hashlib.md5(b"Abc12345xyz").hexdigest())

    def astrbot(self):
        configs.write_astrbot_config(self.dir, ports=PORTS, secrets=self.secrets, deepseek_key="sk-ds")
        return json.loads((self.dir / "cmd_config.json").read_text(encoding="utf-8"))

    def test_astrbot_config_fields(self):
        c = self.astrbot()
        d = c["dashboard"]
        self.assertEqual((d["host"], d["port"], d["username"]), ("127.0.0.1", 6185, "dafeiyu"))
        self.assertFalse(d["password_change_required"])
        self.assertTrue(d["password_storage_upgraded"])
        self.assertTrue(d["jwt_secret"])
        self.assertEqual(c["platform"], [{"id": "dafeiyu", "type": "aiocqhttp", "enable": True,
                                          "ws_reverse_host": "127.0.0.1", "ws_reverse_port": 6299,
                                          "ws_reverse_token": self.secrets["onebot_token"]}])
        self.assertEqual(c["provider_sources"][0]["key"], ["sk-ds"])
        self.assertEqual(c["provider"][0]["id"], "deepseek/deepseek-flash")
        self.assertEqual(c["provider"][0]["model"], "deepseek-flash")
        self.assertEqual(c["agent_runner"]["config"]["model"]["provider_id"], "deepseek/deepseek-flash")
        self.assertEqual(c["provider_settings"]["default_image_caption_provider_id"], "deepseek/deepseek-flash")
        self.assertEqual(c["config_version"], 5)
        self.assertNotIn(self.secrets["dashboard_password"], json.dumps(c))

    def test_merge_keeps_other_keys(self):
        (self.dir / "cmd_config.json").write_text(json.dumps({
            "foo": 1,
            "platform": [{"id": "other", "type": "x"}, {"id": "dafeiyu", "ws_reverse_port": 1}],
            "provider": [{"id": "keep-me"}],
            "agent_runner": {"runner_type": "local", "config": {"model": {"provider_id": "", "fallback_provider_ids": []}, "x": 2}},
            "dashboard": {"totp": {"enable": False}},
        }), encoding="utf-8")
        c = self.astrbot()
        self.assertEqual(c["foo"], 1)
        self.assertEqual([p["id"] for p in c["platform"]], ["other", "dafeiyu"])
        self.assertEqual(c["platform"][1]["ws_reverse_port"], 6299)
        self.assertEqual({p["id"] for p in c["provider"]}, {"keep-me", "deepseek/deepseek-flash"})
        self.assertEqual(c["agent_runner"]["config"]["x"], 2)
        self.assertEqual(c["dashboard"]["totp"], {"enable": False})
        self.astrbot()  # 再写一次不重复
        self.assertEqual(len(json.loads((self.dir / "cmd_config.json").read_text("utf-8"))["provider"]), 2)

    def test_ports_consistent(self):
        work = self.dir / "napcat-data"
        (work / "config").mkdir(parents=True)
        (work / "config" / "onebot11_123.json").write_text(json.dumps(
            {"network": {"websocketClients": [{"name": "AstrBot", "url": "ws://127.0.0.1:1/ws", "token": "old"}],
                         "httpServers": [{"name": "keep"}]}}), encoding="utf-8")
        configs.write_napcat_config(work, ports=PORTS, secrets=self.secrets)
        c = self.astrbot()
        webui = json.loads((work / "config" / "webui.json").read_text("utf-8"))
        self.assertEqual((webui["host"], webui["port"], webui["token"]),
                         ("127.0.0.1", 6099, self.secrets["napcat_webui_token"]))
        for name in ("onebot11.json", "onebot11_123.json"):
            ob = json.loads((work / "config" / name).read_text("utf-8"))
            ws = ob["network"]["websocketClients"]
            self.assertEqual(len(ws), 1, name)
            self.assertEqual(ws[0]["url"], f"ws://127.0.0.1:{c['platform'][0]['ws_reverse_port']}/ws")
            self.assertEqual(ws[0]["token"], c["platform"][0]["ws_reverse_token"])
            self.assertTrue(ws[0]["enable"])
            self.assertEqual((ws[0]["reconnectInterval"], ws[0]["heartInterval"]), (1000, 1000))
        self.assertEqual(json.loads((work / "config" / "onebot11_123.json").read_text("utf-8"))["network"]["httpServers"],
                         [{"name": "keep"}])

    def test_pick_ports_distinct(self):
        p = configs.pick_ports()
        self.assertEqual(set(p), {"dashboard", "onebot", "napcat_webui"})
        self.assertEqual(len(set(p.values())), 3)

    def test_config_write_keeps_previous_valid_backup(self):
        path = self.dir / "config.json"
        configs._write(path, {"version": 1})
        configs._write(path, {"version": 2})
        configs._write(path, {"version": 3})
        self.assertEqual(json.loads(path.read_text("utf-8")), {"version": 3})
        self.assertEqual(json.loads(path.with_name("config.json.bak").read_text("utf-8")), {"version": 2})

    def test_config_replace_failure_keeps_original_and_cleans_staging(self):
        path = self.dir / "config.json"
        configs._write(path, {"keep": "原配置"})
        old = path.read_bytes()
        with mock.patch.object(os, "replace", side_effect=OSError("disk failure")):
            with self.assertRaises(OSError):
                configs._write(path, {"new": True})
        self.assertEqual(path.read_bytes(), old)
        self.assertEqual(list(self.dir.iterdir()), [path])

    def test_config_flush_failure_does_not_touch_original_or_backup(self):
        path = self.dir / "config.json"
        configs._write(path, {"version": 1})
        configs._write(path, {"version": 2})
        with mock.patch.object(os, "fsync", side_effect=OSError("disk full")):
            with self.assertRaises(OSError):
                configs._write(path, {"version": 3})
        self.assertEqual(json.loads(path.read_text("utf-8")), {"version": 2})
        self.assertEqual(json.loads(path.with_name("config.json.bak").read_text("utf-8")), {"version": 1})
        self.assertEqual({p.name for p in self.dir.iterdir()}, {"config.json", "config.json.bak"})

    def test_config_final_replace_failure_keeps_current_and_backup(self):
        path = self.dir / "config.json"
        configs._write(path, {"version": 1})
        configs._write(path, {"version": 2})
        replace = os.replace

        def fail_current(source, target):
            if Path(target) == path:
                raise OSError("disk failure")
            return replace(source, target)

        with mock.patch.object(os, "replace", side_effect=fail_current):
            with self.assertRaises(OSError):
                configs._write(path, {"version": 3})
        self.assertEqual(json.loads(path.read_text("utf-8")), {"version": 2})
        self.assertEqual(json.loads(path.with_name("config.json.bak").read_text("utf-8")), {"version": 2})
        self.assertEqual({p.name for p in self.dir.iterdir()}, {"config.json", "config.json.bak"})


class AnyAIConfigTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.secrets = configs.new_secrets()

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, **kw):
        configs.write_astrbot_config(self.dir, ports=PORTS, secrets=self.secrets, **kw)
        return json.loads((self.dir / "cmd_config.json").read_text(encoding="utf-8"))

    def test_openai_compatible_custom_service(self):
        c = self.write(ai_key="sk-custom", ai_preset="custom",
                       ai_base_url="https://my-gateway.example/v1", ai_model="my/model-v2")
        src = c["provider_sources"][0]
        self.assertEqual(src["provider"], "openai")
        self.assertEqual(src["type"], "openai_chat_completion")
        self.assertEqual(src["api_base"], "https://my-gateway.example/v1")
        self.assertEqual(src["key"], ["sk-custom"])
        self.assertEqual(c["provider"][0]["model"], "my/model-v2")

    def test_anthropic_native(self):
        c = self.write(ai_key="sk-ant", ai_preset="anthropic")
        src = c["provider_sources"][0]
        self.assertEqual(src["type"], "anthropic_chat_completion")
        self.assertEqual(src["api_base"], "https://api.anthropic.com")
        self.assertIn("anth_thinking_config", src)

    def test_local_model_without_key(self):
        c = self.write(ai_key="", ai_preset="ollama")
        self.assertEqual(c["provider_sources"][0]["api_base"], "http://127.0.0.1:11434/v1")
        self.assertEqual(c["provider_sources"][0]["key"], ["ollama"])

    def test_bad_values_rejected(self):
        with self.assertRaises(ValueError):
            configs.normalize_ai(base_url="ftp://x/v1", model="m")
        with self.assertRaises(ValueError):
            configs.normalize_ai(base_url="https://x/v1", model="")
        with self.assertRaises(ValueError):
            configs.normalize_ai(base_url="https://x/v1", model="m", ai_type="not_a_type")

    def test_legacy_signature_still_works(self):
        c = self.write(deepseek_key="sk-ds")
        self.assertEqual(c["provider_sources"][0]["key"], ["sk-ds"])
        self.assertEqual(c["provider"][0]["model"], "deepseek-flash")

    def test_text_model_leaves_modalities_empty(self):
        """回归：纯文本模型 modalities 必须留空。

        AstrBot runner 对非空 modalities（除非同时含 image+audio）会把本轮
        user 强制包成 content 数组；写 ["text"] 也会触发，反而触发
        glm-4-flash 读不到正文的 bug。replay_result.json 的 B/C 对照已证实。
        """
        for mdl in ("glm-4-flash-250414", "glm-4-flash", "deepseek-flash",
                    "Qwen/Qwen2.5-7B-Instruct", "qwen2.5:7b"):
            c = self.write(ai_key="sk-x", ai_preset="custom",
                           ai_base_url="https://x.example/v1", ai_model=mdl)
            self.assertEqual(c["provider"][0]["modalities"], [], mdl)
        self.assertTrue(c["agent_runner"]["config"]["misc"]["sanitize_context_by_modalities"])

    def test_no_patch_plugin_is_bundled(self):
        """修复已落到配置源头，默认安装不再带任何运行时补丁插件。"""
        from pathlib import Path
        p = Path(__file__).resolve().parents[1] / "vendor" / "dafeiyu-config-pack" / "plugins"
        banned = {"astrbot_plugin_dafeiyu_wirefix", "astrbot_plugin_dafeiyu_flatten",
                  "astrbot_plugin_dafeiyu_inbound", "astrbot_plugin_dafeiyu_ownerfix"}
        names = {x.name for x in p.iterdir() if x.is_dir()}
        self.assertFalse(names & banned, names & banned)
        self.assertTrue(hasattr(configs, "verify_wire_defaults"))

    def test_vision_must_be_explicit(self):
        """模型名里带 4v 也不再自动声明 image，避免把文本模型判成视觉模型。"""
        c = self.write(ai_key="sk-x", ai_preset="custom",
                       ai_base_url="https://x.example/v1", ai_model="glm-4v-flash")
        self.assertEqual(c["provider"][0]["modalities"], [])
        c2 = self.write(ai_key="sk-x", ai_preset="custom", vision=True,
                        ai_base_url="https://x.example/v1", ai_model="glm-4v-flash")
        self.assertEqual(c2["provider"][0]["modalities"], ["text", "image", "tool_use"])

    def test_runtime_proxy_written_to_source(self):
        c = self.write(ai_key="sk-x", ai_preset="groq", ai_proxy="10808")
        self.assertEqual(c["provider_sources"][0]["proxy"], "http://127.0.0.1:10808")


if __name__ == "__main__":
    unittest.main()
