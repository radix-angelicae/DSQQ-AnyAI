#!/usr/bin/env python3
"""One-click FORCE push of this working tree to the maintainer's GitHub fork.

Target : https://github.com/radix-angelicae/DSQQ-AnyAI  (branch main)
Author : Jack-Cherish  --  https://github.com/Jack-Cherish
Upstream: Jack-Cherish/DSQQ  --  https://github.com/Jack-Cherish/DSQQ

What it does, in order:
  1. Make attribution idempotent: README marker block + NOTICE.md.
  2. Harden .gitignore (runtime secrets, sandbox artifacts, archive/), remove
     stale `!downloads/*.zip` re-includes and drop already-tracked-but-now-
     ignored blobs from the index without touching the working tree.
  3. git init / normalize the remote to exactly radix-angelicae/DSQQ-AnyAI
     (a stale upstream URL is corrected, never pushed to), and abort if the
     final URL still doesn't match.
  4. Record the remote's current main HEAD into .git/ before overwriting it,
     so a force push can be rolled back.
  5. Stage everything, run a safety preflight (no secrets, no >50MB blobs).
  6. Commit with an Original-Author / Original-Repository trailer.
  7. git push --force origin HEAD:refs/heads/main.

Network proxy (for fetch / ls-remote / push, NOT stored on disk):
  - Default http://127.0.0.1:10808, injected with `git -c http.proxy=...`.
    git's http.proxy covers BOTH http:// and https:// remotes.
  - Override: --proxy 10809 / --proxy http://127.0.0.1:10809 / --proxy socks5://...
    or env DSQQ_PUSH_PROXY. Disable with --no-proxy.
  - A TCP reachability check runs before the real push, so a dead proxy
    fails loudly instead of producing a confusing "connection refused".
  - --ssh ignores http.proxy; SSH needs a ProxyCommand instead, so we inject
    `core.sshCommand=ssh -o ProxyCommand=connect -H 127.0.0.1:10808 %h %p`.

Auth (in priority order):
  - GITHUB_TOKEN / GH_TOKEN env var -> sent via `-c http.*.extraheader`.
    It is NEVER written to .git/config, NEVER printed, NEVER put in the URL.
  - otherwise rely on the local git credential helper / SSH agent.

Usage:
  push_to_github.bat                 # interactive, asks for FORCE
  push_to_github.bat --yes           # truly one click
  push_to_github.bat --dry-run       # prepare + commit locally, do NOT push
  push_to_github.bat --purge-tags    # also delete remote tags (default: keep)
  push_to_github.bat --ssh           # use git@github.com:... instead of HTTPS
  push_to_github.bat --proxy 10809   # use a different proxy port
  push_to_github.bat --no-proxy      # direct connection, no proxy at all
  push_to_github.bat --include-archive

All console output is ASCII so it renders correctly in any Windows code page.
"""

from __future__ import annotations

import argparse
import os
import re
import socket
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent

OWNER = "radix-angelicae"
REPO = "DSQQ-AnyAI"
BRANCH = "main"
REPO_HTTPS = f"https://github.com/{OWNER}/{REPO}"
REPO_SSH = f"git@github.com:{OWNER}/{REPO}.git"
AUTHOR = "Jack-Cherish"
AUTHOR_URL = "https://github.com/Jack-Cherish"
UPSTREAM = "https://github.com/Jack-Cherish/DSQQ"

MARK_BEGIN = "<!-- ORIGINAL-AUTHOR:BEGIN -->"
MARK_END = "<!-- ORIGINAL-AUTHOR:END -->"

README_BLOCK = f"""{MARK_BEGIN}
> **原作者 / Original Author：[{AUTHOR}]({AUTHOR_URL})**
> **原项目 / Upstream：[Jack-Cherish/DSQQ]({UPSTREAM})（大肥鱼一键包）**
>
> 本仓库是 [Jack-Cherish/DSQQ]({UPSTREAM}) 的 **fork**，GitHub 上已保留 fork 标记。
> 原作者为 **{AUTHOR}**，原项目的版权与许可归其所有。本修改版（DSQQ-AnyAI / QQBotAI）
> 只在其基础上扩展了任意 AI 接入、运行时代理、本地小模型自动部署等能力，
> 不改动、不覆盖上游仓库。完整声明见 [NOTICE.md](NOTICE.md) 与文末「许可和素材」。
{MARK_END}"""

