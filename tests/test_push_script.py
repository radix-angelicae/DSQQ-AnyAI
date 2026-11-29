"""一键强制推送脚本的回归：原作者声明、远端防误推、Token 不落盘、bat 静态。"""
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import push_to_github as p  # noqa: E402


class AttributionTest(unittest.TestCase):
    def test_readme_has_author_and_links(self):
        text = (ROOT / "README.md").read_text(encoding="utf-8")
        self.assertIn(p.MARK_BEGIN, text)
        self.assertIn(p.MARK_END, text)
        self.assertIn("Jack-Cherish", text)
        self.assertIn("https://github.com/Jack-Cherish", text)
        self.assertIn(p.UPSTREAM, text)
        self.assertIn("fork", text)
        self.assertEqual(text.count(p.MARK_BEGIN), 1)

    def test_notice_has_author_and_upstream(self):
        text = (ROOT / "NOTICE.md").read_text(encoding="utf-8")
        for needle in ("Jack-Cherish", "https://github.com/Jack-Cherish",
                       p.UPSTREAM, "fork"):
            self.assertIn(needle, text)

    def test_commit_message_trailers(self):
        self.assertIn("Original-Author: Jack-Cherish", p.COMMIT_BODY)
        self.assertIn("Original-Repository: " + p.UPSTREAM, p.COMMIT_BODY)
        self.assertIn("Jack-Cherish/DSQQ", p.COMMIT_BODY)

    def test_idempotent_on_existing_block(self):
        """真实 README 已经带块时，再跑一次不应重复插入。"""
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "README.md").write_text(
                "# Title\n\n" + p.README_BLOCK + "\n\nbody\n", encoding="utf-8")
            (tmp / "NOTICE.md").write_text(p.NOTICE_TEXT, encoding="utf-8")
            with mock.patch.object(p, "ROOT", tmp):
                changed = p.ensure_attribution()
            self.assertEqual(changed, [])
            text = (tmp / "README.md").read_text(encoding="utf-8")
            self.assertEqual(text.count(p.MARK_BEGIN), 1)
            self.assertIn("body", text)

    def test_inserts_block_after_first_heading_when_missing(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / "README.md").write_text("# Title\n\nbody\n", encoding="utf-8")
            with mock.patch.object(p, "ROOT", tmp):
                p.ensure_attribution()
            lines = (tmp / "README.md").read_text(encoding="utf-8").splitlines()
            self.assertEqual(lines[0], "# Title")
            self.assertIn(p.MARK_BEGIN, "\n".join(lines[:6]))
            self.assertTrue((tmp / "NOTICE.md").is_file())


class RemoteGuardTest(unittest.TestCase):
    def test_accepts_https_target(self):
        self.assertEqual(p.parse_owner_repo(p.REPO_HTTPS), (p.OWNER, p.REPO))

    def test_accepts_https_with_git_suffix(self):
        self.assertEqual(p.parse_owner_repo(p.REPO_HTTPS + ".git"), (p.OWNER, p.REPO))

    def test_accepts_ssh_target(self):
        self.assertEqual(p.parse_owner_repo(p.REPO_SSH), (p.OWNER, p.REPO))

    def test_rejects_upstream_and_other_repos(self):
        self.assertEqual(p.parse_owner_repo(p.UPSTREAM), ("Jack-Cherish", "DSQQ"))
        self.assertNotEqual(p.parse_owner_repo(p.UPSTREAM), (p.OWNER, p.REPO))
        self.assertEqual(p.parse_owner_repo("https://github.com/someone/else"),
                         ("someone", "else"))
        self.assertIsNone(p.parse_owner_repo("https://example.com/x/y"))

    def test_force_flag_and_branch_are_hardcoded(self):
        src = (ROOT / "push_to_github.py").read_text(encoding="utf-8")
        self.assertIn('"push", "--force", "origin"', src)
        self.assertIn(f"HEAD:refs/heads/{{BRANCH}}", src)
        self.assertIn("die(f\"origin must be", src)


class TokenSafetyTest(unittest.TestCase):
    def test_redact_strips_literal_token_and_bearer(self):
        p._TOKEN = "github_pat_SECRETVALUE1234567890"
        try:
            out = p.redact("Bearer github_pat_SECRETVALUE1234567890 failed")
            self.assertNotIn("github_pat_SECRETVALUE1234567890", out)
            self.assertIn("REDACTED", out)
        finally:
            p._TOKEN = ""

    def test_redact_strips_classic_pat(self):
        p._TOKEN = ""
        out = p.redact("ghp_abcdefghijklmnopqrstuvwxyz0123456789")
        self.assertNotIn("ghp_abcdefghijklmnopqrstuvwxyz0123456789", out)

    def test_token_never_written_to_config_or_url(self):
        src = (ROOT / "push_to_github.py").read_text(encoding="utf-8")
        self.assertIn("http.https://github.com/.extraheader", src)
        self.assertNotIn('f"https://{_TOKEN}@', src)
        self.assertNotIn('want + _TOKEN', src)
        # set-url 用的是固定 REPO_HTTPS / REPO_SSH，不拼 token
        self.assertIn('want = REPO_SSH if ssh else REPO_HTTPS', src)
        self.assertIn("NEVER written to .git/config", src)


