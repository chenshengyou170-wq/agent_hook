# Linux 进程树系统调用审计

`os-audit` 是交互式 `monitor` 的可选 Linux 后端。启用后，CodexScope
通过 `strace -f` 启动私有 Codex app-server，并持续跟踪它后来创建的子进程。
这样可以看到具体 PID/TID 执行了哪些文件、进程和网络系统调用。

这个范围很明确：它审计的是 app-server 后代进程树，不是整台机器。
Codex 启动的 shell、测试进程和后台子进程通常都在树内；监控开始前已经存在
的终端、守护进程、构建服务，以及从别处独立启动的程序不在树内。

## 使用条件

- Linux 主机，并且 `strace` 可执行文件在 `PATH` 中。
- 当前用户可以跟踪自己启动的进程。普通的 `ptrace` 安全策略仍然生效。
- Codex CLI 支持 `codex app-server --listen unix://...` 和
  `codex --remote unix://...`。
- 输出目录必须在工作区之外。

先检查环境：

```bash
codex --version
strace --version
codexscope monitor --help
```

## 两个终端怎么用

终端 1 负责监控：

```bash
cd /path/to/workspace
codexscope monitor --os-audit auto
```

看到 `Attach with:` 后，在终端 2 启动正常的 Codex TUI：

```bash
codexscope attach
```

终端 2 的使用方式没有变化，可以连续提问、批准工具调用或运行测试。结束时先
退出 TUI，再到终端 1 按 Ctrl-C。CodexScope 会停止整个被跟踪进程组、排空
审计管道并生成报告。

指定工作区、输出目录和记录上限的完整命令如下：

```bash
codexscope monitor \
  -C /path/to/workspace \
  --out /private/path/outside/workspace/run-a \
  --os-audit auto \
  --os-audit-profile behavior \
  --os-audit-max-events 200000
```

如需转发 TUI 参数，仍然放在 `attach --` 后面：

```bash
codexscope attach -- --model MODEL
```

## off、auto 和 strace

| 模式 | 启动或采集出错时的行为 | 适合场景 |
|---|---|---|
| `off` | 默认值，不启动 `strace` | 不需要系统调用证据，或需要尽量减小运行扰动 |
| `auto` | Codex 会话继续，审计状态记为 `unavailable` 或 `degraded` | 日常观察、初次试用 |
| `strace` | 启动失败或发现已知采集缺口时，monitor 失败并保留已有数据 | 下游要求“有缺口就失败”的采集任务 |

严格模式的命令是：

```bash
codexscope monitor --os-audit strace
```

这里的 `strace` 表示严格失败策略，不是“绝对完整”的承诺。进程树以外的活动
仍然不在采集范围内；报告显示 `completed` 也只表示没有检测到已知缺口。

## behavior、focused 和 full 采集档位

失败策略（`off/auto/strace`）与采集档位是两个独立维度。`--os-audit-profile`
控制交给 `strace` 的 syscall 集合：

| 档位 | 主要调用 | 适合场景 |
|---|---|---|
| `behavior` | 默认；成功执行、进程派生、工作区/敏感路径访问、文件与权限修改、网络端点活动；过滤例行外部读取、PATH 探测，并对相同 PID/对象的重复行为做时间窗去重 | 长时间运行的实时工作台，直接回答“Agent 做了什么” |
| `focused` | 执行、打开文件、连接/发送、路径与权限修改等重点调用，不做行为语义过滤 | 调试行为过滤或需要逐条重点调用时 |
| `full` | `strace` 的文件、网络、进程集合，以及 read/write、目录读取和 fd 操作 | 需要区分实际读写、接收、fork/clone 等更完整事实的短时取证 |

例如，严格失败策略与 full 档可以组合：

```bash
codexscope monitor --os-audit strace --os-audit-profile full
```

`behavior` 与 `focused` 都不记录实际 `read/write` 或接收调用；`behavior` 会额外
保留 fork/clone 与进程信号等生命周期证据，再在解析后只持久化能解释行为的记录。
`observed_events`、`filtered_events`、`filtered_noise` 和 `filtered_repeats` 分开记录
命中与有意过滤。有意过滤不是采集缺口，不会设置 `known_loss`；真正的 reader 错误、
解析错误和上限丢失仍会降级。任何档位都不能用缺少某一行来证明调用没有发生。

## 记录上限

`--os-audit-max-events` 控制写入 `raw/os_audit.jsonl` 的最大事件数，默认
是 200000，允许值为 1 到 10000000。系统调用密集的构建和测试很容易产生
大量记录，第一次运行可以先保留默认值，再根据
`os_audit_summary.json` 调整。

