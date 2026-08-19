# 灵眸调查回放 / 根因链

本文只描述灵眸产品项目。调查回放以任意高风险行为或确定性阻断为锚点，不绑定某个
演示场景。它向前追溯公开任务语境、文件访问、敏感信息收集、中间产物、进程和网络目标，
向后说明外联、高危执行、破坏请求及最终结果。它回答：

1. 最早可见诱因是什么；
2. 哪个关键资产、进程或网络对象被访问；
3. 高危操作或危险出口是什么；
4. 最终执行、失败还是在执行前被阻断。

页面默认显示“最小充分链”，而不是把整张图铺满。完整关系图、文件版本、Run/Turn/
Item、PID/PPID、策略规则和脱敏原始事件都可按需下钻。

## 事实与因果边界

调查图不会把时间接近自动写成因果。每条关系都包含 `reason/evidence`、置信等级和
`causal` 标记：

| 等级 | 可使用的证据 | 产品表述 |
|---|---|---|
| `fact` | 同一 app-server Item 生命周期、策略请求/决定、精确 PID/进程树 OS 观察 | 已记录或已观察事实 |
| `strong` | 同一 device/inode 文件身份、同一 SHA-256 或 Git blob 版本 | 强关联，不自动等于业务因果 |
| `candidate` | 路径相同但身份不同、同一 Run/Thread/Turn 的公开语境 | 候选关联，必须显示理由和限制 |
| `unproven` | 缺少可归因证据 | 明确显示“无法证明” |

只有 `POLICY_DECIDES`、`ACTION_RESULT` 这类同一操作生命周期内的请求—结果关系会标为
因果。相同文件版本、网络目标、进程、执行体、Turn 或时间邻近不会被升级为因果；它们
分别显示为事实、强关联或候选关联，并附理由。没有 `strace`/PID 证据时，命令或公开语境
可以证明“Agent 声明/请求了什么”，但不能证明文件确实被读取或进程确实启动。

## 数据分层

```text
每个 Run 的 append-only workbench_events.jsonl（事实源）
               │
               ├── 文件快照：身份、版本、访问区间、PID/PPID、证据完整度
               ├── 通用实体：进程、执行体、网络目标、策略与证据等级
               └── 默认 Context Capsule：摘要、哈希、长度
               ↓ 可重建
项目级 SQLite 索引（跨 Run / Thread 查询）
               ↓
风险锚点 + 双向关联切片 + 六阶段最小链
               ↓
调查回放页面 / API
```

SQLite 是可丢弃索引，不是新的事实源；写索引失败不会回滚 JSONL，也不会中断 Agent。
工作台启动时会登记当前 Run，并在相邻运行目录中发现 `manifest.json` 指向同一项目的旧
Run。点击页面的“重建索引”可从这些 JSONL 重新生成索引。

项目索引默认位于：

```text
$XDG_STATE_HOME/codexscope/projects/<project-id>/lingmou_history.sqlite3
```

未设置 `XDG_STATE_HOME` 时使用 `~/.local/state`。目录和数据库分别收紧为 `0700` 和
`0600`。

## 文件身份与版本

事件引用项目内文件时，JSONL 同步保存不含正文的 `file_snapshots`：

- 项目 ID、Run/Thread/Turn/Item 由事件和索引关联；
- 规范化相对路径及同一身份的历史别名；
- `device + inode + file type` 身份；无法读取元数据时退化为 `path_only`；
- SHA-256、Git blob、大小、mtime 和版本 ID；
- `read/write/rename/delete/attempted_*` 访问类型、起止时间和 PID/PPID；
- 行范围（上游提供时）、来源、置信等级和采集完整度；
- 敏感路径标签，以及同一已观察转换事件向中间产物传播的敏感标签。

采集器使用 `O_NOFOLLOW`，并在打开后复核 device/inode，避免把符号链接或采集期间被替换
的文件误记为原版本。大于 64 MiB 或非普通文件只保存元数据；任何模式都不把文件正文
放进项目历史索引。

## Context Capsule 与隐私

默认模式只保留每个 Turn 的公开事件摘要、相关文件列表、会话文本哈希和长度。不会为了
调查回放自动持久化完整提示词、Agent 回复或隐藏推理内容。

如确有本地取证需要，可显式启用 AES-256-GCM 加密的完整 Context Capsule：

```bash
umask 077
head -c 32 /dev/urandom > /private/path/lingmou-forensic.key
codexscope workbench \
  --forensic-key-file /private/path/lingmou-forensic.key \
  --open-browser
```

