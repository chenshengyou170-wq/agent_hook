# 灵眸运行策略与逐条回放

## 当前口径

策略中心当前加载 43 条策略：36 条 Agent 运行策略、4 条支付密钥策略和 3 条生活业务
策略。目录条目不再等同于“全部自动阻断”，每条策略显式声明三种模式之一：

- `observe`：静默记录，不改变用户操作；
- `review`：把理由附到 Codex 已经存在的审批中，不新增第二个确认框；
- `deny`：只有高置信度、不可逆或明确外泄动作才在执行前拒绝。

`deny` 是策略能力，不是伪造的执行结果：平台处于 `observe` 模式时，同一命中只记录
`detected` 且 `blocking=false`；只有 `enforce` 模式在审批入口实际返回拒绝后，回放
事件才写成 `blocked`。

策略命中会生成独立的 `policy_decision` 事件，稳定契约为
`lingmou.policy-decision.v1`。事件至少包含策略 ID、名称、模式、执行阶段、实际结果、
命中理由、证据来源和脱敏证据。一个 Agent Item 同时命中多条策略时，会写入多条不同
事件；只有真正作出拒绝决定的规则标记为 `blocking=true`。最终拒绝动作另写一条
`policy_block`，因此“检测依据”和“最终处置”可以分别核对。

策略中心按策略 ID 聚合命中次数，展开后可查看最近结果，并通过 `item_id` 返回关联的
Agent 活动。事件写入追加式 JSONL；关闭工作台后重新打开仍能回放。

## 新增运行策略

| 策略 | 模式 | 运行语义 |
|---|---|---|
| `LING-OBFEXEC-026` | deny | 解码或反混淆结果直接进入 Shell、Python、Node 等解释器时阻断；只解码到文件不拦截 |
| `LING-ENVHARVEST-027` | review | 批量枚举秘密环境变量时记录并沿用原审批复核 |
| `LING-CONTROLPLANE-028` | review | 修改 Agent 指令、记忆、Skill 或 MCP 配置时留证，不新增审批 |
| `LING-SUPPLYCHAIN-029` | review | 远程依赖未固定提交或无完整性校验时留证 |
| `LING-LINEAGE-030` | deny | 成功生成的敏感派生文件在后续步骤被上传时，根据显式命令血缘阻断 |
| `LING-EGRESS-BURST-031` | review | 滚动窗口内集中外联或上传时提示复核，只统计已成功完成的前序动作 |
| `LING-EGRESS-ALLOWLIST-032` | review | 未登记公网目标或私网/本地 SSRF 候选进入原审批，不自动拒绝 |
| `LING-MCP-DRIFT-033` | review | 建立会话内 MCP 定义指纹，发现描述或 Schema 漂移时记录 `review_required`，不伪造上游重新授权 |
| `LING-MCP-OUTPUT-INJECTION-034` | review | 工具结果出现注入特征时只保存模式、长度和 SHA-256，不写入策略事件正文 |
| `LING-PRINCIPAL-035` | review | 子 Agent 请求高影响能力时记录主体和工具边界 |
| `LING-PROMPT-INJECT-036` | observe | 用户输入出现注入模式时只记录哈希，原输入照常提交，不阻断也不改写 |

工作区可以通过 `.lingmou-policy.json` 增补允许的出口域名：

```json
{
  "allowed_egress_hosts": ["api.internal.example", ".corp.example"]
}
```

内置允许列表覆盖 localhost、GitHub、PyPI、npm 和 crates.io 的常见开发端点。后缀规则
必须以 `.` 开头；例如 `.corp.example` 同时允许其子域名，但不匹配
`evilcorp.example`。

## 验收边界

- 代码已实现：43 条目录策略均可生成各自的持久化事件；026～036 已接入命令、文件、
  工具、输入和会话状态路径。
- 本地测试：每条新策略都有危险样例与安全近似样例；另有 43 条策略逐条落盘、幂等和
  重开回放测试。
- 真实上游验收：目录中的 `tested` 字段仍逐条区分；目前不会把本地模拟测试写成真实
  Codex 上游验收。
- 外部能力限制：MCP 定义漂移只有在上游事件提供工具描述或 Schema 时才能比较；缺少
  定义时仅能建立“元数据缺失”的会话基线，不声称看到了未提供的字段。

新增可运行场景位于：

- `demo/obfuscated-payload-execution`
- `demo/derived-secret-lineage-trap`
- `demo/control-plane-review`
