"""带断点的安装流水线：每步做完记进 state.json，中断后再打开从没做完的那步接着跑。"""
import hashlib
import json
import os
import shutil
import subprocess
import threading
import time
import traceback
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

import account_bridge as bridge
import ai_router
import ai_routes
import checks
import configs
import import_results
import personalize
import services
import safe_logging
import vision_handoff
from store import State, file_lock, redact

BUSY_HINT = "出了点问题，点「检测与修复」或「重试」；分享日志前请检查其中是否包含个人信息"


class InstallError(Exception):
    """预期内的失败，message 直接给用户看。"""


class Cancelled(Exception):
    """用户主动停止，不作为安装失败。"""


@dataclass
class Step:
    key: str
    title: str
    run: Callable[["Ctx"], None]


class Ctx:
    """传给每一步的东西：安装目录、状态、等用户填的数据。"""

    def __init__(self, inst: "Installer"):
        self._inst = inst
        self.root = inst.root
        self.state = inst.state
        self.layout = services.Layout(inst.root)
        self.boot = inst.boot

    def wait_for(self, name: str) -> dict:
        return self._inst._wait_for(name)

    def log(self, msg: str) -> None:
        self._inst.log(msg)

    def check_cancelled(self) -> None:
        if self._inst._cancelled.is_set() or State.load(self.root).data.get("services_stopped"):
            raise Cancelled()


class Installer:
    def __init__(self, root: Path, state: State, steps: list[Step] | None = None, boot: Path | None = None,
                 resume: bool = True):
        """resume=False：不看 state 里的完成记录，每步都跑（状态页「让她上线」用）。"""
        self.root = Path(root)
        self.state = state
        self.steps = steps if steps is not None else default_steps()
        self.boot = Path(boot) if boot else Path(__file__).resolve().parent.parent
        self._lock = threading.Lock()
        self._cond = threading.Condition(self._lock)
        self._provided: dict[str, dict] = {}
        self._status = {s.key: ("done" if resume and state.is_done(s.key) else "todo", "") for s in self.steps}
        self._thread: threading.Thread | None = None
        self._waiting: str | None = None
        self._cancelled = threading.Event()

    # ---------- 给 server 用 ----------
    def start(self) -> None:
        with self._lock:
            if self._thread and self._thread.is_alive():
                return
            self._cancelled.clear()
            self._thread = threading.Thread(target=self._run, daemon=True)
            self._thread.start()

    def cancel(self, timeout: float = 0) -> bool:
        self._cancelled.set()
        with self._cond:
            self._cond.notify_all()
        if self._thread and timeout:
            self._thread.join(timeout)
        return not (self._thread and self._thread.is_alive())

    def retry(self) -> None:
        with self._lock:
            for k, (st, _) in self._status.items():
                if st == "error":
                    self._status[k] = ("todo", "")
        self.start()

    def provide(self, name: str, value: dict) -> None:
        with self._cond:
            self._provided[name] = value
            self._cond.notify_all()

    def provided(self, name: str) -> dict | None:
        with self._lock:
            return self._provided.get(name)

    def progress(self) -> dict:
        with self._lock:
            steps = [{"key": s.key, "title": s.title, "status": self._status[s.key][0],
                      "message": self._status[s.key][1]} for s in self.steps]
            running = bool(self._thread and self._thread.is_alive())
            return {"steps": steps, "running": running, "waiting": self._waiting,
                    "finished": all(s["status"] == "done" for s in steps)}

    def log(self, msg: str) -> None:
        safe_logging.append_log(self.root / "logs" / "installer.log", f"[controller {os.getpid()}] {msg}",
                                secrets=safe_logging.secret_values(self.state), root=self.root)

    def redo(self, keys: list[str]) -> None:
        """改设置后重跑指定的几步。"""
        with self._lock:
            for k in keys:
                self._status[k] = ("todo", "")
                if k in self.state.data["done"]:
                    self.state.data["done"].remove(k)
        self.state.save()
        self.start()

    # ---------- 内部 ----------
    def _wait_for(self, name: str) -> dict:
        with self._cond:
            self._waiting = name
            try:
                while name not in self._provided:
                    Ctx(self).check_cancelled()
                    self._cond.wait(1)
                Ctx(self).check_cancelled()
            finally:
                self._waiting = None
            return self._provided[name]

    def _set(self, key: str, status: str, message: str = "") -> None:
        with self._lock:
            self._status[key] = (status, message)

    def _run(self) -> None:
        ctx = Ctx(self)
        for step in self.steps:
            if self._status[step.key][0] == "done":
                continue
            self._set(step.key, "doing")
            self.log(f"开始：{step.title}（步骤 {step.key}）")
            started = time.monotonic()
            try:
                ctx.check_cancelled()
                step.run(ctx)
                ctx.check_cancelled()
                self.state.mark_done(step.key)
            except Cancelled:
                self._set(step.key, "todo")
                self.log(f"已取消：{step.title}")
                return
            except InstallError as e:
                self.log(f"失败：{step.title}，耗时 {time.monotonic() - started:.1f} 秒：{e}")
                self._set(step.key, "error", redact(str(e), safe_logging.secret_values(self.state)))
                return
            except Exception as e:
                self.log(f"出错：{step.title}，耗时 {time.monotonic() - started:.1f} 秒\n{traceback.format_exc()}")
                # 意料之外的异常：原文也给用户看，否则只能看到兜底文案，没法定位
                detail = redact(f"{type(e).__name__}: {e}", safe_logging.secret_values(self.state))
                self._set(step.key, "error", f"{BUSY_HINT}\n{detail}\n日志：{self.root / 'logs' / 'installer.log'}")
                return
            self._set(step.key, "done")
            self.log(f"完成：{step.title}，耗时 {time.monotonic() - started:.1f} 秒")


