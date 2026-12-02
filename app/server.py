"""只绑 127.0.0.1 的本机服务：给向导页面提供接口。每个 /api 请求都要带启动时生成的 token。"""
import hashlib
import inspect
import json
import msvcrt
import re
import secrets
import subprocess
import threading
import time
import traceback
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import account_bridge as bridge
import ai_router
import ai_routes
import vision_handoff
import checks
import configs
import diagnostics
import installer
import local_model
import official_binding
import personalize
import services
import safe_logging
import version as app_version
from store import State, StateCorruptError, app_home, last_install, read_state, remember_install, restore_state_backup

WEB = Path(__file__).resolve().parent / "web"
MAX_BODY = 1024 * 1024
TYPES = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
         ".js": "text/javascript; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon",
         ".svg": "image/svg+xml"}
# 字段名 "deepseek" 是历史内部标识（state.json 里 DPAPI 加密的 AI Key 就叫这个名字）。
# 改名会让旧安装无法解密已保存的凭证，因此保留；现在它代表「任意 AI 服务的 API Key」。
# ai_account_credential 是「账号登录」模式粘贴的 OAuth 凭据 JSON 全文，同样走 DPAPI。
SECRET_FIELDS = {"deepseek": "deepseek", "siliconflow": "siliconflow", "app_id": "doubao_app_id",
                 "token": "doubao_token", "official_appid": "official_appid", "official_secret": "official_secret",
                 "ai_account_credential": "account_credential"}


def _router_config(data: dict) -> dict:
    """把 state 里的智能路由开关补齐成前端可用的干净值。"""
    cfg = ai_router.default_config()
    raw = (data or {}).get("smart_quota_router") or {}
    if isinstance(raw, dict):
        cfg.update({k: v for k, v in raw.items() if k in cfg})
    cfg["enable"] = bool(cfg.get("enable"))
    try:
        cfg["port"] = ai_router.normalize_port(cfg.get("port"))
    except ValueError:
        cfg["port"] = ai_router.DEFAULT_PORT
    return cfg


def _ai_state(data: dict) -> dict:
    """把 state 里的 AI 配置补齐成一份可直接写进 AstrBot 的合法值。"""
    pid = data.get("ai_preset") or "deepseek"
    p = configs.preset(pid)
    # 旧安装可能残留「本地模型已就绪」：当前已换成云端 / 其它 AI 时不要再显示。
    # LM Studio / vLLM 这类 region=local 的预设仍保留「需自己起服务」的 manual 提示。
    lm_relevant = (local_model.runtime_target(data) is not None
                   or p.get("region") == "local")
    return {"ai_preset": pid,
            "local_model_active": lm_relevant,
            "local_model_status": data.get("local_model_status") if lm_relevant else None,
            "ai_base_url": data.get("ai_base_url") or p["base_url"],
            "ai_model": data.get("ai_model") or p["model"],
            "ai_provider": data.get("ai_provider") or p["provider"],
            "ai_type": data.get("ai_type") or p["type"],
            "ai_protocol": data.get("ai_protocol") or p["protocol"],
            "ai_proxy": data.get("ai_proxy") or "",
            "vision": bool(data.get("vision", False)),
            # 内网 / 运营商自签 HTTPS 网关：默认关，勾了才信任那张证书
            "ai_insecure_tls": bool(data.get("ai_insecure_tls", False)),
            "meme_llm": bool(data.get("meme_llm", False)),
            "install_memes": bool(data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES)),
            # 账号登录：前端据此切换成「账号登录」填写框
            "auth_mode": p.get("auth_mode", ""),
            "account_label": data.get("account_label", ""),
            "bridge_port": int(data.get("bridge_port") or bridge.DEFAULT_PORT),
            "bridge_saved": bool((data.get("secrets") or {}).get("account_credential")),
            # L1 多模型回退链：只回显「是否已保存 Key」，绝不回显明文
            "ai_routes": ai_routes.public_routes(
                [r for r in (data.get("ai_routes") or []) if isinstance(r, dict)],
                saved=set((data.get("secrets") or {}).keys())),
            "max_ai_routes": ai_routes.MAX_ROUTES,
            # L3 智能额度路由：向导里只回显开关与端口，不下发任何账本里的 Key
            "smart_quota_router": _router_config(data),
            # 带图接管（B 为主 / A 兜底）：只回显「云端兜底 Key 是否已保存」
            "vision_handoff": vision_handoff.public_config(data),
            "vision_choices": vision_handoff.choices()}


def _ai_local(base_url: str) -> bool:
    """指向本机的模型服务（Ollama / LM Studio / vLLM）通常不需要真 Key。"""
    low = (base_url or "").lower()
    return low.startswith(("http://127.0.0.1", "http://localhost", "http://[::1]"))


