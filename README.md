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

本项目基于 [Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ) 改造：原版把对话模型写死成 DeepSeek，这一版在安装向导里增加了「服务商 / Base URL / 模型名 / API Key」四项，可以接 OpenAI 兼容的任意云端或本地模型，也支持 Anthropic 原生协议；**v1.3.0 起另加三家国外 AI 的「账号登录」模式**——Google / Claude / ChatGPT 用订阅账号 OAuth 凭据而不是 API Key，由包内可选的本机桥接转成 `127.0.0.1` 的 `/v1`；**v1.4.0 起新增可开关的「智能额度路由」（L3）**，多家模型额度用完自动接力、到点探活恢复，并把启动方式收紧为**纯手动**：不做任何开机自启动，双击图标只打开状态页，只有亲手点「让她上线」才启动全部服务；**v1.4.1 把本地模型从 9 个扩到 21 个**，新增 Qwen3-VL-8B-Instruct 独立看图档与一整组 ≤4B 小模型（8GB 显存也能跑），下拉按显存分两档，并按 2026-11-30 Ollama tag 页修正了 Gemma 3 4B 的看图标注。QQ 接入、人设、插件、语音、长期记忆、断点续装、状态页、DPAPI 加密等全部沿用原版。

装完后，QQ 里就多了一个可自定义的助手（默认叫「小Q」）：有自己的性格，会发语音、唱歌，记得你说过的话（表情包为可选功能，默认不安装），隔一阵会主动找你，心情变了还会自己改 QQ 签名。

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
   >
   > 另有**可选**的 `cliproxapi.zip`（账号登录桥接，约 26MB）：放了就随包内置，不放照样能构建，只是三家账号登录安装时会提示缺程序。详见「四·三」。
4. 下载便携 Python 3.12.10、get-pip、7-Zip SFX 模块，装依赖、预热插件、清理构建期密钥；**表情包不预热、不内置**，几百张图不进 exe；若 `downloads\cliproxapi.zip` 存在，则把 `cli-proxy-api.exe` 一并打进 `bridge\`；
5. 产出 `dist\QQBotAI-v1.4.1.exe`，并打印文件大小和 sha256。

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
| `--cliproxapi-url <URL>` | 代下账号登录桥接的 Windows zip（等价于手动放 `downloads\cliproxapi.zip`，见「四·三」） |

也可以在运行前先 `set DSQQ_PROXY=http://127.0.0.1:7890` 覆盖默认端口。

**资源下载失败怎么办**：NapCat 上游曾清过历史 Release，脚本内置了官方直链 → gh-proxy → 归档镜像多个来源；全部失败时会打印候选地址，请手动下载后放到 `downloads/napcat-node.zip` 再重跑。若只能拿到归档的 v4.18.42，脚本会醒目提示「版本与原项目不一致，兼容性未验证」，请自行确认。

**预热插件装不上怎么办**：插件是从 AstrBot 插件市场的服务器现下的，临时抽风很常见。现在只有**核心插件**（群聊、记忆、主动聊天、全局设置等）失败才会中断构建；表情包是可选素材，默认整段跳过、不做完整性检验；`astrbot_plugin_qzone`（发 QQ 空间说说）、`astrbot_plugin_qqprofile`（改签名/昵称/头像）这类「主人主动触发」的装扮类增强，以及构建期必然试念失败的「语音」，只打印 `⚠` 警告并继续产出 exe，明细写到 `dist\BUILD-WARNINGS.txt`。

> 这两个插件在官方机器人模式下本来就属于不兼容插件（`import_dafeiyu.py` 的 `unsupported_plugins()` 会直接屏蔽），缺了不影响聊天主链路。装好 exe 后到 AstrBot 后台「插件 → 插件市场」手动补装即可；或者确认 10808 代理/网络正常后**直接重新双击 bat** —— 脚本会复用上次组装好的 stage（跳过解压和 pip 安装），导入工具再跑一次时已装好的自动跳过、只重试没装上的。想强制全量重来加 `--fresh-stage`，想让任何插件失败都中断加 `--strict-plugins`。

---

## 二、系统要求与两种 QQ 接入方式

- Windows 10 / 11，64 位；安装盘剩余 10 GB 以上
- 安装路径只能有英文、数字和符号，不能有中文和空格（默认 `D:\QQBotAI`，没有 D 盘就用 `C:\QQBotAI`）

