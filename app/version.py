"""安装包版本号：exe 名、构建 User-Agent、向导 UI 都从这里读，别再到处写死。

升级版本只改 APP_VERSION 一处；文档里的 exe 名由构建脚本和 README 自动对齐。
"""
APP_VERSION = "1.4.1"
EXE_NAME = f"QQBotAI-v{APP_VERSION}.exe"
BUILD_UA = f"QQBotAI-Build/{APP_VERSION}"
