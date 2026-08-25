# 当前产品事实证据包 · 2026-08-11

这套材料按“真实运行 / 仓库已实现 / 局部试验 / 没有指标 / 概念原型”分开呈现。`TECHNICAL_CONFIRMATION.md` 是待技术负责人逐项勾选的确认稿；本目录不能代替技术团队签字。

## 先看这三个入口

- `TECHNICAL_CONFIRMATION.md`：逐项事实、缺口、一年内可行性与签字栏。
- `screenshots/00_contact_sheet_all_01_24.png`：全部 24 张截图总览。
- `screenshots/00_contact_sheet_09_24.png`：证据页与原型页总览。
- `evidence/facts.json`：页面使用的冻结结构化事实。

## 截图索引

| 编号 | 文件 | 状态 | 回答的问题 / 证据来源 |
|---:|---|---|---|
| 01 | `01_real_agent_startup.png` | 真实 UI | Codex Agent 启动、等待 Prompt；2026-08-10 真实交互 run。 |
| 02 | `02_real_runtime_overview.png` | 真实 UI | 生命周期、工具与运行总览；真实交互 run。 |
| 03 | `03_real_cross_layer_timeline.png` | 真实 UI | 阻断事件及跨层时间证据；真实命令审批场景。 |
| 04 | `04_real_block_policy_detail.png` | 真实 UI | 规则命中、证据与执行前 decline 处置记录。 |
| 05 | `05_real_risk_detection.png` | 真实 UI | 命令注入风险检测详情。 |
| 06 | `06_real_syscall_pid.png` | 真实 UI | syscall、PID/TID 与进程证据。 |
| 07 | `07_real_file_write.png` | 真实 UI | 文件写入、路径、PID 与工具窗口关联。 |
| 08 | `08_real_run_compare.png` | 真实 UI | 正常/异常两次运行的结构化比较。 |
| 09 | `09_product_fact_matrix.png` | 事实总表 | 当前有、部分有、没有指标和未来计划的统一口径。 |
| 10 | `10_agent_event_field_table.png` | 仓库已实现 | 生命周期、工具、权限请求字段表；当前只证明 Codex CLI/TUI。 |
| 11 | `11_raw_jsonl_evidence.png` | 真实摘录 | Hook、Agent 工具、strace、inotify 与关联边的原始 JSONL 摘录。 |
| 12 | `12_real_process_tree.png` | 真实运行 | app-server → sandbox → Python → shell 的实际 PID/PPID 后代链。 |
| 13 | `13_real_network_connections.png` | 真实运行 | network syscall、端点、返回值；明确不含 URL/TLS 明文/payload。 |
| 14 | `14_real_syscall_timeline.png` | 真实运行 | Hook、权限请求、execve/openat、inotify 双时钟时间线。 |
| 15 | `15_latency_loss_measurement_gap.png` | 明确缺口 | collector 自报质量字段；没有正式端到端延迟/独立丢失率指标。 |
| 16 | `16_syscall_coverage_benchmark_gap.png` | 部分实现 | strace focused syscall 范围、测试环境；没有正式开销 benchmark。 |
| 17 | `17_agent_execution_ir_fields.png` | 仓库已实现 | CanonicalEvent v1.2 / Agent Execution IR 的 50 个字段及语义边界。 |
| 18 | `18_real_cross_layer_evidence_graph.png` | 真实证据链 | exact ID、PID、同路径、唯一时间窗与各边置信度。 |
| 19 | `19_real_source_function_diff.png` | 真实运行 | `calc.py::add` 函数映射及 before/after diff；Python/C/C++ 支持口径。 |
| 20 | `20_risk_engine_inventory.png` | 部分实现 | 16 条通用规则 + 4 条支付规则；明确没有 precision/recall 基准。 |
| 21 | `21_controls_and_rollback_concept.png` | 混合页 | 左侧是真实审批/有限阻断矩阵；右侧回滚界面明确标为“概念原型 · 未实现”。 |
| 22 | `22_real_multiagent_evidence.png` | 部分实现 | 真实 SubagentStart/Stop 与协作工具边界；通信 DAG 尚未产品化。 |
| 23 | `23_cloud_platform_concept.png` | 概念原型 | 账号、组织、项目、隔离、多租户和 RBAC 均未上线；所有数字是原型占位。 |
| 24 | `24_cloud_12_month_roadmap.png` | 路线图 | 在 6–8 人团队假设下的企业试点 MVP 工程估算，不是上线或合规认证承诺。 |

## 关键证据文件

- `evidence/sanitized_cross_layer.jsonl`：可共享的真实跨层摘录；只省略 transcript path / response text。
- `evidence/selected_provenance.json`：截图 18 使用的节点和边。
- `evidence/source_diff.json`：截图 19 的函数映射、diff 与快照哈希。
- `evidence/multiagent_snapshot.json`：固定字节快照的聚合结果；跨多个会话，不是单 run 指标。
- `evidence/host_snapshot.txt`：当前取证主机；历史 run 未固化 CPU/kernel，因此页面明确区分两者。
- `verification.txt`：本次完整与聚焦回归结果。

## 证据边界

- `dropped=0`、`known_loss=false` 只表示 collector 未报告已知缺口，不证明独立丢失率为 0%。
- 500 ms 是页面轮询节奏，不是采集延迟或 SLA。
- syscall 落在唯一工具窗口只形成时间相关，不能写成确定因果。
- app-server `processId` 是 opaque handle；只有经 strace 验证的 `process_id` 才作为 OS PID。
- 当前没有通用 pause、风险触发后的定向进程终止、自动文件/Git 回滚，也没有云端多租户后端。

## 验证与重建

完整回归：`294 passed, 3 skipped in 24.54s`。聚焦证据路径回归：`80 passed in 1.40s`。

重建结构化证据和 HTML：

```bash
.venv/bin/python presentation/product_fact_pack_20260811/build_pack.py
```

HTML 通过 `?page=<page_manifest.json 中的 page>` 选择页面；PNG 由 Firefox 1440×1000 无头渲染。重新执行构建会重新冻结当前 Hook 日志快照，因此正式交付后应保留本目录副本或版本化归档。
