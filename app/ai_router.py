"""L3：本机智能额度路由网关（只在用户点「让她上线」且开关打开时启动）。

对 AstrBot 只暴露 OpenAI 兼容 /v1/chat/completions；内部按 ai_routes + 额度账本
选择上游、转发请求、分类错误、探活恢复。只绑 127.0.0.1，不写开机自启动。

运行：runtime/python/python.exe app/ai_router.py --root <安装目录> --port 8318
"""
from __future__ import annotations

import argparse
import json
import sys
import time
import traceback
import urllib.error
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import urlparse

import ai_routes
import configs
import protocol_adapter
import quota_ledger
import route_select
import safe_logging
import vision_handoff

DEFAULT_PORT = 8318
DIR_NAME = "ai_router"
CONFIG_NAME = "config.json"
LEDGER_NAME = "ledger.json"
PID_NAME = "router.pid"


def pid_path(root: Path) -> Path:
    """网关把自己的 PID 写在这里，让 services 不必读命令行就能区分
    「同一个 python.exe 起的 AstrBot」与「L3 网关」。"""
    return Path(root) / DIR_NAME / PID_NAME


def normalize_port(value) -> int:
    s = str(value or "").strip()
    if not s:
        return DEFAULT_PORT
    if s.isdigit():
        port = int(s)
    else:
        try:
            port = int(urlparse(s if "://" in s else "http://" + s).port or 0)
        except ValueError:
            raise ValueError("智能路由端口只能是数字，或 http://127.0.0.1:端口")
    if not 1024 <= port <= 65535:
        raise ValueError("智能路由端口要在 1024 到 65535 之间")
    return port


def base_url(port: int | str = DEFAULT_PORT) -> str:
    return f"http://127.0.0.1:{normalize_port(port)}/v1"


def default_config() -> dict:
    return {"enable": False, "port": DEFAULT_PORT, "sticky_session": True,
            "probe_max_tokens": 8, "max_upstream_attempts": 6,
            "stream_first_chunk_timeout_ms": 500}


def config_path(root: Path) -> Path:
    return Path(root) / DIR_NAME / CONFIG_NAME


def ledger_path(root: Path) -> Path:
    return Path(root) / DIR_NAME / LEDGER_NAME


def write_config(root: Path, cfg: dict | None = None) -> Path:
    """写一份不含任何 Key 的运行配置；凭据留在 state.json 的 DPAPI 段。"""
    clean = default_config()
    clean.update(cfg or {})
    clean["port"] = normalize_port(clean.get("port"))
    clean["enable"] = bool(clean.get("enable"))
    clean["max_upstream_attempts"] = max(1, min(20, int(clean.get("max_upstream_attempts") or 6)))
    clean["probe_max_tokens"] = max(1, min(64, int(clean.get("probe_max_tokens") or 8)))
    clean["stream_first_chunk_timeout_ms"] = max(0, min(5000, int(clean.get("stream_first_chunk_timeout_ms") or 500)))
    p = config_path(root)
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(clean, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)
    return p


def load_config(root: Path) -> dict:
    cfg = default_config()
    try:
        data = json.loads(config_path(root).read_text(encoding="utf-8"))
        if isinstance(data, dict):
            cfg.update({k: v for k, v in data.items() if k in cfg})
    except (OSError, ValueError):
        pass
    cfg["port"] = normalize_port(cfg["port"])
    return cfg


def router_status(port: int, timeout: float = 1.0) -> dict:
    """状态页用：问网关自己要一份账本摘要。网关没起时返回 enabled/offline。"""
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(f"http://127.0.0.1:{port}/status", timeout=timeout) as r:
            return json.loads(r.read().decode("utf-8", "replace"))
    except Exception as e:
        return {"ok": False, "offline": True, "message": f"智能路由网关没在运行：{type(e).__name__}"}


