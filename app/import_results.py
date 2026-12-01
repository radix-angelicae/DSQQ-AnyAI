"""导入结果分级：把「可选项失败」和「核心项失败」分开。

单独成模块是为了不依赖 Windows（store.py 用 msvcrt），可以在 Linux 上回归。
installer.py::step_import 与构建期预热共用这套口径。
"""

# 可选项：从 GitHub 下载的资源，或官方机器人模式下本就不兼容的插件。
# 失败只警告继续，否则网络一抖整个 import 步骤失败，后面的登录永远不执行。
# 表情包默认整段跳过，导入工具根本不会写出这些行；保留前缀只是为了兼容
# 老版本 result.json / 用户手动开启安装时 GitHub 抽风，仍按可选项降级。
OPTIONAL_PREFIXES = (
    "表情包", "语音", "关闭不兼容插件",
    "插件 astrbot_plugin_qzone", "插件 astrbot_plugin_qqprofile",
)


def is_optional(name: str) -> bool:
    return str(name).startswith(OPTIONAL_PREFIXES)


def classify(rows) -> tuple[list[str], list[str]]:
    """返回 (致命失败名单, 可选失败名单)。

    兼容两种输入：
      - 导入工具写的 [{"name":..., "ok":..., "optional":...}, ...]
      - 旧版没有 optional 字段时，按名字前缀自行推断
    """
    fatal, optional = [], []
    for x in rows or []:
        if not isinstance(x, dict):
            continue
        name = str(x.get("name") or "")
        if x.get("ok"):
            continue
        opt = x.get("optional")
        if opt is None:
            opt = is_optional(name)
        (optional if opt else fatal).append(name)
    return fatal, optional
