"""「账号登录」模式：把订阅账号的 OAuth 凭据交给本机桥接代理，转成 /v1。

只做纯逻辑（凭据校验、配置生成、落盘、本地探测），不 import Windows 专有模块，
所以 Linux 沙盒里也能完整回归。进程的拉起/停止由 services.py 负责。

背景：Claude / ChatGPT Codex / Gemini 的订阅账号没有公开的 OpenAI 兼容端点，
必须靠 CLIProxyAPI 之类的本地桥接把 OAuth 凭据转成 127.0.0.1 的 /v1。
本模块不内置、也不实现任何 OAuth 授权流程——用户在自己有浏览器的设备上
完成授权，把桥接生成的凭据 JSON 全文粘进向导即可。
"""
import json
import os
import re
import urllib.error
import urllib.request
from pathlib import Path

# 三家主流账号登录入口。凭据文件名前缀与登录命令按桥接代理的约定填写，
# 字段结构不解析：上游改字段名时整文件落盘仍然有效。
PROVIDERS = {
    "gemini": {
        "label": "Google 账号 · Gemini",
        "default_model": "gemini-2.5-flash",
        "login_cmd": "cli-proxy-api.exe --login",
        "callback_port": 8085,
        "auth_prefix": "gemini-cli-oauth",
        "steps": [
            "在能打开 Google 的机器上装好桥接代理，运行 cli-proxy-api.exe --login，浏览器里登录个人 Google 账号。",
            "授权完成后，到它的认证目录找到 gemini-cli-oauth-*.json，用记事本打开、全文复制。",
            "把整段 JSON 粘到下面的框里；不要只粘 access_token，也不要改内容。",
        ],
        "caveat": "个人 Google 账号有每日免费额度；订阅/额度以账号实际状态为准。",
    },
    "claude": {
        "label": "Anthropic Claude Pro / Max",
        "default_model": "claude-sonnet-4-6",
        "login_cmd": "cli-proxy-api.exe --claude-login",
        "callback_port": 54545,
        "auth_prefix": "claude",
        "steps": [
            "在能打开 Anthropic 的机器上运行 cli-proxy-api.exe --claude-login，用 Claude Pro / Max 账号完成浏览器授权。",
            "到认证目录找到 claude-*.json，全文复制粘贴到下面。",
            "订阅 token 有效期较短（社区反馈约一周），过期后重新授权、重新粘贴即可。",
        ],
        "caveat": "需要有效的 Claude 付费订阅；免费账号无法调用模型。",
    },
    "codex": {
        "label": "ChatGPT Plus / Pro · Codex",
        "default_model": "gpt-5",
        "login_cmd": "cli-proxy-api.exe --codex-login",
        "callback_port": 1455,
        "auth_prefix": "codex",
        "steps": [
            "在能打开 OpenAI 的机器上运行 cli-proxy-api.exe --codex-login，用 ChatGPT Plus / Pro 账号完成浏览器授权。",
            "到认证目录找到 codex-*.json，全文复制粘贴到下面。",
            "注意：不要粘 Codex CLI 自己的 ~/.codex/auth.json，那个是嵌套结构，桥接读不了。",
        ],
        "caveat": "需要有效的 ChatGPT 付费订阅；回调端口 1455 被占用时登录命令会换端口。",
    },
}

DEFAULT_PORT = 8317
BRIDGE_DIRNAME = "bridge"
AUTH_DIRNAME = "auth"
CONFIG_NAME = "config.yaml"
EXE_NAME = "cli-proxy-api.exe"
MARKER_NAME = "available.txt"  # 构建期写进 boot，向导据此判断本包是否已内置桥接
MAX_CREDENTIAL_BYTES = 64 * 1024

DISCLAIMER = (
    "账号登录用第三方开源桥接把你的订阅账号转成本机 OpenAI 兼容接口，"
    "可能违反对应厂商的服务条款，凭据也可能被吊销；本包仅供个人合法学习与自用测试，"
    "禁止转售、共享、商用中转或规避地区限制，后果自负。凭据只存在本机安装目录，"
    "日志会脱敏；卸载时随安装目录一起删除。生产用途请改用厂商官方 API Key。"
)


def is_account_preset(preset: dict | None) -> bool:
    return bool(preset) and preset.get("auth_mode") == "account"


def provider_info(preset: dict | None) -> dict:
    return PROVIDERS.get((preset or {}).get("bridge_provider") or "", {})


