# 免费 AI 清单二次复核说明 · 2026-11-30

> 复核对象：`app/ai_catalog.py`（`AI_PRESETS` 的选型元数据、`AVOID_LIST`、`GRANT_LIST`）与 `app/web/app.js` 里用户可见的「怎么填 · 免费口径」全文。
> 复核方式：不复用上一轮结论，重新独立检索厂商官方页 + 2026-11 第三方汇总，逐条对照。凡拿不到一手佐证的，一律标「待核实」而不是替厂商补数字。

## 一、结论速览

| 项 | 复核前 | 复核后 |
| --- | --- | --- |
| 预设总数 | 50 | 50（未增删预设，缺端点的入口只记入清单） |
| ① 长期免费层预设 | 16 | **15**（硅基流动改②类） |
| 避坑清单 | 8 条 | **13 条**（补 11 月下旬 4 项退役 + 硅基流动） |
| 赠额/试用清单 | 14 条 | **20 条**（补 6 个遗漏入口） |
| 实质性修正 | — | **4 处** |
| 口径冲突 / 未独立复核 | 0 处标注 | **6 处明确标注** |

一句话：**主干结论站得住**（智谱、GitHub Models、Meta Llama、Cerebras、Cloudflare、OpenRouter、Groq、Gemini Hydrogen、LongCat、SambaNova 都被官方页证实），**但有几条会直接误导选型的旧文案被证伪**，另外漏掉了 2026 年 11 月下旬刚发生的一批退役/活动到期。

---

## 二、被官方页证实、原样保留的

| 条目 | 核实来源 |
| --- | --- |
| 智谱 GLM-4.7-Flash（200K）、GLM-4.6V-Flash 输入/输出/缓存全免费 | 智谱开放平台定价页（另列 GLM-5.3 旗舰） |
| GLM-4.5-Flash 2026-01-30 下线、请求自动路由 4.7-Flash | 百度百科 GLM-4.7 系列（记 2026-01-20 起 4.7-Flash 替代） |
| GitHub Models 2026-07-30 整体退役，含存量用户、推理 API 与 BYOK | GitHub Blog《GitHub Models is now retired》，并记载 7/1 公告退役计划 |
| Meta Llama API 2026-07-06 结束公共预览 | Llama 官方《Llama API: how to use Llama from your code》FAQ |
| Cerebras 无常驻免费层；绑卡得一次性 $5、激活后 30 天到期；仅 gpt-oss-120b / Qwen 3.8 27B | Cerebras Inference Pricing；FreeInference 2026-11-29 复核 |
| Cloudflare Workers AI 每日 10,000 Neurons、UTC 00:00 硬重置、超限直接报错 | Cloudflare 开发者文档 Pricing |
| OpenRouter `:free` 20 RPM / 未充值 50 RPD / 累计充值 $10 后 1,000 RPD | BenchLM 读 OpenRouter API limits（2026-11-23）；补充：按账户不按 Key、负余额连 `:free` 也 402 |
| Groq 免费层 30 RPM / 1K RPD / 8K TPM / 200K TPD；Llama 3.1 8B、3.3 70B 于 2026-08-16 下线 | 读 Groq 官方速率页（2026-10-27）；并确认 `qwen/qwen3.8-27b` 是自助模型里**唯一**支持图像输入的一款 |
| Gemini 4 Hydrogen 在 Gemini API 免费层可用、1M 上下文 | Google AI Studio《What's new in Gemini 4 Hydrogen》 |
| 美团 LongCat 初始 5,000,000 Token/天、反馈刷新每日最多 120,000,000；Omni-2603 于 2026-03-11 发布、支持原生语音 Function Call | LongCat API 开放平台官方更新日志 |
| SambaNova 20 RPM / 20 RPD / 20 万 Token 每日 | GitHub 免费 LLM API 汇总，2026-11-13 复核官方 rate-limits 页 |
| 千帆 ERNIE-Speed/Lite/Tiny、讯飞 Spark Lite、腾讯 Hunyuan-Lite 属零费率永久免费 | ai-tokens.cn《免费 Token 套餐全景（2026-11 版）》12 个零费率清单 |
| 阿里百炼 / 火山方舟 / Kimi / 千帆赠额、Cohere Trial 每月 1000 次 | CNESA 2026-11-21 周报、AI Atlas 2026-11-29 总表 |

