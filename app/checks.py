"""安装路径、端口和各类 key 的检查。所有返回给用户的文字都是中文人话。

check_ai 用于任意 AI 服务；check_deepseek 保留为 DeepSeek 余额接口专用（旧调用与单测兼容）。
"""
import json
import os
import re
import shutil
import socket
import ssl
import urllib.error
import urllib.parse
import urllib.request
import uuid
from pathlib import Path

QQ_ACCESS_TOKEN = "https://bots.qq.com/app/getAppAccessToken"
DEEPSEEK_BALANCE = "https://api.deepseek.com/user/balance"
SILICONFLOW_EMBED = "https://api.siliconflow.cn/v1/embeddings"
DOUBAO_TTS = "https://openspeech.bytedance.com/api/v3/tts/create"
DOUBAO_RESOURCE = "seed-audio-1.0"
DEFAULT_VOICE = "一个憨萌软糯的小女生，声音甜甜的、有点奶，十几岁的感觉，嘴馋爱撒娇，带一点小傲娇"

# 探测请求里的 max_tokens 只是「允许生成多长」的上限，不是实际消耗——模型
# 自己 stop 了就停，把它从 8 调到 2048 不会多花 token。
# 但 8 会要了思考型 / 推理型模型的命：响应里带 reasoning，模型先把 8 个
# token 全写进思考，finish_reason=length 截断，message.content 还是空的。
# 于是「接口连上了却没返回内容」，而用户 curl 不带 max_tokens 时一切正常。
PROBE_MAX_TOKENS = 2048

# 各厂商给「思考」字段起的名字不一样，运营商网关 / vLLM / Ollama 都见过。
_REASONING_KEYS = ("reasoning", "reasoning_content", "thinking", "thoughts")


def normalize_base_url(raw: str) -> str:
    """把用户粘贴的地址整理成「到 /v1 为止」的 Base URL。

    很多人直接把 curl 里的完整地址粘进输入框（…/v1/chat/completions），
    而 check_ai 与 AstrBot 都会自己再拼一次 /chat/completions；不归一就会
    变成 …/chat/completions/chat/completions，直接 404。
    """
    s = str(raw or "").strip().rstrip("/")
    for suffix in ("/chat/completions", "/v1/messages", "/completions"):
        if s.endswith(suffix):
            s = s[: -len(suffix)]
            break
    return s.rstrip("/")


def _thinking_info(data: dict, protocol: str) -> tuple[bool, str]:
    """返回 (响应里是否出现思考字段, finish_reason / stop_reason)。

    用来把「HTTP 200 但正文为空」分诊清楚：是预算不够被截断、还是这个端点
    干脆把思考放进非标准字段而 content 恒空（AstrBot 只读 content）。
    """
    if not isinstance(data, dict):
        return False, ""
    if protocol == "anthropic":
        blocks = data.get("content") or []
        has = isinstance(blocks, list) and any(
            isinstance(b, dict) and b.get("type") == "thinking" for b in blocks)
        return bool(has), str(data.get("stop_reason") or "")
    choices = data.get("choices") or []
    first = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], dict) else {}
    msg = first.get("message") or {}
    has = isinstance(msg, dict) and any(
        str(msg.get(k) or "").strip() for k in _REASONING_KEYS)
    return bool(has), str(first.get("finish_reason") or "")


def default_install_path() -> str:
    """新安装默认目录。旧版实例由 store.last_install 兼容识别，但绝不回填到路径框。"""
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


