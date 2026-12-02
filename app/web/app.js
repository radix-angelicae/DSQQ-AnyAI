"use strict";
// QQBotAI 通用机器人一键包向导。没有构建步骤，纯原生 JS。

const $ = (sel, el = document) => el.querySelector(sel);
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));

async function api(path, body) {
  const opt = { headers: { "X-Token": window.TOKEN } };
  if (body !== undefined) {
    opt.method = "POST";
    opt.headers["Content-Type"] = "application/json";
    opt.body = JSON.stringify(body);
  }
  // 读取状态不能无限等待；耗时操作有更长的等待上限。
  const timeout = body === undefined ? 10000 : path === "/api/repair" ? 900000 : 120000;
  if (typeof AbortSignal !== "undefined" && AbortSignal.timeout) opt.signal = AbortSignal.timeout(timeout);
  let r;
  try { r = await fetch(path, opt); }
  catch (e) {
    if (e.name === "TimeoutError" || e.name === "AbortError")
      return { ok: false, message: "还没等到安装程序回应，操作可能仍在后台进行。请稍后检查结果，不用重复点击。" };
    return { ok: false, message: "没收到安装程序的回应。请关闭窗口，重新双击一键包并选择原安装位置继续。" };
  }
  try { return await r.json(); }
  catch (e) {
    return { ok: false, message: `安装程序返回的内容无法读取（HTTP ${r.status}），请重试并查看日志。` };
  }
}

setInterval(() => api("/api/ping", {}), 3000);
api("/api/ping", {});
window.addEventListener?.("pageshow", () => api("/api/ping", {}));
document.addEventListener?.("visibilitychange", () => {
  if (document.visibilityState === "visible") api("/api/ping", {});
});
window.addEventListener?.("pagehide", () => {
  fetch("/api/window_closed", {method:"POST", headers:{"X-Token":window.TOKEN}, body:"{}", keepalive:true}).catch(() => {});
});

async function copyField(input, feedback, success = "已复制") {
  const value = input.value;
  try {
    await navigator.clipboard.writeText(value);
    feedback.textContent = input.value === value ? success : "内容刚刚更新，请重新复制。";
  } catch {
    input.focus(); input.select();
    feedback.textContent = "无法自动复制，已选中内容，请按 Ctrl+C 复制。";
  }
}

const PAGES = ["选位置", "填 AI", "个性化", "安装", "扫码", "完成"];
const PICS = ["wave", "smile", "wink", "hug", "night", "wave"];
const SAYS = [
  "先给我挑个住处吧：有网、有电，路径别带中文和空格～",
  "选好 AI 就能聊了。云端填 Key，本地模型我来自动下载部署。",
  "想让我是什么性格？这一页可以随便改，不想动直接下一步。",
  "正在把运行环境、模型和插件一件件装好，稍等一下～",
  "快扫码开门，我这边已经准备好啦！",
  "安装完成！去 QQ 上跟我说句「在吗」试试吧～",
];
const STATUS_SAY = "我在这里陪你，今天想聊点什么？";

const S = { page: 0, info: null, progress: null, timers: [], timerGeneration: 0, progressPolling: false };

function clearTimers() {
  S.timers.forEach(clearInterval);
  S.timers = [];
  S.timerGeneration++;
  S.progressPolling = false;
}

function shell(page, title, sub, bodyHtml, footHtml, say) {
  const steps = PAGES.map((n, i) =>
    `<li class="${i === page ? "on" : i < page ? "past" : ""}"><span class="n">${i < page ? "✓" : i + 1}</span>${i === 4 && S.info?.platform === "official" ? "绑定" : n}</li>`).join("");
  const name = S.info?.profile?.name || "小Q";
  $("#app").innerHTML = `
  <div class="shell">
    <aside class="side">
      <div class="brand">QQBotAI 一键包<small>把任意 AI 养进 QQ</small></div>
      <img class="avatar" src="/img/${PICS[Math.max(page, 0)]}.jpg" alt="">
      <div class="bubble">${esc((say || (page < 0 ? STATUS_SAY : SAYS[Math.max(page, 0)])).replace("小Q", name))}</div>
      ${page >= 0 && S.mode === "install" ? `<ol class="steps">${steps}</ol>` : ""}
    </aside>
    <main class="main page-${page}">
      <h1>${title}</h1>
      <p class="sub">${sub}</p>
      <div class="body">${bodyHtml}</div>
      <div class="foot">${footHtml || ""}</div>
    </main>
  </div>`;
}

/** 本地模型自动部署结果：成功一句提示，失败给出可直接照抄的命令，不吓人也不藏问题。 */
function localModelHint() {
  // 当前 AI 与本地模型无关时，即使 state.json 里还留着上次的部署结果也不显示。
  // server 的 /api/info 会按当前预设 / Base URL 给出 local_model_active。
  if (!S.info?.local_model_active) return "";
  const s = S.info?.local_model_status;
  if (!s) return "";
  if (s.manual) return `<div class="note" id="lmhint">${esc(s.hint || "")}</div>`;
  if (s.ok) return `<div class="note" id="lmhint">本地模型 ${esc(s.model || "")} 已就绪，点「让她上线」时会一起拉起（已在运行就复用，不会重复启动），断网也能聊；电脑重启后需重新双击图标并点上线。${s.vision ? "看图已开启，发图片给她试试。" : ""}${s.warning ? `<br><b>${esc(s.warning).replace(/\n/g, "<br>")}</b>` : ""}</div>`;
  return `<div class="msg bad" id="lmhint">本地模型没自动装好：${esc(s.error || "未知原因")}<br>${esc(s.hint || "")}</div>`;
}

/** 居中弹窗确认。opts: {title, body, ok, danger, need}（need 填了就要照着抄一遍才能点确认）*/
function confirmBox(opts) {
  return new Promise((resolve) => {
    const wrap = document.createElement("div");
    wrap.className = "modal";
    wrap.innerHTML = `<div class="card" role="dialog" aria-modal="true" aria-labelledby="mt">
      <h2 id="mt">${opts.title}</h2>
      <div class="mbody">${opts.body}</div>
      ${opts.need ? `<label class="field"><span>想继续，请在下面抄一遍「${esc(opts.need)}」</span>
        <input id="mneed" type="text" autocomplete="off" spellcheck="false"></label>` : ""}
      <div class="mfoot"><button id="mno">取消</button>
        <button id="myes" class="${opts.danger ? "danger" : "primary"}" ${opts.need ? "disabled" : ""}>${esc(opts.ok || "确定")}</button></div>
    </div>`;
    document.body.appendChild(wrap);
    const close = (v) => { wrap.remove(); document.removeEventListener("keydown", onKey); resolve(v); };
    const onKey = (e) => e.key === "Escape" && close(false);
    document.addEventListener("keydown", onKey);
    wrap.onclick = (e) => e.target === wrap && close(false);
    $("#mno", wrap).onclick = () => close(false);
    $("#myes", wrap).onclick = () => close(true);
    if (opts.need) {
      const inp = $("#mneed", wrap);
      inp.oninput = () => ($("#myes", wrap).disabled = inp.value.trim() !== opts.need);
      inp.focus();
    } else $("#myes", wrap).focus();
  });
}

function miniProgress() {
  const p = S.progress;
  if (!p || !p.steps.length) return `<div class="minibar">后台准备中…<div class="bar"><i style="width:3%"></i></div></div>`;
  const done = p.steps.filter((s) => s.status === "done").length;
  const cur = p.steps.find((s) => s.status === "doing" || s.status === "error");
  const label = cur ? (cur.status === "error" ? "后台出错了，到第 4 步看看" : (p.waiting ? "等你填完这页" : cur.title + "…")) : "后台准备好了";
  return `<div class="minibar">后台：${esc(label)}<div class="bar"><i style="width:${Math.max(3, (done / p.steps.length) * 100)}%"></i></div></div>`;
}

function pollProgress() {
  if (S.progressPolling) return;
  S.progressPolling = true;
  const generation = S.timerGeneration;
  let busy = false;
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      const progress = await api("/api/progress");
      if (generation !== S.timerGeneration || !Array.isArray(progress.steps)) return;
      const changed = JSON.stringify(S.progress) !== JSON.stringify(progress);
      S.progress = progress;
      const el = $("#mini");
      if (el) el.innerHTML = miniProgress();
      if (S.page === 3 && changed) renderTasks();
    } finally { busy = false; }
  };
  tick();
  S.timers.push(setInterval(tick, 1500));
}

// ---------------- 第 1 页：位置 ----------------
function pagePath() {
  S.page = 0;
  shell(0, "欢迎使用 QQBotAI", "先选一种 QQ 接入方式，再为她选个住处。", `
    <fieldset class="platform-choices"><legend>QQ 接入方式</legend>
      <label class="platform-choice"><input type="radio" name="platform" value="napcat" ${S.info.platform !== "official" ? "checked" : ""}>
        <span><strong>QQ 小号</strong><small>功能更完整，需使用小号登录</small></span></label>
      <label class="platform-choice"><input type="radio" name="platform" value="official" ${S.info.platform === "official" ? "checked" : ""}>
        <span><strong>QQ 官方机器人</strong><small>基础聊天，需预先申请并配置</small></span></label>
    </fieldset>
    <div class="mode-hint" id="platform-hint" role="status"></div>
    <label class="field">
      <span>安装位置</span>
      <input id="path" type="text" value="${esc(S.info.default_path)}" spellcheck="false" autocomplete="off">
      <small class="field-hint">建议预留 10 GB。路径只用英文、数字和符号，不含空格；已有安装可选原位置继续。</small>
    </label>
    <details class="help legal"><summary>关于组件和使用许可</summary><div>
      <p>本包为非商业整合安装工具。AstrBot（AGPL-3.0）、NapCat（QQ 协议适配）、Python（PSF）及 QQBotAI 配置包（MIT）的版权与许可归各原作者所有。</p>
      <p>人设文字、立绘和表情包素材仅供个人学习与自用。<strong>请勿将本包或其中素材用于商业用途、二次售卖或再分发。</strong>素材权利人如希望移除，请联系整合包作者。</p>
      <p>完整许可证见安装目录的 <code>pack\\LICENSE</code> 与 <code>astrbot\\LICENSE</code>。继续安装即表示同意上述条款；使用第三方 QQ 客户端需自行承担账号风险。</p>
    </div></details>
    <div id="msg" class="msg" role="alert"></div>`,
    `<button id="diagnose" ${S.info.can_repair ? "" : "hidden"}>检测与修复</button><button class="primary" id="go">${S.info.root ? "继续安装" : "开始安装"}</button>`);
  $("#diagnose").onclick = () => pageDiagnostics(pagePath);
  const selectedPlatform = () => $('input[name="platform"]:checked').value;
  const showPlatformHint = () => {
    const official = selectedPlatform() === "official";
    $("#platform-hint").className = official ? "mode-hint" : "mode-hint caution";
    $("#platform-hint").textContent = official
      ? "需要机器人 AppID 和 AppSecret；安装后通过私聊绑定主人。QQ 空间等小号功能不可用。"
      : "请使用 QQ 小号登录。第三方登录可能导致功能限制或账号风险。";
  };
  document.querySelectorAll('input[name="platform"]').forEach((radio) => { radio.onchange = showPlatformHint; });
  showPlatformHint();
  const go = async () => {
    $("#go").disabled = true;
    const r = await api("/api/path", { path: $("#path").value, platform: selectedPlatform() });
    $("#go").disabled = false;
    if (!r.ok) {
      if (r.recovery) {
        S.info = await api("/api/info");
        S.mode = S.info.mode;
        return pageRecovery();
      }
      $("#msg").className = "msg bad";
      $("#msg").textContent = r.message;
      return;
    }
    S.info = await api("/api/info");
    pollProgress();
    if (r.resume?.keys && r.resume?.profile) pageTasks();
    else if (r.resume?.keys) pageProfile();
    else pageKeys();
  };
  $("#go").onclick = go;
  $("#path").onkeydown = (e) => e.key === "Enter" && go();
}

// ---------------- 第 2 页：key ----------------
const OFFICIAL_CONNECTION_HELP = `<ol>
  <li>打开 <a href="https://q.qq.com/" target="_blank" rel="noopener">QQ 开放平台</a>，选择填写 AppID 时的同一个机器人。</li>
  <li>进入「开发基础设置」→「事件订阅与回调地址」，选择 <b>WebSocket</b> 并保存。本一键包使用这种方式；选成 Webhook 时，消息不会送到本机。</li>
  <li>在「开发基础设置」→「内部体验号码」中添加你发消息用的 QQ 号。</li>
  <li>回到 QQ，私聊这个机器人，重新发送上方完整指令，然后点「我已发送，检查结果」。</li>
</ol><p>平台设置需要你手动保存，一键包不能代改。<a href="https://bot.q.qq.com/wiki/#_8-开发基础设置" target="_blank" rel="noopener">查看腾讯官方说明</a></p>`;

