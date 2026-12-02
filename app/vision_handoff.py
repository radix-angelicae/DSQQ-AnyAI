"""带图自动交给本地视觉模型（B 为主），失败退到云端识图模型（A 兜底）。

设计要点（2026-12 与用户确认）：
  * 纯文字请求完全不碰本地模型 —— 云端主模型照常回答，本机零占用、零显存。
  * 只有请求里真的带 image_url 块才按需拉起 Ollama + 加载本地 VL 权重，
    整轮由它直接答题（不是「转述」：转述会丢公式，还要多跑一次云端）。
  * 本地没装 / Ollama 没起 / 权重缺失时，不下载、不报错，直接落到云端识图备用。
  * 答完空闲 idle_unload_seconds 秒，发 keep_alive=0 把权重从显存卸载；
    暂停聊天时 stop_all 再把本项目自己起的 Ollama 服务一并停掉。
  * 不写开机自启动：网关只在用户点「让她上线」后才存在，按需唤醒也只发生在此之后。

只在 L3 智能额度路由网关里生效：L1 下 AstrBot 把 modalities=[] 判成「支持所有模态」，
带图会直发云端纯文本模型而报错，所以开启本功能时安装器会强制同时打开 L3。
"""
from __future__ import annotations

import json
import os
import threading
import time
from pathlib import Path

import configs
import local_model

DEFAULT_LOCAL_PRESET = "local_qwen3_vl_8b_instruct"
DEFAULT_CLOUD_PRESET = "zhipu_vl"
DEFAULT_IDLE_SECONDS = 60

LOCAL_ROUTE_ID = "vision_local"
CLOUD_ROUTE_ID = "vision_cloud_fallback"
SECRET_NAME = "vision_cloud_key"
PID_NAME = "vision_ollama.pid"
DIR_NAME = "ai_router"


def _truthy(v) -> bool:
    return v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")


def default_config() -> dict:
    return {"enable": False, "local_preset": DEFAULT_LOCAL_PRESET,
            "idle_unload_seconds": DEFAULT_IDLE_SECONDS,
            "cloud_fallback": True, "cloud_preset": DEFAULT_CLOUD_PRESET,
            "cloud_base_url": "", "cloud_model": "", "cloud_proxy": ""}


def _valid_preset(pid: str, *, want_local: bool) -> bool:
    try:
        p = configs.preset(str(pid or ""))
    except (ValueError, KeyError, TypeError):
        return False
    if str(p.get("id")) != str(pid):
        # preset() 对未知 id 会回落到默认 DeepSeek，不能误当成本地视觉模型
        return False
    if not p.get("vision"):
        return False
    return (p.get("region") == "local") if want_local else (p.get("region") != "local")


def normalize(raw) -> dict:
    """把前端/旧 state 的任何形态收敛成合法配置，非法值一律回默认。"""
    cfg = default_config()
    if isinstance(raw, dict):
        for k in cfg:
            if k in raw:
                cfg[k] = raw[k]
    cfg["enable"] = _truthy(cfg["enable"])
    cfg["cloud_fallback"] = _truthy(cfg["cloud_fallback"])
    if not _valid_preset(cfg["local_preset"], want_local=True):
        cfg["local_preset"] = DEFAULT_LOCAL_PRESET
    if not _valid_preset(cfg["cloud_preset"], want_local=False):
        cfg["cloud_preset"] = DEFAULT_CLOUD_PRESET
    try:
        idle = int(cfg["idle_unload_seconds"])
    except (TypeError, ValueError):
        idle = DEFAULT_IDLE_SECONDS
    cfg["idle_unload_seconds"] = max(10, min(3600, idle))
    for k in ("cloud_base_url", "cloud_model", "cloud_proxy"):
        cfg[k] = str(cfg[k] or "").strip()[:300]
    return cfg


def config_from_state(data: dict) -> dict:
    return normalize((data or {}).get("vision_handoff") or {})


def public_config(data: dict) -> dict:
    """/api/info 回显：只带「是否已保存 Key」，绝不下发明文。"""
    cfg = config_from_state(data)
    cfg["cloud_key_saved"] = bool((data.get("secrets") or {}).get(SECRET_NAME))
    return cfg