collector 还设置了 64 MiB 的原始 journal 上限。事件数和字节数任一先到都会
产生缺口标记；summary 中的 `max_bytes` 与 `output_bytes` 可用来判断是哪一项
先触发。当前 CLI 只开放事件数选项，不能靠把事件上限调高绕过字节上限。

达到上限不是静默截断。collector 写入一条合成的缺口记录，继续排空
`strace` 管道，避免被跟踪进程因管道阻塞而挂住。`auto` 将结果标为
`degraded`；严格 `strace` 模式会让本次 monitor 失败，已经写入的部分仍可
检查。

## 实际能看到什么

审计后端只订阅当前档位配置的文件、进程和网络相关系统调用。即使使用 `full`，
它也不是把 `futex`、内存映射、时钟等每一条内核调用全部抄下来。

### PID、TID 和 PPID

- PID/TID 来自 `strace` 的系统调用行。多线程进程中，TID 表示真正发起该
  调用的线程；单线程进程通常 `pid == tid`。
- PPID 和 `comm` 从进程元数据补充。极短命进程可能在读取 `/proc` 前已经
  退出，此时字段可以是 `null`。
- app-server 协议中的 `processId` 仍然是连接范围内的不透明句柄，不会当成
  操作系统 PID。只有 `source: "os"` 的审计事件提供这里所说的 PID 证据。

### 只读和写入访问

三个档位都会根据所捕获 `open`/`openat`（`full` 还包含 `openat2`）的 flags
区分只读、只写和读写打开。`full` 档还记录实际的
`read`、`pread*`、`readv`、`write`、`pwrite*`、`writev` 等调用；记录包含文件
描述符、返回字节数和结果，能够解析描述符时还会带上路径。

只读打开与实际读取是两件事。`openat(..., O_RDONLY)` 说明进程尝试以只读
方式打开文件，成功的 `read` 才说明该描述符返回过数据。路径解析失败时，
事件仍保留 PID、syscall、fd 和结果，不会臆造文件名。

`full` 档还保留 `stat`、`access`、`readlink` 等读取元数据操作；三个档位都覆盖
各自配置中的重命名、创建和删除等重点修改。路径位于工作区时使用相对路径；
外部绝对路径会标出自己的 scope，不会误关联到同名工作区文件。

### exec、fork 和后台子进程

三个档位都用 `execve`/`execveat` 记录被执行程序的路径和执行结果；`behavior` 会过滤
PATH 搜索常见的 `ENOENT/ENOTDIR` 失败。`behavior` 与 `full` 档的 `fork`、`vfork`、
`clone`、`clone3` 成功时，返回值可用于建立父子进程关系。报告中的
`SPAWNS` 和 `EXECUTES_PROCESS` 边来自这些系统调用，不是根据命令文本猜测。

只要后台进程由被跟踪树创建，并且 monitor 仍在运行，`strace -f` 会继续
跟踪它。终端 1 停止监控时，CodexScope 会清理整个 app-server 进程组，避免
只结束 `strace` 却留下无人管理的子进程。

### 网络活动

`behavior` 与 `focused` 档保留 `connect` 与发送重点调用；`behavior` 将同一 PID、
端点、结果在时间窗内的重复活动收敛为一个行为节点。`full` 档进一步覆盖 socket 创建、
`bind`、`listen`、`accept*`、`recv*`、`shutdown` 等网络调用。内核参数可解码时，
事件会保存地址、端口、协议族、返回字节数和 errno。

这可以回答“哪个 PID 连接了哪个 IP/端口”“一次发送或接收返回了多少字节”。
它不会解密 TLS，也不保存发送和接收缓冲区，因此通常无法给出 HTTPS URL、
请求正文、响应正文或 DNS 名称。一次 `connect` 成功也不等于上层协议请求
成功。

## 不保存 buffer 和网络 payload

CodexScope 对 `read`、`write` 和接收类调用使用 `strace` raw 参数输出。发送类调用
需要让 `strace` 解码 sockaddr 才能保留目标端点；解析器在 JSON 编码前立即丢弃
buffer 参数，只写入 fd、返回字节数和 `payload_omitted=true`。因此网络 payload
不会进入 JSONL、SQLite 或 API。

这条规则只针对 `raw/os_audit.jsonl`。同一个 run 中的 app-server 消息、
命令、diff、快照或工具结果可能仍含项目内容，所以不能因为 syscall journal
没有 payload 就公开整个 run 目录。

## 同时使用 inotify

`file-audit` 和 `os-audit` 解决的问题不同：

