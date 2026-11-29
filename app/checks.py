"""安装路径、端口和各类 key 的检查。所有返回给用户的文字都是中文人话。

check_ai 用于任意 AI 服务；check_deepseek 保留为 DeepSeek 余额接口专用（旧调用与单测兼容）。
"""
import json
import os
import shutil
import socket
import urllib.error
import urllib.request
import uuid
from pathlib import Path

QQ_ACCESS_TOKEN = "https://bots.qq.com/app/getAppAccessToken"
DEEPSEEK_BALANCE = "https://api.deepseek.com/user/balance"
SILICONFLOW_EMBED = "https://api.siliconflow.cn/v1/embeddings"
DOUBAO_TTS = "https://openspeech.bytedance.com/api/v3/tts/create"
DOUBAO_RESOURCE = "seed-audio-1.0"
DEFAULT_VOICE = "一个憨萌软糯的小女生，声音甜甜的、有点奶，十几岁的感觉，嘴馋爱撒娇，带一点小傲娇"


def default_install_path() -> str:
    """新安装默认目录。旧版装在 D:\\DaFeiYu 的实例由 store.last_install 兼容读回。"""
    return "D:\\QQBotAI" if os.path.exists("D:\\") else "C:\\QQBotAI"


def check_install_path(path: str, min_free_gb: float = 10) -> str | None:
    path = (path or "").strip()
    if not path:
        return "先选一个安装位置"
    if not path.isascii() or " " in path:
        return "路径里不能有中文和空格，换一个，比如 D:\\QQBotAI"
    p = Path(path)
    if not p.is_absolute() or not p.drive:
        return "要写完整路径，比如 D:\\QQBotAI"
    if p.exists():
        if not p.is_dir():
            return "这是个文件，不是文件夹，换一个"
        known_install = any(marker.is_file() for marker in (p / "state.json", p / "state.json.bak", p / "astrbot" / "data" / "cmd_config.json"))
        if any(child.name != ".controller.lock" for child in p.iterdir()) and not known_install:
            return "这个文件夹里已经有别的东西了，换一个空文件夹"
    probe = p
    while not probe.exists():
        if probe.parent == probe:
            return "这个盘不存在，换一个"
        probe = probe.parent
    free_gb = shutil.disk_usage(probe).free / 1024**3
    if free_gb < min_free_gb:
        return f"这个盘剩余空间只有 {free_gb:.1f}G，至少要 {min_free_gb:g}G，换个盘"
    return None


def _bindable(host: str, port: int) -> bool:
    # 只 bind 不 listen，不会触发防火墙弹窗
    with socket.socket() as s:
        try:
            s.bind((host, port))
            return True
        except OSError:
            return False


def free_port(preferred: int) -> int:
    """Windows 上别人占着 0.0.0.0:p 时 127.0.0.1:p 仍能 bind，反之亦然，所以两个都试。"""
    port = preferred
    while port < 65535:
        if _bindable("127.0.0.1", port) and _bindable("0.0.0.0", port):
            return port
        port += 1
    raise RuntimeError("找不到空闲端口")


def _call(opener, url, *, headers=None, body=None, timeout=20):
    """发请求，返回 (status, dict)；网络不通时抛 URLError。"""
    data = json.dumps(body, ensure_ascii=False).encode("utf-8") if body is not None else None
    req = urllib.request.Request(url, data=data, method="POST" if data else "GET")
    for k, v in (headers or {}).items():
        req.add_header(k, v)
    if data:
        req.add_header("Content-Type", "application/json")
    try:
        with opener(req, timeout=timeout) as r:
            status, raw = r.status, r.read()
    except urllib.error.HTTPError as e:
        status, raw = e.code, e.read()
    try:
        return status, json.loads(raw or b"{}")
    except ValueError:
        return status, {"raw": raw[:200].decode("utf-8", "replace")}


