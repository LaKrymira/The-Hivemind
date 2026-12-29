# The Hivemind 1.6.2 · Windows x64 预览版

目标环境为 Windows 10/11 x64。两个版本都内含嵌入式 Python，按需下载其中一个即可。

| 安装条件 | 推荐下载 |
| --- | --- |
| 不确定是否装过 .NET，或希望自带运行库 | `The-Hivemind-1.6.2-win-x64.zip`（默认独立包） |
| 已安装 [.NET 10 桌面运行时（Windows x64）](https://dotnet.microsoft.com/download/dotnet/10.0) | `The-Hivemind-1.6.2-win-x64-framework-dependent.zip`（轻量包，使用系统运行库） |

两个版本都需要系统已安装 [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)。包内没有模型、账号、密钥、Node.js 或 Agent 客户端。此预览版未进行 Authenticode 签名，请从可信来源下载并核对校验值。

## 从压缩包开始

1. 从 [GitHub 发布页](https://github.com/LaKrymira/The-Hivemind/releases/latest) 下载 Windows zip 和校验文件 `SHA256SUMS.txt`，放在同一目录中，运行下方 PowerShell 命令。若使用 GitHub Actions 产物，先解压外层文件，在包含内层 zip 和 `.sha256` 的目录中执行。
2. 完整解压到当前用户可写的本机目录。打开 `The Hivemind\The Hivemind.exe`。不要只复制 exe 或直接在压缩包内运行。
3. 首次启动先选择需要的 Agent 和新工作间的 Supervisor。选择页仅根据本机文件信息提供安装提示，保存前不启动客户端、不验证账号、不请求模型。选本地模型时进入个性化设置，选服务地址，点 **测试连接** 获取模型列表，再确认 ID 并保存。
4. 选 **新建工作间** 后用系统选择器创建空目录，或选 **打开已有文件夹**。**沿用当前蜂群** 只向新目录复制团队配置，默认只读。**规划新项目** 只填入草稿。按 **Ctrl+O** 选择本机项目文件夹，也可把文件夹拖到 exe 上，或在启动时指定 `--workspace "D:\Work\示例项目"`。请选择具体的普通文件夹，避免网络共享、链接、联接、整块磁盘、用户主目录和应用数据目录。
5. 双击画布空白处或按 **Ctrl+N** 添加成员。用 **Ctrl+,** 打开偏好设置，**Ctrl+Shift+U** 切换项目悬浮窗，**Ctrl+Enter** 确认或提交。画布支持 Ctrl 加滚轮缩放和中键平移。

```powershell
# 使用轻量包时，把下一行改为上表中的轻量包文件名。
$zip = 'The-Hivemind-1.6.2-win-x64.zip'
$checksums = if (Test-Path -LiteralPath "$zip.sha256") { "$zip.sha256" } else { 'SHA256SUMS.txt' }
$hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
if ((Get-Content -LiteralPath $checksums) -contains "$hash  $zip") {
    Expand-Archive -LiteralPath $zip -DestinationPath .\Hivemind-preview
} else {
    throw 'SHA-256 mismatch'
}
```

## 软件更新

按 **Ctrl+,** 打开 **个性化设置 → 软件更新**，可查看当前版本、最新稳定版和上次成功检查的时间。默认开启自动检查。首次选择 Agent 前不会自动联网检查版本。选好后，应用在启动、回到前台或从睡眠唤醒时按需查询 GitHub，无需打开工作间。检查成功后 24 小时内不会再次自动查询，一直留在前台时到期检查一次。转入后台或休眠时取消计时，失败后延迟重试。关闭开关即保存，仍可点击 **检查更新**。

发现新版后，打开顶栏提示，可选 **下载更新** 或 **查看发布页**。如果希望自动取包，另行开启 **自动下载更新**，默认关闭，依赖自动检查。程序匹配当前独立包或轻量包，只取对应 ZIP。它会核对 GitHub 的文件大小和 SHA-256。校验成功后点 **显示文件** 打开 `%LOCALAPPDATA%\The Hivemind\downloads` 中的下载结果。若缺少对应文件或校验信息，可从发布页手动下载并核对。安装由你决定。退出旧版后将新版完整解压到新目录。账户设置和工作间数据保存在原来的本机数据目录中。

## 跟踪项目和用量

- 选择 **项目悬浮窗** 或按 **Ctrl+Shift+U**。窗口置顶，显示当前项目、阶段、已结束回合、执行中的成员和助手，以及需要处理的事项。点项目回到主对话。回合全部结束不一定代表审批通过，文件交付以写入结果为准。
- 下方列出来源提供的剩余额度、余额与成员上下文。用 **刷新** 主动查询，**用量详情** 返回主界面。开关窗口只复用现有状态。读数到期后会标注或隐藏，未上报不算零。
- 动态按回合展示 Token 与费用，优先使用可信的已报金额，按单价计算的数字标为估算。可在 **个性化设置 → Token 单价** 填写每百万 Token 的费率。同一轮的文件和状态事件不重复计费。

## 支持范围

| 来源 | Windows 连接方式与限制 |
| --- | --- |
| Codex | 先安装并登录官方 CLI。支持 `%USERPROFILE%\.local\bin\codex.exe`、npm 全局的 `@openai/codex` 和位于绝对 PATH 目录的 `codex.exe`。通过独立 app-server 管理工作台创建的专属或临时会话。不会绑定桌面已有对话。 |
| Antigravity | 先安装并登录 [官方命令行客户端](https://antigravity.google/docs/cli/headless/)，需要 `%LOCALAPPDATA%\agy\bin\agy.exe` 1.6.0 以上，且通过 Google LLC 数字签名检查。每轮使用独立 CLI。读取客户端提供的模型与额度。未支持桌面绑定。开启临时协作后排除此来源。 |
| DeepSeek Harness | 需先安装官方 Node.js 和 `@deepseek-ai/dsh`，默认查找固定版本目录或 `%APPDATA%\npm\node_modules\@deepseek-ai\dsh\lib\bin.js`，也可指定可信的官方包入口。保存后通过原生输入框录入本次密钥。连接测试只检查安装，实际任务由服务商计费。 |
| 本地模型 | 先运行兼容 OpenAI Chat Completions 的本机服务。填写回环地址及模型 ID，可通过模型列表测试连接。模型和服务由用户管理。 |
| Claude Cage | 当前版本依赖 macOS 的 Cage，Windows 上禁用。不会查找或启用本机 Claude。 |

### dsh 账户余额

在 **Ctrl+, → DeepSeek Harness** 启用来源、保存官方程序路径，并在原生输入框中录入自己的 DeepSeek 密钥。顶部额度条显示币种和可用余额。点击金额或进入右侧 **额度** 查看充值余额、赠金和更新时间。在额度浮窗中将鼠标移到金额上也能查看明细。**刷新余额** 无需打开工作间，只查这个账户。

工作台向 [DeepSeek 官方余额接口](https://api-docs.deepseek.com/zh-cn/api/get-user-balance/) 发送只读查询，不调用对话模型。金额按 CNY 和 USD 分开显示。录入密钥时查询一次，dsh 执行后合并刷新。打开工作间或回到前台会按需重查。空闲时不定时联网。查询失败或样本超过 15 分钟后，保留的金额标为上次读数。密钥和余额均不写入项目历史，切换或移除密钥会清除上个账户的读数。

### 客户端与工作间

npm 启动器只通过官方安装目录中的 `node.exe` 启动，不能选择 `.cmd` 或 `.ps1`。不支持 macOS 的 Unix Socket、外部配对、已打开对话的双向转发或桌面观察。模型的登录、权限、支持的命令和版本由本机客户端决定。界面区分上次上报与当前上下文。未上报的额度保持未知。

默认仅 Supervisor 向用户回复。主管从首轮使用内置分工技能，**多人协作** 要求至少两名 Worker 或 Reviewer 承担实际工作。展开主任务可查看分工和回执。默认精简新任务成功交付后的内部对话正文，失败、待回传与待核实记录保留。旧记录须在 **蜂群设置 → 精简内部记录** 中先预览再确认。新项目默认只读。需要改文件时仅给可信的 Codex 或 Antigravity Worker 授权。受控派工由成员只读准备文本改动，沿审批树逐级复核，Supervisor 通过后由工作台核对原件再写入。待审时可从详情 **退回本批**。本地模型和 dsh 仅接收必要的文本。专属会话和独立 CLI 的服务端记录遵循各客户端策略。

在成员编辑器可设置一名只读 **Router**，由它在自动派工时选择人员和临时助手，Supervisor 仍负责终审与交付。确认页最多允许 16 个临时子智能体，0 表示关闭。工作台调用上限设 0 时使用默认 128 回合。预算不足时只做一次规划。客户端底层调用次数和实际账单可能不同。

工作间配置、会话记录、岗位 Markdown、界面偏好及 WebView2 缓存在 `%LOCALAPPDATA%\The Hivemind`，与便携目录分开。它们不应随压缩包传播。退出后替换程序目录可以保留数据。升级前可关闭程序后自行备份数据目录。文件更新由 `FileSystemWatcher` 推送，事件合并后按需刷新 Git 和已知路径。可选的 Git for Windows 提供版本状态与差异。未安装 Git 仍可接收文件事件和预览普通文件。目录事件中断时可在界面重新连接。

## 从源码构建和复测

在 Windows x64 上安装 .NET 10 SDK、PowerShell 7.2 以上、Python 3.11 以上并确保 `python` 可用。安装上述 WebView2 运行时。在仓库根目录运行下列命令。

```powershell
./Windows/build.ps1 -WithTests
./Tests/Windows/verify.ps1
```

单独运行 `./Windows/build.ps1` 只构建默认独立包。要改为轻量包，在构建和复测命令后都加上 `-FrameworkDependent`。复测轻量包前可运行 `dotnet --list-runtimes`，确认有 `Microsoft.WindowsDesktop.App 10.0.x`。每次只生成所选版本的 ZIP 和同名 `.sha256`，位于 `build/windows/`。

构建需要 NuGet 包和 [Python 3.14.11 x64 官方嵌入式包](https://www.python.org/downloads/release/python-31411/)。脚本先核对固定的 SHA-256，再解压一次 Python。已在 `build/windows/` 放置的同名官方 ZIP 通过校验后可直接复用，否则本次单独下载并在结束时清理。脚本在临时目录中完成打包和校验，成功后再替换同版本的成对输出，保留其他版本和旧目录。若同名文件缺失校验或校验不符，请先自行核对并移走冲突文件。

`-WithTests` 还会生成一个小型 `.NativeCheck.zip`，只含测试宿主和对应发行包的校验文件。紧接着运行复测命令，脚本会解压一次发行包，复用其中的引擎、界面和运行库。复测结束后清理测试宿主、日志、合成项目和临时解压目录。如需再次复测，重新运行这两条命令。

测试使用临时数据目录、固定回复的回环服务、模拟客户端和独立的 WinForms 测试程序，不调用付费模型。测试宿主禁用更新联网，核对程序集版本、开关持久化和离线检查提示。`-TestFreshRunner` 仅适用于新建的 GitHub 托管运行器，会多启动一次实际解压的用户版，停留在初次选择 Agent 的界面后退出。测试程序、测试数据和截图均未装入便携包。

## 更新记录

### 2026-12-24 · 1.5.2

新增软件更新设置和稳定版提示。WinForms 从程序集读取版本，Python 引擎管理检查时间和本机开关，WebView2 校验用户操作后才允许打开固定的发布页。PowerShell 构建和复测统一使用单个 LF 结尾的 SHA-256 校验文件。

### 2026-12-27 · 1.6.0

- Windows 包加入主控说明 `Engine/Handbook/hivemind-supervisor/SKILL.md`，由 MSBuild 单独复制。其他工具配置不随包分发。
- PowerShell 为每次构建和验证创建独立临时目录，重用解压后的运行文件，结束后清理本次中间产物。替换正式文件时检查旧校验值，写入失败时尝试恢复原件。
- Python `zipfile` 采用 9 级 DEFLATE 压缩。默认包保留 .NET 和 Python，可用 `-FrameworkDependent` 改为依赖系统 .NET 10 桌面运行时的轻量包。
- WinForms 通过既有进程消息更新置顶项目窗口。WebView2 增加审批树、Router、费用及单价设置。Python 引擎负责核对版本和分工、计量，以及按当前运行时选择更新包并校验。

### 2026-12-29 · 源码版的图片和默认分配

- 主对话支持选图、粘贴、拖入、放大预览与删除。按 `Ctrl+Shift+A` 可选择 PNG、JPEG、WebP。每条最多 4 张，单张原图最多 16 MiB。Windows 端的收图人须为工作台管理、支持图片的 Codex。自动派工只给本轮规划者发图，独立 Router 启用时请核对其接入方式。Cage 仍仅在 Mac 上接入。
- 构建 15 加入本机默认分配。构建 16 可在确认框点 **记为项目默认**，在当前工作间保留负责人、成员和选项。普通任务直接派工，分配菜单可单次调整或恢复每次确认。**个性化设置 → 协作与外观** 保留本机通用偏好。保存设置不会发送草稿、授权文件修改或分享前文。
- 构建 16 可点 **测试连接** 查看所选来源和逐项接入步骤。使用 WinForms 消息白名单和 `Engine/connection.py` 汇总。Codex 核对账号和模型，不枚举其他窗口。Antigravity 通过 Google 签名的 CLI 检查 `agy login --status` 和模型列表，登录输出直接丢弃。需要登录时在 PowerShell 运行 `agy login`，完成后点 **重新测试**。本地服务检查模型列表，dsh 在已配置密钥时查询官方余额。无模型请求。
- WebView2 在本地重编码图片。WinForms 将有限长度的 JSON 传给 Python 引擎，避免重复编码放大带图请求。构建清单加入 `Engine/attachments.py`。动态和流转记录按变化更新。
- 用 .NET 10 SDK 在 Apple Silicon 上交叉编译 Release 和带原生测试的构建，核对界面资源及 42 个 Python 文件。此轮未在 Windows 启动应用或生成发行包，原 v1.6.0 下载不含以上改动。实机检查沿用上方两条 PowerShell 命令。
- 同日构建 16 使用 .NET SDK 10.0.405 重新交叉编译以上两种配置，均为零警告、零错误。分别核对编译后的消息白名单、界面资源和 43 个 Python 文件。使用隔离的进程模拟 Windows 登录与模型列表，没有进行真实登录或 Windows 实机测试。

- 构建 19 的共享界面在首次接入时显示岗位与客户端的对应关系，可从 **连接 Agent** 或 **测试连接** 进入 **一键检查并修复**。恢复沿用已选来源，不代为登录或提交任务。Windows 仍使用独立命令行，不提供 Claude Cage 或 Mac 的 Antigravity 桌面对话切换。
- Reviewer 岗位说明可选用[新手体验评审](../Engine/Handbook/novice.md)。构建脚本将模板列入包内容检查。用 Python 生成 Windows 静态资源，并在离线 WebKit 模拟 Windows 界面。本轮没有在 Windows 启动应用或更新发行包。
- 同日构建 21 在顶栏就绪数量旁提供 **一键检查并修复**。点数量旁的箭头查看连接详情，可展开说明与成员信息。沿用 WinForms 的原有消息接口，Windows 上的 Antigravity 仍走 CLI。使用 `Tools/windows_assets.py` 生成离线资源，在 WebKit 模拟 Windows 操作，未发布 Windows 安装包。

### 2026-12-29 · 1.6.2

- Windows x64 独立包和轻量包同步更新至 1.6.2。WinForms 从程序集读取版本号，PowerShell 构建脚本与 WebView2 测试分别核对包名和更新提示，确保两种安装方式各自匹配对应的 ZIP。
- 本次 Antigravity 热修复仅调整 macOS 的桌面连接状态提示。Windows 仍通过独立的 `agy.exe` 执行任务，不支持绑定或切换到桌面对话。