def base_url(port: int = DEFAULT_PORT) -> str:
    return f"http://127.0.0.1:{int(port)}/v1"


def models_url(port: int = DEFAULT_PORT) -> str:
    return base_url(port) + "/models"


def chat_url(port: int = DEFAULT_PORT) -> str:
    return base_url(port) + "/chat/completions"


def normalize_port(value) -> int:
    """端口只接受 1024–65535 的纯数字，避免把坏值写进配置或拼进 URL。"""
    text = str(value or "").strip()
    if not re.fullmatch(r"\d{4,5}", text):
        raise ValueError("本地桥接端口要填 1024–65535 之间的数字")
    port = int(text)
    if not (1024 <= port <= 65535):
        raise ValueError("本地桥接端口要填 1024–65535 之间的数字")
    return port


def parse_credential(text: str) -> dict:
    """校验粘贴的凭据，返回解析后的 dict。

    故意不解析具体字段：上游版本迭代会改字段名，整文件落盘最稳。
    但要做三道防呆，避免用户粘错东西后「登录成功却 0 模型」：
      1. 必须是 JSON object，且不能大到离谱；
      2. 不能是 CLI 原生的嵌套 auth.json（tokens 子对象）；
      3. 至少要有一个 token / refresh / access 类的键。
    """
    raw = str(text or "").strip()
    if not raw:
        raise ValueError("把桥接生成的凭据 JSON 全文粘进来")
    if len(raw.encode("utf-8")) > MAX_CREDENTIAL_BYTES:
        raise ValueError("凭据内容太长，确认粘的是单个 JSON 文件而不是日志或别的文本")
    try:
        data = json.loads(raw)
    except (ValueError, TypeError) as e:
        raise ValueError("这不是合法的 JSON：请复制凭据文件的完整内容，包括开头结尾的大括号") from e
    if not isinstance(data, dict) or not data:
        raise ValueError("凭据要是一个非空的 JSON 对象（{...}），不是数组或纯字符串")
    keys = {str(k).lower() for k in data}
    if "auth_mode" in keys or "tokens" in keys:
        raise ValueError(
            "这看起来是 Codex / Claude CLI 原生的 auth.json（嵌套 tokens 结构）。"
            "本包要的是桥接代理认证目录里生成的 codex-*.json / claude-*.json，请换那个文件。")
    if not any(any(word in k for word in ("token", "refresh", "access", "credential")) for k in keys):
        raise ValueError(
            "没找到 token / refresh_token / access_token 之类的字段，确认粘的是 OAuth 凭据文件，"
            "不是 API Key 字符串或登录页面源码")
    return data


def credential_filename(provider: str, label: str = "") -> str:
    """按桥接约定命名：gemini-cli-oauth-<备注>.json / claude-<备注>.json / codex-<备注>.json。"""
    info = PROVIDERS.get(provider, {})
    prefix = info.get("auth_prefix") or provider or "account"
    safe = re.sub(r"[^A-Za-z0-9._@+-]", "-", str(label or "").strip())
    safe = re.sub(r"\.{2,}", "", safe)   # 备注里混进 ../ 也不能变成路径片段
    safe = re.sub(r"-{2,}", "-", safe)
    safe = safe.strip("-.")[:64].strip("-")
    return f"{prefix}-{safe or 'account'}.json"


def render_config(*, port: int, api_key: str, auth_dir: Path, proxy_url: str = "") -> str:
    """生成桥接的最小 config.yaml。auth-dir 用绝对路径，避免 cwd 差异导致读不到凭据。"""
    port = normalize_port(port)
    auth = str(Path(auth_dir).resolve()).replace("\\", "/")
    key = str(api_key).replace('"', "").replace("\n", "").strip()
    proxy = str(proxy_url or "").replace('"', "").replace("\n", "").strip()
    lines = [
        "# 由 QQBotAI 一键包生成；只绑本机回环，凭据与日志都不出这台机器。",
        'host: "127.0.0.1"',
        f"port: {port}",
        "tls:",
        "  enable: false",
        f'auth-dir: "{auth}"',
        "api-keys:",
        f'  - "{key}"',
        "remote-management:",
        "  allow-remote: false",
        '  secret-key: ""',
        f'proxy-url: "{proxy}"',
        "",
    ]
    return "\n".join(lines)