def check_official(app_id: str, secret: str, opener=urllib.request.urlopen) -> tuple[bool, str]:
    try:
        status, data = _call(opener, QQ_ACCESS_TOKEN,
                             body={"appId": app_id.strip(), "clientSecret": secret.strip()}, timeout=10)
    except (urllib.error.URLError, OSError):
        return False, "暂时连不上 QQ 平台，请检查网络后重试。原凭证未更改。"
    if status == 401 or (isinstance(data, dict) and str(data.get("code")) == "100016"):
        return False, "QQ 平台拒绝了凭证，请复制同一个机器人的 AppID 和最新 AppSecret。原凭证未更改。"
    if status == 200 and isinstance(data, dict) and data.get("access_token") and data.get("expires_in"):
        return True, "QQ 凭证验证通过"
    return False, "QQ 平台暂未通过验证，请稍后重试或检查机器人权限。原凭证未更改。"


def check_deepseek(key: str, opener=urllib.request.urlopen) -> tuple[bool, str]:
    try:
        status, data = _call(opener, DEEPSEEK_BALANCE, headers={"Authorization": f"Bearer {key.strip()}"})
    except (urllib.error.URLError, OSError):
        return False, "连不上 DeepSeek，检查一下网络"
    if status in (401, 403):
        return False, "key 不对，回 DeepSeek 开放平台重新复制一下"
    if status != 200:
        return False, f"DeepSeek 返回了错误（{status}），过一会儿再试"
    if not data.get("is_available"):
        return False, "余额不够了，先去 DeepSeek 开放平台充值"
    infos = data.get("balance_infos") or [{}]
    return True, f"可以用，余额 {infos[0].get('total_balance', '?')} 元"


def check_siliconflow(key: str, opener=urllib.request.urlopen) -> tuple[bool, str]:
    try:
        status, data = _call(opener, SILICONFLOW_EMBED, headers={"Authorization": f"Bearer {key.strip()}"},
                             body={"model": "BAAI/bge-m3", "input": "你好"})
    except (urllib.error.URLError, OSError):
        return False, "连不上硅基流动，检查一下网络"
    if status in (401, 403):
        return False, "key 不对，回硅基流动「API 密钥」页面重新复制一下"
    if status != 200 or not data.get("data"):
        return False, f"硅基流动返回了错误（{status}），过一会儿再试"
    return True, "可以用"


def check_doubao(app_id: str, token: str, voice: str = DEFAULT_VOICE, text: str = "你好呀",
                 opener=urllib.request.urlopen) -> tuple[bool, str, str]:
    """用豆包念一句。成功时第三项是 mp3 的 base64，试听用。会消耗一点试用额度。"""
    headers = {
        "X-Api-App-Id": app_id.strip(),
        "X-Api-Access-Key": token.strip(),
        "X-Api-Resource-Id": DOUBAO_RESOURCE,
        "X-Api-Request-Id": str(uuid.uuid4()),
    }
    prompt = f"{voice}，在QQ上给好朋友发语音，语气轻快自然，只说引号里的这句话，一字不差：“{text}”"
    body = {"model": DOUBAO_RESOURCE, "text_prompt": prompt,
            "audio_config": {"format": "mp3", "sample_rate": 24000, "enable_subtitle": True}}
    try:
        status, data = _call(opener, DOUBAO_TTS, headers=headers, body=body, timeout=60)
    except (urllib.error.URLError, OSError):
        return False, "连不上豆包语音，检查一下网络", ""
    blob = json.dumps(data, ensure_ascii=False)
    if "45000030" in blob or "not granted" in blob:
        return False, "还没领试用：到豆包语音旧版控制台「API 服务中心」选豆包音频生成模型 1.0，点「试用」", ""
    if status in (401, 403):
        return False, "APP ID 或 Access Token 不对（要旧版控制台的，不是火山方舟的 API Key）", ""
    if status != 200 or not data.get("audio"):
        return False, f"豆包语音返回了错误（{status}），过一会儿再试", ""
    return True, "可以用", data["audio"]


def _brief(data: dict) -> str:
    """把服务商的错误响应截成一句人话，不回显请求体里的 key。"""
    if not isinstance(data, dict):
        return ""
    err = data.get("error")
    if isinstance(err, dict):
        err = err.get("message") or err.get("code") or ""
    text = str(err or data.get("message") or data.get("raw") or "").strip()
    return text[:120]


