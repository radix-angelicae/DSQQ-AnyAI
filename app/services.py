"""拉起 / 结束 AstrBot 和 NapCat，读 NapCat 的登录状态和二维码。"""
import ctypes
import hashlib
import json
import os
import re
import shutil
import socket
import subprocess
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from ctypes import wintypes
from pathlib import Path

from store import State, file_lock, redact
import account_bridge as bridge
import local_model
import safe_logging
import vision_handoff

CREATE_NO_WINDOW = 0x08000000
CREATE_NEW_PROCESS_GROUP = 0x00000200


class StopPermissionError(RuntimeError):
    """进程仍在运行，但当前权限不足以结束它。"""


_k32 = ctypes.WinDLL("kernel32", use_last_error=True)
_k32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
_k32.OpenProcess.restype = wintypes.HANDLE
_k32.CloseHandle.argtypes = [wintypes.HANDLE]
_k32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
_k32.QueryFullProcessImageNameW.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.LPWSTR, ctypes.POINTER(wintypes.DWORD)]


def process_path(pid: int) -> Path | None:
    handle = _k32.OpenProcess(0x1000, False, pid)
    if not handle:
        if ctypes.get_last_error() == 87:  # 已退出
            return None
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        size = wintypes.DWORD(32768)
        buf = ctypes.create_unicode_buffer(size.value)
        if not _k32.QueryFullProcessImageNameW(handle, 0, buf, ctypes.byref(size)):
            raise ctypes.WinError(ctypes.get_last_error())
        return Path(buf.value)
    finally:
        _k32.CloseHandle(handle)


class _ProcessEntry(ctypes.Structure):
    _fields_ = [("size", wintypes.DWORD), ("usage", wintypes.DWORD), ("pid", wintypes.DWORD),
                ("heap", ctypes.c_size_t), ("module", wintypes.DWORD), ("threads", wintypes.DWORD),
                ("parent", wintypes.DWORD), ("priority", wintypes.LONG), ("flags", wintypes.DWORD),
                ("exe", wintypes.WCHAR * 260)]


_k32.CreateToolhelp32Snapshot.argtypes = [wintypes.DWORD, wintypes.DWORD]
_k32.CreateToolhelp32Snapshot.restype = wintypes.HANDLE
_k32.Process32FirstW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]
_k32.Process32NextW.argtypes = [wintypes.HANDLE, ctypes.POINTER(_ProcessEntry)]


def _process_command_line(pid: int) -> str:
    """读进程命令行，用来区分同一个 python.exe 起的 AstrBot 与 L3 网关。

    读不到就返回空串，调用方宁可跳过，也不能把网关误认成 AstrBot 或反过来。
    """
    try:
        ps = f'(Get-CimInstance Win32_Process -Filter "ProcessId={int(pid)}").CommandLine'
        r = subprocess.run(["powershell", "-NoProfile", "-Command", ps],
                           capture_output=True, text=True, encoding="oem",
                           errors="replace", timeout=2,
                           creationflags=CREATE_NO_WINDOW)
        return (r.stdout or "").strip()
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return ""


def _expected_exe(name: str, layout: "Layout") -> Path:
    return {"astrbot": layout.python, "router": layout.python,
            "napcat": layout.napcat / "node.exe",
            "bridge": layout.root / "bridge" / bridge.EXE_NAME}[name].resolve()


def pid_marker(layout: "Layout", name: str) -> Path:
    """本项目自己起的进程都留一个 PID 标记，用来区分同一个 python.exe 下的
    AstrBot 与 L3 网关，避免每 3 秒一次的状态轮询去逐个调 powershell 读命令行。

    网关进程另外也会写 ai_router/router.pid（独立启动时也要能被认出来），
    这里把它作为 router 的标记位置，services 不再重复写第二份。
    """
    if name == "router":
        return layout.root / "ai_router" / "router.pid"
    return layout.root / ".pids" / f"{name}.pid"


