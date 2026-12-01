"""维护者用：组装并打出 dist/ 下的 QQBotAI exe（版本号统一见 app/version.py）。需要联网、Windows。

    python build/build.py [--skip-download] [--out dist] [--proxy URL] [--no-proxy] [--name 文件名.exe]

GitHub / python.org 等海外资源下载默认走本机代理 http://127.0.0.1:10808。
可用环境变量 DSQQ_PROXY 或 --proxy 覆盖；--no-proxy 直连。
国内 PyPI 镜像（阿里云 / 清华）直连，不再绕代理：本地代理掐断 HTTPS 分块响应会报
IncompleteRead；pip 额外带 --retries 10 / --timeout 60 并在整条命令外层自动换源重试 3 次。
确实需要 pip 也走代理时设 DSQQ_PIP_PROXY。
三个大资源会存进 downloads/，已存在就跳过（断网重跑 / 手动放包都支持）。
"""
import argparse
import hashlib
import json
import os
import shutil
import stat
import subprocess
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

if sys.version_info < (3, 11):
    raise SystemExit("需要 Python 3.11 或更高版本来运行构建脚本。打包进 exe 的运行时仍是 3.12.10，不受影响。")

PYTHON = "3.12.10"

# 构建机允许用 3.11：下面几个是 Python 3.12 才加入的 API，用不依赖版本的等价写法替掉。
# 打包进 exe 的运行时是上面的 3.12.10，app/ 内部仍可直接使用原生 is_junction()。
REPARSE_POINT = 0x400  # FILE_ATTRIBUTE_REPARSE_POINT
_WIN_RESERVED = {"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"} | {
    f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10)
}


def is_link(p: Path) -> bool:
    """symlink / junction / reparse point 统一判断，3.11 与 3.12+ 都能跑。"""
    if p.is_symlink():
        return True
    junction = getattr(p, "is_junction", None)
    if junction is not None:
        return bool(junction())
    try:
        return bool(getattr(p.lstat(), "st_file_attributes", 0) & REPARSE_POINT)
    except OSError:
        return False


def is_reserved(name: str) -> bool:
    """Windows 设备名（含 CON.txt、尾部空格等形式）判断，替代 3.12 的 PurePath.is_reserved()。"""
    return name.split(".")[0].rstrip(" ").upper() in _WIN_RESERVED
ASTRBOT = "4.29.3"
NAPCAT = "v4.18.41"
PYPI = "https://mirrors.aliyun.com/pypi/simple/"
# pip 装 AstrBot 依赖时的镜像顺序：国内直连优先，连续断流就换源重试。
# 最后一档 pypi.org 只在有代理时才试（--no-proxy 时必连不上，别浪费一次重试）。
PYPI_MIRRORS = [
    PYPI,
    "https://pypi.tuna.tsinghua.edu.cn/simple/",
    "https://pypi.org/simple/",
]
# 国内 PyPI 镜像本来就该直连；加进 NO_PROXY 后，pip 不再被 10808 代理多转一跳。
# 本地代理对 HTTPS chunked 响应的转发偶尔会掐断（IncompleteRead），这是之前构建挂掉的根因。
NO_PROXY_HOSTS = "127.0.0.1,localhost,::1,.local,mirrors.aliyun.com,pypi.tuna.tsinghua.edu.cn"
DEFAULT_PROXY = "http://127.0.0.1:10808"
URLS = {
    "python.zip": f"https://www.python.org/ftp/python/{PYTHON}/python-{PYTHON}-embed-amd64.zip",
    "get-pip.py": "https://bootstrap.pypa.io/get-pip.py",
    "7zr.exe": "https://www.7-zip.org/a/7zr.exe",
    "lzma.7z": "https://www.7-zip.org/a/lzma2501.7z",
}
# 按名字存进 downloads/。每个资源给多个来源，按顺序尝试；上游删库时还有归档镜像兜底。
BIG_ASSETS = {
    "astrbot-src.zip": [
        f"https://codeload.github.com/AstrBotDevs/AstrBot/zip/refs/tags/v{ASTRBOT}",
        f"https://github.com/AstrBotDevs/AstrBot/archive/refs/tags/v{ASTRBOT}.zip",
    ],
    "astrbot.zip": [
        f"https://github.com/AstrBotDevs/AstrBot/releases/download/v{ASTRBOT}/AstrBot-v{ASTRBOT}-dashboard.zip",
        f"https://gh-proxy.com/https://github.com/AstrBotDevs/AstrBot/releases/download/v{ASTRBOT}/AstrBot-v{ASTRBOT}-dashboard.zip",
    ],
    "napcat-node.zip": [
        f"https://github.com/NapNeko/NapCatQQ/releases/download/{NAPCAT}/NapCat.Shell.Windows.Node.zip",
        f"https://gh-proxy.com/https://github.com/NapNeko/NapCatQQ/releases/download/{NAPCAT}/NapCat.Shell.Windows.Node.zip",
        f"https://github.com/XingYunStar/NapCatQQ/releases/download/{NAPCAT}/NapCat.Shell.Windows.Node.zip",
        # 上游清库后的归档回退：v4.18.42 比原版新，脚本会打印醒目提示。
        "https://github.com/XingYunStar/NapCatQQ/releases/download/v4.18.42/NapCat.Shell.Windows.Node.zip",
    ],
}
# 资料里记录的 v4.18.41 官方 Windows Node 包摘要；来源不放心时会自动换下一个候选。
NAPCAT_SHA256 = "51fbb10e7bcd56b0c2a6de86c37811e7518330e48a137ac689ab1e4d8627d3f0"