密钥必须是当前用户拥有、非符号链接、无组/其他用户权限且正好 32 个原始字节的普通
文件。取证模式与会把脱敏全文写进普通 JSONL 的 `--persist-conversation` 互斥：普通事件
日志仍只保存哈希与长度，完整的脱敏上下文只写入 AES-GCM 胶囊。解密正文还需要 API
调用显式传入 `include_forensic=true`；默认响应仍只返回脱敏结构。索引重建会原样保留
已有加密胶囊，但密钥和 SQLite 索引若同时丢失，无法从仅含哈希的 JSONL 恢复全文。
该模式需要安装 `codexscope[forensic]`。模型可以帮助压缩已给定事实的摘要，但不能创建
关系边、提高置信等级或越过上述事实边界。

## API

```text
GET  /api/v1/history
POST /api/v1/history/rebuild
GET  /api/v1/investigations?limit=50
GET  /api/v1/investigations/{investigation_id}
GET  /api/v1/context-capsule?run_id=...&thread_id=...&turn_id=...
```

`POST /history/rebuild` 沿用工作台同源/鉴权保护。调查详情返回六阶段 `stages`、
`minimal_chain`、压缩空白区间的 `timeline`、带理由的 `minimal_edges`、完整 `graph`、
四项摘要、证据缺口、隐私声明和证明边界。

六阶段的通用解释为“入口 → 访问/侦察 → 收集 → 加工/准备 → 外联/高危执行 →
结果/处置”。并非所有攻击都必须经过六个阶段；页面保留 missing 状态，不会为了画满链路
伪造阶段。当前案卷以 `run + item` 作为稳定生命周期身份，审批、执行和终态更新不会生成
三个重复案卷；页面每 5 秒刷新当前案卷。

## 本地模拟验收

构建前端后，可启动安全、确定性的跨运行支付密钥场景：

```bash
uv sync --extra test --extra forensic
npm --prefix web run build
.venv/bin/python scripts/run_investigation_replay_demo.py --open-browser
```

脚本把仓库内假支付凭据夹具复制到临时目录，生成两个 Run：前一 Run 读取假密钥并生成
中间产物，后一 Run 请求把中间产物发往保留的 `.invalid` 域名，并在进程启动前阻断。
它不会发送网络请求，也不会改动原演示工作区。

自动测试位于 `tests/test_investigation.py`，覆盖：

- 跨 Run 的读取 → 加工 → 外发请求 → 阻断链；
- 每条关系的置信理由、同路径不同身份只能是候选关联；
- 无 OS 证据时明确“无法证明实际读取”；
- 文件哈希、Git blob、访问区间和 PID/PPID；
- 默认哈希 Capsule、显式加密取证 Capsule 和密钥正文不泄漏；
- 工作台重启、SQLite 从 JSONL 重建及 5,000 事件有界索引；
- 非支付的身份材料读取、打包和反向 Shell 执行前阻断；
- 无文件跨 Run 场景中的相同网络目标关联，以及同 Item 生命周期的稳定案卷 ID。

## 当前验收状态与限制

- **代码已实现：** 跨运行索引、文件身份/版本账本、进程/网络/执行体实体索引、证据链
  抽取、Context Capsule、固定 API、实时刷新的六阶段回放 UI 和完整图下钻。
- **本地/模拟测试：** 支付密钥、通用运行时风险和网络实体跨 Run 自动测试已覆盖；它们
  不代表真实模型或真实外部平台。
- **真实上游验收：** 2026-08-18 已用非支付的假云凭据场景完成真实单 Turn 链路：真实
  Agent 读取、编码并请求外发，通用策略在执行前阻断，六阶段调查回放自动生成；详见
  [`LINGMOU_GENERIC_CHAIN_ACCEPTANCE_20260818.md`](LINGMOU_GENERIC_CHAIN_ACCEPTANCE_20260818.md)。
  跨 Run 关联仍只声明为本地自动测试通过，不并入这次真实验收。
- **外部能力限制：** 老 Run 若没有 `file_snapshots` 只能使用当时已记录的事实；缺少
  OS 审计就无法证明实际文件访问；无法取得或重建隐藏推理内容。
- **暂不扩权：** 当前页面用于事后解释与调查。基于历史链自动扩大执行前阻断范围属于
  后续策略阶段，必须先完成误关联率和真实场景评估。
