# 进行中 Usage Demo：服务端精确事件与远端 API 估算

这个 Demo 包含两种数据源：

- 默认模式：自有模型服务发送建议中的精确累计事件；
- `--proxy`：模拟只能调用远端 API 的代理，不假设上游存在中间 usage。

## 自有服务端精确模式

默认模式展示一种**建议中的服务端扩展协议**：模型服务在单次 Responses 请求尚未
结束时，周期性发送权威的累计 token 快照：

```text
response.created
response.usage.updated       # 自定义建议事件，非当前 OpenAI 官方事件
response.usage.updated       # reasoning 增长，此时可以没有文本 delta
response.output_text.delta
response.usage.updated
response.completed           # 最终 usage 与最后一份累计快照对齐
```

Demo 不调用 OpenAI，也没有把字符数换算成 token。Mock 服务端直接持有一组
模拟的“解码器权威计数”，客户端只负责展示。

## 运行

在 CodexScope 仓库中执行：

```bash
.venv/bin/python -m codexscope.usage_stream_demo
```

默认在 `127.0.0.1` 的随机端口启动临时 SSE 服务端，然后立即运行客户端。
为了看清每个状态变化，可以使用：

```bash
.venv/bin/python -m codexscope.usage_stream_demo --plain --delay 0.15
```

查看原始 wire event：

```bash
.venv/bin/python -m codexscope.usage_stream_demo --wire --delay 0
```

## 远端 API Proxy 模式

代理模式使用的上游 SSE 不包含自定义 `response.usage.updated`。它并行执行两条
链路：

```text
POST /v1/responses/input_tokens   → input exact/preflight
POST /v1/responses stream=true    → lifecycle + output delta + completed
```

运行：

```bash
.venv/bin/python -m codexscope.usage_stream_demo \
  --proxy --plain --delay 0.15 --refresh 0.05
```

示例状态：

```text
proxy.input_tokens.counted     in 148 exact | out >= 0 none
proxy.estimator.tick           out >= 0 none | likely 8-27 estimated incl hidden (low)
response.output_text.delta     out >= 8 logprobs-observed | likely 60-86 estimated incl hidden
response.completed             in 148 (cached 64) exact | out 86 (reason 52) exact
```

其中只有三类数字：

1. `exact/preflight`：远端 token-count endpoint 返回的精确输入总量；
2. `observed`：代理已经从 delta `logprobs` 观察到的可见 token 下界；
3. `estimated incl hidden`：基于历史完成请求的 reasoning/格式 token 区间。

`proxy.input_tokens.counted` 是代理内部状态通知，不是上游 SSE 事件。

如果 delta 没有 `logprobs`，Meter 会对**完整累计文本**重新 tokenize，而不是分别
tokenize 每个 chunk。后者会在 token 横跨 chunk 边界时重复计数。环境中存在
`tiktoken` 且能识别模型时会自动使用它；否则使用明确标记为
`heuristic-est` 的语言感知兜底。生产环境应由 provider adapter 注入与模型快照
匹配的 tokenizer。

安装包含 tokenizer 的可选依赖：

```bash
.venv/bin/python -m pip install -e '.[proxy]'
```

对于 `tiktoken` 尚未直接登记、但属于 GPT-5 dotted family 的模型名（例如
`gpt-5.4`），当前实现使用 `o200k_base` 并标记为 `tokenizer-family-est`，不会将
本地 family 映射冒充成服务商精确 usage。

### 隐藏量校准

每个带可靠可见 token 计数的完成请求都会产生一个样本：

```text
hidden_residual = final.output_tokens - observed_output_tokens
```

它包含不可见 reasoning、消息/channel 格式等代理无法直接观察的 token。当前实现
以 `[38, 45, 49, 52, 58, 66, 78]` 七个演示 seed 冷启动，只在同一个 monitor
进程内用 tokenizer-backed 或 logprob-backed 完成样本更新；尚未跨 run 持久化，
也尚未按下面的 key 分桶：

```text
provider / model snapshot / reasoning_effort / tool mode / language / service tier
```

首个可见 delta 之前，耗时同时混合了排队、网络和隐藏推理，因此时间驱动的估算
只能是低置信度。首个 delta 之后仍然只是统计区间。若设置了
`max_output_tokens`，它作为包含 reasoning 在内的输出上界。

完成时 `response.completed.usage` 无条件覆盖运行中估算，同时保存 residual 供后续
请求校准。运行中估算不会进入账单累计。

OpenAI 当前输入计数与流式事件字段可分别参考：

- <https://developers.openai.com/api/docs/guides/token-counting>
- <https://developers.openai.com/api/reference/resources/responses/streaming-events#response.output_text.delta>

## 建议的精确累计事件结构

```json
{
  "type": "response.usage.updated",
  "sequence_number": 5,
  "response_id": "resp_usage_demo_001",
  "usage": {
    "input_tokens": 148,
    "input_tokens_details": {"cached_tokens": 64},
    "output_tokens": 52,
    "output_tokens_details": {"reasoning_tokens": 52},
    "total_tokens": 200
  }
}
```

这里必须发送**累计快照**，不建议只发送 `delta_tokens`：

- `sequence_number` 能识别重复和乱序事件；
- 客户端断线重连后只需接受最新快照；
- 丢失一个中间事件不会永久少算；
- 每个字段保持单调不减，容易做协议校验；
- `response.completed` 仍是最终真值。

## 真实服务端如何实现

只有掌握实际推理过程的模型服务才能生成这个事件：

1. 请求组装和缓存匹配完成后，得到 `input_tokens` 与
   `cached_input_tokens`；
2. 解码器每生成一批 token，更新 `output_tokens`；
3. 内部 reasoning token 同时更新 `reasoning_tokens`；
4. 每 100–250 ms 或每 16–64 token 发一份累计快照；
5. 完成前强制刷新一次快照，再发送 `response.completed`。

生产实现应只发送计数和标识符，不发送隐藏 reasoning 内容。还应限制事件频率，
避免每个 token 产生一条 SSE 消息。

## 能看到什么

Demo 会先经历一段没有 `response.output_text.delta` 的 reasoning 阶段。此时
客户端的 `visible chars` 仍为 0，但服务端上报的 `output_tokens` 和
`reasoning_tokens` 会准确增长。随后文本开始流式输出，累计 usage 继续上涨，最后
切换为 `server exact/final`。

这正是纯客户端 tokenizer 无法实现的部分；若上游模型服务不提供这些计数，旁路
代理仍只能显示字符进度或估算值。