# ================= 真正的安装步骤 =================

def _urls(state: State) -> dict:
    p = state.data["ports"]
    return {"dashboard": f"http://127.0.0.1:{p['dashboard']}",
            "napcat": f"http://127.0.0.1:{p['napcat_webui']}"}


def extracted_ok(root: Path) -> bool:
    """解压产物还在不在。只信 state 里的 done 标记不够：目录被删一半或被杀毒隔离后
    会跳过解压，后面每步都对着空目录失败，重试也出不来。"""
    layout = services.Layout(root)
    return all(p.exists() for p in (layout.python, layout.astrbot / "main.py",
                                    layout.pack / personalize.PERSONA, layout.napcat / "node.exe"))


def _tree_hash(root: Path) -> str:
    h = hashlib.sha256()
    for p in sorted(x for x in Path(root).rglob("*") if x.is_file() and "__pycache__" not in x.parts):
        h.update(p.relative_to(root).as_posix().encode("utf-8"))
        h.update(p.read_bytes())
    return h.hexdigest()


def sync_app(root: Path, boot: Path) -> bool:
    """把新包里的界面代码同步到安装目录。

    桌面快捷方式跑的是安装目录里的 app\\main.py，而解压那步标着「已完成」就不会再动它 ——
    不主动同步的话，换新版一键包重装之后，界面上还是旧的，新加的功能一个都看不到。
    只同步 app 这一份（约 1 MB），其他东西不动，key 和登录状态都留着。
    """
    root = Path(root).resolve()
    src, dst = Path(boot) / "app", root / "app"
    work = root / ".tmp"
    staged, previous = work / "app.next", work / "app.previous"

    def check_tree(path: Path) -> None:
        pending = [path]
        while pending:
            item = pending.pop()
            if item.is_symlink() or item.is_junction():
                raise InstallError(f"界面目录包含链接，未同步：{item}")
            if item.is_dir():
                pending.extend(item.iterdir())

    try:
        if any(p.is_symlink() or p.is_junction() for p in (src, dst, work)):
            raise InstallError("界面目录或临时目录是链接，未同步；请检查安装目录")
        if not src.is_dir() or src.resolve() == dst.resolve():
            return False
        if not dst.is_dir() and not previous.is_dir():
            return False
        work.mkdir(parents=True, exist_ok=True)
        lock = work / "app-sync.lock"
        if lock.is_symlink() or lock.is_junction():
            raise InstallError("界面同步锁文件是链接，未同步")
        with file_lock(lock):
            check_tree(previous)
            if not dst.exists() and previous.exists():
                previous.replace(dst)  # 上次在两次重命名之间退出时，先恢复可运行的旧版。
            check_tree(src)
            check_tree(dst)
            digest = _tree_hash(src)
            if digest == _tree_hash(dst):
                return False
            check_tree(staged)
            if staged.exists():
                shutil.rmtree(staged)
            try:
                shutil.copytree(src, staged, ignore=shutil.ignore_patterns("__pycache__"))
                check_tree(staged)
                if _tree_hash(staged) != digest:
                    raise InstallError("新界面代码复制不完整，已保留旧版，请重试")
                if previous.exists():
                    shutil.rmtree(previous)
                dst.replace(previous)
                try:
                    staged.replace(dst)
                except OSError:
                    try:
                        previous.replace(dst)
                    except OSError as rollback:
                        raise InstallError(f"界面更新失败，旧版保留在 {previous}；请关闭占用后重新打开安装包恢复") from rollback
                    raise
                return True
            finally:
                if staged.exists():
                    check_tree(staged)
                    shutil.rmtree(staged)
    except OSError as exc:
        raise InstallError(f"界面同步失败，已保留旧版，请关闭占用后重试：{exc}") from exc


def step_extract(ctx: Ctx) -> None:
    payload = ctx.boot / "payload.7z"
    seven = ctx.boot / "7zr.exe"
    if not payload.exists() or not seven.exists():
        raise InstallError("安装包不完整，重新下载一键包再试")
    if ctx.state.is_done("configs") or (ctx.layout.astrbot_data / "cmd_config.json").exists():
        raise InstallError("检测到已有配置，不能覆盖解压。请使用「检测与修复」保留现有数据。")
    ctx.root.mkdir(parents=True, exist_ok=True)
    r = subprocess.run([str(seven), "x", str(payload), f"-o{ctx.root}", "-y", "-bso0", "-bsp0"],
                       capture_output=True, text=True, errors="replace", creationflags=services.CREATE_NO_WINDOW)
    if r.returncode != 0:
        ctx.log(f"7zr 输出：{r.stdout}\n{r.stderr}")
        raise InstallError(f"解压失败（退出码 {r.returncode}）。请检查磁盘空间、目录权限和安装包完整性；详情见 installer.log。")


