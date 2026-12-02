"""服务第一次启动前就写好的配置：AstrBot 的 cmd_config.json，NapCat 的 webui.json / onebot11*.json。

字段名对照 AstrBot 4.29.3 的 astrbot/core/config/default.py 与 NapCat 4.18.41 的 napcat.mjs 配置 schema。
改造点：模型服务商不再写死 DeepSeek，向导里选的预设 / Base URL / 模型名直接写进 provider_sources 和 provider。
"""
import hashlib
import json
import re
import secrets
import string
from pathlib import Path

from checks import free_port, normalize_base_url
from fileio import atomic_write_text

DASHBOARD_USER = "dafeiyu"
PLATFORM_ID = "dafeiyu"

# 官方机器人还没绑定主人时写进白名单的占位值。旧版 state.json 里可能
# 留着另一个前缀的同款哨兵，is_unbound_owner() 一并认，避免升级后误当成真人。
UNBOUND_OWNER = "QQBOTAI_UNBOUND_OWNER"


def is_unbound_owner(value) -> bool:
    return not value or str(value).endswith("_UNBOUND_OWNER")

# 这些是内部稳定 ID（沿用旧版值，保证老安装的 cmd_config.json 能被原地升级），
# 不代表绑定的服务商；实际走哪家由 ai_* 参数决定。AstrBot 后台「模型提供商」
# 下拉里显示的就是这个 ID，所以即使填的是运营商网关 / NIM / 本地模型，
# 后台仍会显示 deepseek/deepseek-flash —— 这是热更新兼容用的标识，不是实际模型名。
SOURCE_ID = "deepseek_source"
CHAT_MODEL = "deepseek-flash"
CHAT_PROVIDER_ID = f"deepseek/{CHAT_MODEL}"

# QQ 官方机器人发送侧修复（v1.4.7）：AstrBot 默认 use_markdown=True（msg_type=2）。
# 模型把数学题答案写成 ```markdown 代码块 + 大量 LaTeX 时，QQ 平台会以
# 「无效的 markdown 内容」/「消息过长或异常」拒收；AstrBot 的 markdown fallback
# 只认「不允许发送原生 markdown」这一种错误，其余 ServerError 直接抛，
# respond.stage 又把发送异常吞掉打日志 —— QQ 上表现为「完全没回复」，而 WebUI
# 聊天测试不走平台适配器，同一条答案正常显示。关掉 markdown 走纯文本 content。
QQ_OFFICIAL_USE_MARKDOWN = False
# 超长纯文本兜底：AstrBot 原生 t2i 会把超过阈值的回复渲染成图片（富媒体 msg_type=7），
# 绕开文本 content 的长度上限；remote 渲染失败会自动回退本地 PIL。
# 只在 cmd_config.json 缺这些键时补 —— 用户后台显式关掉 t2i 后不会被强行打开。
QQ_T2I_DEFAULTS = {"t2i": True, "t2i_word_threshold": 800,
                   "t2i_strategy": "remote", "t2i_active_template": "base"}


def _ensure_qq_delivery(conf: dict) -> list[str]:
    """修回 QQ 官方适配器的发送模式，并补齐长答案转图片兜底。

    返回被修过的字段名。分段回复保持关闭（历史修复），这里只碰发送侧。
    """
    fixed: list[str] = []
    adapters = conf.get("platform", []) or []
    if not isinstance(adapters, list):
        return fixed
    for ad in adapters:
        if not isinstance(ad, dict) or ad.get("id") != PLATFORM_ID:
            continue
        if not str(ad.get("type") or "").startswith("qq_official"):
            continue
        if ad.get("use_markdown") is not QQ_OFFICIAL_USE_MARKDOWN:
            ad["use_markdown"] = QQ_OFFICIAL_USE_MARKDOWN
            fixed.append(f"platform.{ad.get('type')}.use_markdown")
    for key, val in QQ_T2I_DEFAULTS.items():
        if key not in conf:
            conf[key] = val
            fixed.append(key)
    return fixed


def _qq_delivery_bad(conf: dict) -> list[str]:
    """复核用：只检查必须硬修的 use_markdown；t2i 是软兜底，用户可关。"""
    bad: list[str] = []
    adapters = conf.get("platform", []) or []
    if not isinstance(adapters, list):
        return bad
    for ad in adapters:
        if (isinstance(ad, dict) and ad.get("id") == PLATFORM_ID
                and str(ad.get("type") or "").startswith("qq_official")
                and ad.get("use_markdown") is not QQ_OFFICIAL_USE_MARKDOWN):
            bad.append(f"platform.{ad.get('type')}.use_markdown")
    return bad

