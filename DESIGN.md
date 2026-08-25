---
name: "灵眸"
description: "Calm, local, evidence-led security for a single-user Agent workbench."
colors:
  page-bg: "#f2f6f4"
  panel: "#ffffff"
  panel-soft: "#f6f9f8"
  panel-muted: "#edf3f1"
  border: "#d9e3df"
  border-strong: "#b9c9c3"
  text: "#17221f"
  text-muted: "#5e6d68"
  text-soft: "#65736e"
  brand: "#0c766b"
  brand-strong: "#075d55"
  brand-soft: "#e7f5f1"
  brand-border: "#afd8cf"
  action: "#0c766b"
  action-strong: "#075d55"
  action-soft: "#eaf7f4"
  success: "#15803d"
  success-soft: "#f0fdf4"
  warning: "#a45108"
  warning-soft: "#fffbeb"
  danger: "#b42318"
  danger-soft: "#fff1f2"
  focus-ring: "rgba(12, 118, 107, .25)"
typography:
  display:
    fontFamily: "\"IBM Plex Sans SC\", \"PingFang SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", ui-sans-serif, sans-serif"
    fontSize: "clamp(32px, 3.2vw, 50px)"
    fontWeight: 600
    lineHeight: 1.08
    letterSpacing: "-0.02em"
  headline:
    fontFamily: "\"IBM Plex Sans SC\", \"PingFang SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", ui-sans-serif, sans-serif"
    fontSize: "clamp(28px, 2.3vw, 38px)"
    fontWeight: 600
    lineHeight: 1.18
    letterSpacing: "-0.018em"
  title:
    fontFamily: "\"IBM Plex Sans SC\", \"PingFang SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", ui-sans-serif, sans-serif"
    fontSize: "18px"
    fontWeight: 600
    lineHeight: 1.3
  body:
    fontFamily: "\"IBM Plex Sans SC\", \"PingFang SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", ui-sans-serif, sans-serif"
    fontSize: "15px"
    fontWeight: 400
    lineHeight: 1.6
  control:
    fontFamily: "\"IBM Plex Sans SC\", \"PingFang SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", ui-sans-serif, sans-serif"
    fontSize: "13px"
    fontWeight: 400
    lineHeight: 1.6
  button:
    fontFamily: "\"IBM Plex Sans SC\", \"PingFang SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", ui-sans-serif, sans-serif"
    fontSize: "13px"
    fontWeight: 600
    lineHeight: 1.6
  label:
    fontFamily: "\"IBM Plex Sans SC\", \"PingFang SC\", \"Microsoft YaHei UI\", \"Microsoft YaHei\", ui-sans-serif, sans-serif"
    fontSize: "12px"
    fontWeight: 600
    lineHeight: 1.6
  code:
    fontFamily: "\"SFMono-Regular\", \"Cascadia Code\", \"Roboto Mono\", Consolas, ui-monospace, monospace"
    fontSize: "12px"
    fontWeight: 400
    lineHeight: 1.55
rounded:
  sm: "8px"
  md: "12px"
  lg: "16px"
  pill: "999px"
spacing:
  1: "8px"
  2: "16px"
  3: "24px"
  4: "32px"