NOTICE_TEXT = """# 原作者与来源声明 / Attribution

| 项目 | 内容 |
|---|---|
| 原作者 / Original Author | **Jack-Cherish** |
| 作者主页 | https://github.com/Jack-Cherish |
| 原项目 / Upstream | [Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ)（大肥鱼一键包） |
| 原项目许可与素材说明 | 见原仓库 README「许可和素材」 |
| 本仓库 | [radix-angelicae/DSQQ-AnyAI](https://github.com/radix-angelicae/DSQQ-AnyAI) |
| 关系 | **fork**（GitHub 上已保留 fork 标记） |

本仓库是 **Jack-Cherish/DSQQ** 的派生／修改版本，原作者为 **Jack-Cherish**。
QQ 接入方式、人设、插件、表情包、语音、长期记忆、断点续装、状态页、
DPAPI 加密等基础能力全部沿用原版，版权归原作者及各自权利人所有。

本仓库的 `push_to_github.bat` 只对**本 fork** 的 `main` 分支做强制覆盖；
GitHub 的 fork 关系由平台侧仓库 ID 维护，不会因为 force push 而消失，
也**不会**向上游 `Jack-Cherish/DSQQ` 写入任何内容。

## 上游组件与许可

- AstrBot — AGPL-3.0，版权归 AstrBot Team
- NapCat — 版权归 NapCat 项目作者
- Python — PSF License
- dafeiyu-config-pack（大肥鱼配置包）— MIT，上游提交 `8c01b03`
- 人设文字、立绘、表情包素材 — 仅供个人学习和自用，请勿商业使用、二次售卖或再分发

完整许可证见安装目录 `pack\\LICENSE` 与 `astrbot\\LICENSE`。
素材权利人如希望移除，请在本仓库提 Issue 联系。
"""

GITIGNORE_REQUIRED = [
    "state.json", "state.json.bak", "*.lock", "*.db", "*.db-journal",
    "logs/", "我的信息.txt", "archive/", "C:/", "D:*QQBotAI/",
    # downloads/ 下的真实大资源（astrbot-src.zip / astrbot.zip /
    # napcat-node.zip，最后一个 124MB）绝不能进仓库：GitHub 单文件硬限
    # 100MB。只保留 .gitkeep 与 txt/md 说明，构建脚本会自己下载。
    "downloads/*",
    "!downloads/.gitkeep",
    "!downloads/*.txt",
    "!downloads/*.md",
]

# 旧版 .gitignore 里有一行 `!downloads/napcat-node.zip`（本意是保留一个
# 空占位 zip），但用户本地那一份是真实下载包，反忽略会把它硬拉进 index。
# 任何把 downloads/ 下二进制包重新包含的行都必须删掉。
BINARY_REINCLUDE = re.compile(
    r"^\s*!\s*downloads/[^\s]*\.(zip|7z|rar|exe|msi|tar|gz|tgz|bin|whl|patch|7z\.001)\s*$",
    re.I,
)

COMMIT_SUBJECT = "Sync QQBotAI / DSQQ-AnyAI one-click pack (force override)"
COMMIT_BODY = "\n".join([
    "",
    f"Forked from {UPSTREAM}",
    f"Original-Author: {AUTHOR}",
    f"Original-Author-URL: {AUTHOR_URL}",
    f"Original-Repository: {UPSTREAM}",
    "",
    "Adds any-AI presets, runtime proxy, local 7B auto-deploy, GPU offload",
    "probe, default-off LLM meme tool, diagnostic export writable check.",
    "Attribution also lives in README.md and NOTICE.md.",
])

BAD_PATH_PARTS = ("state.json", "我的信息", ".env", "secrets", "C:/", "D:\\")
MAX_BLOB_BYTES = 50 * 1024 * 1024

PROXY_DEFAULT = "http://127.0.0.1:10808"

_TOKEN = ""
_PROXY = ""
_SSH = False


# --------------------------------------------------------------------------
# small helpers
# --------------------------------------------------------------------------

def redact(text: str) -> str:
    """Never let a token reach the console, even inside git's stderr."""
    if not text:
        return ""
    out = str(text)
    if _TOKEN:
        out = out.replace(_TOKEN, "***REDACTED***")
    out = re.sub(r"(gh[pousr]_[A-Za-z0-9]{20,})", "***REDACTED***", out)
    out = re.sub(r"(Bearer\s+)[A-Za-z0-9._\-]{20,}", r"\1***REDACTED***", out)
    return out


def say(msg: str = "") -> None:
    print(redact(msg), flush=True)