class ProxyTest(unittest.TestCase):
    def test_bare_port_becomes_local_http(self):
        self.assertEqual(p.normalize_proxy("10808"), "http://127.0.0.1:10808")
        self.assertEqual(p.normalize_proxy("10809"), "http://127.0.0.1:10809")

    def test_host_port_and_full_urls(self):
        self.assertEqual(p.normalize_proxy("127.0.0.1:7890"), "http://127.0.0.1:7890")
        self.assertEqual(p.normalize_proxy("localhost:10808"), "http://localhost:10808")
        self.assertEqual(p.normalize_proxy("socks5://127.0.0.1:10808"),
                         "socks5://127.0.0.1:10808")
        self.assertEqual(p.normalize_proxy("http://192.168.1.5:8080"),
                         "http://192.168.1.5:8080")

    def test_disabled_values(self):
        for raw in ("", "0", "off", "none", "no", "false", "DISABLED", "  "):
            self.assertEqual(p.normalize_proxy(raw), "", raw)

    def test_default_is_10808(self):
        self.assertEqual(p.PROXY_DEFAULT, "http://127.0.0.1:10808")

    def test_host_port_parse(self):
        self.assertEqual(p.proxy_host_port("http://127.0.0.1:10808"), ("127.0.0.1", 10808))
        self.assertEqual(p.proxy_host_port("socks5://localhost:10809"), ("localhost", 10809))
        self.assertIsNone(p.proxy_host_port("malformed"))

    def test_reachable_true_and_false(self):
        with mock.patch.object(p.socket, "create_connection") as c:
            self.assertTrue(p.proxy_reachable(p.PROXY_DEFAULT))
            c.assert_called_once()
            self.assertEqual(c.call_args[0][0], ("127.0.0.1", 10808))
        with mock.patch.object(p.socket, "create_connection", side_effect=OSError("refused")):
            self.assertFalse(p.proxy_reachable(p.PROXY_DEFAULT))
        self.assertTrue(p.proxy_reachable("weird://unparseable"))

    def test_ssh_proxy_command(self):
        cmd = p.ssh_proxy_command(p.PROXY_DEFAULT)
        self.assertIn("connect -H 127.0.0.1:10808 %h %p", cmd)
        self.assertIn("ProxyCommand=", cmd)
        self.assertEqual(p.ssh_proxy_command("garbage"), "")

    def test_git_injects_proxy_only_for_network_ops(self):
        """联网命令带 -c http.proxy；本地命令不带；两者都不写 .git/config。"""
        captured = []

        def fake_run(cmd, **kw):
            captured.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        old = (p._TOKEN, p._PROXY, p._SSH)
        try:
            p._TOKEN = ""
            p._PROXY = p.PROXY_DEFAULT
            p._SSH = False
            with mock.patch.object(p.subprocess, "run", side_effect=fake_run):
                p.git("push", "--force", "origin", "HEAD:refs/heads/main", auth=True)
                p.git("add", "-A")
            net, local = captured
            self.assertIn("-c", net)
            self.assertIn("http.proxy=http://127.0.0.1:10808", net)
            self.assertNotIn("core.sshCommand=" + p.ssh_proxy_command(p.PROXY_DEFAULT), net)
            self.assertNotIn("http.proxy=http://127.0.0.1:10808", local)
            self.assertNotIn("config", net[:3])
        finally:
            p._TOKEN, p._PROXY, p._SSH = old

    def test_ssh_mode_injects_proxycommand(self):
        captured = []

        def fake_run(cmd, **kw):
            captured.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        old = (p._TOKEN, p._PROXY, p._SSH)
        try:
            p._TOKEN = ""
            p._PROXY = p.PROXY_DEFAULT
            p._SSH = True
            with mock.patch.object(p.subprocess, "run", side_effect=fake_run):
                p.git("fetch", "origin", "main", auth=True, check=False)
            self.assertTrue(any(x.startswith("core.sshCommand=") for x in captured[0]))
        finally:
            p._TOKEN, p._PROXY, p._SSH = old

    def test_no_proxy_means_no_injection(self):
        captured = []

        def fake_run(cmd, **kw):
            captured.append(list(cmd))
            return subprocess.CompletedProcess(cmd, 0, stdout="", stderr="")

        old = (p._TOKEN, p._PROXY, p._SSH)
        try:
            p._TOKEN = ""
            p._PROXY = ""
            p._SSH = False
            with mock.patch.object(p.subprocess, "run", side_effect=fake_run):
                p.git("push", "--force", "origin", "HEAD", auth=True)
            self.assertFalse(any("http.proxy" in x for x in captured[0]))
        finally:
            p._TOKEN, p._PROXY, p._SSH = old

    def test_cli_flags_via_dry_run(self):
        """--no-proxy / --proxy 10809 在真实 dry-run 输出里生效。"""
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "DSQQ-AnyAI"
            import shutil
            shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(
                ".git", ".tmp", "dist", "__pycache__", "archive", "C:", "D:\\QQBotAI"))
            env = dict(__import__("os").environ)
            env["PYTHONPATH"] = str(dst)
            for flags, needle, absent in (
                (["--no-proxy"], "DIRECT (--no-proxy)", "http://127.0.0.1:10809"),
                (["--proxy", "10809"], "http://127.0.0.1:10809", "DIRECT (--no-proxy)"),
            ):
                r = subprocess.run([sys.executable, "push_to_github.py", "--dry-run", "--yes", *flags],
                                   cwd=dst, env=env, capture_output=True, text=True, timeout=120)
                self.assertEqual(r.returncode, 0, r.stdout[-600:] + r.stderr[-600:])
                self.assertIn(needle, r.stdout)
                self.assertNotIn(absent, r.stdout)

    def test_dead_proxy_is_explained_in_source(self):
        src = (ROOT / "push_to_github.py").read_text(encoding="utf-8")
        self.assertIn("proxy_reachable(_PROXY)", src)
        self.assertIn("Start your proxy on 10808 first", src)
        self.assertIn("DSQQ_PUSH_PROXY", src)