# 向导下拉用的服务商预设。type/provider 取 AstrBot 4.29.3 内置模板里的合法值。
# protocol 只影响「安装前的连通性检查」该怎么发请求，不写进 AstrBot 配置。
AI_PRESETS = [
    # region: cn=国内直连 / overseas=海外（多数需要运行时代理）/ local=本机
    # free: 免费层说明，空串表示没有免费额度。名单变动频繁，注册前以官网为准。
    {"id": "deepseek", "label": "DeepSeek（原版默认）", "provider": "deepseek",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "",
     "base_url": "https://api.deepseek.com/v1", "model": "deepseek-flash",
     "need_key": True, "key_hint": "sk-...", "help": "https://platform.deepseek.com/"},
    {"id": "zhipu", "label": "智谱 GLM（OpenAI 兼容端点）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "Flash 系列有免费层",
     "base_url": "https://open.bigmodel.cn/api/paas/v4", "model": "glm-4-flash",
     "need_key": True, "key_hint": "API Key", "help": "https://bigmodel.cn/"},
    {"id": "siliconflow", "label": "硅基流动 SiliconFlow", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "部分小模型免费",
     "base_url": "https://api.siliconflow.cn/v1", "model": "Qwen/Qwen2.5-7B-Instruct",
     "need_key": True, "key_hint": "sk-...", "help": "https://cloud.siliconflow.cn/"},
    {"id": "dashscope", "label": "通义千问（阿里百炼兼容模式）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "",
     "base_url": "https://dashscope.aliyuncs.com/compatible-mode/v1", "model": "qwen-plus",
     "need_key": True, "key_hint": "sk-...", "help": "https://bailian.console.aliyun.com/"},
    {"id": "moonshot", "label": "Moonshot Kimi", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "",
     "base_url": "https://api.moonshot.cn/v1", "model": "moonshot-v1-8k",
     "need_key": True, "key_hint": "sk-...", "help": "https://platform.moonshot.cn/"},
    {"id": "volcengine", "label": "火山方舟 / 豆包（OpenAI 兼容）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "新用户有赠送额度",
     "base_url": "https://ark.cn-beijing.volces.com/api/v3", "model": "doubao-seed-1-6-flash",
     "need_key": True, "key_hint": "ARK API Key", "help": "https://console.volcengine.com/ark"},
    {"id": "minimax", "label": "MiniMax（OpenAI 兼容）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "",
     "base_url": "https://api.minimaxi.com/v1", "model": "MiniMax-M2",
     "need_key": True, "key_hint": "API Key", "help": "https://platform.minimaxi.com/"},
    # ---- 海外：以下多数需要在向导里填「运行时代理」 ----
    {"id": "openrouter", "label": "OpenRouter（:free 免费模型路由）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas",
     "free": ":free 模型约 50 次/天；一次性充值后约 1000 次/天",
     "base_url": "https://openrouter.ai/api/v1", "model": "openrouter/free",
     "need_key": True, "key_hint": "sk-or-...", "help": "https://openrouter.ai/keys"},
    {"id": "groq", "label": "Groq（极速，永久免费层）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas",
     "free": "约 30 次/分、1000 次/天、20 万 token/天",
     "base_url": "https://api.groq.com/openai/v1", "model": "openai/gpt-oss-120b",
     "need_key": True, "key_hint": "gsk_...", "help": "https://console.groq.com/keys"},
    {"id": "gemini", "label": "Google Gemini（OpenAI 兼容端点）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas",
     "free": "Flash / Flash-Lite 有免费层，无需信用卡",
     "base_url": "https://generativelanguage.googleapis.com/v1beta/openai/",
     "model": "gemini-2.5-flash", "need_key": True, "key_hint": "AIza...",
     "help": "https://aistudio.google.com/app/apikey"},
    {"id": "cloudflare", "label": "Cloudflare Workers AI", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas",
     "free": "约 10000 Neurons/天，无需信用卡",
     "base_url": "https://api.cloudflare.com/client/v4/accounts/替换成你的ACCOUNT_ID/ai/v1",
     "model": "@cf/meta/llama-3.3-70b-instruct-fp8-fast", "need_key": True,
     "key_hint": "Workers AI API Token", "help": "https://dash.cloudflare.com/"},
    {"id": "github_models", "label": "GitHub Models", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas",
     "free": "试用层，约 15 次/分、150 次/天（Copilot 额度）",
     "base_url": "https://models.github.ai/inference", "model": "openai/gpt-4o-mini",
     "need_key": True, "key_hint": "GitHub PAT", "help": "https://github.com/marketplace/models"},
    {"id": "cerebras", "label": "Cerebras", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas", "free": "",
     "base_url": "https://api.cerebras.ai/v1", "model": "llama-3.3-70b",
     "need_key": True, "key_hint": "csk-...", "help": "https://cloud.cerebras.ai/"},
    {"id": "mistral", "label": "Mistral AI", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas", "free": "",
     "base_url": "https://api.mistral.ai/v1", "model": "mistral-small-latest",
     "need_key": True, "key_hint": "API Key", "help": "https://console.mistral.ai/"},
    {"id": "together", "label": "Together AI", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas", "free": "",
     "base_url": "https://api.together.xyz/v1", "model": "meta-llama/Llama-3.3-70B-Instruct-Turbo",
     "need_key": True, "key_hint": "API Key", "help": "https://api.together.ai/"},
    {"id": "huggingface", "label": "Hugging Face Inference Providers", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas",
     "free": "每月有少量免费推理额度",
     "base_url": "https://router.huggingface.co/v1", "model": "Qwen/Qwen2.5-72B-Instruct",
     "need_key": True, "key_hint": "hf_...", "help": "https://huggingface.co/settings/tokens"},
    {"id": "sambanova", "label": "SambaNova", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas", "free": "有免费层（按日配额）",
     "base_url": "https://api.sambanova.ai/v1", "model": "Meta-Llama-3.3-70B-Instruct",
     "need_key": True, "key_hint": "API Key", "help": "https://cloud.sambanova.ai/"},
    {"id": "deepinfra", "label": "DeepInfra", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas", "free": "",
     "base_url": "https://api.deepinfra.com/v1/openai", "model": "meta-llama/Llama-3.3-70B-Instruct",
     "need_key": True, "key_hint": "API Key", "help": "https://deepinfra.com/"},
    {"id": "cohere", "label": "Cohere（OpenAI 兼容端点）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas", "free": "",
     "base_url": "https://api.cohere.com/compatibility/v1", "model": "command-r",
     "need_key": True, "key_hint": "API Key", "help": "https://dashboard.cohere.com/api-keys"},
    {"id": "openai", "label": "OpenAI / 任意 OpenAI 兼容中转", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "overseas", "free": "",
     "base_url": "https://api.openai.com/v1", "model": "gpt-4o-mini",
     "need_key": True, "key_hint": "sk-...", "help": "https://platform.openai.com/api-keys"},
    {"id": "anthropic", "label": "Anthropic Claude（原生协议）", "provider": "anthropic",
     "type": "anthropic_chat_completion", "protocol": "anthropic", "region": "overseas", "free": "",
     "base_url": "https://api.anthropic.com", "model": "claude-3-5-haiku-latest",
     "need_key": True, "key_hint": "sk-ant-...", "help": "https://console.anthropic.com/settings/keys"},
    # ---- 本机推理服务（group=server）----
    {"id": "ollama", "label": "Ollama（本机，通常不用 Key）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "server", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/"},
    {"id": "lmstudio", "label": "LM Studio（本机，通常不用 Key）", "provider": "lm_studio",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "server", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:1234/v1", "model": "local-model",
     "need_key": False, "key_hint": "留空即可", "help": "https://lmstudio.ai/"},
    {"id": "local_vllm", "label": "vLLM（本机 OpenAI 兼容服务）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "server", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:8000/v1", "model": "Qwen/Qwen2.5-7B-Instruct",
     "need_key": False, "key_hint": "留空即可", "help": "https://docs.vllm.ai/",
     "note": "模型名要和你启动时的 --served-model-name 一致；12GB 显存建议 --max-model-len 32768、--gpu-memory-utilization 0.85。"},
    {"id": "local_llamacpp", "label": "llama.cpp / llama-server（本机）", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "server", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:8080/v1", "model": "local-model",
     "need_key": False, "key_hint": "留空即可", "help": "https://github.com/ggml-org/llama.cpp",
     "note": "llama-server 的 --alias 就是这里要填的模型名；-ngl 99 全量 offload 到 GPU，--ctx-size 32768。"},
    # ---- 本地小模型（group=model）：7B 左右，中文陪聊优先，tools 表示支持 function calling ----
    # 说明：这些预设都走 Ollama 的 OpenAI 兼容端点，选中后由 step_local_model 自动拉模型。
    # 量化建议按 12GB 显存给；具体 tag 以 ollama.com/library 当前列表为准。
    # vision=True 的预设会在向导里自动勾「需要看图」，部署后用多模态数组验证应答。
    {"id": "local_qwen3_8b", "label": "本地·Qwen3-8B（中文陪聊首选）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:8b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3",
     "pull": "ollama pull qwen3:8b", "vram": "Q4 约 5GB，12GB 显存可开 32K 上下文",
     "tools": True, "note": "中文与工具调用最均衡，原生支持 function calling / MCP。这是 thinking 模型，本包已自动补 max_tokens=2048 防止思考吃光预算后 content 为空；想要秒回就换 Qwen2.5-7B。"},
    {"id": "local_qwen3_vl_8b", "label": "本地·Qwen3-VL-8B（可看图）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3-vl:8b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3-vl",
     "pull": "ollama pull qwen3-vl:8b", "vram": "Q4_K_M 约 6.5GB，12GB 显存够用",
     "tools": True, "vision": True,
     "note": "Qwen3-VL-8B 原生支持 vision / tools / thinking，需要 Ollama ≥ 0.12.7。选中会自动勾「这个模型需要看图」，部署时用多模态数组验证；纯文本模型千万别勾。thinking 会先想几秒，本包已自动补 max_tokens=2048；服务上下文要 32K，否则会报 prompt 超长。"},
    {"id": "local_qwen3_vl_8b_instruct", "label": "本地·Qwen3-VL-8B-Instruct（看图秒回）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "standard",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3-vl:8b-instruct",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3-vl",
     "pull": "ollama pull qwen3-vl:8b-instruct", "vram": "Q4_K_M 约 6.2GB，12GB 显存够用",
     "tools": True, "vision": True,
     "note": "和上面的 qwen3-vl:8b（Ollama 上等于 8b-thinking / latest）是两套不同权重，digest 不一样：Instruct 直接给答案、不写思维链，QQ 上秒回，也不会出现思考吃光预算后 content 为空。代价是复杂图表 / 数学推理弱 2~3 个点；对「看图聊天」这个用途更推荐这一档。同样需要 Ollama ≥ 0.12.7，选中会自动勾「需要看图」，部署时用多模态数组验证；纯文本模型千万别勾。"},
    {"id": "local_qwen25_7b", "label": "本地·Qwen2.5-7B（工具调用最稳）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:7b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen2.5",
     "pull": "ollama pull qwen2.5:7b", "vram": "Q4 约 4.7GB，Q8 约 8GB 也放得下",
     "tools": True, "note": "工具调用格式最稳定、通用闲聊基线，老一点但最不容易出怪话。想省事选这个。"},
    {"id": "local_glm4_9b", "label": "本地·GLM-4-9B-Chat（中文 Agent 向）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "glm4:9b-chat-q4_K_M",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/glm4",
     "pull": "ollama pull glm4:9b-chat-q4_K_M", "vram": "Q4_K_M 6.3GB，16K 上下文约 8.3GB",
     "tools": True, "note": "智谱出品，中文/工具集成友好，长上下文不错；9B 稍大但 12GB 很舒服。"},
    {"id": "local_llama31_8b", "label": "本地·Llama-3.1-8B（英文向）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "llama3.1:8b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/llama3.1",
     "pull": "ollama pull llama3.1:8b", "vram": "Q4 约 4.9GB",
     "tools": True, "note": "Meta 原生 function calling，通用能力强；中文明显不如 Qwen 系，中文陪聊不优先。"},
    {"id": "local_mistral7b", "label": "本地·Mistral-7B-Instruct（轻量）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "mistral:7b-instruct",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/mistral",
     "pull": "ollama pull mistral:7b-instruct", "vram": "Q4 约 4.4GB",
     "tools": True, "note": "参数提取准、跑得快，但中文偏弱；tag 以 Ollama 库当前列表为准。"},
    {"id": "local_gemma3_4b", "label": "本地·Gemma 3 4B（可看图 · 8G 显存）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "gemma3:4b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/gemma3",
     "pull": "ollama pull gemma3:4b", "vram": "Q4 约 3.4GB（含视觉塔），8G 显存够用",
     "tools": False, "vision": True,
     "note": "Ollama 官方标注 Text + Image 输入、128K 上下文，是 8G 显存里最便宜的看图档。中文一般、工具调用不稳，所以不勾工具、只当低负载备选；看图会走多模态数组，若回「没说什么」先发纯文字确认格式是否被端点接受。"},
    {"id": "local_qwen25_coder7b", "label": "本地·Qwen2.5-Coder-7B（代码向，不推荐陪聊）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5-coder:7b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen2.5-coder",
     "pull": "ollama pull qwen2.5-coder:7b", "vram": "Q4 约 4GB",
     "tools": True, "note": "代码专项，工具调用稳，但闲聊语感偏干；让主人改代码可以，陪聊请用通用版。"},
    {"id": "local_r1_distill7b", "label": "本地·R1-Distill-Qwen-7B（慎选）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "deepseek-r1:7b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/deepseek-r1",
     "pull": "ollama pull deepseek-r1:7b", "vram": "Q4 约 4.7GB",
     "tools": False, "note": "推理型会先想一大段再答，QQ 上等半天，也不适合工具调用；列出来只是让你别踩坑。"},
    # ---- 超小模型（size_class=small）：Q4 权重都 ≤ 3.4GB，8G 显存连 KV cache 一起也放得下 ----
    # 全部是 ollama.com/library 上已存在的官方 tag，大小 / 上下文按 2026-11-30 tag 页核对。
    # 一律不加 14B / 27B / 30B / 32B：Q4 权重就超过或逼近 12GB，违背「不超过 12G 显存」。
    {"id": "local_qwen3_vl_4b_instruct", "label": "本地·Qwen3-VL-4B-Instruct（看图 · 8G 显存首选）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3-vl:4b-instruct",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3-vl/tags",
     "pull": "ollama pull qwen3-vl:4b-instruct", "vram": "Q4_K_M 约 3.3GB，8G 显存宽松",
     "tools": True, "vision": True,
     "note": "4B 的 Instruct 版，看图 + 工具 + 秒回，权重只有 8B 的一半，8G 显卡最舒服的视觉档。原生 256K 上下文，需 Ollama ≥ 0.12.7；选中自动勾「需要看图」。看图走多模态数组，若回「没说什么」先发纯文字确认格式。"},
    {"id": "local_qwen3_vl_2b_instruct", "label": "本地·Qwen3-VL-2B-Instruct（最轻看图）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3-vl:2b-instruct",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3-vl/tags",
     "pull": "ollama pull qwen3-vl:2b-instruct", "vram": "Q4_K_M 约 1.9GB，核显都能跑",
     "tools": False, "vision": True,
     "note": "能看图的最小一档，1.9GB、256K 上下文，机器特别弱或只想测「发图链路通不通」时用。2B 工具调用容易漏参数，本包不勾工具；聊天质量明显低于 4B，别拿它当主力。需 Ollama ≥ 0.12.7。"},
    {"id": "local_qwen25vl_3b", "label": "本地·Qwen2.5-VL-3B（看图老款）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5vl:3b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen2.5vl/tags",
     "pull": "ollama pull qwen2.5vl:3b", "vram": "Q4_K_M 约 3.2GB，125K 上下文",
     "tools": False, "vision": True,
     "note": "上一代视觉模型，不需要 Ollama 0.12.7 那么新，老版本 Ollama 也能用；中文 OCR / 截图描述够用。工具调用未标注支持，本包不勾；想用新一代看图优先 Qwen3-VL-4B-Instruct。"},
    {"id": "local_qwen3_4b_instruct", "label": "本地·Qwen3-4B-Instruct（中文秒回 · 推荐）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:4b-instruct",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3/tags",
     "pull": "ollama pull qwen3:4b-instruct", "vram": "Q4_K_M 约 2.5GB，256K 上下文",
     "tools": True,
     "note": "8G 显存里最推荐的纯文本陪聊档：Instruct 版不写思维链，秒回、不会空回复，中文和工具调用都够用，权重只有 8B 的一半。注意别勾「需要看图」，它不是视觉模型。"},
    {"id": "local_qwen3_4b", "label": "本地·Qwen3-4B（思考版 · 慎选）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:4b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3/tags",
     "pull": "ollama pull qwen3:4b", "vram": "Q4_K_M 约 2.5GB，256K 上下文",
     "tools": True,
     "note": "和上面是同尺寸的两套权重：这个是 thinking 版，会先想几秒再答，复杂题略强但 QQ 上要等。本包按 qwen3 家族自动补 max_tokens=2048 防止思考吃光预算后 content 为空。想秒回就选 -Instruct 那档。"},
    {"id": "local_qwen25_3b", "label": "本地·Qwen2.5-3B（中文小钢炮）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:3b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen2.5/tags",
     "pull": "ollama pull qwen2.5:3b", "vram": "Q4 约 1.9GB，32K 上下文",
     "tools": True,
     "note": "1.9GB 的中文通用档，工具调用格式稳、无 thinking 延迟，比 7B 省一半显存。3B 的知识面和长文理解有限，聊深了会露怯，适合轻量陪聊 / 低负载常驻。"},
    {"id": "local_qwen25_1_5b", "label": "本地·Qwen2.5-1.5B（不到 1GB）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen2.5:1.5b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen2.5/tags",
     "pull": "ollama pull qwen2.5:1.5b", "vram": "Q4 约 986MB，32K 上下文",
     "tools": True,
     "note": "不到 1GB，几乎不占显存，适合只想让机器人「能回话」、或者边打游戏边挂着。1.5B 的中文和常识都比较弱，工具调用偶尔漏参数，别指望它跑复杂多步任务。"},
    {"id": "local_llama32_3b", "label": "本地·Llama-3.2-3B（英文向）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "llama3.2:3b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/llama3.2/tags",
     "pull": "ollama pull llama3.2:3b", "vram": "Q4 约 2.0GB，128K 上下文",
     "tools": True,
     "note": "Meta 官方小模型，英文语感好、128K 上下文，中文明显不如 Qwen 系。tag 页没直接标 tools，本包按官方能力勾上但格式偶发不稳；中文陪聊请优先 Qwen3-4B-Instruct / Qwen2.5-3B。"},
    {"id": "local_phi4mini", "label": "本地·Phi-4-mini 3.8B（推理向）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "phi4-mini:3.8b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/phi4-mini/tags",
     "pull": "ollama pull phi4-mini:3.8b", "vram": "Q4_K_M 约 2.5GB，128K 上下文",
     "tools": False,
     "note": "微软的小尺寸推理模型，数学 / 逻辑题比同体积中文模型强，128K 上下文；但中文闲聊生硬、tag 页未标工具能力，本包不勾工具。当个「便宜的脑力备选」可以，别当陪聊主力。"},
    {"id": "local_qwen3_1_7b", "label": "本地·Qwen3-1.7B（思考版 · 玩具档）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:1.7b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3/tags",
     "pull": "ollama pull qwen3:1.7b", "vram": "Q4_K_M 约 1.4GB，40K 上下文",
     "tools": True,
     "note": "1.4GB 的 thinking 模型，列出来主要是给低显存机器一个「会想一下」的玩法。QQ 上要先等几秒思考、质量也有限；本包自动补 max_tokens=2048。想轻量又秒回请选 Qwen2.5-1.5B 或 Qwen3-4B-Instruct。"},
    {"id": "local_qwen3_0_6b", "label": "本地·Qwen3-0.6B（仅测链路）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费", "size_class": "small",
     "base_url": "http://127.0.0.1:11434/v1", "model": "qwen3:0.6b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/qwen3/tags",
     "pull": "ollama pull qwen3:0.6b", "vram": "Q4_K_M 约 523MB，40K 上下文",
     "tools": False,
     "note": "523MB，下载几秒就好，专门用来验证「Ollama 装没装好、链路通不通」。聊天质量很低、不勾工具，别拿它当正式机器人。通了就换 Qwen3-4B-Instruct。"},
    # ---- 账号登录（订阅 OAuth，无需 API Key）----
    # 这几家没有公开的 OpenAI 兼容端点，靠安装包内的本机桥接把订阅账号转成
    # 127.0.0.1:8317/v1。base_url 只是向导里的默认值，实际端口由用户填、
    # 由 server.py::handle_keys 覆写，AstrBot 永远指向本机回环。
    # group=account 让前端单独分组；auth_mode=account 触发「账号登录」填写框。
    {"id": "account_gemini", "label": "🔑 Google 账号登录 · Gemini（不用 API Key）",
     "provider": "openai", "type": "openai_chat_completion", "protocol": "openai",
     "region": "overseas", "group": "account", "tier": "paid",
     "auth_mode": "account", "bridge_provider": "gemini", "bridge_port": 8317,
     "base_url": "http://127.0.0.1:8317/v1", "model": "gemini-2.5-flash",
     "need_key": False, "key_hint": "无需 API Key",
     "help": "https://github.com/router-for-me/CLIProxyAPI",
     "free": "", "context": "随账号 / 订阅额度", "tools": True, "vision": False,
     "caveat": "需个人 Google 账号授权，国内网络要代理；第三方桥接可能违反服务条款且凭据可能被吊销",
     "note": "选中后向导会出现「账号登录」框：在有浏览器的设备上完成授权，把桥接生成的凭据 JSON 全文粘进来。安装时自动拉起本机桥接并验证模型能应答。"},
    {"id": "account_claude", "label": "🔑 Claude Pro / Max 账号登录（不用 API Key）",
     "provider": "openai", "type": "openai_chat_completion", "protocol": "openai",
     "region": "overseas", "group": "account", "tier": "paid",
     "auth_mode": "account", "bridge_provider": "claude", "bridge_port": 8317,
     "base_url": "http://127.0.0.1:8317/v1", "model": "claude-sonnet-4-6",
     "need_key": False, "key_hint": "无需 API Key",
     "help": "https://github.com/router-for-me/CLIProxyAPI",
     "free": "", "context": "随订阅额度", "tools": True, "vision": False,
     "caveat": "需有效 Claude 付费订阅，token 有效期短需周期性重新授权；2026-11 起 Anthropic 使用条款明确限制代理路由个人订阅，风险自负",
     "note": "选中后向导会出现「账号登录」框。订阅 token 过期后重新登录、重新粘贴凭据即可。"},
    {"id": "account_codex", "label": "🔑 ChatGPT Plus / Pro 账号登录（不用 API Key）",
     "provider": "openai", "type": "openai_chat_completion", "protocol": "openai",
     "region": "overseas", "group": "account", "tier": "paid",
     "auth_mode": "account", "bridge_provider": "codex", "bridge_port": 8317,
     "base_url": "http://127.0.0.1:8317/v1", "model": "gpt-5",
     "need_key": False, "key_hint": "无需 API Key",
     "help": "https://github.com/router-for-me/CLIProxyAPI",
     "free": "", "context": "随订阅额度", "tools": True, "vision": False,
     "caveat": "需有效 ChatGPT 付费订阅，国内网络要代理；不要粘 Codex CLI 原生的 ~/.codex/auth.json（嵌套结构桥接读不了）",
     "note": "选中后向导会出现「账号登录」框。回调端口 1455 被占用时登录命令会自动换端口，按桥接输出为准。"},
    {"id": "custom", "label": "自定义 / 其他 OpenAI 兼容服务", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "",
     "base_url": "", "model": "", "need_key": True, "key_hint": "sk-...", "help": ""},
]