const HELP = {
  qq: `她只认这个号当主人：只听你的、会主动找你聊天。填你自己平时用的大号，<b>不是</b>给她登录的小号。`,
  officialApp: `<ol><li>打开 <a href="https://q.qq.com/" target="_blank" rel="noopener">QQ 开放平台</a>，登录并创建 QQ 机器人。</li>
    <li>选择这个机器人，在开发设置中复制 AppID 和 AppSecret，分别填入对应输入框。AppSecret 是密钥，请勿分享。</li>
    <li>「开发基础设置」→「事件订阅与回调地址」选择 <b>WebSocket</b> 并保存。此一键包通过 WebSocket 接收消息，不能选 Webhook。</li>
    <li>「开发基础设置」→「内部体验号码」添加主人的 QQ 号；安装后再用这个 QQ 私聊机器人完成绑定。</li></ol>
    <p><a href="https://docs.astrbot.app/platform/qqofficial/websockets.html" target="_blank" rel="noopener">AstrBot 接入指南</a> · <a href="https://bot.q.qq.com/wiki/" target="_blank" rel="noopener">腾讯官方说明</a></p>`,
  ai: `<p>这一版不绑定任何一家模型。选一个服务商预设（按国内 / 海外 / 本机分组），或直接把下面几项改成你自己的：</p>
    <ol>
      <li><b>接口地址 Base URL</b>：填到 <code>/v1</code> 为止，比如 <code>https://api.deepseek.com/v1</code>、<code>http://127.0.0.1:11434/v1</code>。绝大多数服务都走 OpenAI 兼容协议；Anthropic Claude 用原生协议，选对应预设即可。</li>
      <li><b>模型名</b>：按服务商文档填。标「长期免费」的预设已经填好免费模型名；「赠额 / 试用」不是永久免费，「⚠ 已失效」的不要选。所有模型名与额度按 <b>2026-11-30</b> 核实清单填写，接入当天请回官方 pricing 与 rate-limits 两页复核。</li>
      <li><b>API Key</b>：切换预设时会显示申请地址。本机 Ollama / LM Studio 一般不用填。Key 用 Windows DPAPI 加密存在本机，日志会脱敏。</li>
      <li><b>运行时代理</b>：海外服务在国内直连不通时，填代理端口（如 <code>10808</code>）或完整地址 <code>http://127.0.0.1:10808</code>。只影响她发给 AI 的请求，QQ 登录和本机模型不走代理。留空直连。</li>
      <li><b>运营商 / 自建网关</b>：Base URL 填到 <code>/v1</code> 为止，别把 curl 里完整的 <code>/v1/chat/completions</code> 粘进来（安装程序会自动截掉，AstrBot 和探测都会自己再拼一次）。带 <code>reasoning</code> 字段的推理型接口（例如某些 DeepSeek-V4-Flash 网关）已经给足探测预算，并会在后台自动补 <code>max_tokens</code>，不会再误报「没返回内容」。命令行 <code>curl -k</code> 能通、这里报「连不上」或「证书不被信任」，就勾上面的<b>「接口用了自签 HTTPS 证书」</b>：本包会单独信任那张网关证书，不关闭全局校验。</li>
      <li><b>报「连不上」怎么查</b>：现在的错误会把底层原因一起写出来（域名解析 / 连接被拒 / 超时 / 证书 / 代理），照着改就行。最常见两条：① <b>运行时代理留着之前给海外 AI 填的端口</b>，把代理框清空直连再试；② 填的是 <code>127.0.0.1:xxxx</code> 本地中转，那个中转服务没启动。非标准端口（如 <code>8443</code>）还要确认防火墙放行。</li>
      <li><b>这个模型需要看图</b>：默认不勾。安装程序会把消息写成纯文本结构，保证模型收得到正文；只有视觉模型才勾，勾了会改成多模态结构，工具调用仍保留。所有带「可看图」标记的本地视觉预设（Qwen3-VL 系、Qwen2.5-VL-3B、Gemma 3 4B）都会自动勾上，纯文本模型千万别勾。</li>
      <li><b>让模型自己挑表情包</b>：默认关。开启要模型支持 function calling，但工具结果会让 AstrBot 再生成一条，QQ 上常表现为同一句回复发两遍，本地模型还多跑一轮推理。表情包素材本身是「更多能力」里的另一项可选安装，默认不下载图片、她也不会尝试发图；开启后才按概率被动发图。定时提醒 / 改签名工具不受影响。</li>
    </ol>
    <p><b>本地模型——选了就全自动，分两档按显存挑</b>：下拉里「本地小模型 · 7–9B」是 12GB 显存档，「本地超小模型 · ≤4B」是 <b>8GB 显存也能跑</b>的一档（Q4 权重 0.5–3.4GB，连 KV cache 一起也放得下）。选中后地址和模型名自动填好，点「下一步」安装程序会<b>自动找/装 Ollama、启动服务、把模型拉下来并验证能应答</b>，不用敲命令、不用 API Key、不用代理、断网也能聊。装完在「启动 QQBotAI」→「改 AI 设置」里换另一个本地模型，同样会自动重新部署。命令 <code>ollama pull xxx</code> 只作为网络实在拉不动时的兜底。<b>清单里刻意没有 14B / 27B / 30B / 32B</b>：这些 Q4 权重就超过或逼近 12GB，不符合本包的上限。</p>
    <p><b>12GB 档</b>：8B 的 Q4 很宽松，点「让她上线」时会设好 32K 上下文；用 <code>ollama ps</code> 看 PROCESSOR 是不是 GPU。中文陪聊首选 <b>Qwen3-8B</b>，求稳选 <b>Qwen2.5-7B</b>，中文 Agent 味选 <b>GLM-4-9B-Chat</b>。<b>看图有两个 8B 选项</b>：<code>qwen3-vl:8b</code> 在 Ollama 上等于 <b>8b-thinking / latest</b>，会先想几秒；<code>qwen3-vl:8b-instruct</code> 是<b>另一套权重</b>（digest 不同），直接给答案、秒回、不容易空回复，代价是复杂图表 / 数学推理弱 2~3 个点，<b>QQ 看图聊天更推荐 Instruct 版</b>。两者都是 vision / tools，需 Ollama ≥ 0.12.7，选中自动勾看图、部署时用多模态数组验证。</p>
    <p><b>8GB 档怎么挑</b>：纯文本秒回选 <b>Qwen3-4B-Instruct</b>（2.5GB，中文 + 工具最均衡）；要更小就 <b>Qwen2.5-3B</b>（1.9GB）或 <b>Qwen2.5-1.5B</b>（986MB）。看图选 <b>Qwen3-VL-4B-Instruct</b>（3.3GB，8G 显存最舒服）、更省就 <b>Qwen2.5-VL-3B</b>（3.2GB，不挑 Ollama 版本）、<b>Gemma 3 4B</b>（3.4GB）或 <b>Qwen3-VL-2B-Instruct</b>（1.9GB）。<b>Qwen3-0.6B</b>（523MB）只用来测链路通不通，别当正式机器人。带 <code>-instruct</code> 的是非思考版，本包不会给它补 max_tokens；不带后缀的 Qwen3 是 thinking 版，会先想几秒，已自动补 max_tokens=2048 防止思考吃光预算后 content 为空。服务上下文默认给 32K，托盘里自己开的 Ollama 若仍是 4K 会报 prompt 超长，退出托盘后点「让她上线」即可。小模型工具调用偶尔会漏参数，别指望它跑复杂多步任务。用 LM Studio / vLLM / llama.cpp 的话，服务要你自己先起、权重自己放好，安装程序只负责把地址和模型名写进配置。</p>
    <p><b>免费口径（截至 2026-11-30，按官方定价页 / 限流文档 / 官方公告核实，含当日二次复核修正）</b>：只看官方怎么写，不看宣传语；凡本次拿不到一手佐证的都明确标「待核实」，别把二手汇总当承诺。
    ① <b>长期免费层</b>=定价页标 Free/0 且无截止日；② <b>一次性赠额</b>=注册或实名发代金券，用完即止；
    ③ <b>限时试用</b>=写明天数或需绑卡领取；④ <b>已失效</b>=官方公告退役 / 改绑卡 / 改预充值。
    免费政策变动通常不发公告、只改页面，接入当天请打开官方 pricing 与 rate-limits 两页各看一眼。</p>

    <details><summary>① 长期免费层 · 国内直连（中文首选，本期确定性最高）</summary><ul>
      <li><b>智谱 GLM-4.7-Flash / GLM-4.6V-Flash</b>：输入 / 输出 / 缓存全免费、无到期日，200K 上下文、支持工具调用，<b>官方定价页明示调用 API 不强制实名</b>（但 2026-11-21 周报写「需实名、约 30 QPS」，实名口径有分歧，以控制台为准）；4.7 不识图，要识图选 4.6V。GLM-4.5-Flash 于 2026-01-30 下线、请求自动路由到 4.7；<b>GLM-4-Flash-250414 已确认仍在 2026-12-01 官方免费清单</b>。<b style="color:#c33">2026-12-02 三次复核：这两款都还免费、没下线，连续 429 是限流不是失效</b>——官方错误码 1302 速率限制 / 1305 模型访问量过大 / 1308·1310 周期上限 / 1113 欠费都返回 429，按 Retry-After 退避、降并发即可，别换 Key、别删预设。官方未公布免费档并发数值，以控制台「速率限制」为准。</li>
      <li><b>百度千帆 ERNIE-Speed / Lite / Tiny</b>：官方公告「计划长期开放」，需在控制台点「免费开通」，<b>必须实名</b>；Speed-128K 为 128K 上下文、支持工具调用，VL 款才识图。<b>2026-12-02 收窄</b>：11-23 退役的是 OCR / 图像 / 多模态共 7 款（PaddleOCR-VL、DeepSeek-OCR、Qwen-Image 系列、InternVL3-38B 等），<b>不含 Speed / Lite</b>；长期免费档仍在、不限总量、约 QPS 50，请求密集会排队或限流。</li>
      <li><b>讯飞星火 Spark Lite</b>：官网 0 元 / 百万 Token 长期有效，<b>QPS 上限 2</b>；<b>个人免费包 200 万 Token / 有效期 1 年</b>、实名再送 20 万 Token 包（原写「20 / 40 并发」已更正，也别把 0 元单价当成无限量）；约 8K 上下文仍缺官方定价页佐证，<b>不识图、不支持 Function Call</b>，只适合高频短问答。</li>
      <li><b>美团 LongCat</b>：官方更新日志写明初始 <b>500 万 Token / 天</b>、提交有效反馈每日最多刷新至 <b>1.2 亿</b>（第三方常误传为「5000 万/天」，别照抄）；<b>Flash-Omni-2603</b>（2026-03-11 发布）支持识图、语音与原生 Function Call，128K 上下文。</li>
      <li><b>腾讯混元 Lite（本次复核新增，缺可核对端点故未做成预设）</b>：2026-11 零费率清单把它列为长期免费（256K），CNESA 周报也写「TokenHub 混元 Lite 长期免费 + 新人每模型 100 万 Token / 1 年」；要用的话先到腾讯云控制台确认端点与模型名。</li>
      <li><b>硅基流动已移出本组</b>：2026-11 复核确认对话类 LLM 免费已取消，只剩工具类 0 元模型与一次性 14 元注册券，详见下方「②③ 赠额」。默认模型 Qwen2.5-7B-Instruct 属对话类，要长期免费对话改选智谱 GLM-4.7-Flash。</li>
    </ul></details>

    <details><summary>① 长期免费层 · 海外（大陆均需合规代理，先看这一条再谈额度）</summary><ul>
      <li><b>Groq</b>：<b>30 RPM / 1K RPD / 8K TPM / 200K TPD</b>（官方 Free Plan Limits，以控制台为准），免绑卡免手机、速度极快，最适合挂 QQ。免费档三款：<code>openai/gpt-oss-120b</code>、<code>openai/gpt-oss-20b</code>、<code>qwen/qwen3.8-27b</code>（这一款支持识图、262K）。<b>按组织共享配额，不是按 Key</b>，团队多人共用会迅速吃满 8K TPM。</li>
      <li><b>Google Gemini 免费层</b>：<b>2026-12-02 更正「Hydrogen 是唯一免费型号」的旧说法</b>——12-01 周报确认 Hydrogen 与 Gemini 3.8 / 3.6 / 3.5 Flash-Lite、2.5 Pro 同享 AI Studio 免费层，第三方当日在列 15 个免费模型（含 <code>gemini-2.5-flash</code>、<code>gemini-3.5-flash-lite</code>、<code>gemma-4-26b-a4b-it</code>）；<b>Carbon / Argon / Neon 仍明确不在免费层</b>，照旧教程写这三个会直接吃 429。名单来源有冲突（第三方 15 个里未列 Hydrogen），接入前在 AI Studio 确认；报 404 / 额度错就改填 <code>gemini-2.5-flash</code>。1M 上下文、识图、工具、结构化输出齐全，免绑卡。<b>免费层数据会被用于改进 Google 产品</b>，别传敏感文档。具体 RPD 官方未固定公布，要进 AI Studio 项目页看实时额度，太平洋零点重置。</li>
      <li><b>OpenRouter <code>:free</code></b>：20 RPM；未充值 50 RPD，累计充值满 $10 后 1,000 RPD（UTC 日计，失败请求不计；部分资料把门槛记为 9 credits，以控制台为准）。名单日更，调用前查 <code>/api/v1/models</code>；免费端点上下文可能小于付费端点，长文档会静默截断；官方 FAQ 自述 :free 通常不适合生产。<b>2026-11 复核补充</b>：限额按账户不按 Key，多开 Key 不增容量；<b>账户余额为负时连 :free 请求也返回 402</b>。</li>
      <li><b>Cloudflare Workers AI</b>：每日 10,000 Neurons，UTC 00:00（北京时间早 8 点）硬重置、超限直接报错而非降级；免绑卡，官方声明不用用户数据训练；前沿模型仍需付费计划。</li>
      <li><b>NVIDIA NIM</b>：全部模型可免费原型调用，多数 40 RPM、不按 token 计费；Nemotron 3 系列最高 1M 上下文，部分模型支持多模态与工具。需注册验证账号，<b>官方措辞 prototype only</b>——拿免费 Key 跑商用上线违反其明示用途。</li>
      <li><b style="color:#c33">Mistral Free mode 已移出本组（2026-12-01）</b>：<b>三次复核推翻 11-30 结论</b>——12-01 起每月额度拆成「自家 Vibe / Studio 使用」与「第三方 API 调用」两笔独立账，<b>免费档不再含任何免费月度 API 用量</b>；8 月那批「Experiment 计划覆盖全系模型 API、免绑卡」的教程已过时。多家 12-01 汇总一致写 <code>no API usage</code>，官方 tier 页本轮未能直连复核，若你后台仍显示 API 免费额度以控制台为准。下拉已禁用，改选 Groq / OpenRouter :free / Gemini 免费层。</li>
      <li>常被漏掉的两个官方口径确实免费的兜底：<b>OVHcloud AI Endpoints</b>（欧盟托管，匿名 2 RPM/IP、免密钥）与 <b>SambaNova Cloud</b>（20 RPM / 20 RPD / 20 万 Token 每日）；商用前自读条款。</li>
    </ul></details>

    <details><summary>②③ 赠额 / 限时试用（非永久，别写进长期运行的配置）</summary>
    <p>正确用法是「先大额后小额、按有效期最短的先跑」，不要并行烧；赠额耗尽或到期即停。</p><ul>
      <li>国内：百炼每模型约 100 万 Token / 90 天 / 仅华北2 / 需实名（务必开「用完即停」）；腾讯云 TokenHub 每模型 100 万 Token / 1 年（活动截至 2026-12-31，另见①组的混元 Lite 长期免费层）；千帆赠额 17 款各 100 万 Token / 3 个月；火山方舟 50 万 Token + 安心体验模式；Kimi 15 元代金券 / 3 个月；<b>硅基流动 14 元注册券</b>（对话类免费已取消）；<b>MiniMax 15 元新客券</b>（券面至 2026-12-31、需实名，本次复核更正，原写「无免费」）；阶跃 Step Plan「2026-11 关闭领取」<b>本次无法证实</b>（2026-11-21 周报未收录），以官方活动页为准。</li>
      <li>本次复核补漏、但<b>缺可核对端点故未做成预设</b>：魔搭 ModelScope（50+ 开源模型每天 2000 次、单模型 500 次）、书生·浦语 InternLM（每月 100 万输入 + 300 万输出 Token、10 RPM）、百川智能 80 元赠金、小米 MiMo 免费体验额度（数值待核实）。</li>
      <li>国外：Hugging Face 免费账户每月 $0.10（PRO $2/月，该数字本次未独立复核）；Cohere Trial key 每月 1,000 次 / Chat 20 RPM；<b>Cerebras 必须绑卡</b>领一次性 $5、30 天到期，已无常驻免费层；Together 注册赠额 + 少量随时可能下线的 Free 端点；<b>Fireworks Muse Glimmer 30B SFT 免费微调已于 2026-11-30 结束</b>，首注赠额精确值仍待核；Perplexity 部分新账号 $10 / 60 天。</li>
      <li><b>OpenAI 的「Free $100/month」不是送钱</b>：那列叫 Usage limits（每月获准用量上限），只限定最多能用多少，不往余额放钱；Free 组织既无赠金也无充值时请求照样因余额不足失败；原清单判「新号自动送 $5」早已取消，<b>但 2026-11-29 总表仍列「$5 / 3 个月」，两者冲突</b>，以注册后控制台余额为准，别预设能白嫖。<b>12-02 补充</b>：11-25 官方公布 12 月起 Chat / Work / Codex 共用一个 token 池、按 token 计量；12-01 汇总称符合条件组织开启数据共享可换每日免费额度（约 1M tokens/day），待官方确认。另 ChatGPT Pro / Business 订阅可领每月 $100–500 API 额度（需订阅满 7 天、同邮箱同所有者，当周期作废不结转）。</li>
      <li><b>Anthropic 无常驻免费层</b>：原清单写 2026-10 起向符合条件的 Max / Team 订阅组织发每月 $100 / $200 / 最高 $500，Free / Pro 不适用，取消订阅即失效；<b>该订阅额度本次未取得一手佐证</b>。</li>
      <li>明确不免费、选型前直接排除：<b>xAI（Grok）</b>按预充值、官方未设免费层；<b>DeepSeek 官方 API</b>只有按量计费与时段折扣；<b>Meta Llama API</b> 已停服；<b>MiniMax</b> 无永久免费模型（但有上述 15 元新客券，别再写「完全无免费」）。</li>
    </ul></details>

    <details><summary>④ 已失效 · 避坑清单（2026-07 以后还在推荐这些的文章，可整体判过期）</summary><ul>
      <li><b>GitHub Models</b> — 2026-07-30：playground、模型目录、推理 API、BYOK 对含存量用户在内的全部客户永久退役（官方 Blog 记载 7/1 公告）。→ Groq / OpenRouter :free / Azure AI Foundry</li>
      <li><b>Meta Llama API</b> — 2026-07-06：公共预览结束、请求返回停用提示（Llama 权重不受影响）。→ Groq / OpenRouter 上的 Llama</li>
      <li><b>Cerebras 常驻免费层</b> — 2026-08 起：改绑卡 $5 / 30 天。→ Groq 同款 gpt-oss 免费</li>
      <li><b>GLM-4.5-Flash</b> — 2026-01-30：下线、自动路由到 4.7-Flash；2026-12-01 官方免费清单已不再列出它。→ 直接填 GLM-4.7-Flash。<b>GLM-4-Flash-250414 三次复核确认仍在免费清单，别一并判死；4.7 / 4.6V 连续 429 属限流，不是失效。</b></li>
      <li><b>Hugging Face 旧 serverless</b> — 2025-07 起：并入 Inference Providers、只留 CPU 小模型（「$0.10/月」本次未独立复核）。→ NIM / Groq</li>
      <li><b>Groq 上 Llama 3.1 8B / 3.3 70B 免费档</b> — 2026-08-16：免费档与开发者档均下线，模型页改标 Enterprise / Contact Sales。→ gpt-oss-20b / qwen3.8-27b</li>
      <li><b style="color:#c33">Mistral 免费 API 用量</b> — 2026-12-01：每月额度拆两笔账，<b>免费档不再含任何免费月度 API 用量</b>（推翻 11-30「Free mode 仍可用」结论）。多来源一致、官方 tier 页本轮未能直连复核。→ Groq / OpenRouter :free / Gemini 免费层</li>
      <li><b>阶跃星辰 Step Plan 免费领取</b> — 原写「2026-11 关闭新增领取通道」，<b>2026-11-21 周报未收录该条目，本次无法证实</b>，以官方活动页当日状态为准。</li>
      <li><b>硅基流动「对话类小模型永久免费」</b> — 2026-11 复核：对话类 LLM 免费已取消，只剩工具类 0 元模型。→ 长期免费对话改选智谱 GLM-4.7-Flash</li>
      <li><b>百度千帆 7 款模型</b> — 2026-11-23：退役的是 OCR / 图像 / 多模态（PaddleOCR-VL、DeepSeek-OCR、Qwen-Image 系列、InternVL3-38B 等），<b>不含 ERNIE-Speed / Lite</b>；12-01 确认长期免费档仍在、约 QPS 50。→ Speed-128K 可继续用</li>
      <li><b>阿里云百炼 qwen4-max-preview</b> — 2026-11-25：预览期结束。→ 改 qwen-plus 等在架正式型号</li>
      <li><b>PPIO 派欧云 3 款模型</b> — 2026-11-27：下线。→ 按控制台在架型号改</li>
      <li><b>阿里云百炼 Token Plan 新客首购 5 折</b> — 2026-11-30：促销活动结束（不是免费额度失效，别混为一谈）。</li>
      <li><b>Fireworks Muse Glimmer 30B SFT 免费微调</b> — 2026-11-30：免费期结束。→ 按 fireworks.ai/pricing 当期赠额</li>
      <li><b>智谱 AutoClaw 第四周 1 亿 Token</b> — 2026-11-29 23:59：活动额度清零，<b>与 GLM-4.7-Flash / 4.6V-Flash 常驻免费层不是一回事</b>，别看到「智谱额度清零」就以为免费模型下线。</li>
      <li><b>Gemini 4 Carbon 首发优惠价</b> — 2026-11-30：首发优惠到期；Carbon 本来就不在免费层。→ Hydrogen / 2.5 Flash 等免费层型号</li>
      <li><b>Novita Apodex 1.1 Mini / Maritaca S5-free / Inference.net</b> — 2026-11-12 ~ 11-20：三处免费额度先后关闭，12-01 个别汇总表仍列 Novita，按关停口径处理。→ Groq / Cloudflare</li>
    </ul><p>另外三类高发坑：凡宣称「免费无限 GPT-4 / Claude Opus」的中转站一律按疑似不实剔除（多为盗刷 Key，有封号与数据泄露双重风险）；「需充值任意金额即享免费」本质是付费低价；云厂商通用代金券是云抵扣金、不是模型 API 免费层。</p></details>

    <details><summary>能力速查：免费层里同时「识图 + 工具调用 + ≥128K」的选项</summary><ul>
      <li>Gemini 4 Hydrogen（1M）· GLM-4.6V-Flash（上下文未查到）· LongCat-Flash-Omni-2603（128K，含语音/视频、原生 Function Call）</li>
      <li>qwen/qwen3.8-27b @Groq（262K）· NVIDIA Nemotron 3.5 Super VL（1M，含视频）· OpenRouter 上的 :free 视觉款（名单日更）</li>
      <li>千帆 ERNIE-4.5-Turbo-VL（仅②类新用户额度期）· Step 3.7 Flash（需存量权益，按③/④对待）</li>
      <li>纯文本但工具调用稳、适合流水线中间节点：GLM-4.7-Flash（200K）、gpt-oss-120b/20b @Groq（131K）、ERNIE-Speed-128K、Spark Lite（约 8K）。<b>硅基流动 Qwen2-7B-Instruct 已移出</b>：对话类免费取消，别再当免费中间节点。</li>
    </ul></details>

    <details><summary>隐性限制（免费层的代价不在钱，在确定性）</summary><ol>
      <li><b>数据训练</b>：Google 免费层标注 Used to improve our products: Yes，付费列才是 No；Mistral 预览版不受训练退出开关保护。免费层一律不进生产敏感数据、不进客户个人信息。</li>
      <li><b>并发与重置</b>：Cloudflare UTC 00:00 硬重置，Gemini 太平洋午夜，OpenRouter UTC 日计且多开 Key / 多开号无效，LongCat 靠提交反馈刷新——可用性曲线和北京时间工作日是错位的，定时任务按重置点排。</li>
      <li><b>限流不承诺，429 不等于「免费没了」</b>：Google 官方原话「指定速率限制不保证，实际容量可能变化」；Together 动态限流；<b>智谱免费档 2026-12-02 实测高频 429，但官方免费清单仍在列</b>。智谱官方错误码表：1302 账户速率限制、1305 模型访问量过大、1308/1310 周期上限、1113 欠费——四种都返回 429，<b>先看业务错误码再决定退避 / 降并发 / 充值，别急着换 Key 或删预设</b>。撞 429 别重试风暴，按 Retry-After 退避；代码里把 <b>402（额度/计费，换 Key 或换家）与 429（限流，退避重试）分开处理</b>。</li>
      <li><b>商用与 SLA</b>：所有①类免费档都不提供 SLA，智谱 / 千帆 / 讯飞 / LongCat 的免费档允许商用但不承诺可用性；硅基流动只剩工具类 0 元模型可长期用、不适用「对话免费档允许商用」的说法；NVIDIA NIM 是 prototype only。</li>
      <li><b>国内合规</b>：国内平台全部要手机号，千帆 / 百炼 / 火山 / Kimi 强制实名；生成内容按规定做标识，免费不豁免备案与内容安全责任。国外服务在大陆需合规跨境网络条件，企业生产还涉及数据出境合规。</li>
    </ol></details>

    <details><summary>选型建议（按场景抄）</summary><ul>
      <li><b>个人学习 / 原型</b>：国内 <b>GLM-4.7-Flash + GLM-4.6V-Flash</b> 一对（免实名、200K、白纸黑字免费），<b>但 2026-12-02 复核：免费档高峰限流常见，别当稳定底座</b>——把它们排进 L1/L3 备用链、用 Groq / OpenRouter 或本地小模型兜底；要识图 Agent 换 LongCat-Flash-Omni-2603 或本地 VL。国外 <b>Groq 主调 + OpenRouter :free 容灾</b>，都不绑卡，十分钟搭双活。</li>
      <li><b>多模态 / 长文档</b>：Gemini 4 Hydrogen（1M、识图、工具齐全），敏感文档改走 NIM 的 Nemotron VL 或 Cloudflare（官方声明不训练）。别照旧教程写 Carbon / Argon，会直接吃 429。</li>
      <li><b>中文低成本兜底</b>：千帆 ERNIE-Speed-128K 主兜底 + Spark Lite 高频短问答 + 硅基流动<b>工具类 0 元模型</b>（bge-m3 / bge-reranker-v2-m3）做向量 / 重排；<b>对话类小模型免费已取消，别再拿它当免费聊天兜底</b>。②类赠额按「90 天 → 3 个月 → 50 万 → 15 元」顺序消耗。</li>
      <li><b>Agent / 编码工具链</b>：GLM-4.7-Flash（官方点名兼容 Claude Code / Roo Code 工具调用）与 Groq qwen3.8-27b 优先；OpenRouter :free 只做第三路兜底。</li>
      <li><b>不建议</b>：把②类赠额写进长期配置；拿 NIM / Cerebras 试用 / 阶跃存量权益跑客户可见业务；为拿免费额度注册中转站。三个月内要上量，就用免费层跑通逻辑、上线前按 Developer 档或按量（开「用完即停」）做一次成本测算。</li>
      <li>本地 Ollama / LM Studio / vLLM 属于自托管推理，不算「免费 API」（无服务端点、无厂商 SLA、算力自担），已在下面单独分组。</li>
    </ul></details>

    <p>顺带更正两条旧说法：<b style="color:#c33">Mistral Free mode 自 2026-12-01 起不含免费 API 用量，已从长期免费组移出并禁用</b>，<b>Cerebras 改成了必须绑卡的 $5 / 30 天试用</b>；GitHub Models 已从推荐名单移除。免费额度按账号 / 组织算，群聊插话频繁时偶发 429 属正常。</p>
    <p><b>2026-11-30 二次复核要点</b>：能与官方页对上的数字都保留（智谱 / GitHub Models / Meta Llama / Cerebras / Cloudflare / OpenRouter / Groq / Gemini Hydrogen / LongCat / SambaNova）；<b>改掉 4 处</b>——硅基流动对话类免费已取消、MiniMax 其实有 15 元新客券、Spark Lite 是 QPS=2 而非 20/40 并发、GitHub Models 公告是 7/1；<b>补了 11 月下旬退役提醒</b>与腾讯混元 Lite / 魔搭 / InternLM 等遗漏入口；<b>仍标「待核实」</b>：Anthropic 订阅额度、OpenAI $5 赠金是否取消、阶跃 Step Plan 状态、HF $0.10/月。详见仓库《免费AI清单二次复核说明.md》。</p>
    <p><b>2026-12-02 三次复核要点（起因：GLM-4.7-Flash / 4.6V-Flash 连续 429）</b>：<b>两款仍免费、未下线</b>，12-01 官方免费清单在列，429 是 1302/1305/1308/1310/1113 限流类错误，按 Retry-After 退避即可；<b>推翻 11-30 的 Mistral 结论</b>（12-01 起免费档不含 API 用量，已禁用）；<b>纠正「Gemini 只有 Hydrogen 免费」</b>（12-01 免费名单 15 个，Carbon/Argon/Neon 仍排除）；GLM-4-Flash-250414 确认仍在免费清单；千帆 11-23 退役名单不含 Speed/Lite；Spark Lite 免费包 200 万 Token / 1 年；补录 11 月底集中到期项。详见仓库《免费AI清单三次复核说明.md》。</p>
    <p>云端 AI 填完点一下 Key 框外面的地方，会用纯文本消息发一句极短的「ping」确认地址、模型、凭证和代理都能用，并校验模型确实返回了内容；本机模型此刻可能还没装好，向导阶段跳过这步检查，由安装程序自动部署后再验证。装好后在「启动 QQBotAI」→「改 AI 设置」里随时能换模型或改代理。</p>`,
  doubao: `<ol>
    <li>打开 <a href="https://www.volcengine.com/" target="_blank">volcengine.com</a> 注册，做<b>个人实名认证</b>（必须）。</li>
    <li>打开<b>旧版</b>豆包语音控制台 <a href="https://console.volcengine.com/speech/app" target="_blank">console.volcengine.com/speech/app</a>，「应用管理」里没有应用就「创建应用」。</li>
    <li>在「API 服务中心」找到「豆包音频生成模型 1.0」，选择你的应用并查看开通条件、试用与计费说明。</li>
    <li>在应用管理页复制 <b>APP ID</b> 和 <b>Access Token</b>。火山方舟的 API Key 和 Secret Key 不是这里需要的凭证。</li></ol>
    费用和可用额度以火山引擎控制台显示为准。`,
  siliconflow: `<ol>
    <li>打开 <a href="https://cloud.siliconflow.cn/" target="_blank">cloud.siliconflow.cn</a> 注册并登录。</li>
    <li>左侧「API 密钥」→「新建 API 密钥」，描述填「QQBotAI 记忆」。</li>
    <li>点那一行的「密钥（点击复制）」，粘到这里。</li></ol>
    记忆使用 <code>BAAI/bge-m3</code> 模型，额度与费用以平台显示为准。`,
};

