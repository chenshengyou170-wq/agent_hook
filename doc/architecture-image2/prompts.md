# CodexScope — GPT Image 2 schematic prompts

These are conceptual architecture drafts. They contain no runtime trace,
prompt, response, credential, benchmark value, or billable-usage claim.

## 1. System architecture

Use case: infographic-diagram
Asset type: 16:9 technical architecture schematic for a project report
Primary request: Create a premium editorial vector-like architecture diagram for CodexScope, showing an untouched interaction path and a separate observation path.
Composition: A clean left-to-right flow with five visually distinct stages. Top lane: “Codex 会话” → “透明网关” → “Provider”, labeled “原样双向转发”. Bottom observation lane branches from the gateway into “多源采集”, then “证据融合”, then “分析与展示”. Inside “多源采集”, show four small modules labeled exactly “App Server”, “Hooks”, “Runtime”, “Git”. Inside “证据融合”, show exactly “Lifecycle”, “Token Meter”, “Provenance”. Inside “分析与展示”, show exactly “Live Status”, “Reports”, “Run Compare”. Make the transparent gateway the visual focal point and clearly separate traffic from telemetry.
Style/medium: sophisticated flat vector-like scientific infographic, subtle depth, precise geometric cards, gentle curved connectors, generous whitespace, polished Nature Machine Intelligence editorial feel, not a generic corporate template.
Color palette: warm white background, deep navy, muted cobalt, teal, pale cyan, one restrained amber accent.
Text: render every quoted label verbatim and no other paragraph text.
Constraints: no logos, no mascots, no code screenshots, no invented numbers, no glowing cyberpunk effects, no watermark, no decorative clutter, no tiny illegible text.

## 2. Token prediction and reconciliation

Use case: scientific-educational
Asset type: 16:9 conceptual token-observation architecture diagram
Primary request: Create a visually elegant schematic explaining that CodexScope separates an in-flight token estimate from provider-authoritative exact usage.
Composition: Left side has three ranked input sources feeding a central estimator: “Provider Preflight”, “Request Tokenizer”, “Fallback Estimate”. The center hero module is labeled “实时估计” and combines “Input p50/p90”, “Visible Output”, and “Hidden Residual p50/p90”. Show a prominent equation card with exactly “Live = Exact Baseline + Input + Visible + Residual”. Under it, show four compact states: “Lower Bound”, “p50”, “p90”, “Exact”. On the right, “Official Usage” flows into “精确对账”, then a curved feedback arrow returns to “残差校准”. Include a clear amber badge reading exactly “Estimate ≠ Billable”. Make uncertainty visually explicit as nested translucent bands rather than fake data charts.
Style/medium: high-end flat vector-like scientific mechanism diagram, crisp typography, controlled hierarchy, elegant rounded geometry, restrained and credible.
Color palette: warm white, navy, cobalt, teal uncertainty bands, amber warning badge, green exact-usage node.
Text: render every quoted label verbatim; no extra explanatory paragraphs.
Constraints: conceptual only, no token counts, no percentages, no fake charts, no logos, no anthropomorphic AI, no watermark, no dense microtext.

## 3. Token slice lifecycle

Use case: infographic-diagram
Asset type: 16:9 lifecycle and sequence-flow diagram
Primary request: Create a beautiful horizontal lifecycle diagram showing how token accounting changes across model streaming, local tools, approvals, and provider completion.
Composition: A single strong time axis with seven stations labeled exactly “请求 1”, “流式输出”, “工具调用”, “请求 2”, “审批等待”, “Official Usage”, “残差校准”. Use state ribbons above the axis: “估计中” over request/streaming, “暂停计时” over tool and approval waits, and “已对账” after official usage. Show two softly bounded model-call regions labeled “Slice 1” and “Slice 2”. A lower lane carries “Tool Context” from “工具调用” into “请求 2”. Add one concise callout exactly “本地工具输出 → 下一次输入”. End with the session exact baseline visibly stepping upward after reconciliation.
Style/medium: refined editorial vector-like timeline, graceful flow, subtle layered bands, spacious layout, strong visual rhythm, technically credible and easy to scan.
Color palette: warm white, dark navy, muted blue, teal, restrained amber for paused states, green for reconciliation.
Text: render every quoted label verbatim and no other paragraphs.
Constraints: no clocks with random times, no numeric token values, no logos, no watermark, no excessive icons, no cyberpunk glow, no dense text.