components:
  button-primary:
    backgroundColor: "{colors.action}"
    textColor: "{colors.panel}"
    typography: "{typography.button}"
    rounded: "{rounded.sm}"
    padding: "0 14px"
    height: "36px"
  button-primary-hover:
    backgroundColor: "{colors.action-strong}"
    textColor: "{colors.panel}"
  button-secondary:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    typography: "{typography.button}"
    rounded: "{rounded.sm}"
    padding: "0 14px"
    height: "36px"
  button-secondary-hover:
    backgroundColor: "{colors.panel-soft}"
    textColor: "{colors.text}"
  input-search:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    typography: "{typography.control}"
    rounded: "{rounded.sm}"
    padding: "0 10px"
    height: "40px"
  status-neutral:
    backgroundColor: "{colors.panel-soft}"
    textColor: "{colors.text-muted}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    height: "24px"
  status-success:
    backgroundColor: "{colors.success-soft}"
    textColor: "{colors.success}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    height: "24px"
  status-warning:
    backgroundColor: "{colors.warning-soft}"
    textColor: "{colors.warning}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    height: "24px"
  status-danger:
    backgroundColor: "{colors.danger-soft}"
    textColor: "{colors.danger}"
    typography: "{typography.label}"
    rounded: "{rounded.pill}"
    padding: "2px 8px"
    height: "24px"
  panel-card:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    typography: "{typography.body}"
    rounded: "{rounded.lg}"
    padding: "22px"
  activity-card:
    backgroundColor: "{colors.panel}"
    textColor: "{colors.text}"
    typography: "{typography.control}"
    rounded: "{rounded.md}"
    padding: "16px"
  navigation-item:
    backgroundColor: "transparent"
    textColor: "#b9d0ca"
    typography: "{typography.button}"
    rounded: "14px"
    padding: "10px 5px"
    height: "74px"
  navigation-item-active:
    backgroundColor: "#194a42"
    textColor: "#effff9"
  notice-warning:
    backgroundColor: "{colors.warning-soft}"
    textColor: "#92400e"
    typography: "{typography.control}"
    rounded: "{rounded.sm}"
    padding: "10px 12px"
---

# Design System: 灵眸

## Overview

**Creative North Star: "The Local Evidence Desk / 本地证据案头"**

灵眸像一张安静的本地安全案头：深绿导航稳定地标出产品边界，浅矿物画布承接工作，白色描边面板把安全结论、Agent 动作与证据组织在同一视野中。它不是云端控制台，也不借企业规模感建立权威；可信感来自清楚、克制、可核对的本机状态。

界面先用普通中文说明“是否安全、发生了什么、系统做了什么”，再按需展开协议、系统调用或原始事件。信息密度可以随操作任务提高，但三栏系统调用台、调查阶段链或时间回放等页面专属编排仍由各自 surface brief 管理，不是全局模板。

**Key Characteristics:**

- 深绿导航锚定本地、单用户的安全工作台。
- 浅矿物底色与白色描边面板承担主体信息。
- 安全结论先于协议、系统调用或原始事件细节。
- 色彩表达状态，但文字、图标和结构必须同时表达。
- 视觉密度服从任务；页面专属编排留在各自 surface brief。

## Colors

色彩以低饱和矿物中性色为底，青绿色负责导航、操作和证据关联，绿、琥珀与红只承担明确的语义状态；所有规范值以 frontmatter 为准。

### Primary

- **Mineral Teal / 矿物青绿**（`brand`、`brand-strong`、`brand-soft`、`brand-border`）：用于当前项、证据链接、关键图标与轻量选中面；大面积背景优先使用柔和色阶。
- **Action Teal / 行动青绿**（`action`、`action-strong`、`action-soft`）：与品牌青绿同源，但明确服务于按钮、输入焦点和交互反馈。
- **Local Deep Green / 本地深绿**：仅作为产品导航与少数保护状态的组件级底色；其精确组合记录在 Navigation sidecar 组件中，不扩散为页面装饰色。

### Neutral

- **Pale Mineral Canvas / 浅矿物画布**（`page-bg`）：让长时间操作保持安静，并与白色面板形成轻微层次。
- **Clean and Soft Panels / 清白与柔和面板**（`panel`、`panel-soft`、`panel-muted`）：白色承载主要信息，柔和与静默层用于次级分组、禁用态和内嵌说明。
- **Quiet Keylines / 安静边线**（`border`、`border-strong`）：用一像素分隔建立结构，强边线只用于可交互边界和更明确的分组。
- **Deep and Muted Ink / 深墨与证据灰**（`text`、`text-muted`、`text-soft`）：正文保持高对比，说明、时间与元数据逐级后退但仍可读。

### State

- **Verified Green / 已证实绿**（`success`、`success-soft`）：用于已连接、已完成、已批准或有事实依据的状态。
- **Review Amber / 待复核琥珀**（`warning`、`warning-soft`）：用于观察、候选关联、证据缺口和需要人判断的状态。
- **Blocked Red / 已阻断红**（`danger`、`danger-soft`）：用于失败、拒绝、严重风险和执行前阻断；不作为装饰强调。

**The Evidence Before Saturation Rule.** 大多数面积留给中性与柔和色阶，饱和色只标记行动、关联或真实状态。