ROOT = Path(__file__).resolve().parents[1]
HERE = Path(__file__).resolve().parent
WORK = ROOT / ".tmp" / "build"
DOWNLOADS = ROOT / "downloads"
sys.path.insert(0, str(ROOT / "app"))
import version as app_version  # noqa: E402  版本号单一来源

# 账号登录的可选资源：CLIProxyAPI 的 Windows amd64 zip。上游资产名随版本变化，
# 不硬编码 URL；维护者手动放进 downloads/ 或用 --cliproxapi-url / 环境变量指定。
BRIDGE_ZIP = "cliproxapi.zip"
BRIDGE_URL_ENV = "DSQQ_CLIPROXYAPI_URL"
BRIDGE_MARKER = "available.txt"


def sfx_config_text() -> str:
    return (HERE / "sfx_config.txt").read_text(encoding="utf-8")


def scan_for_secrets(root: Path, needles: list[str]) -> list[Path]:
    """返回含任一敏感串的 JSON 文件及其备份。"""
    needles = [n for n in needles if n]
    return sorted(p for p in Path(root).rglob("*") if p.is_file() and p.name.endswith((".json", ".json.bak"))
                  if any(n in p.read_text(encoding="utf-8", errors="ignore") for n in needles))


def apply_proxy(proxy: str | None) -> str:
    """让 urllib / Git 上的海外资源下载统一走指定端口；本机服务与国内 PyPI 镜像直连。

    注意：pip 不再由 pip_proxy_args() 显式塞 --proxy，而是读这里的环境变量。
    NO_PROXY 命中阿里云 / 清华镜像就直连，换到 pypi.org 时仍自动走代理。
    """
    if not proxy:
        for key in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
            os.environ.pop(key, None)
        os.environ["NO_PROXY"] = NO_PROXY_HOSTS
        os.environ["no_proxy"] = NO_PROXY_HOSTS
        os.environ.pop("DSQQ_PROXY", None)
        urllib.request.install_opener(urllib.request.build_opener(urllib.request.ProxyHandler({})))
        return "直连（--no-proxy）"
    os.environ.update({
        "HTTP_PROXY": proxy, "HTTPS_PROXY": proxy, "ALL_PROXY": proxy,
        "http_proxy": proxy, "https_proxy": proxy, "all_proxy": proxy,
        "NO_PROXY": NO_PROXY_HOSTS,
        "no_proxy": NO_PROXY_HOSTS,
        "DSQQ_PROXY": proxy,
    })
    handler = urllib.request.ProxyHandler({"http": proxy, "https": proxy})
    urllib.request.install_opener(urllib.request.build_opener(handler))
    return proxy


def fetch(url: str, dest: Path, retries: int = 3) -> None:
    """带进度和重试的下载；写临时文件，完整落盘后才替换。"""
    tmp = dest.with_name(dest.name + ".part")
    last = None
    for attempt in range(1, retries + 1):
        try:
            req = urllib.request.Request(url, headers={"User-Agent": app_version.BUILD_UA})
            with urllib.request.urlopen(req, timeout=180) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                got = 0
                while True:
                    chunk = r.read(1 << 20)
                    if not chunk:
                        break
                    f.write(chunk)
                    got += len(chunk)
                    if total:
                        print(f"\r    {got / 1048576:.1f} / {total / 1048576:.1f} MB", end="", flush=True)
            print()
            if got < 1024:
                raise OSError(f"只收到 {got} 字节，不像完整资源")
            tmp.replace(dest)
            return
        except (urllib.error.URLError, OSError, TimeoutError) as e:
            last = e
            tmp.unlink(missing_ok=True)
            print(f"    第 {attempt}/{retries} 次失败：{e}", flush=True)
            time.sleep(2)
    raise RuntimeError(f"下载失败：{url}\n最后一次错误：{last}")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


PLACEHOLDER_MIN_BYTES = 4096  # 真包都是几十 MB；空 zip / 极小文件一律视为占位


def is_placeholder(path: Path) -> bool:
    """空 zip 占位（方便手动替换用）：文件不存在、极小、不是 zip 或 zip 里没有文件条目。"""
    try:
        if not path.is_file() or path.stat().st_size < PLACEHOLDER_MIN_BYTES:
            return True
        with zipfile.ZipFile(path) as z:
            return not any(not i.is_dir() for i in z.infolist())
    except (OSError, zipfile.BadZipFile):
        return True


