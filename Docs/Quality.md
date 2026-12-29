# The Hivemind 交付检查

2026-12-27 制定。参考 [ISO/IEC 25010 产品质量模型](https://www.iso.org/standard/25010)、[WCAG 2.2](https://www.w3.org/TR/WCAG22/) 和 [Apple 的节能建议](https://developer.apple.com/library/archive/documentation/Performance/Conceptual/power_efficiency_guidelines_osx/BestPractices.html)。以下是本应用的工程验收范围，没有申请产品认证。

| 维度 | 交付时如何核对 |
|---|---|
| 功能正确性 | 新工作间、交接主控和追问的第一轮都识别职责。组员完成实施与核验，只有受权对接者交付。大任务允许 16 步，超限或循环计划在执行前拒绝。 |
| 性能效率 | 测量长对话重绘、状态发送量、大文件预览临时分配、空闲唤醒与包体。单列测试环境和口径，区别内存、磁盘和电池消耗。 |
| 兼容性 | 复用旧任务记录、文档和配置。检查 Apple Silicon、Windows x64、已选模型和只读模式。缺失依赖时给出处理入口。 |
| 交互能力 | 核对窄窗、明暗主题、键盘焦点、减少动效、长文本、草稿、错误提示、暂停和停止。状态显示有依据，操作不重复提交。 |
| 可靠性 | 覆盖断网、服务端限流、休眠唤醒、取消、工作间切换与回执迟到。保留已完成的交付，不能未确认即重试。 |
| 安全与隐私 | 按可见范围与授权派工。外部资料不扩大权限。版本查询不带账号或项目数据。公开前核对发布清单、凭据痕迹与校验和。 |
| 可维护性 | 可重放的离线行为用例，运行后清理临时产物。记录构建命令、界面与数据变化、验证证据和限制。 |
| 灵活性 | 同一套派工规则适配不同主控、规模、读写能力与操作系统。按需使用系统运行时或自包含包。 |
| 操作安全性 | 对误删文件、重复投递、意外写入、失去草稿和错报交付设置保护。升级先确认空闲、保留必要回退路径。 |

## 验收方法

在临时工作间用模拟服务验证派工、事件、资料隔离与错误恢复。测试不能替用户连接真实模型、设置权限或提交项目。Mac 执行 `./verify.sh`，Windows 分别构建并验证两种运行时。与发行相关的签名状态、运行器类型、未覆盖的平台和可复核的实测结果记录在 README 及对应版本的发布说明。

## 1.6.2 热修复验收记录 · 2026-12-29

| 检查 | 结果和复验入口 |
| --- | --- |
| Mac · Apple Silicon | 构建 24 通过 `./verify.sh`。937 项 Python 测试通过，6 项按平台跳过。131 组 WebKit 场景和 32 项原生检查通过。对照源码核实 72 个包文件，解压后再次验证签名并逐文件比较。 |
| 桌面分工与隔离 | [真实引擎输出和 WebKit 回放](../Tests/Render/desktop_routes.js)覆盖 780、1100、1360 三种宽度。模拟客户端分别返回桌面可用和隔离环境未识别登录，确认普通分工、文件提案与助手任务使用各自的检查结果。测试拦截派工请求。 |
| Windows · x64 | [Windows 2025 两款构建](https://github.com/LaKrymira/The-Hivemind/actions/runs/52502348077)分别通过 302 项 Python 测试，10 项按环境跳过。解压后的两种发行程序均通过 WebView2、内嵌 Python、启动和正常退出检查。独立包 321 个文件，轻量包 101 个文件。分别核对 GitHub Actions 产物及内部 ZIP 的 SHA-256。 |
| 升级兼容 | [升级回放](../Tests/check_upgrade_path.py)将模拟的 GitHub 正式版元数据与 1.6.2 真实安装包配合使用。Mac 和 Windows 的 1.5.2 均提示更新，1.6.0 与 1.6.1 各三个版型均选中并校验了对应的 ZIP。[Mac 整包复测](../Tests/check_release.py)另核对重启缓存和关闭自动检查。 |

本次热修复不扩展登录权限。桌面分工与隔离登录的区分适用于 macOS。Windows 继续使用命令行客户端。Mac 采用本地签名，未公证。Windows 预览包未做 Authenticode 签名。

## 1.6.1 验收记录 · 2026-12-29

| 检查 | 结果和复验入口 |
| --- | --- |
| Mac · Apple Silicon | 构建 22 执行 `./verify.sh`。936 项 Python 测试通过，6 项按平台跳过。128 组 WebKit 场景、32 项原生检查通过。[打包工具](../Tools/package_mac.py)核对 72 个文件、arm64 架构、签名和本机路径。解压后再次验证签名。 |
| Windows · x64 | [GitHub 托管的 Windows 2025 运行器](https://github.com/LaKrymira/The-Hivemind/actions/runs/52468776590)分别构建独立包和轻量包。每版 302 项 Python 测试通过，10 项按环境跳过。[原生验证](../Tests/Windows/verify.ps1)覆盖 WebView2 顶栏修复入口、说明展开、保留草稿、更新设置和安装包类型。两款正式程序解压后均启动了 WebView2 和 Python，并正常退出。 |
| 旧版自动检查 | [升级回放](../Tests/check_upgrade_path.py)从已发布的 1.5.2 和 1.6.0 包导入原更新器，模拟 GitHub 最新正式版响应。两端的 1.5.2 都能提示可用更新，1.6.0 能选中并校验各自的新版 ZIP，Windows 两种包没有串版。 |
| 本地偏好和缓存 | [Mac 版本检查](../Tests/check_release.py)使用临时配置分别验证旧版本、新版本、重启缓存和关闭自动检查。加 `--offline` 可离线回放，省略时访问公开的 GitHub 最新正式版接口。 |

测试使用独立目录和模拟模型，不会发出付费推理请求。Windows 结果来自托管运行器，个人电脑的系统策略和第三方账号状态仍会影响实际接入。Mac 采用本地签名，未公证。Windows 预览包未做 Authenticode 签名。

## 1.6.0 验收记录 · 2026-12-27

| 检查 | 结果和复验入口 |
| --- | --- |
| macOS | 在 Apple Silicon 上执行 `./verify.sh`，767 项 Python 断言用例通过，6 项按平台跳过。89 次 WebKit 渲染和行为场景、29 项原生检查通过。正式 Mac 包解压后与构建目录逐项比较，使用 `codesign --verify --strict --deep` 检查临时签名。 |
| Windows | [独立运行库和系统运行库两组任务](https://github.com/LaKrymira/The-Hivemind/actions/runs/52128735472) 同一提交，各通过 301 项 Python 测试，10 项跳过，25 项原生或生命周期检查通过。两种真实发行程序均启动内嵌 Python 和 WebView2，进入首次接入页后正常退出。运行器为 Windows Server 2025 x64。 |
| 额度和进度 | 离线服务覆盖余额精度、缓存过期、窗口隐藏与重开、手动刷新和点击项目返回主对话。完整回合、审批批准、读回文件三种状态分开核对。 |
| 工作量与审批 | 自动派工的预算边界、临时助手核验、父成员间轮转、暂停、撤回、失效的批准、文件冲突与失败回退均在隔离工作间验证。实测 16 人各交付 1,500 字，状态精简后从 189,899 字节降至 28,150 字节。 |
| 增量刷新 | `Tests/Render/efficiency.js` 用 150 条历史消息模拟状态推送、流式进度和 9 条新消息。三阶段分别移除 0、12、0 个被观察节点。`motion.js` 核对有限的休眠动效、后台暂停和“减少动态效果”。没有据此推算整机功耗。 |
| 更新包 | 1.5.2 和 1.6.0 的解压引擎分别走升级提示和当前版本路径，重启检查 24 小时缓存及关闭开关。合成响应覆盖限流、取消、换版、断流、长度、SHA-256、ZIP 完整性和异常路径。Windows 生成 ZIP 时可能规范化目录分隔符，测试在写入后核对两个原始文件名字段，保证两端使用同一异常样本。 |

本次回归采用模拟模型、独立临时文件夹和合成账户样本。未用付费推理测试所有客户端组合。第三方登录、模型授权、能否获得完整用量取决于本机环境。Windows 10/11 用户电脑、高 DPI 多屏、不同网络和实际续航仍需在目标设备验证。使用本机安装的 DeepSeek Harness 0.3.0-rc.4 和一次性回环服务器实测了单次请求与三阶段派工，返回了预期的 Token 分项，未提供真实密钥或开放工具。Mac 版本未经公证，Windows 版本未做 Authenticode 签名。

### 复核和维护工具

上游项目只用作设计和验证参考。[自动比较与人工复核入口](SelfGovernance.md) 和 [计量说明](Metering.md) 保留了原始依据和局限。可选开发技能包括 [OpenAI 的 GitHub 评审与 CI 工具](https://github.com/openai/skills/tree/main/skills/.curated)、[Superpowers 的故障定位和完成前验证](https://github.com/obra/superpowers/tree/main/skills) 以及 [TDD](https://github.com/mattpocock/skills/tree/main/skills/engineering/tdd)。桌面运行不依赖这些外部技能。分工指导随应用一起交付。

## 新手体验评审 · 2026-12-29

每次改动接入、授权、分工、连接恢复或结果呈现后，请 [novice_reviewer](../.codex/agents/novice_reviewer.toml) 独立走一遍首单。向评审提供目标、测试环境和限制，不提前告诉它按钮在哪里。先记录它根据界面走的路径，再看实现。演示仅用合成数据和模拟回执。

### 给评审的任务

第一次打开 The Hivemind。选一个空文件夹，让 Codex 当主管，安排 Claude Cage 和 Antigravity 一起核对一份清单，最后只由主管答复。确认每个人能看到什么，遇到问题时不要重复发送。再试一次需要逐级审批的改动。说明哪些步骤需要自己决定，哪些步骤可以自行恢复，如何判断工作已经完成。

### 给复验人的对照

| 场景 | 可观察的通过条件 | 离线复验入口 |
|---|---|---|
| 首次接入 | 选项初始为空。换主管后预览同步。能指出起草人和最终答复人。预览与实际组队一致。 | [来源选择](../Tests/Render/sources.js)、[80 种组合](../Tests/test_packed_web.py) |
| 状态与恢复 | Code 已登录、Desktop 未唤醒可同时成立。能区分账号冲突、目录待确认、桌面可用但隔离受限。检查后不会扩大既有授权。 | [登录检查](../Tests/test_cage_connectivity.py)、[恢复边界](../Tests/test_connection_repair.py) |
| 桌面默认分工 | 四人默认、无写入、无独立 Router、临时助手为 0 时，本机登录已确认、隔离登录不可用的项目显示「桌面已就绪」。可展开核对隔离诊断。修改成员、权限、项目修订或断开桌面后，旧回执失效。本次任务若另需隔离，复测不能用普通桌面结果解除。 | [合成画面](Antigravity-Desktop.png)、[连接页](../Tests/Render/desktop_setup.js)、[受阻复测](../Tests/Render/connection_repair.js) |
| 本次保留隔离 | 在临时助手、文件提案、Router 和多级审批场景检查受阻原因。只允许在最新隔离登录失败且团队仍能完成任务时临时跳过无依赖的只读执行者或联络员。确认前能撤销，助手、预算、审批、图片、草稿和项目默认受保护。 | [预览与撤销](../Tests/Render/first_dispatch.js)、[派工前检查](../Tests/test_connections.py) |
| 引擎与界面联调 | 用模拟客户端执行真实的连接命令，将状态和检查结果交给 WebKit。三种窗口宽度分别回放普通桌面、文件提案和临时助手分工。检查折叠项、受阻原因、草稿与最终派工名单。发送请求由模拟环境拦截，不会到达模型。 | [生成检查结果](../Tests/Render/desktop_routes.py)、[回放与断言](../Tests/Render/desktop_routes.js) |
| 顶栏入口 | 就绪数量旁可直接修复。箭头只打开详情。展开后仍能看到主要操作，后台刷新保留阅读位置和焦点。只发一条检查请求，不附带草稿、图片或权限变更。 | [顶栏与说明](../Tests/Render/connection_entry.js) |
| 项目设置 | 四人默认分工遇到助手隔离登录失败。明确选择后保留四人，助手上限从 8 调到 0。撤销恢复原值并复测。其他项目、成员、模型、草稿和历史不变。拒绝过期回执和覆盖后续修改。文件提案、多级审批和独立 Router 仍按引擎判断隔离要求。 | [界面与撤销](../Tests/Render/desktop_setup.js)、[引擎与并发](../Tests/test_desktop_setup.py)、[示例](Project-Setup.png) |
| 首单分工 | 无项目默认、临时助手上限 8。各走一次先检查和直接派工。受阻后先修复再复测，仍可回到原分工，文字与图片保留。 | [首次派工](../Tests/Render/first_dispatch.js)、[受阻复测](../Tests/Render/connection_repair.js) |
| 权限与撤销 | 桌面端的权限与记录保留在确认前可见。一次性调整可撤销，全局设置不变。写入、独立路由与多级审批不能用普通桌面对话绕过。 | [派工前检查](../Tests/test_connections.py)、[审批](../Tests/Render/approval.js) |
| 进度与结果 | 能找到工作中的成员和受阻原因，区分已完成与部分完成，找到主管交付和追问入口。 | [动态状态](../Tests/Render/live.js)、[主对话](../Tests/Render/conversation.js)、[局部失败](../Tests/Render/cage_ready.js) |

按 [五项量表](../Engine/Handbook/novice.md) 逐点记录证据、分数和最小改法。关键步骤阻断、无明确同意的权限扩大或证据不足都不能放行。复测使用相同任务和标准，注明复用了哪些证据。不得把模拟评审写成真人盲测、模型联调或实际任务交付。
