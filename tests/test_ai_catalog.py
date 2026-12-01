"""AI 选择页按《国内外免费AI_API完整清单》2026-11-30 版完善后的回归。

重点锁死三件最容易回退的事：
1. 四类免费口径（permanent / grant / trial / expired）不能混为一谈；
2. 清单点名的失效项必须从推荐里降级，且给出替代建议；
3. 之前给用户的两条错误说法（GitHub Models 还有试用层、Mistral 已不含 API）
   必须被更正。
"""
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT / "app") not in sys.path:
    sys.path.insert(0, str(ROOT / "app"))
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import ai_catalog as catalog  # noqa: E402
import configs  # noqa: E402


class CatalogShapeTest(unittest.TestCase):
    def setUp(self):
        self.presets = configs.AI_PRESETS
        self.by_id = {p["id"]: p for p in self.presets}

    def test_ids_unique(self):
        ids = [p["id"] for p in self.presets]
        self.assertEqual(len(ids), len(set(ids)))
        # 47 个清单预设 + 3 个「账号登录」入口 + 12 个本地模型增补
        # （1 个 Qwen3-VL-8B-Instruct + 11 个 ≤4B 小模型）
        self.assertEqual(len(ids), 62)

    def test_account_login_presets(self):
        """三家主流账号登录：不填 API Key，指向本机桥接，元数据齐全。"""
        import account_bridge as bridge
        want = {"account_gemini": "gemini", "account_claude": "claude", "account_codex": "codex"}
        for pid, provider in want.items():
            with self.subTest(pid=pid):
                p = self.by_id[pid]
                self.assertEqual(p["auth_mode"], "account")
                self.assertEqual(p["bridge_provider"], provider)
                self.assertIs(p["need_key"], False)
                self.assertEqual(p["group"], "account")
                self.assertEqual(p["base_url"], bridge.base_url(p["bridge_port"]))
                self.assertTrue(p["caveat"], "必须写明订阅与条款风险")
        # 前端用的精简表要把账号步骤与免责声明一起下发，且绝不含任何凭据
        pub = {p["id"]: p for p in configs.ai_public()}
        for pid in want:
            self.assertTrue(pub[pid]["account_steps"])
            self.assertTrue(pub[pid]["account_disclaimer"])
        # 下发的是选型元数据，绝不能带任何凭据字段（文案里提到 access_token 是允许的）
        for p in configs.ai_public():
            self.assertFalse({k.lower() for k in p} &
                             {"credential", "account_credential", "access_token", "refresh_token"})

    def test_every_preset_has_catalog_fields(self):
        for p in self.presets:
            with self.subTest(pid=p["id"]):
                for k in ("tier", "free", "context", "vision", "tools", "structured",
                          "caveat", "alt", "disabled", "endpoint_unverified",
                          "verified", "note", "group", "pull", "vram"):
                    self.assertIn(k, p, (p["id"], k))
                self.assertIn(p["tier"], catalog.TIERS, p["id"])
                self.assertEqual(p["verified"], "2026-11-30")
                self.assertIsInstance(p["vision"], bool)
                self.assertIsInstance(p["tools"], bool)
                self.assertIsInstance(p["disabled"], bool)

    def test_permanent_tier_is_fully_documented(self):
        permanent = [p for p in self.presets if p["tier"] == "permanent"]
        self.assertGreaterEqual(len(permanent), 12)
        for p in permanent:
            with self.subTest(pid=p["id"]):
                self.assertTrue(p["free"], "长期免费层必须写清额度")
                if p["id"] != "zhipu_vl":  # 清单明确写「上下文未查到」
                    self.assertTrue(p["context"])
                    self.assertNotEqual(p["context"], "未查到")
                self.assertTrue(p["caveat"], "必须写清实名/绑卡/数据训练等前置条件")

    def test_expired_tier_is_disabled_with_alternative(self):
        expired = [p for p in self.presets if p["tier"] == "expired"]
        self.assertGreaterEqual(len(expired), 4)
        for p in expired:
            with self.subTest(pid=p["id"]):
                self.assertTrue(p["disabled"])
                self.assertTrue(p["alt"])
                self.assertEqual(p["free"], "")
        ids = {p["id"] for p in expired}
        for must in ("github_models", "meta_llama", "glm45_flash", "groq_llama"):
            self.assertIn(must, ids, must)

    def test_grant_trial_are_not_marked_permanent(self):
        # minimax / siliconflow 是 2026-11-30 二次复核后从 paid / permanent 改过来的
        for pid in ("dashscope", "volcengine", "moonshot", "cerebras", "cohere",
                    "huggingface", "anthropic", "openai", "together", "minimax", "siliconflow"):
            p = self.by_id[pid]
            self.assertIn(p["tier"], ("grant", "trial"), pid)
            self.assertTrue(p["free"], pid)

    def test_paid_has_no_free_text(self):
        for pid in ("deepseek", "deepinfra", "xai"):
            p = self.by_id[pid]
            self.assertEqual(p["tier"], "paid", pid)
            self.assertEqual(p["free"], "", pid)
            self.assertTrue(p["caveat"])

    def test_custom_is_last_and_selectable(self):
        self.assertEqual(self.presets[-1]["id"], "custom")
        self.assertEqual(self.by_id["custom"]["tier"], "custom")
        self.assertFalse(self.by_id["custom"]["disabled"])

    def test_apply_is_idempotent(self):
        before = [(p["id"], p["tier"], p["label"]) for p in self.presets]
        n = len(self.presets)
        catalog.apply(self.presets)
        catalog.apply(self.presets)
        self.assertEqual(len(self.presets), n)
        self.assertEqual([(p["id"], p["tier"], p["label"]) for p in self.presets], before)


