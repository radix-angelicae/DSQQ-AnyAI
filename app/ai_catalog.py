"""AI 服务商选型目录 —— 按《国内外免费AI_API完整清单》2026-11-30 版核实。

设计说明
--------
`configs.py` 里的 AI_PRESETS 是最初的基础表（地址 / 模型名 / 凭证提示），
本模块只负责往上叠加「选型元数据」，不改动那些基础字段的语义：

    tier           免费口径：permanent / grant / trial / expired / paid / custom / local
    free           额度与速率的简短说明
    context        总上下文（或「输入上限」）
    vision/tools   是否识图 / 是否支持 function calling
    structured     结构化输出能力
    caveat         前置条件与风险（实名、绑卡、数据训练、按组织共享配额…）
    alt            已失效项的替代建议
    disabled       失效项在下拉里不可选
    endpoint_unverified  清单未给可核对端点，地址和模型名需以控制台当日值为准

四类免费口径严格按清单主表判定：
  ① permanent 定价页标 Free/0 且无截止日
  ② grant     注册/实名后一次性赠额，用完即止
  ③ trial     写明活动期、天数或需绑卡领取
  ④ expired   官方公告下线 / 改绑卡试用 / 改预充值

清单是二手核实材料，所有模型名、额度、端点在接入当天都应回官方
pricing 与 rate-limits 两页复核；本模块不替厂商编造未公布的数字。

二次复核（2026-11-30，见《免费AI清单二次复核说明.md》）
----------------------------------------------------------
重新独立检索官方页与 2026-11 第三方汇总后，对人手填的清单做了修正：
  - 证实：智谱 GLM-4.7-Flash / 4.6V-Flash、GLM-4.5-Flash 1/30 下线、
    GitHub Models 7/30 退役、Meta Llama API 7/6 停预览、Cerebras 绑卡
    $5/30 天、Cloudflare 10000 Neurons/天、OpenRouter 20RPM/50RPD、
    Groq 免费限额与 8/16 Llama 下线、Gemini 4 Hydrogen 免费层、
    LongCat 官方 500 万/天（最高 1.2 亿）、SambaNova 20/20/20 万。
  - 修正：硅基流动对话类免费已取消（改 grant）、MiniMax 有 15 元新客券
    （改 grant）、Spark Lite 是 QPS=2 而非 20/40 并发、GitHub Models
    公告是 7/1 而非 7/16+7/23、GLM-4-Flash 是否同步下线无一手佐证。
  - 新增：2026-11 下旬千帆 / 百炼 / PPIO 的退役提醒与遗漏免费入口。
  - 仍缺一手佐证（保留原文但标注）：Mistral 10/07 改版日期、
    Anthropic 订阅额度、Gemini 4 非 Hydrogen 档、Together Free 端点、
    HF $0.10/月、阶跃星辰 Step Plan、OpenAI $5 赠金是否取消。

三次复核（2026-12-02，见《免费AI清单三次复核说明.md》）
----------------------------------------------------------
起因：用户实测 GLM-4.7-Flash 与 GLM-4.6V-Flash 连续 429，怀疑免费层已失效。
  - **智谱两个免费模型均未下线、仍 0 元**：2026-12-01 官方定价页免费清单
    （文本 4.7-Flash / GLM-4-Flash-250414 / GLM-Z1-Flash，视觉 4.6V-Flash /
    GLM-4V-Flash / 4.1V-Thinking-Flash）仍在列。429 是限流/过载，不是额度耗尽：
    官方错误码表 1302 账户速率限制、1305 模型访问量过大、1308/1310 周期上限、
    1113 欠费也返回 429。官方未公布免费档并发数值，以控制台「速率限制」为准。
  - 修正：Mistral Free mode 自 2026-12-01 起**不含任何免费月度 API 用量**
    （多来源一致，官方 tier 页本轮未能直连），从 permanent 降为 expired/disabled；
    Gemini 免费层不止 Hydrogen 一档（12-01 名单 15 个免费模型，
    Carbon/Argon/Neon 仍排除）；GLM-4-Flash-250414 确认仍在免费清单；
    千帆 11-23 退役名单不含 ERNIE-Speed/Lite（长期免费档 QPS 50）；
    Spark Lite 是「0 元单价 + 个人免费包 200 万 Token / 1 年 / QPS 2」。
  - 新增 12-01 前后到期项：Fireworks Glimmer 免费微调、智谱 AutoClaw 1 亿 Token、
    Gemini 4 Carbon 首发优惠、Novita / Maritaca / Inference.net 免费档。
"""

from __future__ import annotations

VERIFIED = "2026-12-02"
TIERS = ("permanent", "grant", "trial", "expired", "paid", "custom", "local")