def choices() -> dict:
    """前端下拉用：本机 / 云端两组可选视觉预设。"""
    out = {"local": [], "cloud": []}
    for p in configs.AI_PRESETS:
        if not isinstance(p, dict) or not p.get("vision") or p.get("disabled"):
            continue
        item = {"id": p.get("id"), "label": p.get("label"), "model": p.get("model"),
                "vram": p.get("vram", ""), "free": p.get("free", ""),
                "tier": p.get("tier", "")}
        key = "local" if p.get("region") == "local" else "cloud"
        out[key].append(item)
    return out


def local_route(cfg: dict) -> dict:
    p = configs.preset(cfg["local_preset"])
    return {"id": LOCAL_ROUTE_ID, "label": f"本地看图·{p['model']}",
            "preset": cfg["local_preset"], "base_url": p["base_url"],
            "model": p["model"], "provider": p.get("provider", "ollama"),
            "type": p.get("type", "openai_chat_completion"),
            "protocol": "openai", "proxy": "",
            "vision": True, "tools": bool(p.get("tools", True)),
            "context": p.get("context", ""), "quota_scope": "none",
            "reset_rule": "", "account_tag": "local", "key": "ollama",
            "on_demand": True}


def cloud_route(cfg: dict, key: str = "") -> dict:
    p = configs.preset(cfg["cloud_preset"])
    return {"id": CLOUD_ROUTE_ID, "label": f"云端看图兜底·{p['model']}",
            "preset": cfg["cloud_preset"],
            "base_url": cfg.get("cloud_base_url") or p["base_url"],
            "model": cfg.get("cloud_model") or p["model"],
            "provider": p.get("provider", "openai"),
            "type": p.get("type", "openai_chat_completion"),
            "protocol": p.get("protocol", "openai"),
            "proxy": cfg.get("cloud_proxy") or "",
            "vision": True, "tools": bool(p.get("tools", True)),
            "context": p.get("context", ""),
            "quota_scope": p.get("quota_scope", "per_account"),
            "reset_rule": p.get("reset_rule", ""),
            "account_tag": p.get("id", cfg["cloud_preset"]),
            "key": key, "on_demand": True}


def pid_path(root: Path) -> Path:
    return Path(root) / DIR_NAME / PID_NAME


def write_pid(root: Path, pid, exe: str) -> None:
    """只记录「本项目自己起的」Ollama；用户托盘里的服务从不写这个文件。"""
    if not pid:
        return
    p = pid_path(root)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".tmp")
        tmp.write_text(json.dumps({"pid": int(pid), "exe": str(exe or "")}), encoding="utf-8")
        tmp.replace(p)
    except (OSError, ValueError, TypeError):
        pass