> 顺带纠正一个第三方误传：CNESA 周报与 AI Atlas 都写「美团 LongCat 每日 5000 万 tokens」，但 LongCat 官方更新日志写的是**初始 500 万/天、最高 1.2 亿/天**。清单原本就是对的，已在 `caveat` 里注明别照抄第三方数字。

---

## 三、被证伪并已修正的 4 处（会直接影响选型）

**1. 硅基流动：对话类 LLM 免费已取消** ⚠️ 影响最大
- 原写法：`tier=permanent`，「免费 LLM 列表内模型在平台限速内免费」「32K 上下文」，预设默认模型是 `Qwen/Qwen2.5-7B-Instruct`（对话模型）。
- 复核：2026-11 零费率清单明确写「硅基流动『9B 以下永久免费』是聚合平台自身政策，且**对话类小模型免费已取消，现仅工具类 0 元模型可长期用**」；2026-10-14 第三方核验同样写「现在长期免费的是 embedding、语音、OCR、翻译、生图类模型」；CNESA 周报补充「14 元代金券存在但国内站实测返回 402，免费模型调用可能需充值」。
- 改法：`tier` 改为 `grant`，免费说明改为「14 元注册券 + bge-m3 / bge-reranker-v2-m3 / PaddleOCR-VL / Kolors 等工具类 0 元」，并明确提示默认模型属对话类、要长期免费对话改选智谱 GLM-4.7-Flash。前端「① 长期免费层」里把它移出，改在 ②③ 组说明。

**2. MiniMax：不是「完全无免费」，而是有一次性 15 元新客券**
- 原写法：`tier=paid`，「官方按量计价页未列任何新用户赠额或免费模型，核实结论为『无免费 API』」。
- 复核：CNESA 2026-11-21 周报 B 档列「MiniMax 15 元代金券」；FreeAI Dog 收录写「新用户注册自动赠 15 元、券面有效期至 2026-12-31、需个人实名、免绑卡、约 20 RPM、无永久免费模型」。
- 改法：`tier` 改为 `grant`，注明属②类赠额而非长期免费层，并标注「该额度来自第三方汇总，官方定价页本次未直接读到，接入前复核控制台券包」。

**3. 讯飞 Spark Lite：是 QPS=2，不是 20/40 并发**
- 原写法：「个人 20 万 Token / 20 并发、企业 100 万 Token / 40 并发」。
- 复核：2026-11 多方口径为「0 元/百万 Token、QPS 上限 2、个人实名再送 20 万 Token 免费包」，AI Atlas 也写 QPS=2；「约 8K 上下文」仍缺官方定价页佐证。
- 改法：免费说明改按 QPS 表述，caveat 注明旧并发口径已更正、上下文仍待核实。

**4. GitHub Models 公告细节**
- 原写法：「7/16、7/23 先做熔断演练」。
- 复核：GitHub 官方 Blog 写的是「This completes the retirement we announced on **July 1**」，没有 7/16、7/23 的说法。
- 改法：改为「7/1 公告退役计划、7/30 整体退役」。主结论（已停用、含存量用户）不变。

**另有 2 处措辞收窄**：智谱原写「GLM-4.5-Flash 与 GLM-4-Flash 旧编码已于 2026-01-30 下线」，但一手资料只证实 GLM-4.5-Flash；`GLM-4-Flash-250414` 在 2026-11 零费率清单里仍被列为「老牌稳定款」，故收窄为单指 4.5-Flash，并把 4-Flash 标「待核实」。另外官方定价页写「调用 API 不强制实名」，CNESA 周报却写「需实名、约 30 QPS」，实名口径存在分歧，已改为「以控制台当日为准」。

---

## 四、补录：2026 年 11 月下旬的变动与遗漏入口

原清单 `AVOID_LIST` 停在「阶跃星辰 2026-11」，**完全没有覆盖最近 7 天的变动**。据 CNESA 2026-11-21 周报补进 `AVOID_LIST`：

| 日期 | 事项 | 处理 |
| --- | --- | --- |
| 11-23 | 百度千帆 7 款模型退役（名单未公布） | 用 ERNIE-Speed-128K 前先查控制台在架状态；前端 ① 组也加了提醒 |
| 11-25 | 阿里云百炼 `qwen4-max-preview` 预览期结束 | 改 qwen-plus 等在架正式型号 |
| 11-27 | PPIO 派欧云 3 款模型下线 | 按控制台在架型号改 |
| 11-30 | 百炼 Token Plan 新客首购 5 折活动结束 | 注明是促销结束、不是免费额度失效 |