def download_big(skip: bool) -> None:
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    for name, urls in BIG_ASSETS.items():
        dest = DOWNLOADS / name
        placeholder = dest.is_file() and is_placeholder(dest)
        if dest.is_file() and not placeholder:
            print(f"  {name} 已存在（{dest.stat().st_size / 1048576:.1f} MB），跳过下载")
            continue
        if placeholder and dest.is_file():
            print(f"  ⚠ {name} 是空占位文件：{dest}", flush=True)
            print("    直接把你自己的包覆盖到这个路径即可；脚本检测到真包会自动跳过下载。", flush=True)
            if skip:
                raise SystemExit(
                    f"{name} 还是空占位文件，但用了 --skip-download。\n"
                    f"请先把真正的 {name} 覆盖到 {dest}，或去掉 --skip-download 让脚本自动下载。")
            print("    这次先按自动下载处理（会覆盖占位文件）…", flush=True)
            dest.unlink(missing_ok=True)
        if skip:
            raise SystemExit(f"缺少 {dest}，但用了 --skip-download。请先手动把 {name} 放进 downloads/，或去掉该参数让脚本自动下载。")
        print(f"下载 {name}")
        done = False
        for url in urls:
            fallback = "v4.18.42" in url
            try:
                print("  来源：" + url)
                fetch(url, dest)
            except RuntimeError as e:
                print(f"  换下一个来源：{e}")
                continue
            if not zipfile.is_zipfile(dest):
                print("  不是有效的 zip，换下一个来源")
                dest.unlink(missing_ok=True)
                continue
            if name == "napcat-node.zip" and not fallback:
                digest = sha256(dest)
                if digest.lower() != NAPCAT_SHA256.lower():
                    print("  ⚠ 校验值与记录的 v4.18.41 官方包不一致，换下一个来源")
                    dest.unlink(missing_ok=True)
                    continue
                print("  sha256 校验通过")
            if fallback:
                print("  ⚠⚠ 使用了归档镜像的 NapCat v4.18.42（原项目锁定 v4.18.41）。", flush=True)
                print("  ⚠⚠ 版本不同，QQ 兼容性未经本项目验证；如能用 v4.18.41 请手动替换 downloads/napcat-node.zip 后重跑。", flush=True)
            done = True
            break
        if not done:
            raise SystemExit(
                f"{name} 的所有来源都失败了。\n"
                f"请手动下载后放到 {dest}，再重新运行一键构建（已下好的不会重下）。\n"
                f"候选地址：\n  " + "\n  ".join(urls))


def download(dl: Path, skip: bool) -> None:
    dl.mkdir(parents=True, exist_ok=True)
    for name, url in URLS.items():
        if (dl / name).exists():
            continue
        if skip:
            raise SystemExit(f"--skip-download 需要小工具文件也已就位：缺少 {dl / name}。\n"
                             f"请去掉该参数让脚本自动下载，或把缺少的文件放进 {dl}。")
        print("下载", url)
        fetch(url, dl / name)
    download_big(skip)
    for name in BIG_ASSETS:
        path = DOWNLOADS / name
        if not zipfile.is_zipfile(path):
            raise SystemExit(f"{path} 不是有效 zip，请删除后重跑；或手动放入正确的 {name}。")


def download_bridge(skip: bool, url: str | None = None) -> None:
    """账号登录桥接是**可选资源**：没有它也能构建，只是三家账号登录安装时会提示缺程序。

    上游 Release 资产名随版本变化且可能删库，所以不写死下载地址：
      1. downloads/cliproxapi.zip 已有真 zip → 直接用；
      2. 否则用 --cliproxapi-url / DSQQ_CLIPROXYAPI_URL 下载；
      3. 都没有 → 打警告继续，绝不阻断主构建（也不会把体积变大）。
    """
    DOWNLOADS.mkdir(parents=True, exist_ok=True)
    dest = DOWNLOADS / BRIDGE_ZIP
    if dest.is_file() and not is_placeholder(dest):
        print(f"  {BRIDGE_ZIP} 已存在（{dest.stat().st_size / 1048576:.1f} MB），账号登录桥接会随包分发")
        return
    url = url or os.environ.get(BRIDGE_URL_ENV)
    if url and not skip:
        print(f"下载账号登录桥接：{url}")
        try:
            fetch(url, dest)
        except RuntimeError as e:
            print(f"  ⚠ 桥接下载失败（不阻断构建）：{e}")
            dest.unlink(missing_ok=True)
        else:
            if zipfile.is_zipfile(dest):
                return
            print("  ⚠ 下载到的不是有效 zip，已丢弃")
            dest.unlink(missing_ok=True)
    print("  ⚠ 本次不内置账号登录桥接：向导里三家账号登录仍可选，但安装时会提示缺少 bridge/cli-proxy-api.exe。")
    print(f"    要内置：把 CLIProxyAPI 的 Windows amd64 zip 改名 {BRIDGE_ZIP} 放到 {DOWNLOADS}/，")
    print(f"    或用 --cliproxapi-url URL / 环境变量 {BRIDGE_URL_ENV} 让构建脚本代下，再重跑一键构建。")