def write_pid_marker(layout: "Layout", name: str, pid: int) -> None:
    if name == "router":
        return  # 由 ai_router.py 自己写，内容就是它自己的 os.getpid()
    p = pid_marker(layout, name)
    try:
        p.parent.mkdir(parents=True, exist_ok=True)
        p.write_text(str(int(pid)), encoding="ascii")
    except OSError:
        pass  # 标记只是加速识别，写失败还有命令行兜底


def clear_pid_marker(layout: "Layout", name: str, pid: int | None = None) -> None:
    """确认进程已停后清标记，避免 PID 被系统复用时把新进程误归类。

    带 pid 时先比对内容：若新进程已经写了自己的 PID，说明标记已易主，别删。
    router 的标记由网关进程自己写，被 taskkill 强杀后来不及清理，这里兜底删。
    """
    p = pid_marker(layout, name)
    try:
        if pid is not None and p.read_text(encoding="ascii").strip() != str(int(pid)):
            return
        p.unlink()
    except (OSError, ValueError):
        pass


def find_processes(layout: "Layout") -> dict[str, list[int]]:
    """按完整可执行文件路径找回丢失的进程号，不按进程名结束用户自己的 Python / QQ。

    AstrBot 与 L3 网关都用内置 python.exe：优先读本项目自己写的 PID 标记
    （AstrBot / NapCat / 桥接在 _spawn_new 写，网关写 ai_router/router.pid），
    只有标记没命中的少数 python.exe 才回退到读命令行，且限制次数——状态页
    每 3 秒轮询一次，绝不能对每个 python 进程都起一次 powershell。
    """
    expected = {(layout.napcat / "node.exe").resolve(): "napcat",
                (layout.root / "bridge" / bridge.EXE_NAME).resolve(): "bridge",
                layout.python.resolve(): "python"}
    marked: dict[int, str] = {}
    for name in ("astrbot", "router", "napcat", "bridge"):
        try:
            raw = pid_marker(layout, name).read_text(encoding="ascii").strip()
            if raw.isdigit():
                marked[int(raw)] = name
        except OSError:
            pass
    found = {"astrbot": [], "napcat": [], "bridge": [], "router": []}
    parents = {}
    cmd_lookups = 0
    snapshot = _k32.CreateToolhelp32Snapshot(2, 0)
    if snapshot == ctypes.c_void_p(-1).value:
        raise ctypes.WinError(ctypes.get_last_error())
    try:
        entry = _ProcessEntry()
        entry.size = ctypes.sizeof(entry)
        more = _k32.Process32FirstW(snapshot, ctypes.byref(entry))
        while more:
            if entry.exe.lower() in ("python.exe", "node.exe", bridge.EXE_NAME.lower()):
                try:
                    path = process_path(entry.pid)
                    if path and path.resolve() in expected:
                        kind = expected[path.resolve()]
                        if kind == "python":
                            if entry.pid in marked:
                                kind = marked[entry.pid]
                            elif cmd_lookups < 4:
                                cmd_lookups += 1
                                cmd = _process_command_line(entry.pid).lower()
                                if "ai_router.py" in cmd:
                                    kind = "router"
                                elif "main.py" in cmd:
                                    kind = "astrbot"
                                else:
                                    kind = ""  # 读不到命令行：不猜，交给 recorded PID
                            else:
                                kind = ""
                        if kind:
                            found[kind].append(entry.pid)
                            parents[entry.pid] = entry.parent
                except OSError:
                    pass  # 其他用户的进程不可读；已记录的本程序 PID 会在 stop 中单独校验
            more = _k32.Process32NextW(snapshot, ctypes.byref(entry))
    finally:
        _k32.CloseHandle(snapshot)
    # 先结束 NapCat 的监督父进程，避免只停 worker 时被它重新拉起。
    for ids in found.values():
        members = set(ids)
        ids.sort(key=lambda pid: parents.get(pid) in members)
    return found


def _log(state, message: str) -> None:
    safe_logging.append_log(state.root / "logs" / "services.log", message,
                            secrets=safe_logging.secret_values(state), root=state.root)