# 按《国内外免费AI_API完整清单》2026-11-30 版叠加选型元数据：
# tier / 额度 / 上下文 / 识图 / 工具 / 风险 / 已失效替代项，并追加新入口。
# 基础表只管地址和凭证，选型判断全部集中在 ai_catalog.py，方便按官方页面更新。
from ai_catalog import apply as _apply_ai_catalog  # noqa: E402
from ai_catalog import AVOID_LIST, GRANT_LIST, SCOPE_LABEL as _SCOPE_LABEL, \
    VERIFIED as AI_CATALOG_VERIFIED  # noqa: E402

_apply_ai_catalog(AI_PRESETS)

_TYPES = {"openai_chat_completion", "anthropic_chat_completion", "openai_responses",
          "googlegenai_chat_completion", "zhipu_chat_completion"}
_PROVIDERS = {p["provider"] for p in AI_PRESETS}
_PROTOCOLS = {"openai", "anthropic"}


# 本机 Qwen3 / R1 这类 thinking 模型：Ollama 的 /v1 端点把思考放进非标准的
# message.reasoning，AstrBot 只取 message.content。生成预算一旦不够写完思考，
# 就 finish_reason='length' + content='' -> EmptyModelOutputError（HTTP 却是 200）。
# 给本机 thinking 模型一个足够「思考 + 正文」的 max_tokens，是最省事的兜底。
THINKING_MODEL_MARKERS = ("qwen3", "deepseek-r1", "r1-distill")
# Qwen3 / Qwen3-VL 的 -instruct tag 是独立权重，直接给答案、不写思维链。
# 它们名字里也带 qwen3，必须显式排除，否则会被误判成 thinking 白加预算。
NON_THINKING_MARKERS = ("-instruct",)
LOCAL_THINKING_MAX_TOKENS = 2048


