# The Hivemind 1.5.2 · Windows x64 预览版

目标环境为 Windows 10/11 x64。便携包内含 .NET 桌面运行库和嵌入式 Python。首次使用需要系统已安装 [Microsoft Edge WebView2 Evergreen Runtime](https://developer.microsoft.com/microsoft-edge/webview2/#download-section)。包内没有模型、账号、密钥、Node.js 或 Agent 客户端。此预览版未进行 Authenticode 签名，请从可信来源下载并核对校验值。

## 从压缩包开始

1. 从 [GitHub 发布页](https://github.com/LaKrymira/The-Hivemind/releases/latest) 下载 Windows zip 和校验文件 `SHA256SUMS.txt`，放在同一目录中，运行下方 PowerShell 命令。若使用 GitHub Actions 产物，先解压外层文件，在包含内层 zip 和 `.sha256` 的目录中执行。
2. 完整解压到当前用户可写的本机目录。打开 `The Hivemind\The Hivemind.exe`。不要只复制 exe 或直接在压缩包内运行。
3. 首次启动先选择需要的 Agent 和新工作间的 Supervisor。未选择的来源不会探测、发消息或计费。建议先用空目录熟悉工作流。
4. 按 **Ctrl+O** 选择本机项目文件夹，也可把文件夹拖到 exe 上，或在启动时指定 `--workspace "D:\Work\示例项目"`。请选择具体的普通文件夹，避免网络共享、链接、联接、整块磁盘、用户主目录和应用数据目录。
5. 双击画布空白处或按 **Ctrl+N** 添加成员。用 **Ctrl+,** 打开偏好设置，**Ctrl+Shift+U** 切换额度悬浮窗，**Ctrl+Enter** 确认或提交。画布支持 Ctrl 加滚轮缩放和中键平移。

```powershell
$zip = 'The-Hivemind-1.5.2-win-x64.zip'
$checksums = if (Test-Path -LiteralPath "$zip.sha256") { "$zip.sha256" } else { 'SHA256SUMS.txt' }
$hash = (Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash
if ((Get-Content -LiteralPath $checksums) -contains "$hash  $zip") {
    Expand-Archive -LiteralPath $zip -DestinationPath .\Hivemind-preview
} else {
    throw 'SHA-256 mismatch'
}
```

## 软件更新

按 **Ctrl+,** 打开 **个性化设置 → 软件更新**，可查看当前版本、最新稳定版和上次成功检查的时间。默认开启自动检查。首次选择 Agent 前不会自动联网检查版本。选好后，应用在启动、回到前台或从睡眠唤醒时按需查询 GitHub，无需打开工作间。检查成功后 24 小时内不会再次自动查询，失败后会延迟重试。关闭开关即保存，仍可点击 **检查更新**。

发现新版后，点击顶栏的新版提示，再点 **查看发布页**，才会用系统浏览器打开发行页。应用不会自动下载或安装。请手动下载并核对新版包，退出旧版后将新版完整解压到新目录。账户设置和工作间数据保存在原来的本机数据目录中。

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

默认仅 Supervisor 向用户回复，组员仍可在主任务中展开查看。新项目默认只读。需要改文件时仅给可信的 Codex 或 Antigravity Worker 勾选写入权限，并检查客户端自身的权限策略。本地模型和 dsh 仅接收必要的文本。专属会话和独立 CLI 的服务端记录遵循各客户端策略。

工作间配置、会话记录、岗位 Markdown、界面偏好及 WebView2 缓存在 `%LOCALAPPDATA%\The Hivemind`，与便携目录分开。它们不应随压缩包传播。退出后替换程序目录可以保留数据。升级前可关闭程序后自行备份数据目录。文件更新由 `FileSystemWatcher` 推送，事件合并后按需刷新 Git 和已知路径。可选的 Git for Windows 提供版本状态与差异。未安装 Git 仍可接收文件事件和预览普通文件。目录事件中断时可在界面重新连接。

## 从源码构建和复测

在 Windows x64 上安装 .NET 10 SDK、PowerShell 7.2 以上、Python 3.11 以上并确保 `python` 可用。安装上述 WebView2 运行时。在仓库根目录运行下列命令。

```powershell
./Windows/build.ps1 -WithTests
./Tests/Windows/verify.ps1
```

单独运行 `./Windows/build.ps1` 即可构建用户版。首次构建需下载 NuGet 包和 [Python 3.14.11 x64 官方嵌入式包](https://www.python.org/downloads/release/python-31411/)，脚本会先核对固定的 SHA-256。输出在 `build/windows/The-Hivemind-1.5.2-win-x64.zip` 及同名 `.sha256`。构建脚本会将之前的构建目录移到 `build/windows/previous-*`，便于手动回退。

测试使用临时数据目录、固定回复的回环服务、模拟客户端和独立的 WinForms 测试程序，不调用付费模型。测试宿主禁用更新联网，核对程序集版本、开关持久化和离线检查提示。`-TestFreshRunner` 仅适用于新建的 GitHub 托管运行器，会多启动一次实际解压的用户版，停留在初次选择 Agent 的界面后退出。测试程序、测试数据和截图均未装入便携包。

## 更新记录

### 2026-12-24 · 1.5.2

新增软件更新设置和稳定版提示。WinForms 从程序集读取版本，Python 引擎管理检查时间和本机开关，WebView2 校验用户操作后才允许打开固定的发布页。PowerShell 构建和复测统一使用单个 LF 结尾的 SHA-256 校验文件。
