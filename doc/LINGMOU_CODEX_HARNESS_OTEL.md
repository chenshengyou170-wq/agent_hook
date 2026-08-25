# 灵眸：Codex 开源 Harness 的 trace-safe 监控

此功能仅服务灵眸产品项目。它在现有 app-server、hooks、函数/文件/OS 证据之外，增加 Codex harness 内部的安全遥测，不涉及隐藏 Token 调研。

## 启动

建议先用 best-effort 模式：

```bash
uv run codexscope monitor \
  -C /path/to/workspace \
  --harness-telemetry auto \
  --harness-telemetry-max-events 100000
```

需要把采集缺口视为 run 失败时使用严格模式：

```bash
uv run codexscope monitor \
  -C /path/to/workspace \
  --harness-telemetry otel
```

`off` 是默认值，保持既有运行方式不变。

## 产物

- `raw/otel_trace.jsonl`：经过字段白名单和内容最小化的 span/event；
- `otel_trace_summary.json`：请求、字节、记录、丢失、解析错误和事件名统计；
- `events.jsonl`：处理后统一事件，`source` 为 `otel`；
- `normalization_summary.json`：`harness_telemetry` 汇总。

## 隐私与安全默认值

- HTTP 采集器只绑定 `127.0.0.1`，只接受 `/v1/traces`；
- Codex log exporter 与 metrics exporter 被显式设为 `none`；
- `otel.log_user_prompt=false`；
- 不保留提示词、工具参数、工具输出、错误正文和未知属性；
- 单请求默认最多 4 MiB、总接收默认最多 64 MiB，并有事件总量上限；
- 原始文件和统计文件使用私有目录与 `0600` 权限。

## 语义边界

这些记录来自 Codex open-source harness 自报告，适合补充内部时序、工具结果和 sandbox 结果，但不是防篡改的宿主事实。重要结论仍应与 app-server、hooks、函数、文件和 OS 证据交叉验证。