class Layout:
    """安装目录里各部分的位置（和 build/build.py 组装的结构一致）。"""

    def __init__(self, root: Path):
        self.root = Path(root)
        self.runtime = self.root / "runtime" / "python"
        self.python = self.runtime / "python.exe"
        self.pythonw = self.runtime / "pythonw.exe"
        self.astrbot = self.root / "astrbot"
        self.astrbot_data = self.astrbot / "data"
        self.napcat = self.root / "napcat"
        self.napcat_work = self.root / "napcat-data"
        self.pack = self.root / "pack"
        self.app = self.root / "app"
        self.logs = self.root / "logs"
        # 自签 HTTPS 网关的证书：只额外信任这一张，不关全局 TLS 校验。
        self.gateway_ca = self.root / "astrbot" / "certs" / "gateway-ca.pem"


def _spawn(name: str, argv: list[str], cwd: Path, env_extra: dict, layout: Layout, state) -> int:
    state.root.mkdir(parents=True, exist_ok=True)
    with file_lock(state.root / "services.lock"):
        if State.load(state.root).data.get("services_stopped"):
            raise RuntimeError("服务已手动停止，请点「让她上线」。")
        existing = find_processes(layout).get(name, [])
        recorded = state.reload_pids().get(name)
        if not existing and recorded and is_running(recorded):
            try:
                if process_path(recorded) == _expected_exe(name, layout):
                    existing = [recorded]
            except OSError:
                pass
        if existing:
            if state.reload_pids().get(name) != existing[0]:
                state.data.setdefault("pids", {})[name] = existing[0]
                state.save()
            return existing[0]
        return _spawn_new(name, argv, cwd, env_extra, layout, state)


def _spawn_new(name: str, argv: list[str], cwd: Path, env_extra: dict, layout: Layout, state) -> int:
    proc = logged_process(name, argv, cwd, env_extra, layout, state)
    state.reload_pids()  # 别把另一个窗口刚起的进程从 state.json 里冲掉
    state.data.setdefault("pids", {})[name] = proc.pid
    state.save()
    write_pid_marker(layout, name, proc.pid)
    _log(state, f"启动 {name}：PID={proc.pid}")
    return proc.pid