class App:
    def __init__(self, mode: str, root: Path | None = None, boot: Path | None = None, home: Path | None = None,
                 checks_mod=checks, steps_factory=installer.default_steps, exclusive=False, find_instance=None):
        self._exclusive = exclusive
        self._lease = None
        self._lease_root = None
        self._find_instance = find_instance
        self.mode = mode  # install | status
        self.token = secrets.token_urlsafe(16)
        self.boot = Path(boot) if boot else Path(__file__).resolve().parent.parent
        self.home = home
        self.checks = checks_mod
        self.steps_factory = steps_factory
        self.last_ping = time.monotonic()
        self.window_closed = False
        self.quitting = False  # 用户点了「退出」或「卸载」：main 看到就收摊
        self._checked: set[tuple] = set()
        # 同一组 (地址/模型/Key/协议/代理) 探测出的「是否思考型接口」，
        # 缓存命中时也回填 state，别让 handle_keys 因为不发请求而漏掉。
        self._ai_thinking: dict[tuple, bool] = {}
        self._lock = threading.Lock()
        self.root = self.state = self.installer = None
        self._web = None
        self._starter = None
        self.recovery = None
        if root:
            self._open(Path(root))

    def close(self):
        if self._lease:
            self._lease.close()  # Closing releases the OS lock even after a failed open.
            self._lease = self._lease_root = None

    def _claim(self, root):
        if not self._exclusive or self._lease_root == root.resolve():
            return
        self.close()
        url = self._find_instance(root) if self._find_instance else None
        if not url:
            root.mkdir(parents=True, exist_ok=True)
            lease = (root / ".controller.lock").open("a+b")
            try:
                lease.seek(0)
                msvcrt.locking(lease.fileno(), msvcrt.LK_NBLCK, 1)
            except OSError:
                lease.close()
            else:
                self._lease, self._lease_root = lease, root.resolve()
                return
        self.recovery = {"busy": True, "backup_available": False, "continue_url": url,
                         "message": "这个安装目录已在另一个窗口中使用。请回到已有窗口继续；关闭它后，也可以在这里重新检查。"}

    # ---------- 共用 ----------
    def _open(self, root: Path) -> dict:
        self.root = root
        self.recovery = None
        self.state = self.installer = None
        try:
            self._claim(root)
            if self.recovery:
                return {"keys": False, "profile": False}
            if not (root / "state.json").exists() and ((root / "state.json.bak").exists() or (root / "astrbot" / "data" / "cmd_config.json").exists()):
                raise StateCorruptError("安装状态文件丢失，已有数据已保留。请从有效备份恢复后继续。")
            self.state = State.load(root)
            installer.sync_app(root, self.boot)
            personalize.fix_plugin_imports(services.Layout(root).astrbot_data)
        except (StateCorruptError, installer.InstallError, OSError) as e:
            valid_backup = False
            try:
                read_state(root / "state.json.bak")
                valid_backup = isinstance(e, StateCorruptError)
            except (OSError, ValueError):
                pass
            self.recovery = {"message": safe_logging.sanitize(str(e)), "backup_available": valid_backup}
            self.state = self.installer = None
            self.log_error(f"打开安装目录失败：{type(e).__name__}: {e}")
            return {"keys": False, "profile": False}
        self.installer = installer.Installer(root, self.state, steps=self.steps_factory(), boot=self.boot)
        # 中断后再打开：之前填过的不用再填
        resume = {"keys": bool(self.state.data.get("keys_ok")), "profile": bool(self.state.data.get("profile"))}
        if resume["keys"]:
            self.installer.provide("keys", {"owner_qq": self.state.data.get("owner_qq")})
        if resume["profile"]:
            self.installer.provide("profile", self.state.data["profile"])
        return resume

    def log_error(self, msg: str) -> Path:
        """写日志，返回日志文件路径（界面上要显示出来好让人找到）。"""
        if self.installer:
            self.installer.log(msg)  # 安装目录 logs\installer.log，已脱敏
            return self.root / "logs" / "installer.log"
        path = self.root / "logs" / "installer.log" if self.root else app_home(self.home) / "wizard.log"
        safe_logging.append_log(path, msg, secrets=safe_logging.secret_values(self.state), root=self.root)
        return path

    @property
    def layout(self):
        return services.Layout(self.root)

    def pack_dir(self) -> Path:
        for d in ((self.root / "pack") if self.root else None, self.boot / "pack",
                  self.boot / "vendor" / "dafeiyu-config-pack"):  # 最后一个是源码目录里直接运行时
            if d and (d / "settings" / "pack.json").is_file():
                return d
        raise FileNotFoundError("找不到配置包")

    def napcat(self):
        if self._web is None and self.state and self.state.data.get("ports"):
            self._web = services.NapCatWeb(f"http://127.0.0.1:{self.state.data['ports']['napcat_webui']}",
                                           self.state.get_secret("napcat_webui_token"))
        return self._web

    def login_status(self) -> str:
        if self.state and self.state.data.get("platform") == "official":
            return "official"
        web = self.napcat()
        return web.status() if web else "starting"

    # ---------- 接口 ----------
    def _bridge_available(self) -> bool:
        """构建期把标记写进 boot/bridge/；装好后安装目录里也有。

        向导阶段 payload 还没解压，靠 boot 里的标记判断「这个 exe 是否内置了桥接」，
        没内置就在页面上直接提示用户，别等安装到一半才发现。
        """
        for base in (self.root, self.boot):
            if base and (Path(base) / "bridge" / bridge.MARKER_NAME).is_file():
                return True
        return False

    def handle_info(self, _q) -> dict:
        ai = _ai_state(self.state.data if self.state else {})
        common = {"app_version": app_version.APP_VERSION,
                  "bridge_available": self._bridge_available(),
                  "ai_presets": configs.ai_public(), **ai}
        if self.recovery:
            return {"mode": "recovery", "root": str(self.root), "profile": {"name": "小Q"},
                    "recovery": self.recovery, **common}
        install_memes = bool(self.state.data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES)) \
            if self.state else personalize.DEFAULT_INSTALL_MEMES
        profile = (self.state.data.get("profile") if self.state else None) or \
            personalize.default_profile(self.pack_dir(), install_memes=install_memes)
        # default_path 只回显「新版记录里用户自己选过的路径」；没记录就用
        # checks.default_install_path()（QQBotAI）。旧版记录目录不再读取，
        # 所以路径页永远不会冒出旧文件夹名（用户这次反馈的真因）。
        detected = last_install(self.home)
        default_path = detected or self.checks.default_install_path()
        can_repair = bool(self.root and any((self.root / name).is_dir() for name in ("astrbot", "runtime")))
        if not can_repair and detected:
            try:
                can_repair = any((Path(detected) / name).is_dir() for name in ("astrbot", "runtime"))
            except OSError:
                pass
        # local_model_status 由 _ai_state 按当前 AI 过滤后下发；这里别再无条件
        # 回显 state 里的旧值，否则换成云端 AI 后仍会显示「本地模型已就绪」。
        return {"mode": self.mode, "default_path": default_path,
                "root": str(self.root) if self.root else None, "profile": profile,
                "can_repair": can_repair,
                "platform": self.state.data.get("platform", "napcat") if self.state else "napcat",
                "owner_qq": self.state.data.get("owner_qq", "") if self.state else "",
                "memory": self.state.data.get("memory", "2" if self.state.data["secrets"].get("siliconflow") else "0") if self.state else "0",
                "voice": self.state.data.get("voice", "3" if self.state.data["secrets"].get("doubao_token") else "0") if self.state else "0",
                # 改设置时这几项留空就是不改，界面上要能提示「已保存」
                "saved_keys": sorted(f for f, name in SECRET_FIELDS.items()
                                     if self.state and self.state.data["secrets"].get(name)) if self.state else [],
                "voice_presets": [{"name": n, "voice": v} for n, v in personalize.VOICE_PRESETS],
                **common}

    def handle_path(self, body: dict) -> dict:
        path = str(body.get("path") or "").strip()
        if err := self.checks.check_install_path(path):
            return {"ok": False, "message": err}
        platform = str(body.get("platform") or "napcat")
        if platform not in ("napcat", "official"):
            return {"ok": False, "message": "不支持的 QQ 接入方式"}
        with self._lock:
            if self.root and Path(path) == self.root and self.state:
                resume = {"keys": bool(self.state.data.get("keys_ok")), "profile": bool(self.state.data.get("profile"))}
            else:
                if any(worker and worker.progress()["running"] for worker in (self.installer, self._starter)):
                    return {"ok": False, "message": "当前安装仍在进行，请先在当前目录完成安装。"}
                resume = self._open(Path(path))
            if self.recovery:
                return {"ok": False, "recovery": True, "message": self.recovery["message"]}
            existing = self.state.data.get("platform", "napcat")
            if self.state.is_done("configs") and existing != platform:
                return {"ok": False, "message": "已有安装不能直接切换接入方式，请选择新的安装目录。"}
            self.state.data["platform"] = platform
            self.state.save()
            remember_install(Path(path), self.home)
            services.allow_start(self.state)
            self.installer.start()
        return {"ok": True, "resume": resume}

    def _remember_thinking(self, cache: tuple) -> None:
        """探测成功（含缓存命中）后把「是否思考型接口」写进 state。

        step_configs 据此给 AstrBot 的 custom_extra_body 补 max_tokens，
        避免「向导检查过了，但 QQ 上推理型模型还是空回复」。
        """
        if self.state is None:
            return
        flag = bool(self._ai_thinking.get(cache, False))
        if self.state.data.get("ai_thinking") != flag:
            self.state.data["ai_thinking"] = flag
            self.state.save()

    def _check(self, field: str, body: dict) -> tuple[bool, str]:
        if field == "doubao":
            key = ("doubao", body.get("app_id", "").strip(), body.get("token", "").strip())
            if not key[1] or not key[2]:
                return False, "APP ID 和 Access Token 都要填"
        else:
            key = (field, str(body.get("value", "")).strip())
        # 新路径：向导带着 AI 接口参数来，走通用检查（任意服务商 / 本地模型都支持）。
        if field == "deepseek" and any(k in body for k in ("ai_base_url", "ai_model", "ai_preset", "ai_protocol")):
            k = key[1]
            try:
                ai = configs.normalize_ai(preset_id=body.get("ai_preset") or "deepseek",
                                          base_url=body.get("ai_base_url"),
                                          model=body.get("ai_model"),
                                          provider=body.get("ai_provider"),
                                          ai_type=body.get("ai_type"),
                                          protocol=body.get("ai_protocol"))
            except ValueError as e:
                return False, str(e)
            local = _ai_local(ai["base_url"]) or not ai["need_key"]
            if not k and not local:
                return False, "这个 AI 服务需要 API Key"
            # 本机模型此刻很可能还没装好：安装/应用改动时 step_local_model 会负责
            # 装 Ollama、拉权重并验证。这里若发 ping 只会把「下一步」挡死。
            if configs.preset(ai["preset_id"]).get("region") == "local":
                return True, "本机模型会在安装时自动下载部署，点下一步即可"
            raw_proxy = body.get("ai_proxy")
            if raw_proxy is None:  # 字段没传才回退到已保存值；传空串表示用户主动清空
                raw_proxy = self.state.data.get("ai_proxy", "") if self.state else ""
            try:
                proxy = configs.normalize_proxy(raw_proxy)
            except ValueError as e:
                return False, str(e)
            insecure_tls = bool(body.get("ai_insecure_tls", False))
            cache = ("ai", ai["base_url"], ai["model"], k, ai["protocol"], proxy, insecure_tls)
            if cache in self._checked:
                self._remember_thinking(cache)
                return True, "可以用"
            checker = getattr(self.checks, "check_ai", None)
            meta: dict = {}
            if checker is None:  # 兼容旧版假后端 / 单测
                ok, msg = self.checks.check_deepseek(k)
            else:
                kw = dict(base_url=ai["base_url"], model=ai["model"], key=k,
                          protocol=ai["protocol"], provider=ai["provider"],
                          proxy=proxy)
                # 视觉模型要用多模态数组验证；旧假后端没有 vision 参数就跳过这个 kwarg。
                try:
                    accepts_vision = "vision" in inspect.signature(checker).parameters
                except (TypeError, ValueError):
                    accepts_vision = False
                if accepts_vision:
                    kw["vision"] = bool(body.get("vision", False))
                try:
                    sig = inspect.signature(checker).parameters
                except (TypeError, ValueError):
                    sig = {}
                if "insecure_tls" in sig:
                    kw["insecure_tls"] = insecure_tls
                try:
                    accepts_meta = "meta" in inspect.signature(checker).parameters
                except (TypeError, ValueError):
                    accepts_meta = False
                if accepts_meta:
                    kw["meta"] = meta
                ok, msg = checker(**kw)
            if ok:
                self._checked.add(cache)
                if meta.get("thinking"):
                    self._ai_thinking[cache] = True
                else:
                    self._ai_thinking.pop(cache, None)
                self._remember_thinking(cache)
            else:
                self._ai_thinking.pop(cache, None)
            return ok, msg
        if field != "doubao" and not key[1]:
            return False, "还没填"
        if key in self._checked:
            return True, "可以用"
        if field == "deepseek":
            # 旧路径：只给了一个 key，按 DeepSeek 余额接口检查（老界面与单测兼容）
            ok, msg = self.checks.check_deepseek(key[1])
        elif field == "siliconflow":
            ok, msg = self.checks.check_siliconflow(key[1])
        elif field == "doubao":
            ok, msg, _ = self.checks.check_doubao(key[1], key[2])
        else:
            return False, "未知项目"
        if ok:
            self._checked.add(key)
        return ok, msg

    def handle_check(self, body: dict) -> dict:
        field = str(body.get("field") or "")
        if field == "route":
            # 备用模型的 Key 框失焦时逐条 ping。复用主模型那条通用检查路径：
            # 结果进同一个缓存，向导里改一个字不会重复发请求；本机模型
            # 也沿用「安装时再部署验证」的短路，不会把第 2 页卡死。
            ok, msg = self._check("deepseek", {**body, "field": "deepseek",
                                               "allow_empty_key": True})
            return {"ok": ok, "message": msg}
        if field == "account":
            # 账号登录：此刻本机桥接还没启动，只校验凭据格式；真实探测在安装期
            # step_account_bridge 里拉起服务后做（先 /v1/models 再发一句 ping）。
            try:
                bridge.parse_credential(str(body.get("value") or ""))
                return {"ok": True, "message": "凭据格式没问题；安装时会自动启动本机桥接并验证模型能应答"}
            except ValueError as e:
                return {"ok": False, "message": str(e)}
        if field == "doubao" and self.state:
            body = {**body, "app_id": str(body.get("app_id") or "").strip() or self.state.get_secret("doubao_app_id"),
                    "token": str(body.get("token") or "").strip() or self.state.get_secret("doubao_token")}
        ok, msg = self._check(field, body)
        return {"ok": ok, "message": msg}

    def handle_keys(self, body: dict) -> dict:
        errors = {}
        qq = str(body.get("owner_qq") or "").strip()
        official = self.state.data.get("platform") == "official"
        if official:
            qq = str(self.state.data.get("owner_qq") or "").strip()
            if configs.is_unbound_owner(qq):
                qq = ""
        elif not (qq.isdigit() and 5 <= len(qq) <= 12):
            errors["owner_qq"] = "QQ 号只能是 5 到 12 位数字"
        # 任意 AI：预设 + Base URL + 模型名。协议相关字段一律以预设为准，避免写坏 AstrBot 配置。
        pid = str(body.get("ai_preset") or self.state.data.get("ai_preset") or "deepseek")
        p = configs.preset(pid)
        is_account = bridge.is_account_preset(p)
        changed = bool(body.get("ai_preset")) and body["ai_preset"] != self.state.data.get("ai_preset")
        if changed:
            base, model = body.get("ai_base_url") or p["base_url"], body.get("ai_model") or p["model"]
            provider, typ, proto = p["provider"], p["type"], p["protocol"]
        else:
            base = body.get("ai_base_url") or self.state.data.get("ai_base_url") or p["base_url"]
            model = body.get("ai_model") or self.state.data.get("ai_model") or p["model"]
            provider = body.get("ai_provider") or self.state.data.get("ai_provider") or p["provider"]
            typ = body.get("ai_type") or self.state.data.get("ai_type") or p["type"]
            proto = body.get("ai_protocol") or self.state.data.get("ai_protocol") or p["protocol"]
        try:
            ai = configs.normalize_ai(preset_id=pid, base_url=base, model=model,
                                      provider=provider, ai_type=typ, protocol=proto)
        except ValueError as e:
            return {"ok": False, "errors": {"ai_base_url": str(e)}}
        raw_proxy = body.get("ai_proxy")
        if raw_proxy is None:
            raw_proxy = self.state.data.get("ai_proxy", "")
        try:
            proxy = configs.normalize_proxy(raw_proxy)
        except ValueError as e:
            return {"ok": False, "errors": {"ai_proxy": str(e)}}
        # 只有用户显式勾「要看图」才声明 image；默认空列表，保证 user 是纯字符串
        raw_vision = body.get("vision")
        if raw_vision is None:
            vision = bool(self.state.data.get("vision", False))
        else:
            vision = str(raw_vision).lower() in ("1", "true", "yes", "on")
        # 自签 HTTPS 网关：前端不传（旧界面 / 单测）沿用已保存的
        raw_insecure = body.get("ai_insecure_tls")
        if raw_insecure is None:
            insecure_tls = bool(self.state.data.get("ai_insecure_tls", False))
        else:
            insecure_tls = str(raw_insecure).lower() in ("1", "true", "yes", "on")
        raw_meme = body.get("meme_llm")
        if raw_meme is None:
            meme_llm = bool(self.state.data.get("meme_llm", False))
        else:
            meme_llm = str(raw_meme).lower() in ("1", "true", "yes", "on")
        # 表情包默认不装：不下载几百张图，也不进 exe。用户在第 2 页明确勾选才开启。
        raw_install_memes = body.get("install_memes")
        if raw_install_memes is None:
            install_memes = bool(self.state.data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES))
        else:
            install_memes = str(raw_install_memes).lower() in ("1", "true", "yes", "on")
        ai_local = _ai_local(ai["base_url"]) or not ai["need_key"]
        account_label = str(body.get("account_label") or "").strip()[:64]
        bridge_port = bridge.DEFAULT_PORT
        if is_account:
            try:
                bridge_port = bridge.normalize_port(
                    body.get("bridge_port") or self.state.data.get("bridge_port") or bridge.DEFAULT_PORT)
            except ValueError as e:
                return {"ok": False, "errors": {"bridge_port": str(e)}}
            # 账号模式的 Base URL 一律指向本机桥接，不允许被改成云端地址。
            # 运行时代理留给桥接自己（bridge_proxy），AstrBot 对 127.0.0.1 永远直连。
            ai["base_url"] = bridge.base_url(bridge_port)
            ai["need_key"] = False
            ai_local = True
        # 改设置时只改一项：留空的用已经存着的那个（已经验过，不再跑一次网络检查）
        saved = self.state.data["secrets"]
        memory = str(body.get("memory", self.state.data.get("memory", "2" if body.get("siliconflow") or saved.get("siliconflow") else "0")))
        voice = str(body.get("voice", self.state.data.get("voice", "3" if body.get("app_id") or body.get("token") or saved.get("doubao_token") else "0")))
        enabled = ({"ai_account_credential"} if is_account else {"deepseek"}) \
            | ({"siliconflow"} if memory == "2" else set()) \
            | ({"app_id", "token"} if voice == "3" else set())
        if official:
            enabled |= {"official_appid", "official_secret"}
        vals = {}
        for field, name in SECRET_FIELDS.items():
            vals[field] = str(body.get(field) or "").strip()
            if not vals[field] and field == "deepseek" and ai_local:
                continue  # 本机 Ollama / LM Studio 不需要 Key
            if not vals[field] and field in enabled:
                try:
                    vals[field] = self.state.get_secret(name)
                except ValueError:
                    errors["doubao" if field in ("app_id", "token") else field] = "原凭据无法解密，请重新填写，或使用原 Windows 用户打开。"
        if official:
            if not vals["official_appid"].isdigit():
                errors["official_appid"] = "请填写官方机器人 AppID"
            if not vals["official_secret"]:
                errors["official_secret"] = "请填写官方机器人 AppSecret"
            if qq and vals["official_appid"] != self.state.get_secret("official_appid"):
                errors["official_appid"] = "已经绑定主人，请保持同一个机器人的 AppID。更换机器人请使用新的安装目录。"
        if memory not in ("0", "2") or voice not in ("0", "3"):
            return {"ok": False, "errors": {"mode": "不支持的记忆或语音选项"}}
        if is_account:
            cred = vals.get("ai_account_credential") or ""
            if not cred:
                errors["ai_account_credential"] = "把桥接生成的凭据 JSON 全文粘进来"
            else:
                try:
                    bridge.parse_credential(cred)
                except ValueError as e:
                    errors["ai_account_credential"] = str(e)
        # ---- L1 备用模型回退链 ---------------------------------------------
        # 前端不传这个字段（老界面 / 单测）时沿用已保存的；传空数组表示主动清空。
        raw_routes = body.get("ai_routes")
        if raw_routes is None:
            raw_routes = self.state.data.get("ai_routes") or []
        bridge_api_key = ""
        if is_account:
            try:
                bridge_api_key = self.state.get_secret("bridge_api_key") or ""
            except (ValueError, OSError):
                pass
        try:
            routes = ai_routes.normalize_routes(
                raw_routes,
                saved_keys=lambda name: self.state.get_secret(name),
                existing=self.state.data.get("ai_routes") or [],
                bridge_api_key=bridge_api_key)
        except ai_routes.RouteError as e:
            errors["ai_routes"] = str(e)
            routes = []
        # ---- L3 智能额度路由开关 -------------------------------------------
        # 前端不传（旧界面 / 单测）沿用已保存的；传对象表示本次要改。
        router_cfg = _router_config(self.state.data)
        raw_router = body.get("smart_quota_router")
        if raw_router is not None:
            try:
                if not isinstance(raw_router, dict):
                    raise ValueError("智能额度路由开关格式不对")
                merged = {**router_cfg, **{k: v for k, v in raw_router.items() if k in router_cfg}}
                truthy = lambda v: v if isinstance(v, bool) else str(v).lower() in ("1", "true", "yes", "on")
                merged["enable"] = bool(truthy(merged.get("enable", False)))
                merged["sticky_session"] = bool(truthy(merged.get("sticky_session", True)))
                merged["port"] = ai_router.normalize_port(merged.get("port"))
                merged["max_upstream_attempts"] = max(1, min(20, int(merged.get("max_upstream_attempts") or 6)))
                merged["probe_max_tokens"] = max(1, min(64, int(merged.get("probe_max_tokens") or 8)))
                merged["stream_first_chunk_timeout_ms"] = max(0, min(5000, int(merged.get("stream_first_chunk_timeout_ms") or 500)))
                router_cfg = merged
            except (TypeError, ValueError) as e:
                errors["smart_quota_router"] = str(e)
        # ---- 带图接管：B 本地视觉为主 / A 云端识图兜底 ---------------------
        raw_vh = body.get("vision_handoff")
        vision_cfg = vision_handoff.config_from_state(self.state.data)
        if raw_vh is not None:
            if not isinstance(raw_vh, dict):
                errors["vision_handoff"] = "带图接管开关格式不对"
            else:
                merged = {**vision_cfg,
                          **{k: v for k, v in raw_vh.items() if k in vision_cfg}}
                vision_cfg = vision_handoff.normalize(merged)
        # L1 直连时 AstrBot 把 modalities=[] 判成「支持所有模态」，带图会原样
        # 发给不识图的主模型而报错。必须有 L3 网关来做能力路由，所以开 B 就自动开 L3。
        if vision_cfg["enable"] and not router_cfg["enable"]:
            router_cfg["enable"] = True
        # 云端兜底 Key：留空表示沿用已保存的，绝不写进明文 state.json
        raw_cloud_key = body.get("vision_cloud_key")
        new_cloud_key = str(raw_cloud_key).strip() if raw_cloud_key is not None else ""
        if errors:
            return {"ok": False, "errors": errors}
        if official:
            ok, msg = self.checks.check_official(vals["official_appid"], vals["official_secret"])
            if not ok:
                return {"ok": False, "errors": {"official_secret": msg}}
        for field in ("deepseek", "siliconflow"):
            if field == "siliconflow" and memory == "0":
                continue
            if is_account and field == "deepseek":
                continue  # 本地桥接此刻还没起，真实探测放到安装期 step_account_bridge
            if field == "deepseek":
                if not vals[field] and not ai_local:
                    errors[field] = "这个 AI 服务需要 API Key"
                    continue
                ok, msg = self._check(field, {"value": vals[field],
                                              "ai_preset": ai["preset_id"], "ai_base_url": ai["base_url"],
                                              "ai_model": ai["model"], "ai_provider": ai["provider"],
                                              "ai_type": ai["type"], "ai_protocol": ai["protocol"],
                                              "ai_proxy": proxy, "vision": vision,
                                              "ai_insecure_tls": insecure_tls,
                                              "allow_empty_key": ai_local})
            else:
                ok, msg = self._check(field, {"value": vals[field]})
            if not ok:
                errors[field] = msg
        if voice == "3":
            ok, msg = self._check("doubao", {"app_id": vals["app_id"], "token": vals["token"]})
            if not ok:
                errors["doubao"] = msg
        # 每条备用也真发一句 ping，避免「配置写好了但备用全是坏的」。
        # 复用同一个 _checked 缓存：向导里逐条检查过的这里不会重复发请求。
        for r in routes:
            ok, msg = self._check("deepseek", {
                "field": "deepseek", "value": r.get("key", ""),
                "ai_preset": r["preset"], "ai_base_url": r["base_url"],
                "ai_model": r["model"], "ai_provider": r["provider"],
                "ai_type": r["type"], "ai_protocol": r["protocol"],
                "ai_proxy": r["proxy"], "vision": r["vision"],
                "ai_insecure_tls": bool(r.get("insecure_tls",
                                             self.state.data.get("ai_insecure_tls", False))),
                "allow_empty_key": True})
            if not ok:
                errors[f"ai_routes.{r['id']}"] = f"备用「{r['label']}」：{msg}"
        if errors:
            return {"ok": False, "errors": errors}
        with self._lock:
            if official:
                # A binding confirmation may have completed during the network checks.
                qq = self.state.data.get("owner_qq") or ""
                if configs.is_unbound_owner(qq):
                    qq = ""
                changed = any(vals[f] != self.state.get_secret(f) for f in ("official_appid", "official_secret"))
                if changed and not qq:
                    official_binding.create(self.root, renew=True)
            for field, name in SECRET_FIELDS.items():
                if vals[field]:
                    self.state.set_secret(name, vals[field])
            # 每条备用一个独立的 DPAPI 条目；take_secrets 顺手把明文从路由里剥掉，
            # state.json 是明文 JSON，绝不能留 Key。
            for name, value in ai_routes.take_secrets(routes):
                self.state.set_secret(name, value)
            if new_cloud_key:
                self.state.set_secret(vision_handoff.SECRET_NAME, new_cloud_key)
            if is_account:
                # 本地桥接自己的 api-key 随机生成一次、之后复用；AstrBot 与探测都用它。
                # 不进 SECRET_FIELDS，因为它不是用户要填的字段。
                if not (self.state.data.get("secrets") or {}).get("bridge_api_key"):
                    self.state.set_secret("bridge_api_key", secrets.token_urlsafe(24))
            self.state.data.update(owner_qq=qq, keys_ok=True, memory=memory, voice=voice,
                                   ai_preset=ai["preset_id"], ai_base_url=ai["base_url"],
                                   ai_model=ai["model"], ai_provider=ai["provider"],
                                   ai_type=ai["type"], ai_protocol=ai["protocol"],
                                   ai_proxy=proxy, vision=vision, meme_llm=meme_llm,
                                   ai_insecure_tls=insecure_tls,
                                   install_memes=install_memes,
                                   auth_mode=p.get("auth_mode", ""), account_label=account_label,
                                   bridge_port=bridge_port, bridge_proxy=proxy,
                                   bridge_provider=p.get("bridge_provider", ""),
                                   ai_routes=routes, smart_quota_router=router_cfg,
                                   vision_handoff=vision_cfg)
            # 上面已写入新的 ai_preset / base_url，这时判断才准：换成云端 / 其它
            # AI 就清掉旧「已就绪」提示。local_model_pid / exe 保留给 stop_all
            # 释放本项目起过的 Ollama，不能在这里删。
            if p.get("region") != "local" and local_model.runtime_target(self.state.data) is None:
                self.state.data.pop("local_model_status", None)
                self.state.data.pop("local_model_released", None)
            self.state.save()
            self.installer.provide("keys", {"owner_qq": qq})
        return {"ok": True}

    def handle_preview_voice(self, body: dict) -> dict:
        if self.state.data.get("voice", "3" if self.state.data["secrets"].get("doubao_token") else "0") != "3":
            return {"ok": False, "message": "请先启用并配置豆包语音"}
        name = str(body.get("name") or personalize.DEFAULT_NAME).strip()[:20]
        ok, msg, audio = self.checks.check_doubao(self.state.get_secret("doubao_app_id"),
                                                  self.state.get_secret("doubao_token"),
                                                  voice=str(body.get("voice") or ""), text=f"你好呀，我是{name}")
        return {"ok": ok, "message": msg, "audio_b64": audio}

    def handle_profile(self, body: dict) -> dict:
        profile = {k: body.get(k) for k in ("name", "persona", "voice", "memes")}
        install_memes = bool(self.state.data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES))
        if err := personalize.validate_profile(profile, install_memes=install_memes):
            return {"ok": False, "message": err}
        self.state.data["profile"] = profile
        self.state.save()
        self.installer.provide("profile", profile)
        return {"ok": True}

    def handle_progress(self, _q) -> dict:
        p = self.installer.progress() if self.installer else {"steps": [], "running": False, "waiting": None,
                                                                "finished": False}
        return p

    def handle_retry(self, _b) -> dict:
        services.allow_start(self.state)
        self.installer.retry()
        return {"ok": True}

    def handle_login(self, _q) -> dict:
        status = self.login_status()
        self.remember_qq(status)
        web = self.napcat()
        return {"status": status, "error": web.last_error if web else "", "qr_revision": self.qr_revision()}

    def qr_revision(self) -> str:
        png = services.qrcode_png(self.layout)
        return hashlib.sha256(png).hexdigest() if png else ""

    def handle_refresh_qr(self, _b) -> dict:
        """手动换一张码；不在这里自动启动任何服务。

        NapCat 报「已登录」时只换码没用：清掉记下的 QQ 号并停掉 NapCat，
        由用户显式点「让她上线」才会重新启动。绝不做开机自启动或隐式启动。
        """
        web = self.napcat()
        if web and "已登录" in web.last_error:
            self.state.data.pop("qq", None)
            self.state.save()
            services.stop(self.state, "napcat")
            self._web = None
            return {"ok": True, "message": "已停止旧 QQ 连接并清除快速登录；请点「让她上线」重新出码"}
        try:
            web.refresh_qr()
        except Exception as e:
            return {"ok": False, "message": f"换码失败：{e}"}
        return {"ok": True, "message": "换了一张新的码"}

    def handle_done(self, _q) -> dict:
        info = {"dashboard_url": f"http://127.0.0.1:{self.state.data['ports']['dashboard']}",
                "username": "dafeiyu", "password": self.state.get_secret("dashboard_password"),
                "qq": self.state.data.get("qq", "")}
        (self.root / "我的信息.txt").write_text(
            "QQBotAI 后台（改设置用，别发给别人）\n"
            f"地址：{info['dashboard_url']}\n账号：{info['username']}\n密码：{info['password']}\n", encoding="utf-8")
        return info

    # ---------- 状态页 ----------
    def remember_qq(self, login: str) -> None:
        """登录成功了就把小号记下来。有它下次启动才能快速登录，不然每次都要重新扫码。"""
        if login != "online" or self.state.data.get("qq"):
            return
        web = self.napcat()
        uin = web.login_uin() if web else None
        if uin:
            self.state.data["qq"] = uin
            self.state.reload_pids()
            self.state.save()

    def _router_status(self) -> dict:
        cfg = _router_config(self.state.data if self.state else {})
        vh = vision_handoff.config_from_state(self.state.data if self.state else {})
        local_vh = {"enable": bool(vh.get("enable")),
                    "local_preset": vh.get("local_preset"),
                    "idle_unload_seconds": vh.get("idle_unload_seconds"),
                    "cloud_fallback": bool(vh.get("cloud_fallback"))}
        if not cfg["enable"]:
            return {"enabled": False, "ok": False, "port": cfg["port"], "offline": True,
                    "vision_handoff": local_vh}
        remote = ai_router.router_status(cfg["port"], timeout=1)
        return {"enabled": True, "port": cfg["port"], "ok": bool(remote.get("ok")),
                "offline": bool(remote.get("offline")), "summary": remote.get("summary", {}),
                "message": remote.get("message", ""),
                "vision_handoff": {**local_vh, **(remote.get("vision_handoff") or {})}}

    def handle_router_status(self, _q) -> dict:
        return self._router_status()

    def handle_status(self, _q) -> dict:
        starting = bool(self._starter and self._starter.progress()["running"])
        err = next((s["message"] for s in (self._starter.progress()["steps"] if self._starter else [])
                    if s["status"] == "error"), "")
        login = self.login_status()
        self.remember_qq(login)
        pids = self.state.reload_pids()
        try:
            found = services.find_processes(self.layout)
            for name, pid in pids.items():
                if name not in found or pid in found[name]:
                    continue
                if services.is_running(pid):
                    try:
                        expected = services._expected_exe(name, self.layout)
                    except KeyError:
                        continue
                    if services.process_path(pid) == expected:
                        found[name].append(pid)
        except PermissionError:
            return {"astrbot": None, "napcat": None, "permission_denied": True,
                    "message": "Windows 拒绝检查后台进程，可点「让她下线」并按提示授权。"}
        actual = {name: (pids.get(name) if pids.get(name) in ids else ids[0]) for name, ids in found.items() if ids}
        if pids != actual:
            self.state.data["pids"] = actual
            self.state.save()
        disk = State.load(self.root).data
        stopped = disk.get("services_stopped", False)
        web = self.napcat() if login != "official" else None
        connection = official_binding.connection_state(self.root, actual.get("astrbot")) if login == "official" else ""
        issue = diagnostics.official_error(self.root) if login == "official" and found["astrbot"] else None
        return {"qq_connection": connection, "connection_error": issue["message"] if issue else "",
                "astrbot": bool(found["astrbot"]), "napcat": bool(found["napcat"]), "stopped": stopped,
                "local_model_active": local_model.runtime_target(disk) is not None,
                "local_model_released": bool(disk.get("local_model_released", False)),
                "login": login, "starting": starting, "error": err, "qq": self.state.data.get("qq") or "",
                "manual_start_required": not bool(found["astrbot"]) and not bool(found["napcat"]) and not starting,
                "router_status": self._router_status(),
                "login_error": web.last_error if web else "", "qr_revision": self.qr_revision() if login in ("need_scan", "scanned", "error") else ""}

    def handle_start(self, body: dict) -> dict:
        # 唯一的启动入口：只有状态页「让她上线」会带 manual=true。
        # 双击 QQBotAI / 打开状态页 / 电脑开机都不再隐式启动任何服务。
        if body.get("manual") is not True:
            return {"ok": False, "message": "启动已改为手动：请双击 QQBotAI 打开状态页后，点「让她上线」。"}
        with self._lock:
            if self.quitting:
                return {"ok": False, "message": "正在退出，无法启动。"}
            services.allow_start(self.state)
            if not (self._starter and self._starter.progress()["running"]):
                # 先后顺序：账号桥接 / 本地模型 / L3 网关 都要在 AstrBot 之前起来。
                # 本地模型这一步只在当前 Base URL 确实指向 Ollama(11434) 时加入；
                # 用云端 / 运营商网关 / 其它本地中转时，连这一步都不出现，
                # 绝不会因为 state 里残留旧模型名就把 Ollama 拉起来。
                need_local = local_model.runtime_target(self.state.data) is not None
                steps = [installer.Step("account_bridge", "确认账号登录桥接",
                                        installer.step_account_bridge)]
                if need_local:
                    steps.append(installer.Step("local_model", "确认本地模型服务",
                                                installer.step_runtime_local_model))
                steps += [installer.Step("ai_router", "确认智能额度路由（开关打开才执行）",
                                         installer.step_ai_router),
                          installer.Step("astrbot", "启动 AstrBot", installer.ensure_astrbot)]
                if self.state.data.get("platform") == "official":
                    steps.append(installer.Step("qq", "确认 QQ 连接", installer.wait_official))
                if self.state.data.get("platform") != "official":
                    steps.append(installer.Step("napcat", "启动 NapCat", installer.ensure_napcat))
                self._starter = installer.Installer(self.root, self.state, resume=False, boot=self.boot, steps=steps)
                self._starter.start()
        return {"ok": True}

    def handle_stop(self, _b) -> dict:
        with self._lock:
            self._stop_runtime()
        return {"ok": True}

    def _stop_runtime(self) -> None:
        workers = [worker for worker in (self.installer, self._starter) if worker]
        for worker in workers:
            worker.cancel()
        try:
            services.stop_all(self.state)
        except services.StopPermissionError:
            self.log_error("停止服务权限不足，正在请求 Windows 管理员授权")
            services.elevated_stop(self.root)
            services.stop_all(self.state)  # 再次确认服务确实退出，并同步当前窗口的状态。
        for worker in workers:
            if not worker.cancel(timeout=10):
                raise RuntimeError("后台任务尚未退出，请稍等片刻后重试。")
        self._web = None

    def handle_switch_qq(self, _b) -> dict:
        """换小号 / 退出小号：忘掉当前登录，回到扫码。"""
        if self.state.data.get("platform") == "official":
            return {"ok": False, "message": "官方机器人请在后台修改连接设置。"}
        with self._lock:
            self._stop_runtime()
            services.clear_qq_login(self.layout, self.state)
        return {"ok": True}

    def handle_uninstall(self, _b) -> dict:
        """彻底卸载：停服务、删快捷方式，退出后由清理脚本删掉安装目录。"""
        import uninstall
        with self._lock:
            self._stop_runtime()
            script = uninstall.uninstall(self.root, self.state, home=self.home)
            self.quitting = True
        return {"ok": True, "log": str(script.parent / "uninstall.log")}

    def handle_quit(self, _b) -> dict:
        """一键停掉所有服务并退出（相当于关掉 app）。"""
        with self._lock:
            self._stop_runtime()
            self.quitting = True
        return {"ok": True}

    def _restart_steps(self, steps) -> dict:
        if not self._lock.acquire(blocking=False):
            return {"ok": False, "message": "上一次操作仍在处理中，请稍候查看进度，不用重复点击。"}
        try:
            self._stop_runtime()
            services.allow_start(self.state)
            keys = list(steps)
            # 当前 AI 不再指向 Ollama 时，改设置 / 重连都不要重跑本地模型步骤；
            # 仍指向 Ollama 时，stop_all 刚释放过它，任何重启路径都要重新拉起，
            # 否则 AstrBot 上线了、11434 却没人监听。
            need_local = local_model.runtime_target(self.state.data) is not None
            if not need_local and "local_model" in keys:
                keys.remove("local_model")
            if need_local and "local_model" not in keys and any(
                    s["key"] == "local_model" for s in self.installer.progress()["steps"]):
                keys.insert(0, "local_model")
            # stop_all 也会停掉本机桥接；账号登录模式下重启必须重新拉起，
            # 否则 AstrBot 指向 127.0.0.1 却没人监听。
            if (self.state.data.get("auth_mode") == "account"
                    and "account_bridge" not in keys):
                keys.insert(0, "account_bridge")
            # stop_all 也会停掉 L3 网关；开关打开时任何重启路径都要重新拉起，
            # 否则 AstrBot 指向 127.0.0.1:8318 却没人监听。
            router_on = bool((self.state.data.get("smart_quota_router") or {}).get("enable"))
            router_step = any(s["key"] == "ai_router" for s in self.installer.progress()["steps"])
            if (router_on or router_step) and "ai_router" not in keys:
                pos = keys.index("local_model") + 1 if "local_model" in keys else 0
                keys.insert(pos, "ai_router")
            self.installer.redo(keys)
        finally:
            self._lock.release()
        return {"ok": True}

    def handle_apply(self, _b) -> dict:
        return self._restart_steps(["configs", "account_bridge", "local_model", "ai_router", "llm_wire",
                                    "vision_handoff", "astrbot", "napcat", "import", "login"])

    def handle_reconnect(self, _b) -> dict:
        # Resume unfinished steps; completed extraction and imports stay intact.
        return self._restart_steps(["astrbot", "login"])

    def handle_diagnose(self, _q) -> dict:
        report = diagnostics.inspect(self.root)
        self.log_error("本机诊断：" + (", ".join(item["code"] for item in report["items"]) or "未发现已知问题"))
        return report

    def handle_recover(self, body) -> dict:
        with self._lock:
            if not self.recovery:
                return {"ok": True}
            if body.get("action") == "restore_backup":
                if not self.recovery["backup_available"]:
                    return {"ok": False, "message": "没有可用的状态备份，原文件保持不变。"}
                restore_state_backup(self.root)
            elif body.get("action") != "recheck":
                return {"ok": False, "message": "不支持的恢复操作"}
            self._open(self.root)
            if not self.recovery:
                self.mode = "status" if self.state.is_done("login") else "install"
            return {"ok": self.recovery is None, "message": self.recovery["message"] if self.recovery else "状态已恢复"}

    def handle_repair(self, _b) -> dict:
        with self._lock:
            if self.installer.progress()["running"] or (self._starter and self._starter.progress()["running"]):
                return {"ok": False, "message": "安装或启动仍在进行，请等待完成后重试。"}
            if any(services.find_processes(self.layout).values()):
                return {"ok": False, "message": "请先在状态页让她下线，再执行修复。"}
            self.installer.log("开始修复：检查安装包版本并补齐缺失文件")
            try:
                report = diagnostics.repair(self.root, self.boot)
            except (OSError, ValueError, TimeoutError, subprocess.TimeoutExpired) as e:
                self.installer.log(f"修复失败：{type(e).__name__}: {e}")
                return {"ok": False, "message": str(e)}
            self.installer.log("修复结束：" + (", ".join(item["code"] for item in report["items"]) or "已知问题已排除"))
            return {"ok": True, "report": report}

    def handle_ai_diagnose(self, body: dict) -> dict:
        if body.get("consent") is not True:
            return {"ok": False, "message": "需要同意把固定诊断码发给当前配置的 AI 才能分析。"}
        ai = _ai_state(self.state.data)
        # 账号登录没有云端 API Key，用的是本机桥接自己的 api-key。
        key = self.state.get_secret("bridge_api_key") if ai.get("auth_mode") == "account" \
            else self.state.get_secret("deepseek")
        if not key:
            return {"ok": False, "message": "当前 AI 未配置 API Key，无法使用补充解释。"}
        report = diagnostics.inspect(self.root)
        try:
            # 函数名沿用旧名（旧界面与单测兼容），实际已按当前服务商发请求
            advice = diagnostics.analyze_with_deepseek(key, report, base_url=ai["ai_base_url"],
                                                       model=ai["ai_model"], protocol=ai["ai_protocol"],
                                                       provider=ai["ai_provider"],
                                                       proxy=ai.get("ai_proxy", ""))
        except Exception as e:
            self.installer.log(f"AI 诊断请求失败：{type(e).__name__}")
            return {"ok": False, "message": "AI 分析失败，请检查网络、接口地址、Key 和账户状态。"}
        self.installer.log("AI 诊断请求完成（未发送原始日志或用户数据）")
        return {"ok": True, "advice": advice}

    def handle_official_bind(self, _q) -> dict:
        if not self.root or not self.state or self.state.data.get("platform") != "official" or not self.state.data.get("keys_ok"):
            return {"ok": False, "message": "请先完成官方机器人凭证设置。"}
        with self._lock:
            owner = self.state.data.get("owner_qq")
            if owner and not configs.is_unbound_owner(owner):
                return {"ok": True, "bound": True}
            code = official_binding.create(self.root)
            session = official_binding.session_id(self.root)
            candidate = official_binding.candidate(self.root)
            receipt = official_binding.receipt(self.root)
        masked = candidate[:4] + "…" + candidate[-4:] if candidate else ""
        connection = "unknown"
        try:
            pid = self.state.reload_pids().get("astrbot")
            if pid and services.is_running(pid) and services.process_path(pid) == self.layout.python.resolve():
                connection = official_binding.connection_state(self.root, pid)
        except (OSError, ValueError):
            pass
        if _q.get("check") == ["1"]:
            self.log_error(f"绑定检查：connection={connection}, receipt={receipt}")
        problem = diagnostics.official_error(self.root) or {}
        return {"ok": True, "bound": False, "code": "绑定 " + code,
                "candidate": masked, "candidate_id": session if candidate else "", "connection": connection,
                "receipt": receipt, "problem": problem.get("message", ""), "issue_code": problem.get("code", ""),
                "message": "请使用主人 QQ 私聊机器人发送绑定指令。"}

    def handle_official_bind_confirm(self, body: dict) -> dict:
        if not self.root or not self.state or self.state.data.get("platform") != "official" or not self.state.data.get("keys_ok"):
            return {"ok": False, "message": "当前不能绑定主人。"}
        with self._lock:
            owner = self.state.data.get("owner_qq")
            if owner and not configs.is_unbound_owner(owner):
                self.installer.provide("official_bound", {"owner_qq": owner})
                return {"ok": True}
            expected = str(body.get("candidate_id") or "")
            if not expected or expected != official_binding.session_id(self.root):
                return {"ok": False, "message": "绑定请求已失效，请重新获取绑定码。"}
            candidate = official_binding.candidate(self.root)
            if not candidate or not re.fullmatch(r"[A-Za-z0-9_-]{16,128}", candidate) or configs.is_unbound_owner(candidate):
                return {"ok": False, "message": "无法确认绑定身份，请重试。"}
            self.state.data["owner_qq"] = candidate
            try:
                self.state.save()
            except Exception:
                self.state.data["owner_qq"] = owner
                raise
            try:
                official_binding.consume(self.root, expected)
            finally:
                self.installer.provide("official_bound", {"owner_qq": candidate})
        return {"ok": True}

    def handle_ping(self, _b) -> dict:
        self.last_ping = time.monotonic()
        self.window_closed = False
        return {"ok": True}

    def handle_window_closed(self, _b) -> dict:
        self.last_ping = time.monotonic()
        self.window_closed = True
        return {"ok": True}

    GET = {"/api/info": handle_info, "/api/progress": handle_progress, "/api/login": handle_login,
           "/api/done": handle_done, "/api/status": handle_status, "/api/diagnose": handle_diagnose,
           "/api/router_status": handle_router_status,
           "/api/official_bind": handle_official_bind}
    POST = {"/api/path": handle_path, "/api/check": handle_check, "/api/keys": handle_keys,
            "/api/recover": handle_recover,
            "/api/preview_voice": handle_preview_voice, "/api/profile": handle_profile,
            "/api/retry": handle_retry, "/api/start": handle_start, "/api/stop": handle_stop,
            "/api/apply": handle_apply, "/api/reconnect": handle_reconnect, "/api/ping": handle_ping, "/api/window_closed": handle_window_closed,
            "/api/refresh_qr": handle_refresh_qr, "/api/switch_qq": handle_switch_qq,
            "/api/quit": handle_quit, "/api/uninstall": handle_uninstall,
            "/api/repair": handle_repair, "/api/ai_diagnose": handle_ai_diagnose,
            "/api/official_bind/confirm": handle_official_bind_confirm}