def install_bridge(stage: Path) -> bool:
    """把桥接 zip 里的 cli-proxy-api.exe 平铺进 stage/bridge/，并写可用标记。

    返回是否成功内置。失败只警告，不影响其它组件的组装。
    """
    src = DOWNLOADS / BRIDGE_ZIP
    dest = stage / "bridge"
    if dest.exists():
        shutil.rmtree(dest, ignore_errors=True)
    if not (src.is_file() and zipfile.is_zipfile(src)):
        return False
    tmp = WORK / "bridge-extract"
    shutil.rmtree(tmp, ignore_errors=True)
    try:
        unzip(src, tmp)
    except (OSError, ValueError, zipfile.BadZipFile, RuntimeError) as e:
        print(f"  ⚠ 解压桥接包失败（不阻断构建）：{e}")
        return False
    exe = next((p for p in tmp.rglob("*.exe") if p.name.lower() == "cli-proxy-api.exe"), None)
    if exe is None:
        print("  ⚠ 桥接包里没找到 cli-proxy-api.exe（不阻断构建）")
        return False
    dest.mkdir(parents=True, exist_ok=True)
    shutil.copy2(exe, dest / "cli-proxy-api.exe")
    for p in tmp.rglob("*"):
        if p.is_file() and p.name.lower() in ("license", "license.md", "license.txt", "readme.md"):
            shutil.copy2(p, dest / p.name)
    (dest / BRIDGE_MARKER).write_text(
        "本包内置 CLIProxyAPI（MIT）作为账号登录的本机桥接；凭据由安装器写入 bridge/auth/。\n"
        "上游：https://github.com/router-for-me/CLIProxyAPI\n"
        "第三方 OAuth 桥接可能违反厂商服务条款，仅供个人合法学习与自用测试。\n",
        encoding="utf-8")
    print(f"  已内置账号登录桥接：{dest / 'cli-proxy-api.exe'}")
    return True


def unzip(src: Path, dest: Path) -> None:
    """解压；压缩包只有一个顶层目录时去掉这一层。"""
    dest = Path(dest).absolute()
    if is_link(dest):
        raise ValueError(f"解压目录不能是链接：{dest}")
    base = dest.resolve()
    with zipfile.ZipFile(src) as z:
        entries = []
        for info in z.infolist():
            name = info.filename.replace("\\", "/")
            parts = name.rstrip("/").split("/")
            mode = stat.S_IFMT(info.external_attr >> 16)
            if (info.orig_filename != info.filename or name.startswith("/")
                    or any(p in ("", ".", "..") or p.endswith((".", " "))
                           or is_reserved(p)
                           or any(ord(c) < 32 or c in ':<>"|?*' for c in p) for p in parts)
                    or mode not in (0, stat.S_IFREG, stat.S_IFDIR)
                    or info.external_attr & REPARSE_POINT):
                raise ValueError(f"压缩包包含不安全路径或链接：{info.filename}")
            entries.append((info, parts, name.endswith("/")))
        tops = {parts[0] for _, parts, _ in entries}
        strip = len(tops) == 1 and all(len(parts) > 1 or is_dir for _, parts, is_dir in entries)
        targets = []
        for info, parts, is_dir in entries:
            parts = parts[1:] if strip else parts
            out = dest
            for part in parts:
                out /= part
                if is_link(out):
                    raise ValueError(f"解压路径包含链接：{out}")
            if (not out.resolve().is_relative_to(base)
                    or out.is_file() and out.stat().st_nlink > 1):
                raise ValueError(f"解压路径越界或为硬链接：{out}")
            if parts and not is_dir:
                targets.append((info, out))
        # 所有条目通过校验后才开始写入，不能让排在后面的恶意条目留下半份产物。
        for info, out in targets:
            if (is_link(out) or not out.resolve().is_relative_to(base)
                    or out.is_file() and out.stat().st_nlink > 1):
                raise ValueError(f"解压路径发生变化：{out}")
            out.parent.mkdir(parents=True, exist_ok=True)
            with z.open(info) as s, open(out, "wb") as d:
                shutil.copyfileobj(s, d)


def normalize_dashboard(dist: Path) -> None:
    """有的 dashboard 包里还套了一层 dist/，把内容提到 AstrBot 期望的位置。"""
    if (dist / "index.html").is_file():
        return
    inner = dist / "dist"
    if (inner / "index.html").is_file():
        for p in inner.iterdir():
            shutil.move(str(p), str(dist / p.name))
        inner.rmdir()


def run(argv: list, **kw) -> None:
    print(">", " ".join(map(str, argv)))
    subprocess.run([str(a) for a in argv], check=True, **kw)


def pip_proxy_args() -> list[str]:
    """pip 的稳定性参数，**不再显式加 --proxy**。

    之前构建把 `--proxy http://127.0.0.1:10808` 硬塞给 pip，国内阿里云镜像
    也要绕本地代理一跳；代理掐断 HTTPS 分块响应时报
    `IncompleteRead(25000 bytes read, 177 more expected)`，整条 pip 命令失败。
    现在让 pip 读 HTTP_PROXY/HTTPS_PROXY + NO_PROXY：国内镜像命中 NO_PROXY 直连，
    真换到 pypi.org 这类海外源时仍自动走 10808。
    确实需要强制 pip 走代理时，设环境变量 DSQQ_PIP_PROXY。
    """
    args = ["--retries", "10", "--timeout", "60"]
    force = os.environ.get("DSQQ_PIP_PROXY", "").strip()
    if force:
        args += ["--proxy", force]
    return args