def _start_capture(name: str, layout: Layout, state):
    temp_dir = layout.root / ".tmp"
    temp_dir.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="capture-", dir=temp_dir) as temp:
        ready = Path(temp) / "ready"
        reader = subprocess.Popen([str(layout.pythonw), str(Path(__file__).with_name("log_capture.py")),
                                   str(layout.root), str(state.root), name, str(ready)],
                                  stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                  creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
        deadline = time.monotonic() + 30
        while reader.poll() is None and not ready.exists() and time.monotonic() < deadline:
            time.sleep(0.025)
        if reader.poll() is not None or not ready.exists():
            reader.stdin.close()
            if reader.poll() is None:
                reader.kill()
            reader.wait(timeout=5)
            raise OSError("无法启动脱敏日志采集，请检查安装目录写入权限和内置 Python。")
        return reader


def logged_process(name: str, argv: list[str], cwd: Path, env_extra: dict, layout: Layout, state):
    reader = _start_capture(name, layout, state)
    try:
        proc = subprocess.Popen(argv, cwd=str(cwd), env={**os.environ, **env_extra}, stdin=subprocess.DEVNULL,
                                stdout=reader.stdin, stderr=subprocess.STDOUT,
                                creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP)
    except OSError:
        reader.stdin.close()
        reader.wait(timeout=5)
        raise
    reader.stdin.close()
    proc.log_reader = reader
    return proc


def start_astrbot(layout: Layout, state) -> int:
    env = {"ASTRBOT_ROOT": str(layout.astrbot), "PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}
    # 自签 HTTPS 网关：把抓到的那张证书交给 ssl.create_default_context()，
    # AstrBot 的 create_proxy_client 会用它 + certifi + 系统根证书库一起校验。
    # 只在用户勾了开关且证书文件确实存在时加，绝不写成全局 verify=False。
    if bool(state.data.get("ai_insecure_tls", False)) and layout.gateway_ca.is_file():
        env["SSL_CERT_FILE"] = str(layout.gateway_ca)
    return _spawn("astrbot", [str(layout.python), "main.py"], layout.astrbot, env,
                  layout, state)


def start_napcat(layout: Layout, state, quick_qq: str | None) -> int:
    argv = [str(layout.napcat / "node.exe"), str(layout.napcat / "index.js")]
    if quick_qq:
        argv += ["-q", str(quick_qq)]
    return _spawn("napcat", argv, layout.napcat, {"NAPCAT_WORKDIR": str(layout.napcat_work)}, layout, state)


def start_account_bridge(layout: Layout, state) -> int:
    """拉起本机桥接代理；config.yaml 与凭据由 step_account_bridge 先写好。

    走和 AstrBot / NapCat 同一套 logged_process + pids 记账，暂停聊天、卸载、
    改设置时由 stop_all 一并停掉，不会留下后台进程。
    """
    folder = layout.root / "bridge"
    exe = folder / bridge.EXE_NAME
    if not exe.is_file():
        raise FileNotFoundError(f"找不到内置桥接程序：{exe}")
    return _spawn("bridge", [str(exe)], folder, {"PYTHONUTF8": "1"}, layout, state)


def start_ai_router(layout: Layout, state) -> int:
    """启动 L3 智能额度路由网关。只在「让她上线」且开关打开时被调用。"""
    import ai_router
    cfg = ai_router.load_config(layout.root)
    port = ai_router.normalize_port(state.data.get("smart_quota_router", {}).get("port") or cfg["port"])
    script = layout.app / "ai_router.py"
    if not script.is_file():
        raise FileNotFoundError(f"找不到智能路由网关：{script}")
    argv = [str(layout.python), str(script), "--root", str(layout.root), "--port", str(port)]
    return _spawn("router", argv, layout.app,
                  {"PYTHONUTF8": "1", "PYTHONIOENCODING": "utf-8"}, layout, state)


def is_running(pid: int | None) -> bool:
    if not pid:
        return False
    handle = _k32.OpenProcess(0x1000, False, int(pid))
    if not handle:
        error = ctypes.get_last_error()
        if error == 87:  # 进程已退出。
            return False
        raise ctypes.WinError(error)
    try:
        code = ctypes.c_ulong()
        if not _k32.GetExitCodeProcess(handle, ctypes.byref(code)):
            raise ctypes.WinError(ctypes.get_last_error())
        return code.value == 259  # STILL_ACTIVE
    finally:
        _k32.CloseHandle(handle)


def can_terminate(pid: int) -> bool:
    handle = _k32.OpenProcess(1, False, pid)  # PROCESS_TERMINATE；只检查权限，不结束进程。
    if handle:
        _k32.CloseHandle(handle)
        return True
    error = ctypes.get_last_error()
    if error == 5:
        return False
    if error == 87:  # 进程在检查期间退出。
        return True
    raise ctypes.WinError(error)


def stop(state, name: str, *, layout: Layout | None = None) -> None:
    with file_lock(state.root / "services.lock"):
        layout = layout or Layout(state.root)
        expected = _expected_exe(name, layout)
        recorded = state.reload_pids().get(name)
        pids = find_processes(layout).get(name, [])
        if recorded and is_running(recorded) and process_path(recorded) == expected:
            if recorded not in pids:
                pids.append(recorded)
        failures = []
        for pid in pids:
            if not is_running(pid):
                continue
            if process_path(pid) != expected:
                continue
            try:
                r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                                   creationflags=CREATE_NO_WINDOW, timeout=15)
                detail = (r.stdout + r.stderr).decode("oem", errors="replace").strip()
                _log(state, f"停止 {name}：PID={pid}，返回码={r.returncode}，{detail}")
                deadline = time.monotonic() + 3
                while r.returncode == 0 and is_running(pid) and time.monotonic() < deadline:
                    time.sleep(0.05)
                if is_running(pid):
                    lower_detail = detail.lower()
                    denied = bool(r.returncode) and ("拒绝访问" in lower_detail or "access is denied" in lower_detail
                                                     or "access denied" in lower_detail or not can_terminate(pid))
                    failures.append((pid, f"{name} PID={pid} 未退出（返回码 {r.returncode}）", denied))
            except (OSError, subprocess.TimeoutExpired) as e:
                failures.append((pid, f"{name} PID={pid}：{e}", isinstance(e, PermissionError)))
        candidates = list(dict.fromkeys(find_processes(layout).get(name, []) + [pid for pid, _, _ in failures]))
        remaining, permission_denied = [], False
        for pid in candidates:
            try:
                if is_running(pid) and process_path(pid) == expected:
                    remaining.append(pid)
            except PermissionError:
                remaining.append(pid)
                permission_denied = True
        if remaining:
            state.data.setdefault("pids", {})[name] = remaining[0]
            state.save()
            unresolved = [(msg, denied) for pid, msg, denied in failures if pid in remaining]
            permission_denied = permission_denied or any(denied for _, denied in unresolved)
            message = "；".join(msg for msg, _ in unresolved) or f"{name} 仍在运行：PID={remaining}"
            _log(state, "停止失败：" + message)
            error_type = StopPermissionError if permission_denied else RuntimeError
            raise error_type(message + "。请查看 logs/services.log 后重试。")
        state.data.get("pids", {}).pop(name, None)
        state.save()
        clear_pid_marker(layout, name, pid=recorded)  # 避免 PID 被系统复用后把新进程误归类
        _log(state, f"已确认 {name} 停止")


def stop_local_model_process(pid: int, exe: str) -> bool:
    """只结束本项目自己起、且路径仍匹配的 ollama serve。

    用户托盘里的 Ollama 不在 state 记录里，从不会被碰；PID 被系统复用时
    路径核验也会拦住，不会误杀别的程序。返回是否确认已结束。
    """
    try:
        pid = int(pid)
        if not is_running(pid):
            return True
        actual = process_path(pid)
        if actual is None:
            return True
        expected = Path(exe).resolve() if exe else None
        if expected is None or actual.resolve() != expected:
            return False  # 路径不符，绝不 taskkill
        r = subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True,
                           creationflags=CREATE_NO_WINDOW, timeout=15)
        return r.returncode == 0
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return False