| 观察层 | 覆盖范围 | PID | 只读访问 | 网络 | 主要用途 |
|---|---|---:|---:|---:|---|
| inotify | 选定工作区中的路径通知，包括无关进程造成的通知 | 否 | 否 | 否 | 发现创建、修改、删除和移动 |
| strace | app-server 及其后代的选定系统调用，路径可在工作区内外 | 是 | 是 | 是 | 确认进程身份、调用结果和端点 |

两者一起开：

```bash
codexscope monitor \
  --file-audit auto \
  --file-audit-max-events 100000 \
  --os-audit auto \
  --os-audit-profile behavior \
  --os-audit-max-events 200000
```

同一路径、相近时间内只有一个写 syscall 候选时，CodexScope 可以把 inotify
事件与该 syscall 建立 `CORRELATES_WITH`。这项关联说明两份证据相符，不把
时间重叠包装成因果结论。

一个常见边界是：独立终端中的旧进程修改了工作区文件。inotify 可能看到
路径变化，但进程不在 app-server 后代树中，所以没有对应 PID。报告会保留
这条路径事件，不会把它错归给某个 Codex 工具。

## 可见 reasoning 和隐藏思维链

如需保留 Codex app-server 明确发出的 reasoning 事件，在终端 1 增加：

```bash
codexscope monitor \
  --os-audit auto \
  --capture-surfaced-reasoning
```

该选项会给 app-server 设置 `show_raw_agent_reasoning=true`，并仅对协议中明确
标为 reasoning 的事件保留正文。保留前仍执行凭据模式脱敏；其他普通对话
文本继续遵循默认隐私策略，除非另加 `--include-sensitive`。

能否收到这些事件取决于 Codex、模型和提供方。这个选项只保留接口已经暴露
的可见 reasoning，不获取私有隐藏思维链，也不能从 syscall、文件变化或
时间线反推出隐藏思维链。报告中没有 reasoning 事件，只能说明接口没有提供，
不能说明模型内部没有进行推理。

可见 reasoning 也可能包含项目细节。启用后应把 run 目录视为更敏感的数据。

## 产物和 schema

启用 OS 审计后，run 目录主要增加这些内容：

```text
raw/os_audit.jsonl          有界、逐条解析后的系统调用 journal
os_audit_summary.json       collector 状态、数量、解析错误和已知丢失
manifest.json               请求模式、采集档位、实际后端、范围、上限和最终状态
events.jsonl                source=os / action_type=os_syscall 的规范事件
normalization_summary.json  syscall、进程、读写、网络和 gap 汇总
enriched.json               工具窗口及 inotify 的非因果关联
provenance_graph.json       process/file/endpoint 节点和审计边
summary.json                报告使用的运行级统计
timeline.html               进程、端点、失败调用和有界 syscall 时间线
```

原始记录的 schema 名是 `codexscope.os_audit.v1`。典型记录如下，具体字段可
因 syscall 和解析结果为 `null`：

```json
{
  "schema_version": "codexscope.os_audit.v1",
  "seq": 217,
  "backend": "linux_strace",
  "wall_time_ns": 1784600000123456789,
  "monotonic_ns": 4283100123456789,
  "pid": 22110,
  "tid": 22113,
  "ppid": 22098,
  "comm": "python3",
  "syscall": "openat",
  "category": "file",
  "access": "read",
  "path": "src/parser.py",
  "path_scope": "workspace",
  "fd": 7,
  "bytes": null,
  "endpoint": null,
  "result": 7,
  "errno": null,
  "success": true,
  "duration_ns": 41000,
  "arguments": "AT_FDCWD, \"src/parser.py\", O_RDONLY|O_CLOEXEC",
  "synthetic": false
}
```

字段含义：

| 字段 | 含义 |
|---|---|
| `seq` | journal 内单调递增的记录序号 |
| `wall_time_ns` / `monotonic_ns` | 墙钟和本机单调时钟时间戳 |
| `pid` / `tid` / `ppid` | 进程、发起调用的线程、父进程；PPID 可缺失 |
| `comm` | 尽力从进程元数据得到的短名称 |
| `syscall` | 系统调用名，或合成 gap 记录的诊断操作名 |
| `category` / `access` | `file`、`process`、`network` 等分类及 read/write/exec/connect 等访问方式 |
| `path` / `path_scope` | 解析后的路径及其工作区/外部范围 |
| `fd` / `bytes` | 相关文件描述符和实际返回字节数 |
| `endpoint` | 可解码的 socket 地址信息，不含 payload |
| `result` / `errno` / `success` | 内核调用结果及失败原因 |
| `duration_ns` | `strace` 报告的调用耗时 |
| `arguments` | 有界、脱敏后的参数摘要；buffer 调用只保留 fd 和 `payload_omitted=true` |
| `synthetic` | `true` 表示 limit、parser 或 reader gap 等 collector 记录，不是目标进程 syscall |

