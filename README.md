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

本项目基于 [Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ) 改造：原版把对话模型写死成 DeepSeek，这一版在安装向导里增加了「服务商 / Base URL / 模型名 / API Key」四项，可以接 OpenAI 兼容的任意云端或本地模型，也支持 Anthropic 原生协议；**v1.3.0 起另加三家国外 AI 的「账号登录」模式**——Google / Claude / ChatGPT 用订阅账号 OAuth 凭据而不是 API Key，由包内可选的本机桥接转成 `127.0.0.1` 的 `/v1`；**v1.4.0 起新增可开关的「智能额度路由」（L3）**，多家模型额度用完自动接力、到点探活恢复，并把启动方式收紧为**纯手动**：不做任何开机自启动，双击图标只打开状态页，只有亲手点「让她上线」才启动全部服务；**v1.4.1 把本地模型从 9 个扩到 21 个**，新增 Qwen3-VL-8B-Instruct 独立看图档与一整组 ≤4B 小模型（8GB 显存也能跑），下拉按显存分两档，并按 2026-11-30 Ollama tag 页修正了 Gemma 3 4B 的看图标注；**v1.4.2 修好「curl 能调通、向导却说没返回内容」**：探测请求不再把生成上限卡在 8 个 token，能识别运营商 / 自建网关的推理型接口并自动补 `max_tokens`，粘完整 `/chat/completions` 地址也会自动归一化；**v1.4.3 让「连不上」不再是一句万能话**：网络错误按证书 / DNS / 拒绝 / 超时 / 代理分诊并回显底层原因，另加可选「自签 HTTPS 证书」开关，向导和 AstrBot 运行时都单独信任那张证书；**v1.4.4 清掉「换回云端 AI 却还提示本地模型已就绪」的残留状态**，并修好「AstrBot 实际已启动、UI 却假报失败」——回环探测强制直连、用真实 PID 判活、端口已监听即放行；**v1.4.5 新增「带图自动接管」（可开关、默认关）**：纯文字照旧全走云端主模型、本机零占用，只有真发了图片才按需拉起本地看图模型**整轮直接作答**（不做有损的图片转述），答完静置一会儿自动卸载显存，本地不可用时改走云端识图模型兜底；**v1.4.6 完成免费 AI 清单第三次独立复核**：起因是智谱两款免费模型连续 429，核实结论是「仍免费、未下线，429 是限流不是失效」，同时推翻 11-30 对 Mistral Free mode 的判断（12-01 起不含免费 API 用量、已禁用），纠正「Gemini 只有 Hydrogen 免费」等 5 处旧文案并补录 11 月底集中到期项；**v1.4.7 修好「长数学题在 WebUI 正常、QQ 上却完全没回复」**：真因在 QQ 官方适配器默认用 Markdown 发送，代码块 + LaTeX + 长答案被平台拒收，改走纯文本并给超长答案加图片兜底，同时在状态页写明后台那个 `deepseek/deepseek-flash` 只是内部兼容 ID。QQ 接入、人设、插件、语音、长期记忆、断点续装、状态页、DPAPI 加密等全部沿用原版。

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
5. 产出 `dist\QQBotAI-v1.4.7.exe`，并打印文件大小和 sha256。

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

向导第 2 页「AI 大脑」里选一个服务商预设，会自动填好地址和模型名；也可以直接改成你自己的。预设按《国内外免费AI_API完整清单》**2026-11-30** 版核实、11-30 完成二次独立复核、**2026-12-02 完成三次复核**，现共 **62 个**（服务商 34 / 本地小模型 21 / 本机服务端 4 / 账号登录 3），下拉按**免费口径 + 认证方式**分组，不再只按国内 / 海外分：

- **① 长期免费 · 国内直连**：智谱 GLM-4.7-Flash / GLM-4.6V-Flash（可看图，**仍免费但高峰 429 常见，见「四·九」**）、百度千帆 ERNIE-Speed-128K、讯飞 Spark Lite、美团 LongCat（含识图 + 原生工具调用的 Omni-2603）、腾讯混元 Lite（待补端点）；**硅基流动对话类免费已取消**，只剩工具类 0 元模型
- **① 长期免费 · 海外（多数需代理）**：Groq（gpt-oss-120b / 20b、qwen3.8-27b）、Google Gemini 免费层（Hydrogen 与 3.x Flash / 2.5 系列共 15 个，Carbon / Argon / Neon 排除）、OpenRouter `:free`、Cloudflare Workers AI、NVIDIA NIM、SambaNova；**Mistral Free mode 已于 2026-12-01 移出本组**（免费档不含 API 用量，下拉已禁用，见「四·九」）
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

