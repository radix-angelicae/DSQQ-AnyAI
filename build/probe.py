"""一键构建.bat 用：只有真的能执行 Python 代码、且版本 >= 3.11 才留下探针文件。

不依赖 py.exe / python.exe 的退出码：Windows 新版 Python install manager 在
「找不到指定版本」时可能返回 0，光看 errorlevel 会把失败当成成功。
构建脚本本身已做 3.11 兼容处理；打包进 exe 的运行时仍是 Python 3.12.10。
"""
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / ".dsqq_py_probe"

if sys.version_info < (3, 11):
    sys.exit(9)

PROBE.write_text(
    f"{sys.version_info.major}.{sys.version_info.minor}",
    encoding="ascii",
)
