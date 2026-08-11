# CodexScope 项目汇总报告构建说明

## 源码

- `report.tex`：当前 A4 项目汇总报告的完整 LaTeX 源码。
- `report_en.tex`：与当前能力边界同步的英文 LaTeX 报告。
- `build_technical_report.py`：读取固定 demo 证据并直接生成 ReportLab PDF 的独立版本。
- `assets/timeline_hooks.png`：实际 Hook 事件页面截图。
- `assets/timeline_commands.png`：实际命令与函数页面截图。

`report.tex` 使用 `\lstinputlisting` 从仓库源码按行读取代码，因此应从仓库根目录编译。中文 LaTeX、英文 LaTeX 与 ReportLab 是独立报告源；修改项目结论时需要同步检查三者。

## 当前报告口径

报告已按 CodexScope v0.5.0 在 2026-08-11 的工作树更新。Linux 上推荐的交互入口是：

```bash
# 终端 1
codexscope monitor -C /path/to/workspace --file-audit auto --os-audit auto

# 终端 2
codexscope attach
```

正文记录了透明 UDS WebSocket 网关、多轮与重连、TUI 审批透传、dirty/non-Git 基线、可选 inotify/strace，以及新的 Token 可观测闭环：Request Token Tap 本地输入估算，多模态 `responses/input_tokens` 预检，`full - text-only` 派生差分，已观察输出下界，p50/p90 累计区间，以及供应商报告完成 Usage 对账。

当前冻结验证为 `.venv/bin/python -m pytest -q` 得到 **290 passed, 3 skipped**（clean-index，25.77 秒），`compileall` 通过。三项 skip 是显式 opt-in 的 OpenAI Platform API-key PDF/image/audio 正式验收套件。环境没有 `OPENAI_API_KEY`，因此该 Platform 套件三种模态都是 `not_executed`；组合 readiness 中的 `real_provider_called=true` 来自另一路独立 ChatGPT Codex OAuth image smoke。该 smoke 真实生成成功（GPT-5.6-sol，Codex CLI 0.147.0，final input 18,693 / output 5），但 `/responses/input_tokens` unavailable，仅证明真实生成 + preflight fail-open，不证明多模态精确计数，也没有真实 full/text-only/delta。本地输入估算 18,719 比最终 input 高 26，因此输入本地值不是严格数学下界。smoke 脚本不打开凭证库，不导出或落盘 OAuth 凭据；relay 在进程内存中仍会接收并转发 Authorization header。PDF Mock 完整链证明 relay、并行预检、fail-open、差分、对账和不持久化符合预期协议；image/audio 目前只有模态检测/脱敏单测与外部 harness。可机读证据在 `evidence/openai_multimodal/`。

报告明确不把当前能力称为剩余 Token 预测：p50/p90 是“截至当前的累计消耗”估计，不是“未来还会生成多少”。供应商预检值与完成 Usage 是 provider-reported，不是独立计费审计。

## 依赖

推荐使用完整 TeX Live：

```text
texlive-xetex
texlive-lang-chinese
```

源码使用以下主要宏包：

```text
ctexart
fontspec
geometry
microtype
lmodern
booktabs
tabularx
longtable
listings
enumitem
tcolorbox
tikz
graphicx
fancyhdr
hyperref
```

默认字体：

```text
Noto Sans CJK SC
DejaVu Sans
DejaVu Sans Mono
```

如果本机字体名称不同，修改 `report.tex` 开头的三个字体宏即可：

```tex
\newcommand{\ReportCJKFont}{Noto Sans CJK SC}
\newcommand{\ReportLatinFont}{DejaVu Sans}
\newcommand{\ReportMonoFont}{DejaVu Sans Mono}
```

## 编译

项目完成情况、Token 证据层级、交互监控、运行时追踪和跨 run 比较已同步写入 `report.tex`、`report_en.tex` 与 `build_technical_report.py`。后者会从 `tests/fixtures/demo_run` 重新读取历史溯源 demo 数字，并生成中文 A4 PDF：

```bash
python3 -m pip install -e '.[report]'
python3 doc/build_technical_report.py
```

输出为 `doc/report.pdf`。如果需要可复现的 LaTeX 源码版本，则继续使用下面的 XeLaTeX 命令；两者都包含运行时后端的原理、用法和边界说明。

英文版不需要 CJK 字体，可直接用：

```bash
latexmk -pdf -interaction=nonstopmode -halt-on-error \
  -outdir=doc doc/report_en.tex
```

输出为 `doc/report_en.pdf`。

只检查报告生成器的 Python 语法，不生成 PDF：

```bash
python3 -m py_compile doc/build_technical_report.py
```

从仓库根目录执行：

```bash
latexmk -xelatex -interaction=nonstopmode -halt-on-error \
  -outdir=doc doc/report.tex
```

也可以直接执行两次 XeLaTeX：

```bash
xelatex -interaction=nonstopmode -halt-on-error \
  -output-directory=doc doc/report.tex
xelatex -interaction=nonstopmode -halt-on-error \
  -output-directory=doc doc/report.tex
```

如果在 `doc/` 目录内编译，需要把 `report.tex` 中的：

```tex
\def\RepoRoot{.}
```

改为：

```tex
\def\RepoRoot{..}
```

## 代码与图片路径

LaTeX 会读取以下仓库文件：

```text
config/hooks.toml.example
src/codexscope/hook_collector.py
src/codexscope/storage.py
src/codexscope/runner.py
src/codexscope/request_token_tap.py
src/codexscope/proxy_usage.py
src/codexscope/live_status.py
src/codexscope/templates/live_status.html
src/codexscope/normalize.py
src/codexscope/commands.py
src/codexscope/snapshots.py
src/codexscope/symbols.py
src/codexscope/render.py
doc/assets/timeline_hooks.png
doc/assets/timeline_commands.png
tests/test_pdf_token_prediction.py
tests/test_openai_multimodal_e2e.py
evidence/openai_multimodal/
```

## 版式检查

```bash
pdfinfo doc/report.pdf
pdffonts doc/report.pdf
pdftotext -layout doc/report.pdf -
pdftoppm -png -r 100 doc/report.pdf /tmp/codexscope-report-page
```

报告应为 A4、白底黑字；正文使用无衬线字体，代码使用等宽字体。