## 四·五、运营商 / 自建网关接口（curl 能通、向导却报「没返回内容」）

典型现场：联通云这类网关给的地址是 `https://xxx:8443/v1/chat/completions`，模型名类似 `DeepSeek-V4-Flash`。命令行里 `curl -k -X POST ...` 能收到正常正文，但向导第 2 页点完检查，API Key 框红字写：

```
检查饭票时遇到了问题：接口连上了但没返回内容：可能模型读不到 user 正文，或免费额度已用完。换个模型名试试
```

**这不是 Key、不是额度、不是代理，也不是模型名的问题**。翻那份 curl 的响应就能看出来：`message` 里除了 `content` 还有一个很长的 `reasoning`，`usage.completion_tokens=164` 里绝大部分是思考。而安装向导为了省 token，给探测请求硬写了 `max_tokens: 8`——推理型模型把 8 个 token 全花在思考开头就被 `finish_reason=length` 截断，正文 `message.content` 还是空的。curl 没带 `max_tokens`，服务端用自己的默认值，所以一切正常。顺带那句「免费额度已用完 / 换个模型名试试」纯属误导，已撤掉。

**v1.4.2 改了四件事**

| 改动 | 效果 |
| --- | --- |
| 探测请求的 `max_tokens` 从 8 提到 **2048** | 只是「允许生成多长」的上限，模型自己 stop 了就停，**不会多花 token**；但足够容下「思考 + 正文」两段 |
| 探测识别 `reasoning` / `reasoning_content` / `thinking` 字段 | 成功后把「这是推理型接口」记进 `state.ai_thinking`，写 AstrBot 配置时自动给 `provider.custom_extra_body` 补 `max_tokens=2048`，**不靠猜模型名**（`DeepSeek-V4-Flash` 里没有 qwen3 / r1 字样）；`-instruct` 独立权重仍排除 |
| 空正文按三种真实原因分诊 | 预算截断（`finish_reason=length`）／思考放在非标准字段导致 `content` 恒空（Ollama 那种）／普通空响应，各给各的处理建议，不再甩锅给额度 |
| Base URL 自动归一化 | 直接粘 curl 里完整的 `/v1/chat/completions` 也能用，自动截到 `/v1`，不会拼成 `…/chat/completions/chat/completions` 然后 404 |

**怎么填**：Base URL 填到 `/v1` 为止（粘完整地址也会被纠正），模型名照服务商给的填，Key 照常。其余不用动。改过设置后「改 AI 设置 / key」会重新探测并刷新这个标志。

**自签证书的坑**：curl 里的 `-k` 是「跳过证书校验」。Python 的 urllib 走 Windows 系统根证书库，不会跟着跳；如果向导报「接口的 HTTPS 证书不被 Windows 信任」，把服务商的 CA 装进「受信任的根证书颁发机构」，或改用 `http://` 地址。**本包不会为了图省事替你关掉证书校验**。

> 这条链路在 Linux 沙盒里用真实响应形状做了回归（含 `reasoning` + `content`、`finish_reason=length`、字段分离、完整 URL 归一化、自签证书报错、写配置与自检），但**没有该运营商网关的真机凭据**，最终以你在 Win11 上点一次检查为准。

## 四·六、「连不上这个 AI 接口」——网络层排查（v1.4.3）

先分清两个完全不同的报错：

| 报错 | 层级 | 含义 |
| --- | --- | --- |
| 接口连上了但没返回内容 / 正文是空的 | **HTTP 200 已收到** | 见「四·五」，推理型模型预算被截，v1.4.2 已修 |
| 连不上这个 AI 接口 / 证书不被信任 | **TCP/TLS 都没通** | 跟模型、Key、额度、`max_tokens` 全都无关，旧版也有这句万能话 |