**The State Has Words Rule.** 安全、待复核、阻断、断开与不可用状态必须同时有明确文字，并在需要时配合图标或结构，不能只换颜色。

## Typography

**Display Font:** IBM Plex Sans SC（with PingFang SC, Microsoft YaHei UI, Microsoft YaHei, ui-sans-serif, sans-serif）

**Body Font:** IBM Plex Sans SC（with the same Chinese system fallbacks）

**Label/Mono Font:** SFMono-Regular（with Cascadia Code, Roboto Mono, Consolas, ui-monospace, monospace）

**Character:** IBM Plex Sans SC 让中文界面保持理性、现代且不生硬；统一的 400/600 双字重强化扫描层级。等宽字体只用于命令、标识、路径、参数和原始证据，不承担普通叙述。

### Hierarchy

- **Display**（600，`clamp(32px, 3.2vw, 50px)`，1.08）：只用于安全总览中的核心保护结论。
- **Headline**（600，`clamp(28px, 2.3vw, 38px)`，1.18）：用于页面标题，紧凑字距帮助较长中文标题保持整体感。
- **Title**（600，18px，1.3）：用于主要面板与关键分区标题。
- **Body**（400，15px，1.6）：用于核心说明和连续阅读；说明文字通常控制在约 64–74ch。
- **Control**（400，13px，1.6）：用于搜索、表单内容与常规操作信息。
- **Button**（600，13px，1.6）：用于主要与次要操作，文案直接说明结果。
- **Label**（600，12px，1.6）：用于状态、字段名、短元数据和导航层级。
- **Code**（400，12px，1.55）：用于可核对的技术事实；页面专属高密度视图可在其 surface brief 内采用更小的代码字号。

**The Plain Chinese First Rule.** 标题和首层说明先写用户能理解的安全结果；协议名、策略编号与 syscall 名称作为证据层出现。

## Layout

桌面产品外壳使用固定 112px 深绿导航轨，主内容在浅矿物画布上滚动。页面标题区与主体内容共享居中容器：常规产品面板最大宽度约 1480px，证据密集页面可以在自身 surface brief 中扩展到 1720–1760px。共享页面边距使用响应式 18–44px 范围，内部节奏遵循 8、16、24、32px 的间距标尺。

布局优先保证安全状态、当前任务和首要操作进入首屏，然后让用户下钻。常规面板使用清晰的网格和 16–24px 间距；列表、表格和证据行可更紧凑，但必须保留可扫描的表头、状态与选中反馈。不要把某一路由的三栏、六阶段或时间密度结构复制为默认页面骨架。

在 760px 及以下，导航轨变为 68px 的六项底部导航；共享触控操作在紧凑视图中提高到至少 44px。工作台侧栏在 1039px 以下进入抽屉，证据检查器在 1439px 以下进入覆盖层。具体页面如何折叠列、隐藏次要字段或改为单列，由其 surface brief 决定，同时不得产生页面级横向溢出。

## Elevation & Depth

系统以色调层次和一像素边线为主，阴影为辅。普通面板、列表和工具栏保持平面；只有浮动通知、抽屉/对话框以及少数需要从画布上抬起的保护对象使用阴影。

### Shadow Vocabulary

- **Floating**（`0 14px 34px rgba(18, 48, 42, .14)`）：用于浮动通知和临时悬置的控制。
- **Dialog**（`0 28px 72px rgba(18, 42, 37, .22)`）：用于需要明确模态层级的审批、阻断与输入对话框。

**The Flat-by-Default Rule.** 先用画布、面板、柔和面和边线表达结构；只有真正离开文档流或必须压住背景的对象才获得阴影。

## Shapes

基础形态是克制的软矩形：8px 用于按钮、字段和紧凑元素，12px 用于卡片与内嵌分组，16px 用于主要面板和对话框。状态 pill 使用连续圆角（999px），状态点和步骤编号使用圆形。容器以一像素描边为主，避免厚边框与夸张圆角争夺证据内容的注意力。

产品导航项使用其既有 14px 组件圆角，图标容器常比外层小一档；这些组件级形态不新增为通用圆角档位。裁切只服务于面板边界、虚拟化列表或代码溢出，不隐藏关键状态和恢复操作。

