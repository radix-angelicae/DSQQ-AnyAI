"""L3 智能额度路由：按会话粘性 / 能力 / 额度池 / 用户顺序选一条上游路由。"""
from __future__ import annotations

import hashlib
import json
import time
from typing import Iterable

import quota_ledger


def capabilities_from_body(body: dict) -> dict:
    """从 OpenAI 兼容请求里识别本轮需要什么能力，只做形状检查，不解析语义。"""
    messages = body.get("messages") if isinstance(body, dict) else None
    messages = messages if isinstance(messages, list) else []
    has_images = False
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        c = msg.get("content")
        if isinstance(c, list):
            for part in c:
                if isinstance(part, dict) and str(part.get("type", "")).lower() in (
                        "image_url", "image", "input_image"):
                    has_images = True
                    break
        if has_images:
            break
    has_tools = bool(body.get("tools") or body.get("functions") or body.get("tool_choice")) \
        if isinstance(body, dict) else False
    # 粗估：JSON 字节 / 4，中文会偏高，宁可保守也别把小上下文模型选进来
    try:
        approx = len(json.dumps(body, ensure_ascii=False).encode("utf-8")) // 4
    except (TypeError, ValueError):
        approx = 0
    return {"images": has_images, "tools": has_tools, "approx_tokens": approx}


def session_id_from_body(headers, body: dict) -> str:
    """AstrBot 不会在 provider 请求里带会话 ID；优先用显式头，否则用历史前缀指纹。

    取 system + 最早一条非 system 消息的哈希：同一个人格、同一段对话随着历史增长
    仍保持同一个指纹；/reset 后第一段新消息变了，自然开启新会话。
    """
    explicit = ""
    try:
        for k, v in headers.items():
            if str(k).lower() in ("x-session-id", "x-astrbot-session", "x-umo"):
                explicit = str(v)
                break
    except Exception:
        pass
    if explicit:
        return "explicit:" + explicit[:120]
    messages = body.get("messages") if isinstance(body, dict) else None
    messages = messages if isinstance(messages, list) else []
    # 只取 system + 第一条非 system 消息：历史增长、上一轮回复追加都不改变指纹，
    # 所以同一段对话始终稳定；/reset 后第一条用户消息变了，自然开启新会话。
    seed = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        role = msg.get("role")
        if role == "system" and not any(x["role"] == "system" for x in seed):
            seed.append({"role": "system", "content": msg.get("content")})
        elif role in ("user", "assistant") and not any(x["role"] != "system" for x in seed):
            seed.append({"role": role, "content": msg.get("content")})
        if len(seed) >= 2:
            break
    try:
        raw = json.dumps(seed, ensure_ascii=False, sort_keys=True)
    except (TypeError, ValueError):
        raw = str(seed)
    return "prefix:" + hashlib.sha256(raw.encode("utf-8", "replace")).hexdigest()[:24]


def _context_ok(route: dict, needed: int) -> bool:
    cap = quota_ledger.parse_context_tokens(route.get("context"))
    # 未知上下文不拦；已知上下文留 20% 余量给回答
    return cap is None or needed <= int(cap * 0.8)


def capable(route: dict, cap: dict) -> bool:
    if cap.get("images") and not route.get("vision"):
        return False
    if cap.get("tools") and route.get("tools") is False:
        return False
    return _context_ok(route, int(cap.get("approx_tokens") or 0))


def select(candidates: list[dict], body: dict, ledger: "quota_ledger.Ledger",
           headers, now: float | None = None,
           exclude: set[str] | None = None,
           prefer_first: bool = False) -> tuple[dict | None, dict]:
    """返回 (选中的 route, 诊断信息)。候选顺序就是用户在向导里排的顺序。

    prefer_first=True 用于「带图请求 + 本地视觉接管」：跳过会话粘性，
    严格取排序第一的可用路由（即插到最前的本地模型），本地失败被排除后
    才轮到后面的云端识图备用。默认 False，行为与 L3 原有逻辑逐字节一致。
    """
    now = time.time() if now is None else now
    cap = capabilities_from_body(body)
    sid = session_id_from_body(headers, body)

    usable = []
    exclude = exclude or set()
    for idx, route in enumerate(candidates):
        if str(route.get("id", "")) in exclude:
            continue
        if not ledger.available(route, now):
            continue
        if not capable(route, cap):
            continue
        usable.append({"idx": idx, "route": route,
                       "pool": quota_ledger.pool_key(route),
                       "rotation": ledger.rotation(route)})

    if not usable:
        return None, {"capabilities": cap, "session_id": sid,
                      "reason": "没有满足能力且可用的备用模型"}

    if not prefer_first:
        sticky = ledger.sticky(sid)
        if sticky:
            hit = next((u for u in usable if str(u["route"].get("id")) == sticky), None)
            if hit:
                return hit["route"], {"capabilities": cap, "session_id": sid, "reason": "会话粘性"}

    # 同池多模型轮转：Groq / OpenRouter 这类共享额度的池，不要让第一条永远被先撞。
    # 跨厂商仍严格按用户顺序（按每组第一次出现的位置排序），组内才按轮转偏移。
    group_start = {}
    group_size = {}
    for u in usable:
        group_start.setdefault(u["pool"], u["idx"])
        group_size[u["pool"]] = group_size.get(u["pool"], 0) + 1

    def sort_key(u):
        group = [x for x in usable if x["pool"] == u["pool"]]
        pos = next((i for i, x in enumerate(group) if x["idx"] == u["idx"]), 0)
        n = max(1, len(group))
        offset = u["rotation"] % n
        return (group_start[u["pool"]], (pos - offset) % n)

    chosen = min(usable, key=sort_key)["route"]
    if not prefer_first:
        ledger.set_sticky(sid, str(chosen.get("id", "")))
    ledger.bump_rotation(chosen)
    return chosen, {"capabilities": cap, "session_id": sid,
                    "reason": "带图优先本地" if prefer_first else "按顺序选择"}
