"""本地小模型：安装期自动部署 + 用户每次点「让她上线」时幂等拉起（不写开机自启动）。

独立模块，不 import installer / services（它们依赖 Windows 专用 API），
所有外部调用都可注入，方便在 Linux 沙盒里用假 runner 做回归。

设计取舍：部署失败**不阻塞安装或上线**——AstrBot 本身能起来，用户可以按日志里的
`ollama pull xxx` 手动补，点「重试」/「让她上线」也会重跑。这样不会因 Ollama 官方
库一时的网络问题把整个一键包卡死。

`ensure_runtime_ready()` 专供状态页「让她上线」这一次显式启动：
服务已在跑就复用、权重还在就别再下载，云端与其它本机服务完全跳过。
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path

import checks
import configs

OLLAMA_HOST = "http://127.0.0.1:11434"
OLLAMA_V1 = OLLAMA_HOST + "/v1"
# 12GB 显存跑 7B/8B 的舒适档：32K 上下文 + q8 KV，别把显存吃满
SERVE_ENV = {
    "OLLAMA_CONTEXT_LENGTH": "32768",
    "OLLAMA_FLASH_ATTENTION": "1",
    "OLLAMA_KV_CACHE_TYPE": "q8_0",
}
PULL_TIMEOUT_S = 1800          # 首次拉 5~6GB，慢网給 30 分钟
SERVE_POLL_S = 90              # 服务启动最多等 90 秒
WINGET_TIMEOUT_S = 420


def is_ollama_endpoint(base_url: str) -> bool:
    """预设指向本机 Ollama 的 OpenAI 兼容端点（11434）。"""
    s = str(base_url or "").strip().rstrip("/").lower()
    return any(s.startswith(x) for x in (
        "http://127.0.0.1:11434", "http://localhost:11434", "http://[::1]:11434"))


def plan(preset: dict, ai: dict) -> dict | None:
    """返回部署计划；云端预设返回 None（这一轮什么都不用做）。

    auto=True  -> 自动装/起 Ollama 并 pull
    auto=False -> 本机但由用户自己准备（LM Studio / vLLM / llama.cpp），只给提示
    """
    if preset.get("region") != "local":
        return None
    vision = bool(preset.get("vision", False))
    if is_ollama_endpoint(ai.get("base_url", "")):
        return {"auto": True, "model": ai["model"], "base_url": ai["base_url"],
                "pull": preset.get("pull") or f"ollama pull {ai['model']}",
                "vision": vision, "hint": ""}
    name = preset.get("label") or "本机推理服务"
    return {"auto": False, "model": ai.get("model", ""), "base_url": ai.get("base_url", ""),
            "pull": "", "vision": vision,
            "hint": f"「{name}」需要你自己先启动服务并放好模型权重；安装程序不替你下载 GGUF。"
                    f"装好后在「改 AI 设置」里确认地址和模型名一致即可。"}


def find_ollama(*, which=shutil.which, environ=None) -> str | None:
    env = dict(environ if environ is not None else os.environ)
    found = which("ollama")
    if found:
        return str(found)
    candidates = [
        env.get("LOCALAPPDATA", ""),
        env.get("ProgramFiles", ""),
        env.get("ProgramFiles(x86)", ""),
    ]
    for base in candidates:
        if not base:
            continue
        for rel in ("Programs/Ollama/ollama.exe", "Ollama/ollama.exe"):
            p = Path(base) / rel
            if p.is_file():
                return str(p)
    home = Path(env.get("USERPROFILE") or env.get("HOME") or ".")
    p = home / "AppData" / "Local" / "Programs" / "Ollama" / "ollama.exe"
    return str(p) if p.is_file() else None


def _try_winget(*, run=subprocess.run, log=print) -> str | None:
    """找不到 Ollama 时尝试静默安装；失败返回 None，由调用方给手动链接。"""
    if os.name != "nt":
        return None
    cmd = ["winget", "install", "--id", "Ollama.Ollama", "-e",
           "--accept-source-agreements", "--accept-package-agreements", "--silent"]
    try:
        log("没找到 Ollama，正在用 winget 自动安装…（几分钟）")
        r = run(cmd, capture_output=True, text=True, timeout=WINGET_TIMEOUT_S)
        if getattr(r, "returncode", 1) == 0:
            return shutil.which("ollama") or \
                str(Path(os.environ.get("LOCALAPPDATA", "")) / "Programs" / "Ollama" / "ollama.exe")
        log(f"winget 安装没成功（返回码 {getattr(r, 'returncode', '?')}），改用手动安装链接。")
    except (OSError, subprocess.SubprocessError) as e:
        log(f"winget 安装没能启动：{type(e).__name__}")
    return None


def service_alive(base_url: str, *, opener=None, timeout=3) -> bool:
    op = opener or urllib.request.urlopen
    url = base_url.rstrip("/") + "/models"
    try:
        with op(url, timeout=timeout) as r:
            return getattr(r, "status", 200) < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False


def _popen_flags() -> int:
    if os.name != "nt":
        return 0
    return getattr(subprocess, "DETACHED_PROCESS", 0) | \
        getattr(subprocess, "CREATE_NO_WINDOW", 0) | \
        getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)


def ensure_service(ollama: str, base_url: str, *, popen=subprocess.Popen,
                   opener=None, sleep=time.sleep, environ=None, log=print,
                   on_spawn=None) -> tuple[bool, str]:
    """服务已在跑就复用；没跑就 detached 起一个带 32K 上下文环境变量的 serve。

    on_spawn(pid, exe)：本项目自己起了服务时回调，调用方据此把 PID 记进 state，
    暂停聊天时就能只结束自己起的那个，不碰用户托盘里的 Ollama。
    """
    if service_alive(base_url, opener=opener):
        return True, "Ollama 服务已经在运行，直接复用"
    env = dict(environ if environ is not None else os.environ)
    # 用户/系统环境变量优先：想降上下文、关 flash attention、开 OLLAMA_DEBUG 都不用改代码。
    # 之前 env.update(SERVE_ENV) 会把外部设的 OLLAMA_CONTEXT_LENGTH=16384 硬覆盖回 32768，
    # 12GB 显存上 32K 放不下时 Ollama 会把层甩到 CPU，表现为「CPU 满载、GPU 不动」。
    for key, value in SERVE_ENV.items():
        env.setdefault(key, value)
    try:
        proc = popen([ollama, "serve"], env=env, creationflags=_popen_flags(),
                     stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"启动 Ollama 服务失败：{type(e).__name__}"
    if on_spawn is not None:
        try:
            on_spawn(getattr(proc, "pid", None), str(ollama))
        except Exception:
            pass  # 记 PID 失败不影响服务本身
    deadline = time.monotonic() + SERVE_POLL_S
    while time.monotonic() < deadline:
        if service_alive(base_url, opener=opener):
            return True, "Ollama 服务已启动（32K 上下文）"
        sleep(2)
    return False, "Ollama 服务启动了但一直没就绪，检查 11434 端口是否被占用"


def pull_model(ollama: str, model: str, *, run=subprocess.run, log=print) -> tuple[bool, str]:
    cmd = [ollama, "pull", model]
    log("拉取模型：" + " ".join(cmd) + "（首次几 GB，慢的话等一会儿）")
    try:
        r = run(cmd, capture_output=True, text=True, timeout=PULL_TIMEOUT_S)
    except subprocess.TimeoutExpired:
        return False, f"拉取超时（{PULL_TIMEOUT_S // 60} 分钟），网络恢复后手动跑 ollama pull {model}"
    except (OSError, subprocess.SubprocessError) as e:
        return False, f"拉取没能启动：{type(e).__name__}"
    tail = (getattr(r, "stdout", "") or "")[-400:].strip()
    if getattr(r, "returncode", 1) != 0:
        return False, f"ollama pull 返回 {r.returncode}：{(getattr(r, 'stderr', '') or tail)[-300:]}"
    return True, tail or "模型已就绪"


def verify_model(base_url: str, model: str, *, vision: bool = False,
                 opener=None) -> tuple[bool, str]:
    """ping 一次，确认模型真的回出了内容（不是只连上端口）。

    vision=True 时改用只含文字块的 content 数组，和 AstrBot 勾选看图后
    实际发出的结构一致；纯文本模型保持纯字符串，避免误判。
    """
    kw = {"opener": opener} if opener is not None else {}
    return checks.check_ai(base_url=base_url, model=model, key="",
                           protocol="openai", provider="ollama", proxy="",
                           vision=vision, **kw)


def deploy(ai: dict, preset: dict, *, log=print, which=shutil.which,
           run=subprocess.run, popen=subprocess.Popen, opener=None,
           sleep=time.sleep, environ=None, on_spawn=None) -> dict:
    """执行自动部署。永远返回结构化结果，不抛异常给安装流水线。"""
    p = plan(preset, ai)
    result = {"ok": False, "auto": bool(p and p["auto"]), "model": ai.get("model", ""),
              "vision": bool(p and p.get("vision", False)),
              "steps": [], "error": "", "hint": "", "pull_cmd": (p or {}).get("pull", "")}
    if p is None:
        result["ok"] = True
        result["steps"].append("云端 AI，无需本地部署")
        return result
    if not p["auto"]:
        result["ok"] = True
        result["hint"] = p["hint"]
        result["steps"].append("本机服务由用户自行准备，跳过自动部署")
        return result

    ollama = find_ollama(which=which, environ=environ)
    if not ollama:
        ollama = _try_winget(run=run, log=log)
    if not ollama:
        result["error"] = "这台电脑上没找到 Ollama，自动安装也没成功"
        result["hint"] = ("去 https://ollama.com/download 装好 Ollama，然后在命令行跑 "
                          f"`{p['pull']}`，再点安装页的「重试」。")
        return result
    result["steps"].append("找到 Ollama")
    log(f"Ollama：{ollama}")

    ok, msg = ensure_service(ollama, p["base_url"], popen=popen, opener=opener,
                             sleep=sleep, environ=environ, log=log, on_spawn=on_spawn)
    result["steps"].append(msg)
    log(msg)
    if not ok:
        result["error"] = msg
        result["hint"] = f"服务没起来；启动后手动跑 `{p['pull']}`，再点「重试」。"
        return result

    # 暂停后重新上线 / 改设置重跑时权重已经在了，别再联网拉一遍几 GB。
    kw = {"opener": opener} if opener is not None else {}
    if model_present(p["base_url"], p["model"], **kw):
        result["steps"].append("模型权重已在本地，跳过下载")
        log("本地模型：权重已在本地，跳过下载")
    else:
        ok, msg = pull_model(ollama, p["model"], run=run, log=log)
        result["steps"].append("模型拉取完成" if ok else "模型拉取失败")
        log(msg)
        if not ok:
            result["error"] = msg
            result["hint"] = f"手动跑 `{p['pull']}` 后点「重试」即可，不用重装。"
            return result

    ok, msg = verify_model(p["base_url"], p["model"],
                           vision=bool(p.get("vision", False)), opener=opener)
    result["steps"].append("模型应答验证通过" if ok else "模型应答验证未通过")
    log("本地模型验证：" + msg)
    if not ok:
        result["error"] = msg
        result["hint"] = f"模型已拉好但没应答；用 `ollama run {p['model']}` 手动聊一句确认，再点「重试」。"
        return result
    result["ok"] = True
    return result


# ---------------------------------------------------------------------------
# 用户点「让她上线」时：把本地 Ollama 模型拉起来，且不重复起服务、不重复下载
# ---------------------------------------------------------------------------

def runtime_target(state) -> dict | None:
    """从 state 判断当前 AI 是否指向本机 Ollama；不是就返回 None。

    以实际保存的 base_url 为准（用户可能选了「自定义」却填 11434），
    预设只用来补 vision 标记和兜底地址。
    """
    raw = state if isinstance(state, dict) else getattr(state, "data", {})
    data = dict(raw or {})
    pid = data.get("ai_preset") or "deepseek"
    p = configs.preset(pid)
    base = str(data.get("ai_base_url") or p.get("base_url") or "").strip().rstrip("/")
    model = str(data.get("ai_model") or p.get("model") or "").strip()
    if not model or not is_ollama_endpoint(base):
        return None
    vision = bool(data["vision"]) if "vision" in data else bool(p.get("vision", False))
    return {"preset_id": pid, "base_url": base, "model": model, "vision": vision}


def ollama_context_length(base_url: str, *, opener=None, timeout=3) -> int | None:
    """读 Ollama 原生 /api/ps 看已加载模型的真实上下文长度。

    /v1/chat/completions 不认请求里的 num_ctx，只能靠服务端 OLLAMA_CONTEXT_LENGTH
    或 Modelfile；用户自己托盘开的 Ollama 常是默认 4096（实测可用不到 2050），
    一条带工具 + 表情包 prompt 的消息就 400 "prompt is longer than the context
    length currently available to the model"。查不到就返回 None，不猜。
    """
    op = opener or urllib.request.urlopen
    origin = str(base_url).rstrip("/")
    if origin.endswith("/v1"):
        origin = origin[:-3]
    url = origin.rstrip("/") + "/api/ps"
    try:
        with op(url, timeout=timeout) as r:
            payload = json.loads(r.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError, TypeError):
        return None
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return None
    vals = [int(m["context_length"]) for m in models
            if isinstance(m, dict) and isinstance(m.get("context_length"), int)
            and m["context_length"] > 0]
    return min(vals) if vals else None


def ollama_gpu_offload(base_url: str, model: str = "", *, opener=None, timeout=3) -> dict:
    """读 Ollama 原生 /api/ps，判断权重到底放在显卡还是内存里。

    /api/ps 每个已加载模型带 size（总量）和 size_vram（在显存里的字节数）：
      size_vram / size >= 0.9  -> 全 GPU（ollama ps 显示 100% GPU）
      size_vram == 0           -> 全 CPU（100% CPU，显卡根本没被用）
      两者之间                 -> 部分 offload（显存不够，CPU 也会满载）

    这比任务管理器里看 GPU 利用率靠谱：生成间隙 GPU 会掉到 0，但权重仍在显存里。
    没模型加载 / 服务不可达 / 字段缺失时返回 unknown，不瞎猜。
    """
    op = opener or urllib.request.urlopen
    origin = str(base_url).rstrip("/")
    if origin.endswith("/v1"):
        origin = origin[:-3]
    url = origin.rstrip("/") + "/api/ps"
    result = {"status": "unknown", "ratio": None, "size": 0, "size_vram": 0}
    try:
        with op(url, timeout=timeout) as r:
            payload = json.loads(r.read() or b"{}")
    except (urllib.error.URLError, OSError, ValueError, TypeError):
        return result
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list) or not models:
        return result
    candidates = [m for m in models if isinstance(m, dict)
                  and isinstance(m.get("size"), int) and m["size"] > 0]
    if not candidates:
        return result
    if model:
        matched = [m for m in candidates if _same_model(str(m.get("name") or ""), model)]
        if matched:
            candidates = matched
    m = max(candidates, key=lambda x: x["size"])
    size = int(m["size"])
    vram = int(m.get("size_vram") or 0)
    vram = max(0, min(vram, size))
    ratio = vram / size
    if ratio >= 0.9:
        status = "gpu"
    elif ratio <= 0.05:
        status = "cpu"
    else:
        status = "partial"
    return {"status": status, "ratio": round(ratio, 3), "size": size, "size_vram": vram}


def _same_model(a: str, b: str) -> bool:
    a, b = str(a).strip(), str(b).strip()
    for suffix in (":latest",):
        if a.endswith(suffix):
            a = a[:-len(suffix)]
        if b.endswith(suffix):
            b = b[:-len(suffix)]
    return bool(a) and a == b


def model_present(base_url: str, model: str, *, opener=None, timeout=5) -> bool:
    """问 Ollama 原生 /api/tags：权重还在就别再 pull，避免每次上线都联网。"""
    op = opener or urllib.request.urlopen
    origin = base_url.rstrip("/")
    if origin.endswith("/v1"):
        origin = origin[:-3]
    url = origin.rstrip("/") + "/api/tags"
    try:
        with op(url, timeout=timeout) as r:
            raw = r.read()
        payload = json.loads(raw or b"{}")
    except (urllib.error.URLError, OSError, ValueError, TypeError):
        return False
    models = payload.get("models") if isinstance(payload, dict) else None
    if not isinstance(models, list):
        return False
    return any(_same_model(m.get("name") or "", model)
               for m in models if isinstance(m, dict))


def ensure_runtime_ready(state, *, log=print, opener=None, which=shutil.which,
                         run=subprocess.run, popen=subprocess.Popen,
                         sleep=time.sleep, environ=None, on_spawn=None) -> dict:
    """「让她上线」前调用：保证本地模型服务在跑、权重在、能应答。

    三层幂等，专门解决「电脑关机再开机后，点上线时模型没跟着起来」：
      1) service_alive 命中 -> 直接复用，不 spawn 第二个 ollama serve
         （用户自己开的 Ollama 托盘、或上一次没被关掉的服务都算）
      2) model_present 命中 -> 跳过 ollama pull，上线时不联网、不重复下几 GB
      3) 云端 / LM Studio / vLLM / llama.cpp -> skipped，什么都不做

    失败**不抛异常**：AstrBot / NapCat 照常上线，结果写进
    local_model_status 让状态页显示原因，不把机器人整个卡死。
    """
    target = runtime_target(state)
    if target is None:
        return {"ok": True, "skipped": True, "reused": False, "model": "",
                "vision": False, "steps": [], "error": "", "hint": "",
                "warning": "", "context_length": None,
                "gpu_status": "unknown", "gpu_ratio": None}
    base, model, vision = target["base_url"], target["model"], target["vision"]
    kw = {"opener": opener} if opener is not None else {}
    result = {"ok": False, "skipped": False, "reused": False, "model": model,
              "vision": vision, "steps": [], "error": "", "hint": "",
              "warning": "", "context_length": None,
              "gpu_status": "unknown", "gpu_ratio": None}
    ollama = None
    record = on_spawn or spawn_recorder(state)
    # 上线一次就把「已暂停」标记清掉，状态页不再显示释放提示。
    _clear_released(state)

    # ① 服务：已经在跑就复用，绝不重复启动
    reused = service_alive(base, **kw)
    result["reused"] = reused
    if reused:
        # 复用了用户自己开的服务：旧 PID 记录必须清掉，暂停时不能去 kill 它。
        data = state if isinstance(state, dict) else getattr(state, "data", None)
        if data is not None:
            data.pop("local_model_pid", None)
            data.pop("local_model_exe", None)
            save = getattr(state, "save", None)
            if callable(save):
                save()
        result["steps"].append("Ollama 服务已在运行，直接复用")
        log("本地模型：Ollama 服务已在运行，直接复用，不重复启动")
    else:
        ollama = find_ollama(which=which, environ=environ)
        if not ollama:
            result["error"] = "这台电脑上没找到 Ollama"
            result["hint"] = ("去 https://ollama.com/download 装好 Ollama，"
                              f"再点「让她上线」；或手动跑 `ollama pull {model}`。")
            return result
        ok, msg = ensure_service(ollama, base, popen=popen, sleep=sleep,
                                 environ=environ, log=log, on_spawn=record, **kw)
        result["steps"].append(msg)
        log("本地模型：" + msg)
        if not ok:
            result["error"] = msg
            result["hint"] = f"服务没起来；启动后手动跑 `ollama pull {model}`，再点「让她上线」。"
            return result

    # ② 权重：还在就跳过 pull；不在或查不到才补一次
    if model_present(base, model, **kw):
        result["steps"].append("模型权重已在本地，跳过下载")
    else:
        exe = ollama or find_ollama(which=which, environ=environ) or "ollama"
        ok, msg = pull_model(exe, model, run=run, log=log)
        result["steps"].append("模型已补拉" if ok else "模型补拉未完成")
        log("本地模型：" + msg)
        # pull 失败不立刻判死，最后用真实应答定性

    # ③ 真实应答是唯一判定标准
    ok, msg = verify_model(base, model, vision=vision, **kw)
    result["steps"].append("模型应答验证通过" if ok else "模型应答验证未通过")
    if not ok:
        result["error"] = msg
        result["hint"] = (f"服务在跑但模型没应答；手工跑 `ollama run {model}` 确认，"
                          "或在「改 AI 设置」里重新选一次本地模型。")
        return result
    # ④ 上下文窗口：复用用户自己托盘开的 Ollama 时最容易踩（默认 4096）。
    warnings = []
    ctx_len = ollama_context_length(base, **kw)
    result["context_length"] = ctx_len
    if ctx_len is not None and ctx_len < 8192:
        warnings.append(
            f"Ollama 服务当前上下文只有 {ctx_len} token，本地模型容易被"
            "「prompt 超过上下文」拦下。请退出托盘里的 Ollama，再点一次「让她上线」"
            "让本项目用 32K 上下文重新启动服务；或给系统环境变量设 "
            "OLLAMA_CONTEXT_LENGTH=32768 后重启 Ollama。用 `ollama ps` 看 CONTEXT 列确认。")
    # ⑤ 权重落在哪：CPU 满载、GPU 不动的真因。verify_model 刚发过请求，模型此刻还加载着。
    gpu = ollama_gpu_offload(base, model, **kw)
    result["gpu_status"] = gpu["status"]
    result["gpu_ratio"] = gpu["ratio"]
    if gpu["status"] == "cpu":
        warnings.append(
            "模型现在完全跑在 CPU 上（ollama ps 的 PROCESSOR 会是 100% CPU），显卡没被用上。"
            "按顺序查：① nvidia-smi 能看到 5070 Ti 吗、驱动是否 ≥ 550（Windows 551.61+）；"
            "② 把 Ollama 更新到最新版，退出托盘再重启服务（GPU 只在启动时探测一次）；"
            "③ Windows 设置 → 系统 → 屏幕 → 显示卡，把 ollama.exe 和 "
            "lib\\ollama\\ollama_llama_server.exe 都设为「高性能」，或用 NVIDIA 控制面板指定；"
            "④ 环境变量里别留 CUDA_VISIBLE_DEVICES / GGML_VK_VISIBLE_DEVICES=-1 / OLLAMA_VULKAN=0；"
            "⑤ 看 %LOCALAPPDATA%\\Ollama\\server.log 的 LLM libraries 有没有 cuda_v12。"
            "详细步骤见《本地小模型部署指南》。")
    elif gpu["status"] == "partial":
        pct = int(round((gpu["ratio"] or 0) * 100))
        warnings.append(
            f"只有约 {pct}% 的权重放进显存，其余在内存里算，CPU 会跟着满载。"
            "12GB 显存上 32K 上下文 + 视觉塔很容易超：把系统环境变量 "
            "OLLAMA_CONTEXT_LENGTH 设成 16384 后重启服务（本项目起服务时会尊重它），"
            "关掉占显存的程序，或换更小的量化；用 `ollama ps` 的 CONTEXT 列确认。")
    if warnings:
        result["warning"] = "\n".join(warnings)
        result["steps"].extend(warnings)
        for w in warnings:
            log("本地模型：" + w)
    result["ok"] = True
    return result


# ---------------------------------------------------------------------------
# 暂停聊天：卸载模型、只停本项目自己起的 Ollama 服务
# ---------------------------------------------------------------------------

def spawn_recorder(state):
    """返回一个 on_spawn(pid, exe) 回调，把本项目起的 serve 进程记进 state。

    只记 PID 和可执行文件完整路径；暂停时 services.stop_local_model_process()
    会先核验路径，PID 被复用也不会误杀别的程序。
    """
    def record(pid, exe=""):
        if not pid:
            return
        data = state if isinstance(state, dict) else getattr(state, "data", None)
        if data is None:
            return
        data["local_model_pid"] = int(pid)
        data["local_model_exe"] = str(exe or "")
        save = getattr(state, "save", None)
        if callable(save):
            save()
    return record


def _clear_released(state) -> None:
    data = state if isinstance(state, dict) else getattr(state, "data", None)
    if data is None or "local_model_released" not in data:
        return
    data.pop("local_model_released", None)
    save = getattr(state, "save", None)
    if callable(save):
        save()


def unload_model(base_url: str, model: str, *, opener=None, timeout=4) -> bool:
    """让 Ollama 立即把模型从显存/内存卸载（keep_alive=0）。

    用原生 /api/generate 而不是 CLI，版本兼容性更好；服务本身保留，
    用户自己开的 Ollama 托盘不会被关掉。失败不抛异常（服务可能已停）。
    """
    origin = str(base_url).rstrip("/")
    if origin.endswith("/v1"):
        origin = origin[:-3]
    url = origin.rstrip("/") + "/api/generate"
    body = json.dumps({"model": model, "keep_alive": 0}).encode("utf-8")
    req = urllib.request.Request(url, data=body, method="POST")
    req.add_header("Content-Type", "application/json")
    op = opener or urllib.request.urlopen
    try:
        with op(req, timeout=timeout) as r:
            return getattr(r, "status", 200) < 400
    except (urllib.error.URLError, OSError, ValueError):
        return False


def release_runtime(state, *, log=print, opener=None, kill=None,
                    unload=unload_model) -> dict:
    """「暂停聊天」时调用：释放本地模型占用的显存与算力。

    1) keep_alive=0 卸载模型 —— 对用户自己开的 Ollama 服务也安全
    2) 只结束 state 里记录的、本项目自己起的 ollama serve（由 kill 回调做路径核验）
    3) 云端 AI / LM Studio / vLLM / llama.cpp -> skipped，什么都不做

    永不抛异常、永不阻塞暂停：打游戏前点一下就该立刻腾出显卡。
    重新上线由 ensure_runtime_ready() 负责把服务和模型拉回来。
    """
    target = runtime_target(state)
    if target is None:
        return {"ok": True, "skipped": True, "unloaded": False, "terminated": False,
                "model": "", "steps": [], "hint": ""}
    data = state if isinstance(state, dict) else getattr(state, "data", None)
    if data is None:
        return {"ok": True, "skipped": False, "unloaded": False, "terminated": False,
                "model": target["model"], "steps": [], "hint": ""}
    kw = {"opener": opener} if opener is not None else {}
    unloaded = bool(unload(target["base_url"], target["model"], **kw))
    pid = data.get("local_model_pid")
    exe = str(data.get("local_model_exe") or "")
    terminated = False
    if pid and kill is not None:
        try:
            terminated = bool(kill(int(pid), exe))
        except Exception:
            terminated = False
    data.pop("local_model_pid", None)
    data.pop("local_model_exe", None)
    data["local_model_released"] = True
    save = getattr(state, "save", None)
    if callable(save):
        save()
    steps = ["已卸载模型，释放显存" if unloaded else "服务已停止或不可达，跳过卸载请求"]
    if pid:
        steps.append("已停掉本项目启动的 Ollama 服务" if terminated else "本项目启动的服务未在运行，无需结束")
    else:
        steps.append("复用了你自己开的 Ollama 服务，只卸载模型、不动服务进程")
    if terminated:
        hint = "本地模型与本项目启动的 Ollama 服务都已停止，显存已释放。点「让她上线」会自动重新启用。"
    else:
        hint = "模型已从显存卸载。Ollama 服务是你自己开的，保留不动；点「让她上线」会自动重新启用模型。"
    for s in steps:
        log("本地模型暂停：" + s)
    return {"ok": True, "skipped": False, "unloaded": unloaded, "terminated": terminated,
            "model": target["model"], "steps": steps, "hint": hint}
