"""L3 智能额度路由：额度池账本、状态机与错误分类。

设计见 L3_智能额度路由设计方案.md。这个模块只做「记账与判定」，不发网络请求、
不读 AstrBot 配置、不碰任何明文 Key 的落盘；网关进程 ai_router.py 调它。
"""
from __future__ import annotations

import hashlib
import json
import re
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable

ACTIVE = "ACTIVE"
SUSPENDED = "SUSPENDED"
EXHAUSTED = "EXHAUSTED"
PROBE = "PROBE"
DEAD = "DEAD"

RATE_LIMIT = "RATE_LIMIT"
EXHAUSTED_ERR = "EXHAUSTED"
BILLING = "BILLING"
CONFIG = "CONFIG"
TRANSIENT = "TRANSIENT"
SILENT_FAIL = "SILENT_FAIL"
CONTEXT = "CONTEXT"
SUCCESS = "SUCCESS"

QUOTA_WORDS = (
    "quota", "rate limit", "ratelimit", "resource_exhausted", "rpd", "daily limit",
    "daily quota", "insufficient_quota", "billing", "额度", "限流", "今日", "每天",
)
CONFIG_WORDS = ("api key not valid", "invalid api key", "unauthorized", "permission denied",
                "model not found", "not found", "余额不足")
CONTEXT_WORDS = ("maximum context length", "context length", "prompt is too long",
                 "上下文", "prompt 超长")


class UpstreamFailure(Exception):
    """一次上游请求被判定为失败；带分类、原始状态与响应体（已截断，不含 Key）。"""

    def __init__(self, error_class: str, status: int, message: str,
                 *, body: bytes = b"", headers: dict | None = None,
                 retry_after: float = 0, reset_at: float = 0):
        super().__init__(message)
        self.error_class = error_class
        self.status = status
        self.message = message
        self.body = body[:4096]
        self.headers = headers or {}
        self.retry_after = retry_after
        self.reset_at = reset_at

    def as_dict(self) -> dict:
        return {"error_class": self.error_class, "status": self.status,
                "message": self.message[:300], "retry_after": self.retry_after,
                "reset_at": self.reset_at}


def key_fp(key: str) -> str:
    return hashlib.sha256(str(key or "none").encode("utf-8", "replace")).hexdigest()[:12]


def vendor_of(route: dict) -> str:
    base = str(route.get("base_url") or "")
    m = re.match(r"https?://([^/]+)", base)
    return (route.get("preset") or (m.group(1) if m else base) or "vendor").strip()


def pool_key(route: dict) -> str:
    """同一个池共享额度；不同池才允许分别排队。明文 Key 只参与 hash。"""
    scope = str(route.get("quota_scope") or "per_account")
    vendor = vendor_of(route)
    fp = key_fp(str(route.get("key") or ""))
    if scope == "none":
        return f"local:{route.get('id', 'primary')}"
    if scope == "per_model":
        return f"{vendor}:{fp}:{route.get('model', '')}:per_model"
    if scope == "per_key":
        return f"{vendor}:{fp}:per_key"
    tag = str(route.get("account_tag") or "default")
    return f"{vendor}:{tag}:{scope}"


def _header(headers: dict | None, name: str) -> str:
    if not headers:
        return ""
    low = name.lower()
    for k, v in headers.items():
        if str(k).lower() == low:
            return str(v)
    return ""


def _parse_retry_after(headers: dict | None, body_text: str) -> float:
    raw = _header(headers, "retry-after")
    if raw:
        try:
            return max(0.0, float(raw))
        except ValueError:
            try:
                from email.utils import parsedate_to_datetime
                when = parsedate_to_datetime(raw)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                return max(0.0, when.timestamp() - time.time())
            except Exception:
                pass
    # Gemini RESOURCE_EXHAUSTED 常带 retryDelay: "37s"
    m = re.search(r'retryDelay["\']?\s*[:=]\s*["\']?(\d+(?:\.\d+)?)\s*s', body_text, re.I)
    if m:
        return max(0.0, float(m.group(1)))
    return 0.0


