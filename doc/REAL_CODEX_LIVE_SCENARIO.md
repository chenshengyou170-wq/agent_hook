# 真实 Codex 编码会话端到端验收

## 场景性质

这是一次真实 Codex TUI、真实远端模型、真实 shell 命令和真实文件修改组成的
端到端使用场景，不是事件回放或合成测试。验收时间为 2026-08-03（Asia/Shanghai），
监控对象是一个独立的临时 Git 项目：

```text
/tmp/codexscope-real-coding-project
```

Codex 收到的正常开发任务是：实现一个原子、幂等、线程安全的多 SKU 库存预留
服务及 JSON CLI；不能修改既有需求和测试，完成后运行完整测试并保留未提交改动。

## 启动方式

三个终端分别运行监控器、实时网页和正常 Codex TUI：

```bash
# terminal 1
codexscope monitor \
  -C /tmp/codexscope-real-coding-project \
  --out /tmp/codexscope-real-coding-run \
  --once --no-schema --file-audit auto

# terminal 2
codexscope status \
  --run-dir /tmp/codexscope-real-coding-run \
  --web --host 127.0.0.1 --port 8765

# terminal 3
codexscope attach
```

网页地址为 `http://127.0.0.1:8765/live`。日常使用时不需要指定 `--run-dir`，
`codexscope status --web --open-browser` 会自动读取当前活动 monitor。

## 实际结果

| 验收项 | 实际结果 |
|---|---:|
| Codex 模型 | `gpt-5.6-sol` |
| Thread / turn | 1 / 1，turn 正常完成 |
| 模型 usage 更新 / estimate→exact 校准 | 15 / 15 |
| 工具调用 | 11 |
| Shell 命令 | 9 |
| 文件修改工具 | 2 |
| 失败工具 | 1 |
| 规范化事件 | 150 |
| 文件审计内核事件 | 8，已知丢失 0 |
| 目标项目测试 | 8 passed |
| 目标项目最终修改 | 仅 `stockroom/inventory.py`、`stockroom/cli.py` |
| Codex turn 耗时 | 222.398 秒 |
| Monitor 完整运行耗时 | 283.848 秒 |

失败工具不是人为注入：Codex 首先执行了
`python -m unittest discover -s tests -v`，环境中没有 `python`，因此返回 exit
127；随后它自动改用 `python3`，8 个测试全部通过。网页保留了失败与恢复两条记录，
并继续显示后续 diff 校验和额外并发检查。

真实代码结果包括：

- 用 `RLock` 保护库存和幂等记录；
- 在任何扣减前完成请求、SKU 和库存校验；
- 相同 request ID 与逻辑数量返回原始 receipt；
- 冲突 request ID 不修改库存；
- CLI 输出成功 receipt，领域/输入错误输出结构化 JSON 并返回 2。

## Token 结果与口径

最终 app-server 官方累计值为：

| 字段 | Token |
|---|---:|
| input（包含 cached input） | 325,899 |
| cached input | 277,760 |
| output | 10,532 |
| 其中 reasoning output | 6,951 |
| provider total | 336,431 |
| uncached input + output | 58,671 |

`336,431 = 325,899 + 10,532`，其中 input 已经包含 277,760 个 cached token；
因此不能再把 cached input 重复相加。Codex TUI 退出时显示的 total 58,671 对应
`48,139 uncached input + 10,532 output`。实时页同时展示 provider total、cached
input 和 uncached+output，避免混淆两个口径。

上下文占用与会话累计量是不同指标。最后一次模型调用的官方 usage 是 30,247，
模型上下文窗口为 258,400，因此完成态上下文占用为 11.71%，而不是用会话累计
336,431 除以上下文窗口。真实运行发现并补上了这一回归覆盖。

## 验收证据

运行目录包含原始事件、实时状态、归一化数据和最终报告：

```text
/tmp/codexscope-real-coding-run/live_status.json
/tmp/codexscope-real-coding-run/raw/appserver.jsonl
/tmp/codexscope-real-coding-run/raw/filesystem.jsonl
/tmp/codexscope-real-coding-run/summary.json
/tmp/codexscope-real-coding-run/timeline.html
/tmp/codexscope-real-coding-run/live-dashboard.png
```

重新查看已完成会话：

```bash
codexscope status \
  --run-dir /tmp/codexscope-real-coding-run \
  --web --open-browser
```

判定：真实 Codex 编码、token estimate→exact、工具/命令生命周期、失败命令、文件
修改、250 ms JSON/API 更新、浏览器呈现和最终时间线均贯通。确定性边界测试仍由
[`LIVE_TOKEN_ACCEPTANCE_SCENARIO.md`](LIVE_TOKEN_ACCEPTANCE_SCENARIO.md) 独立承担。
