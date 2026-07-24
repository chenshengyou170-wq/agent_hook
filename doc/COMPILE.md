# CodexScope 项目汇总报告构建说明

## 源码

- `report.tex`：当前 A4 项目汇总报告的完整 LaTeX 源码。
- `build_technical_report.py`：读取固定 demo 证据并直接生成 ReportLab PDF 的独立版本。
- `assets/timeline_hooks.png`：实际 Hook 事件页面截图。
- `assets/timeline_commands.png`：实际命令与函数页面截图。

`report.tex` 使用 `\lstinputlisting` 从仓库源码按行读取代码，因此应从仓库根目录编译。LaTeX 与 ReportLab 是两套独立报告源；修改项目结论时需要同步检查两份文件。

## 当前报告口径

报告已按 CodexScope v0.5.0 更新。Linux 上推荐的交互入口是：

```bash
# 终端 1
codexscope monitor -C /path/to/workspace --file-audit auto --os-audit auto

# 终端 2
codexscope attach
```

正文记录了透明 UDS WebSocket 网关、多轮与重连、正常 TUI 审批透传、Token 用量、dirty / non-Git 工作区基线，以及可选的 Linux inotify 路径观察和 strace 进程树审计。strace 提供 PID/TID、进程创建、文件访问和网络系统调用，但只覆盖 app-server 后代，不能当成整机审计。隐藏思维链没有受支持的采集接口；显式选项只能保留 app-server 已经暴露的 reasoning 事件。默认脱敏不代表 run 目录可以公开，raw 消息、系统路径、网络端点、命令输出和源码快照仍按敏感数据处理。

当前 PDF 冻结了 2026-07-21 的本机验证结果：176 passed / 9.77 秒。真实 Codex CLI 0.144.1 烟测验证了 UDS initialize、树外 inotify 路径、strace 进程树、网络端点和 HTML 链路；另一次启动确认 surfaced-reasoning 配置可被 app-server 接受。两次都没有调用模型，不代表完整模型 turn 已通过兼容测试。后续代码变化后应从同一次测试或 CI 运行重新填写确数。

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
booktabs
tabularx
longtable
listings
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

项目完成情况、交互监控、运行时追踪和跨 run 比较已经同时写入 `report.tex` 与报告生成器 `build_technical_report.py`。后者会从当前仓库的 `test/demo-run` 重新读取固定 demo 数字，并生成 A4 PDF：

```bash
python3 doc/build_technical_report.py
```

输出为 `doc/report.pdf`。如果需要可复现的 LaTeX 源码版本，则继续使用下面的 XeLaTeX 命令；两者都包含运行时后端的原理、用法和边界说明。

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
src/codexscope/normalize.py
src/codexscope/commands.py
src/codexscope/snapshots.py
src/codexscope/symbols.py
src/codexscope/render.py
doc/assets/timeline_hooks.png
doc/assets/timeline_commands.png
```

## 版式检查

```bash
pdfinfo doc/report.pdf
pdffonts doc/report.pdf
pdftotext -layout doc/report.pdf -
pdftoppm -png -r 100 doc/report.pdf /tmp/codexscope-report-page
```

报告应为 A4、白底黑字；正文使用无衬线字体，代码使用等宽字体。