| | QQ 小号（默认） | QQ 官方机器人 |
| --- | --- | --- |
| 登录 | 手机 QQ 扫码登小号 | QQ 开放平台 AppID + AppSecret |
| 功能 | 完整：语音、主动聊天、改签名、发空间（表情包可选） | 基础聊天 |
| 风险 | 第三方登录，可能被风控 | 走腾讯官方接口 |
| 认主人 | 安装时填你的大号 QQ | 装完私聊机器人绑定 |

拿不准就选小号模式。

---

## 三、开始之前要准备的

| 要准备什么 | 用来干什么 | 必须吗 |
| --- | --- | --- |
| 任意 AI 服务的 **Base URL / API Key / 模型名**，或账号登录的 **OAuth 凭据 JSON** | 她用来想事情、说话 | 必须（本机模型可免 Key；账号登录不用 API Key） |
| 你自己的 QQ 大号 | 她只认这个号是主人 | 必须（官方机器人模式装完再绑定） |
| 一个 QQ 小号，登在手机上 | 机器人登这个号，安装时扫码 | 小号模式需要 |
| QQ 机器人 AppID / AppSecret | 机器人登录 | 官方机器人模式需要 |
| 豆包语音 APP ID / Access Token | 发语音、唱歌 | 可选 |
| 硅基流动 API key | 长期记忆 | 可选 |

---

## 四、能接哪些 AI

向导第 2 页「AI 大脑」里选一个服务商预设，会自动填好地址和模型名；也可以直接改成你自己的。预设现按《国内外免费AI_API完整清单》**2026-11-30** 版核实、并于当日完成**二次独立复核**，共 47 个；v1.3.0 另加 **3 个「账号登录」入口**（合计 50 个），下拉按**免费口径 + 认证方式**分组，不再只按国内 / 海外分：

- **① 长期免费 · 国内直连**：智谱 GLM-4.7-Flash / GLM-4.6V-Flash（可看图）、百度千帆 ERNIE-Speed-128K、讯飞 Spark Lite、美团 LongCat（含识图 + 原生工具调用的 Omni-2603）、腾讯混元 Lite（待补端点）；**硅基流动对话类免费已取消**，只剩工具类 0 元模型
- **① 长期免费 · 海外（多数需代理）**：Groq（gpt-oss-120b / 20b、qwen3.8-27b）、Google Gemini 4 Hydrogen（系列里唯一免费层）、OpenRouter `:free`、Cloudflare Workers AI、NVIDIA NIM、Mistral Free mode、SambaNova
- **②③ 赠额 / 限时试用（非永久）**：百炼、腾讯云 TokenHub、千帆赠额、火山方舟、Kimi、Hugging Face、Cohere、Cerebras（需绑卡）、Together、OpenAI、Anthropic 等，全部标注到期或耗尽规则
- **④ 已失效 · 别再选**：GitHub Models、Meta Llama API、GLM-4.5-Flash 旧编码、Groq 上 Llama 免费档等，下拉里禁用并给出替代建议
- **仅付费 / 主流**：DeepSeek 官方、MiniMax、xAI、OpenAI、Anthropic、DeepInfra 等
- **Anthropic 原生协议**：Claude（`/v1/messages`）；其余绝大多数走 OpenAI 兼容协议
- **🔑 账号登录 · 用订阅账号，不用 API Key**：Google 账号（Gemini）、Claude Pro / Max、ChatGPT Plus / Pro（Codex）。选中后不显示 API Key 框，改为「账号备注 + OAuth 凭据 JSON + 本地端口」填写区，详见「四·三」
- **本地（自动下载部署）**：4 个本机服务端预设 + **21 个 Ollama 模型预设**，下拉按显存分两档——「7–9B（12GB 显存）」9 个、「≤4B（8GB 显存也能跑）」12 个。中文陪聊首选 Qwen3-8B / 小显存首选 Qwen3-4B-Instruct，求稳选 Qwen2.5-7B；看图有 **Qwen3-VL-8B（Thinking）** 与 **Qwen3-VL-8B-Instruct（秒回，两套不同权重）**，小显存还有 Qwen3-VL-4B/2B-Instruct、Qwen2.5-VL-3B、Gemma 3 4B，选中自动勾「需要看图」。**刻意不收 14B / 27B / 30B / 32B**：Q4 权重就超过或逼近 12GB。全部 tag 与大小按 2026-11-30 Ollama 官方 tag 页核对