def custom_extra_body_for(model: str, base_url: str = "",
                          *, thinking: bool = False) -> dict:
    """给「思考型」模型补 max_tokens；其余保持空。

    两类来源：
      1) 本机 qwen3 / r1 系按名字识别（Ollama 把思考放在 message.reasoning，
         预算不够会 content='' + finish_reason=length）；
      2) thinking=True 由 check_ai 探测回填——响应里出现 reasoning 字段就
         记下来，不靠猜模型名。运营商网关 / 自建 vLLM 的推理模型走这条，
         例如 DeepSeek-V4-Flash 这类名字里完全没有 qwen3/r1 的。
    -instruct 是独立权重、本来不写思维链，一律排除；
    用户在后台自己调过的 max_tokens 会被 verify_wire_defaults 尊重。
    """
    m = str(model or "").lower()
    local = str(base_url or "").lower().startswith(
        ("http://127.0.0.1", "http://localhost", "http://[::1]"))
    if any(k in m for k in NON_THINKING_MARKERS):
        return {}
    if thinking or (local and any(k in m for k in THINKING_MODEL_MARKERS)):
        return {"max_tokens": LOCAL_THINKING_MAX_TOKENS}
    return {}


def _modalities_for(model: str = "", *, vision: bool = False) -> list[str]:
    """决定 provider.modalities。**默认一律空列表**，不再按模型名猜。

    AstrBot 4.29.x 的 tool_loop_agent_runner 三处逻辑（已逐行核对源码）：
      - _assemble_request_context_for_provider：modalities 为空 / None 时
        直接 `return await request.assemble_context()`，本轮 user 是【纯字符串】，
        且注释写明「Unconfigured defaults to support all modalities」。
      - _sanitize_contexts_for_provider：modalities 为空时直接返回 contexts，
        不会把历史里的 tool 消息改写、不会删 tool_calls。
      - _func_tool_for_provider：只有「modalities 是**非空** list 且不含
        tool_use」才把 ToolSet 清空返回 None。空列表这个分支根本不进，
        所以表情包 / 提醒 / 改签名这些 LLM 工具会**完整保留**。

    也就是说空列表同时满足两件看似矛盾的事：模型收得到纯文本正文，
    又能调用工具。写 ["text"] 反而两个都坏：正文被包成数组（很多纯文本
    OpenAI 兼容端点读不到，HTTP 200 却回「你好像没说什么」），工具也被清空。
    旧版按模型名猜视觉标记（gpt-4o / gemini-2 / claude-3 都在名单里），
    把最常见的文本模型误判成视觉模型，就是这个坑的来源。
    现在只有用户显式勾「这个模型要看图」才声明 image，并带上 tool_use
    以免工具被清空（视觉模型本来就走数组分支，用户自愿承担）。
    """
    return ["text", "image", "tool_use"] if vision else []


