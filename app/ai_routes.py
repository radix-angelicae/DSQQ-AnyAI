"""「多模型自动切换」L1：备用路由的数据结构与规范化。

设计边界（重要）
----------------
L1 不改 AstrBot 源码、不加常驻进程、不拦截请求。它只把「主模型 + N 条备用」
写成 AstrBot 4.29.3 原生就支持的多个 provider，并用
`agent_runner.config.model.fallback_provider_ids` 串成有序回退链。
真正的「额度用完就粘住备用、到点自动恢复」是 L3 的事，本模块只负责把
L3 需要的 quota_scope / reset_rule 一并存下来，不参与任何运行时决策。

主模型仍然是原来的单模型字段（ai_preset / ai_base_url / ai_model / ...），
`ai_routes` 只装备用。这样旧安装没有这个字段时行为完全不变，
status 页的诊断、账号登录桥接、本地模型部署也都继续按主模型工作。

依赖方向：本模块 import configs，configs 不 import 本模块（避免循环）。
"""
from __future__ import annotations

import re
from typing import Callable

import configs
from ai_catalog import SCOPE_LABEL as _SCOPE_LABEL

MAX_ROUTES = 8                 # 每条都要在向导里 ping 一次，别让页面变成表格编辑器
MAX_LABEL = 40
_ID_RE = re.compile(r"^[A-Za-z0-9_]{1,32}$")

# 预设表里的账号登录条目不能做备用：一包只有一套桥接进程 / 一份凭据 / 一个端口，
# 让它当主模型、其它条目走同一个 127.0.0.1 地址才是可行的组合（见 resolve_key）。
ACCOUNT_SECRET = "account_credential"


class RouteError(ValueError):
    """路由配置不合法，message 直接给用户看。"""


def new_id(used: set[str]) -> str:
    """生成稳定、可落进 secret 名与 provider id 的短 ID。"""
    i = 2
    while f"r{i}" in used:
        i += 1
    return f"r{i}"


def secret_name(route_id: str) -> str:
    """每条备用路由的 API Key 单独走 DPAPI，互不影响。"""
    return f"route_{route_id}"


def provider_id(route_id: str, model: str) -> str:
    """备用 provider 的稳定 id。前缀统一，便于 verify_wire_defaults 识别与清理残留。"""
    safe = re.sub(r"[^A-Za-z0-9._-]", "-", str(model or "model"))[:60].strip("-") or "model"
    return f"route/{route_id}/{safe}"


def source_id(route_id: str) -> str:
    return f"route_src_{route_id}"


def is_managed_provider(pid: str) -> bool:
    """是不是本包生成的 provider（主模型 + 备用），用于自检与清理。"""
    return pid == configs.CHAT_PROVIDER_ID or str(pid).startswith("route/")


def source_signature(route: dict) -> tuple:
    """同一个厂商、同一张 Key、同一个地址/代理 才能共用一个 provider_sources。

    AstrBot 的 source 里放的是 key / api_base / proxy / type，模型名在 provider 里。
    所以「一个 Gemini Key 跑多个模型」天然合并成 1 个 source + N 个 provider，
    这正是用户要的「一个 Key 多模型、各自额度分开算」。
    """
    return (str(route.get("base_url", "")).rstrip("/"), route.get("provider", ""),
            route.get("type", ""), str(route.get("key", "")), str(route.get("proxy", "")))


def _bool(v) -> bool:
    if isinstance(v, bool):
        return v
    return str(v).lower() in ("1", "true", "yes", "on")


def _clean_text(v, limit: int) -> str:
    return str(v or "").strip()[:limit]