def normalize_proxy(raw: str) -> str:
    """Accept 10808 / 127.0.0.1:10808 / host:port / full URL; '' = disabled.

    Bare port and bare host:port get http:// because GitHub over plain HTTP
    CONNECT is what Clash/V2Ray mixed ports expect. socks5:// is kept as-is.
    """
    s = (raw or "").strip()
    if not s or s.lower() in ("0", "off", "none", "no", "false", "disabled"):
        return ""
    if re.fullmatch(r"\d{2,5}", s):
        return f"http://127.0.0.1:{s}"
    if re.fullmatch(r"[\w.\-]+:\d{2,5}", s):
        return "http://" + s
    return s  # http://..., https://..., socks5://...


def proxy_host_port(proxy: str) -> tuple[str, int] | None:
    m = re.match(r"^[a-zA-Z][\w+.\-]*://([^/:]+):(\d{2,5})", (proxy or "").strip())
    if not m:
        return None
    return m.group(1), int(m.group(2))


def proxy_reachable(proxy: str, timeout: float = 2.5) -> bool:
    """TCP-connect to the proxy before a real push. A dead 10808 is by far
    the most common cause of 'push failed', so fail loudly and early."""
    hp = proxy_host_port(proxy)
    if not hp:
        return True  # exotic form we cannot parse: let git try it
    try:
        with socket.create_connection(hp, timeout=timeout):
            return True
    except OSError:
        return False


def ssh_proxy_command(proxy: str) -> str:
    """SSH ignores http.proxy. Git for Windows ships connect.exe in its PATH;
    -H uses HTTP CONNECT, which matches a mixed 10808 port. %h/%p are expanded
    by ssh itself, and this string never goes through cmd.exe (Python -> git argv)."""
    hp = proxy_host_port(proxy)
    if not hp:
        return ""
    host, port = hp
    return f"ssh -o ProxyCommand=connect -H {host}:{port} %h %p"


def git(*args: str, check: bool = True, auth: bool = False) -> subprocess.CompletedProcess:
    cmd = ["git"]
    if auth:
        if _TOKEN:
            # extraheader lives only in this process's argv, never on disk
            cmd += ["-c", f"http.https://github.com/.extraheader=AUTHORIZATION: Bearer {_TOKEN}"]
        if _PROXY:
            # git's http.proxy covers https:// remotes too; -c keeps it off disk.
            cmd += ["-c", f"http.proxy={_PROXY}"]
            if _SSH:
                sshc = ssh_proxy_command(_PROXY)
                if sshc:
                    cmd += ["-c", f"core.sshCommand={sshc}"]
    cmd += list(args)
    proc = subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if check and proc.returncode != 0:
        say(f"[git error] {' '.join(redact(a) for a in args[:3])}")
        if proc.stdout.strip():
            say(redact(proc.stdout.strip())[:2000])
        if proc.stderr.strip():
            say(redact(proc.stderr.strip())[:2000])
        raise SystemExit(proc.returncode or 1)
    return proc


def die(msg: str, code: int = 2) -> None:
    say(f"[ABORT] {msg}")
    raise SystemExit(code)


def parse_owner_repo(url: str) -> tuple[str, str] | None:
    m = re.search(r"github\.com[:/]([^/]+)/([^/]+?)(?:\.git)?/?$", (url or "").strip())
    return (m.group(1), m.group(2)) if m else None


# --------------------------------------------------------------------------
# step 1-2: attribution + gitignore
# --------------------------------------------------------------------------

def ensure_attribution() -> list[str]:
    changed = []
    readme = ROOT / "README.md"
    if not readme.is_file():
        die("README.md not found - wrong directory?")
    text = readme.read_text(encoding="utf-8")
    if MARK_BEGIN in text and MARK_END in text:
        new = re.sub(re.escape(MARK_BEGIN) + r".*?" + re.escape(MARK_END),
                     lambda _: README_BLOCK, text, count=1, flags=re.S)
    else:
        lines = text.splitlines(keepends=True)
        idx = next((i for i, l in enumerate(lines) if l.startswith("# ")), 0)
        insert_at = idx + 1
        new = "".join(lines[:insert_at]) + "\n" + README_BLOCK + "\n" + "".join(lines[insert_at:])
    if new != text:
        readme.write_text(new, encoding="utf-8")
        changed.append("README.md")

    notice = ROOT / "NOTICE.md"
    if not notice.is_file() or notice.read_text(encoding="utf-8") != NOTICE_TEXT:
        notice.write_text(NOTICE_TEXT, encoding="utf-8")
        changed.append("NOTICE.md")
    return changed


