# QQBotAI 一键包 · AnyAI 版

<!-- ORIGINAL-AUTHOR:BEGIN -->
> **原作者 / Original Author：[Jack-Cherish](https://github.com/Jack-Cherish)**
> **原项目 / Upstream：[Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ)（大肥鱼一键包）**
>
> 本仓库是 [Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ) 的 **fork**，GitHub 上已保留 fork 标记。
> 原作者为 **Jack-Cherish**，原项目的版权与许可归其所有。本修改版（DSQQ-AnyAI / QQBotAI）
> 只在其基础上扩展了任意 AI 接入、运行时代理、本地小模型自动部署等能力，
> 不改动、不覆盖上游仓库。完整声明见 [NOTICE.md](NOTICE.md) 与文末「许可和素材」。
<!-- ORIGINAL-AUTHOR:END -->

把**任意 AI** 养进 QQ，双击一个 exe 就能装好。

本项目基于 [Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ) 改造：原版把对话模型写死成 DeepSeek，这一版在安装向导里增加了「服务商 / Base URL / 模型名 / API Key」四项，可以接 OpenAI 兼容的任意云端或本地模型，也支持 Anthropic 原生协议。QQ 接入、人设、插件、表情包、语音、长期记忆、断点续装、状态页、DPAPI 加密等全部沿用原版。

装完后，QQ 里就多了一个可自定义的助手（默认叫「小Q」）：有自己的性格，会发表情包、发语音、唱歌，记得你说过的话，隔一阵会主动找你，心情变了还会自己改 QQ 签名。

> ⚠️ 用小号模式时请用 QQ 小号。第三方客户端登录有被风控、封号的风险，别拿自己的大号去登。
> ⚠️ 本包及素材仅供个人学习和自用，请勿商业使用、二次售卖或再分发。

---

## 一、构建出 exe（Windows 11）

不用改代码，双击仓库根目录的 **`一键构建.bat`** 即可（另有内容完全相同的纯英文名 **`build.bat`**，中文路径/编码环境下更保险；两个 bat 的内容特意写成纯 ASCII 英文提示，避免中文 Windows 上 `chcp 65001` + UTF-8 批处理被 cmd 解析错乱，中文说明都在本文档里）。它会：

1. 依次试探 `py -3.12` → `py -3` → `python` → `py`，用 `build\probe.py` 确认「这个解释器真能执行 Python 代码且版本 ≥ 3.11」，不接受 launcher 的退出码；也可用 `set DSQQ_PY=C:\Python311\python.exe` 直接指定。四个候选全失败时，bat 会自动下载便携版 Python 3.12.10 自举（约 11 MB，默认先走 10808 代理、失败再直连），**不需要你手动装 Python**；
2. 设置下载代理 **`http://127.0.0.1:10808`**，用于 GitHub / python.org 等海外资源（`HTTP_PROXY` / `HTTPS_PROXY` / urllib ProxyHandler）；**国内 PyPI 镜像与本机 `127.0.0.1` 预热后台直连**，pip 不再绕本地代理，断流时自动换源重试；
3. 自动下载并校验三个大资源到 `downloads/`（该文件夹已随项目一起提供，里面有一份 `把资源放这里.txt` 说明，手动放包时直接丢进去即可）：
   - `astrbot-src.zip` — AstrBot 4.29.3 源码
   - `astrbot.zip` — AstrBot 4.29.3 后台页面（dashboard dist）
   - `napcat-node.zip` — NapCat.Shell.Windows.Node v4.18.41

   > 这三个 zip 只留在本机 `downloads/`，**不进 GitHub 仓库**（NapCat 包约 124MB，
   > 超过单文件 100MB 上限）；仓库里只保留目录中的 `把资源放这里.txt` 说明。
4. 下载便携 Python 3.12.10、get-pip、7-Zip SFX 模块，装依赖、预热插件与表情包、清理构建期密钥；
5. 产出 `dist\QQBotAI-v1.2.0.exe`，并打印文件大小和 sha256。

构建要求：**Windows 10/11 64 位、Python 3.11+（没有也能自动自举）、联网、安装盘 10 GB 以上空闲**。资源只下一次，重跑会跳过已下载的文件；中途断电/关窗口，再双击一次接着装。

> **Python 版本**：运行构建脚本只需 **3.11 或更高**（3.11 / 3.12 / 3.13 / 3.14 都行）；打包进 exe 的运行时固定是独立下载的 **Python 3.12.10**，两者互不干扰。构建脚本里原来用到的 `is_junction()` / `is_reserved()` 等 3.12 专属 API 已改成 3.11 可用的等价写法。
>
> 如果机器上连 3.11 都没有（例如只有 `py` 启动器、提示 `No runtime installed that matches 3.12`），bat 会**自动下载便携版 Python 3.12.10 自举**：先走 10808 代理，失败自动直连重试，解压到 `.tmp\py312\` 后用它跑构建，之后重复构建会直接复用、不再下载。也可以手动把 `python-3.12.10-embed-amd64.zip` 存成 `.tmp\py312.zip` 走离线自举。
>
> 想指定已有解释器：`set DSQQ_PY=D:\Python311\python.exe` 后重新双击（PowerShell 用 `$env:DSQQ_PY = "D:\Python311\python.exe"`）。
>
> **注意**：新版 Windows 的 `py` 启动器在「找不到指定版本」时可能返回退出码 0，所以 bat 不靠 errorlevel 判断，而是让探针脚本写出一个标记文件；只有标记文件存在才认可这个解释器。同理，只有 `build.py` 真正打出 exe 并写下 `.dsqq_build_ok` 才会打印 `[DONE]`，不会出现「报错了却提示构建完成」。

常用参数（直接跟在 bat 后面，或以命令行传给 `build\build.py`）：

| 参数 | 作用 |
| --- | --- |
| `--proxy http://127.0.0.1:7890` | 换代理地址/端口 |
| `--no-proxy` | 直连，不走代理 |
| `--skip-download` | 完全不下载，用 `downloads\` 里手动放好的包 |
| `--out D:\out` | 改输出目录 |
| `--name MyBot.exe` | 改 exe 文件名 |
| `--strict-plugins` | 任何插件预热失败都中断构建（默认只有可选增强失败时降级警告并继续） |
| `--fresh-stage` | 强制重新解压/装依赖；默认复用上次已组装好的 stage，快速重试预热 |

也可以在运行前先 `set DSQQ_PROXY=http://127.0.0.1:7890` 覆盖默认端口。

**资源下载失败怎么办**：NapCat 上游曾清过历史 Release，脚本内置了官方直链 → gh-proxy → 归档镜像多个来源；全部失败时会打印候选地址，请手动下载后放到 `downloads/napcat-node.zip` 再重跑。若只能拿到归档的 v4.18.42，脚本会醒目提示「版本与原项目不一致，兼容性未验证」，请自行确认。

**预热插件装不上怎么办**：插件是从 AstrBot 插件市场的服务器现下的，临时抽风很常见。现在只有**核心插件**（群聊、记忆、表情包、主动聊天、全局设置等）失败才会中断构建；`astrbot_plugin_qzone`（发 QQ 空间说说）、`astrbot_plugin_qqprofile`（改签名/昵称/头像）这类「主人主动触发」的装扮类增强，以及构建期必然试念失败的「语音」，只打印 `⚠` 警告并继续产出 exe，明细写到 `dist\BUILD-WARNINGS.txt`。

> 这两个插件在官方机器人模式下本来就属于不兼容插件（`import_dafeiyu.py` 的 `unsupported_plugins()` 会直接屏蔽），缺了不影响聊天主链路。装好 exe 后到 AstrBot 后台「插件 → 插件市场」手动补装即可；或者确认 10808 代理/网络正常后**直接重新双击 bat** —— 脚本会复用上次组装好的 stage（跳过解压和 pip 安装），导入工具再跑一次时已装好的自动跳过、只重试没装上的。想强制全量重来加 `--fresh-stage`，想让任何插件失败都中断加 `--strict-plugins`。

---

## 二、系统要求与两种 QQ 接入方式

- Windows 10 / 11，64 位；安装盘剩余 10 GB 以上
- 安装路径只能有英文、数字和符号，不能有中文和空格（默认 `D:\QQBotAI`，没有 D 盘就用 `C:\QQBotAI`）

| | QQ 小号（默认） | QQ 官方机器人 |
| --- | --- | --- |
| 登录 | 手机 QQ 扫码登小号 | QQ 开放平台 AppID + AppSecret |
| 功能 | 完整：表情包、语音、主动聊天、改签名、发空间 | 基础聊天 |
| 风险 | 第三方登录，可能被风控 | 走腾讯官方接口 |
| 认主人 | 安装时填你的大号 QQ | 装完私聊机器人绑定 |

拿不准就选小号模式。

---

## 三、开始之前要准备的

| 要准备什么 | 用来干什么 | 必须吗 |
| --- | --- | --- |
| 任意 AI 服务的 **Base URL / API Key / 模型名** | 她用来想事情、说话 | 必须（本机模型可免 Key） |
| 你自己的 QQ 大号 | 她只认这个号是主人 | 必须（官方机器人模式装完再绑定） |
| 一个 QQ 小号，登在手机上 | 机器人登这个号，安装时扫码 | 小号模式需要 |
| QQ 机器人 AppID / AppSecret | 机器人登录 | 官方机器人模式需要 |
| 豆包语音 APP ID / Access Token | 发语音、唱歌 | 可选 |
| 硅基流动 API key | 长期记忆 | 可选 |

---

## 四、能接哪些 AI

向导第 2 页「AI 大脑」里选一个服务商预设，会自动填好地址和模型名；也可以直接改成你自己的。预设共 35 个，包括：

- **OpenAI 兼容协议（覆盖面最广）**：DeepSeek、OpenAI、通义千问（百炼兼容模式）、智谱 GLM、Moonshot Kimi、硅基流动、OpenRouter、Groq、Google Gemini（OpenAI 兼容端点）、Ollama（本机）、LM Studio（本机）、自定义（one-api / new-api / vLLM / 任意中转）
- **Anthropic 原生协议**：Claude（`/v1/messages`）
- **本地小模型（自动下载部署）**：9 个 7B 级 Ollama 预设，含中文陪聊首选 Qwen3-8B、求稳 Qwen2.5-7B，以及能看图的 **Qwen3-VL-8B**（选中自动勾「需要看图」）

填完 Key 框外的区域会发一句极短的「ping」（`max_tokens=1`）验证地址、模型和凭证，401 提示 Key 不对、404 提示地址或模型名不对、429 提示额度/限流。本机 `127.0.0.1` 的服务不用填 Key。

配置最终写进 AstrBot 的 `provider_sources`（`type=openai_chat_completion` 或 `anthropic_chat_completion`）和 `provider`（`model` 字段），`agent_runner` 指向它。装好后在状态页点「改 AI 设置 / key」随时换模型，保存后自动重写配置并重启，不用重装。

> 非 OpenAI 兼容、非 Anthropic 原生的协议（例如某些私有 SDK）请用 one-api 之类的兼容层转一道。
> 原版为 DeepSeek 关闭「深度思考」的逻辑仍保留：只有模型/来源名含 deepseek 时才启用，其他模型保持服务商默认。
> 纯文本模型默认 `modalities=[]`（能收正文、也保留工具调用）；改用视觉模型时在向导勾「需要看图」即可，别手改成 `["text"]`。

---

## 五、安装步骤

1. 双击生成的 exe。弹出「Windows 已保护你的电脑」时，点「更多信息」→「仍要运行」（exe 没有数字签名）。
2. 选 QQ 接入方式和安装位置，点「开始安装」。后台从这一步开始装，填后面几页时它一直在跑。
3. **填 AI 接口**：选服务商 → 核对 Base URL 和模型名 → 填 API Key（本机模型可留空）。再加主人大号 QQ（小号模式）或 AppID / AppSecret（官方机器人模式）。语音和长期记忆按需开启。
4. 个性化（可跳过）：改名字、性格、声音、表情包。
5. 等安装完成；弹出 Windows 安全提示时点「允许」。
6. 登录：小号模式用手机 QQ 扫码；官方机器人模式点「复制指令」，用你的 QQ 私聊机器人发送，再回来检查结果（指令 10 分钟有效）。
7. 用大号私聊她说一句「在吗」。桌面会多一个「启动 QQBotAI」，以后重启电脑双击它即可。

装到一半关窗口、断电或出错，再双击 exe 选同一个位置会从断点续装，填过的不用重填。

**官方机器人模式要先做的设置**：QQ 开放平台创建机器人 → 复制 AppID / AppSecret → 「事件订阅与回调地址」选 **WebSocket**（不能选 Webhook）→ 「内部体验号码」加上你自己的 QQ 号。详见 [AstrBot 接入指南](https://docs.astrbot.app/platform/qqofficial/websockets.html)。

---

## 六、装好以后

双击「启动 QQBotAI」打开状态页，可以：看状态（在线 / 启动中 / 需要扫码 / 出错原因）、上线或暂停、改名字性格声音、**换任意 AI 服务与模型**、改各种 key、退出或换小号、打开 AstrBot 后台、点「检测与修复」。后台地址、账号、密码在安装目录的 `我的信息.txt`。

改了性格之后，在 QQ 上发 `/reset`，她会用新人格重新开始聊。诊断页的「补充解释（当前 AI）」会把固定诊断码发给你**当前配置的那家 AI**，不发送原始日志、聊天记录、路径或配置。

---

## 七、常见问题

### 当前版本已经默认修好的

下面这些是旧版反复踩过的坑，**新装一次就不会再出现**，不需要你手动跑任何修复脚本：

- AI 明明连上了却总回「你好像没说什么」「请问有什么可以帮您的」——根因是 AstrBot 把 user 正文包成了 content 数组；现在 `modalities=[]` 从配置源头保证纯字符串，同时保留工具调用能力
- 群里只有主人 @ 有反应——白名单、空 @ 兜底、分段回复、引用框等默认全部关好
- 改了人设不生效 / 英文安全模板顶掉人格——`safety_mode` 默认关闭
- 抓包或断网后残留 `127.0.0.1` 死代理导致 `APIConnectionError`——构建与运行时不再写临时地址
- 默认安装**不带任何运行时补丁插件**，装完就是干净的

历史排查过程和当时的临时工具已移到源码仓库的 `archive/`，**不随交付包分发**。包里根目录只保留 `一键构建.bat` 和 `build.bat` 两个构建入口。

### 还会遇到的正常情况

| 现象 | 怎么办 |
|---|---|
| 电脑睡眠 / 关机后她不回消息 | 本机部署，关掉自动睡眠、合盖设为不采取任何操作；屏幕可以随便关 |
| 本地模型报 `EmptyModelOutputError ... finish_reason=length` | Qwen3 系思考吃光生成预算、`content` 为空：后台模型设置里 Custom request body parameters 填 `{"max_tokens": 2048}`（新包自动写），或换 `qwen2.5:7b` |
| 本地模型报 `400 - the prompt is longer than the context length` | Ollama 服务上下文太小：退出托盘 Ollama 再点「让她上线」让本项目用 32K 重启服务，或设 `OLLAMA_CONTEXT_LENGTH=32768`；`ollama ps` 看 CONTEXT 确认。先禁用会注入 prompt 的插件并 `/reset` |
| 打游戏怕本地模型抢显卡 | 点状态页「暂停聊天」即可：会一起卸载模型显存、停掉本项目自己起的 Ollama；「让她上线」自动重新启用，不用重装 |
| 同一句回复发两遍 | `meme_manager` 的 `send_meme` 工具触发 tool loop 第二轮生成。新包默认关「让模型自己挑表情包」，表情包仍按概率自动发；当前实例在后台关掉 meme_manager 的「LLM 情感/选图」即可 |
| WebUI 导出诊断包报 `PermissionError` | 安装/启动用了不同 Windows 身份导致目录 ACL 不一致：统一启动身份、给 `astrbot\data` 当前用户完全控制、重启 AstrBot 释放句柄 |
| `ollama ps` 只有表头 | 正常，只列当前已加载模型，空闲 5 分钟自动卸载；先发一句让它回答再查 |
| 本地模型 CPU 满载、GPU 不动 | 先 `ollama ps` 看 PROCESSOR 列：`100% CPU` 查驱动/托盘重启/Windows 显示卡把 ollama 两个 exe 设为高性能；`xx%/xx%` 混合就把系统环境变量 `OLLAMA_CONTEXT_LENGTH` 设成 16384 再重启服务。详见部署指南 |
| 构建时 pip 报 `IncompleteRead` / `Connection broken` | 已内置国内镜像直连 + 自动换源重试 3 次，直接重新双击 bat 即可；仍失败试 `--no-proxy`，或 `set DSQQ_PIP_PROXY=http://127.0.0.1:10808` 强制 pip 走代理 |
| 重启电脑后要手动启动 | 双击桌面「启动 QQBotAI」；想省心把快捷方式放进 `shell:startup` |
| 官方机器人群里 @ 没反应 | 必须从**群成员列表点选** @ 再带文字，手打名字平台不下发；沙箱环境只放行开发体验用户 |
| 表情包工具调用了却发不出图 | 插件装上了但图片资源要从后台「插件 → meme_manager → 资源广场」补装，GitHub 抽风时换个加速站重试；不影响聊天 |
| 海外 AI 连不上 | 在向导「运行时代理」填端口（如 `10808`）；本机模型和国内服务自动直连 |
| 本地模型没自动装好 | 完成页会写明原因和 `ollama pull xxx`，手动跑完点「重试」即可，不用重装；LM Studio / vLLM / llama.cpp 需自己先起服务 |
| 想让她看图 | 选「本地·Qwen3-VL-8B」，向导自动勾「需要看图」并自动部署；纯文本模型千万别勾。VL + AstrBot 未在真机实机验证，若回「没说什么」先发纯文字确认 |
| 算术答错、偶尔答非所问 | 7B 级免费 / 本地模型能力有限，换更强的模型；不是配置问题 |
| 群聊里偶发不回 | 官方机器人有被动回复配额（约 5 分钟 5 条），正常现象 |

### 出问题先看哪里

后台地址、账号、密码在安装目录的 `我的信息.txt`。状态页有「检测与修复」，日志在 `logs/`；改过人设或换过模型后记得在 QQ 里发一次 `/reset` 清掉旧上下文。

---


## 八、安全

- AstrBot 后台、NapCat 后台、OneBot 连接都只绑 `127.0.0.1`；OneBot 带随机 Token。
- 你填的 AI Key 用 Windows DPAPI 加密保存，日志脱敏。
- 只认你那个号是主人；发空间、改签名只听主人的。
- AstrBot 的「使用电脑能力」关闭；诊断不读聊天记录，也不执行模型给出的命令。

---

## 九、许可和素材

本包是非商业的整合安装工具。AstrBot（AGPL-3.0）、NapCat、Python（PSF）和QQBotAI 配置包（MIT）的版权与许可归各自作者所有，完整许可证在安装目录的 `pack\LICENSE` 和 `astrbot\LICENSE`。

人设文字、立绘和表情包素材只供个人学习和自用。请勿把本包或其中素材用于商业用途、二次售卖或再分发。素材权利人如希望移除，请提 Issue 联系。

---

## 十、开发者说明（改造点）

```
app/configs.py        AI_PRESETS 预设表、白名单校验、把任意服务商写进 cmd_config.json
app/checks.py         check_ai()：OpenAI 兼容 / Anthropic 原生两种探测
app/server.py         /api/info 下发预设，/api/check /api/keys 接收并保存 ai_*，诊断走当前 AI
app/web/app.js        向导第 2 页的 AI 大脑表单（服务商 / Base URL / 模型名 / Key）
app/installer.py      写配置步骤传 ai_* 参数
app/diagnostics.py    analyze_with_ai()：按当前配置请求模型
build/build.py        海外资源代理（默认 10808）、国内 PyPI 直连 + pip 断流换源重试、三资源自动下载与校验、stage 复用、预热失败分级、打包；成功写 .dsqq_build_ok
build/probe.py        解释器探针：真能跑 Python 且 >= 3.11 才写 .dsqq_py_probe
一键构建.bat          Windows 11 双击入口
build.bat             内容完全相同的纯英文名备选
```

内部字段名 `deepseek`（state.json 里 DPAPI 加密的 AI Key、`provider_sources` 的稳定 ID）**故意保留**：改名会让旧安装无法解密已保存的凭证，也会在升级时留下重复配置。它现在只是标识符，不代表绑定 DeepSeek。

本地调界面 / 跑测试 / 打包：

```
python dev\fake_wizard.py            # 假后端走一遍向导（不装任何东西）
python dev\fake_wizard.py --status  # 看状态页
python -m unittest discover -s tests -t .
node --test tests\test_web.cjs
一键构建.bat                        # 或 python build\build.py
```

`build.py` 的代理实现：设置 `HTTP_PROXY/HTTPS_PROXY/ALL_PROXY/NO_PROXY` 并安装显式 `ProxyHandler`，供 GitHub / python.org 下载使用；`NO_PROXY` 包含 `127.0.0.1`（预热后台）和 `mirrors.aliyun.com` / `pypi.tuna.tsinghua.edu.cn`（国内 PyPI 镜像）。**pip 不再加 `--proxy`**，改带 `--retries 10 --timeout 60` 并在整条命令外层自动换源重试 3 次——本地代理转发 HTTPS 分块响应偶发掐断会报 `IncompleteRead`，这是之前构建挂在 pip 阶段的根因。需要强制 pip 走代理时设 `DSQQ_PIP_PROXY`。

### 同步到 GitHub（维护者）

双击 **`push_to_github.bat`**（或 `push_to_github.bat --yes` 真·一键）会把当前源码 **强制覆盖**到
[radix-angelicae/DSQQ-AnyAI](https://github.com/radix-angelicae/DSQQ-AnyAI) 的 `main` 分支。
脚本会自动写好 [原作者声明](#qqbotai-一键包--anyai-版)（`README.md` 顶部块 + `NOTICE.md` +
commit trailer，作者 [Jack-Cherish](https://github.com/Jack-Cherish)、上游
[Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ)），校正 `origin`、备份远端旧 SHA、
过滤本地密钥与大文件，再 `git push --force`。**GitHub 的 fork 标记不会因 force push 消失。**

**联网操作默认走 `http://127.0.0.1:10808`**（`git -c http.proxy=...`，不写 `.git/config`），
推之前会先 TCP 探活，代理没开会明确中止；换端口用 `--proxy 10809`，能直连用 `--no-proxy`。
认证、参数、回滚见 [推送到GitHub说明.md](推送到GitHub说明.md)。先跑一次
`push_to_github.bat --dry-run` 可以只在本机提交、不联网写入。
