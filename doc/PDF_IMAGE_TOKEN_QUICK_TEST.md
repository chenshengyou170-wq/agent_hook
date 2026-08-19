# PDF / 图片 Token 快速测试

## 测试文件

- PDF：`doc/report.pdf`（26 页，包含正文、表格和图示）
- 图片：`doc/architecture-image2/codexscope-token-lifecycle-image2-v2.png`

两条测试提示词必须分成两个 Turn 发送。每条完成后，先等待 Token 页面从
“实时估算”切换到“Provider 完成值”，再发送下一条。

## 终端 1：启动监控

```bash
cd /home/abc/zju/codexscope

.venv/bin/codexscope monitor \
  -C /home/abc/zju/codexscope \
  --once \
  --request-token-tap-upstream https://chatgpt.com/backend-api/codex
```

## 终端 2：启动 Token 网页

```bash
cd /home/abc/zju/codexscope

.venv/bin/codexscope status \
  --web \
  --frontend token \
  --host 127.0.0.1 \
  --port 8765 \
  --open-browser
```

页面地址：`http://127.0.0.1:8765/live`

## 终端 3：启动 Codex TUI

```bash
cd /home/abc/zju/codexscope

.venv/bin/codexscope attach
```

## PDF 测试提示词

```text
请只分析工作区中的 doc/report.pdf。必须实际读取这个 PDF：先用 pdfinfo 确认页数，
再用 pdftotext 提取并阅读正文；至少把包含图示的一页用 pdftoppm 渲染为图片后实际
查看。最后告诉我：文档标题、总页数、第 1 节对项目现状的核心判断，以及文档如何
区分“运行中 Token 估算”和“响应完成后的官方 Usage”。回答中标明依据页码。
```

预期现象：Token 页面出现“PDF / 图片分析任务 Token”卡片，模态显示 `PDF`；如果
Codex 按提示把页面渲染后通过图片工具查看，则会显示 `PDF + 图片`。运行中显示
“实时估算”，该 Turn 完成后显示“Provider 完成值”；“PDF / 图片输入贡献”会直接
显示本地计算出的正常数值，不需要预计算 API。

## 图片测试提示词

```text
请实际打开并查看工作区中的
doc/architecture-image2/codexscope-token-lifecycle-image2-v2.png，不要只读取文件名或
图片元数据。请按从左到右的顺序列出顶部 5 个状态、时间轴上的 7 个节点，并解释
Tool Context 中“本地工具输出 → 下一次输入”与 Slice 1、Slice 2 的关系。
```

预期现象：Token 页面出现“PDF / 图片分析任务 Token”卡片，模态显示 `图片`；运行中
显示“实时估算”，该 Turn 完成后显示“Provider 完成值”；图片输入贡献按实际尺寸与
当前模型的图片计数规则显示。
