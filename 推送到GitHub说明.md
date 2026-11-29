# 一键强制推送到 GitHub

把当前这份源码**强制覆盖**到你的 fork：

> **https://github.com/radix-angelicae/DSQQ-AnyAI**（分支 `main`）

## 原作者声明（脚本会自动保证）

| 项 | 内容 |
|---|---|
| 原作者 | **Jack-Cherish** · https://github.com/Jack-Cherish |
| 原项目 | **Jack-Cherish/DSQQ** · https://github.com/Jack-Cherish/DSQQ |
| 本仓库 | radix-angelicae/DSQQ-AnyAI · **fork，GitHub 上已保留 fork 标记** |

三处都会写上作者和链接，重复运行不会重复插入：

1. `README.md` 顶部 `<!-- ORIGINAL-AUTHOR:BEGIN -->` 块
2. `NOTICE.md` 完整声明（含上游组件许可）
3. git commit message 的 `Original-Author` / `Original-Repository` trailer

> **force push 不会取消 fork 标记**。GitHub 的 fork 关系由平台侧仓库 ID 维护，
> 只更新你自己这个仓库的 `main` 分支引用；上游 `Jack-Cherish/DSQQ` 一个字节都不会动。

## 用之前准备认证（三选一）

**A. 环境变量 Token（最省事）**

在 GitHub → Settings → Developer settings → Personal access tokens 建一个
**Fine-grained token**，只授权 `radix-angelicae/DSQQ-AnyAI` 的 `Contents: Read and write`：

```cmd
set GITHUB_TOKEN=github_pat_xxxxxxxx
push_to_github.bat --yes
```

或 PowerShell：

```powershell
$env:GITHUB_TOKEN = "github_pat_xxxxxxxx"
.\push_to_github.bat --yes
```

Token **只在进程内存里**通过 `git -c http.*.extraheader` 传递，不写 `.git/config`、
不拼进 URL、不打印；脚本对 git 的所有输出还会再做一次脱敏。

**B. 本机 git 已登录**（GitHub Desktop / Git Credential Manager / `gh auth setup-git`）
直接双击即可，第一次可能弹浏览器登录。

**C. SSH**

```cmd
push_to_github.bat --ssh --yes
```

用 `git@github.com:radix-angelicae/DSQQ-AnyAI.git`，需要本机已配好 SSH key。
`--ssh` 时会忽略 `GITHUB_TOKEN`。

## 代理：默认走 10808

GitHub 在国内基本连不上，所以 **`fetch` / `ls-remote` / `push` 这些联网操作默认全部走
`http://127.0.0.1:10808`**，和构建脚本下载资源用的是同一个端口。先把你的代理软件开着再推。

注入方式是 `git -c http.proxy=...` 命令行参数，**不写 `.git/config`**、不改全局 git 设置、
不拼进 URL；git 的 `http.proxy` 同时覆盖 `http://` 和 `https://` 远端，所以不用再加
`https.proxy`。Token 的 `extraheader` 和代理参数可以共存。

| 情况 | 命令 |
|---|---|
| 默认（10808 已开） | `push_to_github.bat --yes` |
| 代理在别的端口 | `push_to_github.bat --yes --proxy 10809` |
| 代理是 socks5 | `push_to_github.bat --yes --proxy socks5://127.0.0.1:10808` |
| 用环境变量固定 | `set DSQQ_PUSH_PROXY=10809` 后正常双击 |
| 公司网络能直连 | `push_to_github.bat --yes --no-proxy` |

优先级：`--no-proxy` > `--proxy` > `DSQQ_PUSH_PROXY` > 默认 `10808`。
`--proxy` 也接受 `127.0.0.1:10808`、`host:port` 或完整 URL，光填 `10809` 会自动补成
`http://127.0.0.1:10809`。

**代理没开不会闷头报一堆连接错误**：真正 push 之前脚本会先 TCP 探一下这个端口，
不通就直接中止并告诉你「先开 10808，或 `--proxy` / `--no-proxy`」。
`--dry-run` 不联网，所以不检查。

> **SSH 注意**：`http.proxy` 对 `git@github.com:` 完全无效。加 `--ssh` 时脚本会额外注入
> `core.sshCommand=ssh -o ProxyCommand=connect -H 127.0.0.1:10808 %h %p`，
> 用的是 Git for Windows 自带的 `connect.exe` 做 HTTP CONNECT。如果你的 Git 没有这个程序，
> **最省事是去掉 `--ssh` 用 HTTPS**；或在 `~/.ssh/config` 里自己写 ProxyCommand。

## 怎么用