# ---------------------------------------------------------------------------
# 额度作用域（给「多模型自动切换」用）
# ---------------------------------------------------------------------------
# L1 只在向导里显示标签，提醒用户「同厂商多模型是否各自独立计额度」；
# L3 的智能路由会拿它决定是否共享同一个额度计数器——同 scope 的池不能
# 因为一个模型撞了 429 就把同组其它模型一起标成耗尽。
#   per_model   同 Key 下每个模型各自独立额度（用户点名要的 Gemini 场景）
#   per_key     每张 Key 独立，模型之间共享
#   per_account 按账号/项目共享，多建 Key、多换模型都不增加总量
#   per_org     按组织共享（Groq），多建 Key 也不翻倍
#   none        本机自托管，没有厂商额度
SCOPES = ("per_model", "per_key", "per_account", "per_org", "none")
QUOTA_SCOPE: dict[str, str] = {
    # 按模型/项目分别限流，官方口径明确
    "gemini": "per_model", "gemini_account": "per_model",
    "zhipu": "per_model", "zhipu_vl": "per_model",
    "dashscope": "per_model",        # 每模型各 100 万 Token 赠额
    "qianfan_free": "per_model", "spark_lite": "per_model",
    "volcengine": "per_model",       # 每模型各 50 万 Token
    "cohere": "per_key",
    # 按账号/组织共享，换模型不会「重置」额度
    "groq": "per_org", "groq_qwen_vl": "per_org", "groq_gptoss20b": "per_org",
    "openrouter": "per_account", "cloudflare": "per_account",
    "sambanova": "per_account", "mistral": "per_account",
    "nvidia_nim": "per_account", "huggingface": "per_account",
    "github_models": "per_account", "meta_llama": "per_account",
    "deepseek": "per_account", "moonshot": "per_account",
    "minimax": "per_account", "siliconflow": "per_account",
    "anthropic": "per_account", "openai": "per_account",
    "cerebras": "per_account", "together": "per_account",
    "deepinfra": "per_account", "xai": "per_account",
    "longcat": "per_account", "longcat_omni": "per_account",
}
RESET_RULE: dict[str, str] = {
    "gemini": "太平洋时间 00:00（项目级 RPD，AI Studio 项目页看实时额度）",
    "cloudflare": "UTC 00:00（北京时间早 8 点）硬重置",
    "openrouter": "UTC 日计；未充值 50 RPD，累计充值满 $10 后 1000 RPD",
    "groq": "按组织每日 1K RPD / 200K TPD；RPM/TPM 为滑动窗口",
    "sambanova": "每日 20 RPD / 20 万 Token（官方免费层）",
    "cohere": "Trial key 每月 1000 次调用",
    "longcat": "每日 500 万 Token；提交有效反馈可刷新，最高 1.2 亿/天",
    "longcat_omni": "每日 500 万 Token；提交有效反馈可刷新，最高 1.2 亿/天",
    "dashscope": "一次性赠额 90 天有效，用完即止（非每日重置）",
    "volcengine": "一次性赠额，耗尽即停（安心体验模式）",
    "moonshot": "15 元代金券 3 个月有效",
    "minimax": "15 元新客券，券面至 2026-12-31",
    "siliconflow": "14 元注册券，用完即止",
    "cerebras": "绑卡领 $5，激活后 30 天到期",
    "huggingface": "每月额度（第三方口径 $0.10/月，待核实）",
    "openai": "Usage limits 按自然月；订阅额度当周期作废不结转",
    "anthropic": "Max/Team 订阅组织每月发放，取消订阅即失效",
}
SCOPE_LABEL = {
    "per_model": "各模型独立额度 · 可排队",
    "per_key": "每张 Key 独立额度",
    "per_account": "整账号共享额度 · 换模型不刷新",
    "per_org": "按组织共享额度 · 多建 Key 也不翻倍",
    "none": "本机自托管 · 无厂商额度",
}

# 所有云端预设共用的一句时效提示
MODEL_NOTE = ("模型名 / 额度按 2026-12-02 三次复核填写；免费政策变动通常不发公告，"
              "接入当天请回官方 pricing 与 rate-limits 两页复核。"
              "标 0 元不等于不限流：429 先看业务错误码再判断是否换服务商")