class OfficialFactsTest(unittest.TestCase):
    """逐条对齐清单主表 / 避坑表，防止旧文案悄悄回流。"""

    def setUp(self):
        self.by_id = {p["id"]: p for p in configs.AI_PRESETS}

    def test_zhipu_uses_current_free_models(self):
        z = self.by_id["zhipu"]
        self.assertEqual(z["model"], "glm-4.7-flash")
        self.assertEqual(z["tier"], "permanent")
        self.assertIn("200K", z["context"])
        self.assertTrue(z["tools"])
        self.assertFalse(z["vision"])
        self.assertIn("不强制实名", z["caveat"])
        vl = self.by_id["zhipu_vl"]
        self.assertEqual(vl["model"], "glm-4.6v-flash")
        self.assertTrue(vl["vision"] and vl["tools"])
        # 旧编码单列成失效项，不留在主推荐里
        self.assertEqual(self.by_id["glm45_flash"]["tier"], "expired")

    def test_groq_rate_limits_and_org_quota(self):
        g = self.by_id["groq"]
        for needle in ("30 RPM", "1K RPD", "8K TPM", "200K TPD", "按组织共享"):
            self.assertIn(needle, g["free"] + g["caveat"], needle)
        self.assertEqual(g["model"], "openai/gpt-oss-120b")
        vl = self.by_id["groq_qwen_vl"]
        self.assertTrue(vl["vision"] and vl["tools"])
        self.assertIn("262K", vl["context"])
        self.assertEqual(self.by_id["groq_llama"]["tier"], "expired")

    def test_gemini_only_hydrogen_is_free(self):
        g = self.by_id["gemini"]
        self.assertEqual(g["model"], "gemini-4-hydrogen")
        self.assertEqual(g["tier"], "permanent")
        self.assertIn("1M", g["context"])
        self.assertTrue(g["vision"] and g["tools"])
        self.assertIn("唯一", g["label"] + g["caveat"])
        self.assertIn("用于改进", g["caveat"])

    def test_github_models_is_expired_not_trial(self):
        g = self.by_id["github_models"]
        self.assertEqual(g["tier"], "expired")
        self.assertTrue(g["disabled"])
        self.assertIn("2026-07-30", g["caveat"])
        self.assertIn("Groq", g["alt"])
        self.assertIn("已作废", g["caveat"])  # 明确告诉用户旧说法不再成立
        self.assertNotIn("试用层", g["caveat"])

    def test_mistral_free_mode_still_exists(self):
        """更正旧说法：Free mode 仍在，只是不再公布额度数字。"""
        m = self.by_id["mistral"]
        self.assertEqual(m["tier"], "permanent")
        self.assertIn("Free mode", m["free"])
        self.assertIn("不公布数字", m["caveat"])
        self.assertIn("2026-10-07", m["caveat"])

    def test_cerebras_is_card_required_trial(self):
        c = self.by_id["cerebras"]
        self.assertEqual(c["tier"], "trial")
        self.assertIn("绑卡", c["caveat"])
        self.assertIn("30 天", c["free"])
        self.assertIn("常驻免费层", c["caveat"])

    def test_openai_100_dollars_is_usage_limit_not_credit(self):
        o = self.by_id["openai"]
        self.assertEqual(o["tier"], "trial")
        self.assertIn("Usage limits", o["caveat"])
        self.assertIn("不往余额", o["caveat"])
        self.assertIn("不是送钱", o["caveat"] + (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8"))
        a = self.by_id["anthropic"]
        self.assertEqual(a["tier"], "grant")
        self.assertIn("无面向新注册用户的常驻免费层", a["caveat"])

    def test_domestic_permanent_free_are_all_present(self):
        # siliconflow 的对话类免费已取消，二次复核后不再算①类长期免费层
        for pid, region in (("zhipu", "cn"), ("zhipu_vl", "cn"),
                            ("qianfan_free", "cn"), ("spark_lite", "cn"),
                            ("longcat", "cn"), ("longcat_omni", "cn")):
            p = self.by_id[pid]
            self.assertEqual(p["region"], region, pid)
            self.assertEqual(p["tier"], "permanent", pid)
        # Spark Lite 明确不支持工具/识图，别让用户拿它跑表情包工具链
        s = self.by_id["spark_lite"]
        self.assertFalse(s["tools"])
        self.assertFalse(s["vision"])
        self.assertIn("Function Call", s["caveat"])

    def test_overseas_permanent_free_are_all_present(self):
        for pid in ("groq", "groq_qwen_vl", "groq_gptoss20b", "gemini",
                    "openrouter", "cloudflare", "nvidia_nim", "mistral", "sambanova"):
            self.assertEqual(self.by_id[pid]["region"], "overseas", pid)
            self.assertEqual(self.by_id[pid]["tier"], "permanent", pid)
        nim = self.by_id["nvidia_nim"]
        self.assertIn("prototype only", nim["caveat"])

    def test_free_vision_plus_tools_combo(self):
        combo = [p for p in configs.AI_PRESETS
                 if p["tier"] == "permanent" and p["vision"] and p["tools"]]
        ids = {p["id"] for p in combo}
        for must in ("zhipu_vl", "longcat_omni", "groq_qwen_vl", "gemini", "nvidia_nim"):
            self.assertIn(must, ids, must)
        self.assertGreaterEqual(len(combo), 5)

    def test_avoid_and_grant_lists(self):
        self.assertEqual(len(catalog.AVOID_LIST), 13)
        self.assertEqual(len(catalog.GRANT_LIST), 20)
        self.assertIn("GitHub Models", [x[0] for x in catalog.AVOID_LIST])
        self.assertIn("Cerebras 常驻免费层", [x[0] for x in catalog.AVOID_LIST])


class Recheck20261130Test(unittest.TestCase):
    """2026-11-30 二次复核：被证伪的旧文案不能悄悄回流。"""

    def setUp(self):
        self.by_id = {p["id"]: p for p in configs.AI_PRESETS}

    def test_siliconflow_is_no_longer_a_permanent_free_llm(self):
        s = self.by_id["siliconflow"]
        self.assertEqual(s["tier"], "grant")
        self.assertIn("对话类", s["free"] + s["caveat"])
        self.assertIn("14 元", s["free"])
        self.assertIn("工具类", s["free"])
        self.assertTrue(s["alt"])

    def test_minimax_has_a_one_off_new_user_credit(self):
        m = self.by_id["minimax"]
        self.assertEqual(m["tier"], "grant")
        self.assertIn("15 元", m["free"])
        self.assertNotIn("核实结论为", m["caveat"])

    def test_spark_lite_uses_qps_not_concurrency(self):
        s = self.by_id["spark_lite"]
        self.assertIn("QPS", s["free"])
        self.assertNotIn("20 并发", s["free"])

    def test_longcat_official_quota_is_documented(self):
        l = self.by_id["longcat"]
        self.assertIn("5,000,000", l["caveat"])
        self.assertIn("误传", l["caveat"])

    def test_recheck_adds_late_november_changes_and_missing_entries(self):
        names = [x[0] for x in catalog.AVOID_LIST]
        for must in ("百度千帆 7 款模型", "阿里云百炼 qwen4-max-preview",
                     "PPIO 派欧云 3 款模型", "硅基流动对话类小模型免费"):
            self.assertIn(must, names)
        grants = [x[0] for x in catalog.GRANT_LIST]
        for must in ("腾讯混元 Lite / TokenHub", "魔搭 ModelScope", "书生·浦语 InternLM"):
            self.assertIn(must, grants)

    def test_unverified_claims_are_explicitly_marked(self):
        step = [x for x in catalog.AVOID_LIST if "阶跃" in x[0]][0]
        self.assertIn("待核实", step[1])
        self.assertIn("官方一手佐证", self.by_id["mistral"]["caveat"])
        self.assertIn("口径冲突", self.by_id["openai"]["caveat"])
        self.assertIn("待核实", self.by_id["zhipu"]["caveat"])


class PublicApiTest(unittest.TestCase):
    def test_ai_public_exposes_new_fields(self):
        pub = configs.ai_public()
        for p in pub:
            with self.subTest(pid=p["id"]):
                for k in ("tier", "context", "structured", "caveat", "alt",
                          "disabled", "endpoint_unverified", "verified"):
                    self.assertIn(k, p, (p["id"], k))
        disabled = [p for p in pub if p["disabled"]]
        self.assertTrue(disabled)
        self.assertTrue(all(p["tier"] == "expired" for p in disabled))

    def test_local_models_untouched(self):
        models = [p for p in configs.ai_public() if p["group"] == "model"]
        self.assertEqual(len(models), 21)
        self.assertTrue(all(p["tier"] == "local" for p in models))
        self.assertEqual(sum(1 for p in models if p["vision"]), 6)
        # 本地预设的 note 是调参说明，不能被通用时效提示覆盖
        q = next(p for p in models if p["id"] == "local_qwen3_8b")
        self.assertIn("max_tokens", q["note"])
        self.assertNotIn("pricing 与 rate-limits", q["note"])
        self.assertTrue(all(p["caveat"] for p in models))

    def test_local_models_split_by_vram_class(self):
        """9 个 7–9B 标准档 + 12 个 ≤4B 小档；一律不许混进 >12GB 的大模型。"""
        models = [p for p in configs.ai_public() if p["group"] == "model"]
        small = [p for p in models if p["size_class"] == "small"]
        standard = [p for p in models if p["size_class"] == "standard"]
        self.assertEqual(len(small), 12)
        self.assertEqual(len(standard), 9)
        self.assertTrue(all(p["size_class"] in ("small", "standard") for p in models))
        # 禁止 14B / 27B / 30B / 32B 这类超过 12G 显存的尺寸
        for p in models:
            with self.subTest(pid=p["id"]):
                self.assertNotRegex(p["model"], r"(?i)(14b|27b|30b|32b|70b|235b)")
                self.assertTrue(p["vram"])
        # 8G 档权重上限：Q4 后都 ≤ 3.4GB（gemma3:4b 含视觉塔）
        import re
        def gb(v):
            m = re.search(r"(\d+(?:\.\d+)?)\s*(GB|MB)", v)
            self.assertIsNotNone(m, v)
            return float(m.group(1)) / (1024 if m.group(2) == "MB" else 1)
        self.assertLessEqual(max(gb(p["vram"]) for p in small), 3.4)

    def test_qwen3_vl_instruct_is_a_separate_checkpoint(self):
        """用户点名要的 Instruct 版必须和 Thinking 版是两套不同 tag / 权重。"""
        by_id = {p["id"]: p for p in configs.ai_public()}
        thinking = by_id["local_qwen3_vl_8b"]
        instruct = by_id["local_qwen3_vl_8b_instruct"]
        self.assertEqual(thinking["model"], "qwen3-vl:8b")
        self.assertEqual(instruct["model"], "qwen3-vl:8b-instruct")
        self.assertNotEqual(thinking["model"], instruct["model"])
        self.assertTrue(thinking["vision"] and instruct["vision"])
        self.assertTrue(thinking["tools"] and instruct["tools"])
        self.assertIn("thinking", thinking["note"].lower() + thinking["label"])
        self.assertIn("秒回", instruct["note"] + instruct["label"])
        self.assertIn("qwen3-vl:8b-instruct", instruct["pull"])
        # Instruct 不写思维链，不该被误判成 thinking 模型补 max_tokens
        self.assertEqual(configs.custom_extra_body_for(instruct["model"], instruct["base_url"]), {})
        self.assertEqual(configs.custom_extra_body_for(thinking["model"], thinking["base_url"]),
                         {"max_tokens": configs.LOCAL_THINKING_MAX_TOKENS})

    def test_normalize_still_works_for_new_presets(self):
        for p in configs.AI_PRESETS:
            if not p["base_url"]:
                continue
            with self.subTest(pid=p["id"]):
                out = configs.normalize_ai(preset_id=p["id"], base_url=p["base_url"],
                                           model=p["model"])
                self.assertEqual(out["model"], p["model"])


class FrontendCatalogTest(unittest.TestCase):
    def setUp(self):
        self.js = (ROOT / "app" / "web" / "app.js").read_text(encoding="utf-8")
        self.css = (ROOT / "app" / "web" / "app.css").read_text(encoding="utf-8")

    def test_groups_by_tier_not_just_region(self):
        for needle in ("★ 长期免费 · 国内直连（推荐）",
                       "★ 长期免费 · 海外（多数需代理）",
                       "赠额 / 限时试用（非永久，别写进长期配置）",
                       "仅付费 / 主流服务",
                       "⚠ 已失效 · 别再选（仅作提醒）",
                       "自定义"):
            self.assertIn(needle, self.js, needle)

    def test_tag_and_disabled_option(self):
        self.assertIn('case "permanent": return " · 长期免费"', self.js)
        self.assertIn('case "expired": return " · ⚠已失效"', self.js)
        self.assertIn('${p.disabled ? " disabled" : ""}', self.js)

    def test_detail_card_rendered_and_updated(self):
        for needle in ('id="ai-preset-detail"', "function renderPresetDetail",
                       'const el = $("#ai-preset-detail")',
                       "renderPresetDetail(currentPreset());",
                       "renderPresetDetail(p);",
                       "AI_TIER_LABEL", "前置条件 / 风险", "替代建议",
                       "⚠ 端点待核对"):
            self.assertIn(needle, self.js, needle)
        for needle in (".preset-detail", ".pd-badge.permanent", ".pd-badge.expired", ".pd-row"):
            self.assertIn(needle, self.css, needle)

    def test_help_has_four_tiers_and_avoid_list(self):
        for needle in ("① 长期免费层", "② 一次性赠额", "③ 限时试用", "④ 已失效",
                       "GLM-4.7-Flash", "GLM-4.6V-Flash", "ERNIE-Speed",
                       "Spark Lite", "LongCat", "NVIDIA NIM", "Nemotron",
                       "GitHub Models", "Meta Llama API", "2026-07-30",
                       "2026-08-16", "2026-10-07", "2026-11-30",
                       "Used to improve our products", "402", "429",
                       "prototype only", "按组织共享"):
            self.assertIn(needle, self.js, needle)

    def test_stale_claims_are_gone(self):
        for stale in ("<b>GitHub Models</b>：试用层，约 15 次/分、150 次/天",
                      "Mistral 免费模式不再含 API",
                      "让她能主动发表情包 / 调用工具</b>：默认勾",
                      "标「有免费层」的预设"):
            self.assertNotIn(stale, self.js, stale)
        self.assertIn("<b>让模型自己挑表情包</b>：默认关", self.js)

    def test_fallback_presets_have_tier(self):
        """假向导 / 单测环境用的兜底表也要能正确分组。"""
        seg = self.js.split("const AI_PRESET_FALLBACK = [", 1)[1].split("];", 1)[0]
        self.assertGreaterEqual(seg.count('tier:"'), 8)
        self.assertIn('tier:"expired"', seg)
        self.assertIn('tier:"custom"', seg)
        self.assertIn('disabled:true', seg)


if __name__ == "__main__":
    unittest.main()
