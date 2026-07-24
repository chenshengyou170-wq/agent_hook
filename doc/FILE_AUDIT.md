# Linux 文件观察初版

CodexScope 0.4 的 `file-audit` 是交互 monitor 的可选旁路观察层。它用
Linux inotify 记录工作区路径通知，重点补充工具尚未结束、多个工具重叠，
以及后台进程修改文件时仅靠 `item/completed` 快照容易漏掉的信息。

它不采集隐藏思维链，也不是 PID/系统调用级文件审计。事件只能证明
“这个路径收到过这类通知”，不能单独证明是哪个进程、哪条命令或哪个
Codex 工具造成的。

## 两个终端怎么用

终端 1：

```bash
cd /path/to/workspace
codexscope monitor --file-audit auto
```

终端 2：

```bash
codexscope attach
```

之后照常使用 Codex TUI。结束时先退出终端 2 的 TUI，再在终端 1 按
Ctrl-C。CodexScope 会排空待处理事件、停止观察器，并生成
`timeline.html`。

如需指定目录和输出位置：

```bash
codexscope monitor \
  -C /path/to/workspace \
  --out /private/path/outside/workspace/run-a \
  --file-audit auto \
  --file-audit-max-events 100000
```

输出目录必须在被观察工作区之外。

## 三种模式

- `off`：默认值，不启动路径观察器，行为与 0.3 相同。
- `auto`：Linux 上尝试启动 inotify。启动或运行中失败时保留 Codex
  会话，把文件观察标为 `unavailable` 或 `degraded`。
- `inotify`：严格模式。观察器不可用或发现已知丢失时，整次 monitor
  以失败结束，避免把不完整数据误当成完整审计。

日常研究建议先用 `auto`；只有下游流程明确要求“发现观察缺口就失败”时
再使用 `inotify`。

## 会记录什么

观察器递归覆盖启动时存在的目录，并为新创建的目录动态增加 watch。
主要事件包括：

- `create`、`modify`、`close_write`、`attrib`
- `delete`、`move_from`、`move_to`
- 观察缺口诊断，例如 queue overflow、watch limit、unmount 或根目录失效

`.git`、依赖、缓存和常见构建目录默认排除；符号链接目录不跟随。原始
路径通知有数量和字节上限，避免事件风暴无限占用内存或磁盘。

每组相邻通知还会触发一次合并后的工作区扫描。扫描发生在事件窗口之后，
所以报告使用“随后观察到变化”的表述。创建后马上删除的临时文件可能只在
原始事件中出现，没有可保存的最终内容；这是正常现象。

## 并发和归属规则

CodexScope 区分“观察”与“归因”：

1. 唯一工具时间窗口内的内核事件可建立低置信度、非因果的
   `CORRELATES_WITH`，但不会因此变成 `WRITES`。
2. 可写工具仍在运行时，文件观察扫描等待工具完成边界，避免抢先消费本应
   归给该工具的快照差异。
3. 多个可写工具重叠时，未声明的扫描变化标为并发歧义，不任选一个工具。
4. 工具窗口之外的后台变化保留为 observer/reconciliation 事件。

因此，报告能更完整地显示“发生过什么”，但不会声称已经知道“是谁造成的”。

## 结果在哪里

一次启用观察的 run 主要增加：

```text
raw/filesystem.jsonl       有界的原始路径事件
file_audit_summary.json    collector、丢失和扫描窗口统计
manifest.json              请求模式、后端、状态和已知缺口
events.jsonl               归一化 filesystem_event
enriched.json              观察到的工作区变化及歧义信息
provenance_graph.json       OBSERVES_* / CORRELATES_WITH 关系
timeline.html               文件观察数量、未归属变化和 degraded 告警
```

`raw/filesystem.jsonl` 可能暴露项目路径，快照可能包含源码内容。整个 run
目录都应按私有数据保存。

## 怎么判断结果是否完整

优先检查 `manifest.json` 和页面中的 file-audit 状态：

- `completed`：本次未检测到已知采集缺口；这仍不是“绝对无遗漏”证明。
- `unavailable`：`auto` 未能启动观察器。
- `degraded`：检测到 queue overflow、watch/record 上限、JSONL 丢弃、
  观察器异常或扫描窗口丢失。
- monitor 顶层 `failed`：严格 `inotify` 模式发现上述问题。

inotify 不提供打开但未修改、只读访问、负责进程、网络行为或绕过工作区的
文件活动。需要这些信息时，后续应增加带权限边界的 fanotify、eBPF 或
strace 后端，而不是把当前结果解释成完整系统审计。