class Handler(BaseHTTPRequestHandler):
    app: App

    def log_message(self, *a):  # 不往控制台打访问日志
        pass

    def _send(self, code: int, body: bytes, ctype: str = "application/json; charset=utf-8") -> None:
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def _json(self, data, code=200):
        self._send(code, json.dumps(data, ensure_ascii=False).encode("utf-8"))

    def _authorized(self, query) -> bool:
        tok = self.headers.get("X-Token") or (query.get("token") or [""])[0]
        return secrets.compare_digest(tok, self.app.token)

    def _dispatch(self, table):
        url = urlsplit(self.path)
        query = parse_qs(url.query)
        if not url.path.startswith("/api/"):
            return self._static(url.path) if table is App.GET else self._json({}, 404)
        if not self._authorized(query):
            return self._json({"message": "forbidden"}, 403)
        if url.path != "/api/window_closed":
            self.app.handle_ping({})
        if url.path == "/api/qr" and table is App.GET:
            png = services.qrcode_png(self.app.layout) if self.app.root else None
            if png and query.get("rev") and query["rev"][0] != hashlib.sha256(png).hexdigest():
                return self._json({}, 409)
            return self._send(200, png, "image/png") if png else self._json({}, 404)
        fn = table.get(url.path)
        if not fn:
            return self._json({}, 404)
        if table is App.POST:
            length = int(self.headers.get("Content-Length") or 0)
            if length > MAX_BODY:
                return self._json({"message": "too large"}, 413)
            try:
                arg = json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return self._json({"message": "bad json"}, 400)
            if not isinstance(arg, dict):
                return self._json({"message": "bad json"}, 400)
        else:
            arg = query
        if self.app.root is None and url.path not in ("/api/info", "/api/path", "/api/ping", "/api/window_closed", "/api/progress"):
            return self._json({"ok": False, "message": "先选安装位置"}, 409)
        if self.app.recovery and url.path not in ("/api/info", "/api/ping", "/api/window_closed", "/api/progress", "/api/diagnose", "/api/recover"):
            return self._json({"ok": False, "recovery": True, "message": self.app.recovery["message"]}, 409)
        started = time.monotonic()
        try:
            self._json(fn(self.app, arg))
        except Exception as e:
            sensitive = safe_logging.secret_values(self.app.state)
            if table is App.POST:
                sensitive += [str(arg.get(key) or "") for key in SECRET_FIELDS]
                if arg.get("field") in ("deepseek", "siliconflow"):
                    sensitive.append(str(arg.get("value") or ""))
            trace = safe_logging.sanitize(traceback.format_exc(), sensitive, self.app.root)
            try:
                log = self.app.log_error(f"接口 {url.path} 出错：\n{trace}")
            except Exception:
                log = "无法写入日志，请检查安装目录权限和磁盘空间"
            # 把脱敏后的异常和日志位置直接显示出来。
            detail = safe_logging.sanitize(f"{type(e).__name__}: {e}", sensitive, self.app.root)
            self._json({"ok": False, "message": f"出错了：{detail}\n日志：{log}"}, 500)
        finally:
            elapsed = time.monotonic() - started
            if elapsed >= 3:
                try:
                    self.app.log_error(f"慢接口：{url.path}，耗时 {elapsed:.1f} 秒")
                except OSError:
                    pass

    def _static(self, path: str):
        name = "index.html" if path in ("/", "") else path.lstrip("/")
        target = (WEB / name).resolve()
        if WEB.resolve() not in target.parents or not target.is_file():
            return self._json({}, 404)
        body = target.read_bytes()
        if name == "index.html":
            body = body.replace(b"{{TOKEN}}", self.app.token.encode())
        self._send(200, body, TYPES.get(target.suffix, "application/octet-stream"))

    def do_GET(self):
        self._dispatch(App.GET)

    def do_POST(self):
        self._dispatch(App.POST)


def make_server(app: App, port: int) -> ThreadingHTTPServer:
    handler = type("BoundHandler", (Handler,), {"app": app})
    httpd = ThreadingHTTPServer(("127.0.0.1", port), handler)
    httpd.daemon_threads = True
    return httpd