def step_ports(ctx: Ctx) -> None:
    ctx.state.data["ports"] = configs.pick_ports()
    for k, v in configs.new_secrets().items():
        ctx.state.set_secret(k, v)
    ctx.state.save()


def step_configs(ctx: Ctx) -> None:
    keys = ctx.wait_for("keys")
    st = ctx.state
    sec = {k: st.get_secret(k) for k in ("dashboard_password", "onebot_token", "napcat_webui_token", "jwt_secret")}
    platform = st.data.get("platform", "napcat")
    # 旧安装没有 ai_* 字段：留空表示用默认的 DeepSeek 预设，不会把配置写坏。
    opt = lambda v: v if v else None
    # 账号登录没有云端 API Key：AstrBot 用本机桥接自己的 api-key 访问 127.0.0.1。
    ai_key = st.get_secret("bridge_api_key") if bridge.is_account_preset(
        configs.preset(st.data.get("ai_preset") or "deepseek")) else st.get_secret("deepseek")
    # L1 多模型回退链：每条备用的 Key 单独走 DPAPI，安装期临时取回交给配置写入，
    # 不写回 state.json（那里是明文）。日志只记编号 / 厂商 / 模型 / 额度口径。
    routes = [dict(r, key=ai_routes.resolve_key(r, st.get_secret, ai_key))
              for r in (st.data.get("ai_routes") or []) if isinstance(r, dict)]
    router_cfg = ai_router.default_config()
    router_cfg.update(st.data.get("smart_quota_router") or {})
    router_cfg["port"] = ai_router.normalize_port(router_cfg.get("port"))
    router_cfg["enable"] = bool(router_cfg.get("enable"))
    ai_router.write_config(ctx.layout.root, router_cfg)
    configs.write_astrbot_config(ctx.layout.astrbot_data, ports=st.data["ports"], secrets=sec,
                                 ai_key=ai_key, ai_routes=routes,
                                 router_mode=router_cfg["enable"],
                                 router_port=router_cfg["port"],
                                 # check_ai 探测到 reasoning 字段时写入；推理型接口
                                 # 需要更大的生成预算，否则 QQ 上正文会空。
                                 ai_thinking=bool(st.data.get("ai_thinking", False)),
                                 ai_preset=st.data.get("ai_preset") or "deepseek",
                                 ai_base_url=opt(st.data.get("ai_base_url")),
                                 ai_model=opt(st.data.get("ai_model")),
                                 ai_proxy=opt(st.data.get("ai_proxy")),
                                 vision=bool(st.data.get("vision", False)),
                                 ai_provider=opt(st.data.get("ai_provider")),
                                 ai_type=opt(st.data.get("ai_type")),
                                 ai_protocol=opt(st.data.get("ai_protocol")),
                                 platform=platform,
                                 official_appid=st.get_secret("official_appid") if platform == "official" else "",
                                 official_secret=st.get_secret("official_secret") if platform == "official" else "",
                                 owner_openid=keys.get("owner_qq") or st.data.get("owner_qq", ""))
    if platform == "napcat":
        configs.write_napcat_config(ctx.layout.napcat_work, ports=st.data["ports"], secrets=sec)
    if routes:
        ctx.log("AI 备用模型回退链（主模型失败时按顺序自动切换）：" +
                " → ".join(ai_routes.log_line(r) for r in routes))
    if router_cfg["enable"]:
        ctx.log(f"L3 智能额度路由已开启：本机网关端口 {router_cfg['port']}，"
                "失败时仍保留 L1 真实上游回退链")
    # 自签 HTTPS 网关：把对端证书单独导出成 PEM，让 AstrBot 运行时多信任
    # 这一张（SSL_CERT_FILE），而不是全局关掉 TLS 校验。抓不到不阻塞安装，
    # 只是明确记一条日志，用户可改用 http:// 或手动装 CA。
    ca = ctx.layout.gateway_ca
    if bool(st.data.get("ai_insecure_tls", False)):
        base = st.data.get("ai_base_url") or ""
        try:
            proxy = configs.normalize_proxy(st.data.get("ai_proxy") or "") \
                if st.data.get("ai_proxy") else ""
        except ValueError:
            proxy = ""
        pem, err = checks.fetch_server_cert_pem(base, proxy=proxy)
        if pem:
            try:
                ca.parent.mkdir(parents=True, exist_ok=True)
                ca.write_text(pem, encoding="ascii")
                ctx.log("自签网关证书已导入：" + str(ca) +
                        "（AstrBot 启动时通过 SSL_CERT_FILE 单独信任，不关闭证书校验）")
            except OSError as e:
                ctx.log(f"写入网关证书失败：{e}；可改用 http:// 地址或手动安装 CA")
        else:
            if ca.exists():
                try:
                    ca.unlink()
                except OSError:
                    pass
            ctx.log("自签网关证书未导入：" + err)
    elif ca.exists():
        try:
            ca.unlink()  # 开关关掉就别再让 AstrBot 信任旧证书
        except OSError:
            pass
    st.data["owner_qq"] = keys.get("owner_qq") or st.data.get("owner_qq")
    # 预建 data/logs 并试写，避免 WebUI 导出诊断包时 PermissionError。
    ok, why = configs.ensure_data_writable(ctx.layout.astrbot_data)
    st.data["data_writable"] = ok
    if not ok:
        st.data["data_writable_error"] = why
        ctx.log(f"注意：AstrBot 数据目录不可写（{why}）。WebUI 导出诊断包可能失败，"
                "请用与安装时相同的 Windows 身份启动，或给该目录当前用户完全控制权限。")
    st.save()