def pypi_mirrors() -> list[str]:
    """--no-proxy 时不要用 pypi.org（没代理必然连不上，白白浪费一次重试）。"""
    if os.environ.get("DSQQ_PROXY"):
        return list(PYPI_MIRRORS)
    return [m for m in PYPI_MIRRORS if "pypi.org" not in m]


PIP_INSTALL_ATTEMPTS = 3


def pip_install(py: Path, req: Path, *, attempts: int = PIP_INSTALL_ATTEMPTS,
                sleep=time.sleep) -> None:
    """装 requirements；连接被掐断时换镜像自动重试，不用人手点「重新运行」。

    pip 的 `--retries` 只管单个包下载，整条命令仍会因一次 IncompleteRead 退出；
    这里在外面再兜三层，已下载完的 wheel 由 pip 缓存复用，重跑只补断掉的那个。
    """
    mirrors = pypi_mirrors()
    last = None
    for i in range(1, attempts + 1):
        index = mirrors[(i - 1) % len(mirrors)]
        cmd = [py, "-m", "pip", "install", "-i", index, *pip_proxy_args(),
               "-r", req, "--no-warn-script-location"]
        if i > 1:
            print(f"\n  pip 第 {i - 1} 次被中断（连接多半被代理掐断），换 {index} 重试…", flush=True)
        try:
            run(cmd)
            return
        except subprocess.CalledProcessError as e:
            last = e
            if i < attempts:
                sleep(3)
    raise RuntimeError(
        f"pip 装依赖连续 {attempts} 次失败（已自动轮换镜像重试）。\n"
        "  · 国内镜像一般直连最快，可试 --no-proxy；\n"
        "  · 若你的网络必须走代理才能出网，设 DSQQ_PIP_PROXY=http://127.0.0.1:10808 再重试；\n"
        "  · 详细错误见上面 pip 的输出，stage 会在下次构建时自动重建，已缓存的 wheel 不用重下。"
    ) from last


def stage_python(dl: Path, py_dir: Path) -> None:
    unzip(dl / "python.zip", py_dir)
    pth = next(py_dir.glob("python3*._pth"))
    lines = [l for l in pth.read_text(encoding="utf-8").splitlines() if l.strip() != "#import site"]
    # ._pth 模式下脚本所在目录不进 sys.path，AstrBot 的 main.py 要 import 同级模块
    pth.write_text("\n".join(lines + ["Lib\\site-packages", "..\\..\\astrbot", "import site"]) + "\n",
                   encoding="utf-8")
    # ._pth 也让 pip 的隔离构建环境找不到 setuptools；用户机器上 AstrBot 装插件依赖同样会撞上，所以写进 site 级 pip.ini
    # pip 对 no-* 选项的配置值是反的：false 才是「关掉隔离」
    (py_dir / "pip.ini").write_text("[global]\nno-build-isolation = false\n", encoding="utf-8")
    run([py_dir / "python.exe", dl / "get-pip.py", "-i", PYPI, "--no-warn-script-location", "setuptools", "wheel"])


# 这一路排查「AI 收不到 user 信息」时临时加过的运行时补丁插件。
# 修复已经全部落到 configs.py / pack.json 的配置源头，默认安装不再带任何
# 补丁插件。构建时硬校验，防止以后又被误放回 pack/plugins/。
BANNED_PATCH_PLUGINS = {
    "astrbot_plugin_dafeiyu_wirefix",
    "astrbot_plugin_dafeiyu_flatten",
    "astrbot_plugin_dafeiyu_inbound",
    "astrbot_plugin_dafeiyu_ownerfix",
}


def assemble(stage: Path, dl: Path) -> None:
    import services
    layout = services.Layout(stage)
    found = [p.name for p in (ROOT / "vendor" / "dafeiyu-config-pack" / "plugins").iterdir()
             if p.is_dir() and p.name in BANNED_PATCH_PLUGINS]
    if found:
        raise RuntimeError("默认安装不应包含补丁插件：" + "、".join(found) +
                           "。修复请在 configs.py / pack.json 源头完成。")
    stage_python(dl, layout.python.parent)
    unzip(DOWNLOADS / "astrbot-src.zip", layout.astrbot)
    unzip(DOWNLOADS / "astrbot.zip", layout.astrbot / "data" / "dist")
    normalize_dashboard(layout.astrbot / "data" / "dist")
    unzip(DOWNLOADS / "napcat-node.zip", layout.napcat)
    # 旧版编译产物里还留着旧品牌字样（源码早已改掉），必须连 __pycache__
    # 一起排除，否则会被 copytree 带进 stage、再打进 exe，用户还能翻到旧文案。
    _no_cache = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
    shutil.copytree(ROOT / "vendor" / "dafeiyu-config-pack", layout.pack, ignore=_no_cache)
    shutil.copytree(ROOT / "app", layout.app, ignore=_no_cache)
    pip_install(layout.python, layout.astrbot / "requirements.txt")
    install_bridge(stage)