def _iso(ts: float) -> str:
    return datetime.fromtimestamp(ts, timezone.utc).isoformat() if ts else ""


def load_candidates(root: Path) -> list[dict]:
    """从 state.json 里构建「主模型 + 备用」候选；只在本进程内存里持有明文 Key。"""
    # 延迟导入 store：Windows 运行时才需要 msvcrt / DPAPI，普通单测可以只测纯函数。
    from store import State

    st = State.load(Path(root))
    data = st.data
    secrets_get = st.get_secret
    try:
        bridge_api_key = st.get_secret("bridge_api_key") or ""
    except (ValueError, OSError):
        bridge_api_key = ""

    router_base = base_url(load_config(root)["port"]).rstrip("/")
    out: list[dict] = []

    pid = str(data.get("ai_preset") or "deepseek")
    p = configs.preset(pid)
    try:
        ai = configs.normalize_ai(preset_id=pid,
                                  base_url=data.get("ai_base_url"),
                                  model=data.get("ai_model"),
                                  provider=data.get("ai_provider"),
                                  ai_type=data.get("ai_type"),
                                  protocol=data.get("ai_protocol"))
        proxy = configs.normalize_proxy(data.get("ai_proxy"))
    except (ValueError, KeyError):
        ai = {"base_url": p["base_url"], "model": p["model"], "provider": p["provider"],
              "type": p["type"], "protocol": p["protocol"]}
        proxy = ""
    if ai["base_url"].lower().startswith(("http://127.0.0.1", "http://localhost", "http://[::1]")):
        proxy = ""
    account = str(data.get("auth_mode") or "") == "account"
    try:
        primary_key = bridge_api_key if account else (secrets_get("deepseek") or "")
    except (ValueError, OSError):
        primary_key = ""
    if not primary_key and ai["base_url"].lower().startswith(
            ("http://127.0.0.1", "http://localhost", "http://[::1]")):
        primary_key = bridge_api_key or "ollama"
    # 防自环：配置若被手工改到网关地址，这条上游必须跳过
    if ai["base_url"].rstrip("/") != router_base:
        out.append({
            "id": "primary", "label": "主模型", "preset": pid,
            "base_url": ai["base_url"], "model": ai["model"],
            "provider": ai["provider"], "type": ai["type"], "protocol": ai["protocol"],
            "proxy": proxy, "vision": bool(data.get("vision") or p.get("vision")),
            "tools": bool(p.get("tools", True)), "context": p.get("context", ""),
            "quota_scope": p.get("quota_scope", "per_account"),
            "reset_rule": p.get("reset_rule", ""),
            "account_tag": p.get("id", pid), "key": primary_key,
        })

    for raw in (data.get("ai_routes") or []):
        if not isinstance(raw, dict):
            continue
        r = dict(raw)
        rp = configs.preset(str(r.get("preset") or "custom"))
        r.setdefault("tools", bool(rp.get("tools", True)))
        r.setdefault("context", rp.get("context", ""))
        r.setdefault("account_tag", rp.get("id", r.get("preset")))
        r.setdefault("quota_scope", rp.get("quota_scope", "per_account"))
        r.setdefault("reset_rule", rp.get("reset_rule", ""))
        r["key"] = ai_routes.resolve_key(r, secrets_get, bridge_api_key)
        if str(r.get("base_url", "")).rstrip("/") == router_base:
            continue
        out.append(r)
    return out