def stop_all(state) -> None:
    with file_lock(state.root / "services.lock"):
        state.data["services_stopped"] = True
        state.save(force=("services_stopped",))
    errors = []
    permission_denied = False
    # 顺序：先停 NapCat / AstrBot，再停网关，最后停桥接，避免半途掐断正在飞的请求。
    for name in ("napcat", "astrbot", "router", "bridge"):
        try:
            stop(state, name)
        except (OSError, RuntimeError) as e:
            errors.append(str(e))
            if isinstance(e, (PermissionError, StopPermissionError)):
                permission_denied = True
                _log(state, f"停止失败：{name} 权限不足（访问被拒绝）")
    # 暂停聊天 / 重新连接 / 改设置 / 卸载都会经过这里：顺手把本地模型从显存卸载，
    # 并停掉本项目自己起的 Ollama 服务，打游戏时不再占显卡。失败不影响暂停结果。
    try:
        res = local_model.release_runtime(
            state, kill=stop_local_model_process,
            log=lambda m: _log(state, "本地模型：" + m))
        if not res.get("skipped"):
            _log(state, f"本地模型暂停完成：{res['hint']}")
    except Exception as e:  # 释放失败不该让「暂停」变成失败
        _log(state, f"释放本地模型时出错（不影响暂停）：{type(e).__name__}: {e}")
    # 带图按需接管：另一套本地视觉权重也要卸载，并只停本项目自己起的 Ollama。
    # 纯文字聊天时它根本没被加载，这一步只是幂等收尾，用户托盘里的服务不碰。
    try:
        vcfg = vision_handoff.config_from_state(state.data)
        if vcfg.get("enable"):
            vr = vision_handoff.release(
                state.root, vcfg, kill=stop_local_model_process,
                log=lambda m: _log(state, "看图模型：" + m))
            _log(state, f"看图模型暂停完成：卸载={vr['unloaded']} 停服务={vr['terminated']}")
    except Exception as e:
        _log(state, f"释放看图模型时出错（不影响暂停）：{type(e).__name__}: {e}")
    if errors:
        raise (StopPermissionError if permission_denied else RuntimeError)("；".join(errors))