# ---- 预热结果分级 ----
# 这两个是「主人主动触发」的装扮类增强：发 QQ 空间说说 / 改签名昵称头像。
# 它们本来就在 import_dafeiyu.unsupported_plugins("official") 里（官方机器人模式直接屏蔽），
# 插件市场临时抽风时装不上，不影响聊天主链路，允许降级构建，装好 exe 后到后台补装即可。
OPTIONAL_PLUGINS = {"astrbot_plugin_qzone", "astrbot_plugin_qqprofile"}
# 构建期没有真实豆包凭据，语音试念必然失败；插件本身装好就够了。
ALWAYS_TOLERATED = {"语音"}
# 表情包是可选资源：默认整段跳过，即便用户开启了、GitHub 抽风下不动，
# 也绝不因「完整性检验」中断构建（上层 import_results.py 同口径）。
MEME_RESULT_PREFIX = "表情包"


def evaluate_import_result(res: dict, strict: bool = False) -> dict:
    """把 --result-json 拆成 fatal / 致命项 / 可容忍警告项，纯函数方便单测。

    strict=True 时除「语音」外任何失败都算致命，用于网络恢复后补齐全量插件。
    表情包永远不算 hard：它是可选素材，不是安装包完整性的判据。
    """
    optional = {f"插件 {p}" for p in OPTIONAL_PLUGINS}
    fatal, hard, soft = res.get("fatal"), [], []
    for item in res.get("results", []):
        if item.get("ok"):
            continue
        name = item.get("name", "")
        if name.startswith(MEME_RESULT_PREFIX):
            soft.append(name)
            continue
        tolerated = (name in ALWAYS_TOLERATED or (not strict and (
            name in optional or name.startswith("关闭不兼容插件 "))))
        (soft if tolerated else hard).append(name)
    return {"fatal": fatal, "hard": hard, "soft": soft}


# pip 是 assemble() 的最后一步。只看文件存在会把「解压都做完了、pip 中途
# IncompleteRead 挂掉」误判成完整 stage，重跑时跳过装依赖、直接进预热然后失败。
ASSEMBLE_PIP_PROBES = ("aiohttp", "fastapi", "anthropic", "apscheduler", "loguru")


# app/ 下必须存在的关键模块。L1 备用模型回退链与 L3 智能额度路由都是新增文件，
# 复用上次 stage 时若缺了其中任何一个，宁可重新组装，也不要打出一个半新的 exe。
APP_REQUIRED_MODULES = ("server.py", "ai_routes.py", "ai_router.py", "quota_ledger.py",
                        "route_select.py", "protocol_adapter.py")


def stage_is_complete(stage: Path) -> bool:
    """上次构建停在预热阶段时，stage 已经组装好，可以直接复用再跑一次导入工具。

    额外校验 site-packages 里的几个 AstrBot 必需包，确保 pip 那一步真的跑完了。
    """
    must = [stage / "runtime" / "python" / "python.exe",
            stage / "astrbot" / "main.py",
            stage / "pack" / "tools" / "import_dafeiyu.py",
            stage / "napcat"]
    must += [stage / "app" / name for name in APP_REQUIRED_MODULES]
    if not all(p.exists() for p in must):
        return False
    site = stage / "runtime" / "python" / "Lib" / "site-packages"
    return all((site / name).exists() for name in ASSEMBLE_PIP_PROBES)


def should_assemble_stage(stage: Path, fresh: bool = False) -> bool:
    """True 表示要重新解压/装依赖；完整 stage 默认复用，只重跑预热。"""
    return bool(fresh or not stage_is_complete(stage))