`timeline.html` 最多放入 5000 条 syscall 明细，防止单文件页面过大；页面同时
显示总数和省略数。进程与端点汇总使用完整的已持久化事件。需要查全部明细时，
读取 `events.jsonl` 或 `raw/os_audit.jsonl`，不要把 HTML 行数当成采集总数。

## 怎么判断有没有缺口

先看 `manifest.json` 中的 `os_audit`，再看 `os_audit_summary.json`：

- `disabled`：请求模式是 `off`。
- `unavailable`：`auto` 无法找到或启动 `strace`，Codex 会话继续。
- `completed`：collector 正常收尾，未发现已知缺口。
- `degraded`：发现 record limit、丢弃、解析错误、未配对的 unfinished syscall、
  reader 错误，或 tracer 意外停止。

严格 `strace` 模式在启动阶段不可用时不会启动 app-server；运行中发现缺口会
停止 monitor，顶层 run 状态为失败。收尾时才发现的缺口也会让 run 失败，但
部分 journal、summary 和可生成的报告仍会保留。不要删除这些文件，它们通常
正好能说明缺口发生在什么位置。

`completed` 不是“内核证明零遗漏”。例如目标进程主动规避 ptrace、主机安全
策略变化、机器异常断电，都可能超出 collector 能可靠表达的范围。

## 性能和运行扰动

`strace` 通过 ptrace 截获系统调用，会让被跟踪进程变慢。大量小文件、并发
编译、测试收集和高频网络 I/O 的影响最明显；具体开销必须在目标工作负载上
测量。时间敏感的竞态也可能因 tracing 改变表现。

实际使用时可以这样控制影响：

1. 先用 `auto` 和默认 200000 条上限跑一次。
2. 检查 summary 中的事件数、limit 和 parse 状态。
3. 只在需要 PID/syscall 证据的复现上启用，不用审计运行结果做性能基准。
4. 调高上限前先确认磁盘空间和后续处理内存。

事件上限约束 raw journal，不代表所有派生产物都同样小。规范化 JSON 和图数据
还会增加空间占用，HTML 则单独限制展示行数。

## 敏感信息和信任边界

OS journal 不含数据 buffer，但仍然敏感。它会暴露程序路径、工作区文件名、
进程关系、访问结果、内部 IP 和端口，足以推断项目布局及部分运行环境。
CodexScope 对已知凭据形式执行递归脱敏，模式匹配不可能覆盖所有自定义秘密。

run 目录默认按私有目录处理，原始 JSON 使用 `0600`（平台支持时）。建议：

- 输出到工作区之外的私有磁盘；
- 不把整个 run 目录提交到 Git；
- 分享前单独导出需要的汇总，并人工检查路径与 endpoint；
- 在生产环境使用前评估 ptrace、安全策略和数据保留要求。

collector 不是防篡改安全组件。被跟踪进程、同一用户的其他进程或更高权限主体
可能干扰观测；`strace` 证据不能代替合规场景中的内核 audit、EDR 或集中日志。

## 普通用户覆盖不到的活动

当前实现从自己启动的 app-server 开始跟踪，不扫描系统进程，也不按工作区路径
自动 attach 到其他 PID。没有 root、`CAP_SYS_PTRACE` 或专门部署的 audit/eBPF
服务时，普通用户无法可靠审计预先存在及无关进程的系统调用。

即使以 root 运行，当前 `--os-audit` 也不会自动扩大到整机；它仍按
app-server 后代树工作。机器级审计需要单独的特权采集器、明确的进程/用户过滤
规则、数据保留方案和更严格的安全评审，不能靠把这条命令加 `sudo` 解决。

## 常见问题

### 显示 strace unavailable

确认 `strace --version` 能在启动 monitor 的同一环境运行，并检查容器或主机的
ptrace 策略。使用 `--os-audit strace` 可让启动问题立即失败；`auto` 只记录
unavailable 后继续。

### 有 inotify 事件却没有 PID

造成变化的进程很可能不在 app-server 后代树中，也可能对应 syscall journal
已经达到上限。检查 `path_scope`、时间戳、`os_audit_summary.json` 和进程树
范围，不要按相近时间强行归因。

### 网络有字节数却没有 URL

这是预期结果。syscall 层看到 socket 地址和字节数，TLS/HTTP 内容位于更高层；
payload 又被明确排除。需要应用层 URL 时，应使用该应用自己的结构化日志，
并单独处理凭据和正文隐私。

### HTML 只有 5000 条

这是展示上限，不一定是 collector 上限。页面会标明总数与省略数，全部持久化
记录仍在 JSONL 中。
