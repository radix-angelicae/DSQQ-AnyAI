"""构建期 pip 装依赖的回归：国内镜像直连、断流自动换源重试、代理不再硬塞给 pip。

针对真机日志里的 `IncompleteRead(25000 bytes read, 177 more expected)`：
把 --proxy 10808 从 pip 命令里去掉，并给整条命令加外层重试。
"""
import importlib.util
import os
import subprocess
import unittest
from pathlib import Path
from unittest import mock

_SPEC = importlib.util.spec_from_file_location(
    "build_script_pip", Path(__file__).resolve().parents[1] / "build" / "build.py")
build = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(build)


class ProxyArgsTest(unittest.TestCase):
    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in
                      ("DSQQ_PROXY", "DSQQ_PIP_PROXY", "NO_PROXY", "no_proxy",
                       "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY",
                       "http_proxy", "https_proxy", "all_proxy")}

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def test_domestic_mirrors_bypass_proxy(self):
        build.apply_proxy("http://127.0.0.1:10808")
        no_proxy = os.environ["NO_PROXY"]
        for host in ("127.0.0.1", "localhost", "::1", ".local",
                     "mirrors.aliyun.com", "pypi.tuna.tsinghua.edu.cn"):
            self.assertIn(host, no_proxy)
        self.assertEqual(os.environ["no_proxy"], no_proxy)
        self.assertEqual(os.environ["DSQQ_PROXY"], "http://127.0.0.1:10808")

    def test_no_proxy_mode_also_bypasses_mirrors(self):
        build.apply_proxy(None)
        self.assertIn("mirrors.aliyun.com", os.environ["NO_PROXY"])
        self.assertNotIn("DSQQ_PROXY", os.environ)
        for k in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY"):
            self.assertNotIn(k, os.environ)

    def test_pip_command_never_forces_local_proxy(self):
        args = build.pip_proxy_args()
        self.assertNotIn("--proxy", args)
        self.assertEqual(args, ["--retries", "10", "--timeout", "60"])

    def test_explicit_override_still_works(self):
        os.environ["DSQQ_PIP_PROXY"] = "http://127.0.0.1:7890"
        self.assertEqual(build.pip_proxy_args()[-2:],
                         ["--proxy", "http://127.0.0.1:7890"])

    def test_mirror_list_drops_pypi_org_without_proxy(self):
        os.environ.pop("DSQQ_PROXY", None)
        mirrors = build.pypi_mirrors()
        self.assertEqual(len(mirrors), 2)
        self.assertTrue(all("pypi.org" not in m for m in mirrors))
        os.environ["DSQQ_PROXY"] = "http://127.0.0.1:10808"
        self.assertEqual(build.pypi_mirrors(), build.PYPI_MIRRORS)
        self.assertEqual(len(build.PYPI_MIRRORS), 3)


class PipInstallTest(unittest.TestCase):
    def setUp(self):
        self.saved = {k: os.environ.get(k) for k in ("DSQQ_PROXY", "DSQQ_PIP_PROXY")}

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    def _cmd_index(self, call):
        argv = call.args[0]
        return argv[argv.index("-i") + 1]

    def test_success_on_first_try(self):
        os.environ["DSQQ_PROXY"] = "http://127.0.0.1:10808"
        with mock.patch.object(build, "run") as run:
            build.pip_install(Path("python.exe"), Path("requirements.txt"),
                              sleep=lambda s: None)
        self.assertEqual(run.call_count, 1)
        self.assertEqual(self._cmd_index(run.call_args), build.PYPI)
        self.assertNotIn("--proxy", run.call_args.args[0])
        self.assertIn("--retries", run.call_args.args[0])

    def test_incomplete_read_retries_with_different_mirrors(self):
        """前两次模拟 IncompleteRead 断流，第三次成功；三次源各不相同。"""
        os.environ["DSQQ_PROXY"] = "http://127.0.0.1:10808"
        calls = []

        def flaky(cmd):
            calls.append(list(cmd))
            if len(calls) < 3:
                raise subprocess.CalledProcessError(1, cmd)

        slept = []
        with mock.patch.object(build, "run", side_effect=flaky), \
                mock.patch("builtins.print"):
            build.pip_install(Path("python.exe"), Path("requirements.txt"),
                              sleep=slept.append)
        self.assertEqual(len(calls), 3)
        indexes = [c[c.index("-i") + 1] for c in calls]
        self.assertEqual(indexes, build.PYPI_MIRRORS)
        self.assertEqual(slept, [3, 3])
        for c in calls:
            self.assertNotIn("--proxy", c)

    def test_all_attempts_fail_gives_actionable_message(self):
        os.environ["DSQQ_PROXY"] = "http://127.0.0.1:10808"

        def always_fail(cmd):
            raise subprocess.CalledProcessError(1, cmd)

        with mock.patch.object(build, "run", side_effect=always_fail), \
                mock.patch("builtins.print"):
            with self.assertRaises(RuntimeError) as ctx:
                build.pip_install(Path("python.exe"), Path("requirements.txt"),
                                  sleep=lambda s: None)
        msg = str(ctx.exception)
        self.assertIn("3 次失败", msg)
        self.assertIn("--no-proxy", msg)
        self.assertIn("DSQQ_PIP_PROXY", msg)
        self.assertIsInstance(ctx.exception.__cause__, subprocess.CalledProcessError)

    def test_no_proxy_mode_only_uses_domestic_mirrors(self):
        os.environ.pop("DSQQ_PROXY", None)
        calls = []

        def flaky(cmd):
            calls.append(list(cmd))
            raise subprocess.CalledProcessError(1, cmd)

        with mock.patch.object(build, "run", side_effect=flaky), \
                mock.patch("builtins.print"):
            with self.assertRaises(RuntimeError):
                build.pip_install(Path("python.exe"), Path("requirements.txt"),
                                  sleep=lambda s: None)
        self.assertEqual(len(calls), 3)
        self.assertTrue(all("pypi.org" not in " ".join(map(str, c)) for c in calls))


class WiringTest(unittest.TestCase):
    def test_assemble_uses_retry_wrapper(self):
        src = (Path(__file__).resolve().parents[1] / "build" / "build.py").read_text(encoding="utf-8")
        self.assertIn("pip_install(layout.python, layout.astrbot / \"requirements.txt\")", src)
        self.assertIn("def pip_install(", src)
        self.assertIn("IncompleteRead", src)  # 根因写进注释，别再被改回去
        self.assertIn("ASSEMBLE_PIP_PROBES", src)
        self.assertIn("site-packages", src)
        self.assertNotIn('*pip_proxy_args(),\n         "-r", layout.astrbot', src)


if __name__ == "__main__":
    unittest.main()