class Router:
    def __init__(self, root: Path, port: int, cfg: dict | None = None):
        self.root = Path(root)
        self.port = normalize_port(port)
        self.cfg = cfg or load_config(self.root)
        self.ledger = quota_ledger.Ledger(ledger_path(self.root))
        self.timeout = 120
        # 明文 Key 只在进程内存里；每次 handle_chat 都会调 load_candidates，
        # 顺手把脱敏表缓存下来，日志不再为写一行字反复读 state.json + DPAPI 解密。
        self._secrets: list[str] = []
        # 带图按需视觉接管：配置缓 5 秒，避免每个请求都解密一次 state.json。
        self._vision_cache: tuple[float, dict, str] | None = None
        self.idle_releaser = None

    def load_candidates(self) -> list[dict]:
        out = load_candidates(self.root)
        self._secrets = [str(r.get("key") or "") for r in out
                         if str(r.get("key") or "") not in ("", "ollama", "router")]
        return out

    def log(self, msg: str, candidates: list[dict] | None = None) -> None:
        if candidates is not None:
            self._secrets = [str(r.get("key") or "") for r in candidates
                             if str(r.get("key") or "") not in ("", "ollama", "router")]
        try:
            safe_logging.append_log(self.root / "logs" / "ai_router.log", msg,
                                    secrets=self._secrets, root=self.root)
        except Exception:
            pass  # 日志写不进去（权限/依赖缺失）不能让一次聊天变成 500

    def opener(self, route: dict):
        proxy = str(route.get("proxy") or "")
        if proxy:
            return urllib.request.build_opener(
                urllib.request.ProxyHandler({"http": proxy, "https": proxy}))
        return urllib.request.build_opener(urllib.request.ProxyHandler({}))

    def request(self, route: dict, body: dict, *, stream: bool, timeout: int | None = None):
        url, headers, payload = protocol_adapter.build_request(route, body, stream=stream)
        req = urllib.request.Request(url, data=payload, headers=headers, method="POST")
        try:
            return self.opener(route).open(req, timeout=timeout or self.timeout)
        except urllib.error.HTTPError as e:
            raw = e.read() or b""
            hd = dict(e.headers.items()) if e.headers else {}
            cls, message, retry_after, reset_at = quota_ledger.classify(e.code, hd, raw)
            raise quota_ledger.UpstreamFailure(cls, e.code, message or f"HTTP {e.code}",
                                                body=raw, headers=hd,
                                                retry_after=retry_after, reset_at=reset_at)
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise quota_ledger.UpstreamFailure(quota_ledger.TRANSIENT, 0,
                                                f"连接上游失败：{type(e).__name__}", body=str(e).encode())

    def probe(self, route: dict) -> tuple[bool, str]:
        body = {"model": route["model"], "messages": [{"role": "user", "content": "ping"}],
                "max_tokens": int(self.cfg.get("probe_max_tokens") or 8), "stream": False}
        try:
            with self.request(route, body, stream=False, timeout=10) as r:
                raw = r.read()
                hd = dict(r.headers.items()) if r.headers else {}
            cls, message, _, _ = quota_ledger.classify(200, hd, raw)
            if cls != quota_ledger.SUCCESS:
                return False, message or "探测返回错误"
            data = json.loads(raw.decode("utf-8", "replace"))
            unified = protocol_adapter.response_to_openai(route, data)
            text = protocol_adapter.extract_text(unified, "openai")
            if not text.strip():
                return False, "探测没有返回正文"
            self.ledger.note_success(route, hd)
            return True, "探测成功"
        except quota_ledger.UpstreamFailure as e:
            return False, f"{e.error_class}: {e.message}"
        except (ValueError, OSError) as e:
            return False, f"探测响应异常：{type(e).__name__}"

    def refresh_due(self, candidates: list[dict]) -> float:
        due, earliest = self.ledger.refresh_due(candidates)
        for route in due[:2]:  # 每条用户消息最多探两个池，别把请求拖慢
            ok, msg = self.probe(route)
            self.ledger.note_probe_result(route, ok, message=msg)
            self.log(f"[L3] 半开探测 {route.get('id')} {route.get('preset')}/{route.get('model')}：{msg}", candidates)
        return earliest

    def _vision_config(self) -> tuple[dict, str]:
        """读 state 里的视觉接管开关与云端兜底 Key；读不到就按「默认关」处理。

        Linux 沙盒 / 旧安装没有 store 或没有这个字段时，绝不能让网关起不来。
        """
        now = time.time()
        if self._vision_cache and now - self._vision_cache[0] < 5:
            return self._vision_cache[1], self._vision_cache[2]
        cfg, key = vision_handoff.default_config(), ""
        try:
            from store import State
            st = State.load(self.root)
            cfg = vision_handoff.config_from_state(st.data)
            try:
                key = st.get_secret(vision_handoff.SECRET_NAME) or ""
            except (ValueError, OSError):
                key = ""
        except Exception:
            pass
        self._vision_cache = (now, cfg, key)
        return cfg, key

    def candidates_for_chat(self, body: dict) -> tuple[list[dict], bool, bool]:
        """返回 (候选, 是否强制本地优先, 是否发生过视觉接管)。

        纯文字请求原样返回主模型 + 备用 —— 不碰本地模型、不占显存。
        只有真带 image_url 块且开关打开，才按需唤醒本地 VL 并插到最前；
        本地起不来就只留云端识图备用（A 兜底）。
        """
        base = self.load_candidates()
        if not route_select.capabilities_from_body(body).get("images"):
            return base, False, False
        cfg, cloud_key = self._vision_config()
        if not cfg.get("enable"):
            return base, False, False
        head, tail, hint = vision_handoff.prepare(
            cfg, base, self.root, cloud_key=cloud_key,
            log=lambda m: self.log("[看图] " + m, base))
        if hint:
            self.log("[看图] " + hint, base)
        return head + base + tail, bool(head), bool(head or tail)

    def public_error(self, message: str, *, status: int = 503, error_class: str = "",
                     earliest: float = 0, details: list[dict] | None = None) -> tuple[int, dict]:
        return status, {"error": {"message": message, "type": "ai_router_error",
                                  "code": error_class or "all_routes_unavailable",
                                  "earliest_reset_at": _iso(earliest),
                                  "details": details or []}}

    def handle_chat(self, body: dict, headers) -> tuple[int, dict | None, object | None]:
        """返回 (HTTP 状态, 普通 JSON 响应, 流式迭代器)。流式分支返回 (200, None, iterator)。"""
        candidates, prefer_first, injected = self.candidates_for_chat(body)
        try:
            return self._handle_chat_impl(body, headers, candidates, prefer_first)
        finally:
            # 带图请求无论成功失败都要刷新空闲计时：答完静置一段时间就卸载显存。
            if injected and self.idle_releaser is not None:
                self.idle_releaser.note_used()

    def _handle_chat_impl(self, body: dict, headers, candidates: list[dict],
                          prefer_first: bool) -> tuple[int, dict | None, object | None]:
        earliest = self.refresh_due(candidates)
        stream = bool(body.get("stream"))
        max_attempts = int(self.cfg.get("max_upstream_attempts") or 6)
        exclude: set[str] = set()
        rate_retries: dict[str, int] = {}
        failures: list[dict] = []

        for _ in range(max_attempts):
            route, diag = route_select.select(candidates, body, self.ledger, headers,
                                              exclude=exclude,
                                              prefer_first=prefer_first)
            if not route:
                msg = "今日可用额度都用完了" if earliest else "没有满足能力且可用的模型"
                if earliest:
                    msg += f"，最早 {_iso(earliest)} 左右恢复（以厂商控制台为准）"
                status, payload = self.public_error(msg, status=503, earliest=earliest,
                                                    details=failures[-5:])
                return status, payload, None
            rid = str(route.get("id"))
            self.log(f"[L3] 选中 {rid} {route.get('preset')}/{route.get('model')}：{diag.get('reason')}", candidates)
            try:
                if stream:
                    resp = self.request(route, body, stream=True)
                    hd = dict(resp.headers.items()) if resp.headers else {}
                    it = protocol_adapter.adapt_stream(route, resp)
                    # 关键：先取第一块，额度错误还没吐给用户，可以无痕换池。
                    first = next(it)
                    self.ledger.note_success(route, hd)
                    if self.cfg.get("sticky_session", True) and not prefer_first:
                        self.ledger.set_sticky(diag.get("session_id", ""), rid)
                    return 200, None, (first, it, route)
                with self.request(route, body, stream=False) as r:
                    raw = r.read()
                    hd = dict(r.headers.items()) if r.headers else {}
                cls, message, retry_after, reset_at = quota_ledger.classify(200, hd, raw)
                if cls != quota_ledger.SUCCESS:
                    raise quota_ledger.UpstreamFailure(cls, 200, message or "上游返回错误",
                                                        body=raw, headers=hd,
                                                        retry_after=retry_after, reset_at=reset_at)
                data = json.loads(raw.decode("utf-8", "replace"))
                payload = protocol_adapter.response_to_openai(route, data)
                self.ledger.note_success(route, hd)
                if self.cfg.get("sticky_session", True) and not prefer_first:
                    self.ledger.set_sticky(diag.get("session_id", ""), rid)
                return 200, payload, None
            except StopIteration:
                # 流式上游没有吐任何 chunk：按可恢复失败处理，换下一个
                self.ledger.note_failure(route, quota_ledger.TRANSIENT, message="空流")
                exclude.add(rid)
                continue
            except quota_ledger.UpstreamFailure as e:
                failures.append({"route": rid, "model": route.get("model"), **e.as_dict()})
                if e.error_class == quota_ledger.RATE_LIMIT and rate_retries.get(rid, 0) < 2:
                    rate_retries[rid] = rate_retries.get(rid, 0) + 1
                    time.sleep(min(3.0, max(0.2, e.retry_after or 1.0)))
                    continue  # 短限流：原地退避，不切池
                self.ledger.note_failure(route, e.error_class, message=e.message,
                                         retry_after=e.retry_after, reset_at=e.reset_at)
                self.log(f"[L3] 失败 {rid}：{e.error_class} {e.message}", candidates)
                exclude.add(rid)
                continue

        status, payload = self.public_error("所有可用模型都尝试过了，请稍后再试或检查额度 / 配置",
                                            status=502, earliest=earliest, details=failures[-5:])
        return status, payload, None


class Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server_version = "QQBotAI-AI-Router/1.0"

    @property
    def router(self) -> Router:
        return self.server.router  # type: ignore[attr-defined]

    def log_message(self, fmt, *args):
        # 完全静默：请求行 / URL 可能带 query 或 token，且状态页每 3 秒轮询 /status，
        # 逐条落盘只会把 ai_router.log 刷爆。真正的业务事件由 Router 自己按分类记。
        pass

    def _send_json(self, status: int, payload: dict) -> None:
        raw = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(status)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(raw)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(raw)

    def _send_sse(self, first: bytes, iterator, route: dict) -> None:
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "close")
        self.end_headers()
        self.wfile.write(first)
        self.wfile.flush()
        try:
            for chunk in iterator:
                self.wfile.write(chunk)
                self.wfile.flush()
        except quota_ledger.UpstreamFailure as e:
            # 已经吐出首块，这次不能重切；明确告诉 AstrBot 出错即可
            self.router.ledger.note_failure(route, e.error_class, message=e.message,
                                             retry_after=e.retry_after, reset_at=e.reset_at)
            err = {"error": {"message": e.message, "type": "stream_error",
                             "code": e.error_class}}
            self.wfile.write(b"data: " + json.dumps(err, ensure_ascii=False).encode("utf-8") + b"\n\n")
            self.wfile.write(protocol_adapter.DONE)
            self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError, OSError):
            pass

    def do_GET(self):
        path = urlparse(self.path).path
        if path in ("/health", "/v1/health"):
            return self._send_json(200, {"ok": True, "router": "L3", "port": self.router.port})
        if path == "/status":
            candidates = self.router.load_candidates()
            summary = self.router.ledger.summary(candidates)
            vcfg, _ = self.router._vision_config()
            vision = {"enable": bool(vcfg.get("enable")),
                      "local_preset": vcfg.get("local_preset"),
                      "idle_unload_seconds": vcfg.get("idle_unload_seconds"),
                      "cloud_fallback": bool(vcfg.get("cloud_fallback")),
                      "service_owned": bool(vision_handoff.read_pid(self.router.root))}
            return self._send_json(200, {"ok": True, "port": self.router.port,
                                         "enabled": True, "summary": summary,
                                         "vision_handoff": vision,
                                         "routes": [{k: r.get(k) for k in
                                                     ("id", "label", "preset", "model", "quota_scope", "reset_rule")}
                                                    for r in candidates]})
        if path in ("/v1/models", "/models"):
            candidates = self.router.load_candidates()
            return self._send_json(200, {"object": "list", "data": [
                {"id": str(r.get("model") or ""), "object": "model",
                 "owned_by": str(r.get("preset") or "ai-router")} for r in candidates]})
        return self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self):
        path = urlparse(self.path).path
        if path not in ("/v1/chat/completions", "/chat/completions"):
            return self._send_json(404, {"error": {"message": "not found"}})
        try:
            n = int(self.headers.get("Content-Length") or 0)
            raw = self.rfile.read(n) if n else b"{}"
            body = json.loads(raw.decode("utf-8", "replace") or "{}")
            if not isinstance(body, dict):
                raise ValueError("body 不是 JSON 对象")
        except (ValueError, OSError) as e:
            return self._send_json(400, {"error": {"message": f"请求体不是合法 JSON：{type(e).__name__}"}})
        try:
            status, payload, stream = self.router.handle_chat(body, self.headers)
            if stream is not None:
                first, it, route = stream
                return self._send_sse(first, it, route)
            return self._send_json(status, payload or {"error": {"message": "empty response"}})
        except Exception as e:
            try:
                self.router.log("[L3] 未处理异常：" + traceback.format_exc()[:800])
            except Exception:
                pass
            return self._send_json(500, {"error": {"message": "智能路由内部错误",
                                                   "type": "ai_router_internal_error",
                                                   "detail": type(e).__name__}})


