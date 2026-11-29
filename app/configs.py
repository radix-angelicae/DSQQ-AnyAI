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

from checks import free_port
from fileio import atomic_write_text

DASHBOARD_USER = "dafeiyu"
PLATFORM_ID = "dafeiyu"
# 这些是内部稳定 ID（沿用旧版值，保证老安装的 cmd_config.json 能被原地升级），
# 不代表绑定的服务商；实际走哪家由 ai_* 参数决定。
SOURCE_ID = "deepseek_source"
CHAT_MODEL = "deepseek-flash"
CHAT_PROVIDER_ID = f"deepseek/{CHAT_MODEL}"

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
    {"id": "local_gemma3_4b", "label": "本地·Gemma 3 4B（最省显存）", "provider": "ollama",
     "type": "openai_chat_completion", "protocol": "openai", "region": "local",
     "group": "model", "free": "本机运行，完全免费",
     "base_url": "http://127.0.0.1:11434/v1", "model": "gemma3:4b",
     "need_key": False, "key_hint": "留空即可", "help": "https://ollama.com/library/gemma3",
     "pull": "ollama pull gemma3:4b", "vram": "Q4 约 3GB",
     "tools": False, "note": "最轻、最凉快，但中文一般、工具调用不稳；只当低负载备选。"},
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
    {"id": "custom", "label": "自定义 / 其他 OpenAI 兼容服务", "provider": "openai",
     "type": "openai_chat_completion", "protocol": "openai", "region": "cn", "free": "",
     "base_url": "", "model": "", "need_key": True, "key_hint": "sk-...", "help": ""},
]

_TYPES = {"openai_chat_completion", "anthropic_chat_completion", "openai_responses",
          "googlegenai_chat_completion", "zhipu_chat_completion"}
_PROVIDERS = {p["provider"] for p in AI_PRESETS}
_PROTOCOLS = {"openai", "anthropic"}


# 本机 Qwen3 / R1 这类 thinking 模型：Ollama 的 /v1 端点把思考放进非标准的
# message.reasoning，AstrBot 只取 message.content。生成预算一旦不够写完思考，
# 就 finish_reason='length' + content='' -> EmptyModelOutputError（HTTP 却是 200）。
# 给本机 thinking 模型一个足够「思考 + 正文」的 max_tokens，是最省事的兜底。
THINKING_MODEL_MARKERS = ("qwen3", "deepseek-r1", "r1-distill")
LOCAL_THINKING_MAX_TOKENS = 2048


def custom_extra_body_for(model: str, base_url: str = "") -> dict:
    """只给本机 thinking 模型加 max_tokens；其余保持空。

    云端 / DeepSeek / 不带思考的模型一律不动，避免塞入不支持的字段；
    用户在后台自己调过的 max_tokens 会被 verify_wire_defaults 尊重。
    """
    m = str(model or "").lower()
    local = str(base_url or "").lower().startswith(
        ("http://127.0.0.1", "http://localhost", "http://[::1]"))
    if local and any(k in m for k in THINKING_MODEL_MARKERS):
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
    """给前端 /api/info 用的精简预设表（不含任何密钥）。"""
    return [{"id": p["id"], "label": p["label"], "base_url": p["base_url"], "model": p["model"],
             "need_key": p["need_key"], "key_hint": p["key_hint"], "help": p["help"],
             "protocol": p["protocol"], "region": p.get("region", "cn"),
             "free": p.get("free", ""), "group": p.get("group", "service"),
             "pull": p.get("pull", ""), "vram": p.get("vram", ""),
             "tools": bool(p.get("tools", False)), "vision": bool(p.get("vision", False)),
             "note": p.get("note", "")}
            for p in AI_PRESETS]


def normalize_ai(*, preset_id="deepseek", base_url=None, model=None, provider=None,
                 ai_type=None, protocol=None) -> dict:
    """白名单校验后返回写进 AstrBot 的 AI 参数，防止坏值把后台配置写坏。"""
    p = preset(preset_id)
    base = str(base_url if base_url is not None else p["base_url"]).strip().rstrip("/")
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