def ensure_gitignore() -> list[str]:
    """Idempotently fix .gitignore.

    Besides appending missing rules, this REMOVES stale `!downloads/*.zip`
    re-include lines. That line used to keep an empty placeholder zip, but on
    a real install the same path holds the 124MB NapCat download, and a
    re-include beats `downloads/*` -> the blob gets staged and GitHub rejects
    it. Deleting the line is not enough on its own (see unstage_ignored()).
    """
    path = ROOT / ".gitignore"
    text = path.read_text(encoding="utf-8") if path.is_file() else ""
    lines = text.splitlines()
    kept = [l for l in lines if not BINARY_REINCLUDE.match(l)]
    removed = len(lines) - len(kept)
    missing = [x for x in GITIGNORE_REQUIRED if x not in kept]
    if missing:
        kept += ["", "# added by push_to_github.py (secrets / big downloads)"] + missing
    new = "\n".join(kept).rstrip("\n") + "\n"
    if new != text:
        path.write_text(new, encoding="utf-8")
        return [".gitignore" + (f" (removed {removed} stale re-include)" if removed else "")]
    return []


# --------------------------------------------------------------------------
# step 3: repo init + remote guard
# --------------------------------------------------------------------------

def init_repo(ssh: bool) -> None:
    if not (ROOT / ".git").exists():
        git("init", "-b", BRANCH, check=False)
        # git < 2.28 has no -b; fall back to renaming the current branch
        if (ROOT / ".git").exists():
            git("branch", "-M", BRANCH, check=False)
    else:
        git("branch", "-M", BRANCH, check=False)


def ensure_remote(ssh: bool) -> str:
    want = REPO_SSH if ssh else REPO_HTTPS
    cur = git("remote", "get-url", "origin", check=False)
    if cur.returncode == 0 and cur.stdout.strip():
        parsed = parse_owner_repo(cur.stdout.strip())
        if parsed != (OWNER, REPO):
            say(f"[warn] origin points to {cur.stdout.strip()!r}; replacing with {want}")
        if cur.stdout.strip() != want:
            git("remote", "set-url", "origin", want)
    else:
        git("remote", "add", "origin", want)

    final = git("remote", "get-url", "origin").stdout.strip()
    parsed = parse_owner_repo(final)
    if parsed != (OWNER, REPO):
        die(f"origin must be {OWNER}/{REPO}, got {final!r}. Refusing to force push anywhere else.")
    return final


# --------------------------------------------------------------------------
# step 4: backup remote head (rollback info)
# --------------------------------------------------------------------------

def backup_remote_head() -> str:
    fetched = git("fetch", "origin", BRANCH, check=False, auth=True)
    old = ""
    if fetched.returncode == 0:
        rev = git("rev-parse", "FETCH_HEAD", check=False)
        if rev.returncode == 0:
            old = rev.stdout.strip()
    bak = ROOT / ".git" / "DSQQ_FORCE_PUSH_BACKUP.txt"
    try:
        bak.parent.mkdir(parents=True, exist_ok=True)
        stamp = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
        lines = [
            "DSQQ-AnyAI force-push rollback note",
            f"time       : {stamp}",
            f"remote     : {REPO_HTTPS}",
            f"branch     : {BRANCH}",
            f"old HEAD   : {old or '(could not read remote HEAD)'}",
            "",
            "To restore the previous remote state:",
            f"  git push --force origin {old}:refs/heads/{BRANCH}" if old else
            "  (remote HEAD was unavailable; check GitHub's branch activity log)",
            "",
            "This file is inside .git/ and is never committed.",
        ]
        bak.write_text("\n".join(lines) + "\n", encoding="utf-8")
        return str(bak)
    except OSError:
        return ""


# --------------------------------------------------------------------------
# step 5-6: stage, preflight, commit
# --------------------------------------------------------------------------

def identity_args() -> list[str]:
    args = []
    if git("config", "user.name", check=False).stdout.strip() == "":
        args += ["-c", "user.name=DSQQ-AnyAI packager"]
    if git("config", "user.email", check=False).stdout.strip() == "":
        args += ["-c", "user.email=packager@localhost"]
    return args


