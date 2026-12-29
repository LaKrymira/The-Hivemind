# Claude Cage 接入

## 2026-12-29 · 派工前检查

在输入框旁点击 **测试连接 → Claude Cage**。分别查看 Debian 与项目目录、Desktop 登录与唤醒、消息桥和 Claude Code 的状态。Desktop 已登录时可以配对已有对话。Code 已登录且目录就绪时，可独立自动派工，Desktop 可以休眠。工作台不读取账号密钥、不在 Mac 启动 Claude、不发送模型请求。

**构建 19 · 检查和修复**　从测试结果、**连接 Agent** 或 **额度 → Claude Cage** 点 **一键检查并修复**。工作台使用 `cage claude auth status --json` 检查派工入口对应的默认账号。在 Debian 的普通 shell 中直接运行 `claude` 可能使用其他配置。只在内存中比对账号，不把邮箱、账号标识或原始输出写入界面和连接回执。若账号记录不一致，请核对 Cage 选中的默认账号。若确认未登录，打开 **Cage → 账号管理 → 默认账号 → 授权 Code** 后重测。详见 [Cage 账号说明](https://claude-cage.com/docs/accounts/)。

**构建 18 · 一次配置**　在 Mac 版首次设置或 **选择接入的 Agent** 中选 Claude Cage 并开启 **自动接入 Desktop**。打开工作间或开启接入时自动匹配现有共享项目。构建 19 的 **一键检查并修复** 也可在已有许可内重新匹配。活动共享父目录有效时会保留它。工作台不会添加共享或替你同意权限。检查插件时核对本地文件和已加载的五个工具。插件文件不同或缺少权限时，自动配对会暂停。

**第一次使用**　看到 **自动接入已就绪** 后，用 **复制接收指令** 让目标桌面对话主动查看成员或接收消息。由工作台按项目生成本地配对凭据，首次有效请求只加入一个默认不参与派工的外部成员。原有手动配对优先。关闭自动开关会暂停自动成员。休眠时保留配对和未读消息，醒来后重新核对。通过 **撤销配对** 或 `swarm_leave` 退出的项目需要手动确认才能重新加入。改为手动前请先撤销原自动成员，避免重复席位。详见下方的手动流程。

已共享的目录读取超时时，先查看 macOS 是否正在等待你决定文件夹访问权限。权限正常时检查 Cage 内的项目挂载。系统等待期间，工作台继续读取账号和 Desktop 状态，后台刷新跳过目录访问。主动复测时才重新核对，不能确认路径时不派给 Cage。未共享的项目不会发起挂载检查。

## 2026-12-23 · Debian 会话与本机消息桥

### 让 Supervisor 直接派工

1. 在 Mac 上打开 Cage，完成解锁、Claude Code 登录和网络检查。选择 The Hivemind 项目。
2. 在 Claude Cage 的连接设置中检查共享情况。若目录尚未登记，在看清路径后选择“共享给 Cage”。此操作会保留目录共享，Debian 可以访问该目录内的文件。可在 Cage 项目管理中撤销。
3. 添加 Claude Cage 成员，选择角色与模型。可固定具体版本、跟随自动别名、沿用账号默认或输入完整 ID。蜂群会话使用专属 Claude Code，后续发言续接已确认的会话。忙碌时新消息按顺序排队。
4. 默认只读。仅在用户明确允许执行者写入时开放工作区文件编辑工具。专属会话使用受限工具集、无额外 MCP，未开启 Shell、主机命令、自动权限升级。角色授权限定此次调用，不能改变其他 Cage 会话对原有共享目录的权限。

每轮启动前核对 Cage 已登记的目录，再用非交互 `cage run --here /bin/pwd -P` 核对客机实际路径。Mac 和本机的 Debian 共享目录使用同一路径。目录不匹配时停止。Mac 文件事件由原生 FSEvents 合并后触发 `cage agent call project.refresh`。没有定时扫目录。Claude Code 的标准输入输出流传输 JSON，界面展示公开输出、工具活动、子代理及关联的文件变化。只有收到匹配的成功终态且进程正常退出才交付结果。取消只中止本轮启动的命令，不能撤回已经落盘的改动。

### 固定 Claude 版本

选择 **Claude Opus 5.6**、**Claude Opus 5.5** 等版本时，每轮都向 Debian 中的 Claude Code 传入完整的 `--model` 值。续接时同时传 `--resume`。选择 **Claude Opus · 自动** 则传 `opus`，具体版本可随 Cage 更新而变化。选择账号默认时省略 `--model`。其他 Claude 版本可输入 `claude-` 开头的完整 ID。参考 [Claude Code 模型配置](https://code.claude.com/docs/en/model-config)。

| 系列 | 固定版本对应的 ID | 自动别名 |
| --- | --- | --- |
| Opus | `claude-opus-5-6`、`claude-opus-5-5` | `opus` |
| Sonnet | `claude-sonnet-5-6`、`claude-sonnet-5-5` | `sonnet` |
| Haiku | `claude-haiku-5-5` | `haiku` |
| Fable | `claude-fable-5-2` | `fable` |

连接检查只在 Cage 就绪且项目已共享时运行一次 `cage run --workdir /tmp claude`。它在 Debian 临时目录中使用安全模式、受限模式和空工具集，仅通过标准输入发出 [Agent SDK 模型目录](https://code.claude.com/docs/en/agent-sdk/typescript)的初始化控制帧。不会发送用户消息、续接会话、持久化聊天或调用 Mac 上的 Claude。程序只保留通过校验的版本 ID 与别名映射，忽略账号、工具和描述等其他内容。

**Cage** 标识当前客机返回的版本。**官方目录**补充 [Anthropic 模型表](https://platform.claude.com/docs/en/models/overview)和 [5.6 迁移指南](https://platform.claude.com/docs/en/models/opus-5-6/migration-guide)中列出的 ID。读取客机目录失败时仍可手动选择固定版本。实际使用权限由执行时的账号决定。应用不指定备选模型、不在出错时换模型重试。主代理报告的版本若与固定版本不同，应用会停止该轮并提示核对可能已经发生的文件改动。子代理可使用其他版本。

2026-12-23 在 Cage 0.2.8 和 Debian Claude Code 2.1.330 的初始化响应中，默认及 `opus` 指向 Opus 5.5，`sonnet` 指向 Sonnet 5.5。单独传入 Opus 或 Sonnet 5.6 时，初始化响应保留对应完整 ID。另在共享目录下新建独立空目录，关闭工具和会话持久化，向 Opus 5.6 发送一条已授权的固定短句。初始化、实际答复和模型用量均返回 `claude-opus-5-6`，短句匹配。该结果针对测试时使用的账号，其他型号和账号按各自权限执行。

### 手动让已经打开的 Claude Desktop 参与

1. 选择“安装 Claude 消息桥”，确认后将 `Engine/CagePlugin` 中的 `plugin.json` 和 `server.py` 复制到 Cage 主机插件目录的 `swarm-bridge` 子目录。安装不会覆盖原有插件。也可以手动将这两个文件复制到 `~/.claude-cage/plugins/swarm-bridge/`。
2. 在 Cage 的插件页核对代码和权限，启用 The Hivemind 并重新加载。请先结束其他正在执行的插件工作。打开与 The Hivemind 一致的活动项目。若当前对话没有显示新工具，按 Cage 提示重新连接客户端。
3. 在需要接入的 Claude 对话中说“调用 swarm_join，以‘Bee2’加入当前项目”。在 The Hivemind 确认接入。已有配对再次加入会返回成员清单。
4. “调用 swarm_roster，找到 Supervisor ID，用 swarm_send 向 Supervisor 询问当前分工。”若目标需要运行模型，Mac 用户会收到确认请求。发送回执只说明投递状态。
5. “调用 swarm_receive 等一次消息，收到任务后用 swarm_send 回复原发送者，在 replyTo 填原消息的 id。”发给用户时填 `to=user`。退出时调用 `swarm_leave`，也可以从 The Hivemind 移除成员。

若 Cage 活动项目为 `~/Documents/Claude`，The Hivemind 打开的是 `~/Documents/Claude/蜂群工作间`，五个工具每次都应传 `project="蜂群工作间"`。可直接告诉 Claude “请调用 swarm_join，name 填Bee2，project 填蜂群工作间。后续蜂群工具都传同一个 project。”目录相同时省略此参数。只接受共享项目内已存在的相对子目录，拒绝绝对路径、`..` 和符号链接。连接到其他项目不会复用这个目录的配对。

已有窗口通过工具主动接入。Cage 的普通主机 MCP 工具不提供后台唤醒空闲对话的能力。`swarm_receive` 一次阻塞等待一次事件，默认 20 秒，Cage 最长 22 秒，无自动重试。晚到的消息会保留在收件箱，等待下次主动接收。需要 Supervisor 全程自动协调时选择专属 Claude Code 会话。不同 Claude 窗口共用同一项目的默认消息桥身份。

### 配对与验证

插件只访问本机 Unix 套接字，配对令牌单独保存在 Mac 的 `~/.local/share/swarm-studio/relay-keys/`，按项目、客户端和实例隔离，目录权限 0700、文件权限 0600。首次加入需用户在应用内确认。删除旧配对后，调用 `swarm_join` 时可指定 `rePair=true`。未连接的窗口不会自动读取聊天历史。工具不接受模型传入的绝对工作路径或密钥。

同一脚本也支持独立 stdio MCP 客户端。将 `python3 -I /绝对路径/Engine/CagePlugin/server.py --project-dir /所选项目绝对路径 --client codex --instance design` 配置为工具服务器命令。路径含空格时将每个参数独立传入。可选客户端为 `codex`、`gravity`、`cli` 和 `cage`。不同实例使用不同名称。

在 `Swarm/` 目录运行 `PYTHONPATH=Engine python3 -B -m unittest discover -s Tests -p 'test_cage*.py' -v`。测试通过临时目录和独立进程验证模型目录、固定版本、Claude Code 帧、权限、路径、续接、取消、真实 stdio MCP 与 Unix 套接字通信，测试本身不会发起模型推理。已在本机 Cage 0.2.8、Debian Claude Code 2.1.330 核实命令选项和已共享目录映射，并通过 Cage 插件工具的初始化和五个工具发现测试。正式安装、配对和目标模型调用另需用户在应用中确认。

### 上下文、用量与限额

- **上下文**按主代理最近一次完整模型请求的输入统计，包含未缓存输入、缓存写入和命中读取。子代理单独的上下文不会覆盖主代理。窗口大小只取匹配模型报告的 `contextWindow`。该数值随最新请求变化。参考 [Claude Code 上下文字段](https://code.claude.com/docs/en/statusline#context-window-fields)。
- **用量**优先采用 `result.modelUsage` 的会话累计，含续接历史和子代理。缓存命中是总输入的一部分，思考 Token 已包含在输出里。若缺失会话累计，改用 `result.usage` 的本轮主循环统计。重复的 assistant 帧不相加。错误终态也可能带来用量。参考 [Claude Agent SDK 用量统计](https://code.claude.com/docs/en/agent-sdk/cost-tracking)。
- **限额**只展示已用百分比和有效重置时间。运行中使用 Claude Code 的 `rate_limit_event`，支持 5 小时、7 天两个窗口。连接检查读取 Cage 默认账号已经记录的快照。超过 15 分钟、已经重置、未绑定或无法确认的快照不展示。自动分配账号时，实际执行的账号与默认账号可能不同。优先看本次调用的最新报告。参考 [Claude SDK 限额事件的取值](https://github.com/anthropics/claude-agent-sdk-python/blob/main/src/claude_agent_sdk/types.py)。
- 手动点“查询默认账号额度”需确认。1.4 起，当前工作间启用了 Cage 成员且用量已过期时，打开工作间、回到前台等事件也可触发一次查询。只刷新 Cage 当前默认账号的额度，沿用原始采样时间，不选择账号、不改调度、不提交模型任务。正在派工、Cage 忙碌、已有查询或 90 秒内已尝试时跳过自动请求。桌面对话的配对只提供消息通道，不公开私有用量或上下文。

### 桌面与会话状态

`cage_presence.py` 监听 Cage 生命周期事件，用本机 Cage 状态接口和只读的 `GET /api/claude-desktop` 核对虚拟机及所有账号的桌面状态。只有明确停止才显示未唤醒，超时、锁定、响应不完整都显示状态未知。工作台分别展示桌面进程、主机插件、工作间是否接收消息及专属 Claude Code 的状态。常规前台检查保留已知模型清单，不启动桌面或重新执行 Debian 模型探测。若直接终止了没有发出生命周期事件的桌面进程，可在工作台回到前台或手动刷新时重新确认。

## 2026-12-23 · 主对话与临时分工

**更新内容**

临时分工通过 Debian 内的 Claude Code 处理。工作台接收结果、用量和文件活动，无需为每个步骤新建可在之后续接的 Claude 对话。原有成员的绑定和已配对的 Claude Desktop 对话保持独立。

**实现方法与工具**

- `ephemeral=true` 只接受空会话、未附着的参数。命令增加 `--no-session-persistence`，禁止同时传 `--resume`。本轮返回的 UUID 只用于核对流式帧，不写本机续接索引，不绑定到成员。
- 临时调用和 `managed=true` 的专属派工调用在 `--tools` 及 `--allowedTools` 中都不提供 `Agent`。只有已允许写入的 Worker 可使用编辑工具。普通单聊仍有原工具集。非临时调用照常保存本项目的会话编号，续接同一会话。
- `PYTHONPATH=Engine python3 -B -m unittest Tests.test_ephemeral Tests.test_cage Tests.test_cage_models` 用模拟 Cage 命令和真实标准输入输出管道验证参数、绑定范围、工具权限、用量、版本检查与续接。测试不访问生产模型或 Mac 上的 Claude。