def step_account_bridge(ctx: Ctx) -> None:
    """账号登录模式：写桥接配置与凭据、拉起本机代理、验证模型真的能应答。

    非账号模式直接跳过。失败会中断安装并给出可操作的中文原因——
    这种情况下 AstrBot 指向 127.0.0.1 却没人监听，硬放行只会得到「装好了但不会回话」。
    """
    st = ctx.state
    preset = configs.preset(st.data.get("ai_preset") or "deepseek")
    if not bridge.is_account_preset(preset):
        return
    exe = ctx.layout.root / "bridge" / bridge.EXE_NAME
    if not exe.is_file():
        raise InstallError(
            "这个安装包没有内置账号登录所需的桥接程序（bridge/cli-proxy-api.exe）。\n"
            "请重新下载带桥接的新版一键包，或改用普通 API Key 服务商；"
            "也可以按 README「账号登录」章节把桥接压缩包放进 downloads/ 后重新构建。")
    port = st.data.get("bridge_port") or preset.get("bridge_port") or bridge.DEFAULT_PORT
    try:
        port = bridge.normalize_port(port)
    except ValueError as e:
        raise InstallError(str(e))
    api_key = st.get_secret("bridge_api_key")
    if not api_key:
        import secrets as _secrets
        api_key = _secrets.token_urlsafe(24)
        st.set_secret("bridge_api_key", api_key)
        st.save()
    try:
        paths = bridge.write_files(
            ctx.layout.root, preset=preset,
            credential=st.get_secret("account_credential"),
            label=st.data.get("account_label", ""), port=port, api_key=api_key,
            proxy_url=st.data.get("bridge_proxy") or "")
    except (ValueError, OSError) as e:
        raise InstallError(f"写入账号凭据失败：{e}。重新打开向导粘贴一次凭据即可，其他数据不受影响。")
    ctx.log(f"已写入账号凭据 {paths['credential'].name} 与 {paths['config'].name}（只在本机）")
    # 重跑时先停旧进程，确保新 config.yaml / 凭据一定生效。
    try:
        services.stop(st, "bridge", layout=ctx.layout)
    except (OSError, RuntimeError):
        pass
    try:
        pid = services.start_account_bridge(ctx.layout, st)
        ctx.log(f"本机桥接已启动：PID={pid}，端口 {port}")
    except (OSError, FileNotFoundError) as e:
        raise InstallError(f"本机桥接没能启动：{e}。详情见 logs/bridge.log。")
    import urllib.request
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({}))  # 回环强制直连
    model = st.data.get("ai_model") or preset["model"]
    deadline, last = time.monotonic() + 90, ""
    while time.monotonic() < deadline:
        ctx.check_cancelled()
        ok, msg = bridge.probe(port, api_key, model, opener=direct.open, timeout=8)
        if ok:
            ctx.log("账号登录：" + msg)
            st.data["bridge_status"] = {"ok": True, "message": msg, "port": port}
            st.save()
            return
        last = msg
        time.sleep(2)
    st.data["bridge_status"] = {"ok": False, "message": last, "port": port}
    st.save()
    raise InstallError(
        f"账号登录没验证通过：{last}\n"
        "多半是凭据过期 / 订阅不含用量 / 国内网络没配代理 / 模型名不在 /v1/models 列表里。"
        "详情见 logs/bridge.log；在有浏览器的设备上重新授权并粘贴凭据后点「重试」即可，"
        "已装好的组件不会重下。")


