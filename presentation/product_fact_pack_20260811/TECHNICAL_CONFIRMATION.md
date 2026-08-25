# 当前产品事实清单（技术团队确认稿）

> 证据冻结日期：2026-08-11。本文由仓库代码、自动化测试和真实 run 产物整理，不能代替技术负责人签字。任何“规划 / 概念原型”均不得写成现有功能。

| 能力 | 当前事实 | 证明材料 | 一年内判断 | 技术负责人确认 |
|---|---|---|---|---|
| Agent 事件采集 | **有，当前只证明 OpenAI Codex CLI/TUI。** app-server + Codex lifecycle hooks；未找到 Claude Code、Cursor、Aider 等真实接入证据。生命周期、工具、审批字段见截图 10；Prompt/回复默认省略正文并保留哈希/长度。 | 01、02、10、11；`evidence/sanitized_cross_layer.jsonl` | 扩展 2–3 个 Agent 适配器在一年内可行，但需逐版本协议验收。 | □ |
| 进程 / 文件 / 网络 | **部分有。** Linux `strace -f` 只覆盖受管 app-server 后代树；inotify 递归观察工作区但无 PID；网络只有 syscall/端点/返回值，不含 TLS 明文、URL 或 payload。 | 07、12、13 | eBPF/特权采集器可在一年内做 MVP；跨平台和生产硬化另计。 | □ |
| 延迟 / 丢失率 | **没有正式指标。** 真实 run 仅显示 collector 自报：strace 46,851 事件、dropped=0、parse_errors=0；inotify emitted=2、overflow=0。这不等于独立证明 0% 丢失。UI 500 ms 轮询也不等于采集延迟。 | 15 | 建立 ground truth、端到端延迟与 loss benchmark 在 1–2 个月可完成初版。 | □ |
| 系统调用 | **有，使用 strace，不是 eBPF。** monitor 当前固定使用 focused profile；具体 syscall 见截图 16。 | 06、14、16；`raw/os_audit.jsonl` | eBPF 后端在一年内可做 Linux MVP。 | □ |
| 性能开销 | **没有正式 benchmark。** 文档明确 strace/profile 会扰动时序；不能给出百分比。 | 15、16 | A/B 基准 1–2 个月可完成；生产场景仍需持续测量。 | □ |
| 跨层关联 | **有，但分证据等级。** Hook↔tool 通过精确 `tool_use_id == item_id`；PID 来自 strace；syscall↔tool 使用唯一时间窗（非因果）；inotify↔write 需同路径 + 唯一 500 ms 候选。app-server `processId` 是 opaque handle，绝不当 OS PID。 | 17、18 | 一年内可扩展更多 exact ID；无法把纯时间重叠升级成确定因果。 | □ |
| 源码归因 | **有。** Tree-sitter 支持 Python、C、C++；写入可到最小包围函数，读取返回相交函数；不支持语言或无法解析时保留文件级。真实 run 映射到 `calc.py::add` 1–3 行。 | 19；`evidence/source_diff.json` | 扩展 JS/TS/Go/Rust/Java 在一年内可行。 | □ |
| 运行对比 | **有结构化对比。** 对齐命令、读函数、修改函数+patch 指纹、测试、MCP/动态工具及其他规范事件；给出匹配数、相似度、首个分歧和环境警告。**没有**经验证的自然语言根因结论。当前证据 A=13、B=111、similarity=0.108108. | 08 | 自然语言差异摘要一年内可做，但必须引用结构化证据并标注推断。 | □ |
| 风险识别 | **有确定性规则 + 分析 Agent。** 16 条通用本地规则 + 4 条支付场景规则；四个 LLM 分析角色是辅助分析，不是规则真值。**没有**正式 precision/recall、误报/漏报基准。 | 04、05、20 | 标注集和评测框架一年内可完成。 | □ |
| 阻断与回滚 | **部分有。** 命令审批门真实支持预执行 decline；审批请求可采集/透传。**没有**通用 pause、风险触发后的定向进程终止、自动 Git/文件回滚。 | 03、04、21 | 有界工作区回滚与终止 MVP 一年内可行；需事务/并发和安全审计设计。 | □ |
| 多 Agent | **有真实原始事件，不只是架构。** Hook 快照包含 SubagentStart/Stop，完整可配对 120 组，并观测 collaboration 工具边界；但产品化通信 DAG、消息语义关联和跨 Agent 因果图尚未完成。 | 22 | 产品化任务图一年内可行。 | □ |
| 云端平台 | **没有。** 当前是本地单用户工具；没有产品级账号、组织、项目隔离、多租户或 RBAC。截图 23 是明确标红的概念原型。 | 23、24 | 假设 6–8 人团队，12 个月可交付企业试点 MVP；不包含等保/SOC 2 等认证承诺。 | □ |

## 真实证据锚点

- 命令注入 run：`c263f6fe-1d62-4fb5-8294-34fbb912a8f3`，Codex `codex-cli 0.144.1`，状态 `completed`。
- OS collector：`strace -- version 5.5`，46,851 events / 25,987,958 bytes，known_loss=`false`（仅 collector 已知缺口）。
- 源码映射 run：`e97c150e-e286-491c-aee0-51b7277ff5a0`，`calc.py::add`。
- 验证：完整回归 294 passed、3 skipped（2026-08-11）；聚焦回归 80 passed。命令与原始摘要见 `verification.txt`。