// 完整预设表由 /api/info 下发；这里是本地假向导 / 单测环境的兜底。
const AI_PRESET_FALLBACK = [
  {id:"zhipu", label:"智谱 GLM-4.7-Flash（长期免费 · 200K）", base_url:"https://open.bigmodel.cn/api/paas/v4", model:"glm-4.7-flash", need_key:true, key_hint:"API Key", protocol:"openai", region:"cn", tier:"permanent", free:"输入/输出/缓存全免费，无到期日", context:"200K 总上下文", tools:true, caveat:"GLM-4.5-Flash 旧编码已下线，自动路由到 4.7；不强制实名；不识图", help:"https://bigmodel.cn/"},
  {id:"qianfan_free", label:"百度千帆 ERNIE-Speed-128K（长期免费）", base_url:"https://qianfan.baidubce.com/v2", model:"ernie-speed-128k", need_key:true, key_hint:"千帆 API Key", protocol:"openai", region:"cn", tier:"permanent", free:"官方公告计划长期开放，需控制台免费开通", context:"128K", tools:true, caveat:"必须实名；地址/模型名以控制台当日值为准", help:"https://cloud.baidu.com/doc/qianfan"},
  {id:"deepseek", label:"DeepSeek（原版默认）", base_url:"https://api.deepseek.com/v1", model:"deepseek-flash", need_key:true, key_hint:"sk-...", protocol:"openai", region:"cn", tier:"paid", free:"", context:"未查到", caveat:"官方定价页只有按量计费与时段折扣，无免费层", help:"https://platform.deepseek.com/"},
  {id:"groq", label:"Groq（极速，永久免费层）", base_url:"https://api.groq.com/openai/v1", model:"openai/gpt-oss-120b", need_key:true, key_hint:"gsk_...", protocol:"openai", region:"overseas", tier:"permanent", free:"30 RPM / 1K RPD / 8K TPM / 200K TPD（按组织共享）", context:"131K", tools:true, caveat:"按组织共享配额不是按 Key；Llama 免费档已下线", help:"https://console.groq.com/keys"},
  {id:"gemini", label:"Google Gemini 4 Hydrogen（唯一免费层）", base_url:"https://generativelanguage.googleapis.com/v1beta/openai/", model:"gemini-4-hydrogen", need_key:true, key_hint:"AIza...", protocol:"openai", region:"overseas", tier:"permanent", free:"免费层按项目限流，数值官方未固定公布", context:"1M", tools:true, vision:true, caveat:"Carbon/Argon/Neon 不在免费层；免费层数据用于改进 Google 产品", help:"https://aistudio.google.com/app/apikey"},
  {id:"openrouter", label:"OpenRouter（:free 免费模型路由）", base_url:"https://openrouter.ai/api/v1", model:"openrouter/free", need_key:true, key_hint:"sk-or-...", protocol:"openai", region:"overseas", tier:"permanent", free:"20 RPM；未充值 50 RPD，充值满 $10 后 1000 RPD", context:"随模型而异", tools:true, caveat:":free 名单日更；免费端点上下文可能小于付费端点", help:"https://openrouter.ai/keys"},
  {id:"github_models", label:"GitHub Models（已停用 · 勿选）", base_url:"https://models.github.ai/inference", model:"openai/gpt-4o-mini", need_key:true, key_hint:"GitHub PAT", protocol:"openai", region:"overseas", tier:"expired", free:"", disabled:true, context:"—", caveat:"2026-07-30 整体退役，含存量用户", alt:"Groq / OpenRouter :free / Azure AI Foundry", help:"https://github.com/marketplace/models"},
  {id:"ollama", label:"Ollama（本机，通常不用 Key）", base_url:"http://127.0.0.1:11434/v1", model:"qwen2.5:7b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"server", free:"本机运行，完全免费", help:"https://ollama.com/"},
  {id:"local_qwen3_8b", label:"本地·Qwen3-8B（中文陪聊首选）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3:8b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", free:"本机运行，免费", pull:"ollama pull qwen3:8b", vram:"Q4 约 5GB", tools:true, note:"中文与工具调用最均衡。", help:"https://ollama.com/library/qwen3"},
  {id:"local_qwen3_vl_8b", label:"本地·Qwen3-VL-8B（可看图 · Thinking）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3-vl:8b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", free:"本机运行，免费", pull:"ollama pull qwen3-vl:8b", vram:"Q4_K_M 约 6.2GB", tools:true, vision:true, note:"Ollama 上等于 8b-thinking / latest，会先想几秒；本机 thinking 模型自动补 max_tokens=2048。需 Ollama ≥ 0.12.7。", help:"https://ollama.com/library/qwen3-vl"},
  {id:"local_qwen3_vl_8b_instruct", label:"本地·Qwen3-VL-8B-Instruct（看图秒回）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3-vl:8b-instruct", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", free:"本机运行，免费", pull:"ollama pull qwen3-vl:8b-instruct", vram:"Q4_K_M 约 6.2GB", tools:true, vision:true, note:"与 8b（Thinking）是两套不同权重：直接给答案、秒回、不空回复；复杂推理略弱。看图聊天更推荐这档。需 Ollama ≥ 0.12.7。", help:"https://ollama.com/library/qwen3-vl"},
  {id:"local_qwen3_vl_4b_instruct", label:"本地·Qwen3-VL-4B-Instruct（看图 · 8G 显存首选）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3-vl:4b-instruct", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen3-vl:4b-instruct", vram:"Q4_K_M 约 3.3GB", tools:true, vision:true, note:"看图+工具+秒回，权重只有 8B 一半，8G 显卡最舒服的视觉档。需 Ollama ≥ 0.12.7。", help:"https://ollama.com/library/qwen3-vl/tags"},
  {id:"local_qwen3_vl_2b_instruct", label:"本地·Qwen3-VL-2B-Instruct（最轻看图）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3-vl:2b-instruct", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen3-vl:2b-instruct", vram:"Q4_K_M 约 1.9GB", tools:false, vision:true, note:"能看图的最小一档，核显都能跑；聊天质量有限、不勾工具。需 Ollama ≥ 0.12.7。", help:"https://ollama.com/library/qwen3-vl/tags"},
  {id:"local_qwen25vl_3b", label:"本地·Qwen2.5-VL-3B（看图老款）", base_url:"http://127.0.0.1:11434/v1", model:"qwen2.5vl:3b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen2.5vl:3b", vram:"Q4_K_M 约 3.2GB", tools:false, vision:true, note:"上一代视觉模型，不挑 Ollama 版本；中文 OCR / 截图描述够用，工具未标注支持。", help:"https://ollama.com/library/qwen2.5vl/tags"},
  {id:"local_gemma3_4b", label:"本地·Gemma 3 4B（可看图 · 8G 显存）", base_url:"http://127.0.0.1:11434/v1", model:"gemma3:4b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull gemma3:4b", vram:"Q4 约 3.4GB", tools:false, vision:true, note:"官方标 Text+Image 输入、128K 上下文，8G 显存最便宜的看图档；中文一般、工具不稳。", help:"https://ollama.com/library/gemma3/tags"},
  {id:"local_qwen3_4b_instruct", label:"本地·Qwen3-4B-Instruct（中文秒回 · 推荐）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3:4b-instruct", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen3:4b-instruct", vram:"Q4_K_M 约 2.5GB", tools:true, note:"8G 显存里最推荐的纯文本陪聊档：不写思维链、秒回、中文和工具都够用。不是视觉模型，别勾看图。", help:"https://ollama.com/library/qwen3/tags"},
  {id:"local_qwen3_4b", label:"本地·Qwen3-4B（思考版 · 慎选）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3:4b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen3:4b", vram:"Q4_K_M 约 2.5GB", tools:true, note:"同尺寸的 thinking 版，复杂题略强但 QQ 上要等几秒；自动补 max_tokens=2048。想秒回选 -Instruct。", help:"https://ollama.com/library/qwen3/tags"},
  {id:"local_qwen25_3b", label:"本地·Qwen2.5-3B（中文小钢炮）", base_url:"http://127.0.0.1:11434/v1", model:"qwen2.5:3b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen2.5:3b", vram:"Q4 约 1.9GB", tools:true, note:"1.9GB 中文通用档，工具稳、无 thinking 延迟；知识面有限，适合轻量陪聊。", help:"https://ollama.com/library/qwen2.5/tags"},
  {id:"local_qwen25_1_5b", label:"本地·Qwen2.5-1.5B（不到 1GB）", base_url:"http://127.0.0.1:11434/v1", model:"qwen2.5:1.5b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen2.5:1.5b", vram:"Q4 约 986MB", tools:true, note:"不到 1GB，几乎不占显存；中文和常识较弱，别指望复杂多步任务。", help:"https://ollama.com/library/qwen2.5/tags"},
  {id:"local_llama32_3b", label:"本地·Llama-3.2-3B（英文向）", base_url:"http://127.0.0.1:11434/v1", model:"llama3.2:3b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull llama3.2:3b", vram:"Q4 约 2.0GB", tools:true, note:"英文语感好、128K 上下文，中文明显不如 Qwen 系；工具格式偶发不稳。", help:"https://ollama.com/library/llama3.2/tags"},
  {id:"local_phi4mini", label:"本地·Phi-4-mini 3.8B（推理向）", base_url:"http://127.0.0.1:11434/v1", model:"phi4-mini:3.8b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull phi4-mini:3.8b", vram:"Q4_K_M 约 2.5GB", tools:false, note:"数学 / 逻辑比同体积中文模型强，中文闲聊生硬、未标工具能力。", help:"https://ollama.com/library/phi4-mini/tags"},
  {id:"local_qwen3_1_7b", label:"本地·Qwen3-1.7B（思考版 · 玩具档）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3:1.7b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen3:1.7b", vram:"Q4_K_M 约 1.4GB", tools:true, note:"1.4GB 的 thinking 模型，低显存机器的玩法；QQ 上要等几秒，自动补 max_tokens=2048。", help:"https://ollama.com/library/qwen3/tags"},
  {id:"local_qwen3_0_6b", label:"本地·Qwen3-0.6B（仅测链路）", base_url:"http://127.0.0.1:11434/v1", model:"qwen3:0.6b", need_key:false, key_hint:"留空即可", protocol:"openai", region:"local", tier:"local", group:"model", size_class:"small", free:"本机运行，免费", pull:"ollama pull qwen3:0.6b", vram:"Q4_K_M 约 523MB", tools:false, note:"523MB，专门验证 Ollama 和链路通不通；聊天质量很低，通了就换 4B-Instruct。", help:"https://ollama.com/library/qwen3/tags"},
  {id:"account_gemini", label:"🔑 Google 账号登录 · Gemini（不用 API Key）", base_url:"http://127.0.0.1:8317/v1", model:"gemini-2.5-flash", need_key:false, key_hint:"无需 API Key", protocol:"openai", region:"overseas", tier:"paid", group:"account", auth_mode:"account", bridge_provider:"gemini", bridge_port:8317, tools:true, help:"https://github.com/router-for-me/CLIProxyAPI", account_label:"Google 账号 · Gemini", account_steps:"1. 运行 cli-proxy-api.exe --login 完成 Google 账号授权（回调端口 8085）。\n2. 到认证目录复制 gemini-cli-oauth-*.json 全文。\n3. 粘到下面，不要只粘 access_token。", account_caveat:"需个人 Google 账号、国内网络要代理；第三方桥接可能违反服务条款。", account_disclaimer:"账号登录用第三方桥接把订阅账号转成本机接口，可能违反厂商条款、凭据可能被吊销；仅供个人合法学习与自用测试，禁止转售/共享/商用中转，后果自负。"},
  {id:"account_claude", label:"🔑 Claude Pro / Max 账号登录（不用 API Key）", base_url:"http://127.0.0.1:8317/v1", model:"claude-sonnet-4-6", need_key:false, key_hint:"无需 API Key", protocol:"openai", region:"overseas", tier:"paid", group:"account", auth_mode:"account", bridge_provider:"claude", bridge_port:8317, tools:true, help:"https://github.com/router-for-me/CLIProxyAPI", account_label:"Anthropic Claude Pro / Max", account_steps:"1. 运行 cli-proxy-api.exe --claude-login 完成 Claude 账号授权（回调端口 54545）。\n2. 到认证目录复制 claude-*.json 全文。\n3. 订阅 token 过期后重新授权并重新粘贴。", account_caveat:"需有效 Claude 付费订阅；2026-11 起 Anthropic 条款限制代理路由个人订阅，风险自负。", account_disclaimer:"账号登录用第三方桥接把订阅账号转成本机接口，可能违反厂商条款、凭据可能被吊销；仅供个人合法学习与自用测试，禁止转售/共享/商用中转，后果自负。"},
  {id:"account_codex", label:"🔑 ChatGPT Plus / Pro 账号登录（不用 API Key）", base_url:"http://127.0.0.1:8317/v1", model:"gpt-5", need_key:false, key_hint:"无需 API Key", protocol:"openai", region:"overseas", tier:"paid", group:"account", auth_mode:"account", bridge_provider:"codex", bridge_port:8317, tools:true, help:"https://github.com/router-for-me/CLIProxyAPI", account_label:"ChatGPT Plus / Pro · Codex", account_steps:"1. 运行 cli-proxy-api.exe --codex-login 完成 ChatGPT 账号授权（回调端口 1455）。\n2. 到认证目录复制 codex-*.json 全文。\n3. 不要粘 Codex CLI 原生的 ~/.codex/auth.json（嵌套结构桥接读不了）。", account_caveat:"需有效 ChatGPT 付费订阅、国内网络要代理；不要粘原生 auth.json。", account_disclaimer:"账号登录用第三方桥接把订阅账号转成本机接口，可能违反厂商条款、凭据可能被吊销；仅供个人合法学习与自用测试，禁止转售/共享/商用中转，后果自负。"},
  {id:"custom", label:"自定义 / 其他 OpenAI 兼容服务", base_url:"", model:"", need_key:true, key_hint:"sk-...", protocol:"openai", region:"cn", tier:"custom", group:"service", free:"", help:""},
];
const AI_REGION_LABEL = {cn:"国内直连", overseas:"海外服务（多数需代理）", local:"本机运行"};
const AI_TIER_LABEL = {
  permanent:"① 长期免费层", grant:"② 一次性赠额", trial:"③ 限时试用",
  expired:"④ 已失效 · 勿选", paid:"仅付费", custom:"自定义", local:"本机自托管",
};

// 选中预设后把核实清单里的额度、能力、前置条件与风险摊开给用户看，
// 避免「下拉里只写有免费层」导致把②类赠额当成永久免费写进长期配置。
function renderPresetDetail(p) {
  const el = $("#ai-preset-detail");
  if (!el || !p) return;
  const tier = p.tier || (p.region === "local" ? "local" : "paid");
  const rows = [];
  if (p.free) rows.push(["免费额度", p.free]);
  if (p.context && p.context !== "—") rows.push(["上下文", p.context]);
  if (p.group !== "model") {
    rows.push(["识图", p.vision ? "支持" : "不支持 / 未查到"]);
    rows.push(["工具调用", p.tools ? "支持" : "不支持 / 未查到"]);
    if (p.structured) rows.push(["结构化输出", "支持"]);
  }
  if (p.caveat) rows.push(["前置条件 / 风险", p.caveat]);
  if (p.alt) rows.push(["替代建议", p.alt]);
  if (p.endpoint_unverified) rows.push(["⚠ 端点待核对", "清单未给可核对端点，Base URL 与模型名请以开放平台控制台当日值为准"]);
  el.innerHTML = `<div class="pd-head"><span class="pd-badge ${tier}">${esc(AI_TIER_LABEL[tier] || tier)}</span><b>${esc(p.label)}</b></div>`
    + rows.map(([k, v]) => `<div class="pd-row"><span>${esc(k)}</span><div>${esc(v)}</div></div>`).join("")
    + (p.group !== "model"
        ? `<div class="pd-foot">核实日期 ${esc(p.verified || "2026-11-30")} · 模型名与额度接入当天请回官方 pricing / rate-limits 复核</div>`
        : "");
}

function keyField(id, label, help, type = "password", extra = "") {
  return `<label class="field" id="f-${id}">
    <span>${label} <em class="badge" id="b-${id}"></em></span>
    <input id="${id}" type="${type}" spellcheck="false" autocomplete="off" ${extra}>
    <div class="msg" id="m-${id}"></div>
  </label>
  ${help ? `<details class="help"><summary>${id === "owner_qq" ? "主人账号是什么？" : "如何获取？"}</summary>${help}</details>` : ""}`;
}

function setBadge(id, state, msg) {
  const b = $("#b-" + id), m = $("#m-" + id), f = $("#f-" + id);
  if (!b) return;
  b.className = "badge " + state;
  b.textContent = { ok: "✓ 可以用", bad: "✗ 不对", wait: "检查中…", "": "" }[state];
  m.className = "msg " + (state === "bad" ? "bad" : state === "ok" ? "ok" : "");
  m.textContent = msg || "";
  f.classList.toggle("bad", state === "bad");
}

// ---------------- L1：备用模型回退链编辑器 ----------------
// 主模型失败时，AstrBot 会按这里排的顺序自动试下一个 provider。
// 「一个 Key 多种模型」= 地址/Key/代理相同的条目共用一个 provider_sources，
// 所以同厂商多模型各算各的额度（Gemini 就是这种）；不同厂商各自独立。
const ROUTE_HELP = `按顺序回退，不是负载均衡。<b>主模型正常时不会用备用</b>，只有主模型报错才会往下试。
<ul>
  <li><b>同厂商多模型</b>：地址 / Key / 代理填一样，只改模型名。Gemini 这类按模型分别限流的厂商，等于多领几份额度。</li>
  <li><b>跨厂商</b>：填另一家的地址、模型和 Key，代理也可以单独设。前面那家额度用完就自动接上。</li>
  <li><b>额度口径看标签</b>：标「各模型独立额度 · 可排队」的才值得排队；标「按账号 / 组织共享」的，换模型不会刷新额度，多排几条也没用。</li>
  <li><b>能力要相近</b>：备用不认图就别指望它能接着看图；纯文本聊天没问题。主模型的「需要看图」不会影响备用，每条单独勾。</li>
  <li>Key 各自用 DPAPI 加密存在本机，日志不记；改设置时留空就是沿用已保存的。</li>
</ul>
<b>当前这是 L1</b>：靠 AstrBot 原生回退，每次新消息都会先试主模型、撞到失败再切，不会「记住」哪家额度已用完，也不会到点自动切回。按剩余额度智能选择、自动探活恢复属于下一步的 L3。`;

function routeOptionsHTML(presets, selected) {
  // 账号登录只能当主模型；已停用入口与「自动部署的本地小模型」也不能做备用
  const usable = presets.filter(p => p.auth_mode !== "account" && !p.disabled && p.group !== "model");
  const opt = p => `<option value="${esc(p.id)}"${p.id === selected ? " selected" : ""}>${esc(p.label)}</option>`;
  const free = usable.filter(p => (p.tier || "") === "permanent");
  const rest = usable.filter(p => (p.tier || "") !== "permanent");
  return `<optgroup label="★ 长期免费（推荐做备用）">${free.map(opt).join("")}</optgroup>`
       + `<optgroup label="赠额 / 试用 / 付费 / 本机服务 / 自定义">${rest.map(opt).join("")}</optgroup>`;
}

function routeCardHTML(r, i, presets, total) {
  const p = presets.find(x => x.id === r.preset) || {};
  const scope = p.quota_scope_label || "额度口径未标注";
  const reset = p.reset_rule || "";
  const local = /^http:\/\/(127\.0\.0\.1|localhost|\[::1\])/i.test(r.base_url || "");
  return `<div class="route-card" data-rid="${esc(r.id)}">
    <div class="route-head">
      <strong>备用 ${i + 1}</strong>
      <span class="route-scope">${esc(scope)}</span>
      <span class="route-acts">
        <button type="button" data-act="up" ${i === 0 ? "disabled" : ""} aria-label="上移">↑</button>
        <button type="button" data-act="down" ${i === total - 1 ? "disabled" : ""} aria-label="下移">↓</button>
        <button type="button" data-act="del" aria-label="删除">✕</button>
      </span>
    </div>
    <label class="field"><span>服务商预设</span>
      <select data-rk="preset">${routeOptionsHTML(presets, r.preset)}</select></label>
    <div class="grid2">
      <label class="field"><span>接口地址 Base URL</span>
        <input data-rk="base_url" type="text" value="${esc(r.base_url || "")}" spellcheck="false" autocomplete="off" placeholder="https://.../v1"></label>
      <label class="field"><span>模型名</span>
        <input data-rk="model" type="text" value="${esc(r.model || "")}" spellcheck="false" autocomplete="off" placeholder="比如 gemini-2.5-flash"></label>
    </div>
    <div class="grid2">
      <label class="field"><span>API Key <em class="badge" data-rbadge></em></span>
        <input data-rk="key" type="password" spellcheck="false" autocomplete="off"
          placeholder="${r.key_saved ? "已保存，不用改就留空" : (local ? "本机服务可留空" : "sk-...")}"></label>
      <label class="field"><span>运行时代理（可留空）</span>
        <input data-rk="proxy" type="text" value="${esc(r.proxy || "")}" spellcheck="false" autocomplete="off" placeholder="留空直连 / 10808"></label>
    </div>
    <label class="option-toggle"><span><strong>这个备用模型需要看图</strong><small>只影响这一条；纯文本模型别勾</small></span>
      <input data-rk="vision" type="checkbox" ${r.vision ? "checked" : ""}></label>
    <div class="msg" data-rmsg></div>
    <div class="route-note">${esc(scope)}${reset ? " · 重置：" + esc(reset) : ""}</div>
  </div>`;
}

function pageKeys(repair = false, returnTo = null) {
  const editing = S.mode === "status" || repair === true;
  if (editing) clearTimers();
  S.page = 1;
  const saved = (S.info.saved_keys || []);
  const official = S.info.platform === "official";
  const ph = (f, normal) => saved.includes(f) ? 'placeholder="已保存，不用改就留空"' : normal;
  const presets = (Array.isArray(S.info.ai_presets) && S.info.ai_presets.length) ? S.info.ai_presets : AI_PRESET_FALLBACK;
  const cur = S.info.ai_preset || presets[0].id;
  const p0 = presets.find(x => x.id === cur) || presets[0];
  const base0 = S.info.ai_base_url || p0.base_url || "";
  const model0 = S.info.ai_model || p0.model || "";
  const proxy0 = S.info.ai_proxy || "";
  const vision0 = !!S.info.vision;
  const insecure0 = !!S.info.ai_insecure_tls;
  const vh = S.info.vision_handoff || {};
  const vch = S.info.vision_choices || { local: [], cloud: [] };
  const opts = (list, sel) => (list || []).map(x =>
    `<option value="${esc(x.id)}" ${x.id === sel ? "selected" : ""}>${esc(x.label)}</option>`).join("");
  const vhLocal = opts(vch.local, vh.local_preset || "local_qwen3_vl_8b_instruct");
  const vhCloud = opts(vch.cloud, vh.cloud_preset || "zhipu_vl");
  const tierOf = p => p.tier || (p.region === "local" ? "local" : "paid");
  const isAccount = p => p.auth_mode === "account";
  const baseGroups = [
    {label: "★ 长期免费 · 国内直连（推荐）", test: p => (p.region || "cn") === "cn" && tierOf(p) === "permanent"},
    {label: "★ 长期免费 · 海外（多数需代理）", test: p => p.region === "overseas" && tierOf(p) === "permanent"},
    {label: "赠额 / 限时试用（非永久，别写进长期配置）", test: p => tierOf(p) === "grant" || tierOf(p) === "trial"},
    {label: "仅付费 / 主流服务", test: p => tierOf(p) === "paid"},
    {label: "⚠ 已失效 · 别再选（仅作提醒）", test: p => tierOf(p) === "expired"},
    {label: "本机推理服务（Ollama / LM Studio / vLLM）", test: p => p.region === "local" && p.group !== "model"},
    {label: "本地小模型 · 7–9B（12GB 显存，推荐）", test: p => p.region === "local" && p.group === "model" && (p.size_class || "standard") !== "small"},
    {label: "本地超小模型 · ≤4B（8GB 显存也能跑）", test: p => p.region === "local" && p.group === "model" && p.size_class === "small"},
    {label: "自定义", test: p => tierOf(p) === "custom"},
  ];
  // 账号登录单独一组，且从其它组里排除，避免同一个 option 出现两次。
  const groups = [{label: "🔑 账号登录 · 用订阅账号，不用 API Key", test: p => isAccount(p)}]
    .concat(baseGroups.map(g => ({label: g.label, test: p => !isAccount(p) && g.test(p)})));
  const tagOf = p => {
    if (p.group === "model") return (p.size_class === "small" ? " · ≤4B" : " · 7–9B")
      + (p.tools ? " · 可调用工具" : " · 工具弱") + (p.vision ? " · 可看图" : "");
    if (p.group === "server" || tierOf(p) === "local") return " · 本机免费";
    switch (tierOf(p)) {
      case "permanent": return " · 长期免费";
      case "grant": return " · 赠额(非永久)";
      case "trial": return " · 限时试用";
      case "expired": return " · ⚠已失效";
      default: return "";
    }
  };
  const options = groups.map(g => {
    const items = presets.filter(g.test);
    if (!items.length) return "";
    const opts = items.map(p =>
      `<option value="${esc(p.id)}"${p.id === cur ? " selected" : ""}${p.disabled ? " disabled" : ""}>${esc(p.label)}${tagOf(p)}</option>`
    ).join("");
    return `<optgroup label="${esc(g.label)}">${opts}</optgroup>`;
  }).join("");
  shell(1, editing ? "修改凭证与 AI 设置" : "填写接入凭证",
    editing ? "只修改需要更换的项目，已保存的密钥留空即可。运行配置保存在本机，请勿分享。"
      : (official ? "填写机器人凭证和 AI 接口；安装后通过私聊绑定主人。" : "主人 QQ 和 AI 接口必填；语音和长期记忆可选。") + "填完会联网检查一次，运行配置保存在本机，请勿分享。", `
    ${official ? `<div class="note">请先把 QQ 平台的接收方式设为 <b>WebSocket</b>（下方「如何获取」有步骤）。安装后私聊绑定，无需提前填写 OpenID。</div>` : keyField("owner_qq", "你的大号 QQ", HELP.qq, "text", 'inputmode="numeric" placeholder="比如 123456789"')}
    ${official ? keyField("official_appid", "QQ 官方机器人 AppID", "", "text", ph("official_appid", "")) : ""}
    ${official ? keyField("official_secret", "QQ 官方机器人 AppSecret", HELP.officialApp, "password", ph("official_secret", "")) : ""}
    <div class="section-label">AI 大脑 <span>任意模型服务，装好后也能改</span></div>
    <label class="field"><span>服务商</span>
      <select id="ai_preset">${options}</select>
      <small class="field-hint">按「长期免费 / 赠额试用 / 仅付费 / 已失效」分组；选预设会自动填好地址和模型名，也可以改成自己的中转或本地服务。</small></label>
    <div class="preset-detail" id="ai-preset-detail"></div>
    <div class="grid2">
      <label class="field"><span>接口地址 Base URL</span>
        <input id="ai_base_url" type="text" value="${esc(base0)}" spellcheck="false" autocomplete="off" placeholder="https://.../v1"></label>
      <label class="field"><span>模型名</span>
        <input id="ai_model" type="text" value="${esc(model0)}" spellcheck="false" autocomplete="off" placeholder="比如 deepseek-chat"></label>
    </div>
    <label class="field"><span>运行时代理（海外 AI 用，可留空）</span>
      <input id="ai_proxy" type="text" value="${esc(proxy0)}" spellcheck="false" autocomplete="off" placeholder="留空直连，或填 10808 / http://127.0.0.1:10808">
      <small class="field-hint">只影响她发给 AI 的请求；QQ 登录和本机 Ollama / LM Studio 不走代理。构建脚本下载资源仍默认 10808。</small></label>
    <label class="option-toggle"><span><strong>这个模型需要看图</strong><small>默认不勾，只有视觉模型才勾；勾了会按多模态结构发正文，工具调用仍保留，但纯文本模型反而收不到内容</small></span><input type="checkbox" id="ai_vision" ${vision0 ? "checked" : ""}></label>
    <label class="option-toggle"><span><strong>接口用了自签 HTTPS 证书（默认关）</strong><small>运营商 / 内网网关常见：命令行 <code>curl -k</code> 能通、这里却报「连不上」或「证书不被信任」时勾上。本包会单独信任那一张网关证书（不关闭全局证书校验），只对你自己填的这个接口生效；公网正规服务别勾</small></span><input type="checkbox" id="ai_insecure_tls" ${insecure0 ? "checked" : ""}></label>
    <label class="option-toggle"><span><strong>让模型自己挑表情包（默认关）</strong><small>开启后能调用 send_meme 智能选图，但工具结果会让 AstrBot 再生成一条，QQ 上常表现为同一句回复发两遍，本地模型还要多跑一轮。表情包素材默认不安装（见下方「更多能力」），开启安装后才按概率被动发图；定时提醒 / 改签名工具不受影响</small></span><input type="checkbox" id="meme_llm" ${S.info.meme_llm === true ? "checked" : ""}></label>
    <details class="help"><summary>怎么填？（接任意 AI / 本地小模型 / 免费层推荐）</summary>${HELP.ai}</details>
    <div class="msg" id="m-ai"></div>
    <section class="option-card" id="routes-card">
      <div class="section-label">备用模型 <span>额度用完 / 主模型失败时按顺序自动切换（可选）</span></div>
      <div class="msg">不添加就是原来的单模型。加了之后，上面这一套是<b>主模型</b>，下面按 1 → 2 → 3 的顺序回退。</div>
      <div id="route-list"></div>
      <button type="button" id="route-add" class="chip">+ 添加备用模型</button>
      <details class="help"><summary>回退顺序 / 额度口径怎么排？（建议先看）</summary>${ROUTE_HELP}</details>
      <label class="option-toggle l3-toggle"><span><strong>智能额度路由（L3，默认关）</strong><small>开启后会记住哪家的额度已用完、直接走可用模型，不再每条消息都先撞一次主模型；到重置时间自动发一句极短探测，恢复后才让新对话回到主模型，聊到一半不会突然换模型。短期限流（等几十秒）原地退避，401/404 标为需改配置。关掉就是上面的 L1 原生顺序回退。<b>不会开机自启动</b>：只在点「让她上线」时才随其它服务一起启动。</small></span><input type="checkbox" id="l3_enable" ${S.info.smart_quota_router?.enable === true ? "checked" : ""}></label>
      <div class="option-fields" id="l3-fields" ${S.info.smart_quota_router?.enable === true ? "" : "hidden"}>
        <div class="grid2">
          <label class="field"><span>本机网关端口</span><input id="l3_port" type="text" value="${esc(String(S.info.smart_quota_router?.port || 8318))}" spellcheck="false" autocomplete="off" placeholder="8318"></label>
          <label class="field"><span>单次请求最多尝试次数</span><input id="l3_attempts" type="text" value="${esc(String(S.info.smart_quota_router?.max_upstream_attempts || 6))}" spellcheck="false" autocomplete="off" placeholder="6"></label>
        </div>
        <label class="option-toggle"><span><strong>同一段对话粘在同一个模型上</strong><small>推荐开：主模型恢复后只让新对话切回去，正在聊的这段不跳变</small></span><input type="checkbox" id="l3_sticky" ${S.info.smart_quota_router?.sticky_session !== false ? "checked" : ""}></label>
        <div class="note">网关只绑 127.0.0.1，不写注册表 / 启动文件夹 / 计划任务。暂停聊天、改设置、退出时随其它服务一起停掉。即使网关没起来，AstrBot 仍会按上面的 L1 顺序直接连真实上游（不会「多装一个进程反而全崩」）。</div>
      </div>
      <label class="option-toggle"><span><strong>带图自动接管（B 为主 · A 兜底，默认关）</strong><small>发给不识图的主模型会报错。开启后：<b>纯文字照旧全走云端主模型，本机零占用</b>；只有真发了图片，才按需拉起本地看图模型<b>整轮直接作答</b>（不做图片转述，公式和版面不会丢），答完静置一会儿自动卸载显存。本地没起 / 没装权重时，自动改走云端看图模型。开启会自动一并打开上面的 L3 网关</small></span><input type="checkbox" id="vh_enable" ${vh.enable === true ? "checked" : ""}></label>
      <div class="option-fields" id="vh-fields" ${vh.enable === true ? "" : "hidden"}>
        <div class="grid2">
          <label class="field"><span>本地看图模型（收到图片才加载）</span><select id="vh_local" spellcheck="false">${vhLocal}</select></label>
          <label class="field"><span>答完多久卸载显存（秒）</span><input id="vh_idle" type="text" value="${esc(String(vh.idle_unload_seconds || 60))}" spellcheck="false" autocomplete="off" placeholder="60"></label>
        </div>
        <div class="msg">实测 8B VL Instruct 答高数题很准，但它一加载就占满显卡；这里只在你发图时才让它跑，平时保持云端主模型、显卡闲着。8G 显存可选 4B / 2B 档。</div>
        <label class="option-toggle"><span><strong>本地没起时走云端看图模型（A 兜底）</strong><small>若你已在上面「备用模型」里加过任意一条支持看图的云端模型，会优先用它；一条都没有时，才用下面这个预设兜底。关掉后本地不可用时带图会提示「没有可用模型」</small></span><input type="checkbox" id="vh_cloud" ${vh.cloud_fallback !== false ? "checked" : ""}></label>
        <div class="grid2">
          <label class="field"><span>云端看图兜底预设</span><select id="vh_cloud_preset" spellcheck="false">${vhCloud}</select></label>
          <label class="field"><span>它的 API Key <em class="badge" id="b-vision_cloud_key">${vh.cloud_key_saved ? "已保存" : ""}</em></span><input id="vision_cloud_key" type="password" spellcheck="false" autocomplete="off" placeholder="留空表示沿用已保存的"></label>
        </div>
        <div class="note">不写开机自启动：网关和按需的 Ollama 只在点「让她上线」之后才可能出现；点「暂停聊天」会一并卸载权重、停掉本项目自己起的 Ollama（你自己托盘里的不碰）。图片全程留在本机（走云端兜底时除外）。</div>
      </div>
    </section>
    <section class="option-card" id="account-card" hidden>
      <div class="section-label">账号登录 <span>用订阅账号，不用 API Key</span></div>
      <div class="msg" id="account-intro"></div>
      <label class="field"><span>账号备注（邮箱等，只用来给凭据文件命名）</span>
        <input id="account_label" type="text" value="${esc(S.info.account_label || "")}" spellcheck="false" autocomplete="off" placeholder="比如 me@gmail.com，可留空"></label>
      <label class="field" id="f-ai_account_credential"><span>粘贴 OAuth 凭据 JSON <em class="badge" id="b-ai_account_credential"></em></span>
        <textarea id="ai_account_credential" rows="5" spellcheck="false" autocomplete="off" placeholder="把桥接生成的凭据文件完整 JSON 粘到这里"></textarea>
        <div class="msg" id="m-ai_account_credential"></div></label>
      <label class="field"><span>本地桥接端口</span>
        <input id="bridge_port" type="text" value="${esc(String(S.info.bridge_port || 8317))}" spellcheck="false" autocomplete="off" placeholder="8317"></label>
      <details class="help"><summary>怎么拿到凭据 JSON？</summary><div id="account-steps" style="white-space:pre-wrap"></div></details>
      <div class="note" id="account-risk"></div>
    </section>
    ${keyField("deepseek", "API Key（她的脑子）", "", "password", ph("deepseek", 'placeholder="sk-..."'))}
    <small class="field-hint" id="ai-key-hint">Key 只保存在本机，日志会脱敏。</small>
    <div class="section-label">更多能力 <span>可选，以后也能开启</span></div>
    <section class="option-card">
      <label class="option-toggle"><span><strong>语音与唱歌</strong><small>使用豆包语音服务，可能产生费用</small></span><input type="checkbox" id="voice_enabled" ${S.info.voice === "3" ? "checked" : ""}></label>
      <div class="option-fields" id="voice-fields" ${S.info.voice === "3" ? "" : "hidden"}>
    <div class="grid2">
      <label class="field" id="f-app_id"><span>豆包语音 APP ID <em class="badge" id="b-app_id"></em></span>
        <input id="app_id" type="text" spellcheck="false" autocomplete="off" ${ph("app_id", "")}><div class="msg" id="m-app_id"></div></label>
      <label class="field" id="f-token"><span>豆包语音 Access Token</span>
        <input id="token" type="password" spellcheck="false" autocomplete="off" ${ph("token", "")}><div class="msg" id="m-token"></div></label>
    </div>
    <details class="help"><summary>豆包语音去哪拿？（她发语音、唱歌用）</summary>${HELP.doubao}</details>
      </div>
    </section>
    <section class="option-card">
      <label class="option-toggle"><span><strong>长期记忆</strong><small>使用硅基流动，让她记住更多事情</small></span><input type="checkbox" id="memory_enabled" ${S.info.memory === "2" ? "checked" : ""}></label>
      <div class="option-fields" id="memory-fields" ${S.info.memory === "2" ? "" : "hidden"}>
    ${keyField("siliconflow", "硅基流动 API key（长期记忆）", HELP.siliconflow, "password", ph("siliconflow", ""))}
      </div>
    </section>
    <section class="option-card">
      <label class="option-toggle"><span><strong>安装表情包（可选，默认关）</strong><small>默认不下载：几百张图不进安装包，安装也更快、更不容易被 GitHub 抽风卡住。开启后才从资源广场下载；不开启时她不会尝试发图，也不会报「资源未安装」。装好后随时可在后台「插件 → meme_manager → 资源广场」补装</small></span><input type="checkbox" id="install_memes" ${S.info.install_memes === true ? "checked" : ""}></label>
      <div class="option-fields" id="memes-fields" ${S.info.install_memes === true ? "" : "hidden"}>
        <div class="msg">开启后会在第 3 页让你选要哪几套；安装时按需下载。想用自己的图，装好后直接发给她说「存一下」即可。</div>
      </div>
    </section>
    <div id="msg" class="msg bad" role="alert"></div>
    ${editing ? "" : `<div id="mini">${miniProgress()}</div>`}`,
    `<button id="back">${editing ? "返回" : "上一步"}</button>
     <button class="primary" id="go" disabled>${editing ? "保存并重启她" : "下一步"}</button>`);

  // 留空保留已保存的 key，关闭功能不会删除凭证。
  const aiEl = (id) => $("#" + id);
  const val = (id) => { const e = $("#" + id); return e ? (e.value || "").trim() : ""; };
  const blankOk = (f) => saved.includes(f) && !val(f);
  const currentPreset = () => presets.find(x => x.id === (aiEl("ai_preset") ? aiEl("ai_preset").value : cur)) || p0;
  const needKey = () => {
    if (isAccount(currentPreset())) return false;   // 账号登录不需要云端 API Key
    const b = val("ai_base_url").toLowerCase();
    const local = b.startsWith("http://127.0.0.1") || b.startsWith("http://localhost") || b.startsWith("http://[::1]");
    return currentPreset().need_key !== false && !local;
  };
  const proxyOk = () => {
    const px = val("ai_proxy");
    return !px || /^\d{1,5}$/.test(px) || /^https?:\/\/\S+$/i.test(px) || /^[^\s:/]+:\d{1,5}$/.test(px);
  };
  const aiReady = () => {
    if (!aiEl("ai_base_url") || !aiEl("ai_model")) return true; // 假向导 / 单测环境没有这些元素
    return /^https?:\/\/\S+$/i.test(val("ai_base_url")) && !!val("ai_model") && proxyOk();
  };
  const markAi = (msg, bad = false) => {
    const m = aiEl("m-ai");
    if (!m) return;
    m.className = "msg" + (bad ? " bad" : "");
    m.textContent = msg || "";
  };
  const state = { owner_qq: official, deepseek: false, doubao: false, siliconflow: false, account: false };
  // ---- 备用模型回退链（L1）：routeData 是纯前端草稿，提交时才发给服务端 ----
  let routeData = (Array.isArray(S.info.ai_routes) ? S.info.ai_routes : []).map(r => ({
    id: String(r.id || ""), preset: String(r.preset || "custom"),
    label: String(r.label || ""), base_url: String(r.base_url || ""),
    model: String(r.model || ""), proxy: String(r.proxy || ""),
    vision: !!r.vision, key: "", key_saved: !!r.key_saved,
    // 记录打开页面时的厂商与保存状态：换到别家必须填新 Key，
    // 中途又切回原厂商则恢复「沿用已保存」，别让用户白填一遍。
    originPreset: String(r.preset || "custom"), originSaved: !!r.key_saved
  }));
  const routeList = $("#route-list"), routeAdd = $("#route-add");
  const maxRoutes = Number(S.info.max_ai_routes || 8);
  const renderRoutes = () => {
    if (!routeList) return;
    routeList.innerHTML = routeData.length
      ? routeData.map((r, i) => routeCardHTML(r, i, presets, routeData.length)).join("")
      : `<div class="msg">还没有备用模型。点下面的按钮加一条，主模型额度用完时她会自动按序号换过去。</div>`;
    if (routeAdd) routeAdd.disabled = routeData.length >= maxRoutes;
  };
  const routeIsLocal = r => /^http:\/\/(127\.0\.0\.1|localhost|\[::1\])/i.test(r.base_url || "");
  const routesReady = () => routeData.every(r =>
    /^https?:\/\/\S+$/i.test(r.base_url || "") && !!(r.model || "").trim() &&
    (!!(r.key || "").trim() || r.key_saved || routeIsLocal(r)));
  const checkRoute = async (r, card) => {
    const badge = card.querySelector("[data-rbadge]"), msg = card.querySelector("[data-rmsg]");
    const key = (r.key || "").trim();
    if (!key) {
      if (badge) { badge.className = "badge"; badge.textContent = ""; }
      if (msg) { msg.className = "msg"; msg.textContent = r.key_saved ? "沿用已保存的 Key，不用重新验证。" : ""; }
      return;
    }
    if (badge) { badge.className = "badge wait"; badge.textContent = "检查中…"; }
    const res = await api("/api/check", { field: "route", value: key,
      ai_preset: r.preset, ai_base_url: r.base_url, ai_model: r.model,
      ai_proxy: r.proxy, vision: r.vision });
    if (!card.isConnected) return;   // 期间被删掉 / 重排了，别把结果贴到新卡片上
    if (badge) { badge.className = "badge " + (res.ok ? "ok" : "bad"); badge.textContent = res.ok ? "✓ 可以用" : "✗ 不对"; }
    if (msg) { msg.className = "msg " + (res.ok ? "ok" : "bad"); msg.textContent = res.message || ""; }
  };
  if (routeList) {
    routeList.oninput = (e) => {
      const t = e.target, card = t.closest ? t.closest("[data-rid]") : null;
      if (!card || !t.dataset || !t.dataset.rk) return;
      const r = routeData.find(x => x.id === card.dataset.rid);
      if (!r) return;
      r[t.dataset.rk] = t.type === "checkbox" ? t.checked : (t.value || "").trim();
      refresh();
    };
    routeList.onchange = (e) => {
      const t = e.target, card = t.closest ? t.closest("[data-rid]") : null;
      if (!card || !t.dataset || !t.dataset.rk) return;
      const r = routeData.find(x => x.id === card.dataset.rid);
      if (!r) return;
      const k = t.dataset.rk;
      if (k === "preset") {
        const p = presets.find(x => x.id === t.value) || {};
        r.base_url = p.base_url || ""; r.model = p.model || "";
        r.vision = !!p.vision; r.label = p.label || "";
        // 换了服务商，原来那把 Key 不属于这家；切回原厂商则继续沿用已保存的
        r.key_saved = (t.value === r.originPreset) && r.originSaved;
        renderRoutes(); refresh(); return;
      }
      if (k === "key") checkRoute(r, card);
    };
    routeList.onclick = (e) => {
      const btn = e.target && e.target.closest ? e.target.closest("[data-act]") : null;
      if (!btn) return;
      const card = btn.closest("[data-rid]");
      if (!card) return;
      const idx = routeData.findIndex(x => x.id === card.dataset.rid);
      if (idx < 0) return;
      const act = btn.dataset.act;
      if (act === "del") routeData.splice(idx, 1);
      else if (act === "up" && idx > 0)
        [routeData[idx - 1], routeData[idx]] = [routeData[idx], routeData[idx - 1]];
      else if (act === "down" && idx < routeData.length - 1)
        [routeData[idx + 1], routeData[idx]] = [routeData[idx], routeData[idx + 1]];
      renderRoutes(); refresh();
    };
  }
  const l3Enable = $("#l3_enable"), l3Fields = $("#l3-fields");
  const l3Ready = () => !l3Enable || !l3Enable.checked ||
    (/^\d{4,5}$/.test(val("l3_port")) && /^\d{1,2}$/.test(val("l3_attempts")) &&
     Number(val("l3_port")) >= 1024 && Number(val("l3_attempts")) >= 1 &&
     Number(val("l3_attempts")) <= 20);
  if (l3Enable) l3Enable.onchange = () => {
    if (l3Fields) l3Fields.hidden = !l3Enable.checked;
    // 带图接管必须靠网关做能力路由，L3 关掉时不允许只开 B。
    if (!l3Enable.checked && $("#vh_enable") && $("#vh_enable").checked) {
      $("#vh_enable").checked = false;
      const vb = $("#vh-fields"); if (vb) vb.hidden = true;
    }
    refresh();
  };
  ["l3_port", "l3_attempts"].forEach(id => {
    if ($("#" + id)) $("#" + id).oninput = () => refresh();
  });
  const vhEnable = $("#vh_enable"), vhFields = $("#vh-fields");
  const vhReady = () => !vhEnable || !vhEnable.checked ||
    (/^\d{1,4}$/.test(val("vh_idle")) && Number(val("vh_idle")) >= 10 &&
     Number(val("vh_idle")) <= 3600);
  if (vhEnable) vhEnable.onchange = () => {
    if (vhFields) vhFields.hidden = !vhEnable.checked;
    if (vhEnable.checked && l3Enable && !l3Enable.checked) {
      l3Enable.checked = true;
      if (l3Fields) l3Fields.hidden = false;
    }
    refresh();
  };
  if ($("#vh_idle")) $("#vh_idle").oninput = () => refresh();
  if (routeAdd) routeAdd.onclick = () => {
    if (routeData.length >= maxRoutes) return;
    const used = new Set(routeData.map(r => r.id));
    let i = 2; while (used.has("r" + i)) i++;
    const p = presets.find(x => (x.tier || "") === "permanent" &&
      x.auth_mode !== "account" && !x.disabled && x.group !== "model") || presets[0];
    routeData.push({ id: "r" + i, preset: p.id, label: p.label || "",
      base_url: p.base_url || "", model: p.model || "", proxy: "",
      vision: !!p.vision, key: "", key_saved: false,
      originPreset: p.id, originSaved: false });
    renderRoutes(); refresh();
  };
  // 选到账号登录预设时：隐藏 API Key、显示账号填写框、把 Base URL 锁到本机桥接。
  const syncAccountCard = (p) => {
    const card = $("#account-card"), api = $("#f-deepseek"), keyHint = $("#ai-key-hint");
    const acc = isAccount(p);
    if (card) card.hidden = !acc;
    if (api) api.hidden = acc;
    if (keyHint) keyHint.hidden = acc;
    if (aiEl("ai_base_url")) aiEl("ai_base_url").readOnly = acc;
    if (!acc) return;
    const port = (val("bridge_port") || String(p.bridge_port || 8317)).replace(/\D/g, "") || "8317";
    if (aiEl("ai_base_url")) aiEl("ai_base_url").value = "http://127.0.0.1:" + port + "/v1";
    if (aiEl("ai_model")) aiEl("ai_model").value = p.model || "";
    if ($("#bridge_port")) $("#bridge_port").value = port;
    const intro = $("#account-intro");
    if (intro) intro.textContent = S.info.bridge_available === false
      ? "⚠ 这个安装包没有内置桥接程序，账号登录会在安装时提示；建议改用普通 API Key，或按 README 重新构建带桥接的包。"
      : (S.info.bridge_saved ? "已保存过凭据，留空就不改；要换账号请粘贴新的 JSON 全文。" : "把在有浏览器的设备上授权得到的凭据 JSON 全文粘进来。");
    const steps = $("#account-steps"), risk = $("#account-risk"), ta = $("#ai_account_credential");
    if (steps) steps.textContent = p.account_steps || "";
    if (risk) risk.textContent = (p.account_caveat ? p.account_caveat + "\n" : "") + (p.account_disclaimer || "");
    if (ta) ta.placeholder = S.info.bridge_saved ? "已保存，不用改就留空" : "把桥接生成的凭据文件完整 JSON 粘到这里";
  };
  const refresh = () => {
    const hint = aiEl("ai-key-hint");
    if (hint) hint.textContent = needKey() ? "Key 只保存在本机（DPAPI 加密），日志会脱敏。" : "本机模型服务通常不需要 Key，留空也能继续。";
    if (!aiReady()) markAi("接口地址要写成 http:// 或 https:// 开头的完整地址，模型名也要填；代理填端口（如 10808）或 http:// 开头的完整地址。", true);
    else if (!routesReady()) markAi("备用模型还没填完：每条都要有接口地址、模型名，以及 API Key（本机服务可留空、已保存的留空即可）。不需要就点 ✕ 删掉。", true);
    else if (!l3Ready()) markAi("智能额度路由：本机网关端口要填 1024–65535，尝试次数填 1–20。", true);
    else if (!vhReady()) markAi("带图接管：答完卸载显存的秒数要填 10–3600。", true);
    else if (aiEl("m-ai")?.className?.includes("bad")) markAi("");
    const acc = isAccount(currentPreset());
    const accOk = !acc || state.account || blankOk("ai_account_credential") || S.info.bridge_saved === true;
    const okAi = aiReady() && (acc ? accOk : (state.deepseek || blankOk("deepseek") || !needKey()));
    $("#go").disabled = !state.owner_qq || !okAi || !routesReady() || !l3Ready() || !vhReady() ||
      ($("#memory_enabled").checked && !(state.siliconflow || blankOk("siliconflow"))) ||
      ($("#voice_enabled").checked && !(state.doubao || (blankOk("app_id") && blankOk("token")))) ||
      (official && !((/^\d+$/.test($("#official_appid").value.trim()) || blankOk("official_appid")) &&
        ($("#official_secret").value.trim() || blankOk("official_secret"))));
  };

  const checkQQ = () => {
    const ok = official ? /^[A-Za-z0-9_-]{16,128}$/.test(val("owner_qq")) : /^\d{5,12}$/.test(val("owner_qq"));
    state.owner_qq = ok;
    setBadge("owner_qq", val("owner_qq") ? (ok ? "ok" : "bad") : "", ok || !val("owner_qq") ? "" :
      (official ? "请填写官方机器人私聊 OpenID" : "QQ 号只能是 5 到 12 位数字"));
    refresh();
  };
  const check = async (field) => {
    const badgeId = field === "doubao" ? "app_id" : field === "account" ? "ai_account_credential" : field;
    const currentValue = field === "account" ? val("ai_account_credential") : val(field);
    let body;
    if (field === "account") {
      body = { field, value: currentValue };
    } else if (field === "deepseek") {
      body = { field, value: val("deepseek"),
               ai_preset: aiEl("ai_preset") ? aiEl("ai_preset").value : cur,
               ai_base_url: val("ai_base_url") || base0,
               ai_model: val("ai_model") || model0,
               ai_proxy: val("ai_proxy"),
               vision: aiEl("ai_vision") ? aiEl("ai_vision").checked : false,
               ai_insecure_tls: aiEl("ai_insecure_tls") ? aiEl("ai_insecure_tls").checked : false,
               allow_empty_key: !needKey() };
    } else if (field === "doubao") {
      body = { field, app_id: val("app_id"), token: val("token") };
    } else {
      body = { field, value: val(field) };
    }
    if (field === "doubao" ? !(body.app_id || blankOk("app_id")) || !(body.token || blankOk("token")) : !body.value) {
      state[field] = false;
      setBadge(badgeId, "", "");
      return refresh();
    }
    state[field] = false;
    refresh();
    setBadge(badgeId, "wait", field === "doubao" ? "豆包要试念一句，十几秒…" : "");
    const originalInput = $("#" + badgeId);
    const r = await api("/api/check", body);
    const staleAi = field === "deepseek" && !!aiEl("ai_base_url") &&
      (val("ai_base_url") !== body.ai_base_url || val("ai_model") !== body.ai_model ||
       val("ai_proxy") !== (body.ai_proxy || "") ||
       (aiEl("ai_preset") && aiEl("ai_preset").value !== body.ai_preset));
    if ($("#" + badgeId) !== originalInput || staleAi || (field === "doubao"
      ? val("app_id") !== body.app_id || val("token") !== body.token : currentValue !== body.value)) return;
    state[field] = !!r.ok;
    setBadge(badgeId, r.ok ? "ok" : "bad", r.ok ? r.message : `检查饭票时遇到了问题：${r.message || "请检查后重试。"}`);
    if (field === "deepseek") markAi(r.ok ? "" : (r.message || ""), !r.ok);
    refresh();
  };
  if (official) {
    $("#official_appid").oninput = refresh;
    $("#official_secret").oninput = refresh;
  }
  $("#memory_enabled").onchange = () => { $("#memory-fields").hidden = !$("#memory_enabled").checked; refresh(); };
  $("#voice_enabled").onchange = () => { $("#voice-fields").hidden = !$("#voice_enabled").checked; refresh(); };
  if (!official) {
    $("#owner_qq").oninput = checkQQ;
    $("#owner_qq").value = S.info.owner_qq || "";
    if (S.info.owner_qq) checkQQ();
  }
  ["deepseek", "siliconflow"].forEach((f) => {
    $("#" + f).oninput = () => { state[f] = false; setBadge(f, "", ""); refresh(); };
    $("#" + f).onchange = () => check(f);
  });
  ["app_id", "token"].forEach((f) => {
    $("#" + f).oninput = () => { state.doubao = false; setBadge("app_id", "", ""); refresh(); };
    $("#" + f).onchange = () => check("doubao");
  });
  renderPresetDetail(currentPreset());
  renderRoutes();
  syncAccountCard(currentPreset());
  refresh();
  if (aiEl("ai_preset")) aiEl("ai_preset").onchange = () => {
    const p = currentPreset();
    const t = p.tier || (p.region === "local" ? "local" : "paid");
    renderPresetDetail(p);
    if (aiEl("ai_base_url")) aiEl("ai_base_url").value = p.base_url || "";
    if (aiEl("ai_model")) aiEl("ai_model").value = p.model || "";
    // 视觉预设自动勾「需要看图」；切到别的预设按默认值重置，用户仍可手动改。
    if (aiEl("ai_vision")) aiEl("ai_vision").checked = !!p.vision;
    state.deepseek = false; setBadge("deepseek", "", "");
    state.account = false; setBadge("ai_account_credential", "", "");
    syncAccountCard(p);
    let hint;
    if (isAccount(p)) {
      hint = "账号登录：不用填 API Key，把授权得到的凭据 JSON 粘到下面的框里，安装时会自动启动本机桥接并验证模型能应答。"
        + (p.note ? " " + p.note : "") + (p.account_caveat ? " 风险：" + p.account_caveat : "");
    } else if (p.group === "model") {
      hint = `本地小模型：点「下一步」后安装程序会自动装 Ollama、启动服务并拉取这个模型，不用你敲命令。万一网络拉不动，再手动跑 ${p.pull || "ollama pull <模型名>"}。`;
      if (p.vram) hint += ` 显存：${p.vram}。`;
      if (p.note) hint += ` ${p.note}`;
      if (p.tools) hint += " 支持工具调用。";
      if (p.vision) hint += " 已自动勾上「这个模型需要看图」；安装时会用多模态数组验证应答。纯文本模型千万别勾。";
      if (p.help) hint += ` 模型主页：${p.help}。`;
    } else if (t === "expired") {
      hint = `⚠ 这个入口已停用，别选。${p.caveat || ""} 替代：${p.alt || "见下方「怎么填」里的避坑清单"}。`;
    } else {
      hint = p.help ? `去 ${p.help} 申请 Key；也可以直接改上面的地址和模型名。` : "填你自己的接口地址和模型名。";
      if (t === "permanent" && p.free) hint += ` ① 长期免费层：${p.free}。`;
      else if ((t === "grant" || t === "trial") && p.free) hint += ` ⚠ 非永久免费（${AI_TIER_LABEL[t]}），别写进长期配置：${p.free}。`;
      else if (p.free) hint += ` ${p.free}。`;
      if (p.caveat) hint += " 额度、能力、实名/绑卡等前置条件见上方详情卡片。";
      if (p.endpoint_unverified) hint += " 地址和模型名请以控制台当日值为准。";
      if (p.vision) hint += " 这个预设需要看图，记得勾「这个模型需要看图」。";
      if ((p.region || "cn") === "overseas" && !val("ai_proxy")) hint += " 海外服务在国内通常要填下面的运行时代理端口。";
    }
    markAi(hint, t === "expired");
    refresh();
  };
  ["ai_base_url", "ai_model", "ai_proxy"].forEach((id) => {
    const el = aiEl(id);
    if (!el) return;
    el.oninput = () => { state.deepseek = false; setBadge("deepseek", "", ""); refresh(); };
    el.onchange = () => { if (val("deepseek")) check("deepseek"); else refresh(); };
  });
  if (aiEl("ai_vision")) aiEl("ai_vision").onchange = () => {
    state.deepseek = false; setBadge("deepseek", "", ""); refresh();
  };
  if (aiEl("ai_insecure_tls")) aiEl("ai_insecure_tls").onchange = () => {
    // 换证书策略等于换了一条网络链路，旧的「已验证」必须作废；填了 Key 就直接复检。
    state.deepseek = false; setBadge("deepseek", "", "");
    if (val("deepseek")) check("deepseek"); else refresh();
  };
  if ($("#install_memes")) $("#install_memes").onchange = () => {
    const box = $("#memes-fields");
    if (box) box.hidden = !$("#install_memes").checked;
    refresh();
  };
  if ($("#ai_account_credential")) {
    $("#ai_account_credential").oninput = () => {
      state.account = false; setBadge("ai_account_credential", "", ""); refresh();
    };
    $("#ai_account_credential").onchange = () => check("account");
  }
  if ($("#bridge_port")) $("#bridge_port").oninput = () => {
    if (isAccount(currentPreset()) && aiEl("ai_base_url")) {
      const port = String(parseInt(val("bridge_port"), 10) || 8317);
      aiEl("ai_base_url").value = "http://127.0.0.1:" + port + "/v1";
    }
    refresh();
  };
  $("#back").onclick = returnTo || (repair === true && S.mode === "install" ? pageTasks : editing ? pageStatus : pagePath);
  $("#go").onclick = async () => {
    $("#go").disabled = true;
    $("#go").innerHTML = '<span class="spin"></span> 确认中';
    const r = await api("/api/keys", { owner_qq: official ? (S.info.owner_qq || "") : val("owner_qq"), deepseek: val("deepseek"), siliconflow: val("siliconflow"),
      app_id: val("app_id"), token: val("token"),
      official_appid: official ? val("official_appid") : "", official_secret: official ? val("official_secret") : "",
      ai_preset: aiEl("ai_preset") ? aiEl("ai_preset").value : cur,
      ai_base_url: val("ai_base_url") || base0, ai_model: val("ai_model") || model0,
      ai_proxy: val("ai_proxy"), vision: aiEl("ai_vision") ? aiEl("ai_vision").checked : false,
      ai_insecure_tls: aiEl("ai_insecure_tls") ? aiEl("ai_insecure_tls").checked : false,
      meme_llm: aiEl("meme_llm") ? aiEl("meme_llm").checked : false,
      install_memes: $("#install_memes") ? $("#install_memes").checked : false,
      ai_account_credential: val("ai_account_credential"), account_label: val("account_label"),
      bridge_port: val("bridge_port"),
      ai_routes: routeData.map(r => ({ id: r.id, preset: r.preset, label: r.label,
        base_url: r.base_url, model: r.model, key: r.key, proxy: r.proxy, vision: r.vision })),
      smart_quota_router: {
        enable: $("#l3_enable") ? $("#l3_enable").checked : false,
        port: val("l3_port") || "8318",
        max_upstream_attempts: Number(val("l3_attempts") || 6),
        sticky_session: $("#l3_sticky") ? $("#l3_sticky").checked : true,
        probe_max_tokens: 8,
        stream_first_chunk_timeout_ms: 500 },
      vision_handoff: {
        enable: $("#vh_enable") ? $("#vh_enable").checked : false,
        local_preset: aiEl("vh_local") ? aiEl("vh_local").value : "local_qwen3_vl_8b_instruct",
        idle_unload_seconds: Number(val("vh_idle") || 60),
        cloud_fallback: $("#vh_cloud") ? $("#vh_cloud").checked : true,
        cloud_preset: aiEl("vh_cloud_preset") ? aiEl("vh_cloud_preset").value : "zhipu_vl",
        cloud_base_url: "", cloud_model: "", cloud_proxy: "" },
      vision_cloud_key: val("vision_cloud_key"),
      memory: $("#memory_enabled").checked ? "2" : "0", voice: $("#voice_enabled").checked ? "3" : "0" });
    if (r.ok) {
      S.info = await api("/api/info");
      return editing ? applySettings() : pageProfile();
    }
    $("#go").textContent = editing ? "保存并重启她" : "下一步";
    let aiErr = "";
    for (const [k, msg] of Object.entries(r.errors || {})) {
      if (k === "ai_account_credential") { setBadge("ai_account_credential", "bad", msg); continue; }
      if (k === "bridge_port") { aiErr += (aiErr ? "；" : "") + msg; continue; }
      if (k.startsWith("ai_")) { aiErr += (aiErr ? "；" : "") + msg; continue; }
      setBadge(k === "doubao" ? "app_id" : k, "bad", msg);
    }
    if (aiErr) markAi(aiErr, true);
    $("#msg").textContent = r.message || (r.errors?.mode ? r.errors.mode : "没能保存，请检查上面的提示后重试。");
    refresh();
  };
}

// ---------------- 第 3 页：个性化 ----------------
const MEME_NAMES = { "blue-fat-fish-meme-pack": "蓝色鲸鱼表情包（157 张）", "deepseek-fanart-meme-pack": "DeepSeek 二创（174 张）" };

function pageProfile() {
  S.page = 2;
  const p = S.info.profile;
  const installMemes = S.info.install_memes === true;
  const presets = S.info.voice_presets.map((v, i) =>
    `<button class="chip${v.voice === p.voice ? " on" : ""}" data-i="${i}" type="button">${esc(v.name)}</button>`).join("");
  const memes = Object.entries(p.memes || {}).map(([id, on]) =>
    `<label><input type="checkbox" data-meme="${esc(id)}" ${on ? "checked" : ""}> ${esc(MEME_NAMES[id] || id)}</label>`).join("");
  // 默认不装表情包：连勾选框都不渲染，避免「至少留一套」把用户卡住。
  const memeBlock = installMemes
    ? `<div class="field"><span style="font-weight:600">表情包（已开启安装，至少留一套）</span><div class="checks">${memes}</div>
         <div class="msg">安装时会从资源广场下载这几套；想用自己的图，装好后直接发给她说「存一下」。</div></div>`
    : `<div class="field"><span style="font-weight:600">表情包</span>
         <div class="msg">默认不安装：不下载几百张图，安装包更小，她也不会尝试发图或报「资源未安装」。想用可回上一步在「更多能力」里开启，或装好后到后台「插件 → meme_manager → 资源广场」补装。</div></div>`;
  shell(2, "她是什么样的", "都有默认值，不想改直接点「下一步」。以后在「启动 QQBotAI」里也能改。", `
    <label class="field"><span>名字</span><input id="name" type="text" maxlength="20" value="${esc(p.name)}"></label>
    <label class="field"><span>性格（直接用大白话改）</span><textarea id="persona" rows="7">${esc(p.persona)}</textarea></label>
    <div class="note" style="margin-top:-8px">里面的 <code>{OWNER_QQ}</code> 别删，安装时会换成所选接入方式的主人标识。</div>
    <label class="field"><span>声音（用一句话描述她的声音）</span>
      <div class="row"><input id="voice" type="text" value="${esc(p.voice)}"><button id="listen" type="button">▶ 试听</button></div>
      <div class="row" style="gap:8px">${presets}</div>
      <div class="msg" id="m-voice"></div></label>
    <audio id="player" hidden></audio>
    ${memeBlock}
    <div id="msg" class="msg bad" role="alert"></div>
    ${S.mode === "status" ? "" : `<div id="mini">${miniProgress()}</div>`}`,
    `<button id="back">上一步</button><button class="primary" id="go">${S.mode === "status" ? "保存并重启她" : "下一步"}</button>`);

  document.querySelectorAll(".chip").forEach((b) => (b.onclick = () => {
    $("#voice").value = S.info.voice_presets[b.dataset.i].voice;
    document.querySelectorAll(".chip").forEach((x) => x.classList.toggle("on", x === b));
  }));
  $("#listen").disabled = S.info.voice !== "3";
  if (S.info.voice !== "3") $("#m-voice").textContent = "未启用豆包语音，可稍后在设置中开启。";
  $("#listen").onclick = async () => {
    $("#listen").disabled = true;
    $("#m-voice").className = "msg";
    $("#m-voice").textContent = "豆包在试念，请稍候；试听可能产生费用。";
    const r = await api("/api/preview_voice", { voice: $("#voice").value, name: $("#name").value });
    $("#listen").disabled = false;
    if (!r.ok) {
      $("#m-voice").className = "msg bad";
      $("#m-voice").textContent = r.message;
      return;
    }
    $("#m-voice").textContent = "";
    const a = $("#player");
    a.src = "data:audio/mpeg;base64," + r.audio_b64;
    a.play();
  };
  const collect = () => {
    const memes = { ...(p.memes || {}) };
    document.querySelectorAll("[data-meme]").forEach((c) => (memes[c.dataset.meme] = c.checked));
    return { name: $("#name").value.trim(), persona: $("#persona").value, voice: $("#voice").value.trim(), memes };
  };
  $("#back").onclick = S.mode === "status" ? pageStatus : pageKeys;
  $("#go").onclick = async () => {
    const prof = collect();
    const r = await api("/api/profile", prof);
    if (!r.ok) return ($("#msg").textContent = r.message);
    S.info.profile = prof;
    S.mode === "status" ? applySettings() : pageTasks();
  };
}

// ---------------- 第 4 页：安装进度 ----------------
const ICON = { done: "✓", error: "!", doing: "", todo: "" };

function renderTasks() {
  const p = S.progress;
  const ul = $("#tasks");
  if (!ul || !p) return;
  ul.innerHTML = p.steps.filter((s) => s.key !== "login").map((s) => `
    <li class="${s.status}"><span class="ic">${ICON[s.status]}</span><div>${esc(s.title)}
      ${s.status === "error" ? `<div class="t-msg" style="white-space:pre-wrap">遇到一点状况，请看具体原因：\n${esc(s.message)}</div>` : ""}
      ${s.status === "doing" && s.key === "import" ? `<div class="t-wait">要装插件、写人格、接语音，几分钟</div>` : ""}
      ${s.status === "doing" && s.key === "extract" ? `<div class="t-wait">文件多，大概一两分钟</div>` : ""}
    </div></li>`).join("");
  const err = p.steps.some((s) => s.status === "error");
  $("#retry").hidden = !err;
  const login = p.steps.find((s) => s.key === "login");
  if (login && (login.status === "doing" || login.status === "done") && S.page === 3) {
    if (S.info.platform === "official") {
      if (login.status === "done") { S.page = 5; pageDone(); }
      else pageOfficialBind();
    } else pageQR();
  }
}

function pageTasks() {
  S.page = 3;
  shell(3, "正在安装", "正在后台准备；如果 Windows 显示安全提示，请核对程序来源后再决定是否允许。", `
    <ul class="tasks" id="tasks"></ul>
    <div class="note">关掉窗口也没关系，下次双击一键包、选同一个位置，会接着装。</div>`,
    `<button id="diagnose">检测与修复</button><button class="primary" id="retry" hidden>重试</button>`);
  $("#diagnose").onclick = () => pageDiagnostics(() => { pollProgress(); pageTasks(); });
  $("#retry").onclick = async () => {
    $("#retry").textContent = "别急，再试一次～";
    const result = await api("/api/retry", {});
    if (result.ok) $("#retry").hidden = true;
    else $("#retry").textContent = result.message || "重试失败，请查看日志";
  };
  renderTasks();
}

// ---------------- 本机诊断和受限修复 ----------------
function pageRecovery() {
  clearTimers();
  S.page = -1;
  if (S.info.recovery?.busy) {
    const url = S.info.recovery.continue_url;
    shell(-1, "已有安装窗口", "同一个小窝只交给一个窗口管理，避免重复安装。", `
      <div class="note">${esc(S.info.recovery.message)}</div>
      ${url ? `<a class="button primary" href="${esc(url)}">打开已有窗口</a>` : ""}
      <div id="recover-result" class="msg" role="status"></div>`, `<button id="recheck">已关闭旧窗口，重新检查</button>`);
    $("#recheck").onclick = async () => {
      $("#recheck").disabled = true;
      const result = await api("/api/recover", {action:"recheck"});
      $("#recheck").disabled = false;
      S.info = await api("/api/info");
      if (result.ok && S.info.mode && S.info.mode !== "recovery") {
        S.mode = S.info.mode;
        return S.mode === "status" ? pageStatus() : pagePath();
      }
      if (S.info.recovery?.continue_url && !url) return pageRecovery();
      $("#recover-result").textContent = result.message || "已有窗口仍在运行，请在那里继续。";
    };
    return;
  }
  shell(-1, "需要恢复安装状态", "先恢复状态，再继续启动或修改配置。", `
    <div class="msg bad" role="alert">${esc(S.info.recovery?.message || "安装状态暂时无法读取。")}</div>
    <div class="note">原文件会保留。${S.info.recovery?.backup_available
      ? "已找到可用备份，可以恢复到上一次保存的状态。恢复后不会自动启动服务，请先确认运行状态。"
      : "未找到有效备份。请保留安装目录，检查文件权限或联系维护者；诊断仍可使用。"}</div>
    <div class="msg" id="recover-result" role="status"></div>`,
    `<button id="diagnose">查看诊断</button><button id="recheck">重新检查</button>
     <button class="primary" id="restore" ${S.info.recovery?.backup_available ? "" : "hidden"}>恢复状态备份</button>`,
    "窝里有点小状况，我们一起慢慢收拾好～");
  $("#diagnose").onclick = () => pageDiagnostics(pageRecovery);
  const recover = async (action) => {
    const ids = ["restore", "recheck", "diagnose"];
    ids.forEach(id => $("#" + id).disabled = true);
    $("#recover-result").textContent = "正在检查并恢复…";
    const result = await api("/api/recover", { action });
    S.info = await api("/api/info");
    if (result.ok && S.info.mode && S.info.mode !== "recovery") {
      S.mode = S.info.mode;
      return S.mode === "status" ? pageStatus() : pagePath();
    }
    ids.forEach(id => $("#" + id).disabled = false);
    $("#restore").hidden = !S.info.recovery?.backup_available;
    $("#recover-result").textContent = result.message || "暂时无法恢复，请保留原文件后联系维护者。";
  };
  $("#restore").onclick = () => recover("restore_backup");
  $("#recheck").onclick = () => recover("recheck");
}

async function pageDiagnostics(back) {
  clearTimers();
  S.page = -1;
  shell(-1, "帮我检查一下", "正在检查安装文件，请稍候…", "", "", "让我检查一下小窝，别着急～");
  const report = await api("/api/diagnose");
  if (!Array.isArray(report.items)) {
    shell(-1, "检测失败", "", `<div class="msg bad">${esc(report.message || "无法读取诊断结果")}</div>`,
      `<button id="back">返回</button>`, "让我再检查一下小窝，别着急～");
    $("#back").onclick = back;
    return;
  }
  let repairable = report.items.some(x => ["astrbot_core_missing", "astrbot_path_missing"].includes(x.code));
  const items = report.items.map(x => `<li>${esc(x.message)} <small>(${esc(x.code)})</small></li>`).join("");
  const credentialsInvalid = report.items.some(x => x.code === "qq_credentials_invalid");
  const title = !items ? "检查完成，未发现已知故障" : repairable ? "发现可以修复的问题" : "有问题需要处理";
  const summary = !items ? "文件和最近启动日志未发现已知问题。这不代表 QQ 已成功收信；若没有回复，请返回检查 QQ 连接和平台的内部体验号码。"
    : repairable ? "点一次修复即可，程序会先暂停机器人，再补齐缺失文件。聊天记录和配置会保留。"
    : report.items[0].message;
  shell(-1, title, summary, `
    <div class="msg" id="diag-result" role="status" style="white-space:pre-wrap"></div>
    <details class="help"><summary>查看详细结果与其他帮助</summary>
      ${items ? `<ul class="bullets">${items}</ul>` : "<p>已检查安装文件、运行环境、配置和最近启动错误；QQ 收信需要在绑定页另外确认。</p>"}
      <p>自动修复只补齐同版本的核心文件和运行路径。其他问题请把检测结果交给维护者。</p>
      <button id="ai" ${report.items.length ? "" : "hidden"}>补充解释（当前 AI）</button>
    </details>`,
    `<button id="back">返回</button><button class="primary" id="fix">${credentialsInvalid ? "修改机器人凭证" : repairable ? "一键修复" : "重新检查"}</button>`,
    "我把能修的先修好，你不用研究一堆按钮啦！");
  $("#back").onclick = back;
  if (S.mode === "recovery") {
    $("#fix").hidden = true; $("#ai").hidden = true;
    $("#diag-result").textContent = "请先返回恢复安装状态，再继续操作。";
  }
  $("#fix").onclick = async () => {
    if (credentialsInvalid) return pageKeys(true);
    if (!repairable) return pageDiagnostics(back);
    const button = $("#fix"), result = $("#diag-result");
    button.disabled = true; $("#back").disabled = true; $("#ai").disabled = true;
    try {
      result.textContent = "正在准备修复…";
      const progress = await api("/api/progress");
      if (typeof progress.running !== "boolean") {
        result.textContent = progress.message || "无法确认安装状态，请重试。"; return;
      }
      if (progress.running) {
        result.textContent = progress.waiting === "official_bound"
          ? "现在正在等待绑定，请返回绑定页完成 QQ 设置并发送指令。"
          : "安装仍在进行，请等完成或失败后再修复。";
        return;
      }
      result.textContent = "正在暂停机器人；如弹出 Windows 授权，请按提示操作…";
      const stopped = await api("/api/stop", {});
      if (!stopped.ok) { result.textContent = stopped.message || "无法暂停机器人，尚未进行修复。"; return; }
      result.textContent = "正在补齐安装文件，可能需要几分钟…";
      const r = await api("/api/repair", {});
      if (r.ok) { repairable = false; button.textContent = "重新检查"; }
      result.textContent = r.ok && Array.isArray(r.report?.items)
        ? `修复步骤已完成。${r.report.items.length ? "还有提示，请展开详细结果或联系维护者。\n" + r.report.items.map(x => x.message).join("\n") : "未发现其他已知文件问题。"}\n请返回后${S.mode === "status" ? "启动机器人" : "点击重试安装"}；历史启动错误会在下次启动后更新。`
        : (r.message || "修复没有完成，请重试或联系维护者。");
    } finally { button.disabled = false; $("#back").disabled = false; $("#ai").disabled = false; }
  };
  $("#ai").onclick = async () => {
    const yes = await confirmBox({
      title: "发送诊断码给当前 AI",
      body: `<p>将使用你配置的那家 AI 服务，向它发送以下固定诊断码：<br><code>${esc(report.items.map(x => x.code).join(", ") || "无")}</code>。</p>
        <p>如果日志显示缺少 Python 模块，也会发送该模块名。不会发送原始日志、聊天记录、路径或其他配置。请求可能产生少量 API 费用；模型只给建议，不会执行命令。</p>`,
      ok: "同意并分析",
    });
    if (!yes) return;
    $("#ai").disabled = true;
    $("#diag-result").textContent = "正在分析…";
    const r = await api("/api/ai_diagnose", {consent: true});
    $("#ai").disabled = false;
    $("#diag-result").textContent = r.ok ? r.advice : (r.message || "分析失败");
  };
}

// ---------------- 第 5 页：官方机器人绑定 ----------------
function pageOfficialBind() {
  clearTimers();
  S.page = 4;
  shell(4, "绑定主人", "复制指令 → 用你的 QQ 私聊机器人 → 回来检查结果。", `
    <div class="note">QQ 平台的接收方式需选 <b>WebSocket</b>。绑定前不会开启普通聊天，请保管好指令。</div>
    <div class="status-card">
      <label for="bind-code"><strong>发送给机器人的指令</strong></label>
      <div class="bind-command"><input id="bind-code" type="text" readonly spellcheck="false" autocomplete="off" placeholder="正在获取…">
        <button id="bind-copy" disabled>复制指令</button></div>
      <div id="bind-copy-result" class="msg" role="status"></div>
      <p id="bind-hint">请发送整行文字。指令 10 分钟有效，过期会自动更新。</p>

      <div id="bind-message" role="status">正在检查连接…</div>
    </div>
    <details class="help" id="bind-help"><summary>已经发送，为什么没收到？</summary>
      ${OFFICIAL_CONNECTION_HELP}<button id="bind-diagnose">检查安装文件</button>
    </details>`,
    `<button id="bind-back">修改机器人凭证</button><button id="bind-retry">重新连接</button>
      <button id="bind-sent" class="primary" disabled>我已发送，检查结果</button>
      <button id="bind-confirm" class="primary" disabled hidden>是我发的，完成绑定</button>`,
    "快私聊我发送绑定指令，认准主人后就能一起玩啦！");
  const anchor = $("#bind-code"), button = $("#bind-confirm"), message = $("#bind-message");
  const retry = $("#bind-retry"), copy = $("#bind-copy"), sent = $("#bind-sent"), help = $("#bind-help");
  let busy = false, confirming = false, candidateId = "", code = "", checked = false, bound = false, renewed = false;
  $("#bind-back").onclick = () => pageKeys(true, pageOfficialBind);
  $("#bind-diagnose").onclick = () => pageDiagnostics(pageOfficialBind);
  copy.onclick = async () => {
    if (!code) return;
    renewed = false;
    await copyField(anchor, $("#bind-copy-result"), "已复制！去 QQ 私聊机器人粘贴发送，再回来检查。");
  };
  retry.onclick = () => applySettings("reconnect");
  button.onclick = async () => {
    if (confirming || !candidateId) return;
    confirming = true; button.disabled = true; sent.disabled = true;
    const r = await api("/api/official_bind/confirm", {candidate_id: candidateId});
    if ($("#bind-code") !== anchor) return;
    confirming = false;
    if (r.ok) return pageBindingFinish();
    message.textContent = r.message || "绑定未完成，请重试。";
    if (!r.ok) { button.disabled = false; sent.disabled = false; }
  };
  const tick = async (manual = false) => {
    if (busy || confirming || $("#bind-code") !== anchor) return;
    busy = true; sent.disabled = true;
    if (manual) { sent.textContent = "正在检查…"; message.textContent = "正在检查有没有收到你的指令…"; }
    try {
      const r = await api("/api/official_bind" + (manual ? "?check=1" : ""));
      if ($("#bind-code") !== anchor) return;
      if (!r.ok) {
        candidateId = ""; code = ""; anchor.value = ""; anchor.placeholder = "暂时无法获取绑定指令";
        message.textContent = r.message || "无法获取绑定状态，请点击检查重试。";
        message.className = "msg bad"; button.disabled = true; button.hidden = true; copy.disabled = true; sent.hidden = true; return;
      }
      candidateId = r.candidate_id || ""; bound = !!r.bound;
      if (bound) return pageBindingFinish();
      if (code && r.code && code !== r.code) { renewed = true; $("#bind-copy-result").textContent = ""; }
      const credentialsInvalid = r.issue_code === "qq_credentials_invalid";
      $("#bind-back").className = credentialsInvalid ? "primary" : "";
      retry.hidden = credentialsInvalid;
      $("#bind-hint").textContent = credentialsInvalid ? "请先修正凭证，验证通过后再继续私聊绑定。"
        : "请发送整行文字。指令 10 分钟有效，过期会自动更新。";
      code = credentialsInvalid ? "" : r.code || "";
      anchor.value = code; anchor.placeholder = credentialsInvalid ? "先修正凭证，再获取指令" : "正在获取…";
      copy.disabled = !code || bound;
      button.disabled = !r.candidate || !candidateId || bound;
      button.hidden = button.disabled;
      sent.hidden = !button.disabled || r.issue_code === "qq_credentials_invalid";
      message.className = "msg";
      if (r.candidate && candidateId) {
        message.textContent = "收到绑定指令啦！如果是你刚才发送的，请点「是我发的，完成绑定」。";
        message.className = "msg ok";
      } else {
        const receipts = {
          wrong_code: "收到绑定指令，但和当前指令不匹配。请重新复制上方整行文字再发送。",
          not_command: "收到私聊消息，但不是完整的绑定指令。请点「复制指令」，把整行文字发给机器人。",
          expired: "刚收到的指令已过期，请复制上方最新指令再发送。",
          invalid_sender: "收到指令，但 QQ 没有提供可用的私聊身份。请确认是在消息列表私聊机器人，并联系维护者。",
          write_error: "收到指令，但没能保存绑定结果。请检查安装目录是否可写，再发送一次。",
          received: "已收到指令，正在读取绑定结果，请稍候…",
        };
        const connection = {
          ready: checked ? "还没收到你的私聊消息。请展开下方帮助，确认 QQ 平台选了 WebSocket，并添加了你的内部体验号码，再重新发送。"
            : "QQ 连接已建立。发送指令后，点「我已发送，检查结果」。",
          starting: "正在连接 QQ，请稍候再发送指令。",
          disconnected: "QQ 连接已断开，请检查网络和平台设置；恢复连接后再发送指令。",
          unknown: "暂时无法确认 QQ 连接，请稍后再检查；仍无变化时请展开下方帮助。",
        };
        message.textContent = r.problem || receipts[r.receipt] || (renewed ? "绑定指令已更新，请重新复制上方指令并发送。" : connection[r.connection]) || r.message || "正在等待私聊指令…";
        if (r.problem || ["wrong_code", "not_command", "expired", "invalid_sender", "write_error"].includes(r.receipt)) message.className = "msg bad";
        if (checked && (!r.receipt || r.receipt === "not_received")) help.open = true;
      }
    } finally {
      busy = false;
      if ($("#bind-code") === anchor) { sent.disabled = !code || bound || confirming; sent.textContent = "我已发送，检查结果"; }
    }
  };
  sent.onclick = () => { checked = true; return tick(true); };
  tick();
  S.timers.push(setInterval(() => tick(), 1500));
}

function pageBindingFinish() {
  clearTimers();
  S.page = 4;
  const generation = S.timerGeneration, started = Date.now();
  shell(4, "认主成功，正在收尾", "主人已经记住了，不用再发送指令。完成后会自动进入下一页。", `
    <div class="finishing" role="status" aria-live="polite">
      <img class="finishing-avatar" src="/img/hug.jpg" alt="正在整理小窝">
      <h2>正在把主人记下来…</h2>
      <div class="working-bar" aria-hidden="true"></div>
      <p id="finish-message">正在保存主人资料…</p>
      <small id="finish-time">已等待 0 秒</small>
    </div><div id="finish-error" class="msg bad" role="alert"></div>`,
    `<button id="finish-help">遇到问题</button><button id="finish-retry" class="primary" hidden>重试收尾</button>`,
    "认准主人啦！我记好了，再检查一下 QQ 连上没有～");
  $("#finish-help").onclick = () => pageDiagnostics(pageBindingFinish);
  $("#finish-retry").onclick = async () => {
    $("#finish-retry").disabled = true;
    const result = await api("/api/retry", {});
    if (generation !== S.timerGeneration) return;
    $("#finish-retry").disabled = false;
    if (result.ok) { $("#finish-retry").hidden = true; tick(); }
    else $("#finish-error").textContent = result.message || "重试未完成";
  };
  let busy = false;
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      const progress = await api("/api/progress");
      if (generation !== S.timerGeneration) return;
      const login = progress.steps?.find(x => x.key === "login");
      if (login?.status === "done") return pageDone();
      $("#finish-time").textContent = `已等待 ${Math.floor((Date.now() - started) / 1000)} 秒`;
      $("#finish-message").textContent = login?.status === "doing" ? login.message || "正在保存资料并确认 QQ 连接…" : "正在准备收尾…";
      $("#finish-error").textContent = login?.status === "error" ? login.message : progress.message || "";
      $("#finish-retry").hidden = login?.status !== "error";
    } finally { busy = false; }
  };
  tick();
  S.timers.push(setInterval(tick, 1000));
}

// ---------------- 第 5 页：扫码 ----------------
const LOGIN_TEXT = {
  starting: ["正在准备二维码…", "wait"],
  need_scan: ["用登着小号的手机 QQ 扫一下", "wait"],
  scanned: ["扫到了，在手机上点「确认登录」", "wait"],
  online: ["已登录，小号的大门打开啦！", "on"],
  offline: ["小号掉线了，等一下会出新的二维码", "off"],
  error: ["二维码已失效，请重新获取", "off"],
};

function qrBlock() {
  return `<div class="qr">
    <div class="frame"><img id="qr" alt="QQ 登录二维码" hidden><div id="qrwait" class="qr-wait"><span class="spin" id="qrspinner"></span><span id="qrwaittext">正在准备二维码</span></div></div>
    <div class="status-big"><span class="dot wait" id="dot"></span><span id="qrstate" role="status">正在准备二维码…</span></div>
    <div><button id="reqr">刷新二维码</button></div>
    <div class="msg" id="qrmsg">请用 QQ 小号扫码；如果加载时间较长，可尝试刷新。</div>
  </div>`;
}

function makeQRController() {
  const btn = $("#reqr"), img = $("#qr"), wait = $("#qrwait"), spinner = $("#qrspinner"), waitText = $("#qrwaittext"), state = $("#qrstate"), dot = $("#dot"), msg = $("#qrmsg");
  let latest = "", blocked = null, loaded = "", loading = "", generation = 0, refreshing = false;
  const active = () => $("#qr") === img;
  const hide = () => { img.hidden = true; wait.hidden = false; };
  btn.onclick = async () => {
    if (refreshing) return;
    refreshing = true;
    blocked = latest;
    generation++;
    loaded = loading = "";
    hide();
    spinner.hidden = false;
    waitText.textContent = "正在刷新二维码";
    btn.disabled = true;
    btn.textContent = "正在刷新…";
    state.textContent = "正在获取新二维码，请稍候…";
    const r = await api("/api/refresh_qr", {});
    if (!active()) return;
    refreshing = false;
    btn.disabled = false;
    btn.textContent = "刷新二维码";
    msg.textContent = r.ok ? "正在等待新二维码，请勿扫描之前的二维码。" : (r.message || "刷新失败，请重试。");
  };
  return { update(r) {
    if (!active()) return;
    const status = r.status || "starting";
    const revision = r.qr_revision || "";
    latest = revision || latest;
    if (status === "error") blocked = latest;
    const [text, color] = LOGIN_TEXT[status] || LOGIN_TEXT.starting;
    state.textContent = refreshing ? "正在获取新二维码，请稍候…" : text;
    dot.className = "dot " + color;
    spinner.hidden = status === "error" && !refreshing;
    waitText.textContent = refreshing ? "正在刷新二维码" : status === "error" ? "二维码已失效" :
      status === "scanned" ? "已扫码，请在手机上确认" : "正在准备二维码";
    if (r.error) msg.textContent = "NapCat：" + r.error + "。请尝试刷新二维码。";
    if (status !== "need_scan" || !revision || revision === blocked || refreshing) {
      generation++;
      loading = "";
      hide();
      if (status === "online") wait.hidden = true;
      return;
    }
    if (revision === loaded) { img.hidden = false; wait.hidden = true; return; }
    if (revision === loading) return;
    hide();
    loading = revision;
    const request = ++generation;
    const fresh = new Image();
    fresh.onload = () => {
      if (!active() || request !== generation) return;
      img.src = fresh.src;
      img.hidden = false;
      wait.hidden = true;
      loaded = revision;
      loading = "";
      msg.textContent = "请用 QQ 小号扫描上方二维码。";
    };
    fresh.onerror = () => {
      if (!active() || request !== generation) return;
      loading = "";
      hide();
      msg.textContent = "二维码没搬过来，正在重试；也可以点击刷新。";
    };
    fresh.src = `/api/qr?token=${encodeURIComponent(window.TOKEN)}&rev=${encodeURIComponent(revision)}`;
  } };
}

function pollLogin(onOnline) {
  const qr = makeQRController();
  let busy = false;
  const tick = async () => {
    if (busy) return;
    busy = true;
    try {
      const r = await api("/api/login");
      if (!$("#qrstate")) return;
      qr.update(r);
      if (r.status === "online") onOnline();
    } finally { busy = false; }
  };
  tick();
  S.timers.push(setInterval(tick, 5000));
}

function pageQR() {
  S.page = 4;
  shell(4, "扫码登录小号", "用<b>小号</b>扫，不是你自己的大号。扫完在手机上确认。", qrBlock(), "");
  let done = false;
  pollLogin(() => {
    if (done) return;
    done = true;
    clearTimers();
    pollProgress();
    setTimeout(pageDone, 800);
  });
}

// 状态页里的重新扫码：登录好了就回主页，不像安装时往下走
function pageRescan() {
  clearTimers();
  S.page = -1;
  shell(-1, "扫码登录小号", "用<b>小号</b>扫，不是你自己的大号。扫完在手机上确认。", qrBlock(),
    `<button id="back">返回</button><span></span>`, "换好小号，我们再一起出发～");
  $("#back").onclick = pageStatus;
  let done = false;
  pollLogin(() => {
    if (done) return;
    done = true;
    clearTimers();
    setTimeout(pageStatus, 800);
  });
}

// ---------------- 第 6 页：完成 ----------------
async function pageDone() {
  S.page = 5;
  clearTimers();
  S.info = await api("/api/info");   // 安装过程中写入的本地模型部署结果要在这里读到
  const d = await api("/api/done");
  if (!d.dashboard_url || !d.username || !d.password) {
    shell(5, "安装已收尾", "后台信息暂时没有读到，可以重试获取。", `<div class="msg bad">${esc(d.message || "无法获取后台信息")}</div>`, `<button id="done-retry">重新获取</button>`);
    $("#done-retry").onclick = pageDone;
    return;
  }
  const fields = [["address", "后台地址", d.dashboard_url], ["username", "后台账号", d.username], ["password", "后台密码", d.password]];
  const name = S.info.profile?.name || "小Q";
  shell(5, `${esc(name)}已配置`, S.info.platform === "official"
    ? "主人绑定已完成。用刚才绑定的 QQ 私聊机器人，说句「在吗」试试。"
    : "用你的大号私聊小号，说句「在吗」试试。", `
    ${localModelHint()}
    <div class="note">桌面放了一个「启动 QQBotAI」。电脑重启后双击它，可以重新启动服务。<br>
    电脑睡眠或关机时她就下线了，笔记本记得关掉自动睡眠。</div>
    <dl class="info credentials">${fields.map(([id, label, value]) => `<dt><label for="done-${id}">${label}</label></dt>
      <dd><input id="done-${id}" type="${id === "password" ? "password" : "text"}" value="${esc(value)}" readonly autocomplete="off">
        <button id="copy-${id}" aria-label="复制${label}">复制</button></dd>`).join("")}</dl>
    <div id="done-copy-result" class="msg" role="status"></div>
    <div class="msg">这组账号密码也存进了安装目录里的「我的信息.txt」。别截图发群。</div>`,
    `<a href="${esc(d.dashboard_url)}" target="_blank"><button type="button">打开后台</button></a><button class="primary" id="fin">完成</button>`);
  fields.forEach(([id, label]) => {
    $("#copy-" + id).onclick = () => copyField($("#done-" + id), $("#done-copy-result"), `${label}已复制`);
  });
  $("#fin").onclick = pageStatus;
}

// ---------------- 状态页（桌面快捷方式打开的） ----------------
function statusView(s, official) {
  if (typeof s.astrbot !== "boolean" || typeof s.napcat !== "boolean")
    return { text: "暂时无法获取状态，正在重试…", dot: "wait", known: false, canAutoStart: false };
  const running = s.astrbot && (official || s.napcat);
  let text, dot;
  if (s.starting) [text, dot] = ["正在启动，请稍候…", "wait"];
  else if (!official && s.login === "online" && !s.napcat) [text, dot] = ["QQ 已连接，正在确认服务状态", "wait"];
  else if (!running && (s.astrbot || s.napcat)) [text, dot] = ["部分服务未运行", "wait"];
  else if (!running) [text, dot] = ["她下线了", "off"];
  else if (official && s.connection_error) [text, dot] = ["QQ 连接失败", "off"];
  else if (official && s.qq_connection === "ready") [text, dot] = ["QQ 已连接，可以聊天了", "on"];
  else if (official && s.qq_connection === "disconnected") [text, dot] = ["QQ 连接中断", "wait"];
  else if (official) [text, dot] = ["程序已启动，正在确认 QQ 连接", "wait"];
  else if (s.login === "online") [text, dot] = [`在线${s.qq ? "（小号 " + s.qq + "）" : ""}`, "on"];
  else if (["need_scan", "scanned", "error"].includes(s.login)) [text, dot] = ["需要扫码登录", "wait"];
  else if (s.login === "offline") [text, dot] = ["QQ 已断开，等待重新连接", "wait"];
  else [text, dot] = ["正在确认 QQ 连接…", "wait"];
  // 绝不自动启动：双击 QQBotAI / 开机 / 打开状态页都只显示状态，
  // 一切服务都必须由用户亲手点「让她上线」。canAutoStart 恒为 false。
  return { text, dot, known: true, running, reconnect: official && running && !s.starting && (s.qq_connection !== "ready" || !!s.connection_error), canAutoStart: false, manualStartRequired: !!s.manual_start_required && !running };
}

async function pageStatus() {
  clearTimers();
  S.page = -1;
  S.info = await api("/api/info");
  const name = S.info.profile?.name || "小Q";
  shell(-1, esc(name), "她住在你电脑里。不做开机自启动：每次都要双击 QQBotAI 打开这个页面，再亲手点「让她上线」。", `
    ${localModelHint()}
    <div class="status-card"><div class="status-big" role="status"><span class="dot" id="sdot"></span><span id="stext">正在检查状态…</span></div>
      <div class="note" id="manual-hint" hidden>所有服务都停着。开机、双击图标、打开这个页面都不会自动启动；点下面的「让她上线」才会正式启动。</div>
      <div class="note" id="lmrel" hidden>本地模型已暂停，显存已释放。点「让她上线」会重新启用。</div>
      <div class="note" id="router-hint" hidden></div>
      <p>「暂停聊天」会停掉机器人，并一起卸载本地模型、停掉智能路由网关、释放显存（打游戏更省心），本窗口保留；「全部停止并退出」还会关掉控制程序。本包不写注册表启动项、启动文件夹或计划任务，电脑重启后不会自己跑起来。</p>
      <div class="msg">当前实际调用的 AI：<b>${esc(S.info.ai_model || "")}</b>　接口：${esc(S.info.ai_base_url || "")}。<br>AstrBot 后台「模型提供商」下拉里显示的 <code>deepseek/deepseek-flash</code> 是本包为兼容旧安装保留的<b>内部 ID</b>，不是实际模型；换过服务商后也仍是这个名字，以这里显示的模型名为准。</div>
      <div class="acts"><button class="primary big" id="up" disabled>让她上线</button><button class="big" id="down" disabled>暂停聊天</button><button id="quit">全部停止并退出</button></div></div>
    <div id="sqr" hidden>${qrBlock()}</div>
    <div id="serr" class="msg bad" role="alert"></div>
    <div class="group"><h3>遇到问题</h3><div class="acts">
      <button id="diagnose">检测与修复</button>
    </div></div>
    <div class="group"><h3>改设置</h3><div class="acts">
      <button id="edit-prof">改名字 / 性格 / 声音</button>
      <button id="edit-keys">改 AI 设置 / key</button>
      <button id="switch-qq" ${S.info.platform === "official" ? "hidden" : ""}>退出小号 / 换一个</button>
    </div></div>
    <div class="group"><h3>移除程序</h3><div class="acts">
      <button class="danger-ghost" id="uninstall">彻底卸载</button>
    </div>
    <div class="msg">卸载会删除本安装目录内的文件；暂时不用时选择上方「全部停止并退出」。</div></div>`, "");
  let actionPending = false, actionError = "", revision = 0, reconnect = false;
  const act = async (path, text) => {
    if (actionPending) return { ok: false, message: "请等待当前操作完成" };
    actionPending = true;
    revision++;
    actionError = "";
    const controls = ["up", "down", "diagnose", "edit-keys", "edit-prof", "switch-qq", "quit", "uninstall"];
    controls.forEach(id => $("#" + id).disabled = true);
    $("#stext").textContent = text;
    // 唯一的启动入口：后端只认用户亲手点「让她上线」带上来的 manual=true，
    // 打开状态页 / 刷新 / 轮询 / 开机都不会隐式启动任何服务。
    const result = await api(path, path === "/api/start" ? { manual: true } : {});
    actionPending = false;
    if ($("#stext") !== anchor) return result;
    controls.forEach(id => $("#" + id).disabled = false);
    actionError = result.ok ? "" : result.message || "操作失败，请重试";
    $("#serr").textContent = actionError;
    return result;
  };
  $("#up").onclick = async () => {
    if (reconnect && !(await act("/api/stop", "正在重新连接前停止服务…")).ok) return tick();
    await act("/api/start", "正在启动并连接 QQ…"); tick();
  };
  $("#down").onclick = async () => { await act("/api/stop", "正在停止后台；如弹出 Windows 授权，请按提示操作…"); tick(); };
  $("#diagnose").onclick = () => pageDiagnostics(pageStatus);
  $("#edit-keys").onclick = () => { clearTimers(); pageKeys(); };
  $("#edit-prof").onclick = () => { clearTimers(); pageProfile(); };
  $("#switch-qq").onclick = async () => {
    const yes = await confirmBox({
      title: "退出小号 / 换一个",
      body: `<p>会停止当前 QQ 服务、忘记本安装记住的小号，然后准备新的二维码。</p>
        <div class="note">想换号就用另一个小号扫；不想再用了，出码后直接点「让她下线」就行。<br>
        QQ 客户端的登录记录和聊天数据会保留；若客户端仍自动登录原账号，请在 QQ 中手动退出后再扫码。<br>
        名字、性格、聊天记忆和表情包都留着。</div>`,
      ok: "退出登录",
    });
    if (!yes) return;
    if (!(await act("/api/switch_qq", "正在退出小号；如弹出 Windows 授权，请按提示操作…")).ok) return tick();
    if (!(await act("/api/start", "正在准备新二维码…")).ok) return tick();
    pageRescan();
  };
  $("#quit").onclick = async () => {
    const yes = await confirmBox({
      title: "全部停止并退出",
      body: `<p>她会下线，后台也一起关掉，不再占电脑资源。</p>
        <div class="note">什么都不会删。想让她回来，双击桌面的「启动 QQBotAI」。</div>`,
      ok: "全部停止并退出",
    });
    if (!yes) return;
    if (!(await act("/api/quit", "正在停止并退出；如弹出 Windows 授权，请按提示操作…")).ok) return tick();
    clearTimers();
    shell(-1, "她下线了", "已经全部停掉。", `
      <div class="note">想让她回来，双击桌面的「启动 QQBotAI」，再点「让她上线」。这个窗口可以关了。</div>`,
      `<span></span><button class="primary" id="fin">关闭窗口</button>`, "我先睡一小会儿，等你叫我再一起玩～");
    $("#fin").onclick = () => window.close();
  };
  $("#uninstall").onclick = async () => {
    const yes = await confirmBox({
      title: "彻底卸载",
      danger: true,
      need: "卸载",
      body: `<p>会删掉下面这些，<b>删了找不回来</b>：</p>
        <ul class="bullets">
          <li>安装目录 <code>${esc(S.info.root || "")}</code> 里的全部文件</li>
          <li>她的聊天记忆、表情包、你填的 key</li>
          <li>指向本安装的桌面图标及可确认归属的窗口缓存</li>
        </ul>
        <div class="note">QQ 客户端、QQ 登录记录、聊天数据及其他安装会保留。无法确认归属的旧版窗口缓存也会保留。<br>
        只是暂时不用的话，点上一个「全部停止并退出」就够了。</div>`,
      ok: "我确定，卸载",
    });
    if (!yes) return;
    const r = await act("/api/uninstall", "正在停止服务；如弹出 Windows 授权，请按提示操作…");
    if (!r.ok) return tick();
    clearTimers();
    shell(-1, "正在卸载", "服务已停止，正在清理文件。", `
      <div class="note">窗口将自动关闭。清理结果会记在：<br><code>${esc(r.log || "")}</code><br>
      想再装回来，重新双击一键包。</div>`,
      `<span></span><button class="primary" id="fin">关闭窗口</button>`, "行李已经收好啦，谢谢你陪我玩～");
    $("#fin").onclick = () => window.close();
  };
  const anchor = $("#stext"), qr = makeQRController();
  let busy = false, initial = !S.statusVisited;
  S.statusVisited = true;
  const tick = async () => {
    if (busy || actionPending) return;
    busy = true;
    const observed = revision;
    try {
      const s = await api("/api/status");
      if ($("#stext") !== anchor || actionPending || observed !== revision) return;
      const official = S.info.platform === "official", view = statusView(s, official);
      anchor.textContent = view.text;
      $("#sdot").className = "dot " + view.dot;
      if (!view.known) {
        $("#serr").textContent = s.message || "状态服务暂时不可用，请稍后重试。";
        $("#up").disabled = !!s.permission_denied;
        $("#down").disabled = false;
        return;
      }
      reconnect = !!view.reconnect;
      $("#up").textContent = reconnect ? "重新连接" : "让她上线";
      const pausedLocal = !!(s.local_model_active && s.local_model_released);
      const lmrel = $("#lmrel");
      if (lmrel) lmrel.hidden = !pausedLocal;
      const lmhint = $("#lmhint");
      if (lmhint) lmhint.hidden = pausedLocal;
      const manualHint = $("#manual-hint");
      if (manualHint) manualHint.hidden = !view.manualStartRequired;
      const routerHint = $("#router-hint");
      if (routerHint) {
        const rs = s.router_status || {};
        routerHint.hidden = !rs.enabled;
        if (rs.enabled) {
          const pools = (rs.summary && rs.summary.pools) || [];
          const unavailable = pools.filter(p => p.state && p.state !== "ACTIVE");
          const vh = rs.vision_handoff || {};
          const vhNote = vh.enable
            ? `<br>带图自动接管已开启：纯文字全走云端主模型，发图才按需加载本地看图模型，答完 ${esc(String(vh.idle_unload_seconds || 60))} 秒自动卸载显存` +
              (vh.cloud_fallback ? "；本地不可用时走云端看图兜底" : "")
            : "";
          routerHint.innerHTML = (rs.ok
            ? `智能额度路由（L3）运行中 · 端口 ${esc(String(rs.port))} · ${pools.length} 个额度池` +
              (unavailable.length ? ` · <b>${unavailable.length} 个暂不可用</b>（会自动切到其它模型）` : " · 全部可用")
            : `智能额度路由（L3）已开启但网关没响应（端口 ${esc(String(rs.port))}）；AstrBot 仍会按备用模型顺序直连，不影响聊天。点「让她上线」可重新拉起。`) + vhNote;
        }
      }
      $("#serr").textContent = actionError || s.error || s.connection_error || "";
      $("#up").disabled = view.running && !reconnect || s.starting || s.login === "online" && !s.napcat;
      $("#down").disabled = !s.astrbot && !s.napcat && !s.starting;
      const needQR = !official && ["need_scan", "scanned", "error"].includes(s.login);
      $("#sqr").hidden = !needQR;
      if (needQR) qr.update({ status: s.login, error: s.login_error, qr_revision: s.qr_revision });
      if (initial) {
        initial = false;
        // 以前这里会按 canAutoStart 隐式调 /api/start。已按需求移除：
        // 不做开机自启动，打开状态页也不启动，只有点「让她上线」才启动。
      }
    } finally { busy = false; }
  };
  tick();
  S.timers.push(setInterval(tick, 3000));
}

// 改完设置：原地等重启，不要把人甩回安装向导
async function applySettings(action = "apply") {
  clearTimers();
  S.page = -1;
  shell(-1, action === "reconnect" ? "正在重新连接" : "正在应用改动",
    action === "reconnect" ? "正在重启连接，已安装的文件和聊天资料会保留。如弹出 Windows 授权，请按提示操作。"
      : "在重写配置、重启她。如弹出 Windows 授权，请按提示操作。", `
    <ul class="tasks" id="tasks"></ul>
    <div class="note">完成后会自动回到下一步；还没认主的会继续绑定。</div>
    <div id="msg" class="msg bad" role="alert"></div>`,
    `<button id="apply-back" disabled>返回</button><button class="primary" id="retry" hidden>重试</button>`, "我去整理一下小窝，等会儿就回来陪你～");
  $("#apply-back").onclick = S.info.platform === "official" ? pageOfficialBind : S.mode === "install" ? pageTasks : pageStatus;
  $("#retry").onclick = async () => { await api("/api/retry", {}); $("#retry").hidden = true; };
  const generation = S.timerGeneration;
  const result = await api(action === "reconnect" ? "/api/reconnect" : "/api/apply", {});
  if (generation !== S.timerGeneration) return;
  $("#apply-back").disabled = false;
  if (!result.ok) {
    const title = $(".main h1");
    if (title) title.textContent = action === "reconnect" ? "重新连接未完成" : "应用改动未完成";
    $("#msg").textContent = result.message || "应用改动失败，请重试。";
    $("#retry").hidden = false;
    $("#retry").onclick = () => applySettings(action);
    return;
  }
  const tick = async () => {
    const progress = await api("/api/progress");
    if (generation !== S.timerGeneration || !$("#tasks")) return;
    S.progress = progress;
    renderApplying();
    if (S.progress.finished) return clearTimers(), S.mode === "install" ? pageDone() : pageStatus();
    if (S.progress.waiting === "official_bound") return pageOfficialBind();
    // 改完 key 后登录可能失效。只有真的要扫码才跳过去：登录还在的话这一步瞬间就过了，
    // 光看 status === "doing" 会白闪一下二维码页
    const login = S.progress.steps?.find((s) => s.key === "login");
    if (login && login.status === "doing") {
      const l = await api("/api/login");
      if (["need_scan", "scanned", "error"].includes(l.status)) { clearTimers(); pageRescan(); }
    }
  };
  tick();
  S.timers.push(setInterval(tick, 1500));
}

function renderApplying() {
  const p = S.progress;
  const ul = $("#tasks");
  if (!ul || !p) return;
  // 只列这次重跑的几步，解压之类早就做完的不用再刷一遍
  const keys = ["configs", "account_bridge", "local_model", "astrbot", "napcat", "import", "login"];
  ul.innerHTML = p.steps.filter((s) => keys.includes(s.key)).map((s) => `
    <li class="${s.status}"><span class="ic">${ICON[s.status]}</span><div>${esc(s.title)}
      ${s.status === "error" ? `<div class="t-msg" style="white-space:pre-wrap">${esc(s.message)}</div>` : ""}
    </div></li>`).join("");
  $("#retry").hidden = !p.steps.some((s) => s.status === "error");
}

// ---------------- 入口 ----------------
(async () => {
  S.info = await api("/api/info");
  // 版本号由 app/version.py 单一来源下发，升级时不用再改前端 HTML
  if (S.info?.app_version) document.title = `QQBotAI v${S.info.app_version} 一键包`;
  if (!S.info || !S.info.mode) {
    $("#app").innerHTML = `<div class="shell"><main class="main"><h1>出错了</h1><p class="sub" style="white-space:pre-wrap">${esc(S.info?.message || "打不开安装程序")}</p></main></div>`;
    return;
  }
  S.mode = S.info.mode;
  if (S.mode === "recovery") pageRecovery();
  else if (S.mode === "status") pageStatus();
  else pagePath();
})();