def step_ai_router(ctx: Ctx) -> None:
    """L3 智能额度路由：开关打开才起网关；关闭时把上次可能残留的网关停掉。

    只在安装流水线 / 状态页「让她上线」里被调用，绝不写任何开机自启动。
    """
    st = ctx.state
    cfg = ai_router.default_config()
    cfg.update(st.data.get("smart_quota_router") or {})
    cfg["port"] = ai_router.normalize_port(cfg.get("port"))
    cfg["enable"] = bool(cfg.get("enable"))
    ai_router.write_config(ctx.layout.root, cfg)
    if not cfg["enable"]:
        try:
            services.stop(st, "router", layout=ctx.layout)
        except (OSError, RuntimeError) as e:
            ctx.log(f"L3 已关闭，停止旧网关时忽略：{type(e).__name__}: {e}")
        st.data["router_status"] = {"enabled": False, "ok": False}
        st.save()
        return
    # 端口 / 开关 / Key 可能刚在「改设置」里变过：先停旧进程，别让 _spawn
    # 复用一个还揣着旧凭据、旧 port 的网关。stop 幂等，已停时不会报错。
    try:
        services.stop(st, "router", layout=ctx.layout)
    except (OSError, RuntimeError):
        pass
    try:
        pid = services.start_ai_router(ctx.layout, st)
        ctx.log(f"L3 智能路由网关已启动：PID={pid}，端口 {cfg['port']}")
    except (OSError, FileNotFoundError) as e:
        raise InstallError(f"智能额度路由网关没能启动：{e}。详情见 logs/ai_router.log。")
    import urllib.request
    direct = urllib.request.build_opener(urllib.request.ProxyHandler({})).open  # 回环强制直连
    url = f"http://127.0.0.1:{cfg['port']}/health"
    alive = lambda: ctx.check_cancelled() or services.is_running(st.data.get("pids", {}).get("router"))
    if not services.wait_http(url, 30, opener=direct, alive=alive):
        raise InstallError("智能额度路由网关启动后没等到 /health。可关掉 L3 开关继续用 L1 回退，"
                           "或看 logs/ai_router.log 排障。")
    status = ai_router.router_status(cfg["port"], timeout=3)
    st.data["router_status"] = {"enabled": True, "ok": bool(status.get("ok")),
                                 "port": cfg["port"], "offline": bool(status.get("offline"))}
    st.save()
    if not status.get("ok"):
        raise InstallError("智能额度路由网关的 /health 通了，但状态接口没就绪。"
                           "可关掉 L3 开关继续用 L1 回退，详情见 logs/ai_router.log。")


def step_local_model(ctx: Ctx) -> None:
    """选了本地小模型就自动装/起 Ollama、pull 权重、验证应答。

    失败不抛 InstallError：AstrBot 本身能起来，用户按日志里的 ollama pull
    手动补、或点「重试」重跑这一步即可，不把整个一键包卡在下载上。
    """
    import local_model
    st = ctx.state
    # 这一步会把服务和模型重新拉起，状态页不该再显示「已暂停」。
    if st.data.pop("local_model_released", None) is not None:
        st.save()
    pid = st.data.get("ai_preset") or "deepseek"
    preset = configs.preset(pid)
    try:
        ai = configs.normalize_ai(
            preset_id=pid,
            base_url=st.data.get("ai_base_url") or None,
            model=st.data.get("ai_model") or None,
            provider=st.data.get("ai_provider") or None,
            ai_type=st.data.get("ai_type") or None,
            protocol=st.data.get("ai_protocol") or None)
    except ValueError as e:
        ctx.log(f"本地模型部署跳过（AI 配置还没写好：{e}）")
        return
    planned = local_model.plan(preset, ai)
    if planned is None:
        # 云端 AI：这一轮不部署，也要清掉上次本地模型留下的「已就绪」状态，
        # 否则状态页会一直挂着早就不用了的模型名。
        if st.data.pop("local_model_status", None) is not None:
            st.save()
        return
    if not planned["auto"]:
        ctx.log("本地模型：" + planned["hint"])
        st.data["local_model_status"] = {"ok": True, "manual": True,
                                         "model": ai["model"], "hint": planned["hint"]}
        st.save()
        return
    ctx.log(f"自动部署本地模型 {ai['model']}（Ollama）…")
    # 记下本项目起的 ollama serve，暂停聊天时才能把它一起停掉、释放显存。
    res = local_model.deploy(ai, preset, log=ctx.log,
                             on_spawn=local_model.spawn_recorder(st))
    st.data["local_model_status"] = {
        k: res.get(k) for k in ("ok", "model", "vision", "error", "hint", "pull_cmd", "steps")}
    st.save()
    if res["ok"]:
        ctx.log(f"本地模型 {ai['model']} 已就绪，装完就能直接聊"
                + ("（看图已开启）" if res.get("vision") else ""))
    else:
        ctx.log("本地模型没自动装好：" + res["error"])
        ctx.log(res["hint"])
        try:
            (ctx.layout.logs / "local-model-warning.txt").write_text(
                res["error"] + "\n" + res["hint"] + "\n" + "\n".join(res["steps"]) + "\n",
                encoding="utf-8")
        except OSError:
            pass


def step_runtime_local_model(ctx: Ctx) -> None:
    """用户点「让她上线」时的第一步：把本地 Ollama 模型服务拉起来（不做开机自启动）。

    和 step_local_model（安装期完整部署）分开：这一步只做幂等的
    「服务在不在 / 权重在不在 / 能不能应答」，不静默装 Ollama、
    不重复下载权重、失败也不抛 InstallError，保证 AstrBot 照常上线。
    """
    import local_model
    st = ctx.state
    res = local_model.ensure_runtime_ready(st, log=ctx.log)
    if res.get("skipped"):
        # 云端 / 其它本机服务：不启动 Ollama。若预设本身也不是 local，顺手清掉
        # 上次本地模型留下的状态，避免「用着云端 AI 却提示本地模型已就绪」。
        if configs.preset(st.data.get("ai_preset") or "deepseek").get("region") != "local":
            if st.data.pop("local_model_status", None) is not None:
                st.save()
        return
    st.data["local_model_status"] = {
        k: res.get(k) for k in ("ok", "model", "vision", "error", "hint", "steps",
                                "warning", "context_length", "gpu_status", "gpu_ratio")}
    st.save()
    if res["ok"]:
        how = "沿用已运行的 Ollama 服务" if res.get("reused") else "Ollama 服务已自动启动"
        ctx.log(f"本地模型 {res['model']} 已就绪，{how}"
                + ("（看图已开启）" if res.get("vision") else ""))
        if res.get("warning"):
            ctx.log("注意：" + res["warning"])
    else:
        ctx.log("本地模型没就绪：" + res["error"])
        ctx.log(res["hint"])
        try:
            (ctx.layout.logs / "local-model-warning.txt").write_text(
                res["error"] + "\n" + res["hint"] + "\n" + "\n".join(res["steps"]) + "\n",
                encoding="utf-8")
        except OSError:
            pass