def unstage_ignored() -> list[str]:
    """Remove files that are tracked in the index but now ignored.

    .gitignore only affects UNtracked files. A 124MB napcat-node.zip that was
    staged/committed before the fix stays in the index forever unless we
    explicitly `git rm --cached` it. `git ls-files -ci --exclude-standard`
    lists exactly those files; the working-tree copy is never deleted.
    """
    tracked_ignored = git("ls-files", "-ci", "--exclude-standard", check=False).stdout.splitlines()
    for rel in tracked_ignored:
        git("rm", "--cached", "--quiet", "--", rel, check=False)
    return tracked_ignored


def preflight() -> None:
    # --diff-filter=d: ignore entries that are DELETIONS from the index.
    # unstage_ignored() just `git rm --cached`-ed big/secret files; those show
    # up as D in `diff --cached`, and stat()ing the (still present) working-tree
    # copy would re-trigger the very >50MB guard we are fixing.
    staged = git("diff", "--cached", "--name-only", "--diff-filter=d").stdout.splitlines()
    for rel in staged:
        if any(b in rel for b in BAD_PATH_PARTS):
            die(f"staged path looks like a local secret/artifact: {rel!r}. "
                "Fix .gitignore before pushing.")
    for rel in staged:
        p = ROOT / rel
        if p.is_file() and p.stat().st_size > MAX_BLOB_BYTES:
            die(f"staged file is >50MB: {rel} ({p.stat().st_size} bytes). "
                "GitHub rejects blobs this large; add it to .gitignore.")
    say(f"[ok] staged {len(staged)} files, no secrets / large blobs detected")


def stage_and_commit() -> str:
    git("add", "-A")
    dropped = unstage_ignored()
    if dropped:
        say(f"[ok] unstaged {len(dropped)} previously-tracked but now ignored file(s):")
        for rel in dropped[:8]:
            say(f"     - {rel}")
        if len(dropped) > 8:
            say(f"     ... and {len(dropped) - 8} more (working-tree copies kept)")
    preflight()
    diff = git("diff", "--cached", "--quiet", check=False)
    if diff.returncode == 0:
        head = git("rev-parse", "HEAD", check=False)
        if head.returncode != 0:
            die("nothing to commit and no HEAD exists")
        say("[ok] no local changes, will force-push existing HEAD")
        return head.stdout.strip()
    git_with_id = ["git"] + identity_args() + ["commit", "-m", COMMIT_SUBJECT,
                                               "-m", COMMIT_BODY]
    proc = subprocess.run(git_with_id, cwd=ROOT, capture_output=True, text=True,
                          encoding="utf-8", errors="replace")
    if proc.returncode != 0:
        say(redact((proc.stdout or "") + (proc.stderr or ""))[:2000])
        die("git commit failed")
    head = git("rev-parse", "HEAD").stdout.strip()
    say(f"[ok] committed {head[:8]}")
    return head


def purge_remote_tags() -> None:
    ls = git("ls-remote", "--tags", "origin", check=False, auth=True)
    if ls.returncode != 0:
        say("[warn] could not list remote tags; skipping --purge-tags")
        return
    tags = []
    for line in ls.stdout.splitlines():
        parts = line.split("\t")
        if len(parts) == 2 and parts[1].startswith("refs/tags/"):
            name = parts[1][len("refs/tags/"):]
            if name and not name.endswith("^{}"):
                tags.append(name)
    if not tags:
        say("[ok] no remote tags to remove")
        return
    say(f"[warn] deleting {len(tags)} remote tag(s): {', '.join(tags)}")
    git("push", "--delete", "origin", *[f"refs/tags/{t}" for t in tags],
        check=False, auth=True)


# --------------------------------------------------------------------------
# main
# --------------------------------------------------------------------------