# ---------------------------------------------------------------------------
# 已有预设的选型修正
# ---------------------------------------------------------------------------
PATCHES: dict[str, dict] = {
    # ---- 国内 ----
    "deepseek": {
        "tier": "paid", "free": "", "context": "未查到",
        "tools": True, "vision": False,
        "caveat": "官方定价页只有按量计费与时段折扣，无赠额、无免费层；旧教程里的『免费额度』已不成立",
    },
    "zhipu": {
        "label": "智谱 GLM-4.7-Flash（长期免费 · 200K · 高峰易 429）",
        "model": "glm-4.7-flash",
        "tier": "permanent",
        "free": "输入 / 输出 / 缓存三项全免费，定价页无到期日；**免费档并发数值官方未公布**，以控制台『速率限制』为准",
        "context": "200K 总上下文",
        "tools": True, "vision": False, "structured": True,
        "caveat": "**2026-12-02 三次复核：仍免费、未下线，429 不是额度用完也不是 Key 错**。"
                  "官方错误码表：1302 账户速率限制、1305 该模型当前访问量过大、"
                  "1308/1310 周期使用上限、1113 账户欠费——这四种都返回 HTTP 429，"
                  "处理方式是按 Retry-After 退避 / 降并发，不是换 Key 或删预设。"
                  "第三方 2026-09 实测短问答 5 次 4 次 429，属免费档拥挤的间歇性限流。"
                  "2026-12-01 官方免费清单：文本 4.7-Flash / GLM-4-Flash-250414 / GLM-Z1-Flash，"
                  "4.5-Flash 已移出、GLM-4V-Flash 重新标免费；**GLM-4-Flash-250414 确认仍在列**"
                  "（同一 Key 同时段第三方实测 4 次全正常，可作为 4.7-Flash 拥堵时的备用）。"
                  "官方定价页明示调用 API 不强制实名，但 CNESA 2026-11-21 周报写『需实名、约 30 QPS』，"
                  "实名口径有分歧，以控制台当日为准；GLM-4-Flash-250414 的具体模型编码待核实，以控制台模型广场为准；"
                  "免费档允许商用但不承诺 SLA；不识图",
        "alt": "需要看图改选「智谱 GLM-4.6V-Flash」；持续 429 时改用 GLM-4-Flash-250414"
               "（模型编码以控制台模型广场为准），或把 Groq / OpenRouter 排进 L1/L3 备用列表自动接力",
    },
    "siliconflow": {
        # 2026-11-30 二次复核修正：原写法「免费 LLM 列表内模型免费」已过时。
        # 零费率清单(2026-11)与 2026-10-14 第三方核验都写明「对话类小模型免费已取消」，
        # 现在长期 0 元的只有 embedding / 重排 / OCR / 语音 / 翻译 / 生图等工具类模型。
        "tier": "grant",
        "free": "注册赠 14 元代金券；对话类 LLM 免费已取消，仅 bge-m3 / bge-reranker-v2-m3 / PaddleOCR-VL / "
                "Kolors 等工具类 0 元模型长期免费",
        "context": "随模型而异（工具类无长上下文保证）",
        "tools": True, "vision": False, "structured": False,
        "caveat": "**二次复核更正**：对话类小模型免费已取消，别再照旧教程领对话额度；"
                  "14 元券为一次性、用完即止，CNESA 2026-11-21 周报称国内站实测返回 402，"
                  "免费模型调用可能仍需充值；默认模型 Qwen/Qwen2.5-7B-Instruct 属对话类，"
                  "要长期免费对话请改选智谱 GLM-4.7-Flash",
        "alt": "长期免费对话改选「智谱 GLM-4.7-Flash」；只要向量 / OCR 用本预设的工具类模型",
    },
    "dashscope": {
        "tier": "grant",
        "free": "每个模型通常 100 万 Token（qwen-max / qwen-plus 等各自独立）",
        "context": "随模型而异",
        "tools": True, "vision": False,
        "caveat": "② 一次性赠额：90 天有效、仅华北2（北京）地域、必须实名、过期不补、"
                  "同实名主体不可重领；用完自动转按量付费，务必开『用完即停』防扣费。不属于长期免费层",
    },
    "moonshot": {
        "tier": "grant", "free": "国内手机号新用户实名后赠 15 元代金券，自动抵扣",
        "context": "随模型而异", "tools": True, "vision": False,
        "caveat": "② 一次性代金券：发放起 3 个月有效；K3 等指定新模型不可用（以官方帮助页当期说明为准）",
    },
    "volcengine": {
        "tier": "grant", "free": "新账号赠 50 万 Token；开『安心体验模式』后只耗赠额、耗尽即停",
        "context": "随模型而异", "tools": True, "vision": False,
        "caveat": "② 一次性赠额：仅未开通过模型服务的实名个人 / 企业账号可开；插件、知识库费用不免",
    },
    "minimax": {
        # 二次复核：CNESA 2026-11-21 周报与第三方收录均写「新用户注册赠 15 元代金券」，
        # 原写法「未列任何新用户赠额」不成立；但没有永久免费模型，不能算长期免费层。
        "tier": "grant", "free": "新用户注册赠 15 元代金券（券面有效期至 2026-12-31），免费档约 20 RPM",
        "context": "随模型而异",
        "tools": True, "vision": False,
        "caveat": "**二次复核更正**：有一次性新客代金券，属②类赠额而非『完全无免费』；"
                  "需个人实名、免绑卡、用完转按量计费，无永久免费模型；"
                  "该额度来自 2026-11 第三方汇总，官方定价页本次未直接读到，接入前请复核控制台券包",
    },

    # ---- 海外：长期免费层 ----
    "openrouter": {
        "tier": "permanent",
        "free": "20 RPM；未充值 50 RPD，累计充值满 $10 后 1,000 RPD（按 UTC 日计，失败请求不计）",
        "context": "随模型而异，常见 262K–1M 总上下文",
        "tools": True, "vision": False, "structured": False,
        "caveat": "免绑卡、充值非强制；:free 名单随上下架变动，调用前查 /api/v1/models；"
                  "官方明确提示免费端点上下文可能小于同模型付费端点，长文档会静默截断；"
                  "官方 FAQ 自述 :free 模型『通常不适合生产』；"
                  "**2026-11 复核补充**：限额按账户而非按 Key，多建 Key 不增加容量；"
                  "账户余额为负时连 :free 请求也返回 402；部分资料把解锁 1000 RPD 的门槛记为累计 9 credits"
                  "（为吸收充值手续费），以控制台当日说明为准",
    },
    "groq": {
        "tier": "permanent",
        "free": "30 RPM / 1K RPD / 8K TPM / 200K TPD（官方 Free Plan Limits，以控制台 Limits 页为准）",
        "context": "131K 总上下文（gpt-oss）",
        "tools": True, "vision": False, "structured": True,
        "caveat": "免绑卡、免手机；**按组织共享配额，不是按 Key**——团队多人共用会迅速吃满 8K TPM；"
                  "gpt-oss 不识图；Llama 3.1 8B / Llama 3.3 70B 免费档已于 2026-08-16 下线，别照旧教程写模型名；"
                  "默认不留存提示词。**二次复核确认**：2026-10-27 读 Groq 官方速率页，免费层三款"
                  "（gpt-oss-120b / gpt-oss-20b / qwen3.8-27b）限额与本表一致，"
                  "且 qwen3.8-27b 是其中唯一支持图像输入的自助模型；免费计划没有『可花完的 token 包』，"
                  "只要不越限就一直免费",
        "alt": "要识图改选「Groq · qwen3.8-27b」",
    },
    "gemini": {
        "label": "Google Gemini 免费层（Hydrogen / 3.x Flash 等）",
        "model": "gemini-4-hydrogen",
        "tier": "permanent",
        "free": "免费层按项目限流，RPD 太平洋零点重置；具体数值官方未固定公布，需进 AI Studio 项目页看实时额度",
        "context": "1M（输入+输出统一上限 1,048,576 token，单次前台片段最多输出 65,536）",
        "tools": True, "vision": True, "structured": True,
        "caveat": "**2026-12-02 三次复核更正：Hydrogen 不是唯一免费型号**。12-01 周报确认 Hydrogen 与 "
                  "Gemini 3.8 / 3.6 / 3.5 Flash-Lite、2.5 Pro 同享 AI Studio 免费层；第三方免费名单"
                  "当日在列 15 个（含 gemini-2.5-flash、gemini-3.5-flash-lite、gemma-4-26b-a4b-it），"
                  "**Carbon / Argon / Neon 仍明确不在免费层**，照旧教程写这三个会直接吃 429。"
                  "注意名单来源冲突：12-01 周报写 Hydrogen 免费层有效，第三方 15 个名单里未列出 Hydrogen，"
                  "接入前请在 AI Studio 确认；若报 404 / 额度错，改填 gemini-2.5-flash 或 gemini-3.5-flash-lite。"
                  "免绑卡但部分项目需验证；**免费层数据会被用于改进 Google 产品**，不要传敏感文档或个人信息；"
                  "官方原话『指定速率限制不保证，实际容量可能变化』",
        "alt": "Hydrogen 不可用时改填 gemini-2.5-flash / gemini-3.5-flash-lite（12-01 免费名单在列）",
    },
    "cloudflare": {
        "tier": "permanent",
        "free": "每日 10,000 Neurons，UTC 00:00（北京时间早 8 点）硬重置，超限直接报错而非降级",
        "context": "随模型而异，常见 128K",
        "tools": True, "vision": False,
        "caveat": "免绑卡；官方声明不用用户数据训练；Kimi / GLM-5.x / DeepSeek-V4 等前沿模型需付费计划；"
                  "Base URL 里的 ACCOUNT_ID 要替换成自己的",
    },
    "mistral": {
        # 2026-12-02 三次复核推翻 11-30 的「Free mode 仍可用」结论：
        # 12-01 三个独立来源一致写「免费档不再含任何免费月度 API 用量」，
        # 免费额度只给 Vibe / Studio 自家产品里用。官方 tier 页本轮被安全审核拦、
        # 未能直连复核，故写明证据边界，但仍禁用——选了也调不通 API。
        "tier": "expired", "disabled": True,
        "free": "**2026-12-01 起免费档不含任何免费月度 API 用量**；免费额度只用于 Vibe / Studio 自家产品",
        "context": "128K–256K 总上下文（随模型）",
        "tools": True, "vision": True, "structured": True,
        "caveat": "**三次复核更正（推翻 11-30 结论）**：2026-12-01 起 Mistral 把每月额度拆成"
                  "『自家产品内使用』与『第三方编码工具 / harness 调用』两笔独立账，"
                  "免费档不含任何免费月度 API 用量；12-01 多家汇总均写 Free mode = no API usage。"
                  "8 月那批『Experiment 计划覆盖全系模型 API、免绑卡』的教程已过时。"
                  "官方 docs.mistral.ai tier 页本轮未能直连复核、**未取得 Mistral 官方一手佐证**，结论按多来源一致性判定；"
                  "若你账号后台仍显示 API 免费额度，以控制台当日显示为准再手动启用本预设",
        "alt": "改选 Groq / OpenRouter :free / Gemini 免费层（都仍有可调用的免费 API）",
    },
    "sambanova": {
        "tier": "permanent",
        "free": "20 RPM / 20 RPD / 20 万 Token 每日（官方免费说明）",
        "context": "随模型而异", "tools": True, "vision": False,
        "caveat": "国外兜底项，商用前需自读条款；清单列为『常被漏掉的官方口径确实免费』补充项",
    },

    # ---- 海外：赠额 / 限时试用 ----
    "github_models": {
        "label": "GitHub Models（已停用 · 勿选）",
        "tier": "expired", "free": "", "disabled": True,
        "context": "—", "tools": False, "vision": False,
        "caveat": "**2026-07-30 整体退役**：GitHub 官方 Blog 确认 playground、模型目录、推理 API 与 BYOK "
                  "对全部用户（含存量）永久停用，退役计划于 7/1 公告。旧版向导曾写『约 15 次/分、150 次/天』，已作废",
        "alt": "改用 Groq（gpt-oss 免费）、OpenRouter :free，或 Azure AI Foundry / Copilot",
    },
    "cerebras": {
        "tier": "trial",
        "free": "绑定支付方式后得一次性 $5 赠金，激活后 30 天到期",
        "context": "随模型而异", "tools": True, "vision": False,
        "caveat": "③ 限时试用、**必须绑卡**；到期或耗尽即暂停 API；**不再有常驻免费层**。"
                  "2026 年 8 月起官方定价页改为此口径",
        "alt": "要免卡免费的同款 gpt-oss，选 Groq",
    },
    "together": {
        "tier": "grant",
        "free": "新账号赠额；官方帮助中心另列少量 Free 端点（Llama-3.3-70B-Turbo Free、FLUX.1-schnell Free）",
        "context": "随模型而异", "tools": True, "vision": False,
        "caveat": "② 注册赠额；免费端点限流低于付费档、随时可能下线，限流为动态值、官方不公布固定数字；免绑卡",
    },
    "huggingface": {
        "tier": "grant",
        "free": "免费账户每月 $0.10 额度（PRO $2/月），用完须充值",
        "context": "随模型而异", "tools": False, "vision": False,
        "caveat": "额度极小、近似试用；旧 serverless Inference API 自 2025-07 起并入 Inference Providers，"
                  "hf-inference 只保留 CPU 小模型；免绑卡",
        "alt": "换 NVIDIA NIM 或 Groq",
    },
    "cohere": {
        "tier": "trial",
        "free": "Trial key 每月 1,000 次调用；Chat 20 RPM、Embed 2,000 输入/分、Rerank 10 RPM",
        "context": "随模型而异", "tools": True, "vision": False,
        "caveat": "③ 仅评估用，生产须转 Production key；官方密钥文档区分 evaluation(trial) 与 production",
    },
    "openai": {
        "tier": "trial", "free": "Free 用量档：受支持地区、每月 $100 用量上限（不是赠金）",
        "context": "随模型而异", "tools": True, "vision": True,
        "caveat": "**高发误读**：官方速率限制文档里那列叫 Usage limits（每月获准用量上限），只限定『最多能用多少』，"
                  "不往余额放钱——Free 组织若既无赠金也无充值，请求照样因余额不足失败；清单原判『新号自动送 $5』早已取消；"
                  "升 Build 档需累计充值 $5。另 ChatGPT Pro / Business 订阅（2026-10-28 起）"
                  "可领每月 $100–500 API 额度，需订阅满 7 天、同邮箱且同为所有者，当周期作废不结转。"
                  "**二次复核口径冲突**：AI Atlas 2026-11-29 总表仍列『新用户 $5 试用额度 / 3 个月有效』，"
                  "与『早已取消』相矛盾；本次未取得 OpenAI 官方一手页面，赠金状态以注册后控制台余额为准，不要预设能白嫖",
    },
    "anthropic": {
        "tier": "grant",
        "free": "2026-10 起向符合条件的 Max / Team 订阅组织发放每月 $100 / $200 / 最高 $500 API 额度",
        "context": "随模型而异", "tools": True, "vision": True,
        "caveat": "② 促销额度、**需先付费订阅**；Free / Pro 套餐不适用，取消订阅即失效；"
                  "**无面向新注册用户的常驻免费层**",
    },
    "deepinfra": {
        "tier": "paid", "free": "", "context": "随模型而异",
        "tools": True, "vision": False,
        "caveat": "清单未把该平台列入任何免费口径；按量计费，接入前自读定价页",
    },

    # ---- 自定义 ----
    "custom": {"tier": "custom", "free": "", "context": "—",
               "caveat": "自己填地址与模型名；仍要过下面的连通性检查（必须真回出内容才算通过）"},
}