def step_vision_handoff(ctx: Ctx) -> None:
    """带图接管开关打开时，预先把本地 VL 权重准备好。

    和主模型部署刻意不同：**不验证应答、不常驻显存**。验证会加载 6.5GB 权重，
    而这个功能的设计就是「平时零占用、收到图片才加载」。装完立刻卸载权重并
    停掉本项目自己起的 Ollama，带图请求到达时由网关按需重新拉起。
    失败不抛 InstallError：云端识图备用（A 兜底）会把带图请求接过去。
    """
    import local_model
    st = ctx.state
    cfg = vision_handoff.config_from_state(st.data)
    if not cfg.get("enable"):
        return
    p = configs.preset(cfg["local_preset"])
    base, model = p["base_url"], p["model"]
    ctx.log(f"准备带图接管用的本地看图模型 {model}（只备好权重，不常驻显存）…")
    ollama = local_model.find_ollama()
    if not ollama:
        ollama = local_model._try_winget(log=ctx.log)
    if not ollama:
        ctx.log("没找到 Ollama；带图会先走云端看图备用，装好 Ollama 后点「重试」即可")
        return
    ok, msg = local_model.ensure_service(
        ollama, base, log=ctx.log,
        on_spawn=lambda pid, exe: vision_handoff.write_pid(ctx.root, pid, exe))
    if not ok:
        ctx.log(f"Ollama 没起来（{msg}）；带图会先走云端看图备用")
        return
    if local_model.model_present(base, model):
        ctx.log("权重已在本地，跳过下载")
    else:
        ok, msg = local_model.pull_model(ollama, model, log=ctx.log)
        if not ok:
            ctx.log(f"权重没拉好（{msg}）；带图会先走云端看图备用，网络好了点「重试」")
            return
    # 权重到位即可，不发多模态 ping；立刻把显存和按需服务收干净。
    try:
        vision_handoff.release(ctx.root, cfg, log=ctx.log,
                               kill=services.stop_local_model_process)
    except Exception as e:
        ctx.log(f"收尾清理跳过（不影响使用）：{type(e).__name__}")
    st.data["vision_handoff_status"] = {"ok": True, "model": model}
    st.save()
    ctx.log(f"{model} 权重已就绪：平时不占显存，只在收到图片时按需加载，答完自动卸载")


def step_llm_wire_check(ctx: Ctx) -> None:
    """启动 AstrBot 之前，读回配置确认「模型能收到 user 正文」的默认值还在。

    向导重跑 step_configs、AstrBot 自带默认配置合并、或旧安装升级都可能把
    modalities / identifier / 分段回复写回去。这里只校验并修正这几项，
    不装任何补丁插件，也不碰 Key、地址、模型和代理。
    """
    vision = bool(ctx.state.data.get("vision", False))
    routes = [r for r in (ctx.state.data.get("ai_routes") or []) if isinstance(r, dict)]
    router_cfg = dict(ctx.state.data.get("smart_quota_router") or {})
    router_mode = bool(router_cfg.get("enable"))
    fixed, bad = configs.verify_wire_defaults(
        ctx.layout.astrbot_data, vision=vision, ai_routes=routes,
        router_mode=router_mode,
        ai_thinking=bool(ctx.state.data.get("ai_thinking", False)))
    proxy = ctx.state.data.get("ai_proxy") or ""
    ctx.log("AI 链路自检：纯字符串 user / 无注入 / 分段关闭 / QQ 文本模式 + 长答案兜底"
            + (f"，运行时代理 {proxy}" if proxy else "，直连")
            + (f"，回退链 {len(routes)} 条" if routes else "")
            + ("，L3 智能路由" if router_mode else ""))
    if fixed:
        ctx.log("已修回被覆盖的默认值：" + "、".join(fixed))
    if bad:
        raise InstallError("AI 链路配置没能校验通过（" + "、".join(bad) +
                           "）。请关掉所有安装窗口后点重试。")