class DownloadsIgnoreTest(unittest.TestCase):
    """现场事故：124MB napcat-node.zip 被 `!downloads/napcat-node.zip` 拉进 index。"""

    def test_no_binary_reinclude_left_in_gitignore(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        self.assertNotIn("!downloads/napcat-node.zip", text)
        for line in text.splitlines():
            self.assertIsNone(p.BINARY_REINCLUDE.match(line), line)

    def test_gitignore_keeps_only_text_placeholders(self):
        lines = (ROOT / ".gitignore").read_text(encoding="utf-8").splitlines()
        for rule in ("downloads/*", "!downloads/.gitkeep", "!downloads/*.txt", "!downloads/*.md"):
            self.assertIn(rule, lines, rule)

    def test_binary_reinclude_regex(self):
        for line in ("!downloads/napcat-node.zip", " !downloads/astrbot-src.zip",
                     "!downloads/x.7z", "!downloads/a.tar.gz", "!downloads/b.whl"):
            self.assertIsNotNone(p.BINARY_REINCLUDE.match(line), line)
        for line in ("!downloads/.gitkeep", "!downloads/*.txt", "!downloads/*.md",
                     "downloads/*", "# !downloads/napcat-node.zip"):
            self.assertIsNone(p.BINARY_REINCLUDE.match(line), line)

    def test_ensure_gitignore_removes_stale_line(self):
        import tempfile
        with tempfile.TemporaryDirectory() as d:
            tmp = Path(d)
            (tmp / ".gitignore").write_text(
                "dist/\ndownloads/*\n!downloads/napcat-node.zip\n", encoding="utf-8")
            with mock.patch.object(p, "ROOT", tmp):
                changed = p.ensure_gitignore()
            self.assertTrue(changed)
            lines = (tmp / ".gitignore").read_text(encoding="utf-8").splitlines()
            self.assertNotIn("!downloads/napcat-node.zip", lines)
            self.assertIn("!downloads/*.txt", lines)
            # 幂等
            with mock.patch.object(p, "ROOT", tmp):
                self.assertEqual(p.ensure_gitignore(), [])

    def test_unstage_ignored_only_removes_index_entries(self):
        calls = []

        def fake_git(*args, **kw):
            import subprocess as _sp
            calls.append(args)
            if args[:3] == ("ls-files", "-ci", "--exclude-standard"):
                return _sp.CompletedProcess(args, 0,
                                           stdout="downloads/napcat-node.zip\nstate.json\n",
                                           stderr="")
            return _sp.CompletedProcess(args, 0, stdout="", stderr="")

        with mock.patch.object(p, "git", side_effect=fake_git):
            dropped = p.unstage_ignored()
        self.assertEqual(dropped, ["downloads/napcat-node.zip", "state.json"])
        self.assertTrue(all(c[0] == "rm" and "--cached" in c and "--quiet" in c
                            for c in calls[1:]))
        # 绝不能出现不带 --cached 的 rm（那会删用户磁盘上的文件）
        self.assertFalse(any(c[0] == "rm" and "--cached" not in c for c in calls))

    def test_e2e_big_zip_not_committed_but_txt_is(self):
        """临时副本放一个 60MB 稀疏 zip + 说明 txt，dry-run 必须成功且只提交 txt。"""
        import shutil
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "DSQQ-AnyAI"
            shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(
                ".git", ".tmp", "dist", "__pycache__", "archive", "C:", "D:\\QQBotAI"))
            dl = dst / "downloads"
            dl.mkdir(exist_ok=True)
            big = dl / "napcat-node.zip"
            with open(big, "wb") as f:
                f.truncate(60 * 1024 * 1024)  # sparse, stat says 60MB
            (dl / "把资源放这里.txt").write_text("put zips here\n", encoding="utf-8")
            env = dict(__import__("os").environ)
            env["PYTHONPATH"] = str(dst)
            r = subprocess.run([sys.executable, "push_to_github.py", "--dry-run", "--yes"],
                               cwd=dst, env=env, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stdout[-1200:] + r.stderr[-1200:])
            self.assertIn("no secrets / large blobs detected", r.stdout)
            files = subprocess.run(
                ["git", "-c", "core.quotepath=false", "ls-tree", "-r", "--name-only", "HEAD"],
                cwd=dst, capture_output=True, text=True).stdout.splitlines()
            self.assertNotIn("downloads/napcat-node.zip", files)
            self.assertIn("downloads/把资源放这里.txt", files)
            self.assertTrue(big.exists(), "working-tree zip must NOT be deleted")

    def test_e2e_already_tracked_big_zip_is_unstaged(self):
        """最刁钻的情况：大文件之前已经 commit 过，改 .gitignore 本来不生效。"""
        import shutil
        with tempfile.TemporaryDirectory() as d:
            dst = Path(d) / "DSQQ-AnyAI"
            shutil.copytree(ROOT, dst, ignore=shutil.ignore_patterns(
                ".git", ".tmp", "dist", "__pycache__", "archive", "C:", "D:\\QQBotAI"))
            dl = dst / "downloads"
            dl.mkdir(exist_ok=True)
            big = dl / "napcat-node.zip"
            with open(big, "wb") as f:
                f.truncate(60 * 1024 * 1024)
            # 模拟「上次已经把大包推上去过」
            subprocess.run(["git", "init", "-q", "-b", "main"], cwd=dst, check=True)
            subprocess.run(["git", "config", "user.name", "t"], cwd=dst, check=True)
            subprocess.run(["git", "config", "user.email", "t@t"], cwd=dst, check=True)
            (dst / "README.md").write_text("# old\n", encoding="utf-8")
            (dst / ".gitignore").write_text("!nothing\n", encoding="utf-8")
            subprocess.run(["git", "add", "-f", "README.md", ".gitignore",
                            "downloads/napcat-node.zip"], cwd=dst, check=True)
            subprocess.run(["git", "commit", "-qm", "old with big zip"], cwd=dst, check=True)
            env = dict(__import__("os").environ)
            env["PYTHONPATH"] = str(dst)
            r = subprocess.run([sys.executable, "push_to_github.py", "--dry-run", "--yes"],
                               cwd=dst, env=env, capture_output=True, text=True, timeout=180)
            self.assertEqual(r.returncode, 0, r.stdout[-1200:] + r.stderr[-1200:])
            self.assertIn("unstaged", r.stdout)
            files = subprocess.run(["git", "ls-tree", "-r", "--name-only", "HEAD"],
                                   cwd=dst, capture_output=True, text=True).stdout.splitlines()
            self.assertNotIn("downloads/napcat-node.zip", files)
            self.assertTrue(big.exists(), "must keep the local 60MB download")


class GitignoreAndBatTest(unittest.TestCase):
    def test_gitignore_covers_secrets_and_sandbox_paths(self):
        text = (ROOT / ".gitignore").read_text(encoding="utf-8")
        for needle in p.GITIGNORE_REQUIRED:
            self.assertIn(needle, text.splitlines(), needle)

    def test_bat_is_ascii_crlf_no_parens(self):
        raw = (ROOT / "push_to_github.bat").read_bytes()
        self.assertTrue(raw.isascii())
        self.assertIn(b"\r\n", raw)
        self.assertNotIn(b"\n", raw.replace(b"\r\n", b""))
        self.assertNotIn(b"(", raw)
        self.assertNotIn(b")", raw)
        self.assertIn(b"push_to_github.py %*", raw)

    def test_push_script_syntax(self):
        import ast
        ast.parse((ROOT / "push_to_github.py").read_text(encoding="utf-8"),
                  feature_version=(3, 10))


if __name__ == "__main__":
    unittest.main()