def elevated_stop(root: Path) -> None:
    """让 Windows 请求管理员授权，提升后重新按安装目录核验进程。"""
    layout = Layout(root)
    args = subprocess.list2cmdline([str(Path(__file__).with_name("main.py")), "--stop-elevated", "--root", str(root)])
    env = {**os.environ, "QQBOTAI_STOP_PYTHON": str(layout.pythonw), "QQBOTAI_STOP_ARGS": args}
    script = ("$ErrorActionPreference='Stop'; try { "
              "$p=Start-Process -FilePath $env:QQBOTAI_STOP_PYTHON -ArgumentList $env:QQBOTAI_STOP_ARGS "
              "-Verb RunAs -WindowStyle Hidden -PassThru -Wait -ErrorAction Stop; exit $p.ExitCode "
              "} catch { if ($_.Exception.NativeErrorCode -eq 1223) { exit 1223 }; exit 1 }")
    try:
        result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", script],
                                env=env, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                                creationflags=CREATE_NO_WINDOW)
    except OSError as e:
        raise RuntimeError("无法请求管理员授权，请关闭当前启动窗口，以管理员身份打开桌面快捷方式后重试。") from e
    if result.returncode:
        raise RuntimeError("未获得管理员授权或停止失败。请关闭当前启动窗口，以管理员身份打开桌面快捷方式后重试；详情见 logs/services.log。")


def allow_start(state) -> None:
    with file_lock(state.root / "services.lock"):
        if State.load(state.root).data.get("uninstalling"):
            raise RuntimeError("正在卸载，无法启动。")
        state.data["services_stopped"] = False
        state.save(force=("services_stopped",))


def clear_qq_login(layout: Layout, state) -> None:
    """停止本安装的 QQ 服务并忘记账号，保留 QQ 客户端共享登录和聊天数据。"""
    stop(state, "napcat")
    state.data.pop("qq", None)
    state.save()
    # 旧版目录可能被用户迁移为 junction，不能穿过链接清理另一安装的数据。
    if layout.napcat_work.resolve() != layout.napcat_work.absolute():
        return
    cache = layout.napcat_work / "cache"
    if cache.exists() and cache.resolve() == cache.absolute():
        shutil.rmtree(cache)
    cfg = layout.napcat_work / "config"
    if cfg.resolve() == cfg.absolute():
        for path in list(cfg.glob("napcat_*.json")) + list(cfg.glob("onebot11_*.json")):
            path.unlink(missing_ok=True)


def _is_loopback_url(url: str) -> bool:
    try:
        host = (urllib.parse.urlsplit(url).hostname or "").lower()
    except ValueError:
        return False
    return host in ("127.0.0.1", "localhost", "::1") or host.startswith("127.")


def loopback_opener():
    """回环地址专用 opener：无视系统代理 / HTTP_PROXY，避免本机 dashboard 被代理劫走。"""
    return urllib.request.build_opener(urllib.request.ProxyHandler({})).open


def _tcp_ready(url: str, timeout: float = 1.0) -> bool:
    """端口已经在监听就算服务起来了（用于 HTTP 探测被代理 / 登录页挡住时兜底）。"""
    if not _is_loopback_url(url):
        return False
    u = urllib.parse.urlsplit(url)
    port = u.port or (443 if u.scheme == "https" else 80)
    try:
        with socket.create_connection((u.hostname, port), timeout=timeout):
            return True
    except (OSError, ValueError, TypeError):
        return False