选中预设后，下方「选型详情」卡片会摊开**免费额度、上下文、识图 / 工具 / 结构化输出、实名与绑卡要求、数据训练风险、替代建议**；标「⚠ 端点待核对」的请按开放平台控制台当日值改 Base URL 与模型名。折叠的「怎么填」里另有四类免费口径定义、8 条避坑清单、能力速查与按场景的选型建议。

> 免费政策变动通常不发公告、只改页面：**接入当天请回官方 pricing 与 rate-limits 两页各看一眼**。代码里把 `402`（额度/计费，换 Key 或换家）和 `429`（限流，按 retry-after 退避）分开处理。
>
> **2026-11-30 二次复核**：主干结论已被官方页证实（智谱 / GitHub Models / Meta Llama / Cerebras / Cloudflare / OpenRouter / Groq / Gemini Hydrogen / LongCat / SambaNova），但也改掉了 4 处会误导选型的旧文案——硅基流动对话类免费已取消、MiniMax 其实有 15 元新客券、Spark Lite 是 QPS=2 而非 20/40 并发、GitHub Models 公告是 7/1；补录了 11 月下旬千帆 / 百炼 / PPIO 的退役提醒，并把 6 条拿不到一手佐证的断言明确标成「待核实」。逐条证据见 [免费AI清单二次复核说明.md](免费AI清单二次复核说明.md)。

填完 Key 框外的区域会发一句极短的「ping」（`max_tokens=8`）验证地址、模型和凭证，401 提示 Key 不对、404 提示地址或模型名不对、429 提示额度/限流。本机 `127.0.0.1` 的服务不用填 Key。

配置最终写进 AstrBot 的 `provider_sources`（`type=openai_chat_completion` 或 `anthropic_chat_completion`）和 `provider`（`model` 字段），`agent_runner` 指向它。装好后在状态页点「改 AI 设置 / key」随时换模型，保存后自动重写配置并重启，不用重装。

> 非 OpenAI 兼容、非 Anthropic 原生的协议（例如某些私有 SDK）请用 one-api 之类的兼容层转一道。
> 原版为 DeepSeek 关闭「深度思考」的逻辑仍保留：只有模型/来源名含 deepseek 时才启用，其他模型保持服务商默认。
> 纯文本模型默认 `modalities=[]`（能收正文、也保留工具调用）；改用视觉模型时在向导勾「需要看图」即可，别手改成 `["text"]`。

---

## 四·一、备用模型：额度用完自动接力（L1）

向导第 2 页「AI 大脑」下面多了一张 **备用模型** 卡片。上面那一套仍是**主模型**，下面按 **1 → 2 → 3** 的顺序排队；主模型请求失败时，AstrBot 会自动按顺序试下一个，某一家免费额度用完了就接下一家。最多 8 条，可上移 / 下移 / 删除，每条单独填 Base URL、模型名、API Key、运行时代理、「是否需要看图」，失焦时逐条发 ping 验证。

**三种典型排法**

| 想做的事 | 怎么填 | 落到 AstrBot 里 |
| --- | --- | --- |
| 一个 Key 调多个模型、每个模型额度分开算 | 地址 / Key / 代理填一样，**只改模型名**（例如 Gemini 的 Flash 与 Flash-Lite） | 合并成 **1 个 `provider_sources` + N 个 `provider`**，天然实现「同 Key 多模型、各自独立触发额度」 |
| 同厂商多模型排队 | 同上，按想用的顺序排 | 多个 `provider` 挂同一个 source |
| 一个厂商用完自动换另一家 | 填另一家的地址、模型名和 Key，代理可单独设 | 多个 `provider_sources`，各自的 Key / 代理互不干扰 |

**额度口径标签**（每条卡片上都会显示，来自 `app/ai_catalog.py` 的 `quota_scope`）：

- `各模型独立额度 · 可排队` —— 值得多排几条，例如 Gemini、智谱、百炼、火山方舟；
- `整账号共享额度` / `按组织共享额度 · 多建 Key 也不翻倍` —— 换模型**不会刷新**额度，排多条意义不大，例如 Groq、OpenRouter `:free`、Cloudflare Workers AI；
- `本机自托管` —— 没有厂商额度。