def normalize_proxy(raw: str | None) -> str:
    """把向导里填的代理整理成 AstrBot provider_sources.proxy 能用的字符串。

    支持：端口 10808 / 127.0.0.1:10808 / http://127.0.0.1:10808 /
    完整带认证的 http://user:pass@host:port。只支持 HTTP(S) 代理
    （Clash / v2ray 的混合端口、10808 都属于这类），socks5 不在支持范围。
    留空返回 ""（直连）。本机模型服务（Ollama / LM Studio）永远直连。
    """
    s = str(raw or "").strip()
    if not s or s.lower() in ("0", "off", "none", "直连", "no"):
        return ""
    if s.isdigit():                                   # 只填了端口
        port = int(s)
        if not (1 <= port <= 65535):
            raise ValueError("代理端口要在 1 到 65535 之间")
        return f"http://127.0.0.1:{port}"
    if "://" not in s:                                # 只接受 host:port
        if not re.fullmatch(r"[A-Za-z0-9._\-]+:\d{1,5}", s):
            raise ValueError("代理要填端口（如 10808）、host:port，或 http:// 开头的完整地址")
        s = "http://" + s
    if not (s.startswith("http://") or s.startswith("https://")):
        raise ValueError("代理要填端口（如 10808）或 http:// 开头的完整地址，暂不支持 socks5")
    if any(c.isspace() for c in s) or len(s) > 300:
        raise ValueError("代理地址不能有空格，也不能太长")
    return s.rstrip("/")


def preset(pid: str) -> dict:
    return next((p for p in AI_PRESETS if p["id"] == pid), AI_PRESETS[0])


def ai_public() -> list[dict]:
    """给前端 /api/info 用的精简预设表（不含任何密钥、不含凭据内容）。"""
    import account_bridge as bridge
    return [{"id": p["id"], "label": p["label"], "base_url": p["base_url"], "model": p["model"],
             "need_key": p["need_key"], "key_hint": p["key_hint"], "help": p["help"],
             "protocol": p["protocol"], "region": p.get("region", "cn"),
             "free": p.get("free", ""), "group": p.get("group", "service"),
             "pull": p.get("pull", ""), "vram": p.get("vram", ""),
             # standard = 7–9B（12GB 显存档）；small = ≤4B（8GB 显存也能跑）
             "size_class": p.get("size_class", "standard"),
             "tools": bool(p.get("tools", False)), "vision": bool(p.get("vision", False)),
             "note": p.get("note", ""),
             # ---- 账号登录（订阅 OAuth）：选中后前端切换成「账号登录」填写框 ----
             "auth_mode": p.get("auth_mode", ""),
             "bridge_provider": p.get("bridge_provider", ""),
             "bridge_port": int(p.get("bridge_port") or bridge.DEFAULT_PORT),
             "account_label": bridge.provider_info(p).get("label", ""),
             "account_steps": bridge.login_steps(p) if p.get("auth_mode") == "account" else "",
             "account_caveat": bridge.provider_info(p).get("caveat", ""),
             "account_disclaimer": bridge.DISCLAIMER if p.get("auth_mode") == "account" else "",
             # ---- 2026-11-30 核实清单的选型字段 ----
             # quota_scope / reset_rule 给「多模型自动切换」显示额度口径（L1 只展示，L3 用来共享计数）
             "quota_scope": p.get("quota_scope", "per_account"),
             "quota_scope_label": _SCOPE_LABEL.get(p.get("quota_scope", "per_account"), ""),
             "reset_rule": p.get("reset_rule", ""),
             "tier": p.get("tier", "paid"), "context": p.get("context", ""),
             "structured": bool(p.get("structured", False)),
             "caveat": p.get("caveat", ""), "alt": p.get("alt", ""),
             "disabled": bool(p.get("disabled", False)),
             "endpoint_unverified": bool(p.get("endpoint_unverified", False)),
             "verified": p.get("verified", AI_CATALOG_VERIFIED)}
            for p in AI_PRESETS]


def normalize_ai(*, preset_id="deepseek", base_url=None, model=None, provider=None,
                 ai_type=None, protocol=None) -> dict:
    """白名单校验后返回写进 AstrBot 的 AI 参数，防止坏值把后台配置写坏。"""
    p = preset(preset_id)
    # 用户常把 curl 里的完整地址（…/v1/chat/completions）直接粘进来；
    # AstrBot 的 api_base + check_ai 都会自己再拼 /chat/completions，必须截掉。
    base = normalize_base_url(str(base_url if base_url is not None else p["base_url"]))
    mdl = str(model if model is not None else p["model"]).strip()
    prov = str(provider or p["provider"]).strip()
    typ = str(ai_type or p["type"]).strip()
    proto = str(protocol or p["protocol"]).strip()
    if not (base.startswith("http://") or base.startswith("https://")) or len(base) > 300 or any(c.isspace() for c in base):
        raise ValueError("接口地址要写成完整的 http:// 或 https:// 开头，且不能有空格")
    if not mdl or len(mdl) > 128 or any(ord(c) < 32 for c in mdl):
        raise ValueError("模型名不能为空，且不能超过 128 个字符")
    if typ not in _TYPES or prov not in _PROVIDERS or proto not in _PROTOCOLS:
        raise ValueError("不支持的 AI 接口类型，请重新选择服务商")
    return {"preset_id": p["id"], "base_url": base, "model": mdl, "provider": prov,
            "type": typ, "protocol": proto, "need_key": bool(p["need_key"])}


def _token(n: int) -> str:
    return "".join(secrets.choice(string.ascii_letters + string.digits) for _ in range(n))


def new_secrets() -> dict:
    # AstrBot 要求密码含大写、小写、数字
    pw = secrets.choice(string.ascii_uppercase) + secrets.choice(string.ascii_lowercase) + \
        secrets.choice(string.digits) + _token(17)
    return {"dashboard_password": pw, "onebot_token": _token(24),
            "napcat_webui_token": _token(16), "jwt_secret": secrets.token_hex(32)}


def hash_dashboard_password(pw: str) -> tuple[str, str]:
    """与 AstrBot astrbot/core/utils/auth_password.py 相同的存储格式。"""
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", pw.encode("utf-8"), bytes.fromhex(salt), 600_000).hex()
    return f"pbkdf2_sha256$600000${salt}${digest}", hashlib.md5(pw.encode("utf-8")).hexdigest()


def pick_ports() -> dict:
    ports = {}
    for name, preferred in (("dashboard", 6185), ("onebot", 6199), ("napcat_webui", 6099)):
        port = free_port(preferred)
        while port in ports.values():
            port = free_port(port + 1)
        ports[name] = port
    return ports