def _proxy_opener(proxy: str, opener, *, insecure_tls: bool = False):
    """构造真实网络用的 opener（测试注入 opener 时原样返回）。

    insecure_tls=True 只作用于这一个 opener：把 TLS 校验关掉，用于用户
    明确勾选的内网自签网关。不写全局 ssl 默认值，不影响 QQ / 其它请求。
    """
    if opener is not urllib.request.urlopen:
        return opener
    handlers = []
    if proxy:
        handlers.append(urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
    if insecure_tls:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        handlers.append(urllib.request.HTTPSHandler(context=ctx))
    if not handlers:
        return opener
    return urllib.request.build_opener(*handlers).open


def _safe_reason(exc: BaseException, limit: int = 160) -> str:
    """底层异常原因，去掉 URL 里的用户信息 / Key，只留可诊断的部分。"""
    text = str(getattr(exc, "reason", exc) or exc)
    text = re.sub(r"//[^/@\s]+@", "//***@", text)
    text = re.sub(r"(?i)(api[-_]?key|token|authorization|bearer)\s*[:=]\s*\S+",
                  r"\1=***", text)
    return " ".join(text.split())[:limit] or type(exc).__name__


def _network_error_message(exc: BaseException, url: str, proxy: str = "") -> str:
    """把「连不上」拆成能动手的原因，别再甩一句万能话。

    之前 URLError 一律回「检查地址、本机服务、代理端口」，用户和我们都
    看不到到底是证书 / DNS / 拒绝 / 超时 / 代理，只能瞎猜。现在把底层
    原因回显（脱敏），并针对最常见的几类给具体操作。
    """
    reason = _safe_reason(exc)
    upper = reason.upper()
    parsed = urllib.parse.urlsplit(url)
    host = parsed.hostname or ""
    local = host in ("127.0.0.1", "localhost", "::1") or host.startswith("127.")
    via_proxy = bool(proxy)

    if "CERTIFICATE_VERIFY_FAILED" in upper or "CERTIFICATE" in upper or "SSL:" in upper:
        return ("接口的 HTTPS 证书不被信任（curl 里加 -k 能通就是这种）。"
                "勾选下面「接口用了自签 HTTPS 证书」让本包信任它，"
                "或把服务商的 CA 装进系统「受信任的根证书颁发机构」。"
                f"底层原因：{reason}")
    if any(k in upper for k in ("NAMEORSERVICENOTKNOWN", "GETADDRINFO", "11001",
                                "NODENAME NOR SERVNAME", "NAMERESOLUTION", "DNS")):
        return (f"域名解析不了（{host}）。确认地址没打错；"
                + ("填了运行时代理的话，先把代理留空直连试一次；" if via_proxy else "")
                + f"底层原因：{reason}")
    if any(k in upper for k in ("CONNECTIONREFUSED", "10061", "拒绝", "REFUSED")):
        if local:
            return (f"本机 {host}:{parsed.port} 没有服务在监听——那个本地中转 / Ollama / "
                    f"桥接还没启动。先手动把它开起来再检查。底层原因：{reason}")
        return (f"对方拒绝连接（{host}:{parsed.port}）。检查端口号和 https/http 是否写反；"
                + ("填了代理时先留空直连试一次；" if via_proxy else "")
                + f"底层原因：{reason}")
    if any(k in upper for k in ("TIMED OUT", "TIMEOUT", "10060", "ETIMEDOUT")):
        return ("连接超时。检查防火墙 / 运营商网络是否放行这个端口（常见 8443 被拦）；"
                + (f"运行时代理当前填了 {proxy}，先留空直连试一次；" if via_proxy else "")
                + f"底层原因：{reason}")
    if any(k in upper for k in ("PROXY", "TUNNEL", "CANNOT CONNECT TO PROXY")):
        return (f"代理连不上（当前填的是 {proxy}）。把它留空直连试一次；"
                f"本机或内网网关通常不需要代理。底层原因：{reason}")
    prefix = ("本机服务没起来或端口不对" if local else "连不上这个 AI 接口")
    hint = ("运行时代理当前填了 " + proxy + "，先留空直连试一次；") if via_proxy else ""
    return f"{prefix}。{hint}底层原因：{reason}"


def fetch_server_cert_pem(base_url: str, proxy: str = "", timeout: float = 6.0) -> tuple[str, str]:
    """抓取 HTTPS 网关的证书 PEM（不校验），给 AstrBot 运行时单独信任。

    不关全局 TLS 校验，只把这一张证书写进 SSL_CERT_FILE：系统根证书库 +
    certifi 照常生效，额外多信任这一个自签网关。返回 (pem, 错误说明)。

    限制：抓证书一律直连（socket 层）；必须走 HTTP 代理才能访问的网关，
    这里会 soft 失败，需要改用 http:// 地址或手动把 CA 装进系统信任库。
    proxy 参数保留给调用方表达意图，不参与 socket 连接。
    """
    u = urllib.parse.urlsplit(normalize_base_url(base_url))
    if u.scheme != "https" or not u.hostname:
        return "", "只有 https:// 地址才需要导入证书"
    port = u.port or 443
    try:
        ctx = ssl.create_default_context()
        ctx.check_hostname = False
        ctx.verify_mode = ssl.CERT_NONE
        raw = socket.create_connection((u.hostname, port), timeout=timeout)
        with ctx.wrap_socket(raw, server_hostname=u.hostname) as s:
            der = s.getpeercert(binary_form=True)
        if not der:
            return "", "服务端没返回证书"
        import base64
        b64 = base64.b64encode(der).decode("ascii")
        lines = [b64[i:i + 64] for i in range(0, len(b64), 64)]
        return ("-----BEGIN CERTIFICATE-----\n" + "\n".join(lines) +
                "\n-----END CERTIFICATE-----\n", "")
    except (OSError, ssl.SSLError, ValueError) as e:
        return "", f"抓取网关证书失败（{_safe_reason(e, 100)}）；可改用 http:// 地址或手动安装 CA"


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
             opener=urllib.request.urlopen,
             meta: dict | None = None,
             insecure_tls: bool = False) -> tuple[bool, str]:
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

    max_tokens 给到 PROBE_MAX_TOKENS：它只是上限，不是实际消耗，但必须
    容得下「思考 + 正文」两段，否则推理型模型会被截在思考开头，正文还没
    生成就 finish_reason=length，误报「接口没返回内容」。
    meta 可选：探测完回填 thinking / finish_reason，上层据此给 AstrBot
    的 custom_extra_body 补生成预算，不靠猜模型名。
    """
    base = normalize_base_url(base_url)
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
        body = {"model": mdl, "max_tokens": PROBE_MAX_TOKENS,
                "messages": [{"role": "user", "content": content}]}
    else:
        url = base + "/chat/completions"
        headers = {"Authorization": f"Bearer {k}"} if k else {}
        body = {"model": mdl, "messages": [{"role": "user", "content": content}],
                "max_tokens": PROBE_MAX_TOKENS, "stream": False}
    try:
        status, data = _call(_proxy_opener(proxy, opener, insecure_tls=insecure_tls), url,
                             headers=headers, body=body, timeout=40)
    except (urllib.error.URLError, OSError) as e:
        # 别再吞掉底层原因：证书 / DNS / 拒绝 / 超时 / 代理各给各的处理建议，
        # 并把脱敏后的原因回显，用户能直接照着改，不用再猜一轮。
        return False, _network_error_message(e, url, proxy)
    if status in (401, 403):
        return False, "Key 不对或没有权限，去服务商后台重新复制"
    if status == 404:
        return False, "地址或模型名不对（404）：Base URL 一般要以 /v1 结尾，模型名要和服务商给的一致"
    if status == 429:
        return False, "额度不足或被限流（429），等一会儿或去服务商充值"
    if status >= 400:
        return False, f"AI 服务返回了错误（{status}）{('：' + _brief(data)) if _brief(data) else ''}"
    has_reasoning, finish_reason = _thinking_info(data, protocol)
    text = _reply_text(data, protocol).strip()
    if meta is not None:
        meta.update({"thinking": bool(has_reasoning),
                     "finish_reason": finish_reason,
                     "reply_empty": not text})
    if not text:
        # 别再拿「额度用完 / 换个模型名」糊弄人：200 + 空正文基本只有三种原因。
        if has_reasoning and finish_reason == "length":
            return False, ("这是思考型 / 推理型模型：思考还没写完就把生成预算用光了（finish_reason=length），"
                           "正文还没生成。把服务端的生成上限调大，或换一个非思考 / Instruct 版模型")
        if has_reasoning:
            return False, ("这个接口把思考放在 reasoning 之类的非标准字段里、正文 content 是空的，"
                           "AstrBot 只读 content 会收不到回复。请换一个非思考 / Instruct 版模型")
        return False, ("接口连上了、HTTP 200，但返回的正文是空的。核对模型名是否和服务商给的一致，"
                       "或到服务商控制台看这次请求有没有报错；不是 Key 的问题，也不是额度问题")
    return True, f"可以用，模型 {mdl} 已应答"