# ---------------------------------------------------------------------------
# 新增预设：清单里明确长期免费、但旧表没有的入口
# ---------------------------------------------------------------------------
_EXTRA_COMMON = {
    "type": "openai_chat_completion", "protocol": "openai",
    "need_key": True, "group": "service", "verified": VERIFIED,
    "note": MODEL_NOTE,
}

EXTRA: list[dict] = [
    # ---- 国内长期免费 ----
    {
        "id": "zhipu_vl", "label": "智谱 GLM-4.6V-Flash（长期免费 · 可看图 · 高峰易 429）",
        "provider": "openai", "region": "cn", "tier": "permanent",
        "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4.6v-flash",
        "key_hint": "API Key", "help": "https://bigmodel.cn/",
        "free": "输入 / 输出 / 缓存三项全免费，定价页无到期日；免费档并发数值官方未公布",
        "context": "未查到（同系 GLM-4.7 为 200K）",
        "vision": True, "tools": True, "structured": True,
        "caveat": "选中会自动勾『这个模型需要看图』；纯文本模型千万别勾。"
                  "**2026-12-02 三次复核：仍免费、未下线，429 是限流不是失效**——"
                  "官方错误码 1305（模型访问量过大）/ 1302（速率限制）/ 1308/1310（周期上限）/ 1113（欠费）"
                  "都返回 429，按 Retry-After 退避即可，不要换 Key 或删预设。"
                  "2026-12-01 官方免费清单还含 GLM-4V-Flash、GLM-4.1V-Thinking-Flash 两款视觉免费模型。"
                  "**作为『带图自动接管』的云端 A 兜底时别只配这一条**：高峰限流会让兜底也失败，"
                  "建议再在备用列表加一条 Groq qwen3.8-27b，或直接用本地 VL（B 档）作答。"
                  "官方明示调用 API 不强制实名；免费档不承诺 SLA",
    },
    {
        "id": "qianfan_free", "label": "百度千帆 ERNIE-Speed-128K（长期免费）",
        "provider": "openai", "region": "cn", "tier": "permanent",
        "base_url": "https://qianfan.baidubce.com/v2", "model": "ernie-speed-128k",
        "key_hint": "千帆 API Key", "help": "https://cloud.baidu.com/doc/qianfan",
        "free": "官方公告『计划长期开放』，需在控制台点『免费开通』；RPM / TPM 以控制台为准",
        "context": "128K 总上下文", "vision": False, "tools": True, "structured": False,
        "endpoint_unverified": True,
        "caveat": "**必须实名**（个人 / 企业）；Speed / Lite 支持工具调用，VL 款才识图；"
                  "结构化输出官方未查到。另有 17 款模型各 100 万 Token / 3 个月的②类赠额，别和这个长期免费层混为一谈。"
                  "**2026-12-02 三次复核收窄**：11-23 退役的是 OCR（PaddleOCR-VL、DeepSeek-OCR）、"
                  "图像（Qwen-Image 系列）、多模态（InternVL3-38B）等 7 款，**不含 ERNIE-Speed / Lite**；"
                  "12-01 资料确认 Speed / Lite 长期免费档仍在、不限总量、靠 QPS 限速（约 50），"
                  "请求密集会排队或返回限流。接入前仍请在控制台确认在架与端点",
    },
    {
        "id": "spark_lite", "label": "讯飞星火 Spark Lite（0 元 · 短问答）",
        "provider": "openai", "region": "cn", "tier": "permanent",
        "base_url": "https://spark-api-open.xf-yun.com/v1", "model": "Spark Lite",
        "key_hint": "API Key", "help": "https://www.xfyun.cn/",
        "free": "官网标价 0 元 / 百万 Token 长期有效；**个人免费包 200 万 Token / QPS 2 / 有效期 1 年**，"
                "实名再送 20 万 Token 包（2026-12-01 官方活动页 + 文档口径；企业包额度未查到）",
        "context": "约 8K 总上下文（官方未在定价页写明，待核实）",
        "vision": False, "tools": False, "structured": False,
        "endpoint_unverified": True,
        "caveat": "需实名领免费包；**不识图、不支持 Function Call**（Ultra / Pro 才支持）；"
                  "只适合高频短问答，别拿来跑表情包 / 定时提醒这类工具链。"
                  "**二次复核更正**：原写『个人 20 并发 / 企业 40 并发』与 2026-11 多方口径的 QPS=2 冲突，已改为按 QPS 表述；"
                  "**三次复核补正**：『0 元单价』不等于无限量，个人免费包有 200 万 Token 总量与 1 年有效期，"
                  "到期需重新领；『约 8K 上下文』仍缺官方定价页佐证，保持待核实",
        "alt": "要工具调用改选智谱 GLM-4.7-Flash 或千帆 ERNIE-Speed-128K",
    },
    {
        "id": "longcat", "label": "美团 LongCat-Flash（长期免费 · 每日额度）",
        "provider": "openai", "region": "cn", "tier": "permanent",
        "base_url": "https://api.longcat.chat/openai/v1", "model": "LongCat-Flash",
        "key_hint": "API Key", "help": "https://longcat.ai/",
        "free": "每账号初始 500 万 Token / 天，提交有效使用反馈可刷新，每日最高 1.2 亿 Token",
        "context": "128K 总上下文", "vision": False, "tools": True, "structured": True,
        "endpoint_unverified": True,
        "caveat": "需手机号注册，实名未查到强制说明；反馈换额度机制本身即鼓励商用试跑；"
                  "**地址与模型名按 2026-11-30 清单，接入前请以开放平台控制台当日给出的为准**。"
                  "**二次复核确认**：LongCat 官方更新日志明确写『初始 5,000,000 Tokens/天、反馈刷新每日最多 120,000,000』，"
                  "本表数字正确；CNESA 2026-11-21 周报与 AI Atlas 写的『每日 5000 万』是第三方误传，别照抄",
    },
    {
        "id": "longcat_omni", "label": "美团 LongCat-Flash-Omni-2603（免费 · 识图+工具）",
        "provider": "openai", "region": "cn", "tier": "permanent",
        "base_url": "https://api.longcat.chat/openai/v1", "model": "LongCat-Flash-Omni-2603",
        "key_hint": "API Key", "help": "https://longcat.ai/",
        "free": "同 LongCat 每日额度：初始 500 万 Token / 天，反馈刷新至最高 1.2 亿 / 天",
        "context": "128K 总上下文", "vision": True, "tools": True, "structured": True,
        "endpoint_unverified": True,
        "caveat": "清单里少数**同时满足识图 + 原生 Function Call + ≥128K** 的免费款，选中会自动勾看图；"
                  "支持语音 / 视频输入；地址与模型名以控制台当日值为准。"
                  "**二次复核确认**：LongCat 官方更新日志记载该型号于 2026-03-11 发布，"
                  "为端到端 Omni 升级版，支持原生语音 Function Call",
    },

    # ---- 海外长期免费 ----
    {
        "id": "groq_qwen_vl", "label": "Groq · qwen3.8-27b（免费 · 识图+工具）",
        "provider": "openai", "region": "overseas", "tier": "permanent",
        "base_url": "https://api.groq.com/openai/v1", "model": "qwen/qwen3.8-27b",
        "key_hint": "gsk_...", "help": "https://console.groq.com/keys",
        "free": "与主预设共用 Free Plan：30 RPM / 1K RPD / 8K TPM / 200K TPD（按组织共享）",
        "context": "262K 总上下文", "vision": True, "tools": True, "structured": True,
        "caveat": "Groq 免费计划里**支持识图**的那一款，选中会自动勾看图；"
                  "免绑卡、免手机；按组织共享配额，多建 Key 不会翻倍。"
                  "**2026-12-02 三次复核**：11-25 官方 Free Plan 表仍列它（30 RPM / 1K RPD / 8K TPM / 200K TPD），"
                  "但标注为 **preview / 仅供评估**，与 gpt-oss-120b/20b 的 production 状态不同，"
                  "Groq 明示 preview 模型可能短期下线；拿它当『带图自动接管』的长期云端兜底时，"
                  "建议同时保留本地 VL（B 档）或另一条云端识图备用",
    },
    {
        "id": "groq_gptoss20b", "label": "Groq · gpt-oss-20b（免费 · 轻量极速）",
        "provider": "openai", "region": "overseas", "tier": "permanent",
        "base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-20b",
        "key_hint": "gsk_...", "help": "https://console.groq.com/keys",
        "free": "30 RPM / 1K RPD / 8K TPM / 200K TPD（按组织共享）",
        "context": "131K 总上下文", "vision": False, "tools": True, "structured": True,
        "caveat": "比 120b 更省配额、响应更快；不识图；适合 QQ 群里高频短聊",
    },
    {
        "id": "nvidia_nim", "label": "NVIDIA NIM（免费原型 · 多模态）",
        "provider": "openai", "region": "overseas", "tier": "permanent",
        "base_url": "https://integrate.api.nvidia.com/v1",
        "model": "nvidia/nemotron-3.5-super-vl",
        "key_hint": "NVIDIA API Key", "help": "https://build.nvidia.com/",
        "free": "官方帮助中心：全部模型可免费原型调用，多数模型 40 RPM，不按 token 计费；额度显示在仪表盘右上角",
        "context": "最高 1M 总上下文（Nemotron 3 系列）",
        "vision": True, "tools": True, "structured": True,
        "endpoint_unverified": True,
        "caveat": "需注册并验证账号（手机 / 邮箱）；**官方措辞是 prototype only**——拿免费 Key 跑商用上线"
                  "违反其帮助中心明示用途，生产需转合作伙伴或本地 NIM；多模态与工具调用为部分模型支持",
    },

    # ---- 已失效 / 避坑（只作提醒，不可选）----
    {
        "id": "meta_llama", "label": "Meta Llama API（已停服 · 勿选）",
        "provider": "openai", "region": "overseas", "tier": "expired",
        "base_url": "https://api.llama.com/v1", "model": "Llama-4-Maverick",
        "key_hint": "—", "help": "https://developers.meta.com/",
        "free": "", "disabled": True, "context": "—", "tools": False, "vision": False,
        "caveat": "**2026-07-06 结束公共预览**：请求返回停用提示并附迁移指引；"
                  "Llama 权重本身不受影响，仍可在本地或别的平台跑",
        "alt": "Groq / OpenRouter :free 上的 Llama 与 gpt-oss",
    },
    {
        "id": "glm45_flash", "label": "GLM-4.5-Flash / GLM-4-Flash（旧编码 · 勿选）",
        "provider": "openai", "region": "cn", "tier": "expired",
        "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4.5-flash",
        "key_hint": "—", "help": "https://bigmodel.cn/",
        "free": "", "disabled": True, "context": "—", "tools": False, "vision": False,
        "caveat": "**2026-01-30 下线**：请求自动路由到 GLM-4.7-Flash。网上大量"
                  "『GLM-4.5-Flash 免费』教程据此已失效；直接填新名字更省事",
        "alt": "智谱 GLM-4.7-Flash（长期免费）",
    },
    {
        "id": "groq_llama", "label": "Groq · Llama 3.1 8B / 3.3 70B（已下线 · 勿选）",
        "provider": "openai", "region": "overseas", "tier": "expired",
        "base_url": "https://api.groq.com/openai/v1", "model": "llama-3.3-70b-versatile",
        "key_hint": "—", "help": "https://console.groq.com/keys",
        "free": "", "disabled": True, "context": "—", "tools": False, "vision": False,
        "caveat": "**2026-08-16 废弃**：免费档与开发者档均下线，模型页改标 Enterprise / Contact Sales",
        "alt": "openai/gpt-oss-20b、qwen/qwen3.8-27b（都在 Groq 免费层里）",
    },
    {
        "id": "xai", "label": "xAI Grok（仅预充值，无免费层）",
        "provider": "openai", "region": "overseas", "tier": "paid",
        "base_url": "https://api.x.ai/v1", "model": "grok-3-mini",
        "key_hint": "xAI API Key", "help": "https://console.x.ai/",
        "free": "", "context": "随模型而异", "tools": True, "vision": False,
        "caveat": "开发者控制台按预充值计费，官方未设免费层（清单写『未查到任何官方免费条款』）；"
                  "与 DeepSeek 官方、Meta Llama API 同属选型前直接排除项",
    },
]

