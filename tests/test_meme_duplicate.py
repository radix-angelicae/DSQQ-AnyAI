"""两处现场问题的回归（2026-11-29 17:39~18:00 日志）：

1) 重复回复：日志里同一轮出现两条 Prepare to send，中间夹着
   `Agent 使用工具: ['send_meme']` -> 工具结果回灌 -> 再生成一条。
   根因是 meme_manager 的 generation.emotion.llm.enabled=True 让模型调
   send_meme；AstrBot tool_loop_agent_runner 会把工具结果回灌再跑一轮 LLM。
   修法：向导 / info / 提交 / 安装 全链默认关，表情包改走概率被动发送。

2) 诊断包导出失败：`Diagnostic export failed: PermissionError`。
   安装期预建 data/logs 并试写，失败只提示不阻塞。
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))

import configs  # noqa: E402
import personalize  # noqa: E402


class DefaultOffTest(unittest.TestCase):
    """默认值必须全链一致为 False，任一处漏改都会把重复回复带回来。"""

    def test_personalize_signature_default(self):
        self.assertIs(personalize.apply_local_features.__kwdefaults__["meme_llm"], False)

    def test_server_info_default(self):
        srv = (ROOT / "app" / "server.py").read_text(encoding="utf-8")
        self.assertIn('"meme_llm": bool(data.get("meme_llm", False)),', srv)
        self.assertIn('"install_memes": bool(data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES))', srv)
        self.assertIn('bool(self.state.data.get("meme_llm", False))', srv)
        self.assertIn('DEFAULT_INSTALL_MEMES', srv)
        self.assertNotIn('data.get("meme_llm", True)', srv)

    def test_installer_default(self):
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn('meme_llm=bool(st.data.get("meme_llm", False))', ins)

    def test_frontend_default_unchecked(self):
        js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn('S.info.meme_llm === true ? "checked" : ""', js)
        self.assertIn('aiEl("meme_llm").checked : false', js)
        self.assertIn('默认关', js)
        self.assertIn('发两遍', js)

    def test_explicit_true_still_respected(self):
        """用户明确勾选过 True 时不能被新默认值抹掉。"""
        with tempfile.TemporaryDirectory() as d:
            pack = Path(d) / "settings"
            pack.mkdir()
            (pack / "pack.json").write_text(json.dumps({
                "plugins": [{"name": "meme_manager", "config": {}}]
            }, ensure_ascii=False), encoding="utf-8")
            changed = personalize.apply_local_features(Path(d), meme_llm=True)
            self.assertEqual(changed, ["meme_manager"])
            conf = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
            self.assertIs(conf["plugins"][0]["config"]["generation.emotion.llm.enabled"], True)


class PackBehaviorTest(unittest.TestCase):
    def test_default_pack_disables_llm_meme(self):
        with tempfile.TemporaryDirectory() as d:
            pack = Path(d) / "settings"
            pack.mkdir()
            (pack / "pack.json").write_text(json.dumps({
                "plugins": [{"name": "meme_manager", "config": {}}]
            }, ensure_ascii=False), encoding="utf-8")
            personalize.apply_local_features(Path(d))
            conf = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
            self.assertIs(conf["plugins"][0]["config"]["generation.emotion.llm.enabled"], False)

    def test_idempotent(self):
        with tempfile.TemporaryDirectory() as d:
            pack = Path(d) / "settings"
            pack.mkdir()
            (pack / "pack.json").write_text(json.dumps({
                "plugins": [{"name": "meme_manager", "config": {}}]
            }, ensure_ascii=False), encoding="utf-8")
            self.assertEqual(personalize.apply_local_features(Path(d)), ["meme_manager"])
            self.assertEqual(personalize.apply_local_features(Path(d)), [])

    def test_passive_emotion_probability_kept(self):
        """关掉 LLM 工具后，表情包仍靠概率被动发，功能不丢。"""
        raw = json.loads((ROOT / "vendor" / "dafeiyu-config-pack" / "settings" / "pack.json")
                         .read_text(encoding="utf-8"))
        meme = next(p for p in raw["plugins"] if p.get("name") == "meme_manager")
        conf = meme["config"]
        self.assertIs(conf["generation.emotion.llm.enabled"], False)
        self.assertGreater(conf["generation.emotion.probability"], 0)
        self.assertEqual(conf["generation.emotion.max_memes_per_message"], 1)


class DataWritableTest(unittest.TestCase):
    def test_creates_dirs_and_probe_is_removed(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d) / "astrbot" / "data"
            ok, why = configs.ensure_data_writable(base)
            self.assertTrue(ok, why)
            self.assertTrue((base / "logs").is_dir())
            self.assertFalse((base / "logs" / ".dsqq_write_probe").exists())

    def test_existing_dir_is_ok(self):
        with tempfile.TemporaryDirectory() as d:
            base = Path(d)
            (base / "logs").mkdir()
            ok, why = configs.ensure_data_writable(base)
            self.assertTrue(ok, why)

    def test_permission_error_is_reported_not_raised(self):
        from unittest import mock
        with mock.patch.object(Path, "write_text", side_effect=PermissionError("denied")):
            ok, why = configs.ensure_data_writable(Path("C:/fake"))
        self.assertFalse(ok)
        self.assertIn("denied", why)

    def test_installer_records_failure_without_blocking(self):
        ins = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("configs.ensure_data_writable", ins)
        self.assertIn('st.data["data_writable"] = ok', ins)
        self.assertIn('data_writable_error', ins)


if __name__ == "__main__":
    unittest.main()