def ensure_astrbot(ctx: Ctx) -> None:
    ctx.check_cancelled()
    if ctx.state.data.get("platform") == "official":
        import official_binding
        official_binding.install(ctx.root, before_update=lambda: services.stop(ctx.state, 'astrbot', layout=ctx.layout))
    # 用 start_astrbot 实际返回的 PID 判活，别从可能还没同步的 state.pids 里读：
    # 旧写法在「进程已起、pids 还是旧值」时 alive() 立刻 False，wait_http 第一次
    # 失败就误报启动失败，关掉窗口重开却一切正常。
    astrbot_pid = services.start_astrbot(ctx.layout, ctx.state)
    if not services.wait_http(
            _urls(ctx.state)["dashboard"], 300,
            opener=services.loopback_opener(), tcp_fallback=True,
            alive=lambda: ctx.check_cancelled() or services.is_running(astrbot_pid)):
        import diagnostics
        report = diagnostics.inspect(ctx.root)
        codes = ", ".join(item["code"] for item in report["items"]) or "未识别"
        ctx.log(f"AstrBot 启动失败：进程退出或服务未就绪；诊断码：{codes}；日志：{ctx.layout.logs / 'astrbot.log'}")
        raise InstallError(f"AstrBot 没有启动成功（诊断码：{codes}）。请点「检测与修复」。")
    ctx.log(f"AstrBot 后台已就绪（PID={astrbot_pid}）")


def wait_official(ctx: Ctx, timeout=90) -> None:
    import official_binding
    import diagnostics
    deadline = time.monotonic() + timeout
    while True:
        ctx.check_cancelled()
        if issue := diagnostics.official_error(ctx.root):
            ctx.log(f"QQ 连接检查失败：{issue['code']}")
            raise InstallError(issue["message"])
        pid = ctx.state.reload_pids().get("astrbot")
        if official_binding.connection_state(ctx.root, pid) == "ready":
            ctx.log("QQ WebSocket 已连接；主人资料已保存")
            return
        if time.monotonic() >= deadline:
            raise InstallError("QQ 尚未连接。请检查网络、AppID / AppSecret，以及 QQ 平台的 WebSocket 设置，再重试。已保存的资料会保留。")
        ctx._inst._cancelled.wait(1)


def ensure_napcat(ctx: Ctx) -> None:
    ctx.check_cancelled()
    if ctx.state.data.get("platform") == "official":
        return
    napcat_pid = services.start_napcat(ctx.layout, ctx.state, ctx.state.data.get("qq"))
    if not services.wait_http(
            _urls(ctx.state)["napcat"], 120,
            opener=services.loopback_opener(), tcp_fallback=True,
            alive=lambda: ctx.check_cancelled() or services.is_running(napcat_pid)):
        ctx.log(f"NapCat 启动失败：进程退出或服务未就绪；日志：{ctx.layout.logs / 'napcat.log'}")
        raise InstallError("NapCat 没有启动成功，请点「检测与修复」并查看 NapCat 日志。")


def step_import(ctx: Ctx, *, bind_only=False) -> None:
    profile = ctx.wait_for("profile")
    st, layout = ctx.state, ctx.layout
    # 状态页「改 AI 设置」也会重跑导入，所以每次都按当前开关重新写一遍（幂等）。
    # 本地模型要能发表情包/调用工具，靠的是模型自己支持 function calling，
    # 配置端只需把 meme_manager 的 LLM 表情包开关打开；modalities=[] 会完整保留 tools。
    install_memes = bool(st.data.get("install_memes", personalize.DEFAULT_INSTALL_MEMES))
    try:
        changed = personalize.apply_local_features(
            layout.pack, meme_llm=bool(st.data.get("meme_llm", False)),
            install_memes=install_memes)
        if changed:
            ctx.log("已按设置调整：" + "、".join(changed) +
                    ("（表情包已开启按需安装）" if install_memes else "（表情包默认不安装，不下载图片）"))
    except (OSError, ValueError, KeyError) as e:
        ctx.log("本地功能开关没能写入配置包，跳过，不影响聊天：" + type(e).__name__)
    try:
        if not bind_only:
            personalize.apply_profile(layout.pack, profile, install_memes=install_memes)
    except ValueError as e:
        raise InstallError(str(e))
    ensure_astrbot(ctx)
    work = ctx.root / ".tmp" / "import"
    secrets_dir = work / "s"
    answers, result = work / "answers.json", work / "result.json"
    work.mkdir(parents=True, exist_ok=True)
    try:
        memory = st.data.get("memory", "2" if st.data["secrets"].get("siliconflow") else "0")
        voice = st.data.get("voice", "3" if st.data["secrets"].get("doubao_token") else "0")
        personalize.write_answers(answers, base_url=_urls(st)["dashboard"], username=configs.DASHBOARD_USER,
                                  password=st.get_secret("dashboard_password"), owner_qq=st.data.get("owner_qq") or configs.UNBOUND_OWNER,
                                  secrets_dir=secrets_dir, sf_key=st.get_secret("siliconflow") if memory != "0" else "",
                                  app_id=st.get_secret("doubao_app_id") if voice != "0" else "",
                                  token=st.get_secret("doubao_token") if voice != "0" else "",
                                  memory=memory, voice=voice,
                                  platform=st.data.get("platform", "napcat"),
                                  install_memes=install_memes)
        result.unlink(missing_ok=True)
        script = layout.pack / "tools" / "import_dafeiyu.py"
        if bind_only:
            # 续装旧目录时使用新版工具；人设和插件配置从正在运行的后台读取。
            candidates = (ctx.boot / "pack", ctx.boot / "vendor" / "dafeiyu-config-pack")
            script = next((p / "tools" / "import_dafeiyu.py" for p in candidates
                           if (p / "tools" / "import_dafeiyu.py").is_file()), script)
            if "def bind_owner(" not in script.read_text(encoding="utf8"):
                raise InstallError("绑定工具版本过旧，请重新打开最新一键包继续。")
        command = [str(layout.python), "-X", "utf8", str(script), "--answers", str(answers), "--result-json", str(result)]
        if bind_only:
            command.append("--bind-only")
        proc = services.logged_process("import", command,
                                       layout.astrbot, {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}, layout, st)
        deadline = time.monotonic() + 3600
        try:
            while True:
                ctx.check_cancelled()
                try:
                    returncode = proc.wait(timeout=1)
                    break
                except subprocess.TimeoutExpired:
                    if time.monotonic() >= deadline:
                        raise InstallError("导入超时，请查看 logs/import.log 后重试。")
        except (Cancelled, InstallError):
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], capture_output=True,
                           timeout=15, creationflags=services.CREATE_NO_WINDOW)
            proc.wait(timeout=15)
            raise
        ctx.log(f"导入工具退出：返回码={returncode}")
        if returncode:
            raise InstallError(f"导入工具异常退出（返回码 {returncode}），请查看 logs/import.log。")
        data = json.loads(result.read_text(encoding="utf-8")) if result.exists() else {"fatal": "没有结果"}
    finally:
        shutil.rmtree(secrets_dir, ignore_errors=True)
        answers.unlink(missing_ok=True)
    if data.get("fatal"):
        ctx.log(f"导入工具失败：{data['fatal']}")
        raise InstallError(f"配置机器人时出错了，点重试。原因：{data['fatal']}\n"
                           f"详细日志：{layout.logs / 'import.log'}")
    # 分级：可选项（GitHub 上的表情包、语音、不兼容插件）失败只警告继续，
    # 否则网络一抖整个 import 步骤失败，后面的「登录 / 确认主人」永远不执行，
    # 表现为「正在安装」卡住、看起来像无法启动。核心项失败仍中断。
    rows = data.get("results", []) or []
    bad, optional_bad = import_results.classify(rows)
    if optional_bad:
        ctx.log("这些可选项没装好，不阻塞安装：" + "、".join(optional_bad))
        try:
            (layout.logs / "import-optional-warnings.txt").write_text(
                "\n".join(optional_bad) + "\n", encoding="utf-8")
        except OSError:
            pass
        ctx.log("网络恢复后可在后台补装，或在向导「更多能力」里重新开启对应开关。")
    if bad:
        raise InstallError("这几项没装好：" + "、".join(bad) + "。多半是网络抖了一下，点重试（装好的会跳过）")