# 清单里其余不单独做预设、但必须写进 HELP 的项（避免用户按旧教程反复试错）
AVOID_LIST = [
    ("GitHub Models", "2026-07-30", "整体退役，含存量用户；**GitHub 官方文档已确认**：playground / 模型目录 / 推理 API / BYOK 全部不可用，文档改指 Azure AI Foundry。12-01 个别聚合表仍写『长期有效』，属过时信息，以官方为准", "Groq / OpenRouter :free / Azure AI Foundry"),
    ("Meta Llama API", "2026-07-06", "公共预览结束，返回停用提示", "Groq / OpenRouter 上的 Llama"),
    ("Cerebras 常驻免费层", "2026-08 起", "改『绑卡领 $5、30 天到期』", "Groq 同款 gpt-oss 免费"),
    ("GLM-4.5-Flash", "2026-01-30", "下线，自动路由到 4.7-Flash；**2026-12-01 官方免费清单已不再列出它**。同批的 GLM-4-Flash-250414 三次复核确认仍在免费清单，别一并判死", "直接填 GLM-4.7-Flash；拥堵时可试 GLM-4-Flash-250414"),
    ("Hugging Face 旧 serverless", "2025-07 起", "并入 Providers；『$0.10/月』本次未取得独立佐证", "NVIDIA NIM / Groq"),
    ("Groq Llama 3.1 8B / 3.3 70B", "2026-08-16", "免费档与开发者档下线，模型页改标 Enterprise/Contact Sales", "gpt-oss-20b / qwen3.8-27b"),
    ("Mistral 免费 API 用量", "2026-12-01", "**三次复核推翻 11-30 结论**：每月额度拆成自家产品与第三方 API 两笔独立账，免费档**不再含任何免费月度 API 用量**；8 月『Experiment 计划含 API』教程已过时。多来源一致，官方 tier 页本轮未能直连复核", "Groq / OpenRouter :free / Gemini 免费层"),
    ("阶跃星辰 Step Plan 免费领取", "2026-11（待核实）", "原写『关闭新增领取通道』，但 2026-11-21 周报未收录该条目，本次无法证实", "以官方活动页当日状态为准"),
    ("硅基流动对话类小模型免费", "2026-11 复核", "对话类 LLM 免费已取消，仅工具类 0 元模型长期免费", "智谱 GLM-4.7-Flash"),
    # 2026-11 下旬新增变动（CNESA 2026-11-21 周报），原清单完全没收录
    ("百度千帆 7 款模型", "2026-11-23", "**三次复核收窄**：退役的是 OCR（PaddleOCR-VL / DeepSeek-OCR）、图像（Qwen-Image 系列）、多模态（InternVL3-38B）等，不含 ERNIE-Speed / Lite；Speed / Lite 长期免费档仍在、约 QPS 50", "ERNIE-Speed-128K 可继续用；智谱 GLM-4.7-Flash / 讯飞 Spark Lite"),
    ("阿里云百炼 qwen4-max-preview", "2026-11-25", "预览期结束，勿再写该预览型号", "改 qwen-plus 等在架正式型号"),
    ("PPIO 派欧云 3 款模型", "2026-11-27", "下线", "按控制台在架型号改"),
    ("阿里云百炼 Token Plan 新客首购 5 折", "2026-11-30", "促销活动结束（非免费额度失效）", "按标准赠额口径重新测算"),
    # 2026-12-01 三次复核新增：11 月底集中到期 / 关闭的免费档
    ("Fireworks Muse Glimmer 30B SFT 免费微调", "2026-11-30", "UI 与 Serverless Training API 的免费期结束", "按 fireworks.ai/pricing 当期赠额"),
    ("智谱 AutoClaw 第四周 1 亿 Token", "2026-11-29", "活动额度 23:59 清零，与 GLM-4.7-Flash 常驻免费层不是一回事", "GLM-4.7-Flash / GLM-4.6V-Flash 仍免费"),
    ("Gemini 4 Carbon 首发优惠价", "2026-11-30", "首发优惠到期；Carbon 本来就不在免费层", "Hydrogen / 2.5 Flash 等免费层型号"),
    ("Novita Apodex 1.1 Mini 免费", "2026-11-20", "免费标记关闭（12-01 个别汇总表仍列它，按关停口径处理）", "Groq / OpenRouter :free"),
    ("Maritaca S5-free / Inference.net 免费档", "2026-11-12 ~ 11-20", "两处免费额度到期关闭", "Groq / Cloudflare"),
]