第二种以前最坑人：`check_ai` 的 `URLError` 分支一律回「检查地址、本机服务是否已启动，或运行时代理端口填对没有」，把底层异常整个吞掉，用户和我们都只能瞎猜。**v1.4.3 把它拆开了**，错误里会带「底层原因：」和脱敏后的原始异常：

| 底层原因 | 提示 |
| --- | --- |
| `CERTIFICATE_VERIFY_FAILED` | 自签证书；勾「接口用了自签 HTTPS 证书」或装 CA |
| `getaddrinfo failed` / 11001 | 域名解析不了，地址打错或 DNS 不通 |
| `ConnectionRefused` / 10061 | 端口没监听；本机地址会明确写「那个本地中转还没启动」 |
| `timed out` / 10060 | 防火墙 / 非标准端口（常见 8443）被拦 |
| `proxy` / tunnel | 代理连不上，提示把代理框留空直连 |
| 其它 | 也把原始原因回显，不再甩万能话 |

**最常见的两条，先做这两步再谈别的**：

1. **把「运行时代理」清空**。这个字段之前给海外 AI 填过 `10808` 的话，会一直留着；运营商网关 / 内网 / `127.0.0.1` 本地中转都不该走代理。代码只对 `127.0.0.1`/`localhost` 强制直连，对 `aigw-gzgy2.cucloud.cn` 这种域名不会，所以留着代理就会连不上。
2. **如果 Base URL 填的是 `http://127.0.0.1:5226` / `8163` 这类本地中转端口**，先确认那个中转服务真的开着。报错里会直接写「本机 127.0.0.1:xxxx 没有服务在监听」。

**自签 HTTPS 证书**：命令行 `curl -k` 能通、这里不行，就是因为 Python 走系统根证书库、不像 `-k` 那样跳过校验。第 2 页新增了 **「接口用了自签 HTTPS 证书」** 勾选（默认关），勾上后：

- 向导探测用这个开关构造不校验的 opener，**只作用于这一条请求**，不改全局 ssl 默认值
- 「改 AI 设置」保存时，安装器抓下网关那张证书写成 `astrbot\certs\gateway-ca.pem`
- 启动 AstrBot 时给进程加 `SSL_CERT_FILE=<该文件>`。AstrBot 的 `create_proxy_client()` 会用它 + certifi + 系统根证书库一起校验——**只额外信任这一张，不关全局校验**，也不需要常驻反代进程或改 AstrBot 源码
- 开关关掉会自动删掉那个 PEM，不再信任旧证书

抓证书走直连 socket；必须走代理才能访问的网关会 soft 失败（日志写明），这种请改用服务商提供的 `http://` 地址或手动把 CA 装进系统。公网正规服务别勾这个。

