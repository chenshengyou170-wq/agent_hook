# CodexScope 仓库内的项目边界

本仓库同时承载两条独立工作线。处理任务或汇报状态前，先阅读上级工作区的
[`../PROJECT_MAP.md`](../PROJECT_MAP.md)。如果该文件不可用，至少遵守下面的边界。

## 1. 灵眸产品项目

范围包括 Agent 事件采集、跨层证据、函数归因、实时安全分析、策略与有限阻断、
`investor_showcase.html` 产品页面、安全 demo、产品事实证据和 BP 材料。

## 2. 多模态与隐藏 Token 实时统计调研

范围包括 `proxy_usage.py`、`request_token_tap.py`、
`hidden_token_estimator.py`、`palace_lite.py`、`palace_rt.py`、相关评测脚本、token 测试及
`evidence/openai_multimodal/`、`evidence/hidden_token_estimation/`。

## 工作规则

- 共享本仓库不代表两个项目可以合并汇报。
- 用户只问灵眸时，不用 token 调研缺口评价灵眸产品。
- 用户只问 token 时，不把灵眸的安全页面、BP、规则数量或产品待办混入回答。
- Token 状态必须区分本地实时估算、服务商预计算和响应完成后的官方 usage；
  隐藏 token 数量估计不能描述成取得隐藏推理内容。
- 修改共享文件（例如 `README.md`、`live_status_server.py` 或页面模板）时，在说明中
  标出本次服务于哪个项目；若确实同时影响两边，则分别列出影响和验证结果。
- 本仓库可能已有用户的未提交修改。编辑前检查状态，保留无关修改，不把本地文件
  自动宣称为已提交或已发布。