GRANT_LIST = [
    ("阿里云百炼", "每模型约 100 万 Token / 90 天 / 仅华北2 / 需实名", "开『用完即停』防扣费"),
    ("腾讯云 TokenHub", "语言模型各 100 万 Token / 领取起 1 年 / 活动截至 2026-12-31", "按到期日排消耗顺序"),
    ("百度千帆赠额", "17 款模型各 100 万 Token / 3 个月", "和长期免费层分开看，别混"),
    ("火山方舟", "50 万 Token / 安心体验模式耗尽即停", "需实名、仅新账号"),
    ("月之暗面 Kimi", "15 元代金券 / 3 个月", "K3 等指定新模型不可用"),
    ("阶跃星辰 Step Plan", "限时免费领取（状态待核实）", "2026-11-21 周报未收录，『关闭领取通道』本次无法证实"),
    ("Hugging Face", "免费账户 $0.10/月（PRO $2/月）", "旧 serverless 已并入 Providers"),
    ("Cohere", "Trial key 每月 1,000 次 / Chat 20 RPM", "仅评估用"),
    ("Cerebras", "绑卡得 $5 / 30 天到期", "**必须绑卡**，已无常驻免费层"),
    ("Together AI", "新账号赠额 + 少量 Free 端点", "端点随时可能下线"),
    ("Fireworks AI", "首注赠额（精确值官方页本次未读到，待核实）；**Muse Glimmer 30B SFT 免费微调已于 2026-11-30 结束**", "接入前复核 fireworks.ai/pricing"),
    ("Perplexity API", "部分新账号 $10 / 60 天到期", "Pro 订阅不含 API 额度"),
    ("OpenAI", "Free 档 $100/月是『用量上限』不是赠金；订阅可领 $100–500/月", "**12-02 三次复核**：$5 新客赠金仍无一手佐证；11-25 官方公布 12 月起 Chat / Work / Codex 共用一个 token 池、按 token 计量；12-01 汇总称符合条件组织开启数据共享可换每日免费额度（1M tokens/day 量级），**待官方确认**"),
    ("Anthropic", "Max/Team 订阅组织每月 $100–500 额度（本次未独立复核）", "取消订阅即失效"),
    # 二次复核补漏：2026-11 国内周报 / 零费率清单里有、原清单没有的入口
    ("腾讯混元 Lite / TokenHub", "长期免费层 + 新人每模型 100 万 Token（1 年，活动截至 2026-12-31）", "原清单只记赠额、漏了长期免费层；缺可核对端点，暂未做预设"),
    ("魔搭 ModelScope", "50+ 开源模型每天 2000 次免费调用、单模型上限 500 次", "免信用卡；端点待核，暂未做预设"),
    ("书生·浦语 InternLM", "每月 100 万输入 + 300 万输出 Token，10 RPM", "第三方 2026-11 口径，接入前复核"),
    ("硅基流动", "注册赠 14 元代金券；对话类 LLM 免费已取消", "工具类 0 元模型另计；国内站实测 402"),
    ("MiniMax", "新用户 15 元代金券（券面至 2026-12-31）", "需实名、免绑卡，无永久免费模型"),
    ("百川智能 / 小米 MiMo", "注册赠金 / 免费体验额度（具体数值待核实）", "第三方口径，先查官方活动页"),
    # 三次复核（2026-12-02）新看到的入口：端点 / 政策未核实，一律不做预设
    ("商汤 SenseNova Token Plan", "公测期 ¥0/月，每 5 小时 1500 次请求；通用积分池 12 万/5 小时、120 万/周，OpenAI 兼容", "**公测免费不等于永久**；端点待核，暂未做预设"),
    ("中国电信天翼 AI 星辰", "官方首页横幅写 10 亿 Tokens；起止日官方页未标，二手口径 11/27–12/25", "截止日需实调；端点待核，暂未做预设"),
    ("讯飞 Spark X2.6", "注册领 10 亿 Tokens 开发者权益（2026-11-17 起）", "官方页未写『领取后 31 天有效』，口径冲突需实调"),
]