def make_server(root: Path, port: int | None = None) -> ThreadingHTTPServer:
    cfg = load_config(root)
    p = normalize_port(port or cfg["port"])
    httpd = ThreadingHTTPServer(("127.0.0.1", p), Handler)
    httpd.router = Router(root, p, cfg)  # type: ignore[attr-defined]
    return httpd


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--root", required=True)
    ap.add_argument("--port", default="")
    args = ap.parse_args()
    import os
    root = Path(args.root).resolve()
    port = normalize_port(args.port or load_config(root)["port"])
    write_config(root, {**load_config(root), "port": port})
    httpd = make_server(root, port)
    marker = pid_path(root)
    marker.parent.mkdir(parents=True, exist_ok=True)
    marker.write_text(str(os.getpid()), encoding="ascii")
    # 空闲卸载器随网关一起存在：网关只在用户点「让她上线」后才被拉起，
    # 所以纯文字聊天时它什么也不做，也不会有任何开机自启动。
    vcfg, _ = httpd.router._vision_config()
    idle = None
    if vcfg.get("enable"):
        idle = vision_handoff.IdleReleaser(root, vcfg, log=print)
        httpd.router.idle_releaser = idle
        idle.start()
    try:
        httpd.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        if idle is not None:
            idle.stop()
        # 只删自己写的那份：PID 被复用、或另一个网关已经接管时别误删别人的标记
        try:
            if marker.read_text(encoding="ascii").strip() == str(os.getpid()):
                marker.unlink()
        except OSError:
            pass
        httpd.server_close()


if __name__ == "__main__":
    main()