def _read(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8-sig")) if path.exists() else {}


def _write(path: Path, data: dict) -> None:
    atomic_write_text(path, json.dumps(data, ensure_ascii=False, indent=2), backup=True)


def _upsert(items: list, item: dict) -> list:
    """按 id 原地替换，没有就追加。"""
    items = list(items or [])
    for i, old in enumerate(items):
        if isinstance(old, dict) and old.get("id") == item["id"]:
            items[i] = item
            return items
    return items + [item]


# ---- 多模型回退链：ID 与合并规则（ai_routes.py / installer.py 都复用这里） ----
ROUTE_SOURCE_PREFIX = "route_src_"
ROUTE_PROVIDER_PREFIX = "route/"
DEFAULT_ROUTER_PORT = 8318
ROUTER_SOURCE_ID = "route_src_ai_router"
ROUTER_PROVIDER_ID = "router/main"


def route_source_id(route_id: str) -> str:
    return f"{ROUTE_SOURCE_PREFIX}{route_id}"


def route_provider_id(route_id: str, model: str) -> str:
    safe = re.sub(r"[^A-Za-z0-9._-]", "-", str(model or "model"))[:60].strip("-") or "model"
    return f"{ROUTE_PROVIDER_PREFIX}{route_id}/{safe}"


def is_managed_provider_id(pid: str) -> bool:
    """本包生成的 provider（主模型 + 备用 + L3 网关）；AstrBot 自己建的不碰。"""
    return (pid == CHAT_PROVIDER_ID or pid == ROUTER_PROVIDER_ID
            or str(pid).startswith(ROUTE_PROVIDER_PREFIX))


def _route_signature(c: dict) -> tuple:
    """地址 / provider / type / Key / 代理 完全一致才能共用一个 provider_sources。"""
    return (str(c.get("base_url", "")).rstrip("/"), c.get("provider", ""),
            c.get("type", ""), str(c.get("key", "")), str(c.get("proxy", "")))


def _make_source(c: dict, sid: str) -> dict:
    key = str(c.get("key") or "")
    src = {"id": sid, "provider": c["provider"], "type": c["type"],
           "provider_type": "chat_completion", "enable": True,
           # 本机 Ollama / LM Studio 通常不需要真 key，但 AstrBot 要求 key 列表非空
           "key": [key] if key else ["ollama"],
           "api_base": c["base_url"], "timeout": 120,
           "proxy": c.get("proxy", "") or "", "custom_headers": {}}
    if c["type"] == "anthropic_chat_completion":
        src["anth_thinking_config"] = {"type": "", "budget": 0, "effort": ""}
    return src


def _make_provider(c: dict, sid: str, pid: str) -> dict:
    # 纯文本模型 modalities 必须为空；写 ["text"] 反而触发 runner 把 user 包成数组。
    # 每条路由各算各的，不能把主模型的「看图 / thinking 补 max_tokens」复制过去。
    return {"id": pid, "provider_source_id": sid, "model": c["model"],
            "modalities": _modalities_for(c["model"], vision=bool(c.get("vision", False))),
            "custom_extra_body": custom_extra_body_for(
                c["model"], c["base_url"], thinking=bool(c.get("thinking", False))),
            "enable": True}


def _build_ai_chain(primary: dict, routes: list[dict], *,
                    router_mode: bool = False,
                    router_port: int = DEFAULT_ROUTER_PORT) -> tuple[list[dict], list[dict], list[str]]:
    """展开成 (provider_sources, provider, 有序 fallback_provider_ids)。

    L1（默认）：主模型恒为第 1 个候选，备用按顺序进 fallback_provider_ids。
    L3：主 provider 指向本机网关；仍保留 L1 的真实上游 provider 作为 fallback，
        网关自己挂了 AstrBot 会按原顺序直接试真实上游（fail-open）。
    """
    candidates = [primary] + list(routes or [])
    sig_to_sid: dict[tuple, str] = {}
    upstream_sources: list[dict] = []
    for i, c in enumerate(candidates):
        sig = _route_signature(c)
        if sig in sig_to_sid:
            continue
        sid = SOURCE_ID if i == 0 else route_source_id(str(c.get("id") or f"r{i + 1}"))
        sig_to_sid[sig] = sid
        upstream_sources.append(_make_source(c, sid))
    upstream_providers: list[dict] = []
    upstream_fallback: list[str] = []
    for i, c in enumerate(candidates):
        sid = sig_to_sid[_route_signature(c)]
        pid = CHAT_PROVIDER_ID if i == 0 else route_provider_id(
            str(c.get("id") or f"r{i + 1}"), c["model"])
        upstream_providers.append(_make_provider(c, sid, pid))
        if i > 0:
            upstream_fallback.append(pid)
    if not router_mode:
        return upstream_sources, upstream_providers, upstream_fallback

    try:
        port = int(router_port)
    except (TypeError, ValueError):
        port = DEFAULT_ROUTER_PORT
    if not 1024 <= port <= 65535:
        port = DEFAULT_ROUTER_PORT
    router_src = {"id": ROUTER_SOURCE_ID, "provider": "openai", "type": "openai_chat_completion",
                  "provider_type": "chat_completion", "enable": True,
                  "key": ["router"], "api_base": f"http://127.0.0.1:{port}/v1",
                  "timeout": 120, "proxy": "", "custom_headers": {}}
    any_vision = bool(primary.get("vision")) or any(bool(r.get("vision")) for r in routes)
    # 有任一视觉候选就声明 image；纯文字 content 数组会由网关还原成字符串再转纯文本上游。
    router_prov = {"id": ROUTER_PROVIDER_ID, "provider_source_id": ROUTER_SOURCE_ID,
                   "model": "ai-router", "modalities":
                   ["text", "image", "tool_use"] if any_vision else [],
                   "custom_extra_body": {}, "enable": True}
    return (upstream_sources + [router_src],
            [router_prov] + upstream_providers,
            [CHAT_PROVIDER_ID] + upstream_fallback)


def write_astrbot_config(data_dir: Path, *, ports: dict, secrets: dict,
                         ai_key: str = "", ai_base_url: str | None = None, ai_model: str | None = None,
                         ai_provider: str | None = None, ai_type: str | None = None,
                         ai_protocol: str | None = None, ai_preset: str = "deepseek",
                         ai_proxy: str | None = None, vision: bool = False,
                         deepseek_key: str | None = None,
                         platform: str = "napcat", official_appid: str = "", official_secret: str = "",
                         owner_openid: str = "", ai_routes: list[dict] | None = None,
                         router_mode: bool = False,
                         router_port: int = DEFAULT_ROUTER_PORT,
                         ai_thinking: bool = False) -> None:
    """写 AstrBot 配置。deepseek_key 是旧版调用签名，保留兼容（等价于 ai_key + DeepSeek 预设）。

    【默认解决「模型收不到 user 信息」】不装任何补丁插件，全部在配置源头写死：
      provider.modalities = []            -> runner 把本轮 user 组装成纯字符串
      provider_settings.identifier / datetime_system_prompt = False
                                          -> 不往 user 消息塞 <system_reminder> 内容块
                                             （塞了会让 assemble_context 返回数组）
      provider.custom_extra_body        -> 不给非 DeepSeek 模型塞 thinking:disabled；
                                            本机 Qwen3/R1 这类 thinking 模型则补 max_tokens，
                                            避免思考吃光预算后 content 为空
      misc.sanitize_context_by_modalities = True -> 清理历史里的旧数组结构
    """
    if deepseek_key is not None and not ai_key:
        ai_key = deepseek_key
    ai = normalize_ai(preset_id=ai_preset, base_url=ai_base_url, model=ai_model,
                      provider=ai_provider, ai_type=ai_type, protocol=ai_protocol)
    proxy = normalize_proxy(ai_proxy)
    # 本机模型服务一律直连，别让代理把 127.0.0.1:11434 也劫走
    if ai["base_url"].lower().startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
        proxy = ""
    path = Path(data_dir) / "cmd_config.json"
    conf = _read(path)
    pbkdf2, md5 = hash_dashboard_password(secrets["dashboard_password"])
    conf.setdefault("dashboard", {}).update({
        "enable": True, "username": DASHBOARD_USER, "pbkdf2_password": pbkdf2, "password": md5,
        "password_storage_upgraded": True, "password_change_required": False,
        "jwt_secret": secrets["jwt_secret"], "host": "127.0.0.1", "port": ports["dashboard"],
    })
    # 长答案兜底：只在键缺失时补，用户在后台显式关掉 t2i 不会被覆盖。
    # 超过 800 字的纯文本回复由 AstrBot 渲染成图片，避开 QQ 文本 content 长度上限。
    for _k, _v in QQ_T2I_DEFAULTS.items():
        conf.setdefault(_k, _v)
    # 向导每次重跑 step_configs 都会重写这份配置；这几个开关必须在这里写死，
    # 否则 AstrBot 默认值（分段回复 true / 引用 / 空 @ 兜底）会把已修好的状态覆盖回去。
    ps = conf.setdefault("platform_settings", {})
    seg = ps.setdefault("segmented_reply", {})
    if isinstance(seg, dict):
        seg["enable"] = False
    ps["empty_mention_waiting_need_reply"] = False
    ps["reply_with_quote"] = False
    ps["reply_with_mention"] = False
    if platform == "official":
        adapter = {"id": PLATFORM_ID, "type": "qq_official", "enable": True, "appid": official_appid,
                   "secret": official_secret, "enable_group_c2c": True, "enable_guild_direct_message": False,
                   # 见 QQ_OFFICIAL_USE_MARKDOWN：代码块 / LaTeX / 长答案走 markdown 会被平台拒收，
                   # 表现为「QQ 上完全没回复」；纯文本 content 更稳。
                   "use_markdown": QQ_OFFICIAL_USE_MARKDOWN}
        owner_openid = owner_openid or UNBOUND_OWNER
        ps["enable_id_white_list"] = True
        whitelist = ps.setdefault("id_whitelist", [])
        owner_session = f"{PLATFORM_ID}:FriendMessage:{owner_openid}"
        if owner_session not in whitelist:
            whitelist.append(owner_session)
        admins = conf.setdefault("admins_id", [])
        if not is_unbound_owner(owner_openid) and owner_openid not in admins:
            admins.append(owner_openid)
    elif platform == "napcat":
        adapter = {"id": PLATFORM_ID, "type": "aiocqhttp", "enable": True, "ws_reverse_host": "127.0.0.1",
                   "ws_reverse_port": ports["onebot"], "ws_reverse_token": secrets["onebot_token"]}
    else:
        raise ValueError("不支持的 QQ 接入方式")
    conf["platform"] = _upsert(conf.get("platform", []), adapter)
    # ---- 多模型回退链（L1）-------------------------------------------------
    # AstrBot 4.29.3 原生支持 agent_runner.config.model.fallback_provider_ids：
    # 主 provider 请求失败时按顺序试后面的。这里把「主模型 + N 条备用」展开成
    # 多个 provider；地址/Key/代理完全相同的一组合并成 1 个 provider_sources，
    # 于是「一个 Gemini Key 跑多个模型、每个模型单独计额度」天然成立。
    # ai_routes 缺省时下面这段与旧版逐字节等价（1 source + 1 provider + 无 fallback）。
    primary = {"base_url": ai["base_url"], "model": ai["model"],
               "provider": ai["provider"], "type": ai["type"], "protocol": ai["protocol"],
               "proxy": proxy, "vision": vision, "key": ai_key, "id": "",
               # check_ai 探测到响应带 reasoning 字段时写进 state：给推理型
               # 接口补生成预算，避免 QQ 上「向导过了但空回复」。
               "thinking": bool(ai_thinking)}
    routes = []
    for raw in (ai_routes or []):
        r = dict(raw)
        # 调用方（installer）传的是已规范化的数据；这里再兜一层，兼容旧版本
        # state.json 或手工改过的配置里缺字段的情况，避免 KeyError 写坏配置。
        p = preset(str(r.get("preset") or "deepseek"))
        r["preset"] = str(r.get("preset") or "deepseek")
        r["base_url"] = r.get("base_url") or p["base_url"]
        r["model"] = r.get("model") or p["model"]
        r["provider"] = r.get("provider") or p["provider"]
        r["type"] = r.get("type") or p["type"]
        r["protocol"] = r.get("protocol") or p["protocol"]
        try:
            r["proxy"] = normalize_proxy(r.get("proxy"))
        except ValueError:
            r["proxy"] = ""
        r["vision"] = bool(r.get("vision") or p.get("vision"))
        r["key"] = r.get("key") or ai_key
        # 本机服务一律直连；调用方已经规范化过，这里再兜一层防止旧数据混进来
        if str(r["base_url"]).lower().startswith(
                ("http://127.0.0.1", "http://localhost", "http://[::1]")):
            r["proxy"] = ""
        routes.append(r)
    sources, providers, fallback_ids = _build_ai_chain(
        primary, routes, router_mode=router_mode, router_port=router_port)
    items = list(conf.get("provider_sources", []) or [])
    # 先清掉上一次生成、这次已删除的备用 / 网关条目，避免残留 source/provider 污染能力过滤
    keep_src = {s["id"] for s in sources}
    items = [s for s in items
             if not (isinstance(s, dict) and str(s.get("id", "")).startswith("route_src_")
                     and s.get("id") not in keep_src)]
    for s in sources:
        items = _upsert(items, s)
    conf["provider_sources"] = items
    plist = list(conf.get("provider", []) or [])
    keep_pid = {p["id"] for p in providers}
    plist = [p for p in plist
             if not (isinstance(p, dict)
                     and (str(p.get("id", "")).startswith("route/") or p.get("id") == ROUTER_PROVIDER_ID)
                     and p.get("id") not in keep_pid)]
    for p in providers:
        plist = _upsert(plist, p)
    conf["provider"] = plist
    runner = conf.setdefault("agent_runner", {"runner_type": "local", "config": {}})
    model_cfg = runner.setdefault("config", {}).setdefault("model", {})
    model_cfg["provider_id"] = ROUTER_PROVIDER_ID if router_mode else CHAT_PROVIDER_ID
    # L3 下 fallback 是「真实上游」；网关挂了 AstrBot 仍能按 L1 顺序接着用（fail-open）。
    model_cfg["fallback_provider_ids"] = fallback_ids
    # 按模型能力清理历史里不支持的图片/工具结构，避免旧格式继续混进请求
    runner.setdefault("config", {}).setdefault("misc", {})["sanitize_context_by_modalities"] = True
    pset = conf.setdefault("provider_settings", {})
    # 这两项会往 user 消息注入 <system_reminder> 内容块，可能把纯字符串又变成数组。
    # 默认关掉；需要模型知道昵称/时间时再手动开，但那时建议同时装支持数组的模型。
    pset["identifier"] = False
    pset["datetime_system_prompt"] = False
    pset["default_image_caption_provider_id"] = CHAT_PROVIDER_ID
    conf.setdefault("config_version", 5)
    _write(path, conf)


# 安装自检用的期望值。installer.step_llm_wire_check 会读回 cmd_config.json 逐项比对，
# 若被 AstrBot 默认值或旧配置覆盖，就在这里修回去（不依赖任何运行时插件）。
WIRE_DEFAULTS = {
    "provider_settings.identifier": False,
    "provider_settings.datetime_system_prompt": False,
    "platform_settings.segmented_reply.enable": False,
    "platform_settings.empty_mention_waiting_need_reply": False,
    "platform_settings.reply_with_quote": False,
    "platform_settings.reply_with_mention": False,
    "agent_runner.config.misc.sanitize_context_by_modalities": True,
}


def _get_path(cfg: dict, dotted: str):
    cur = cfg
    for part in dotted.split("."):
        if not isinstance(cur, dict):
            return None
        cur = cur.get(part)
    return cur


def _set_path(cfg: dict, dotted: str, value) -> None:
    parts = dotted.split(".")
    cur = cfg
    for part in parts[:-1]:
        nxt = cur.get(part)
        if not isinstance(nxt, dict):
            nxt = {}
            cur[part] = nxt
        cur = nxt
    cur[parts[-1]] = value


def _expected_route_modalities(vision: bool, routes: list[dict],
                               router_mode: bool = False) -> dict[str, list[str]]:
    """主模型 + 每条备用各自的 modalities 期望值（不能共用同一个开关）。"""
    want = {CHAT_PROVIDER_ID: ["text", "image", "tool_use"] if vision else []}
    for r in routes:
        pid = route_provider_id(str(r.get("id") or ""), str(r.get("model") or ""))
        want[pid] = ["text", "image", "tool_use"] if r.get("vision") else []
    if router_mode:
        any_vision = vision or any(bool(r.get("vision")) for r in routes)
        want[ROUTER_PROVIDER_ID] = ["text", "image", "tool_use"] if any_vision else []
    return want


def _expected_fallback_ids(routes: list[dict], router_mode: bool = False) -> list[str]:
    ids = [route_provider_id(str(r.get("id") or ""), str(r.get("model") or ""))
           for r in routes]
    return [CHAT_PROVIDER_ID] + ids if router_mode else ids


def verify_wire_defaults(data_dir: Path, *, vision: bool = False,
                         ai_routes: list[dict] | None = None,
                         router_mode: bool = False,
                         ai_thinking: bool = False) -> tuple[list[str], list[str]]:
    """读回配置，把「模型收不到 user 信息」相关的默认值修回去。

    返回 (修正过的字段列表, 仍不一致的字段列表)。不改 model / api_base / key / proxy。
    AstrBot 启动时会用内存里的默认配置合并文件，向导重跑 step_configs 也可能覆盖，
    所以在启动前再校验一次，比事后装插件靠谱。

    ai_routes 显式传入时（含空列表）额外校验回退链本身：AstrBot 的迁移助手会
    过滤掉不存在的 provider_id，版本升级也可能把 fallback_provider_ids 清掉，
    那样多模型就悄悄退化成单模型了。
    """
    path = Path(data_dir) / "cmd_config.json"
    conf = _read(path)
    routes = list(ai_routes or [])
    want_modal = _expected_route_modalities(vision, routes, router_mode)
    fixed, bad = [], []
    # v1.4.7：AstrBot 启动会把缺的顶层键用默认值（use_markdown=True / t2i=False）
    # 合并回来，启动前再修一次，否则长答案又会被 QQ 静默吞掉。
    fixed.extend(_ensure_qq_delivery(conf))
    wanted = dict(WIRE_DEFAULTS)
    wanted["agent_runner.config.model.provider_id"] = ROUTER_PROVIDER_ID if router_mode else CHAT_PROVIDER_ID
    for dotted, val in wanted.items():
        if _get_path(conf, dotted) != val:
            _set_path(conf, dotted, val)
            fixed.append(dotted)
    if ai_routes is not None:
        expect = _expected_fallback_ids(routes, router_mode)
        if _get_path(conf, "agent_runner.config.model.fallback_provider_ids") != expect:
            _set_path(conf, "agent_runner.config.model.fallback_provider_ids", expect)
            fixed.append("agent_runner.config.model.fallback_provider_ids")
    for p in conf.get("provider", []) or []:
        if not isinstance(p, dict) or not is_managed_provider_id(p.get("id", "")):
            continue
        want_modalities = want_modal.get(p.get("id"))
        if want_modalities is None:
            continue  # 残留的旧备用 provider，由 write_astrbot_config 负责清理
        if p.get("modalities") != want_modalities:
            p["modalities"] = want_modalities
            fixed.append("provider.modalities")
        extra = p.get("custom_extra_body")
        if not isinstance(extra, dict):
            extra = {}
        # 旧版给非 DeepSeek 模型塞的 thinking:disabled 会让 OpenAI 兼容端点报错，清掉。
        if "thinking" in extra:
            extra = {k: v for k, v in extra.items() if k != "thinking"}
            fixed.append("provider.custom_extra_body.thinking")
        src = next((s for s in conf.get("provider_sources", []) or []
                    if isinstance(s, dict) and s.get("id") == p.get("provider_source_id")), {})
        want_extra = custom_extra_body_for(
            str(p.get("model") or ""), str(src.get("api_base") or ""),
            thinking=bool(ai_thinking) if p.get("id") == CHAT_PROVIDER_ID else False)
        # 用户自己在后台调大过就尊重；只有缺或太小时补到够写完思考 + 正文。
        if want_extra and (not isinstance(extra.get("max_tokens"), int)
                           or extra["max_tokens"] < 1024):
            extra["max_tokens"] = want_extra["max_tokens"]
            fixed.append("provider.custom_extra_body.max_tokens")
        if extra != (p.get("custom_extra_body") or {}):
            p["custom_extra_body"] = extra
    if fixed:
        _write(path, conf)
    # 复核
    conf2 = _read(path)
    bad.extend(_qq_delivery_bad(conf2))
    for dotted, val in wanted.items():
        if _get_path(conf2, dotted) != val:
            bad.append(dotted)
    if ai_routes is not None and \
            _get_path(conf2, "agent_runner.config.model.fallback_provider_ids") != _expected_fallback_ids(routes, router_mode):
        bad.append("agent_runner.config.model.fallback_provider_ids")
    for p in conf2.get("provider", []) or []:
        if isinstance(p, dict) and is_managed_provider_id(p.get("id", "")):
            want_modalities = want_modal.get(p.get("id"))
            if want_modalities is None:
                continue
            if p.get("modalities") != want_modalities:
                bad.append("provider.modalities")
            src2 = next((s for s in conf2.get("provider_sources", []) or []
                         if isinstance(s, dict) and s.get("id") == p.get("provider_source_id")), {})
            need = custom_extra_body_for(
                str(p.get("model") or ""), str(src2.get("api_base") or ""),
                thinking=bool(ai_thinking) if p.get("id") == CHAT_PROVIDER_ID else False)
            got = p.get("custom_extra_body") or {}
            if need and (not isinstance(got, dict) or got.get("max_tokens", 0) < 1024):
                bad.append("provider.custom_extra_body.max_tokens")
            if isinstance(got, dict) and "thinking" in got:
                bad.append("provider.custom_extra_body.thinking")
    return fixed, bad


def ensure_data_writable(data_dir: Path) -> tuple[bool, str]:
    """确保 AstrBot 的数据目录和 logs 目录存在且当前进程可写。

    WebUI 的「导出诊断包」会把 zip 写进 data 目录；如果安装时某一步用了
    管理员身份、之后却用普通用户启动 AstrBot（或反过来），ACL 会不一致，
    导出时抛 `Diagnostic export failed: PermissionError`。这里只在安装期
    预建目录并试写一次，失败只返回原因让状态页提示，绝不中断安装。
    """
    base = Path(data_dir)
    try:
        base.mkdir(parents=True, exist_ok=True)
        (base / "logs").mkdir(parents=True, exist_ok=True)
        probe = base / "logs" / ".dsqq_write_probe"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        return True, ""
    except OSError as e:
        return False, str(e)


def _ws_client(ports: dict, secrets: dict) -> dict:
    return {"name": "AstrBot", "enable": True, "url": f"ws://127.0.0.1:{ports['onebot']}/ws",
            "messagePostFormat": "array", "reportSelfMessage": False, "reconnectInterval": 1000,
            "token": secrets["onebot_token"], "debug": False, "heartInterval": 1000}


def write_napcat_config(workdir: Path, *, ports: dict, secrets: dict) -> None:
    cfg = Path(workdir) / "config"
    webui = _read(cfg / "webui.json")
    webui.update({"host": "127.0.0.1", "port": ports["napcat_webui"], "token": secrets["napcat_webui_token"]})
    _write(cfg / "webui.json", webui)
    # 登录前不知道 QQ 号：NapCat 第一次登录时找不到 onebot11_<QQ>.json 就读 onebot11.json 另存一份
    default = {"network": {"httpServers": [], "httpSseServers": [], "httpClients": [], "websocketServers": [],
                           "websocketClients": [], "plugins": []},
               "musicSignUrl": "", "enableLocalFile2Url": False, "parseMultMsg": False}
    targets = [cfg / "onebot11.json"] + sorted(cfg.glob("onebot11_*.json"))
    for path in targets:
        conf = _read(path) or json.loads(json.dumps(default))
        conf.setdefault("network", {})["websocketClients"] = [_ws_client(ports, secrets)]
        _write(path, conf)