def wait_http(url: str, timeout_s: float, opener=urllib.request.urlopen, interval: float = 1.0,
              alive=None, tcp_fallback: bool = False) -> bool:
    """等到这个地址有 HTTP 响应（哪怕是 4xx）就算服务起来了。

    默认 opener 且目标是回环地址时，自动改成不走代理的 opener：Windows 上
    开着系统代理 / 构建脚本残留 HTTP_PROXY 时，urllib 会把 127.0.0.1 的
    dashboard 也发给代理，明明 AstrBot 已经起来却一直探不到，UI 假报启动失败。
    tcp_fallback=True 时，HTTP 探测失败但回环端口已监听、进程还活着，也判成功。
    """
    effective = loopback_opener() if (opener is urllib.request.urlopen
                                     and _is_loopback_url(url)) else opener
    deadline = time.monotonic() + timeout_s
    while True:
        try:
            with effective(url, timeout=5):
                return True
        except urllib.error.HTTPError:
            return True
        except (urllib.error.URLError, OSError):
            if tcp_fallback and _is_loopback_url(url) and _tcp_ready(url):
                return True
        if (alive is not None and not alive()) or time.monotonic() >= deadline:
            return False
        time.sleep(interval)


class NapCatWeb:
    """NapCat WebUI 接口（只用登录相关的几个）。返回格式 {code: 0|-1, data, message}，HTTP 都是 200。"""

    def __init__(self, base_url: str, token: str, opener=urllib.request.urlopen):
        self.base = base_url.rstrip("/") + "/api"
        self.token = token
        self.opener = opener
        self.credential = None
        self.last_error = ""

    def _post(self, path: str, body: dict | None = None, auth: bool = True) -> dict:
        req = urllib.request.Request(self.base + path, data=json.dumps(body or {}).encode(), method="POST")
        req.add_header("Content-Type", "application/json")
        if auth:
            req.add_header("Authorization", f"Bearer {self.credential}")
        with self.opener(req, timeout=10) as r:
            return json.loads(r.read() or b"{}")

    def login(self) -> None:
        r = self._post("/auth/login", {"hash": hashlib.sha256((self.token + ".napcat").encode()).hexdigest()},
                       auth=False)
        if r.get("code") != 0:
            raise RuntimeError(f"NapCat WebUI 登录失败：{r.get('message')}")
        self.credential = r["data"]["Credential"]

    def call(self, path: str, body: dict | None = None):
        if not self.credential:
            self.login()
        r = self._post(path, body)
        if r.get("code") != 0 and "Unauthorized" in str(r.get("message")):
            # 凭证一小时过期，重新登录一次
            self.login()
            r = self._post(path, body)
        if r.get("code") != 0:
            raise RuntimeError(str(r.get("message")))
        return r.get("data")

    def status(self) -> str:
        """starting / need_scan / scanned / online / offline / error；出错原因留在 self.last_error"""
        try:
            d = self.call("/QQLogin/CheckLoginStatus") or {}
        except (urllib.error.URLError, OSError, RuntimeError, ValueError):
            return "starting"
        self.last_error = str(d.get("loginError") or "")
        if d.get("isLogin"):
            return "online"
        if d.get("isOffline"):
            return "offline"
        if d.get("loginPhase") == "qrcode_scanned":
            return "scanned"
        if d.get("loginError") and ("过期" in self.last_error or "失效" in self.last_error):
            return "error"
        if d.get("qrcodeurl"):
            return "need_scan"
        if d.get("loginError"):
            return "error"
        return "starting"

    def refresh_qr(self) -> None:
        self.call("/QQLogin/RefreshQRcode")

    def login_uin(self) -> str | None:
        try:
            uin = (self.call("/QQLogin/GetQQLoginInfo") or {}).get("uin")
        except Exception:
            return None
        return str(uin) if uin else None


def qrcode_png(layout: Layout) -> bytes | None:
    path = layout.napcat_work / "cache" / "qrcode.png"
    try:
        return path.read_bytes()
    except OSError:
        return None