> 判断热更新有没有生效：点一次检查饭票，**报错里出现「底层原因：」就是新代码**；还是那句「检查地址、本机服务是否已启动…」就说明安装目录里的 `app\` 没同步成功（多半是状态页窗口没关导致文件占用），按「七、热更新」重做一遍。

## 四·七、换回云端 AI 后的本地模型提示 / AstrBot 假失败（v1.4.4）

**现象一**：之前装过 `qwen3-vl:8b-instruct`，后来换成运营商网关或其它云端 AI，状态页顶部仍写「本地模型 qwen3-vl:8b-instruct 已就绪…」。

**结论**：这是**文本显示层的残留状态**，不是偷偷启动了 Ollama。但旧逻辑确实留了个让人不放心的尾巴——`state.json` 里的 `local_model_status` 在切换 AI 时没清掉，`/api/info` 又无条件回显，前端也就无条件渲染。

「让她上线」会不会把本地模型拉起来？**换到云端后不会**。`step_runtime_local_model` 用 `local_model.runtime_target(state)` 判断，只认指向 `127.0.0.1:11434` / `localhost:11434` 的 Ollama 端点；云端、`127.0.0.1:5226` 这类其它本地中转、LM Studio `1234` 都返回 `skipped`，不装 Ollama、不 pull 权重、不 spawn 服务。v1.4.4 又收紧了一层：**当前 AI 不指向 Ollama 时，「让她上线」的启动步骤里连「本地模型」这一步都不加入**，改设置 / 重连的 `_restart_steps` 也不会把它补回来。`is_ollama_endpoint()` 只认 11434，不会把别的本机端口误当 Ollama。

v1.4.4 的四层清理：

| 位置 | 改动 |
| --- | --- |
| `server._ai_state` | 按当前预设 / Base URL 算出 `local_model_active`；云端时直接下发 `local_model_status=None`（LM Studio / vLLM 这类 `region=local` 仍保留「需自己起服务」的 manual 提示） |
| `server.handle_keys` | 保存新的 AI 参数后，若已不指向 Ollama，清掉旧的 `local_model_status` / `local_model_released`；`local_model_pid` / `exe` 保留给 `stop_all` 正确释放本项目起过的 Ollama |
| `installer.step_local_model` / `step_runtime_local_model` | 云端 / 非 Ollama 分支顺手清残留状态，热更新后的旧实例重跑一次「改 AI 设置」也会自愈 |
| `app/web/app.js` | `localModelHint()` 先看 `S.info.local_model_active`，前端不再单独信任 state 里的旧值 |

**现象二**：点「让她上线」卡在「启动 AstrBot」并显示失败，但后台其实已经起来了；关掉窗口重新打开又一切正常。

**根因不是 AstrBot，是启动流水线的判定**：① `ensure_astrbot` 从 `state.pids` 里读 PID 判活，进程已起而 pids 还是旧值时 `alive()` 立刻 False，`wait_http` 第一次失败就抛 `InstallError`；② `urllib` 默认 opener 会读 Windows 系统代理 / 残留 `HTTP_PROXY`，把 `127.0.0.1` 的 dashboard 也发给代理，明明在监听却探不到。关掉窗口后 `_starter` 归零、状态页改按 `find_processes` 判断，所以「重开就好」。

v1.4.4 三处修复：

- `start_astrbot()` / `start_napcat()` 的**返回 PID** 直接用于 `alive()`，不再绕可能滞后的 `state.pids`
- 新增 `services.loopback_opener()`：回环地址强制不走代理；`wait_http` 对默认 opener 自动切换，AstrBot / NapCat 显式启用
- 新增 `tcp_fallback`：HTTP 探测失败但回环端口已监听、进程还活着，就判启动成功并记一条日志；端口不通 / 进程退出仍按真失败处理

不改 AstrBot 本体、不加常驻进程、不破坏纯手动启动。判断热更新生效：换回云端 AI 后顶部不再出现本地模型提示；点「让她上线」不再卡在 AstrBot 那一步，日志里出现「AstrBot 后台已就绪（PID=…）」。

## 四·八、带图自动接管（B 本地为主 · A 云端兜底，v1.4.5）

**解决的问题**：主模型是纯文本时，发图片会报「不支持 image_url」。最直觉的做法是让看图模型把图**转述**成一段文字再交给主模型，但转述是有损压缩——分式、上下标、矩阵、几何辅助线会被压成散文，公式一错主模型就基于错误前提一本正经算错，而且这种「静默错」比直接报错更难发现。实测 `qwen3-vl:8b-instruct` 答高数题全对，那更不该让它只当翻译：**同样一次本地推理，让它整轮直接答题严格优于转述**（少一次云端调用、零信息损失）。

**为什么不做「本地 8B VL 常驻转述」**：转述本身就是一次完整多模态推理，8B 权重约 6.5GB 显存照样占满，云端那次也没省，还多一层信息损失——成本上被严格支配。v1.4.5 改成按需整轮接管。

### 在哪开

向导第 2 页「备用模型」卡片最下面 → **「带图自动接管（B 为主 · A 兜底，默认关）」**。开启会自动一并打开 L3 智能额度路由（L1 直连时 AstrBot 把 `modalities=[]` 判成「支持所有模态」，带图会原样发给不识图的主模型；只有网关能做能力路由）。可选项：

| 选项 | 默认 | 说明 |
| --- | --- | --- |
| 本地看图模型 | `qwen3-vl:8b-instruct` | 下拉列出全部本地视觉预设，8G 显存可选 4B / 2B 档 |
| 答完多久卸载显存 | 60 秒 | 10–3600 秒；连续发图不会反复加载 6.5GB |
| 云端看图兜底 | 开 | 本地没起 / 没权重时接手；若「备用模型」里已有任意云端识图模型，优先用它 |
| 兜底预设 + 它的 API Key | `glm-4.6v-flash` | Key 单独走 DPAPI，日志不打印；留空沿用已保存的 |

### 请求怎么走

| 请求 | 路由 | 本机消耗 |
| --- | --- | --- |
| 纯文字 | **原样**走主模型 + 备用（L3 正常调度） | 零：不碰 Ollama、不占显存 |
| 带图 · 本地可用 | 本地 VL 插到候选最前，**整轮直接作答** | 仅这一轮加载权重，答完 60 秒卸载 |
| 带图 · 本地没起 / 没权重 / 失败 | 不下载、不报错，自动落到云端识图模型 | 零显存；图片出本机（仅兜底时） |
| 全都没可用 | 返回「没有满足能力且可用的模型」 | — |

实现细节：网关的 `capabilities_from_body()` 只在 content 里真有 `image_url` 块时触发；`capable()` 把不识图的主模型过滤掉，**绝不把带图请求降级到纯文本模型**。带图请求走 `prefer_first` 跳过会话粘性，保证本地优先；本地失败被排除后才轮到云端。人设 / 历史 / 工具全部原样保留（AstrBot 切 provider 只清 `req.model`），换模型不会「突然变另一个人」。本地路由 `quota_scope=none`，不进额度账本、不会被半开探测误加载。

### 生命周期与纯手动启动

- **不写开机自启动**：网关和按需的 Ollama 只在点「让她上线」之后才可能出现；双击图标只打开状态页。
- 安装 / 改设置时只**预下载权重**，不验证应答（验证会加载 6.5GB），装完立刻卸载并停掉本项目自己起的 Ollama。
- 带图请求到达 → 按需起 Ollama（复用已运行服务、不重复启动）+ 检查权重 → 整轮作答 → 空闲计时器发 `keep_alive=0` 释放显存。
- 点「暂停聊天」：卸载权重 + 按 PID 路径核验，**只停本项目自己起的** Ollama；你自己托盘里的服务不碰。
- 云端兜底 Key 与每条备用的 Key 一样单独 DPAPI 加密，`state.json` 不含明文。

顺带修了一个真问题：目录里「未查到（同系 GLM-4.7 为 200K）」这种**描述性上下文字段**以前会被 `parse_context_tokens` 把型号里的 `4.7` 读成 4 token，再用 `4×0.8` 去卡请求，把完全能用的云端识图模型误判成「上下文不够」踢出候选——A 兜底就是这样失效的。现在这类文案一律返回「未知、不拦」。

**验收**：开 L3 + 带图接管 → 点「让她上线」→ 发纯文字（回得快、显卡不动）→ 发一张带公式的题（本地模型整轮作答，`ollama ps` 能看到 `100% GPU`）→ 静置 60 秒后 `ollama ps` 只剩表头 → 点「暂停聊天」后 `nvidia-smi` 显存回落。日志里能看到 `[看图] 本地视觉模型 … 已就绪，整轮由它直接作答` 与 `带图会话空闲超过 60 秒，已卸载…`。

**边界**：VL + AstrBot 的「多模态数组 + 网关」组合未在 Win11 真机实机验证过，若带图回「没说什么」先发纯文字确认数组格式是否被端点接受；云端兜底预设没填 Key 时，本地不可用会提示「没有可用模型」，请在向导里填上或改用已配好的云端识图备用。

## 四·九、免费 AI 清单三次复核（v1.4.6，2026-12-02）

**起因**：把 `智谱 GLM-4.6V-Flash` 当「带图自动接管」的云端看图兜底时，它和 `GLM-4.7-Flash` **都返回 429**，怀疑免费模型已失效。重新独立检索官方页与 2026-12-01 前后材料后，结论是：

> **两款都还在、都还免费，没下线。429 是限流 / 平台侧过载，不是额度耗尽、不是 Key 错。别删预设、别换 Key。**

### 官方证据链

| 来源 | 关键内容 |
| --- | --- |
| 智谱官方发布页 | GLM-4.7-Flash 上线并「供免费调用」，替代 GLM-4.5-Flash；4.5-Flash 2026-01-30 下线后请求自动路由到 4.7-Flash |
| 2026-12-01 官方定价页免费清单 | 文本：4.7-Flash、GLM-4-Flash-250414、GLM-Z1-Flash；视觉：4.6V-Flash、GLM-4V-Flash、4.1V-Thinking-Flash。当日 4.5-Flash 移出、4V-Flash 重新标免费 |
| 智谱官方文档《错误码》 | HTTP 429 对应 **1302**（账户速率限制）、**1305**（该模型当前访问量过大）、**1308/1310**（周期上限）、**1113**（账户欠费），处理分别是「控制请求频率」「稍后再试」「等待重置」「充值」 |
| 官方免费模型指南页 | 只写 200K 上下文与调用示例，**未公布免费档并发数值**；控制台「速率限制」页才是准数 |
| 第三方 2026-09-18 一手实测 | 同一 Key 对 4.7-Flash 连发 5 次短问答 4 次 `code:1305`；4.6V-Flash 连发 6 次挂 2 次。同 Key 同时段**未标免费的 GLM-4-Flash 四次全正常、800–960ms** |

**正确处置**：按 `Retry-After` 退避、降并发、把请求串行化；把智谱排进 L1/L3 备用链让 429 自动接力到 Groq / OpenRouter / 本地小模型；不要重试风暴，也不要因 429 把它标成「已失效」。L3 的 `classify()` 已按数值 + 关键词区分「短限流」与「日耗尽」。

### 本次推翻 / 修正的 5 处旧文案

| 项 | 11-30 写的 | 12-02 结论 |
| --- | --- | --- |
| **Mistral Free mode** | 「仍在、免绑卡，只是不公布额度数字」 | **2026-12-01 起免费档不含任何免费月度 API 用量**（额度拆成自家 Vibe/Studio 与第三方 API 两笔独立账）。8 月「Experiment 计划含 API」教程已过时 → 从 `permanent` 降为 `expired` 并禁用下拉。官方 tier 页本轮未能直连复核，按多来源一致性判定并写明证据边界 |
| **Gemini 免费层** | 「4 系列唯一免费层是 Hydrogen」 | **不是唯一**：12-01 周报确认 Hydrogen 与 3.8 / 3.6 / 3.5 Flash-Lite、2.5 Pro 同享免费层，第三方在列 15 个（含 `gemini-2.5-flash`、`gemini-3.5-flash-lite`、`gemma-4-26b-a4b-it`）；Carbon / Argon / Neon 仍排除。名单来源有冲突，接入前在 AI Studio 确认，报 404 改填 `gemini-2.5-flash` |
| **GLM-4-Flash-250414** | 「是否同步下线待核实」 | **确认仍在 12-01 官方免费清单**，别一并判死；具体编码以控制台模型广场为准 |
| **千帆 11-23 退役** | 「名单未公布，用 ERNIE-Speed 前先查」 | 退役的是 OCR（PaddleOCR-VL / DeepSeek-OCR）、图像（Qwen-Image 系列）、多模态（InternVL3-38B）等 7 款，**不含 Speed / Lite**；长期免费档仍在、约 QPS 50 |
| **Spark Lite** | 「QPS=2、永久免费」 | QPS=2 正确，但「0 元单价」不等于无限量：**个人免费包 200 万 Token / 有效期 1 年**，实名再送 20 万 |

另外：GitHub 官方文档**再次确认** GitHub Models 7-30 全部退役（playground / 目录 / 推理 API / BYOK，改指 Azure AI Foundry），12-01 个别聚合表仍写「长期有效」属过时；OpenAI 11-25 公布 12 月起 Chat/Work/Codex 共用一个 token 池、按 token 计量，$5 赠金仍无一手佐证；补录 11 月底集中到期项（智谱 AutoClaw 活动 1 亿 Token 清零、Fireworks Glimmer 免费微调结束、Gemini 4 Carbon 首发优惠到期、Novita / Maritaca / Inference.net 免费档关闭）——**活动额度清零 ≠ 常驻免费模型下线**。

### 对「带图自动接管」的实操影响

`zhipu_vl` 仍是默认云端 A 兜底、仍免费可用，但高峰 429 会让「本地没起 → 云端兜底」这一跳也失败。建议三选一：

1. **最稳**：保留本地 B 档（`qwen3-vl:8b-instruct` 等），发图本就不走云端；
2. 备用列表加一条**云端识图**备用（如 Groq `qwen/qwen3.8-27b`，注意它是 **preview**、可能短期下线），网关会优先用你配的那条；
3. 保留智谱兜底但接受偶发 429 —— 网关按 `Retry-After` 退避，不会把原图回灌给不识图的主模型。

代码同步：`app/ai_catalog.py`（`VERIFIED=2026-12-02`、`PATCHES` / `EXTRA` / `AVOID_LIST` / `GRANT_LIST`）、`app/web/app.js` 的「怎么填」全文、`tests/test_ai_catalog.py` 新增 `Recheck20261202Test` 10 项防回流回归、新增《免费AI清单三次复核说明.md》。**仍标「待核实」**：Mistral 官方 tier 页、Anthropic 订阅额度、OpenAI 数据共享换额度、HF $0.10/月、阶跃 Step Plan、Fireworks 首注赠额精确值；商汤 SenseNova / 天翼星辰 / Spark X2.6 等新入口端点未核实，一律只写在帮助里、不做预设。

## 四·十、长数学题在 WebUI 正常、QQ 上却完全没回复（v1.4.7）

### 现象与判定

同一个模型、同一道题：AstrBot 的 WebUI 聊天测试能把完整解答（含 ```markdown 代码块与大量 LaTeX）显示出来，发到 QQ 却**一条都不回**；普通聊天、非难题的图片都能正常输出；把后台 `max_tokens` 一路调到 `163840` 完全没有效果。

