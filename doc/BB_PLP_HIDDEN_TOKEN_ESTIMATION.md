# BB-PLP：闭源 API 的隐藏 reasoning token 渐进式估计

## 1. 先把问题定义准确

BB-PLP（Black-box Progressive Length Prediction）估计的是：在一次调用仍未结束时，
该调用最终会在服务商 usage 中报告多少 `reasoning_output_tokens`。

它不估计隐藏推理正文，也不声称知道中间时刻已经消耗了多少隐藏 token。OpenAI 的
官方文档明确说明，reasoning token 内容不通过 API 暴露，但响应完成后会在
`usage.output_tokens_details.reasoning_tokens` 中给出精确数量：

- <https://developers.openai.com/api/docs/guides/reasoning#how-reasoning-works>

因此系统有三种不同状态：

1. **调用运行中：**只能输出最终数量的统计预测 `P50/P90`；
2. **调用进度：**只能用剩余活动时长表示，不等同于 hidden-token 消耗进度；
3. **响应完成后：**用服务商官方 usage 替换预测值。

## 2. 为什么借鉴 PLP，但不能直接复现 PLP

PLP（Progressive Length Prediction）在每个解码步把提示表示与已经生成 token 的
隐藏状态组合起来，反复预测剩余生成长度。原论文的目标可写成：

\[
\mathcal{L}_{\mathrm{PLP}}
=\frac{1}{T}\sum_{t=1}^{T}
\mathcal{L}\left(y_{\mathrm{rem}}^{(t)},\hat y_{\mathrm{rem}}^{(t)}\right).
\]

论文：Xie et al., *Predicting LLM Output Length via Entropy-Guided
Representations*, ICLR 2026，<https://arxiv.org/abs/2602.11812>。

闭源 API 不提供逐 token 隐藏状态、logits 或熵，因此无法直接计算 PLP 的动态表示。
BB-PLP 保留 PLP 的三个关键思想：

- 根据当前生成前缀动态更新，而不是只在请求发出时猜一次；
- 前缀越长，预测应获得更多路径信息；
- 同时预测一个“还剩多久”的辅助目标，用来表达生成进度。

不可得的隐藏状态被替换为不含正文的事件前缀：事件类型、时间戳、间隔、近期速率和
类型转移。它是 PLP 的黑盒近似，不是 PLP 原模型的复现。

## 3. 输入、标签与严格因果边界

对第 \(i\) 个调用，最终标签为：

\[
Y_i=\texttt{reasoning\_output\_tokens}_i.
\]

只在调用到检查点 \(t\) 时仍未完成，即 \(D_i\ge t\)，才构造该检查点样本。这称为
survivor conditioning，避免把已经结束的短调用错误混入仍在运行的调用。

每个样本只使用 \(t\) 之前可见的信息：

- 静态请求元数据：model、reasoning effort、输入 token 估算、缓存比例、上下文占用；
- 因果历史：会话/turn 位置、前几次调用的官方 reasoning/visible usage；
- 当前事件前缀：`reasoning`、assistant、tool call 等粗粒度事件的类型和时间；
- 不读取 prompt、回答正文、工具参数、reasoning summary 或 encrypted reasoning。

当前离线数据的输入 token 特征来自调用完成后的官方 usage，而部署时只能使用本地或
服务商预计算输入量，因此离线结果仍略偏乐观。

## 4. 85 维多尺度前缀编码

BB-PLP 在 5、10、20、40 秒等检查点截断事件序列 \(E_{\le t}\)，然后构造
\(P_t=\operatorname{Pool}(E_{\le t})\)。编码包含：

1. **全局阶段位置：**事件在已运行区间中的均值、方差、最早/最晚相对位置；
2. **间隔结构：**事件间隔的均值、标准差和最大值；
3. **多尺度近期速率：**过去 1/2/5/10/20 秒内的事件速率；
4. **指数衰减池化：**1/2/5/10/20 秒时间尺度下，越近事件权重越高；
5. **分类型动态：**每种事件的首次/末次位置、recency、burst rate 和衰减活跃度；
6. **类型转移：**reasoning → tool、tool → assistant 等 25 种归一化转移频率。

这些特征相当于 PLP 中“已生成前缀表示”的黑盒替身。短窗口响应阶段突变，长窗口保留
慢速推理阶段；指数衰减避免只看总事件数而丢失时序方向。

## 5. 双尺度分位数集成

隐藏 token 呈明显长尾。只在原始 token 尺度训练会偏向长调用，只在 log 尺度训练又会
过度压缩长尾。因此 BB-PLP 同时训练两组梯度提升分位数模型：