def prewarm(stage: Path, strict: bool = False) -> list[str]:
    """构建期跑一次导入工具：插件与插件依赖下进 stage。返回要扫的敏感串。

    表情包**不下载**（answers 里 install_memes=False），几百张图不再进 exe，
    体积能小一大截；用户需要时在安装向导里开启，由安装阶段按需下载。
    可选插件装不上只警告、不阻断构建。
    """
    import configs
    import personalize
    import services
    from store import State
    layout = services.Layout(stage)
    state = State.load(WORK / "state")
    # 复用上次 stage 时，崩溃恢复可能残留「服务已手动停止」，会让 start_astrbot 直接拒绝启动。
    if state.data.get("services_stopped"):
        state.data["services_stopped"] = False
        state.save(force=("services_stopped",))
    ports, secrets = configs.pick_ports(), configs.new_secrets()
    # 预热只为了启动后台装插件，不会真的调用模型；用固定的 OpenAI 兼容配置即可。
    configs.write_astrbot_config(layout.astrbot_data, ports=ports, secrets=secrets,
                                 ai_key="sk-build", ai_preset="openai")
    services.start_astrbot(layout, state)
    try:
        url = f"http://127.0.0.1:{ports['dashboard']}"
        if not services.wait_http(url, 300):
            raise SystemExit("AstrBot 没起来，看 " + str(layout.logs))
        work = WORK / "import"
        answers, result = work / "answers.json", work / "result.json"
        work.mkdir(parents=True, exist_ok=True)
        personalize.write_answers(answers, base_url=url, username=configs.DASHBOARD_USER,
                                  password=secrets["dashboard_password"], owner_qq="10000",
                                  secrets_dir=work / "s", sf_key="", app_id="build-app", token="build-token")
        data = json.loads(answers.read_text(encoding="utf-8"))
        # 构建期绝不下载表情包：几百张图是 exe 体积的大头，且 GitHub 抽风会拖垮预热。
        # 用户需要时在向导「更多能力」里开启，安装阶段再按需下载。
        data.update(memory="0", voice="3", install_memes=False)
        answers.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")
        run([layout.python, "-X", "utf8", layout.pack / "tools" / "import_dafeiyu.py",
             "--answers", answers, "--result-json", result])
        res = json.loads(result.read_text(encoding="utf-8"))
        verdict = evaluate_import_result(res, strict)
        if verdict["fatal"] or verdict["hard"]:
            raise SystemExit(f"导入工具失败：{verdict['fatal'] or verdict['hard']}")
        warnings = verdict["soft"]
        (WORK / "warnings.json").write_text(json.dumps(warnings, ensure_ascii=False), encoding="utf-8")
        if warnings:
            print("\n⚠⚠ 以下可选项没预热成功，不影响主功能，构建继续：", flush=True)
            for w in warnings:
                print("    - " + w, flush=True)
            print("    装好 exe 后可在 AstrBot 后台「插件 → 插件市场」手动补装；", flush=True)
            print("    或网络恢复后重新双击 bat（自动复用 stage 再试一次，已装好的会跳过）。", flush=True)
            print("    想让任何插件失败都中断构建，加 --strict-plugins。\n", flush=True)
    finally:
        services.stop(state, "astrbot", layout=layout)
    return ["sk-build", "build-app", "build-token", *secrets.values()]


MEME_ASSET_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".bmp", ".apng", ".svg"}


def strip_meme_assets(stage: Path) -> int:
    """兜底：复用旧 stage 时，清掉上一次预热下载的表情包图片。

    只删 astrbot/data 下路径含 meme_manager / meme_pack / /memes/ 的图片，
    不碰插件代码、配置、前端 dist 资源，避免误伤。新构建的 stage 本来就没有这些图。
    """
    data = stage / "astrbot" / "data"
    if not data.is_dir():
        return 0
    removed = 0
    for p in data.rglob("*"):
        if not p.is_file() or p.suffix.lower() not in MEME_ASSET_EXTS:
            continue
        rel = str(p.relative_to(data)).lower().replace("\\", "/")
        if "meme_manager" in rel or "meme_pack" in rel or "/memes/" in rel:
            p.unlink(missing_ok=True)
            removed += 1
    return removed


def clean(stage: Path, needles: list[str]) -> None:
    data = stage / "astrbot" / "data"
    for name in ("cmd_config.json", "cmd_config.json.bak"):
        (data / name).unlink(missing_ok=True)
    # -wal/-shm 是 SQLite 的伴生文件，里头留着还没并回主库的页，同样是预热期的数据
    for p in list(data.glob("*.db")) + list(data.glob("*.db-wal")) + list(data.glob("*.db-shm")):
        p.unlink()
    for d in ("temp", "logs"):
        shutil.rmtree(data / d, ignore_errors=True)
    for p in list(stage.rglob("__pycache__")):
        shutil.rmtree(p, ignore_errors=True)
    for p in list(stage.rglob("*.pyc")):
        p.unlink(missing_ok=True)
    shutil.rmtree(stage / "logs", ignore_errors=True)
    n = strip_meme_assets(stage)
    if n:
        print(f"  清掉 {n} 个残留的表情包图片（默认不内置）", flush=True)
    leaks = scan_for_secrets(stage, needles)
    if leaks:
        raise SystemExit("stage 里还有敏感串：\n" + "\n".join(map(str, leaks)))