同时会附带显示重置规则（太平洋零点 / UTC 零点 / 一次性赠额等），别把「每分钟限流」和「当日额度归零」当成一回事。

**实现原理（L1，关闭智能额度路由时）**：不装补丁插件、不改 AstrBot 源码、不加常驻进程。写入的是 AstrBot 4.29.3 原生支持的 `agent_runner.config.model.fallback_provider_ids`（官方说明即「主聊天模型请求失败时按顺序切换」）；地址 / Key / 代理相同的一组自动合并 provider source。每条 provider 各自计算 `modalities` 与 `custom_extra_body`，视觉模型、thinking 模型不会互相串配置；安装前的 `step_llm_wire_check` 会校验整条回退链，防止 AstrBot 升级或配置合并把它悄悄清掉。每把 Key 单独用 DPAPI 加密，`state.json` 里只存不含密文的路由表，日志只记编号 / 厂商 / 模型 / 额度口径。

**L1 的边界（这些正是 v1.4.0 的 L3 开关解决的，见「四·四」）**

- **不跨请求记额度状态**：每条新消息都先试主模型，撞到失败才往下切；主模型当日额度归零后，会反复先撞一次 429 再切到备用。L3 开启后不会再撞已耗尽的池。
- **不会到点自动切回**：免费额度次日重置后，仍然要先撞主模型一次；L3 开启后按重置时间发极短探测，成功后才让新对话回到主模型。
- **错误分类较粗**：AstrBot 原生回退对请求异常一律切，401 / 404 / 网络抖动也会触发；响应里带"quota exceeded"但 HTTP 200 的反而不切。L3 会分诊短限流 / 日耗尽 / 配置错 / 瞬时故障。
- **流式开弓不回头**：已经开始输出后才失败，这次不会重切。L3 用「首包缓冲」把额度错误拦在吐字之前，但首字节之后同样不回退。
- **能力要相近**：备用不认图就接不了带图请求；纯文本聊天没问题。主模型的「需要看图」不影响备用，每条单独勾；L3 会再做一次能力过滤，宁可报错也不降级。
- **账号登录只能当主模型**（一包只有一套桥接进程 / 一份凭据 / 一个端口），但可以让备用指向同一个 `127.0.0.1` 地址只改模型名；「本地小模型（自动部署）」不能做备用，安装程序只会部署主模型那一个，要备用本机服务请选「本机推理服务」分组并自行起服务、拉权重。
- **改设置时换服务商必须重填新 Key**：不会把上一家保存的 Key 捞回来给新厂商用；只改模型名则沿用已保存的 Key。

---

## 四·二、表情包是可选功能（默认不安装）

- **构建期不预热**：`build/build.py` 的预热 answers 固定 `install_memes=False`，导入工具整段跳过表情包，不检测、不下载、不写结果行；`clean()` 还会兜底清掉复用 stage 里残留的表情包图片。几百张图不再进 `payload.7z`，exe 体积明显缩小。
- **默认目录恒为 `D:\QQBotAI`**：`/api/info` 只回显新版记录里用户自己选过的路径；旧版把记录写在 `%LOCALAPPDATA%` 下另一个名字的目录里，现在**不再读取**，所以路径页永远不会冒出旧文件夹名。已装的旧实例仍可在路径页手动选原目录继续，数据不受影响。路径页、快捷方式、日志头、日志标记全部统一为 QQBotAI。
- **向导里按需开启**：第 2 页「更多能力 → 安装表情包（可选，默认关）」。关着时 `pack.json` 里两套 `use=false`、发图概率为 0、第 3 页不渲染勾选框、校验也不再要求「至少留一套」——原程序那套「检测表情包是否已安装」的报错路径被整条移除。
- **开启后**：第 3 页选套数，安装阶段才从资源广场下载；下载失败仍按可选项降级警告，不阻塞安装，也不影响构建。

## 四·三、账号登录（Google / Claude / ChatGPT，不用 API Key）

有些国外 AI 的**订阅账号**本身没有公开的 OpenAI 兼容端点，只能先在官方 CLI / 网页里登录账号，再靠本机桥接把这份 OAuth 凭据转成 `127.0.0.1` 的 `/v1` 给 AstrBot 用。v1.3.0 把这条链路做成了向导里的一个选项：