def apply(presets: list[dict]) -> list[dict]:
    """把选型元数据叠加到基础表上，并追加新增预设。原地修改、幂等。"""
    existing = {p["id"] for p in presets}
    for p in presets:
        # 先叠加显式修正，再用 setdefault 补默认值。
        # 默认值必须作用在 p 上而不是 patch 上：patch.update() 会无条件覆盖，
        # 第二次调用 apply() 时会把 EXTRA 里已经标好的 tier 冲成 paid。
        p.update(PATCHES.get(p["id"], {}))
        if p.get("region") == "local":
            p.setdefault("tier", "local")
            p.setdefault("context", "随本地服务配置")
            p.setdefault("structured", bool(p.get("tools", False)))
            p.setdefault("caveat", "本机自托管，无厂商额度、无 SLA，算力与显存自担")
            # 本地预设已有自己的调参 note，不补通用时效提示
        else:
            p.setdefault("tier", "paid")
            p.setdefault("note", MODEL_NOTE)
            p.setdefault("verified", VERIFIED)
        # 统一补齐字段，让 ai_public() 和前端不必到处 .get
        p.setdefault("free", "")
        p.setdefault("context", "未查到")
        p.setdefault("vision", False)
        p.setdefault("tools", False)
        p.setdefault("structured", False)
        p.setdefault("caveat", "")
        p.setdefault("alt", "")
        p.setdefault("disabled", False)
        p.setdefault("endpoint_unverified", False)
        p.setdefault("verified", VERIFIED)
        p.setdefault("note", "")
        p.setdefault("group", "service")
        p.setdefault("pull", "")
        p.setdefault("vram", "")
        p.setdefault("size_class", "standard")  # 本地模型分档：standard / small
        if p.get("region") == "local":
            p.setdefault("quota_scope", "none")
            p.setdefault("reset_rule", "无（本机算力自担）")
        else:
            p.setdefault("quota_scope", QUOTA_SCOPE.get(p["id"], "per_account"))
            p.setdefault("reset_rule", RESET_RULE.get(p["id"], "以厂商控制台当日说明为准"))

    for raw in EXTRA:
        if raw["id"] in existing:
            continue
        item = dict(_EXTRA_COMMON)
        item.update(raw)
        item.setdefault("free", "")
        item.setdefault("context", "未查到")
        item.setdefault("vision", False)
        item.setdefault("tools", False)
        item.setdefault("structured", False)
        item.setdefault("caveat", "")
        item.setdefault("alt", "")
        item.setdefault("disabled", False)
        item.setdefault("endpoint_unverified", False)
        item.setdefault("help", "")
        item.setdefault("key_hint", "API Key")
        item.setdefault("note", MODEL_NOTE)
        item.setdefault("pull", "")
        item.setdefault("vram", "")
        item.setdefault("size_class", "standard")
        item.setdefault("group", "service")
        item.setdefault("quota_scope", QUOTA_SCOPE.get(raw["id"],
                        "none" if raw.get("region") == "local" else "per_account"))
        item.setdefault("reset_rule", RESET_RULE.get(raw["id"], "以厂商控制台当日说明为准"))
        presets.append(item)
        existing.add(raw["id"])

    # 失效项统一不可选；custom 放在最后，保证下拉里「自定义」永远在末尾
    for p in presets:
        if p["tier"] == "expired":
            p["disabled"] = True
    cust = next((p for p in presets if p["id"] == "custom"), None)
    if cust is not None:
        presets.remove(cust)
        presets.append(cust)
    return presets