def _parse_reset_at(headers: dict | None) -> float:
    raw = _header(headers, "x-ratelimit-reset") or _header(headers, "ratelimit-reset")
    if not raw:
        return 0.0
    # 两种口径：绝对 epoch 秒 / 毫秒，或「还有多少秒」
    try:
        val = float(raw)
        now = time.time()
        if val > now + 30:
            return val / 1000 if val > 10_000_000_000 else val
        return now + max(0.0, val)
    except ValueError:
        return 0.0


def classify(status: int, headers: dict | None, body: bytes | str) -> tuple[str, str, float, float]:
    """返回 (错误类, 简述, retry_after, reset_at)。"""
    if isinstance(body, bytes):
        text = body.decode("utf-8", "replace")
    else:
        text = str(body or "")
    low = text.lower()
    retry_after = _parse_retry_after(headers, text)
    reset_at = _parse_reset_at(headers)

    if status >= 500 or status == 408:
        return TRANSIENT, f"上游临时故障 {status}", retry_after, reset_at
    if status in (401, 403, 404) or any(w in low for w in CONFIG_WORDS) and status >= 400:
        return CONFIG, f"配置 / 凭证错误 {status}", 0, 0
    if status == 402 or "insufficient_quota" in low or "billing" in low:
        return BILLING, "余额 / 计费不可用", 0, reset_at
    if status == 429:
        quota_like = any(w in low for w in QUOTA_WORDS)
        # 有短 retry-after 且没有明显的日额度文案：按「每分钟限流」处理
        if retry_after and retry_after <= 60 and not quota_like:
            return RATE_LIMIT, f"短限流 {retry_after:g}s", retry_after, reset_at
        if quota_like or not retry_after:
            return EXHAUSTED_ERR, "额度耗尽 / 日限流", 0, reset_at
        return RATE_LIMIT, f"短限流 {retry_after:g}s", retry_after, reset_at
    if status >= 400:
        if any(w in low for w in CONTEXT_WORDS):
            return CONTEXT, "上下文超长", 0, 0
        if any(w in low for w in QUOTA_WORDS):
            return EXHAUSTED_ERR, "额度耗尽 / 日限流", 0, reset_at
        return CONFIG, f"上游返回错误 {status}", 0, 0
    if status < 400 and any(w in low for w in ("quota exceeded", "rate limit exceeded",
                                              "resource_exhausted", "额度已用完")):
        return SILENT_FAIL, "HTTP 200 但正文是额度错误", 0, 0
    return SUCCESS, "", 0, 0


def parse_context_tokens(value) -> int | None:
    """把 1M / 128K / 8K / 32768 之类粗略转成 token 数；未知返回 None。

    目录里的「未查到（同系 GLM-4.7 为 200K）」「随账号 / 订阅额度」是描述文案，
    不是上下文上限。以前正则会把型号里的 4.7 抓成 4，再用 4*0.8 去卡请求，
    把完全能用的识图模型误判成「上下文不够」而踢出候选（A 兜底就是这样失效的）。
    """
    s = str(value or "").strip().lower().replace(",", "")
    if any(w in s for w in ("未查到", "待核", "未固定", "未公布", "随模型", "随账号",
                            "随订阅", "随本地", "随服务", "以厂商", "以控制台",
                            "未知", "unknown", "varies")):
        return None
    m = re.search(r"(\d+(?:\.\d+)?)\s*([km]?)", s)
    if not m:
        return None
    n = float(m.group(1))
    unit = m.group(2)
    if unit == "m":
        n *= 1_000_000
    elif unit == "k":
        n *= 1000
    return int(n)


def next_reset_from_rule(route: dict, now: float | None = None) -> float:
    """按 ai_catalog.reset_rule 给一个保守的「下次额度恢复」时间。

    拿不到时区数据库时，太平洋零点按 UTC-8 估（比死等 24h 合理，且不会早于实际重置太多）。
    """
    now = time.time() if now is None else now
    rule = str(route.get("reset_rule") or "")
    if not rule:
        return now + 3600
    if "一次性" in rule or "用完即止" in rule or "到期" in rule and "每日" not in rule:
        return now + 30 * 86400  # 不会自动重置；UI 里仍会提示「需人工充值 / 换 Key」
    if "太平洋" in rule:
        # 下一个 UTC-8 的午夜，用 UTC 07:00 近似（夏令时最多偏差 1h，保守加 10 分钟）
        utc = datetime.fromtimestamp(now, timezone.utc)
        target = utc.replace(hour=7, minute=0, second=0, microsecond=0)
        if target.timestamp() <= now:
            target = datetime.fromtimestamp(target.timestamp() + 86400, timezone.utc)
        return target.timestamp() + 600
    if "UTC" in rule:
        utc = datetime.fromtimestamp(now, timezone.utc)
        target = utc.replace(hour=0, minute=0, second=0, microsecond=0)
        if target.timestamp() <= now:
            target = datetime.fromtimestamp(target.timestamp() + 86400, timezone.utc)
        return target.timestamp() + 600
    if "每月" in rule or "month" in rule.lower():
        return now + 30 * 86400
    # 每日 / 按组织每日 / 未明确：次日同一时刻，最少 1 小时
    return max(now + 3600, now + 86400 - (now % 86400))