def write_files(root: Path, *, preset: dict, credential: str, label: str,
                port: int, api_key: str, proxy_url: str = "") -> dict:
    """把 config.yaml 和凭据 JSON 落进 <root>/bridge/，返回路径。幂等，可反复重跑。"""
    port = normalize_port(port)
    data = parse_credential(credential)
    provider = (preset or {}).get("bridge_provider") or ""
    bridge = Path(root) / BRIDGE_DIRNAME
    auth = bridge / AUTH_DIRNAME
    bridge.mkdir(parents=True, exist_ok=True)
    auth.mkdir(parents=True, exist_ok=True)
    # 同一家换账号/换备注时，先清掉旧的同前缀凭据，避免多账号混用。
    prefix = PROVIDERS.get(provider, {}).get("auth_prefix", provider or "account") + "-"
    for old in auth.glob(prefix + "*.json"):
        old.unlink(missing_ok=True)
    cred_path = auth / credential_filename(provider, label)
    cfg_path = bridge / CONFIG_NAME
    cred_path.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    cfg_path.write_text(render_config(port=port, api_key=api_key, auth_dir=auth,
                                      proxy_url=proxy_url), encoding="utf-8")
    try:
        os.chmod(cred_path, 0o600)  # Windows 上由目录 ACL 决定；POSIX 下收紧
    except OSError:
        pass
    return {"config": cfg_path, "credential": cred_path, "auth_dir": auth, "port": port}


def probe(port: int, api_key: str, model: str, *, opener=None, timeout: float = 12) -> tuple[bool, str]:
    """真实探测本地桥接：先列模型，再发一句 ping，确认订阅额度确实能出内容。

    只看 HTTP 200 不够——OAuth 成功但订阅失效时，模型列表能返回、聊天却 401/402。
    opener 可注入，便于 Linux 单测。
    """
    call = opener or urllib.request.urlopen
    headers = {"Authorization": f"Bearer {api_key}", "Content-Type": "application/json"}
    try:
        req = urllib.request.Request(models_url(port), headers=headers)
        with call(req, timeout=timeout) as r:
            if getattr(r, "status", 200) != 200:
                return False, f"桥接服务返回了 HTTP {r.status}，确认端口和 api-keys 配置"
            payload = json.loads(r.read() or b"{}")
        if not isinstance(payload, dict) or not (payload.get("data") or payload.get("models")):
            return False, "桥接起来了，但一个模型都没有：凭据没被识别，或订阅已失效，重新授权后再粘贴一次"
    except urllib.error.HTTPError as e:
        return False, f"桥接拒绝了本地请求（HTTP {e.code}）：api-keys 与 AstrBot 里的 Key 要一致"
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, f"连不上本机桥接（127.0.0.1:{port}）：{type(e).__name__}，稍后重试或看 logs/bridge.log"
    body = json.dumps({"model": model, "messages": [{"role": "user", "content": "ping"}],
                       "max_tokens": 8, "stream": False}).encode()
    try:
        req = urllib.request.Request(chat_url(port), data=body, headers=headers, method="POST")
        with call(req, timeout=timeout) as r:
            status = getattr(r, "status", 200)
            raw = r.read() or b"{}"
        if status in (401, 402, 403):
            return False, "账号授权已失效或订阅不含 API 用量，请在有浏览器的设备上重新登录并重新粘贴凭据"
        if status >= 400:
            return False, f"模型没应答（HTTP {status}）：确认模型名在 /v1/models 列表里，且订阅仍有额度"
        reply = json.loads(raw)
        choices = reply.get("choices") or []
        text = (choices[0].get("message", {}).get("content") if choices else "") or ""
        if not str(text).strip():
            return False, "连上了但模型没返回正文：换个 /v1/models 里的模型名，或确认订阅额度"
    except urllib.error.HTTPError as e:
        if e.code in (401, 402, 403):
            return False, "账号授权已失效或订阅不含 API 用量，请在有浏览器的设备上重新登录并重新粘贴凭据"
        return False, f"模型没应答（HTTP {e.code}）：确认模型名与订阅额度"
    except (urllib.error.URLError, OSError, ValueError) as e:
        return False, f"调模型时出错：{type(e).__name__}，确认桥接日志 logs/bridge.log"
    return True, f"账号登录可用，模型 {model} 已应答"


def login_steps(preset: dict | None) -> str:
    info = provider_info(preset)
    if not info:
        return ""
    steps = info.get("steps") or []
    head = f"运行 {info.get('login_cmd', '桥接登录命令')}（回调端口 {info.get('callback_port', '见桥接输出')}）"
    return "\n".join(f"{i}. {s}" for i, s in enumerate([head] + list(steps), 1))