def main() -> int:
    global _TOKEN, _PROXY, _SSH
    ap = argparse.ArgumentParser(description="Force-push DSQQ-AnyAI to its GitHub fork.")
    ap.add_argument("--yes", action="store_true", help="skip the FORCE confirmation")
    ap.add_argument("--dry-run", action="store_true", help="prepare and commit, but DO NOT push")
    ap.add_argument("--purge-tags", action="store_true", help="also delete remote tags")
    ap.add_argument("--ssh", action="store_true", help="use git@github.com:... remote")
    ap.add_argument("--proxy", default=None,
                    help="proxy for fetch/ls-remote/push: 10808, host:port, or full URL")
    ap.add_argument("--no-proxy", action="store_true", help="connect directly, no proxy")
    ap.add_argument("--include-archive", action="store_true",
                    help="stage archive/ (historical fix scripts) too")
    args = ap.parse_args()

    _TOKEN = (os.environ.get("GITHUB_TOKEN") or os.environ.get("GH_TOKEN") or "").strip()
    _SSH = args.ssh
    if args.no_proxy:
        _PROXY = ""
        if args.proxy:
            say("[warn] --no-proxy wins over --proxy; connecting directly")
    else:
        raw = args.proxy or os.environ.get("DSQQ_PUSH_PROXY") or PROXY_DEFAULT
        _PROXY = normalize_proxy(raw)

    say("=" * 70)
    say("  DSQQ-AnyAI -> GitHub FORCE PUSH")
    say("=" * 70)
    say(f"  target   : {REPO_HTTPS}  (branch {BRANCH})")
    say(f"  author   : {AUTHOR}  {AUTHOR_URL}")
    say(f"  upstream : {UPSTREAM}   [fork marker is kept by GitHub]")
    say(f"  auth     : {'GITHUB_TOKEN extraheader (not stored)' if _TOKEN else 'local git credential / SSH'}")
    say(f"  proxy    : {_PROXY + '  (git -c, not stored)' if _PROXY else 'DIRECT (--no-proxy)'}")
    say(f"  mode     : {'DRY RUN - no push' if args.dry_run else 'FORCE OVERRIDE'}")
    say("=" * 70)

    if _SSH and _PROXY:
        say("[note] SSH remote ignores http.proxy; a connect.exe ProxyCommand is injected.")
        say("       If Git for Windows lacks connect.exe, drop --ssh and use HTTPS instead.")

    if not (ROOT / "app").is_dir() or not (ROOT / "build").is_dir():
        die("app/ or build/ missing - run this script from the project root.")

    changed = ensure_attribution() + ensure_gitignore()
    say(f"[ok] attribution ensured: {', '.join(changed) if changed else 'already present'}")
    say(f"     README block + NOTICE.md name {AUTHOR} and link {UPSTREAM}")

    init_repo(args.ssh)
    remote = ensure_remote(args.ssh)
    say(f"[ok] origin = {remote} (verified {OWNER}/{REPO})")

    if args.ssh and _TOKEN:
        say("[warn] --ssh ignores GITHUB_TOKEN; using your SSH key instead")

    if args.include_archive:
        git("add", "-f", "archive", check=False)
        say("[ok] archive/ will be included")

    if not args.dry_run:
        if _PROXY and not proxy_reachable(_PROXY):
            hp = proxy_host_port(_PROXY)
            where = f"{hp[0]}:{hp[1]}" if hp else _PROXY
            die(f"proxy {_PROXY} is not reachable ({where} refused TCP connection). "
                "Start your proxy on 10808 first. Or use --proxy <addr> for a different "
                "port, or --no-proxy to connect directly.")
        say(f"[ok] proxy reachable: {_PROXY}" if _PROXY else "[ok] direct connection (no proxy)")
        bak = backup_remote_head()
        if bak:
            say(f"[ok] rollback note written: {bak}")
        else:
            say("[warn] could not write rollback note")

    head = stage_and_commit()

    if args.dry_run:
        say("")
        say("[DRY RUN] everything above is done locally. Would push:")
        say(f"  git -c http.proxy={_PROXY} push --force origin {head[:8]}:refs/heads/{BRANCH}"
            if _PROXY else
            f"  git push --force origin {head[:8]}:refs/heads/{BRANCH}")
        say("[DRY RUN] no network write performed. Your GitHub repo is untouched.")
        return 0

    if not args.yes:
        say("")
        say("  !! This REPLACES the remote main branch history and deletes any")
        say("     remote-only files. GitHub's fork relation is NOT affected.")
        say("  !! Remote tags are kept unless --purge-tags was given.")
        try:
            answer = input("  Type FORCE to continue (anything else aborts): ").strip()
        except EOFError:
            answer = ""
        if answer.upper() != "FORCE":
            die("confirmation not received; nothing was pushed")

    if args.purge_tags:
        purge_remote_tags()

    say("")
    say("Pushing (force)...")
    git("push", "--force", "origin", f"HEAD:refs/heads/{BRANCH}", auth=True)
    say("")
    say("[DONE] force push succeeded")
    say(f"  {REPO_HTTPS}/tree/{BRANCH}")
    say(f"  commit: {head}")
    say(f"  Original-Author: {AUTHOR}  |  {UPSTREAM}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
