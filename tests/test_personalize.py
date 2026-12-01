import json
import os
import shutil
import tempfile
import unittest
from pathlib import Path
from unittest import mock

import personalize

PACK = Path(__file__).resolve().parent.parent / "vendor" / "dafeiyu-config-pack"


class PersonalizeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.pack = Path(self.tmp.name) / "pack"
        shutil.copytree(PACK, self.pack)

    def tearDown(self):
        self.tmp.cleanup()

    def persona(self):
        return (self.pack / "persona" / "QQBotAI.md").read_text(encoding="utf-8")

    def pack_json(self):
        return json.loads((self.pack / "settings" / "pack.json").read_text(encoding="utf-8"))

    def test_default_profile_reads_pack(self):
        p = personalize.default_profile(self.pack)
        self.assertEqual(p["name"], "小Q")
        self.assertTrue(p["persona"].startswith("你是小Q"))
        self.assertIn("憨萌软糯", p["voice"])
        # 表情包默认不安装：两套都不勾，校验也不要求「至少留一套」
        self.assertEqual(p["memes"], {"blue-fat-fish-meme-pack": False, "deepseek-fanart-meme-pack": False})
        on = personalize.default_profile(self.pack, install_memes=True)
        self.assertEqual(on["memes"], {"blue-fat-fish-meme-pack": True, "deepseek-fanart-meme-pack": True})
        self.assertEqual(len(personalize.VOICE_PRESETS), 3)

    def test_rename_and_voice_written(self):
        p = personalize.default_profile(self.pack, install_memes=True)
        p.update(name="小鲸", voice="温柔的大姐姐", memes={"blue-fat-fish-meme-pack": False, "deepseek-fanart-meme-pack": True})
        personalize.apply_profile(self.pack, p, install_memes=True)
        text = self.persona()
        self.assertTrue(text.startswith("你是小鲸"))
        self.assertNotIn("小Q", text)
        self.assertIn("{OWNER_QQ}", text)
        pj = self.pack_json()
        self.assertEqual(pj["voice"]["doubao"]["persona"], "温柔的大姐姐")
        self.assertEqual({m["id"]: m["use"] for m in pj["meme_packs"]},
                         {"blue-fat-fish-meme-pack": False, "deepseek-fanart-meme-pack": True})
        # 关掉的那套不能还是默认主套，否则 meme_manager 默认规则会选到它
        self.assertTrue(next(m for m in pj["meme_packs"] if m["use"])["default"])

    def test_owner_placeholder_restored(self):
        p = personalize.default_profile(self.pack)
        p["persona"] = "你是小鲸，很懒。"
        personalize.apply_profile(self.pack, p)
        self.assertIn("{OWNER_QQ}", self.persona())

    def test_at_least_one_meme_pack(self):
        p = personalize.default_profile(self.pack)
        p["memes"] = {k: False for k in p["memes"]}
        # 默认不装：一套都不选也必须能提交，绝不能报「至少留一套」
        personalize.apply_profile(self.pack, p)
        self.assertTrue(all(not m["use"] for m in self.pack_json()["meme_packs"]))
        # 只有明确开启安装，才要求至少勾一套
        with self.assertRaises(ValueError):
            personalize.apply_profile(self.pack, p, install_memes=True)

    def test_default_install_memes_disables_send_probability(self):
        changed = personalize.apply_local_features(self.pack)
        self.assertEqual(changed, ["meme_manager"])
        conf = next(x for x in self.pack_json()["plugins"] if x["name"] == "meme_manager")["config"]
        self.assertEqual(conf["generation.emotion.probability"], 0)
        self.assertFalse(conf["generation.emotion.llm.enabled"])
        # 幂等
        self.assertEqual(personalize.apply_local_features(self.pack), [])
        # 开启后恢复默认 35，且幂等
        self.assertEqual(personalize.apply_local_features(self.pack, install_memes=True), ["meme_manager"])
        conf = next(x for x in self.pack_json()["plugins"] if x["name"] == "meme_manager")["config"]
        self.assertEqual(conf["generation.emotion.probability"], 35)
        self.assertEqual(personalize.apply_local_features(self.pack, install_memes=True), [])

    def test_empty_name_rejected(self):
        p = personalize.default_profile(self.pack)
        p["name"] = "  "
        with self.assertRaises(ValueError):
            personalize.apply_profile(self.pack, p)

    def test_profile_keeps_previous_persona_and_pack(self):
        profile = personalize.default_profile(self.pack)
        persona_path, pack_path = self.pack / personalize.PERSONA, self.pack / personalize.PACK_JSON
        previous = {path: path.read_bytes() for path in (persona_path, pack_path)}
        profile.update(name="小鲸", voice="温柔")
        personalize.apply_profile(self.pack, profile)
        for path, content in previous.items():
            self.assertEqual(path.with_name(path.name + ".bak").read_bytes(), content)

    def test_profile_replace_failure_keeps_valid_pack(self):
        profile = personalize.default_profile(self.pack)
        path = self.pack / personalize.PACK_JSON
        previous = path.read_bytes()
        replace = os.replace

        def fail_pack(source, target):
            if Path(target) == path:
                raise OSError("disk failure")
            return replace(source, target)

        with mock.patch.object(os, "replace", side_effect=fail_pack):
            with self.assertRaises(OSError):
                personalize.apply_profile(self.pack, profile)
        self.assertEqual(path.read_bytes(), previous)

    def test_answers_have_no_plain_secrets(self):
        sec = Path(self.tmp.name) / "sec"
        ans = Path(self.tmp.name) / "a.json"
        personalize.write_answers(ans, base_url="http://127.0.0.1:6185", username="dafeiyu", password="Pw123456789",
                                  owner_qq="123456", secrets_dir=sec, sf_key="sf-key-xyz", app_id="app1",
                                  token="tok-abc")
        raw = ans.read_text(encoding="utf-8")
        for s in ("Pw123456789", "sf-key-xyz", "tok-abc"):
            self.assertNotIn(s, raw)
        a = json.loads(raw)
        self.assertEqual((a["memory"], a["voice"], a["owner_qq"], a["volc_app_id"]), ("2", "3", "123456", "app1"))
        self.assertIs(a["install_memes"], False)
        personalize.write_answers(ans, base_url="http://127.0.0.1:6185", username="u", password="p",
                                  owner_qq="123456", secrets_dir=Path(self.tmp.name) / "sec2",
                                  sf_key="", app_id="", token="", install_memes=True)
        self.assertIs(json.loads(ans.read_text(encoding="utf-8"))["install_memes"], True)
        self.assertEqual(Path(a["password_file"]).read_text(encoding="utf-8"), "Pw123456789")
        self.assertEqual(Path(a["siliconflow_key_file"]).read_text(encoding="utf-8"), "sf-key-xyz")
        self.assertEqual(Path(a["volc_access_token_file"]).read_text(encoding="utf-8"), "tok-abc")


if __name__ == "__main__":
    unittest.main()