def package(stage: Path, dl: Path, out: Path, name: str) -> Path:
    seven = dl / "7zr.exe"
    boot = WORK / "boot"
    shutil.rmtree(boot, ignore_errors=True)
    for p in (WORK / "payload.7z", WORK / "boot.7z"):
        p.unlink(missing_ok=True)
    run([seven, "a", WORK / "payload.7z", f"{stage}\\*", "-mx=7"])
    _no_cache = shutil.ignore_patterns("__pycache__", "*.pyc", "*.pyo")
    shutil.copytree(stage / "runtime" / "python", boot / "runtime" / "python",
                    ignore=lambda d, names: ["site-packages"] if Path(d).name == "Lib" else [])
    shutil.copytree(stage / "app", boot / "app", ignore=_no_cache)
    # 向导第 1 页就要读配置包算默认人设，boot 阶段还没解 payload，所以 pack 得带一份（只有 1 MB）
    shutil.copytree(stage / "pack", boot / "pack", ignore=_no_cache)
    shutil.copy2(seven, boot / "7zr.exe")
    # 向导第 1 页就要知道「这个 exe 有没有内置账号登录桥接」：payload 还没解压，
    # 只带一个几字节的标记文件（真正的 exe 在 payload.7z 里）。
    marker = stage / "bridge" / BRIDGE_MARKER
    if marker.is_file():
        (boot / "bridge").mkdir(parents=True, exist_ok=True)
        shutil.copy2(marker, boot / "bridge" / BRIDGE_MARKER)
    shutil.move(str(WORK / "payload.7z"), boot / "payload.7z")
    run([seven, "a", WORK / "boot.7z", f"{boot}\\*", "-mx=1"])
    run([seven, "e", dl / "lzma.7z", f"-o{WORK}", "-r", "7zSD.sfx", "-y"])
    out.mkdir(parents=True, exist_ok=True)
    exe = out / name
    with open(exe, "wb") as f:
        f.write((WORK / "7zSD.sfx").read_bytes())
        f.write(sfx_config_text().encode("utf-8"))
        with open(WORK / "boot.7z", "rb") as b:
            shutil.copyfileobj(b, f)
    return exe


def main() -> None:
    ap = argparse.ArgumentParser(description="QQBotAI 通用机器人一键包构建（Windows 11）")
    ap.add_argument("--skip-download", action="store_true", help="不下载任何资源（需手动放好 downloads/）")
    ap.add_argument("--out", default=str(ROOT / "dist"))
    ap.add_argument("--proxy", default=os.environ.get("DSQQ_PROXY", DEFAULT_PROXY),
                    help=f"下载代理，默认 {DEFAULT_PROXY}")
    ap.add_argument("--no-proxy", action="store_true", help="直连，不用代理")
    ap.add_argument("--name", default=app_version.EXE_NAME)
    ap.add_argument("--cliproxapi-url", default=None,
                    help=f"账号登录桥接的 Windows zip 下载地址；也可手动把包改名 {BRIDGE_ZIP} 放进 downloads/")
    ap.add_argument("--strict-plugins", action="store_true",
                    help="任何插件预热失败都中断构建（默认只有可选增强失败时降级警告并继续）")
    ap.add_argument("--fresh-stage", action="store_true",
                    help="强制重新解压/装依赖；默认会复用上次已组装好的 stage，快速重试预热")
    args = ap.parse_args()
    # 成功标记由 bat 读取：只有真正打出 exe 才写，避免 launcher 返回假 0 时误报完成。
    ok_flag = ROOT / ".dsqq_build_ok"
    ok_flag.unlink(missing_ok=True)
    warnings_file = WORK / "warnings.json"
    warnings_file.unlink(missing_ok=True)
    print(f"Python {sys.version.split()[0]}  ·  项目根目录 {ROOT}", flush=True)
    proxy = None if args.no_proxy else (args.proxy or DEFAULT_PROXY)
    print("构建下载代理：" + apply_proxy(proxy), flush=True)
    dl, stage = WORK / "dl", WORK / "stage"
    download(dl, args.skip_download)
    download_bridge(args.skip_download, args.cliproxapi_url)
    if should_assemble_stage(stage, args.fresh_stage):
        shutil.rmtree(stage, ignore_errors=True)
        assemble(stage, dl)
    else:
        print(f"复用上次的 stage，跳过解压与 pip 安装：{stage}", flush=True)
        print("  上次没装上的插件会在预热时自动重试（已装好的自动跳过）。", flush=True)
        # 上次没放桥接包、这次补放了：复用 stage 也要把它装进去，不必 --fresh-stage 全量重建。
        if (DOWNLOADS / BRIDGE_ZIP).is_file() and not (stage / "bridge" / "cli-proxy-api.exe").is_file():
            install_bridge(stage)
    clean(stage, prewarm(stage, strict=args.strict_plugins))
    exe = package(stage, dl, Path(args.out), args.name)
    digest = sha256(exe)
    ok_flag.write_text(digest, encoding="ascii")
    print(f"\n完成：{exe}  {exe.stat().st_size / 1024 / 1024:.1f} MB\nsha256={digest}")
    warnings = json.loads(warnings_file.read_text(encoding="utf-8")) if warnings_file.is_file() else []
    if warnings:
        report = Path(args.out) / "BUILD-WARNINGS.txt"
        report.write_text(
            "本次构建有可选项没预热成功，exe 可以正常安装使用，但这些增强功能需要事后补装：\n\n"
            + "\n".join(f"  - {w}" for w in warnings)
            + "\n\n补装方式：装好后在 AstrBot 后台「插件 → 插件市场」搜索对应插件手动安装；\n"
              "或确认 10808 代理与网络正常后重新双击 bat（会自动复用 stage 重试，已装好的跳过）。\n"
              "若要让任何插件失败都中断构建，运行时加 --strict-plugins。\n",
            encoding="utf-8")
        print(f"\n⚠ 有 {len(warnings)} 个可选项未预热成功，明细见 {report}", flush=True)


if __name__ == "__main__":
    main()