def _proxy_opener(proxy: str, opener):
    """proxy 非空且调用方没注入 opener 时，构造走 HTTP 代理的 opener。"""
    if not proxy or opener is not urllib.request.urlopen:
        return opener
    return urllib.request.build_opener(
        urllib.request.ProxyHandler({"http": proxy, "https": proxy})).open


def _reply_text(data: dict, protocol: str) -> str:
    """把 OpenAI / Anthropic 的响应体里的文本取出来，用来确认模型真的收到了 user。"""
    if not isinstance(data, dict):
        return ""
    if protocol == "anthropic":
        blocks = data.get("content") or []
        if isinstance(blocks, list):
            return "".join(str(b.get("text") or "") for b in blocks if isinstance(b, dict))
        return str(blocks)
    choices = data.get("choices") or []
    if isinstance(choices, list) and choices and isinstance(choices[0], dict):
        msg = choices[0].get("message") or {}
        if isinstance(msg, dict):
            c = msg.get("content")
            if isinstance(c, str):
                return c
            if isinstance(c, list):
                return "".join(str(x.get("text") or "") for x in c if isinstance(x, dict))
    return ""


def check_ai(base_url: str = "", model: str = "", key: str = "", protocol: str = "openai",
             provider: str = "openai", proxy: str = "", vision: bool = False,
             opener=urllib.request.urlopen) -> tuple[bool, str]:
    """给任意 AI 服务发一句极短的测试消息，确认地址 / 模型 / 凭证能用。

    openai：POST {base}/chat/completions（OpenAI 兼容协议）
    anthropic：POST {base}/v1/messages（Anthropic 原生协议）
    本地服务（Ollama / LM Studio / vLLM）可以不带 key。
    proxy：向导里填的运行时代理，海外服务在国内靠它连通。
    vision：勾了「需要看图」时改用多模态 content 数组（只放文字块），
            用来验证视觉模型确实读得到 AstrBot 实际会发的那种结构。

    默认情况下用【纯字符串】的 user content，并检查响应文本非空。
    安装程序把 provider.modalities 写死为空列表、关掉 identifier
    注入，保证纯文本模型实际聊天时也是纯字符串，所以这个检查通过
    就代表聊天链路能收到正文，不再只是「连通性」。
    """
    base = (base_url or "").strip().rstrip("/")
    mdl = (model or "").strip()
    k = (key or "").strip()
    if not (base.startswith("http://") or base.startswith("https://")):
        return False, "接口地址要写成完整的 http:// 或 https:// 开头"
    if not mdl:
        return False, "先填模型名"
    content = [{"type": "text", "text": "ping"}] if vision else "ping"
    if protocol == "anthropic":
        url = base + "/v1/messages"
        headers = {"x-api-key": k, "anthropic-version": "2023-06-01"}
        body = {"model": mdl, "max_tokens": 8, "messages": [{"role": "user", "content": content}]}
    else:
        url = base + "/chat/completions"
        headers = {"Authorization": f"Bearer {k}"} if k else {}
        body = {"model": mdl, "messages": [{"role": "user", "content": content}],
                "max_tokens": 8, "stream": False}
    try:
        status, data = _call(_proxy_opener(proxy, opener), url,
                             headers=headers, body=body, timeout=40)
    except (urllib.error.URLError, OSError):
        return False, "连不上这个 AI 接口，检查地址、本机服务是否已启动，或运行时代理端口填对没有"
    if status in (401, 403):
        return False, "Key 不对或没有权限，去服务商后台重新复制"
    if status == 404:
        return False, "地址或模型名不对（404）：Base URL 一般要以 /v1 结尾，模型名要和服务商给的一致"
    if status == 429:
        return False, "额度不足或被限流（429），等一会儿或去服务商充值"
    if status >= 400:
        return False, f"AI 服务返回了错误（{status}）{('：' + _brief(data)) if _brief(data) else ''}"
    if not _reply_text(data, protocol).strip():
        return False, "接口连上了但没返回内容：可能模型读不到 user 正文，或免费额度已用完。换个模型名试试"
    return True, f"可以用，模型 {mdl} 已应答"