def read_pid(root: Path) -> dict:
    try:
        data = json.loads(pid_path(root).read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def clear_pid(root: Path) -> None:
    try:
        pid_path(root).unlink(missing_ok=True)
    except OSError:
        pass


def _is_local_route(route: dict) -> bool:
    return local_model.is_ollama_endpoint(str(route.get("base_url") or ""))


def ensure_local(cfg: dict, root: Path, *, log=print, opener=None,
                 which=None, popen=None, sleep=time.sleep) -> tuple[dict, bool, str]:
    """按需唤醒本地视觉模型；不下载权重、不加载权重，只确认「服务在 + 权重在」。

    返回 (route, ok, hint)。任何一步失败都返回 ok=False，让调用方走 A 兜底，
    绝不把带图请求硬塞给一个起不来的本地模型。
    """
    route = local_route(cfg)
    base, model = route["base_url"], route["model"]
    kw = {"opener": opener} if opener is not None else {}
    if not local_model.service_alive(base, **kw):
        import shutil
        finder = which or shutil.which
        ollama = local_model.find_ollama(which=finder)
        if not ollama:
            return route, False, "没找到 Ollama，本轮先用云端看图模型"
        skw = {"opener": opener, "sleep": sleep, "log": log,
               "on_spawn": lambda pid, exe: write_pid(root, pid, exe)}
        if popen is not None:
            skw["popen"] = popen
        ok, msg = local_model.ensure_service(ollama, base, **skw)
        if not ok:
            return route, False, f"Ollama 没起来（{msg}），本轮先用云端看图模型"
    if not local_model.model_present(base, model, **kw):
        return route, False, (f"本地还没有 {model} 权重；在「改 AI 设置」里保存一次会自动下载，"
                              "本轮先用云端看图模型")
    return route, True, f"本地视觉模型 {model} 已就绪，整轮由它直接作答"


def prepare(cfg: dict, base_candidates: list[dict], root: Path, *,
            cloud_key: str = "", log=print, opener=None,
            which=None, popen=None, sleep=time.sleep) -> tuple[list[dict], list[dict], str]:
    """返回 (head, tail, hint)：head 插在候选最前（B 为主），tail 追加在最后（A 兜底）。"""
    head: list[dict] = []
    tail: list[dict] = []
    notes: list[str] = []
    local, ok, msg = ensure_local(cfg, root, log=log, opener=opener,
                                  which=which, popen=popen, sleep=sleep)
    if ok:
        head.append(local)
    else:
        notes.append(msg)
    # A 兜底：用户自己配的云端识图备用优先；一条都没有且开关允许时，注入预设的免费云端视觉模型。
    has_cloud_vision = any(r.get("vision") and not _is_local_route(r)
                           for r in (base_candidates or []))
    if cfg.get("cloud_fallback") and not has_cloud_vision:
        tail.append(cloud_route(cfg, cloud_key))
        notes.append("云端看图兜底已就位" if cloud_key else
                     "云端看图兜底没填 Key，本地没起时会提示『没有可用模型』")
    elif cfg.get("cloud_fallback"):
        notes.append("本地没起时改走你已配置的云端识图备用")
    return head, tail, "；".join(notes)


def release(root: Path, cfg: dict, *, log=print, opener=None, kill=None) -> dict:
    """暂停/卸载：卸载权重 + 只停本项目自己起的 Ollama。用户托盘的服务不碰。"""
    result = {"unloaded": False, "terminated": False}
    route = local_route(cfg)
    kw = {"opener": opener} if opener is not None else {}
    result["unloaded"] = bool(local_model.unload_model(
        route["base_url"], route["model"], **kw))
    rec = read_pid(root)
    if rec and kill:
        try:
            result["terminated"] = bool(kill(int(rec.get("pid") or 0),
                                             str(rec.get("exe") or "")))
        except (OSError, ValueError, TypeError) as e:
            log(f"停掉按需 Ollama 时出错（不影响暂停）：{type(e).__name__}")
    clear_pid(root)
    return result


class IdleReleaser:
    """网关进程内的轻量定时器：带图请求结束后闲置够久，把权重从显存卸载。

    只做卸载，不杀服务（服务留给 stop_all 按 PID 归属精确收尾），
    也绝不在用户没点「让她上线」时存在 —— 它随网关一起创建、一起退出。
    """

    def __init__(self, root: Path, cfg: dict, *, interval: float = 5.0,
                 log=print, opener=None, unload=None, monotonic=time.monotonic):
        self.root = Path(root)
        self.cfg = cfg
        self.interval = max(0.01, float(interval))
        self.idle = float(cfg.get("idle_unload_seconds") or DEFAULT_IDLE_SECONDS)
        self._log = log
        self._opener = opener
        self._unload = unload or local_model.unload_model
        self._monotonic = monotonic
        self._lock = threading.Lock()
        self._last = 0.0
        self._armed = False
        self._done = 0
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None

    def note_used(self) -> None:
        with self._lock:
            self._last = self._monotonic()
            self._armed = True

    @property
    def unload_count(self) -> int:
        with self._lock:
            return self._done

    def start(self) -> None:
        if self._thread and self._thread.is_alive():
            return
        self._thread = threading.Thread(target=self._run, name="vision-idle-unload",
                                        daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop.set()
        if self._thread:
            self._thread.join(timeout=2)

    def _run(self) -> None:
        while not self._stop.wait(self.interval):
            with self._lock:
                due = self._armed and (self._monotonic() - self._last >= self.idle)
                if due:
                    self._armed = False
            if not due:
                continue
            route = local_route(self.cfg)
            kw = {"opener": self._opener} if self._opener is not None else {}
            try:
                ok = bool(self._unload(route["base_url"], route["model"], **kw))
            except Exception as e:  # 卸载失败不能拖垮网关
                ok = False
                self._log(f"空闲卸载失败：{type(e).__name__}")
            with self._lock:
                if ok:
                    self._done += 1
                else:
                    self._armed = True  # 下一轮再试，别就此放弃
                    self._last = self._monotonic()
            if ok:
                self._log(f"带图会话空闲超过 {int(self.idle)} 秒，已卸载本地视觉模型、释放显存")