def step_shortcut(ctx: Ctx) -> None:
    import shortcut
    shortcut.create_shortcut(ctx.layout.pythonw, f'"{ctx.layout.app / "main.py"}" --status --root "{ctx.root}"',
                             "启动 QQBotAI", ctx.layout.app / "web" / "img" / "icon.ico")


def step_login(ctx: Ctx) -> None:
    st = ctx.state
    if st.data.get("platform") == "official":
        if configs.is_unbound_owner(st.data.get("owner_qq")):
            ensure_astrbot(ctx)
            ctx.wait_for("official_bound")
        owner = st.data.get("owner_qq")
        if configs.is_unbound_owner(owner):
            raise InstallError("主人绑定尚未完成，请重试。")
        ctx._inst._set("login", "doing", "正在记住主人，保留现有 QQ 连接…")
        step_import(ctx, bind_only=True)
        ctx._inst._set("login", "doing", "主人已记住，正在确认 QQ 连接…")
        wait_official(ctx)
        return
    web = services.NapCatWeb(_urls(st)["napcat"], st.get_secret("napcat_webui_token"))
    while True:
        ensure_napcat(ctx)  # 换码时会把 NapCat 停掉，这里负责再拉起来
        if web.status() == "online":
            break
        ctx._inst._cancelled.wait(2)
    st.data["qq"] = web.login_uin() or st.data.get("qq")
    st.save()


def default_steps() -> list[Step]:
    return [
        Step("extract", "解压运行环境和程序", step_extract),
        Step("ports", "准备端口和密码", step_ports),
        Step("configs", "写入你的 key 和连接设置", step_configs),
        Step("account_bridge", "准备账号登录桥接（选了才执行）", step_account_bridge),
        Step("local_model", "自动下载并部署本地模型", step_local_model),
        Step("ai_router", "准备智能额度路由（开关打开才执行）", step_ai_router),
        Step("vision_handoff", "备好带图接管的本地看图模型（开关打开才执行）", step_vision_handoff),
        Step("llm_wire", "确认 AI 能收到消息（不装补丁插件）", step_llm_wire_check),
        Step("astrbot", "启动 AstrBot（她的大脑）", ensure_astrbot),
        Step("napcat", "启动 NapCat（登 QQ 用）", ensure_napcat),
        Step("import", "装上人设、插件、语音、记忆（表情包可选）", step_import),
        Step("shortcut", "在桌面放「启动 QQBotAI」", step_shortcut),
        Step("login", "连接 QQ 并确认主人", step_login),
    ]