| 预设 | 需要什么账号 | 默认模型 | 授权命令 | 回调端口 |
| --- | --- | --- | --- | --- |
| 🔑 Google 账号登录 · Gemini | 个人 Google 账号（有每日免费额度） | `gemini-2.5-flash` | `cli-proxy-api.exe --login` | 8085 |
| 🔑 Claude Pro / Max 账号登录 | 有效的 Claude 付费订阅 | `claude-sonnet-4-6` | `cli-proxy-api.exe --claude-login` | 54545 |
| 🔑 ChatGPT Plus / Pro 账号登录 | 有效的 ChatGPT 付费订阅 | `gpt-5` | `cli-proxy-api.exe --codex-login` | 1455 |

**选它会怎样**：下拉里单列一组「🔑 账号登录 · 用订阅账号，不用 API Key」。选中后 API Key 输入框自动隐藏，出现「账号备注 / 粘贴 OAuth 凭据 JSON / 本地桥接端口」三个填写框，Base URL 自动锁成 `http://127.0.0.1:8317/v1`（端口可改，改了地址跟着变）。「运行时代理」照常填端口或完整地址，它给桥接自己用；AstrBot 访问 `127.0.0.1` 永远直连，不会被代理劫走。

**凭据怎么拿**（在能打开对应厂商网站、有浏览器的设备上做一次即可）：

1. 装好桥接程序，运行上表对应的授权命令，浏览器里登录你的账号；回调端口被占用时命令会自己换端口，以终端输出为准。
2. 授权完成后到桥接的认证目录找生成的 `gemini-cli-oauth-*.json` / `claude-*.json` / `codex-*.json`，用记事本打开、**全文复制**。
3. 把整段 JSON 粘进向导的凭据框。向导会当场校验格式；安装阶段再拉起桥接，先列 `/v1/models` 再发一句真 ping，确认订阅确实能出正文才算通过。
4. **不要只粘 `access_token` 字符串**，也不要粘 Codex CLI 原生的 `~/.codex/auth.json`（那是嵌套 `tokens` 结构，桥接读不了）。粘错了向导会直接提示。