def write_astrbot_config(data_dir: Path, *, ports: dict, secrets: dict,
                         ai_key: str = "", ai_base_url: str | None = None, ai_model: str | None = None,
                         ai_provider: str | None = None, ai_type: str | None = None,
                         ai_protocol: str | None = None, ai_preset: str = "deepseek",
                         ai_proxy: str | None = None, vision: bool = False,
                         deepseek_key: str | None = None,
                         platform: str = "napcat", official_appid: str = "", official_secret: str = "",
                         owner_openid: str = "") -> None:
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
                   "secret": official_secret, "enable_group_c2c": True, "enable_guild_direct_message": False}
        owner_openid = owner_openid or "DAFEIYU_UNBOUND_OWNER"
        ps["enable_id_white_list"] = True
        whitelist = ps.setdefault("id_whitelist", [])
        owner_session = f"{PLATFORM_ID}:FriendMessage:{owner_openid}"
        if owner_session not in whitelist:
            whitelist.append(owner_session)
        admins = conf.setdefault("admins_id", [])
        if owner_openid != "DAFEIYU_UNBOUND_OWNER" and owner_openid not in admins:
            admins.append(owner_openid)
    elif platform == "napcat":
        adapter = {"id": PLATFORM_ID, "type": "aiocqhttp", "enable": True, "ws_reverse_host": "127.0.0.1",
                   "ws_reverse_port": ports["onebot"], "ws_reverse_token": secrets["onebot_token"]}
    else:
        raise ValueError("不支持的 QQ 接入方式")
    conf["platform"] = _upsert(conf.get("platform", []), adapter)
    source = {
        "id": SOURCE_ID, "provider": ai["provider"], "type": ai["type"],
        "provider_type": "chat_completion", "enable": True,
        # 本机 Ollama / LM Studio 通常不需要真 key，但 AstrBot 要求 key 列表非空
        "key": [ai_key] if ai_key else ["ollama"],
        "api_base": ai["base_url"], "timeout": 120, "proxy": proxy, "custom_headers": {},
    }
    if ai["type"] == "anthropic_chat_completion":
        source["anth_thinking_config"] = {"type": "", "budget": 0, "effort": ""}
    conf["provider_sources"] = _upsert(conf.get("provider_sources", []), source)
    # 纯文本模型 modalities 必须为空；写 ["text"] 反而触发 runner 把 user 包成数组。
    # 只有用户显式勾了「要看图」才声明 image。
    modalities = _modalities_for(ai["model"], vision=vision)
    conf["provider"] = _upsert(conf.get("provider", []), {
        "id": CHAT_PROVIDER_ID, "provider_source_id": SOURCE_ID, "model": ai["model"],
        "modalities": modalities,
        "custom_extra_body": custom_extra_body_for(ai["model"], ai["base_url"]),
        "enable": True,
    })
    runner = conf.setdefault("agent_runner", {"runner_type": "local", "config": {}})
    runner.setdefault("config", {}).setdefault("model", {})["provider_id"] = CHAT_PROVIDER_ID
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


def verify_wire_defaults(data_dir: Path, *, vision: bool = False) -> tuple[list[str], list[str]]:
    """读回配置，把「模型收不到 user 信息」相关的默认值修回去。

    返回 (修正过的字段列表, 仍不一致的字段列表)。不改 model / api_base / key / proxy。
    AstrBot 启动时会用内存里的默认配置合并文件，向导重跑 step_configs 也可能覆盖，
    所以在启动前再校验一次，比事后装插件靠谱。
    """
    path = Path(data_dir) / "cmd_config.json"
    conf = _read(path)
    fixed, bad = [], []
    wanted = dict(WIRE_DEFAULTS)
    for dotted, val in wanted.items():
        if _get_path(conf, dotted) != val:
            _set_path(conf, dotted, val)
            fixed.append(dotted)
    for p in conf.get("provider", []) or []:
        if not isinstance(p, dict) or p.get("id") != CHAT_PROVIDER_ID:
            continue
        want_modalities = ["text", "image", "tool_use"] if vision else []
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
        want_extra = custom_extra_body_for(str(p.get("model") or ""),
                                          str(src.get("api_base") or ""))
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
    for dotted, val in wanted.items():
        if _get_path(conf2, dotted) != val:
            bad.append(dotted)
    for p in conf2.get("provider", []) or []:
        if isinstance(p, dict) and p.get("id") == CHAT_PROVIDER_ID:
            if p.get("modalities") != (["text", "image", "tool_use"] if vision else []):
                bad.append("provider.modalities")
            src2 = next((s for s in conf2.get("provider_sources", []) or []
                         if isinstance(s, dict) and s.get("id") == p.get("provider_source_id")), {})
            need = custom_extra_body_for(str(p.get("model") or ""),
                                         str(src2.get("api_base") or ""))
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
