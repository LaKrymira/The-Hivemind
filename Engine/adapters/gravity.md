# Antigravity 接入

## 2026-12-23 · 本机会话、子代理与用量

### 连接和发消息

1. 打开 Mac 上的 Antigravity，用 The Hivemind 选定项目文件夹。选择“绑定 Antigravity”，核对目录并确认。这个操作只为所选目录配置一个 The Hivemind 侧车，必要时建立单目录项目。
2. 重新检查连接。Antigravity 启动侧车后，添加一只 Antigravity 蜜蜂。选择新会话，或选择带“双向”标记的已有会话。若已有 Antigravity Monitor 正常运行，使用默认模型时可直接复用原侧车。
3. 新侧车可指定 Flash Lite、Flash、Pro 或本机 agentapi 支持的模型 ID。Antigravity 可能在所选模型不可用时改用 Flash。面板按会话实际报告的模型显示。旧 Monitor 侧车使用默认模型。
4. 同一项目中的追加消息作为该会话的新一轮用户输入送达。忙碌时追加不会撤销已经执行的操作。Antigravity 的 agentapi 没有中断命令。若需要中止实际任务，请在 Antigravity 内停止，本机取消只会结束 The Hivemind 对这一轮的等待。
5. 在连接设置中选择“解除 The Hivemind 绑定”，可以移除本工具配置的侧车。原有 Monitor 侧车、Antigravity 项目和历史会话均保留。

目录相同但项目 ID 不同的会话标记为“仅观察”。Antigravity 有时会为侧车创建单独的项目副本。只能向侧车所属的准确项目派单，不能把同名目录当成授权。观察时显示接入后的公开答复、工具活动、子代理及可用的用量数据。独立的 Antigravity 窗口仍遵循 Antigravity 的权限设置。只读角色通过指令约束，The Hivemind 无法替它强制执行只读沙箱。

### 实现方法与工具

- `gravity_binding.py` 在确认后将 `gravity_sidecar.py` 和启动配置安装到 `~/.gemini/config/sidecars/swarm-gravity-<目录摘要>/`，保留其他侧车，不预授命令、文件或网络权限。
- `gravity.py` 通过当前用户独享的 Unix 套接字发送请求。侧车调用桌面端的 `agentapi new-conversation` 和 `agentapi send-message --as-user`。回执只表示收到请求。当前轮要出现新的用户输入、已完成的公开答复和已空闲的会话，才返回成功。投递状态不明时不重发。每轮最长等待一小时。
- `gravity_events.py` 用 macOS kqueue 接收所选会话的索引、WAL 和日志变化。一次事件触发 45 毫秒的合并窗口，空闲时不查目录或文件。只增量解析目标日志，跳过推理字段及工具参数正文。子代理树来自索引中的实际父子会话关系。只汇报项目内的相对文件路径，编辑请求不等于改动已经落盘。
- `gravity_usage.py` 参考本机 AntigravityContextMeter 的计数口径。输入含缓存读写，输出已含模型报告的思考用量。总量为输入加输出，当前上下文采用最新单次调用的输入加输出。会话累计与当前上下文分开显示。首次接入若日志超过 2 MiB，仅统计可核对的完整轮次，不把截断数据当作全部历史。
- 上下文上限来自会话显式字段，或与当前步骤匹配的 `gen_metadata` 记录。SQLite 只读 BLOB 定位只解析所需的数字，跳过消息、工具定义和请求头。若模型先回复、元数据稍后才写入，应用会立即交付答复，再订阅该会话最多 45 秒的元数据变化。没有真实上限时留空。会话若单独报告了明确的剩余比例和重置时间，`gravity_usage.py` 也会转发。
- 同一步的多个文件工具调用按调用编号和阶段分别去重。文件事件标为“请求”，不推断读写结果。原有写入提示保留。

### 账户额度

可打开 Antigravity → Settings → Models & Usage 核对。额度按当前 CLI 登录账号和模型组共享。Gemini 有每周和 5 小时两个窗口。Claude 与 GPT 共用另一组窗口。不同账号或方案提供的数据可能不同。The Hivemind 单独显示会话的 token 用量，不能用它推算剩余额度。