| 命令 | 效果 |
|---|---|
| 双击 `push_to_github.bat` | 走完准备步骤，最后要你输入 `FORCE` 才真推 |
| `push_to_github.bat --yes` | **真·一键**，跳过确认 |
| `push_to_github.bat --dry-run` | 只在本机 init / 提交，**不联网写入**，先看会推什么 |
| `push_to_github.bat --purge-tags` | 额外删掉远端 3 个旧 tag（默认保留） |
| `push_to_github.bat --include-archive` | 把 `archive/` 历史修复脚本也推上去（默认排除） |
| `push_to_github.bat --ssh` | 走 SSH 而不是 HTTPS |
| `push_to_github.bat --proxy 10809` | 换代理端口 / 地址（默认 10808） |
| `push_to_github.bat --no-proxy` | 完全直连，不挂代理 |

参数可叠加，例如 `push_to_github.bat --yes --purge-tags --proxy 10809`。

## 脚本做了什么

1. 幂等写入 README 作者块 + `NOTICE.md`
2. 修好 `.gitignore`：运行时 `state.json` / `我的信息.txt` / `*.db` / `*.lock`、
   沙盒测试残留的伪盘符目录、`archive/` 留档；**并删掉旧版那行
   `!downloads/napcat-node.zip` 反忽略**。`downloads/` 下三个真实资源包
   （其中 NapCat 约 124MB）一律不进仓库，只保留 `.gitkeep` / `*.txt` / `*.md` 说明，
   构建脚本会自己下载并校验
   —— 随后用 `git ls-files -ci --exclude-standard` 把「已跟踪但现已被忽略」的文件
   从 index 移除（`git rm --cached`，**不删磁盘上的文件**），否则老 commit 里的大包
   会一直卡着 `.gitignore` 不生效
3. 没有 `.git` 就 `git init`；若 `origin` 残留了上游或其它地址，会**自动改回**
   `radix-angelicae/DSQQ-AnyAI`，改完再校验一次，不合格才中止。
   绝不会拿上游 `Jack-Cherish/DSQQ` 的地址去 push
4. 联网操作（`fetch` / `ls-remote` / `push`）注入 `git -c http.proxy=http://127.0.0.1:10808`；
   push 前先 TCP 探活，代理没开就明确中止
5. `git fetch` 记下远端当前 `main` 的旧 commit SHA，写到
   `.git/DSQQ_FORCE_PUSH_BACKUP.txt`（在 `.git` 内，不会被提交），用于回滚
6. `git add -A` 后做安全预检：**拒绝**任何疑似本地密钥的路径、拒绝 >50MB 的大文件
7. 提交（无改动则跳过），commit message 带原作者与链接
8. `git -c http.proxy=... push --force origin HEAD:refs/heads/main`

## 回滚

打开 `.git/DSQQ_FORCE_PUSH_BACKUP.txt`，里面有旧 SHA 和现成命令：

```cmd
git -c http.proxy=http://127.0.0.1:10808 push --force origin <旧SHA>:refs/heads/main
```

回滚也是联网操作，同样要挂代理（或把 `-c http.proxy=...` 换成 `--no-proxy` 的直连）。
也可以去 GitHub 仓库 → Insights → Network / 分支活动记录找回旧提交。

## 几个边界

- **`downloads/napcat-node.zip` 约 124MB，不进仓库**。如果你之前见过
  `[ABORT] staged file is >50MB: downloads/napcat-node.zip`，直接**用新脚本重跑一次就好**：
  它会自动删掉 `.gitignore` 里的反忽略行、把大包从 index 移出，本地那份下载原样保留。
  不用手动删文件、不用 `git rm`、不用重建仓库。GitHub 单文件硬限 100MB，
  50MB 只是脚本提前拦下的软线。
- **10808 必须先开着**。脚本会先探活再 push；端口没监听会直接中止，不会留下一堆
  `Connection refused` 让你猜。换端口用 `--proxy`，直连用 `--no-proxy`。

- **远端的 3 个 tag 默认保留**。force push 只换 `main`，tag 仍指向旧 commit；
  想彻底干净就加 `--purge-tags`。
- **远端独有的文件会被删掉**（因为这是覆盖，不是合并）。旧内容都在旧 commit 里可找回。
- **分支保护 / 权限**：个人 fork 默认无分支保护；若开了保护，force push 会被拒，
  先去 Settings → Branches 关掉，或用有豁免权的 token。
- **Token 权限**：Fine-grained PAT 必须选对仓库并给 `Contents: Read and write`；
  classic PAT 需要 `repo` scope。
- 脚本输出全英文，避免中文 Windows 控制台编码问题；中文说明都在本文档。

> 本说明随包交付。脚本只写**你自己的 fork**，不会也不会去修改上游
> [Jack-Cherish/DSQQ](https://github.com/Jack-Cherish/DSQQ)。