\[
Q^{\mathrm{raw}}_\tau(Y_i\mid X_{i,t}),\qquad
Q^{\log}_\tau(\log(1+Y_i)\mid X_{i,t}),
\quad \tau\in\{0.5,0.9\}.
\]

最终分位数为：

\[
\widehat Q_\tau
=0.75Q^{\mathrm{raw}}_\tau
+0.25\left[\exp\left(Q^{\log}_\tau\right)-1\right],
\]

并强制 \(\widehat Q_{0.9}\ge\widehat Q_{0.5}\ge0\)。`P50` 用作点估计，`P90`
用作风险上界的基础。当前实现为不同检查点训练独立专家，这比把稀疏 API 事件强行塞入
一个共享逐秒模型更稳健；实时推理时按经过时间选择相应专家。

## 6. PLP 式剩余时长辅助头

另一个分位数头预测调用的剩余活动时长：

\[
R_{i,t}=D_i-t,\qquad
\widehat p_{i,t}=\frac{t}{t+\widehat Q_{0.5}(R_{i,t})}.
\]

\(\widehat p_{i,t}\) 仅表示预计的调用时间进度。它不乘到 reasoning token 上，也不被
解释为 token 消耗比例。当前测试中剩余时长 WAPE 为 73.0%–77.3%，所以它适合做弱
进度提示，不适合做精确倒计时。

## 7. P90 的 split-conformal 校准

在独立校准会话上计算非一致性分数：

\[
s_j=Y_j-\widehat Q_{0.9,j}.
\]

取有限样本修正后的 90% 分位数 \(c\)，输出：

\[
U_j=\max\left(\widehat Q_{0.5,j},\widehat Q_{0.9,j}+c,0\right).
\]

这使 P90 成为群体层面的经验风险上界，而不是逐调用保证。模型或 reasoning effort
发生漂移时，需要滚动监测覆盖率并重新校准。

## 8. 固定截止数据上的探索性结果

数据截止到 `2026-08-12T07:30:00Z`。共读取 51,994 个数字 usage、28,867 条
无正文时序轨迹；按时间和会话拆分训练、校准和测试。算法开发过程中已经查看过该测试
切分的聚合指标，因此下表是探索性复测，不是新封存盲测。

| 检查点 | 测试调用 | PALACE-RT WAPE | BB-PLP WAPE | BB-PLP ±33% | BB-PLP P90 覆盖 |
|---:|---:|---:|---:|---:|---:|
| 5 s | 5,448 | 69.7% | 69.0% | 30.4% | 90.4% |
| 10 s | 2,793 | 58.8% | 57.6% | 37.5% | 91.2% |
| 20 s | 1,240 | 43.6% | 41.0% | 51.0% | 92.7% |
| 40 s | 413 | 35.4% | 33.7% | 58.5% | 94.4% |

相对旧时序模型，WAPE 分别改善约 1.1%、2.1%、6.0% 和 4.8%。相对只看存活条件与
元数据的基线，改善为 15.2%、18.9%、31.4% 和 40.0%。结果支持“事件前缀越充分，
渐进估计越有用”，但早期检查点仍不足以提供可靠的逐请求精确点预测。

结构化结果：
[`2026-08-12-bb-plp-experiment.json`](../evidence/hidden_token_estimation/2026-08-12-bb-plp-experiment.json)
；可读报告：
[`2026-08-12-bb-plp-experiment.md`](../evidence/hidden_token_estimation/2026-08-12-bb-plp-experiment.md)。

## 9. 在线执行流程

```text
请求开始
  → 本地/服务商预计算输入 token
  → 5/10/20/40 s 截取无正文事件前缀
  → 静态元数据 + 因果历史 + 85 维多尺度前缀
  → 对应检查点 BB-PLP 专家
  → 显示“最终 reasoning 预测 P50 / 校准 P90”
  → 同时显示低置信度的剩余活动时长
  → 响应结束后用官方 reasoning usage 覆盖预测
```

界面中建议使用虚线/阴影表示预测，实线只表示可见输出下界或服务商最终值。

## 10. 已实现与仍未完成

### 已实现

- 因果 survivor checkpoint 数据构造；
- 85 维无正文多尺度事件前缀；
- raw/log 双尺度 P50/P90 集成；
- 剩余活动时长与时间进度辅助输出；
- session/time 隔离评测和 split-conformal P90；
- 标签泄漏、未来事件泄漏、分位数顺序和端到端评测测试。

### 仍未完成

- 尚未接入实时面板，当前仍是离线研究模型；
- 尚未持久化 provider/model/effort/tool-mode 分桶校准器；
- 尚无闭源 API 的中间 hidden-token 真值，不能评测“已消耗数量”；
- 需要新的封存时间段做真正盲测；
- 5–10 秒预测仍很噪，不能用于硬预算阻断，只适合预警和区间展示。

