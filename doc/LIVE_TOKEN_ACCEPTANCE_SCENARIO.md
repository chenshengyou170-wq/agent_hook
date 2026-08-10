# 实时 Token 监控确定性协议回归场景

## 1. 场景目的

以可重复、无远端费用的方式验证 CodexScope 能否把单次模型调用的
in-flight token 估算稳定地传递到：

```text
app-server envelope
  → LiveSessionStatus reducer
  → monitor 250 ms estimator ticker / 1 s heartbeat
  → live_status.json
  → /api/live-status
  → 浏览器实时面板
```

本场景不是真实 Codex 使用验收，也不调用远端模型 API。它使用与 Codex
app-server 相同形状的事件驱动生产代码路径，并用 completed usage 作为官方真值
执行校准。真实项目、真实 Codex TUI 和真实工具调用的端到端结果见
[`REAL_CODEX_LIVE_SCENARIO.md`](REAL_CODEX_LIVE_SCENARIO.md)。

## 2. 业务背景

Agent 负责审计支付重试子系统中的并发竞态，要求：

1. 阅读并分析重试状态机；
2. 运行聚焦测试复现问题；
3. 提出修复方案；
4. 请求用户批准受保护的文件修改；
5. 应用补丁并运行完整回归；
6. 汇总风险；
7. 在第二个 turn 回答后续问题。

这会在一个会话中产生三个首轮 model call、两个本地 command、一个 file change、
一次用户审批和一个后续 turn。最终共有四次 model call 和四次官方 usage 校准。

## 3. 关键数据

| 项目 | 预期值 |
|---|---:|
| Agent turn | 2 |
| Model call / estimate slice | 4 |
| 官方 usage 校准 | 4 |
| 本地工具 | 3（检查、文件修改、回归测试） |
| 用户审批 | 1 |
| 首轮完成累计 exact total | 41,850 |
| 全部完成累计 exact total | 56,970 |
| 正式 checkpoint | 16 |
| 自动断言 | 62 |

## 4. 阶段验收矩阵

| Checkpoint | 场景状态 | 前端/JSON 必须满足 |
|---|---|---|
| `request_started` | 请求刚发出 | meter active；`waiting_model`；输入已计数；状态行带 `~` |
| `silent_reasoning` | 长时间没有文本 delta | output observed 为 0；elapsed 前进；明确标记没有 delta |
| `streaming_reasoning` | surfaced reasoning delta | activity 切换为 `streaming`；输出下界增长 |
| `streaming_answer` | answer 多 chunk 输出 | 输出单调不减；delta count 增长；状态 JSON 不含正文 |
| `tool_paused` | 模型生成工具参数、本地检查命令启动 | 工具参数计入模型 output；activity 为 `local_tool`；model timer 暂停 |
| `slice_1_exact_during_tool` | 第一份官方 usage 到达 | estimate 关闭；exact=12,800；工具状态不被覆盖 |
| `post_tool_waiting` | 工具结束、第二次模型调用开始 | 新 slice；delta 从 0 开始；exact baseline 保留 |
| `second_model_streaming` | 第二次模型输出 | live estimate 高于 baseline；正式 total 仍保持 exact |
| `slice_2_exact` | 第二次官方 usage | exact=26,650；reconciliation count=2 |
| `awaiting_approval` | 文件修改等待批准 | activity 为 `awaiting_user`；不能误报 model waiting |
| `patch_completed_next_model` | 补丁完成 | 第三个 slice 启动；baseline=26,650 |
| `regression_tool_paused` | 回归测试运行 | activity 为 `local_tool`；第三个 slice 计时暂停 |
| `final_model_streaming` | 最终总结生成 | 输出属于第三个 slice；visible output 增长 |
| `turn_1_complete` | 首轮结束 | idle；exact=41,850；三个 slice 均已校准 |
| `turn_2_started` | 后续问题开始 | 新 turn id；第四个 slice；输出从 0 开始；不串表 |
| `all_complete` | 会话结束 | idle；exact=56,970；四次校准；无残留 estimate |

## 5. 额外安全与正确性要求

- `inflight_token_estimate` 始终带 `estimate_not_billable=true`；
- 估算不能写入或修改 `token_usage.total`；
- 模型生成的工具调用参数必须计入当前 output，并与回答文本分项展示；
- 本地 command output 不能算成模型 output token；
- 工具和审批期间不能用墙钟时间虚增隐藏 reasoning；
- prompt 与 streamed answer 中的隐私哨兵不得出现在状态 JSON 或 Web API；
- `/api/live-status` 之外的 trace/raw 文件不能通过 Web 服务读取；
- completed 后前端必须从 `~ estimated` 切换成官方 exact。

## 6. 执行方法

快速执行全部阶段和断言：

```bash
.venv/bin/python -m codexscope.live_status_scenario \
  --delay-scale 0 \
  --out /tmp/codexscope-formal-live
```

在浏览器中按真实节奏观察：

```bash
.venv/bin/python -m codexscope.live_status_scenario \
  --web --open-browser \
  --out /tmp/codexscope-formal-live
```

场景完成后页面会保留，按 `Ctrl-C` 关闭。生成的验收证据：

```text
/tmp/codexscope-formal-live/live_status.json
/tmp/codexscope-formal-live/formal_scenario_result.json
```

运行真正的 monitor → JSON → Web API 集成测试：

```bash
.venv/bin/python -m pytest -q \
  tests/test_monitor.py::test_formal_live_token_scenario_reaches_browser_api_with_all_checks
```

## 7. 判定规则

只有以下条件全部成立，监控才判定为成功：

1. 16 个 checkpoint 全部到达；
2. 62 条行为、计数、隔离和隐私断言全部通过；
3. 浏览器 API 看到与 monitor 文件一致的状态；
4. 四个 slice 均完成 estimate → exact 校准；
5. 最终累计 exact total 为 56,970；
6. 完整项目回归测试无失败。