def normalize_routes(raw, *, presets: dict | None = None,
                     saved_keys: Callable[[str], str] | None = None,
                     existing: list[dict] | None = None,
                     bridge_api_key: str = "") -> list[dict]:
    """把前端提交的路由数组校验成可落盘的干净列表。

    raw: [{id, preset, label, base_url, model, key, proxy, vision}, ...]
      - 协议字段（provider/type/protocol）一律以所选预设为准，不接受前端传值，
        避免把 AstrBot 配置写坏；
      - key 留空表示沿用已保存的（改设置时只改一项的语义）；
      - 本机模型 / 账号桥接不需要 Key。
    返回不含任何明文 Key 的 list，Key 由调用方单独写 DPAPI。
    另返回一份 ``[(secret_name, key), ...]`` 通过 ``take_secrets()`` 取用。
    """
    if raw is None:
        raw = []
    if not isinstance(raw, list):
        raise RouteError("备用模型列表格式不对")
    if len(raw) > MAX_ROUTES:
        raise RouteError(f"备用模型最多 {MAX_ROUTES} 条，太多会拖慢每次检查")
    table = presets or {p["id"]: p for p in configs.AI_PRESETS}
    old = {str(r.get("id")): r for r in (existing or []) if isinstance(r, dict)}
    used: set[str] = set()
    out: list[dict] = []

    for pos, item in enumerate(raw, 1):
        if not isinstance(item, dict):
            raise RouteError(f"第 {pos} 条备用模型格式不对")
        rid = _clean_text(item.get("id"), 32)
        if rid and not _ID_RE.fullmatch(rid):
            raise RouteError(f"第 {pos} 条备用模型的编号不合法")
        if not rid:
            rid = new_id(used | set(old))
        if rid in used:
            raise RouteError(f"备用模型编号 {rid} 重复了")
        used.add(rid)

        pid = _clean_text(item.get("preset") or "custom", 64)
        p = table.get(pid)
        if p is None:
            # 旧版本存过的预设在新版里被删掉了：别悄悄套用首个预设的地址
            pid, p = "custom", table.get("custom") or configs.preset("custom")
        if p.get("auth_mode") == "account":
            raise RouteError("账号登录只能作为主模型；备用请填普通 API Key 或本机模型。"
                             "同一套桥接可以用主模型的本机地址，只改模型名即可")
        if p.get("disabled"):
            raise RouteError(f"第 {pos} 条选的是已停用入口：{p.get('alt') or '换一个在架预设'}")
        if p.get("group") == "model":
            # step_local_model 只会为主模型自动装 Ollama 并拉一个权重，备用本地小模型
            # 不会有人部署，写进回退链等于必挂。要备用本机服务请选「本机推理服务」组
            # （Ollama / LM Studio / vLLM），自己把服务起好、权重拉好即可。
            raise RouteError("备用不能选「本地小模型（自动部署）」：安装程序只会自动部署主模型那一个。"
                             "想用本机服务做备用，请选上面的「本机推理服务」分组，并自行启动服务、拉好权重")
        label = _clean_text(item.get("label") or p.get("label") or pid, MAX_LABEL)

        try:
            # 协议三字段一律以预设为准，完全不读前端传值：地址 / 模型名可以自定义，
            # 但 provider / type / protocol 写错会直接把 AstrBot 配置写坏。
            ai = configs.normalize_ai(
                preset_id=pid,
                base_url=item.get("base_url"),
                model=item.get("model"),
                provider=p.get("provider"),
                ai_type=p.get("type"),
                protocol=p.get("protocol"),
            )
        except ValueError as e:
            raise RouteError(f"第 {pos} 条备用模型：{e}") from e
        try:
            proxy = configs.normalize_proxy(item.get("proxy"))
        except ValueError as e:
            raise RouteError(f"第 {pos} 条备用模型的代理：{e}") from e
        if ai["base_url"].lower().startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
            proxy = ""   # 本机服务永远直连，别让代理把回环劫走

        vision = _bool(item.get("vision"))
        # 视觉预设自动勾看图，和用户手动勾取或；纯文本模型不会因此被误判
        vision = bool(vision or p.get("vision"))

        key = _clean_text(item.get("key"), 4096)
        # 换服务商却没填新 Key 时，绝不能把上一家保存的 Key 捞回来用：
        # 那条 secret 是按 rid 存的，preset 变了它就不属于这家了。
        prior = old.get(rid) or {}
        vendor_changed = bool(prior.get("preset")) and prior.get("preset") != pid
        unreadable = False
        if not key and saved_keys and not vendor_changed:
            try:
                key = saved_keys(secret_name(rid)) or ""
            except (ValueError, OSError):
                # DPAPI 换了 Windows 用户 / 凭据损坏，提示要能直接指导操作
                unreadable, key = True, ""
        local = ai["base_url"].lower().startswith(
            ("http://127.0.0.1", "http://localhost", "http://[::1]"))
        if not key and local and bridge_api_key:
            key = bridge_api_key          # 主模型是账号登录时，备用复用桥接的 api-key
        if not key and local:
            key = "ollama"                # AstrBot 要求 key 列表非空
        if not key and ai.get("need_key"):
            if unreadable:
                raise RouteError(f"第 {pos} 条备用模型（{label}）原 Key 无法解密，"
                                 "请用安装时的 Windows 用户打开，或重新填一次 API Key")
            if vendor_changed:
                raise RouteError(f"第 {pos} 条备用模型（{label}）换了服务商，请填这家的 API Key")
            raise RouteError(f"第 {pos} 条备用模型（{label}）需要填 API Key")

        out.append({
            "id": rid, "preset": pid, "label": label,
            "base_url": ai["base_url"], "model": ai["model"],
            "provider": ai["provider"], "type": ai["type"], "protocol": ai["protocol"],
            "proxy": proxy, "vision": vision,
            # 只用来展示与给 L3 预留，L1 不参与切换判断
            "quota_scope": p.get("quota_scope", "per_account"),
            "quota_scope_label": _SCOPE_LABEL.get(p.get("quota_scope", "per_account"), ""),
            "reset_rule": p.get("reset_rule", ""),
            "tier": p.get("tier", "paid"), "free": p.get("free", ""),
            # L3 选择算法要用：能力过滤 + per_account/per_org 池分组
            "tools": bool(p.get("tools", True)),
            "context": p.get("context", ""),
            "account_tag": p.get("id", pid),
            "key": key,
        })
    return out