- 旧版只检查会话里的 `quotaInfo`。本机真实会话返回了 token 数，缺少账户额度。现在 `gravity.refresh_usage()` 通过 [Google 官方的命令行额度查询](https://antigravity.google/docs/cli/commands/usage/#checking-usage-from-your-shell) 单独读取两个模型组。
- `gravity_quota.py` 在固定路径查找 Google 应用内置的 `agy` 或已安装的命令行程序，使用 macOS `codesign` 验证 Google 签名并核对版本至少为 1.5.22。在用户主目录运行 `agy usage --json`，只传入主目录、语言和系统命令搜索路径。查询由官方 CLI 使用当前登录状态完成，可能访问 Google 服务。The Hivemind 不读取凭证、不安装软件、不触发模型推理。
- 查询独立于项目连接，按事件触发。重叠请求复用一次查询，无定时刷新或自动重试。30 秒超时或最后一个请求取消时清理子进程。查询故障不改变侧车在线状态，返回原因和原生查看路径。
- 返回 `quotaSource`、`quotaDetail`、成功采样时的 `quotaAt`（Unix 毫秒）和 `limits`。每项 `percent` 为已用百分比，取 `(1 - remaining_fraction) × 100`。`reset` 取官方明确提供的带时区时间，换算为 Unix 秒。缺少重置时间时省略该字段。已过期、格式无效或只有次数的窗口不填百分比。查询失败不生成采样时间和额度。

### 验证

在 `Swarm/` 目录运行 `PYTHONPATH=Engine python3 -B -W error -m unittest discover -s Tests -p 'test_gravity*.py' -v`。测试使用独立临时项目、模拟 agentapi 和额度响应、真实本机套接字与 kqueue，覆盖新旧侧车、子代理、目录边界、错误回执、取消、日志替换、计数、空闲期间无回查、签名和版本检查、并发合并与超时清理。

已在本机 Antigravity 2.42.0 的“蜂群工作间”验证已安装侧车与源码逐字节相同，实际通道报告在线、支持用户追加和模型选择。指定短句握手的已绑定会话报告模型 `gemini-4-hydrogen-tiered-high`、输入 31,310、缓存读取 0、输出 66、上下文 31,376、窗口 512,000，约占 6.13%。该会话没有账户配额字段。

2026-12-23 在本机分别用 Google 签名的 `agy` 1.5.31 和 1.6.0 只读查询，与原生页面核对。两组每周和 5 小时剩余百分比四舍五入后均匹配。前三个窗口返回重置时间，Claude / GPT 的 5 小时窗口当时满额且未提供重置时间。另用独立接口实测并发请求合并和返回结构。以上仅记录当时的验证结果，显示数值取最新一次有效采样。

## 2026-12-23 · 项目连接状态

- 工作间有有效的 The Hivemind 或旧 Monitor 绑定时，`gravity_ready.Connection` 在 macOS 上复用 `kqueue` 目录事件订阅。只比对目标套接字的设备、文件编号和状态变更时间。目录尚未创建时从已有父目录接收事件，不按时扫描文件夹。
- 向正确目录的本地服务发送一次 `ping`，匹配项目后才显示在线。通过 `LOCAL_PEERPID` 与 `NOTE_EXIT` 监听原进程退出。即使遗留同名套接字，离线状态也会更新。重新创建或替换套接字会触发本项目重查。切换项目、移除绑定和退出都会关闭订阅。
- 账号额度由独立入口获取。项目未连接仍可能看到未过期的账号余量，详情会分开说明。连接变化只重查本项目状态，不会调用模型、重复绑定或自动发起账号查询。
- `Tests/test_gravity_ready.py` 使用临时 Unix 套接字和本机模拟进程测试启动、退出、替换、缺失目录、发现期间切换、解绑、资源回收和无关事件。


### 1.4.0 的被动用量更新

`watch_metrics` 在确认项目与会话归属后，对已绑定会话接收状态、日志和元数据事件。`counter_samples.py` 只解析最近 512 KiB 范围内完整回复记录的计数头，向工作台发送数字与时间。截断的会话不会用局部和覆盖历史总量。只有上限能与当前调用对应时才显示占用百分比。状态同步与接收答复分开，完成一轮时可触发额度查询，未订阅正文也能更新忙闲状态。
