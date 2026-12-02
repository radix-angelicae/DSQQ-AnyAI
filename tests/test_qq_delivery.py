"""v1.4.7：长数学题在 WebUI 正常、QQ 上「完全没回复」的发送侧修复回归。

根因不是生成预算（用户把 max_tokens 调到 163840 也没用），而是 QQ 官方
适配器默认 use_markdown=True：代码块 + LaTeX + 长答案会被平台以
「无效的 markdown 内容」/「消息过长或异常」拒收，AstrBot 的 markdown
fallback 只认「不允许发送原生 markdown」，其余 ServerError 直接抛，
respond.stage 又把发送异常吞掉打日志 —— QQ 上表现为静默无回复。

修复：QQ 官方适配器显式走纯文本 content；超长纯文本交给 AstrBot 原生
t2i 渲染成图片（富媒体），绕开文本长度上限。分段回复保持关闭。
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

SECRETS = {"dashboard_password": "Aa1" + "x" * 17,
           "jwt_secret": "ab" * 16,
           "onebot_token": "tok",
           "napcat_webui_token": "web"}
PORTS = {"dashboard": 6185, "onebot": 6199, "napcat_webui": 6099}


def official_config(**kw):
    d = Path(tempfile.mkdtemp()) / "astrbot" / "data"
    d.mkdir(parents=True)
    configs.write_astrbot_config(
        d, ports=PORTS, secrets=SECRETS, ai_key="sk-test", ai_preset="groq",
        platform="official", official_appid="appid", official_secret="secret", **kw)
    return d, json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))


def napcat_config(**kw):
    d = Path(tempfile.mkdtemp()) / "astrbot" / "data"
    d.mkdir(parents=True)
    configs.write_astrbot_config(
        d, ports=PORTS, secrets=SECRETS, ai_key="sk-test", ai_preset="groq", **kw)
    return d, json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))


class QQTextModeTest(unittest.TestCase):
    def test_qq_official_adapter_disables_markdown(self):
        d, cfg = official_config()
        adapters = [a for a in cfg["platform"] if a.get("id") == configs.PLATFORM_ID]
        self.assertEqual(len(adapters), 1)
        self.assertEqual(adapters[0]["type"], "qq_official")
        self.assertIs(adapters[0]["use_markdown"], False)

    def test_napcat_adapter_is_untouched(self):
        d, cfg = napcat_config()
        ad = next(a for a in cfg["platform"] if a.get("id") == configs.PLATFORM_ID)
        self.assertEqual(ad["type"], "aiocqhttp")
        self.assertNotIn("use_markdown", ad)

    def test_long_reply_image_fallback_defaults(self):
        d, cfg = official_config()
        self.assertIs(cfg["t2i"], True)
        self.assertEqual(cfg["t2i_word_threshold"], 800)
        self.assertEqual(cfg["t2i_strategy"], "remote")
        self.assertEqual(cfg["t2i_active_template"], "base")

    def test_threshold_keeps_short_replies_as_text(self):
        # 800 字以下不触发 t2i：普通聊天、非难题图片答案仍是纯文本。
        self.assertGreater(configs.QQ_T2I_DEFAULTS["t2i_word_threshold"], 500)
        self.assertLess(configs.QQ_T2I_DEFAULTS["t2i_word_threshold"], 2000)

    def test_user_disabled_t2i_is_preserved(self):
        d, cfg = official_config()
        cfg["t2i"] = False
        cfg["t2i_word_threshold"] = 99999
        (d / "cmd_config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(d)
        self.assertFalse(bad, bad)
        self.assertNotIn("t2i", fixed)  # 已有键，不覆盖
        after = json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))
        self.assertIs(after["t2i"], False)
        self.assertEqual(after["t2i_word_threshold"], 99999)
        # 再模拟一次「改 AI 设置」重写整份配置，用户显式关掉的值仍保留
        configs.write_astrbot_config(d, ports=PORTS, secrets=SECRETS,
                                     ai_key="sk-test", ai_preset="groq",
                                     platform="official", official_appid="appid",
                                     official_secret="secret")
        after2 = json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))
        self.assertIs(after2["t2i"], False)
        self.assertEqual(after2["t2i_word_threshold"], 99999)

    def test_segmented_reply_stays_off(self):
        """历史修复不能回流：分段回复仍关闭，长答案靠图片而不是刷屏。"""
        d, cfg = official_config()
        self.assertIs(cfg["platform_settings"]["segmented_reply"]["enable"], False)

    def test_verify_repairs_markdown_reverted_by_astrbot(self):
        d, cfg = official_config()
        ad = next(a for a in cfg["platform"] if a.get("id") == configs.PLATFORM_ID)
        ad["use_markdown"] = True
        cfg.pop("t2i")
        cfg.pop("t2i_word_threshold")
        (d / "cmd_config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(d)
        self.assertFalse(bad, bad)
        self.assertIn("platform.qq_official.use_markdown", fixed)
        self.assertIn("t2i", fixed)
        self.assertIn("t2i_word_threshold", fixed)
        after = json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))
        self.assertIs(next(a for a in after["platform"]
                           if a.get("id") == configs.PLATFORM_ID)["use_markdown"], False)
        self.assertIs(after["t2i"], True)
        # 幂等
        again, bad2 = configs.verify_wire_defaults(d)
        self.assertEqual(again, [])
        self.assertFalse(bad2)

    def test_verify_does_not_touch_foreign_adapters(self):
        d, cfg = official_config()
        cfg["platform"].append({"id": "mine", "type": "qq_official",
                                "enable": True, "use_markdown": True})
        (d / "cmd_config.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
        fixed, bad = configs.verify_wire_defaults(d)
        self.assertFalse(bad, bad)
        after = json.loads((d / "cmd_config.json").read_text(encoding="utf-8"))
        self.assertIs(next(a for a in after["platform"] if a["id"] == "mine")["use_markdown"], True)

    def test_provider_id_is_documented_as_internal(self):
        """后台显示的 deepseek/deepseek-flash 是兼容 ID，文档与状态页都要说清。"""
        src = (ROOT / "app" / "configs.py").read_text(encoding="utf-8")
        self.assertIn("热更新兼容用的标识，不是实际模型名", src)
        js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.assertIn("内部 ID", js)
        self.assertIn("ai_model", js)
        self.assertEqual(configs.CHAT_PROVIDER_ID, "deepseek/deepseek-flash")

    def test_installer_log_mentions_text_mode(self):
        src = (ROOT / "app" / "installer.py").read_text(encoding="utf-8")
        self.assertIn("QQ 文本模式 + 长答案兜底", src)


if __name__ == "__main__":
    unittest.main()