补进 `GRANT_LIST` 的遗漏入口（**都没有做成预设**，因为本次没拿到可核对的 Base URL / 模型名，绝不凭空编）：

- 腾讯混元 Lite / TokenHub：长期免费层（256K）+ 新人每模型 100 万 Token / 1 年（活动截至 2026-12-31）。原清单只记了赠额、漏了长期免费层。
- 魔搭 ModelScope：50+ 开源模型每天 2000 次免费调用、单模型上限 500 次，免信用卡。
- 书生·浦语 InternLM：每月 100 万输入 + 300 万输出 Token，10 RPM。
- 硅基流动 14 元券、MiniMax 15 元券、百川智能 80 元赠金 / 小米 MiMo 免费体验额度（数值待核实）。

---

## 五、口径冲突与未能独立复核的（保留原文，但明确标注）

这些**没有改数值**，只在 `caveat` / 文案里加了风险提示：

| 项 | 状态 |
| --- | --- |
| OpenAI「新号 $5」 | 清单判「早已取消」，但 AI Atlas 2026-11-29 仍列「$5 / 3 个月」。两个来源冲突，本次未取得 OpenAI 官方一手页 → 标「以注册后控制台余额为准，别预设能白嫖」 |
| Mistral「2026-10-07 删掉每月 $10」 | 2026-11 第三方只说「1 RPS / 500K TPM / 每月 10 亿 Token 属历史社区报告、非当前额度保证」，方向一致，但该日期与旧表述无官方一手佐证 → 标「别当确定事实」 |
| Anthropic Max/Team 每月 $100–500 | 本次未取得一手佐证 → 标「本次未独立复核」，主结论「无常驻免费层」保留 |
| Gemini 4 Carbon / Argon / Neon 无免费层 | Google 官方文档页本次抓取被拦，只有 Hydrogen 在免费层得到官方确认 → 主结论保留，该细分未独立复核 |
| Hugging Face $0.10/月、Together Free 端点、Fireworks / Perplexity 赠额 | 均为第三方汇总口径，未独立复核 → 保留但标注 |
| 阶跃星辰 Step Plan「2026-11 关闭领取」 | **CNESA 2026-11-21 周报根本未收录该条目**，无法证实 → `AVOID_LIST` 标「待核实」、`GRANT_LIST` 状态改「状态待核实」 |
| 智谱是否需实名 | 官方定价页「不强制实名」 vs 周报「需实名、约 30 QPS」 → 标分歧，以控制台为准 |

---

## 六、代码改动清单

| 文件 | 改动 |
| --- | --- |
| `app/ai_catalog.py` | 顶部 docstring 补二次复核说明；`PATCHES` 修正 siliconflow / minimax / zhipu / github_models / openrouter / openai / mistral / groq；`EXTRA` 修正 spark_lite / longcat / longcat_omni / qianfan_free；`AVOID_LIST` 8→13、`GRANT_LIST` 14→20 |
| `app/web/app.js` | 「怎么填」里 ① 国内组 / ① 海外组 / ②③ 组 / ④ 避坑清单 / 能力速查 / 隐性限制 / 选型建议全文同步；标题与末尾补二次复核说明 |
| `tests/test_ai_catalog.py` | 同步 tier / 常量长度断言；新增 `Recheck20261130Test` 6 项回归，防止被证伪的旧文案回流 |
| `README.md` | 「四、能接哪些 AI」补二次复核说明与本文档链接 |
| 本文档 | 新增 |

**没有做的事**：没有新增任何预设（50 个保持不变），没有把第三方数字写成厂商承诺，没有改动任何免费额度的具体数值（除 Spark Lite 的并发→QPS 表述），没有为了「看起来更新」而改动已证实条目。

---

## 七、验证

- `python -m compileall app build/build.py tests` 通过；
- `node --check app/web/app.js` 与 `tests/test_web.cjs` 通过；
- `tests/test_ai_catalog.py` 全量通过（含新增 6 项二次复核回归）；
- 全量 Python 测试：与上一轮对比，失败/错误条目数不变，剩余仍是 Linux 沙盒跑 Windows 专有代码的环境基线项。

> 复核日期 **2026-11-30**。免费政策变动通常不发公告、只改页面；本说明是二手核实材料，接入当天仍请回各厂商 `pricing` 与 `rate-limits` 两页各看一眼。