## Components

### Buttons

- **Shape:** 紧凑软矩形（8px），桌面默认高度 36px、水平内边距 14px；紧凑移动视图中的共享按钮至少 44px 高。
- **Primary:** 行动青绿底、白字，用于推进任务或确认明确操作；同一局部区域通常只有一个首要按钮。
- **Secondary:** 白色面板底、强边线和深墨文字，用于查看、返回或低承诺操作。
- **Hover / Focus / Active:** hover 只加深色调或柔和底色；`:focus-visible` 使用 3px 青绿焦点环与 2px 外偏移；active 下移 1px。禁用态保留文案并降低不透明度。

### Inputs / Fields

- **Style:** 白底、一像素安静边线、8px 圆角；常规搜索字段高 40px，内容使用 Control 字级。
- **Focus:** 容器边线转为行动青绿，并出现 3px 低透明青绿外环；输入本体不重复绘制边框。
- **Error / Disabled:** 错误必须有文字说明；禁用态保持可辨标签和上下文，不仅降低颜色。

### Chips

- **Style:** 24px 高的连续圆角标签，以“深语义字色 + 同语义柔和底色”组成；中性、已证实、待复核和已阻断使用同一几何。
- **State:** pill 内始终写出状态；连接类状态可加圆点，风险类状态可加图标，但两者都不能代替文字。

### Cards / Containers

- **Corner Style:** 活动卡片使用 12px，主要产品面板使用 16px。
- **Background:** 主要内容为白色，内嵌摘要或次级分组使用柔和矿物面。
- **Shadow Strategy:** 默认无阴影；通过一像素边线、底色和间距分层。
- **Internal Padding:** 活动卡片通常 16px，主要产品面板通常 20–22px。

### Navigation

桌面导航是 112px 深绿纵向轨道，品牌、六个明确目的地和本地连接状态保持固定层级。默认项使用柔和灰绿色文字，hover 提亮并加深底色，active 同时使用边线、深色选中面和高对比文字；移动端在 760px 以下切换为 68px 底部导航，并保留同样的六个目的地与 `aria-current`。

### Activity / Evidence Card

活动卡片把图标、普通中文标题、时间、显式状态、可选安全摘要和“查看详情/依据”动作保持在一个边界内。hover 只加强边线，选中态使用行动青绿边线与柔和底色；卡片本身可键盘聚焦，并响应 Enter 或 Space。

### Notices / Boundaries

通知使用浅色语义面、一像素语义边线、清晰标题和恢复动作。证据缺口、不可用和本地取证边界应保留在内容流中，不以 toast 自动消失；浮动通知只用于短暂的操作反馈。

### Dialogs

审批、阻断和用户输入对话框使用 16px 圆角白色面板与 Dialog 阴影，标题和操作区可在长内容中保持可见。危险动作使用红色语义按钮并写明后果；Escape、键盘焦点与背景遮罩必须工作。

**The Evidence on Demand Rule.** 首层组件给出安全结果、对象、原因和恢复动作；原始命令、路径、参数与事件正文通过明确的查看操作展开。

## Do's and Don'ts

### Do:

- Do 先展示安全状态、受影响动作、原因与可恢复路径，再提供协议或原始证据。
- Do 使用 IBM Plex Sans SC、8px 间距节奏、8/12/16px 基础圆角和一像素矿物边线维持一致性。
- Do 让安全状态同时依靠文字、图标或结构表达，并保留清晰的键盘焦点。
- Do 对动态效果提供 reduced-motion 路径，并让移动端主要操作达到至少 44px。
- Do 如实标注本地、单用户、可证明与不可证明的边界。

### Don't:

- Don't 把颜色作为安全、待复核、阻断、断开或不可用状态的唯一线索。
- Don't 用企业控制台、云端规模、多用户协作或客户成果的视觉与文案暗示扩张当前产品事实。
- Don't 把系统调用台的密度、进程编排或调查回放的阶段链升级为所有页面都必须遵守的全局构图。
- Don't 用装饰性渐变、厚重阴影、超大圆角或泛滥卡片覆盖安静的证据层级。
- Don't 暗示可读取隐藏推理内容；技术细节必须来自真实可用的本地证据。