def take_secrets(routes: list[dict]) -> list[tuple[str, str]]:
    """取出要写进 DPAPI 的 (secret_name, key)；同时把 key 从路由里剥掉。

    state.json 是明文 JSON，绝不能把 Key 留在 ai_routes 里。
    """
    pairs = []
    for r in routes:
        k = str(r.pop("key", "") or "")
        if k:
            pairs.append((secret_name(r["id"]), k))
    return pairs


def public_routes(routes: list[dict], *, saved: set[str] | None = None) -> list[dict]:
    """给 /api/info 回显：不含任何 Key，只带「是否已保存」标记。"""
    saved = saved or set()
    return [{**{k: v for k, v in r.items() if k != "key"},
             "key_saved": secret_name(r["id"]) in saved} for r in routes]


def resolve_key(route: dict, secrets_get: Callable[[str], str],
                bridge_api_key: str = "") -> str:
    """安装期从 DPAPI 取回某条路由的 Key。"""
    k = route.get("key") or ""
    if k:
        return k
    try:
        k = secrets_get(secret_name(route["id"])) or ""
    except (ValueError, OSError):
        k = ""
    if not k:
        k = bridge_api_key or ""
    if not k:
        k = "ollama"
    return k


def log_line(route: dict) -> str:
    """日志只写编号 / 厂商 / 模型 / 额度口径，绝不写 Key 与地址里的认证信息。"""
    return (f"{route.get('id')} {route.get('label', '')} "
            f"[{route.get('preset', '')}/{route.get('model', '')}] "
            f"scope={route.get('quota_scope', 'per_account')}")
