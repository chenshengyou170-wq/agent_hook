# PDF / 图片分析任务 Token

本能力属于“多模态与隐藏 Token 实时统计调研”，只回答一个问题：Codex/Agent
在当前 PDF 或图片分析 Turn 中累计使用了多少 Token。它不推断读到第几页，也不把
行为信号描述成模型内部注意力真值。

## 计数范围

一个任务对应一个 Codex Turn，Turn 内每次模型调用都会累计：

- 已完成调用：使用 `thread/tokenUsage/updated` 中的官方 input、output、reasoning
  和 total；
- 当前调用输入：优先使用服务商 `/responses/input_tokens` 预计算，端点不可用时使用
  请求 Tap 的本地估算；
- 当前调用输出：使用可见输出下界和现有 p50/p90 隐藏残差估计；
- Turn 完成后：页面切换为所有调用的官方完成值。

`output_tokens` 已包含其中的 reasoning token，因此任务总量始终按
`input_tokens + output_tokens` 计算，不会再次叠加 reasoning。

## 如何识别任务

任务只保留数值和枚举证据，不保存 PDF、图片或命令正文。当前识别来源包括：

1. Responses 请求中的明确 `input_file` PDF 证据或 `input_image`；
2. Codex `imageView` 工具；
3. `pdftotext`、`pdfinfo`、`pdftoppm`、`pdfimages`、`mutool`、`qpdf`、
   `ocrmypdf`、PyPDF、PyMuPDF 等 PDF 解析命令；
4. 名称明确表示读取/解析 PDF 或查看/分析图片的结构化 MCP、动态或函数工具。

只有 opaque `file_id`、且请求中没有文件名或 MIME 证据时，只能证明它是文件，
不能安全地标成 PDF。

## 实时字段

`live_status.json` 和 `/api/live-status` 新增 `media_token_task`：

```json
{
  "detected": true,
  "turn_id": "turn-...",
  "quality": "estimated_active",
  "modalities": ["pdf", "image"],
  "model_call_count": 2,
  "input_tokens_p50": 1600,
  "output_tokens_p50": 30,
  "total_tokens_p50": 1630,
  "total_tokens_p90": 1700,
  "official_total_tokens_so_far": 1210,
  "media_input_tokens_derived": 1000,
  "media_input_breakdown_quality": "local_estimate"
}
```

质量字段含义：

- `estimated_active`：任务仍在运行，当前调用含估算；
- `official_so_far`：当前没有未结算模型调用，但 Turn 尚未结束；
- `official_completed`：Turn 已结束，累计任务总量来自官方 usage；
- `unavailable`：识别到任务，但没有足够的模型调用计数。

`media_input_tokens_derived` 始终给出数值。取得服务商差分时，使用“完整请求减去移除
非文本块后的请求”；没有差分时，使用本地计算：图片按实际尺寸、模型和 detail 的
patch/tile 规则计数，`pdftotext` 等 PDF 命令链按进入后续模型调用的文本工具上下文
计数，`pdftoppm → imageView` 的页图再按图片规则计数。

内部的 `media_input_breakdown_quality` 仍区分数据来源：`provider_exact`、
`provider_exact_plus_local_estimate` 或 `local_estimate`。网页只正常展示贡献数值，不加
`~`，也不会因为当前账号没有预计算 API 而把该项留空。

## 使用

启用请求 Tap 启动 monitor，再通过正常 `codexscope attach` 使用 Codex：

```bash
codexscope monitor -C /path/to/project --once \
  --request-token-tap-upstream https://chatgpt.com/backend-api/codex

codexscope attach
```

另一个终端打开 Token 页面：

```bash
codexscope status --web --frontend token --open-browser
```

当前已验证的 ChatGPT 登录链路即使不开放预计算端点，页面也会给出 PDF/图片输入
贡献的本地计算值；整个 Turn 的输入、输出和总量在响应完成后仍由官方 usage 结算。