class Ledger:
    def __init__(self, path: Path):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.data = self._load()

    def _default(self) -> dict:
        return {"pools": {}, "sessions": {}, "rotation": {}, "updated": 0}

    def _load(self) -> dict:
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                for k, v in self._default().items():
                    data.setdefault(k, v)
                return data
        except (OSError, ValueError):
            pass
        return self._default()

    def save(self) -> None:
        with self.lock:
            self.data["updated"] = int(time.time())
            self.path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.path.with_suffix(self.path.suffix + ".tmp")
            tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=2), encoding="utf-8")
            tmp.replace(self.path)

    def pool(self, route: dict) -> dict:
        pk = pool_key(route)
        with self.lock:
            pools = self.data.setdefault("pools", {})
            p = pools.get(pk)
            if not isinstance(p, dict):
                p = {"state": ACTIVE, "reset_at": 0, "suspend_until": 0,
                     "probe_due": 0, "probe_backoff": 60, "remaining": None,
                     "limit": None, "consecutive_failures": 0, "last_error_class": "",
                     "last_message": "", "scope": route.get("quota_scope", "per_account")}
                pools[pk] = p
            return dict(p)

    def _set_pool(self, route: dict, patch: dict) -> None:
        pk = pool_key(route)
        with self.lock:
            pools = self.data.setdefault("pools", {})
            p = pools.setdefault(pk, {})
            p.update(patch)
            p["updated"] = int(time.time())
            self.save()

    def note_success(self, route: dict, headers: dict | None = None) -> None:
        if route.get("quota_scope") == "none":
            return  # 本机按需视觉模型没有额度概念，也不该被半开探测重新加载
        remaining = _header(headers, "x-ratelimit-remaining-requests") or \
            _header(headers, "x-ratelimit-remaining")
        limit = _header(headers, "x-ratelimit-limit-requests") or \
            _header(headers, "x-ratelimit-limit")
        patch = {"state": ACTIVE, "suspend_until": 0, "probe_due": 0,
                 "probe_backoff": 60, "consecutive_failures": 0,
                 "last_error_class": SUCCESS, "last_message": ""}
        try:
            if remaining != "":
                patch["remaining"] = int(float(remaining))
            if limit != "":
                patch["limit"] = int(float(limit))
        except ValueError:
            pass
        self._set_pool(route, patch)

    def note_failure(self, route: dict, error_class: str, *, message: str = "",
                     retry_after: float = 0, reset_at: float = 0,
                     now: float | None = None) -> None:
        if route.get("quota_scope") == "none":
            return
        now = time.time() if now is None else now
        p = self.pool(route)
        patch = {"last_error_class": error_class, "last_message": message[:200],
                 "consecutive_failures": int(p.get("consecutive_failures", 0)) + 1}
        if error_class == RATE_LIMIT:
            patch.update(state=SUSPENDED, suspend_until=now + max(1.0, float(retry_after or 20)))
        elif error_class == EXHAUSTED_ERR:
            patch.update(state=EXHAUSTED, reset_at=float(reset_at or next_reset_from_rule(route, now)),
                         probe_due=0)
        elif error_class == BILLING:
            patch.update(state=DEAD, reset_at=0, suspend_until=0)
        elif error_class == CONFIG:
            patch.update(state=DEAD, reset_at=0, suspend_until=0)
        elif error_class == CONTEXT:
            patch.update(state=ACTIVE, consecutive_failures=0)
        elif error_class == TRANSIENT:
            fails = int(p.get("consecutive_failures", 0)) + 1
            if fails >= 5:
                patch.update(state=SUSPENDED, suspend_until=now + 30)
        elif error_class == SILENT_FAIL:
            if patch["consecutive_failures"] >= 3:
                patch.update(state=EXHAUSTED, reset_at=float(reset_at or next_reset_from_rule(route, now)))
        self._set_pool(route, patch)

    def note_probe_result(self, route: dict, ok: bool, *, message: str = "") -> None:
        p = self.pool(route)
        if ok:
            self.note_success(route)
            return
        backoff = min(1800, max(60, int(p.get("probe_backoff", 60)) * 2))
        self._set_pool(route, {"state": EXHAUSTED, "probe_due": time.time() + backoff,
                               "probe_backoff": backoff, "last_error_class": "PROBE_FAILED",
                               "last_message": message[:200]})

    def refresh_due(self, candidates: Iterable[dict], now: float | None = None) -> tuple[list[dict], float]:
        """把到点的 SUSPENDED 放回 ACTIVE，把到点的 EXHAUSTED / PROBE 标成待探活。

        返回 (需要探活的路由列表, 最早恢复时间)。同一池只挑一条代表路由做探测。
        """
        now = time.time() if now is None else now
        due, seen, earliest = [], set(), 0.0
        with self.lock:
            for route in candidates:
                pk = pool_key(route)
                p = self.data.setdefault("pools", {}).get(pk)
                if not isinstance(p, dict) or route.get("quota_scope") == "none":
                    continue
                state = p.get("state", ACTIVE)
                suspend_until = float(p.get("suspend_until") or 0)
                reset_at = float(p.get("reset_at") or 0)
                probe_due = float(p.get("probe_due") or 0)
                if state == SUSPENDED and suspend_until <= now:
                    p["state"] = ACTIVE
                    p["suspend_until"] = 0
                    continue
                if state == EXHAUSTED and reset_at and reset_at <= now:
                    p["state"] = PROBE
                    p["probe_due"] = now
                elif state == PROBE and probe_due <= now:
                    p["probe_due"] = now
                if p.get("state") == PROBE and pk not in seen:
                    seen.add(pk)
                    due.append(route)
                if p.get("state") in (EXHAUSTED, PROBE, SUSPENDED, DEAD):
                    t = float(p.get("reset_at") or p.get("suspend_until") or 0)
                    if t > now and (not earliest or t < earliest):
                        earliest = t
            self.save()
        return due, earliest

    def available(self, route: dict, now: float | None = None) -> bool:
        if route.get("quota_scope") == "none":
            return True
        now = time.time() if now is None else now
        p = self.pool(route)
        state = p.get("state", ACTIVE)
        if state == DEAD:
            return False
        if state == SUSPENDED:
            return float(p.get("suspend_until") or 0) <= now
        if state in (EXHAUSTED, PROBE):
            return False
        return True

    def sticky(self, session_id: str) -> str:
        with self.lock:
            return str(self.data.setdefault("sessions", {}).get(session_id, ""))

    def set_sticky(self, session_id: str, route_id: str) -> None:
        with self.lock:
            self.data.setdefault("sessions", {})[session_id] = route_id
            self.save()

    def bump_rotation(self, route: dict) -> None:
        pk = pool_key(route)
        with self.lock:
            self.data.setdefault("rotation", {})[pk] = int(self.data["rotation"].get(pk, 0)) + 1
            self.save()

    def rotation(self, route: dict) -> int:
        with self.lock:
            return int(self.data.setdefault("rotation", {}).get(pool_key(route), 0))

    def summary(self, candidates: Iterable[dict]) -> dict:
        now = time.time()
        rows = []
        for route in candidates:
            p = self.pool(route)
            rows.append({"id": route.get("id"), "label": route.get("label"),
                         "preset": route.get("preset"), "model": route.get("model"),
                         "scope": route.get("quota_scope", "per_account"),
                         "state": p.get("state", ACTIVE),
                         "remaining": p.get("remaining"), "limit": p.get("limit"),
                         "reset_at": p.get("reset_at") or 0,
                         "suspend_until": p.get("suspend_until") or 0,
                         "last_error_class": p.get("last_error_class", ""),
                         "last_message": p.get("last_message", "")})
        return {"now": now, "pools": rows}