> **调 `max_tokens` 是找错方向了**。它只控制「模型最多生成多长」，而 WebUI 已经证明模型把完整答案生成出来了。问题发生在**答案生成完之后、从 AstrBot 发到 QQ 平台这一步**，把预算调大反而让回复更长、更容易被平台拒收。建议调回 `2048`–`4096`，过大的值有些网关还会直接拒绝或按自身硬上限截断。

### 根因：QQ 官方适配器的 Markdown 通道

AstrBot 4.29.3 的 QQ 官方（WebSocket）适配器默认 `use_markdown: True`，发送时构造 `msg_type=2` + `MarkdownPayload(content=plain_text)`。数学题答案的典型形态——**一个 ```markdown 围栏代码块 + 大量 `\frac` / `\[` / `\]` 反斜杠**——正好是这条通道最容易拒收的内容。QQ 开放平台《发送单聊消息》错误码表列有 `40034011`（无效的 markdown 内容）、`40054007`（消息长度超限）、`40054018`（消息过长或异常），群消息接口同样适用。

AstrBot 的 `_send_with_markdown_fallback()` **只在错误文案含「不允许发送原生 markdown」时才回退到纯文本 `content`**，其余 `ServerError` 一律 `raise`；随后 `respond/stage.py` 把发送异常包在 `try/except` 里，只打一行 `Failed to send the message chain` 就继续——用户侧看到的就是「完全没回复」，而日志里其实有记录。WebUI 聊天测试**不走平台适配器**，所以同一条答案正常显示，这正是两者唯一的差异点。

### v1.4.7 做了什么

| 改动 | 效果 |
| --- | --- |
| `platform` 里本包管理的 `qq_official` 适配器显式 `"use_markdown": false` | 回复走 `msg_type=0` 纯文本 `content`，绕开 Markdown 语法/模板校验 |
| `verify_wire_defaults` 新增 `_ensure_qq_delivery()` + 复核 | AstrBot 启动时会把缺掉的顶层键用默认值合并回来（`use_markdown=True` / `t2i=False`），启动前再修一次，不会被悄悄改回去 |
| 缺键时补 `t2i=True` / `t2i_word_threshold=800` / `t2i_strategy=remote` | 超过 800 字的纯文本由 AstrBot 原生 t2i 渲染成图片（富媒体 `msg_type=7` 上传），绕开文本 `content` 长度上限；`remote` 渲染失败会自动回退本地 PIL |
| 分段回复**保持关闭** | 不引入刷屏与多条延迟；AstrBot 原生分段对「超过阈值的长文本」反而不拆，靠它救不了长答案 |
| 状态页新增「当前实际调用的 AI」 | 显示真实模型名与接口地址，并说明后台 `deepseek/deepseek-flash` 只是内部兼容 ID |

`t2i` 三个键**只在 `cmd_config.json` 缺键时补**，你在 AstrBot 后台显式关掉 `t2i` 或把阈值调大不会被覆盖。短回复（<800 字）仍是纯文本，普通聊天体感不变；只有长答案才转图片，公式文本原样保留在图片里（不排版成公式，但不会再「没回复」）。

### 那个 `deepseek/deepseek-flash` 是什么

你截图顶栏的这个名字**不是当前在用的 AI**，是 `configs.py` 里的 `CHAT_PROVIDER_ID`。它和 `SOURCE_ID="deepseek_source"` 一样是为**热更新兼容**保留的内部稳定 ID：旧安装的 `cmd_config.json` 里 `agent_runner.config.model.provider_id`、`fallback_provider_ids`、`default_image_caption_provider_id` 全都指向它，改了会让已装实例的配置链断掉。真正决定走哪家的是 `ai_base_url` / `ai_model` / Key，AstrBot 后台的下拉偏偏显示这个 ID，所以容易误会。

状态页现在直接把**实际模型名和接口地址**写在「遇到问题」上方；`configs.py` 顶部注释也写明了这一点。想让后台也显示真实名字，只能换 ID，代价是旧实例需要重新写整份配置——目前不建议。

### 已装实例怎么修（不重新构建也能用）

1. 打开 AstrBot 后台（`http://127.0.0.1:6185`）→ 平台适配器 → QQ 官方机器人 → 关掉 **use_markdown**（或直接编辑 `astrbot\data\cmd_config.json`，在 `platform` 里本包那条适配器加 `"use_markdown": false`）
2. 若答案仍很长，在后台 → 设置 → 常规里打开 **文本转图片（t2i）**，阈值 800 左右
3. 把 `max_tokens` 从 `163840` 调回 `2048`–`4096`
4. 重启 AstrBot（状态页「暂停聊天」→「让她上线」）

