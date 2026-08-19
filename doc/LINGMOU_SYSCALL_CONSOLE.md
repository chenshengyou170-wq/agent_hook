# 灵眸系统调用证据台

本页只描述灵眸产品项目中的系统调用能力，不包含多模态或隐藏 Token 调研。

## 产品边界

“系统调用”是工作台中的独立页面，默认展示**当前 Run 的行为相关 syscall 轨迹**。采集范围固定为
Codex app-server 及其在采集开始后创建的后代进程；它不是整机审计，也不会观察预先存在的 shell、
daemon 或无关进程。页面始终显示这个范围、采集档位、采集缺口和索引滞后。

采集档位由 monitor 启动参数决定：

- `--os-audit-profile behavior` 是默认档，只持久化进程生命周期、工作区/敏感读取、文件修改、权限变化和网络端点行为，并过滤常规运行时噪声；
- `--os-audit-profile focused` 保留更宽的重点调用流，适合核对过滤规则；
- `--os-audit-profile full` 使用采集器支持的更宽 syscall 集合，证据更完整，但事件量和 ptrace 开销更高。

页面默认“行为轨迹”还会对旧 Run 的索引执行同一语义筛选，并把相同 PID、端点和结果在 60 秒窗口内的
网络重复归并。切换“全部原始”仍可查看当前档位实际持久化的全部记录。过滤/归并数与采集缺口分开显示；
它们都不表示整台机器或 Linux 的全部 syscall。

## 数据路径

```text
strace -f（app-server 进程树）
  → <run-dir>/raw/os_audit.jsonl       追加式、脱敏的事实源
  → <run-dir>/syscall_index.sqlite3    可删除、可重建的当前 Run 查询索引
  → REST 分页/聚合 + 独立批量 WebSocket
  → 密度图 / 进程树 / 虚拟列表 / 调用详情
```

索引按原始文件的设备号、inode 和字节偏移增量更新，忽略尚未写完的半行；原始文件截断或替换后会
自动清空派生行并重建。数据库及 WAL/SHM 文件强制使用 `0600`。`POST /rebuild` 只重建派生索引，
不会修改原始审计日志。

## 查询与实时协议

固定接口如下：

```text
GET  /api/v1/syscalls/status
GET  /api/v1/syscalls?before_seq=&after_seq=&pid=&tid=&syscall=&category=&access=
                      &path=&endpoint=&success=&q=&from_ns=&to_ns=&key_only=&behavior_only=&item_id=
GET  /api/v1/syscalls/processes
GET  /api/v1/syscalls/density
GET  /api/v1/syscalls/{seq}
POST /api/v1/syscalls/rebuild
WS   /api/v1/syscalls/ws?after_seq=N&behavior_only=true
```

`behavior_only=true` 返回行为节点，并在 `view` 中给出匹配原始数、展示数、过滤/归并数和归并窗口。
REST 单页最多 500 条。WebSocket 使用最多 500 条的 `batch` 消息，带递增 `seq`、断线续传、心跳和
索引重置通知；它与 Agent 活动流分离，避免高频 syscall 挤压任务事件。浏览器只保留最近 2,000 条
匹配记录，并用固定行高虚拟化渲染；完整历史继续留在服务端索引中分页查询。

## Agent 证据关联

关联只在同一 Run 内进行：

- syscall PID 与 Agent Item 的真实 PID 相同，并落在 Item 生命周期内：`fact`；
- PID 属于该 Item 根进程的后代进程树，并落在生命周期内：`strong`；
- Item 没有 PID：返回 `available_unassociated`，页面明确显示“未关联”；
- Item 带 PID，但该 PID 未在当前 Run 的 OS 审计范围与生命周期内出现：同样返回
  `available_unassociated`，不会把 app-server 句柄或未验证 ID 当成 OS 事实；
- 仅时间接近：不建立关联，也不声称因果。

Agent 证据详情可跳转到按 `item_id` 筛选的系统调用页面；已可靠关联的调用可以反向回到 Agent 活动。

## 隐私与安全

- read/write/send/receive 缓冲区正文和网络 payload 不采集；
- `execve`/`execveat` 只保留脱敏后的可执行文件路径，并标记 `argv_omitted=true`；
- 路径、endpoint 和安全参数继续经过凭据脱敏与长度限制；
- API 不提供原始文件读取、任意 SQL、命令执行或通用 JSON-RPC 代理；
- loopback 模式沿用 Host/Origin 校验；LAN 模式沿用 HTTPS 能力令牌和同源保护。

“隐藏 token 数量”和“隐藏推理内容”都不属于该页面能力。

## 验收口径

- **代码已实现**：采集档位契约、运行中健康心跳、增量/重建索引、查询与聚合 API、独立实时流、
  PID/进程树关联、双向跳转和响应式证据台均已接入工作台与桌面壳。
- **本地/模拟测试通过**：覆盖半行追加、截断重建、隐私、筛选、无 PID 不归因、鉴权、WebSocket
  批量续传、行为过滤、重复网络归并，以及 200,000 条实际索引与分页；前端覆盖筛选契约并通过构建和移动端无横向溢出检查。
- **真实本地 Run 验收通过**：已在运行中的 monitor 原始日志上完成索引、REST、独立 WebSocket、
  桌面和移动端页面验收；这证明真实本机采集链路，不额外声称新的模型上游任务验收。
- **仍受外部能力限制**：普通用户态 `strace -f` 不能提供整机覆盖或抗篡改保证；达到事件/字节上限、
  reader 错误或丢失都会显式降级，不能把部分数据写成完整证据。

## 为什么当前不切 eBPF

eBPF 可以降低逐调用 ptrace 的切换开销，但不会自动知道哪些调用能解释 Agent 行为；路径、后代进程和
端点关联仍需同样的语义层。当前产品保持无需 root 的 `strace` 后端。只有在具备受控的特权加载器、
`CAP_BPF/CAP_PERFMON`、内核 BTF 与明确部署边界后，才适合增加可选 eBPF 后端；不能因机器上存在
`bpftool` 就宣称 eBPF 已可用。