**凭据存哪**：粘贴内容用 Windows DPAPI 加密存进本机 `state.json`，另外在 `安装目录\bridge\auth\` 落一份给桥接读；`bridge\config.yaml` 只绑 `127.0.0.1`、不开 TLS、不开远程管理，本地 api-key 由安装器随机生成。日志会脱敏，卸载时随安装目录一起删除。暂停聊天 / 改设置 / 退出时，桥接进程和 AstrBot、NapCat 一起停掉，不留后台。

**凭据会过期**：Claude 订阅 token 社区反馈约一周，Codex / Gemini 靠 `refresh_token` 自动续但被吊销即失效。过期后在状态页「改 AI 设置 / key」重新粘贴一次新凭据即可，不用重装；安装日志里的失败原因会写明是凭据、订阅额度、代理还是模型名的问题。

**构建时怎么内置桥接**（可选，不内置也能构建）：把 [CLIProxyAPI](https://github.com/router-for-me/CLIProxyAPI) 的 Windows amd64 Release zip 改名成 `downloads\cliproxapi.zip`，或用 `--cliproxapi-url <下载地址>` / 环境变量 `DSQQ_CLIPROXYAPI_URL` 让构建脚本代下。脚本只取里面的 `cli-proxy-api.exe` 平铺到 `bridge\`，并附上上游 LICENSE 与 MIT 说明；**没有这个 zip 不会中断构建**，只是三家账号登录在安装时会明确提示「缺少 bridge\cli-proxy-api.exe」，此时可改用普通 API Key 服务商。复用上次 stage 时补放 zip 也会自动装上，不必 `--fresh-stage` 全量重建。

> ⚠️ **务必先看这段**：这类第三方 OAuth 桥接不是厂商官方接口，**可能违反对应厂商的服务条款**，凭据可能被吊销、账号可能被限制；Anthropic 2026-11 起的使用条款尤其明确限制通过代理路由个人订阅。本功能仅供个人合法学习与自用测试，**禁止转售、共享账号、商用中转或规避地区限制**，后果自负。生产用途请老老实实用厂商官方 API Key。国内网络访问这几家通常需要代理，并把 `127.0.0.1:8317` 加进代理软件的直连规则，否则本机长连接会被掐断。

## 四·四、智能额度路由（L3，可开关，默认关）

v1.4.0 把「四·一」的静态回退升级成**有记忆的调度**，但做成一个开关：关掉时配置与行为逐字节回到 L1 形态，打开时才多起一个本机网关。设计细节与验收标准见 [L3_智能额度路由设计方案.md](L3_智能额度路由设计方案.md)。

**在哪开**：向导第 2 页「备用模型」卡片最下面 → 「智能额度路由（L3，默认关）」。可填本机网关端口（默认 `8318`）、单次请求最多尝试次数（默认 6）、以及「同一段对话粘在同一个模型上」（默认开）。装好后到「启动 QQBotAI → 改 AI 设置 / key」里随时开关，保存后自动重写配置并重启。

**开关打开后发生什么**

| 环节 | 行为 |
| --- | --- |
| 额度账本 | 每条路由按 `quota_scope` 归池：`per_model` 各模型独立（Gemini / 智谱），`per_account` / `per_org` 整账号共享（Groq / OpenRouter `:free` / Cloudflare）。**同池共享计数**，一个模型撞 429 不会把同组织其他模型误判成全耗尽 |
| 状态机 | `ACTIVE → SUSPENDED`（短限流，原地退避）→ `EXHAUSTED`（日额度归零，切池）→ `PROBE`（到 `reset_at` 发一句 8-token ping 半开）→ `ACTIVE`；401 / 404 / 欠费标 `DEAD`，不重试不探活 |
| 错误分诊 | 429 用 `Retry-After` / `retryDelay` 数值加关键词区分「等 20 秒」和「今天没了」；5xx / 超时只同池重试；HTTP 200 但正文是 quota 文案按静默失败累计；上下文超长交回 AstrBot 自己弹历史 |
| 选择算法 | 会话粘性 → 能力过滤（带图只选 vision、带 tools 只选支持工具的、上下文不足的剔除）→ 组内按余量轮转（Gemini 多池均摊）→ 组间**严格按你在向导里排的顺序** → 全灭返回「今日额度都用完了，最早 XX:XX 恢复」 |
| 恢复与粘性 | 主模型恢复后只让**新对话**切回去，正在聊的这段保持当前备用直到会话结束，不会一句话聊到一半突然换口气 |
| 流式 | 遵守 AstrBot `has_stream_output` 后不可切的物理事实，网关「先缓冲首包」再决定是否吐字；上游首包就是额度错误时可无痕换池，用户看不到半句话，代价是首字延迟 ≤0.5 秒 |
| 协议 | 对 AstrBot 只暴露 OpenAI 兼容 `/v1/chat/completions`；对内按每条路由的 `protocol` 适配，Anthropic `/v1/messages` 做消息 / 工具 / SSE 事件互转，工具和图片只转形状不解析语义；每条路由各自的代理照常生效，`127.0.0.1` 强制直连 |

**双保险（fail-open）**：开 L3 时 `cmd_config.json` 里仍保留 L1 的全部真实上游 provider 作为 `fallback_provider_ids`。网关自己挂了、没起来、或被手动杀掉，AstrBot 会按原顺序直接连真实上游继续回话，不会「多装一个进程反而全崩」。状态页会显示「L3 已开启但网关没响应；AstrBot 仍会按备用模型顺序直连，不影响聊天」。

**进程与凭据**：网关只绑 `127.0.0.1:8318`，不写注册表启动项、启动文件夹或计划任务；由 `services.start_ai_router()` 拉起并记进 `state.pids`，暂停聊天 / 改设置 / 退出 / 卸载时随 AstrBot、NapCat、桥接一起停掉。每条 Key 继续走 DPAPI，网关只在内存里持有明文，账本 `ai_router/ledger.json` 与日志都不含 Key；`ai_router/config.json` 只有开关和端口。日志只记「路由编号 / 错误分类 / 冷却到点」。AstrBot 与网关都用内置 `python.exe`，靠 `.pids/*.pid` 与 `ai_router/router.pid` 标记区分，状态页轮询不会逐个起 powershell 读命令行。

**仍然的边界**：429 语义歧义靠数值 + 关键词双重判断，判不准时默认按「短限流」处理（宁可多等几秒）；各厂商重置时区按 `reset_rule` 解析，失败时按 UTC 并加 10 分钟保守延迟；流式吐出首字节后只能继续透传或报错，不承诺断流续写；第三方账号登录桥接的条款风险不变（见「四·三」）。

---

## 五、安装步骤

1. 双击生成的 exe。弹出「Windows 已保护你的电脑」时，点「更多信息」→「仍要运行」（exe 没有数字签名）。
2. 选 QQ 接入方式和安装位置，点「开始安装」。后台从这一步开始装，填后面几页时它一直在跑。
3. **填 AI 接口**：选服务商 → 核对 Base URL 和模型名 → 填 API Key（本机模型可留空）。选「🔑 账号登录」三家时，改为粘贴 OAuth 凭据 JSON、填本机桥接端口，不用 API Key（见「四·三」）。再加主人大号 QQ（小号模式）或 AppID / AppSecret（官方机器人模式）。语音和长期记忆按需开启。
4. 个性化（可跳过）：改名字、性格、声音。表情包在上一页「更多能力」里按需开启。
5. 等安装完成；弹出 Windows 安全提示时点「允许」。
6. 登录：小号模式用手机 QQ 扫码；官方机器人模式点「复制指令」，用你的 QQ 私聊机器人发送，再回来检查结果（指令 10 分钟有效）。
7. 用大号私聊她说一句「在吗」。桌面会多一个「启动 QQBotAI」；**本包不做开机自启动**，以后每次开机都要双击它打开状态页，再亲手点「让她上线」，服务才会启动（见「六」）。

装到一半关窗口、断电或出错，再双击 exe 选同一个位置会从断点续装，填过的不用重填。

**官方机器人模式要先做的设置**：QQ 开放平台创建机器人 → 复制 AppID / AppSecret → 「事件订阅与回调地址」选 **WebSocket**（不能选 Webhook）→ 「内部体验号码」加上你自己的 QQ 号。详见 [AstrBot 接入指南](https://docs.astrbot.app/platform/qqofficial/websockets.html)。

---

## 六、装好以后：一切服务都靠你亲手点「让她上线」

**启动规矩（v1.4.0 起收紧，刻意不做任何开机自启动）**：

- 不写注册表 `Run` 项、不往启动文件夹放东西、不建计划任务；
- 双击「启动 QQBotAI」**只打开状态页**，此时 AstrBot / NapCat / 本地模型 / 账号桥接 / L3 网关全部停着；
- 打开窗口、刷新页面、轮询状态、换二维码、恢复备份都**不会隐式启动**任何服务；
- 只有点状态页上的「让她上线」，后端 `/api/start` 收到 `manual=true` 才会按「账号桥接 → 本地模型 → L3 网关 → AstrBot → NapCat / 官方连接」的顺序拉起全部组件；
- 「暂停聊天」会停掉机器人并卸载本地模型、停掉网关、释放显存；「全部停止并退出」还会关掉控制程序；直接关窗口则机器人继续运行（这是唯一「不点也继续跑」的情况，不是自启动）。

状态页可以：看状态（在线 / 启动中 / 需要扫码 / 出错原因）、上线或暂停、改名字性格声音、**换任意 AI 服务与模型**、改各种 key、开关 L3 智能额度路由、看每个额度池的可用状态、退出或换小号、打开 AstrBot 后台、点「检测与修复」。后台地址、账号、密码在安装目录的 `我的信息.txt`。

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
| 同一句回复发两遍 | `meme_manager` 的 `send_meme` 工具触发 tool loop 第二轮生成。新包默认关「让模型自己挑表情包」；开启表情包安装后仍可按概率被动发图；当前实例在后台关掉 meme_manager 的「LLM 情感/选图」即可 |
| WebUI 导出诊断包报 `PermissionError` | 安装/启动用了不同 Windows 身份导致目录 ACL 不一致：统一启动身份、给 `astrbot\data` 当前用户完全控制、重启 AstrBot 释放句柄 |
| `ollama ps` 只有表头 | 正常，只列当前已加载模型，空闲 5 分钟自动卸载；先发一句让它回答再查 |
| 本地模型 CPU 满载、GPU 不动 | 先 `ollama ps` 看 PROCESSOR 列：`100% CPU` 查驱动/托盘重启/Windows 显示卡把 ollama 两个 exe 设为高性能；`xx%/xx%` 混合就把系统环境变量 `OLLAMA_CONTEXT_LENGTH` 设成 16384 再重启服务。详见部署指南 |
| 构建时 pip 报 `IncompleteRead` / `Connection broken` | 已内置国内镜像直连 + 自动换源重试 3 次，直接重新双击 bat 即可；仍失败试 `--no-proxy`，或 `set DSQQ_PIP_PROXY=http://127.0.0.1:10808` 强制 pip 走代理 |
| 重启电脑后要手动启动 | **本包刻意不做任何开机自启动**：不写注册表 `Run` 项、不往启动文件夹放东西、不建计划任务。每次开机后双击桌面「启动 QQBotAI」打开状态页（此时服务仍停着），再亲手点「让她上线」才会启动 AstrBot / NapCat / 本地模型 / 账号桥接 / L3 网关。打开窗口、刷新页面、换二维码都不会隐式启动 |
| 官方机器人群里 @ 没反应 | 必须从**群成员列表点选** @ 再带文字，手打名字平台不下发；沙箱环境只放行开发体验用户 |
| 想用表情包 | 默认不安装（不下载几百张图、不做完整性校验）。在向导「更多能力」里开启「安装表情包」，或装好后到后台「插件 → meme_manager → 资源广场」补装；不开启时她不会尝试发图，也不会报「资源未安装」 |
| 海外 AI 连不上 | 在向导「运行时代理」填端口（如 `10808`）；本机模型和国内服务自动直连 |
| 本地模型没自动装好 | 完成页会写明原因和 `ollama pull xxx`，手动跑完点「重试」即可，不用重装；LM Studio / vLLM / llama.cpp 需自己先起服务 |
| 想让她看图 | 12GB 显存选「本地·Qwen3-VL-8B-Instruct」（秒回，推荐）或「Qwen3-VL-8B」（会先想几秒，两者是不同权重）；8GB 显存选「Qwen3-VL-4B-Instruct」。带「可看图」标记的预设都会自动勾开关并自动部署；纯文本模型千万别勾。VL + AstrBot 未在真机实机验证，若回「没说什么」先发纯文字确认数组格式是否被端点接受 |
| 8GB 显存能跑哪些 | 下拉「本地超小模型 · ≤4B」整组都能跑：权重 0.5–3.4GB。纯文本秒回选 Qwen3-4B-Instruct（2.5GB），看图选 Qwen3-VL-4B-Instruct（3.3GB），最省选 Qwen2.5-1.5B（986MB）或 Qwen3-0.6B（523MB，仅测链路）。清单里没有需要 >12GB 显存的型号 |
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
app/configs.py        AI_PRESETS 预设表、白名单校验、把任意服务商写进 cmd_config.json；
                      _build_ai_chain() 按 router_mode 输出 L1（N 个真实 provider + fallback）或
                      L3（主 provider 指向网关、真实上游仍留作 fail-open fallback）
app/ai_catalog.py     预设元数据；quota_scope / reset_rule 额度作用域与重置规则（L1 展示、L3 共享计数）
app/ai_routes.py      L1 备用路由的数据结构、规范化、Key 独立加密与回显脱敏；补 tools/context/account_tag
app/quota_ledger.py   L3 额度池账本、状态机、错误分类（纯函数，不读配置不发网络请求）
app/route_select.py   L3 选择算法：会话粘性 / 能力过滤 / 组内轮转 / 组间按用户顺序
app/protocol_adapter.py L3 协议适配：OpenAI↔Anthropic 互转、SSE 首包缓冲、per-source 代理
app/ai_router.py      L3 本机网关进程（只绑 127.0.0.1:8318）；/health /status /v1/chat/completions
app/services.py       start_ai_router() / _spawn 写 .pids 标记区分同 exe 的 AstrBot 与网关；
                      stop_all 遍历 napcat/astrbot/router/bridge；allow_start 只由 handle_start 调
app/checks.py         check_ai()：OpenAI 兼容 / Anthropic 原生两种探测
app/server.py         /api/info 下发预设与 L3 开关；/api/start 只认 manual=true；
                      /api/router_status；handle_apply / _restart_steps 自动补 ai_router 步骤
app/web/app.js        向导第 2 页 AI 大脑 + 备用模型回退链 + L3 开关；状态页 canAutoStart 恒 false，
                      只有「让她上线」按钮给 /api/start 带 manual=true
app/installer.py      step_configs 写两种形态的配置；step_ai_router 按开关拉起 / 停掉网关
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