热更新到 v1.4.7 后这些值会被自动写入并守住，不用手动改。

### 验收

发一道高数题图片 → QQ 上能收到完整解答（长答案为图片，短答案仍为文字）；普通聊天秒回、不变图片；AstrBot 日志里不再出现 `Failed to send the message chain`。若仍无回复，看 `data/logs/astrbot.log` 里 `Prepare to send` 之后有没有 `[QQOfficial] 回复消息失败` 和具体错误码——那能一次定位是长度、频控还是富媒体上传问题。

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
| curl 能调通，向导却说「接口没返回内容」 | 推理型网关（`reasoning` 字段）：v1.4.2 已把探测预算提到 2048 并自动补 `max_tokens`。Base URL 填到 `/v1` 为止。见「四·五」 |
| 向导报「连不上这个 AI 接口」 | 与 Key / 额度 / 模型名无关，是 TCP/TLS 没通。**先把运行时代理清空直连**，再确认本地中转端口的服务开着；v1.4.3 的报错会带「底层原因：」。`curl -k` 能通就勾「接口用了自签 HTTPS 证书」。见「四·六」 |
| 怎么不删 DaFeiYu 文件夹升级 | 关掉状态页窗口 → 双击新版 exe（认回原目录、只同步 `app\`）→ 状态页版本号变了 → 点一次「改 AI 设置 / key」直接保存重跑配置。Key、聊天记录、人设、插件全保留；不要点卸载、不要在路径页填新目录 |
| 换成云端 AI 后还显示「本地模型已就绪」 | 旧状态残留，不会因此启动 Ollama。v1.4.4 会按当前 AI 过滤并清理；热更新后重跑一次「改 AI 设置」也会自愈。见「四·七」 |
| 卡在「启动 AstrBot」、显示失败，重开窗口却正常 | 旧版用滞后的 `state.pids` 判活 + 回环探测被系统代理劫走。v1.4.4 改用真实 PID、强制回环直连、端口监听即放行；重开窗口之所以好，是因为状态页改按进程扫描判断。见「四·七」 |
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
