# Python/C 运行时函数追踪

CodexScope 的 app-server 事件说明 Codex 发起了什么动作，生命周期 Hook 说明工具边界何时被触发，运行时函数追踪则回答另一个问题：**目标程序实际进入和退出了哪些项目函数，它们在同一线程中形成了怎样的调用关系。**

这三类数据是相互补充的独立证据，不应混为一谈。

| 证据源 | 能直接观察到什么 | 不能据此证明什么 |
| --- | --- | --- |
| app-server | turn、item、命令、文件修改、MCP 等 Codex 动作 | 命令内部究竟执行了哪些函数 |
| lifecycle Hook | `PreToolUse`、`PostToolUse`、审批等策略边界 | 被测程序内部的真实调用栈 |
| runtime trace | Python/C/C++ 项目函数的 activation enter/exit 和最近已追踪父调用 | 函数业务成功、参数/返回值，或不可绕过的系统级事实 |

运行时追踪默认关闭，必须通过 `--function-trace` 显式启用。当前阶段已经完成采集、enter/exit 配对、C/C++ 离线符号化、调用栈和 provenance 建图；`timeline.html` 会按 backend、进程实例和线程展示调用链及其命令关联。高频 activation 使用有覆盖面的代表性采样，页面同时标明总量、展示量和采样省略量。运行时调用仍不参与 `codexscope compare` 的语义对齐。

## 1. 使用前提

- CodexScope 需要 Python 3.11 或更新版本，目标 Python 后端支持 CPython 3.11+。
- Codex CLI 必须已经安装并完成认证。runner 给 Codex 的目标 sandbox 设置 `networkAccess=false`，测试依赖应在开始采集前准备好。
- `--repo` 必须是 Git worktree 根目录，并且开始采集时 `git status --short` 为空。
- `--out` 必须位于被观察仓库之外，并且是尚不存在或内容为空的目录。
- 运行时接收器需要支持 `recvmsg` 的 Unix-domain datagram socket。当前 native 后端测试范围是动态链接的 Linux/ELF、GCC/Clang；处理时还要求 `addr2line` 可从 `PATH` 找到。fully static ELF 不受支持。
- lifecycle Hook 不是函数追踪的前置条件。只想看真实函数进入/退出时，可以不配置 lifecycle Hook。

先确认安装和工作区：

```bash
codexscope --help
codex --version
git -C /absolute/path/to/worktree status --short
```

最后一条命令应当没有输出。推荐使用一次性的 clean clone 或 `git worktree`，不要直接观察包含未提交工作的主目录。

## 2. 五分钟跑通 Python 追踪

Python 后端不需要改目标源码。下面的 run 会让 Codex 执行提示词，并追踪该 turn 期间启动的、继承运行时环境的 CPython 子进程：

```bash
codexscope run \
  --repo /absolute/path/to/clean/worktree \
  --prompt "Run the parser reproducer and the relevant Python test." \
  --out /private/runs/python-trace-001 \
  --function-trace python \
  --function-max-calls 50000
```

注意以下几点：

- 提示词必须真的让 Codex 启动 Python 程序或测试；只阅读、编辑 Python 文件不会产生函数 activation。
- `--function-max-calls` 是**每个进程**最多开始记录的 activation 数，不是整个 run 的总数。
- `codexscope run` 成功或已有 app-server raw 数据时，会自动执行 `process`，因此通常不需要紧接着再运行 `codexscope process`。
- 命令最后打印的 `timeline.html` 包含动作、Hook、运行时函数调用链和系统调用分区。页面适合交互诊断；无采样的完整 canonical 函数数据仍应从下文列出的 JSON 产物读取。

第一次验收最好使用仓库里一个已提交的、必然调用两层项目函数的小脚本。可以复用已有脚本，也可以先在另一个开发 worktree 中加入并提交下面的文件，再对 clean worktree 采集：

```python
# trace_smoke.py
def inner():
    return 1


def outer():
    return inner()


if __name__ == "__main__":
    print(outer())
```

对应提示词使用明确、可验收的动作，例如：

```text
Execute `python3 trace_smoke.py` exactly once. Do not edit any files.
```

这样预期至少能在 canonical events 中看到 `outer` 和 `inner`。如果 Codex 没有真正执行该命令，run 本身仍可能完成，但函数调用数会是 0；这表示“没有观察到目标 frame”，不是 tracer 已经通过验收。

快速确认是否采集成功：

```bash
python3 - /private/runs/python-trace-001 <<'PY'
import json
import sys
from pathlib import Path

run = Path(sys.argv[1])
summary = json.loads((run / "summary.json").read_text())
normalization = json.loads((run / "normalization_summary.json").read_text())
trace = normalization["function_trace"]

print("runtime calls:", summary["runtime_function_calls"])
print("paired calls:", summary["runtime_function_calls"] - summary["runtime_incomplete_calls"])
print("unique functions:", summary["unique_executed_functions"])
print("runtime processes:", summary["runtime_processes"])
print("incomplete calls:", trace["incomplete_calls"])
print("languages:", trace["languages"])
print("sender drops:", trace["sender_reported_dropped_records"])
PY
```

`runtime calls` 大于 0 表示已经得到 canonical activation；只有 `paired calls` 或事件中的 `status=completed` 才表示 enter/exit 配对完成。`runtime processes`/`runtime threads` 只统计至少形成一个 canonical `function_call` 的进程和线程，所有 raw process instance 数应查看 `normalization_summary.json.function_trace.processes_observed`。

### Python 后端如何注入

runner 仅在 `--function-trace python` 或 `all` 时，把 CodexScope 自带的私有 bootstrap 目录放到子进程 `PYTHONPATH` 前部。正常启动的 CPython 会加载其中的 `sitecustomize.py`，后者在确认当前没有其他 profiler 后安装：

```python
sys.setprofile(callback)
threading.setprofile(callback)
```

callback 只处理 repo realpath 内 Python code object 的 `call` 和 `return`，并排除 `.git`、`.venv`、`venv`、`node_modules`、`__pycache__` 以及 tracer 自身。它只发送：

- repo-relative path、`co_qualname`、`co_firstlineno` 和 code kind；
- process instance、PID/PPID、native thread ID；
- activation ID、parent activation ID；
- monotonic/wall-clock enter 与 exit 时间。

它不会记录参数、局部变量、返回值、异常对象、异常文本或 traceback。

Python 采集范围可以按下面的规则判断：

| 场景 | 是否记录 |
| --- | --- |
| `co_filename` realpath 位于 `--repo` 内的项目 frame | 记录 |
| worktree 源码或指向 worktree 的 editable install | 记录 |
| stdlib、普通 `site-packages` 安装副本、repo 外依赖 | 不记录 |
| repo 内 `.venv`、`venv`、`.git`、`node_modules`、`__pycache__` | 不记录 |
| symlink 最终指向 repo 外的源码 | 不记录 |
| `python -c`、stdin、`exec(..., '<string>')` 的伪文件顶层 frame | 不记录；它们调用的 repo 内真实源码函数仍可记录 |
| Python profiler 的 `c_call`/`c_return`，builtin 或普通 native extension | 不记录 |

因此，Python 调到 C 并不意味着 `--function-trace python` 会产生 C 调用。native extension 或 C/C++ 库只有在相应 translation unit 重新插桩、链接 runtime、且模块位于 repo 内时，才会通过 `c`/`all` 后端出现。若项目导入路径可疑，可让同一个 run 先执行：

```bash
python3 -c 'import your_package; print(your_package.__file__)'
```

打印路径应落在 `--repo` realpath 内；普通 wheel 的 `site-packages` 副本会被过滤。首次验证可使用 worktree import 或提前准备好的 editable install。

每个线程维护单独的 tracked-frame 栈。parent 表示最近的“已追踪项目 frame”，中间可能经过标准库、第三方库或其他被过滤的 frame，所以它不一定是 CPython 的直接 `f_back`。递归调用会得到不同 activation ID。bootstrap 和 fork 子进程会生成新的 generation nonce，并重置 socket、计数器和线程栈，避免 fork/exec 或 PID 复用造成 ID 冲突。

### Python 语义和绕过条件

`sys.setprofile` 对 Python frame 提供 `call`/`return`，但没有 Python `exception` 事件。异常展开也可能表现为 `return(arg=None)`，无法与正常 `return None` 区分。因此：

- raw `frame_exit` 只表示 frame 离开；
- canonical `status=completed` 只表示 enter/exit 配对完成，不表示业务成功；
- `payload.outcome` 固定为 `unknown`；
- generator/coroutine 的 resume/yield 可能形成多段 activation，当前不重建跨 `yield` 或 `await` 的逻辑生命周期。

以下情况会绕过或削弱追踪：

- `python -S` 不加载 `site`，`-E` 忽略 `PYTHONPATH`，`-I` 使用隔离模式；
- 命令使用 `env -i`、显式清空继承环境，或在容器、SSH、远端机器中运行而无法连接本地 socket；
- 另一个 `sitecustomize.py` 抢先加载，且 bootstrap 的 best-effort 链接没有生效；
- coverage、debugger、目标代码或安全策略拒绝或替换 `sys.setprofile`；
- 启动时 `sys` 或 `threading` 已存在 profiler；CodexScope 会完整让行，不做不安全的 callback 串接；
- 启动前已有线程、直接由 `_thread` 或 native extension 创建且没有继承 threading profiler 的线程；
- 进程被强杀、调用 `os._exit`、超过限额或 Unix socket 出现 backpressure。

追踪后端采用 fail-open：安装或 callback 出错时会卸载仍属于自己的 profiler、关闭 transport，并尽量只报告异常类型，不应修改目标 stdout/stderr、返回值或退出码。

## 3. 从零接入 C/C++ 追踪

C/C++ 后端依赖编译器插入对以下两个 callback 的调用：

```c
__cyg_profile_func_enter(this_fn, call_site);
__cyg_profile_func_exit(this_fn, call_site);
```

`--function-trace c` **只启动接收器并注入运行时环境**，不会修改 `CFLAGS`、`CXXFLAGS`、`LDFLAGS`，也不会设置 `LD_PRELOAD`。想观察的 translation unit 必须显式使用 `-finstrument-functions` 重新编译，并链接 CodexScope runtime。

当前依赖 `dladdr` 定位函数所属模块，因此 executable/DSO 必须是动态链接的 Linux ELF。fully static ELF 即使链接 runtime，通常也只会产生 `process_start/process_end`，不会产生 frame 记录。

### 3.1 导出 runtime

```bash
codexscope runtime-c-files --out /private/build/codexscope-runtime-v1
```

命令会导出：

```text
codexscope_function_trace.c
codexscope_function_trace.h
```

它不会覆盖已存在的同名文件；需要升级或重新导出时，请换一个新目录，或由你自己先审阅并处理旧副本。

### 3.2 最小手工编译示例

先用 C 编译器单独编译 runtime，且不要给这个 translation unit 添加 `-finstrument-functions`：

```bash
cc -std=c11 -O2 -fPIC \
  -c /private/build/codexscope-runtime-v1/codexscope_function_trace.c \
  -o /private/build/codexscope-runtime-v1/codexscope_function_trace.o
```

再编译所有希望观察的目标代码并链接 runtime：

```bash
mkdir -p /absolute/path/to/worktree/build

cc -g -O0 -fno-inline -finstrument-functions \
  -c /absolute/path/to/worktree/src/main.c \
  -o /absolute/path/to/worktree/build/main.o

cc /absolute/path/to/worktree/build/main.o \
  /private/build/codexscope-runtime-v1/codexscope_function_trace.o \
  -ldl -pthread \
  -o /absolute/path/to/worktree/build/app
```

C++ 目标仍使用 C 编译器构建 runtime，再用 C++ linker 完成链接：

```bash
c++ -g -O0 -fno-inline -finstrument-functions \
  /absolute/path/to/worktree/src/main.cpp \
  /private/build/codexscope-runtime-v1/codexscope_function_trace.o \
  -ldl -pthread \
  -o /absolute/path/to/worktree/build/app
```

`build/` 应当已经在 `.gitignore` 中，使预构建产物不破坏 clean-worktree 检查；但 executable 和希望符号化的 DSO 必须位于 `--repo` realpath 内。runtime 会忽略 repo 外模块的函数。

`-g` 用于得到函数名和源码行；`-O0 -fno-inline` 不是硬性要求，但更适合第一次验证。优化和内联会改变可见 activation。GCC 可用 `-finstrument-functions-exclude-file-list` 降噪；Clang 可优先评估 `-finstrument-functions-after-inlining`。

如果 executable 和多个 instrumented DSO 需要共享一棵跨模块调用栈，应只加载一份 shared runtime。例如，runtime 本身仍不加 instrumentation：

```bash
cc -std=c11 -O2 -fPIC -shared \
  /private/build/codexscope-runtime-v1/codexscope_function_trace.c \
  -ldl -pthread \
  -o /absolute/path/to/worktree/build/libcodexscope_ftrace.so

cc -g -O0 -fno-inline -finstrument-functions \
  /absolute/path/to/worktree/src/main.c \
  -L/absolute/path/to/worktree/build \
  -Wl,-rpath,'$ORIGIN' -lcodexscope_ftrace \
  -o /absolute/path/to/worktree/build/app
```

instrumented DSO 也链接同一 `libcodexscope_ftrace.so`。实际项目应按 executable/DSO 的相对布局配置 RPATH；`$ORIGIN` 示例只适用于它们和 runtime 位于同一目录的情况。

### 3.3 Make 接入示例

关键是只给目标 object 加插桩选项，不要把它全局施加到 runtime object：

```make
FTRACE_DIR := /private/build/codexscope-runtime-v1
FTRACE_OBJ := build/codexscope_function_trace.o
APP_OBJ := build/main.o

build:
	mkdir -p $@

$(FTRACE_OBJ): $(FTRACE_DIR)/codexscope_function_trace.c \
               $(FTRACE_DIR)/codexscope_function_trace.h | build
	$(CC) -std=c11 -O2 -fPIC -I$(FTRACE_DIR) -c $< -o $@

$(APP_OBJ): src/main.c | build
	$(CC) $(CPPFLAGS) $(CFLAGS) -g -finstrument-functions -c $< -o $@

build/app: $(APP_OBJ) $(FTRACE_OBJ)
	$(CC) $^ $(LDFLAGS) -ldl -pthread -o $@
```

如果项目有多个 C/C++ object，每个希望观察的 object 都要使用插桩选项。

### 3.4 CMake 接入示例

下面给出 executable 和 instrumented DSO 共用一份 shared runtime 的完整骨架。项目必须启用 C 语言来编译 runtime，并确认目标编译器支持 instrumentation：

```cmake
cmake_minimum_required(VERSION 3.20)
project(example LANGUAGES C CXX)

if(NOT UNIX OR
   NOT CMAKE_C_COMPILER_ID MATCHES "GNU|Clang" OR
   NOT CMAKE_CXX_COMPILER_ID MATCHES "GNU|Clang")
  message(FATAL_ERROR "CodexScope runtime example requires Unix GCC/Clang")
endif()

find_package(Threads REQUIRED)

add_library(codexscope_ftrace SHARED
  /private/build/codexscope-runtime-v1/codexscope_function_trace.c
)
target_compile_features(codexscope_ftrace PRIVATE c_std_11)
set_target_properties(codexscope_ftrace PROPERTIES POSITION_INDEPENDENT_CODE ON)
target_link_libraries(codexscope_ftrace PRIVATE ${CMAKE_DL_LIBS} Threads::Threads)

add_library(my_plugin SHARED src/plugin.c)
add_executable(my_app src/main.cpp)

foreach(target my_plugin my_app)
  target_compile_options(${target} PRIVATE -g -finstrument-functions)
  target_link_libraries(${target} PRIVATE codexscope_ftrace)
  set_target_properties(${target} PROPERTIES BUILD_RPATH "$ORIGIN")
endforeach()

target_link_libraries(my_app PRIVATE my_plugin)
```

instrumentation 必须使用 `target_compile_options` 之类的 target-specific 配置；不要用全局 `CFLAGS` 或 `add_compile_options(-finstrument-functions)` 污染 runtime。每个 instrumented DSO 都应直接依赖同一 shared runtime，不能各自静态链接一份。示例假定 binary/DSO/runtime 输出在同一目录；其他布局需要调整 `BUILD_RPATH`。C++ 最终目标仍由 C++ linker 链接，runtime source 则作为 C 编译。

### 3.5 在 CodexScope run 中执行

完成构建接入并确认 worktree clean 后，让 Codex 在采集期间运行该程序或测试：

```bash
codexscope run \
  --repo /absolute/path/to/clean/worktree \
  --prompt "Run ./build/app with the reproducer input and inspect the result." \
  --out /private/runs/c-trace-001 \
  --function-trace c \
  --function-max-calls 50000
```

如果同一 run 既会启动 Python，也会运行已插桩的 native 程序：

```bash
codexscope run \
  --repo /absolute/path/to/clean/worktree \
  --prompt "Run the Python and native regression tests." \
  --out /private/runs/all-trace-001 \
  --function-trace all
```

`all` 只是同时启用 Python bootstrap 和 C 事件接收，不会自动替 native target 增加编译选项。如果 Codex 会在 turn 内重新构建，Make/CMake 配置本身必须已经保留 instrumentation 设置。run 结束后 socket 会关闭，因此不要指望在 `codexscope run` 返回之后再手工启动程序并继续写入同一个 trace。从目标启动到自动处理完成前，不要 rebuild、strip、删除或替换正在追踪的 executable/DSO；以后重新运行 `process` 也需要保留原始构建物。

### C callback 和符号化原理

runtime 的 callback/helper 都标记了 `no_instrument_function`，进入 callback 后设置 TLS 重入保护，并在退出时恢复目标程序的 `errno`。每个线程维护 activation 栈；递归调用使用独立 ID。只有 socket `send` 使用 `MSG_DONTWAIT`，socket backpressure 时直接计入 drop；callback 中的 `dladdr`、`realpath`、`stat`、时钟读取和 JSON 编码仍同步发生并会扰动目标时序。

C tracked stack 固定最多 1024 层，在常见 64-bit 构建中约占 32 KiB TLS/线程。更深的调用会被抑制，当前没有独立的 depth-overflow loss 计数。调用上限检查也发生在模块解析之后，所以降低 `--function-max-calls` 能限制输出规模，但不能封顶每次 compiler callback 的运行开销。

callback 通过 `dladdr` 获取函数所属模块、load base 和可能存在的动态符号，并记录模块的 device/inode/size/mtime。处理阶段调用 `addr2line`：

- non-PIE `ET_EXEC` 使用绝对 program counter；
- PIE/DSO `ET_DYN` 使用 `pc - load_bias` 的 module offset。

若没有 debug info，仍保留 `dladdr` symbol 或地址占位。处理时会用 path 的 device/inode/size/mtime 检查普通文件替换并在不匹配时标记 `runtime_module_identity_mismatch`，但这不是已加载映射的 build ID：若进程运行期间原子替换路径，旧 mapping 可能在 callback 中读到新路径的 stat，从而绕过这项检查。最可靠的做法仍是从执行开始到自动处理结束都冻结 binary/DSO，并在以后重跑 `process` 时保留原 artifact。

C callback 不是 async-signal-safe，因为它会调用 `dladdr`、`realpath`、`stat`、时钟和 socket API。异步 signal handler 及其可达函数应标记 `__attribute__((no_instrument_function))`，或用编译器 exclude 选项排除。`longjmp` 可能绕过 exit callback 并在 TLS 栈中留下 frame，不仅造成 incomplete，还可能让后续 activation 得到错误 parent 和 `CALLS` 边；要求精确栈时应排除可能发生非局部跳转的路径。

## 4. 采集和处理链路

一次启用函数追踪的 `codexscope run` 按下面的顺序工作：

```text
1. 校验 clean Git worktree，并在 repo 外创建私有 run 目录
2. 创建私有 Unix datagram socket 和唯一 raw/functions.jsonl writer
3. 向 app-server 子进程注入 socket、repo root、run ID 和限额环境
4. Python sitecustomize 或 C compiler callback 在目标进程内生成 enter/exit
5. 目标进程非阻塞发送 datagram；collector 校验、限流并追加 raw JSONL
6. app-server 退出后，runner 在固定 deadline 内排空并关闭 collector
7. normalizer 配对 activation、恢复最近父调用，并离线符号化 C/C++ 地址
8. 生成 canonical events、富化数据和 provenance graph
```

runner 管理下列内部环境变量，普通用户不需要手工设置：

| 变量 | 含义 |
| --- | --- |
| `CODEXSCOPE_FUNCTION_TRACE` | 当前启用的 `python`、`c` 语言列表 |
| `CODEXSCOPE_FUNCTION_SOCKET` | 本次 run 的临时 Unix socket |
| `CODEXSCOPE_FUNCTION_ROOT` | 允许记录和符号化的 repo realpath |
| `CODEXSCOPE_FUNCTION_RUN_ID` | 本次 run ID |
| `CODEXSCOPE_FUNCTION_MAX_CALLS` | 每进程 activation 上限 |
| `CODEXSCOPE_FUNCTION_TRACE_SUPPRESS` | `1` 时禁止 telemetry Python 自身被追踪 |

runner 会给目标环境显式设置 `CODEXSCOPE_FUNCTION_TRACE_SUPPRESS=0`。`codexscope hooks-example` 生成的 lifecycle hook 命令会局部覆盖为 `1`，避免 hook collector 自己污染目标调用数据。不要在启动 CodexScope 的 shell 中全局导出 `=1`；抑制必须只作用于 telemetry 命令，并且要在 Python 进程启动前设置。

## 5. 事件、调用栈与命令关联

### activation 不是静态函数

同一个函数每执行一次就产生一个 activation。递归、循环、多线程和多进程会产生不同的 `call_id`。canonical runtime event 的关键字段是：

```text
source=runtime
action_type=function_call
process_instance_id + runtime_thread_id
call_id + parent_call_id + caller_event_id
executed_functions=[FunctionRef(...)]
status=completed | incomplete
payload.outcome=unknown
```

具有有效 identity 的 enter/exit 按 `(process_instance_id, runtime_thread_id, activation_id)` 配对。schema 正确但 identity 缺失/非法的 raw frame 当前不会形成 canonical event：

- 两端都存在时，`status=completed`；
- enter 没有 exit 时，保留 `function_did_not_exit`；
- exit 没有 enter 时，保留 `function_exit_without_enter`；
- parent 唯一可解析时，`caller_event_id` 指向调用者 activation，并生成 `CALLS` 边；
- activation 到静态函数节点生成 `EXECUTES` 边。

这里的“调用栈”是同一 backend、同一进程实例、同一线程中由 parent pointer 组成的**最近已追踪 activation 链**，不是某一时刻的完整 stack snapshot。未插桩函数会被折叠，drop/limit 可能让链断开，跨线程关系不会被推断，`all` 也不会自动把 Python frame 与 native frame 拼成混合语言栈。

真实执行函数必须放在 `executed_functions`，不能放进 `affected_functions`。后者表示源码修改，会生成 `MODIFIES`，语义完全不同。

### 为什么不能按 PID 精确关联命令

app-server 的 `processId` 是 client-supplied、connection-scoped opaque handle，不是操作系统 PID。CodexScope 将它保存为 `process_handle`，绝不与 runtime `process_id` 比较。

runtime event 中只有 `process_id_verified=true` 时，`process_id` 才来自内核 Unix peer credential；否则 PID/PPID 也是 cooperative self-report，不能当成已验证进程身份。

当前只能做保守的时间关联：

- activation 严格包含在唯一 command 时间窗口内时，置信度为 `0.75`；
- 没有 strict 候选且只有一个 ±250 ms 扩展重叠窗口兼容时，置信度为 `0.60`；
- 候选 command 多于一个时，标记 `runtime_command_correlation_ambiguous`，不按“最近时间”猜测。

该关系写成非因果的 `CORRELATES_WITH`，不是 `TRIGGERS`。只有未来 app-server 提供可注入到目标进程的可信 item token，才可能升级为 exact association。

## 6. 产物在哪里

启用 runtime trace 后，重点关注这些文件：

| 文件 | 用途 |
| --- | --- |
| `raw/functions.jsonl` | collector 收到的原始 process/frame/control 记录；排错时使用 |
| `manifest.json` | 本次请求的 mode、语言、每进程/run 级数值上限和 trust 标记 |
| `function_trace_summary.json` | transport 接收统计、receiver error 和 observed loss；不重复配置上限 |
| `normalization_summary.json` | raw 解析、配对异常、进程结束、语言和命令关联统计 |
| `events.jsonl` | schema 1.2 canonical events，每行一个事件 |
| `enriched.json` | 富化后的完整事件数组，保留所有 `function_call` |
| `summary.json` | runtime 调用数、进程/线程数、唯一函数数等总览 |
| `provenance_graph.json` | 完整节点和 `CALLS`、`EXECUTES`、`CORRELATES_WITH` 等边 |
| `timeline.html` | 统一观测页；展示 runtime 调用链的代表性样本、完整聚合统计、命令关联与异常 |

`codexscope run` 已自动生成这些派生产物。修改了处理代码、移动了 raw trace，或只想从已有 raw 数据重建时再运行：

```bash
codexscope process --run-dir /private/runs/python-trace-001
```

该命令重建 `events.jsonl`、summary、`enriched.json`、graph 和 report，不会重新执行目标程序。

### 列出真实执行过的函数调用

```bash
python3 - /private/runs/python-trace-001 <<'PY'
import json
import sys
from pathlib import Path

events = Path(sys.argv[1], "events.jsonl")
with events.open() as stream:
    for line in stream:
        event = json.loads(line)
        if event.get("action_type") != "function_call":
            continue
        function = (event.get("executed_functions") or [{}])[0]
        label = "%s::%s" % (function.get("path"), function.get("name"))
        print(
            event.get("seq"),
            event.get("language"),
            event.get("status"),
            event.get("duration_ms"),
            label,
        )
PY
```

### 汇总唯一函数和调用次数

```bash
python3 - /private/runs/python-trace-001 <<'PY'
import json
import sys
from collections import Counter
from pathlib import Path

counts = Counter()
with Path(sys.argv[1], "events.jsonl").open() as stream:
    for line in stream:
        event = json.loads(line)
        if event.get("action_type") != "function_call":
            continue
        for function in event.get("executed_functions") or []:
            counts[(function.get("path"), function.get("name"), function.get("start_line"))] += 1

for (path, name, line), count in counts.most_common():
    print("%8d  %s:%s::%s" % (count, path, line, name))
PY
```

### 查看调用边和命令关联边

```bash
python3 - /private/runs/python-trace-001 <<'PY'
import json
import sys
from pathlib import Path

graph = json.loads(Path(sys.argv[1], "provenance_graph.json").read_text())
labels = {node["id"]: node.get("label", node["id"]) for node in graph["nodes"]}

for edge in graph["edges"]:
    if edge["type"] not in {"CALLS", "CORRELATES_WITH"}:
        continue
    if edge["type"] == "CORRELATES_WITH" and edge.get("correlation_kind") != "runtime_to_command_temporal":
        continue
    print(
        edge["type"],
        edge["confidence"],
        labels.get(edge["source"], edge["source"]),
        "->",
        labels.get(edge["target"], edge["target"]),
    )
PY
```

### 查看丢失和异常诊断

```bash
python3 - /private/runs/python-trace-001 <<'PY'
import json
import sys
from pathlib import Path

run = Path(sys.argv[1])
manifest = json.loads((run / "manifest.json").read_text())
transport = json.loads((run / "function_trace_summary.json").read_text())
normalization = json.loads((run / "normalization_summary.json").read_text())

print(json.dumps(manifest["function_trace"], indent=2))
print(json.dumps(transport, indent=2))
print(json.dumps(normalization["function_trace"], indent=2))

anomalies = []
with (run / "events.jsonl").open() as stream:
    for line in stream:
        event = json.loads(line)
        if event.get("action_type") == "function_call" and event.get("anomalies"):
            anomalies.append({
                "event_id": event.get("event_id"),
                "anomalies": event["anomalies"],
            })
print(json.dumps(anomalies, indent=2))
PY
```

## 7. 限额、性能和信任边界

`--function-max-calls` 合法范围是 1 到 10,000,000，默认每进程 100,000。当前 runner 还会设置：

- 整个 run 最多 `max(10000, min(2000000, N * 4))` 条 raw runtime 记录，其中 `N` 是每进程 activation 上限；
- 整个 run 最多 128 MiB raw runtime 数据；
- 单个 datagram 最多约 16 KiB；
- collector 关闭时采用固定 drain deadline，后台发送者不能无限拖住 run 结束。

一次完整 activation 通常至少有 enter 和 exit 两条 raw 记录，另有 process/control 记录。多进程总量可能先撞到 run 级上限。达到上限或 socket backpressure 时，保留已经收到的证据并报告 observed loss；socket send 不等待 collector，但目标仍同步承担 callback 本身的计算开销。

raw 限额不约束 `events.jsonl`、`enriched.json` 或 provenance graph 的大小。每个 activation 会展开成 canonical event、activation node、静态 function node 和多条边。调用密集项目建议第一次从 10,000 到 50,000 开始，确认覆盖和开销后再调大。

Python `sys.setprofile` 和 C 编译器逐函数 callback 都会带来明显开销，不能把 instrumented run 的绝对耗时直接当作未插桩性能基准，也不适合直接验证 timing-sensitive race。可以用较小限额、缩小测试范围、GCC exclude list 或只插桩关键 translation unit 控制数据量和部分成本。达到 activation 上限后 callback 仍然安装并会被调用，所以调低限额主要约束记录/处理规模，不能保证按比例消除运行时扰动。

### 信任模型

runner 在私有临时目录创建 mode `0700` 的 socket 目录和 mode `0600` 的 endpoint，并作为 `raw/functions.jsonl` 的唯一写者。Linux 上使用 `SO_PASSCRED` 获取内核提供的 sender PID，并尽量从 `/proc` 补充祖先信息。

这仍然是 cooperative instrumentation，不是防篡改审计：

- peer credentials 可以验证发送 PID，不能验证 payload 中的函数名、地址或调用栈；
- 同一权限域中的目标可以读取环境、关闭 profiler、丢弃或伪造事件；
- 后台孤儿进程在 collector 关闭后的执行不可见；
- sender 最后一次成功上报后继续丢包又被强杀时，尾部 drop 无法汇报。

所以 manifest 始终标记 `tamper_resistant=false`。`function_trace_summary.json` 中的 loss 计数只是 observed lower bound。没有 runtime event 只能解释为“没有观察到”，不能证明目标函数没有执行。

## 8. 常见问题

排查时可按四层证据逐步确认：

1. `manifest.json.function_trace.enabled=true` 只说明 collector 被请求启用；
2. raw 中出现 `process_start` 说明某个 backend 已连接，但不保证它执行了项目函数；
3. raw 中出现 `frame_enter` 才说明观察到了 repo 内项目 frame；
4. `events.jsonl` 出现 `action_type=function_call` 说明 raw 已经形成 canonical activation；再看 `status` 才能区分 completed 配对与 incomplete。

用标准库快速统计 raw record kind：

```bash
python3 - /private/runs/python-trace-001 <<'PY'
import json
import sys
from collections import Counter
from pathlib import Path

counts = Counter()
with Path(sys.argv[1], "raw", "functions.jsonl").open() as stream:
    for line in stream:
        counts[json.loads(line).get("kind")] += 1
print(*sorted(counts.items()), sep="\n")
PY
```

| 现象 | 优先检查 |
| --- | --- |
| 没有 `raw/functions.jsonl` | 是否忘了 `--function-trace`；`manifest.json` 中 `function_trace.enabled` 是否为 `true`；run 是否在 collector 启动前失败 |
| raw 文件存在但为空 | 提示词是否真的运行目标；子进程是否继承环境和本地 socket；是否用了容器、SSH、`env -i` |
| Python 只有 process 记录，没有 frame | 代码文件是否位于 repo realpath 内；是否在排除目录；是否用了 `-S/-E/-I`；是否已有 coverage/debugger profiler |
| C/C++ 完全没有 frame | target object 是否用 `-finstrument-functions` 重编译；runtime 是否参与链接；是否误用了 fully static ELF；binary/DSO 是否位于 repo 内；执行是否发生在 run 返回前 |
| 想验证 object 是否有 callback callsite | 运行 `objdump -dr build/main.o | rg '__cyg_profile_func_(enter|exit)'` |
| C 函数名是 `sub_...` 或没有源码行 | 添加 `-g`；安装并确认 `addr2line`；不要 strip；处理前不要替换 binary；确认模块位于 repo 内 |
| 大量 `incomplete` | 检查 crash、signal、强杀、`os._exit`、`longjmp`、限额、socket backpressure 和 sender drop |
| 函数没有关联到 command | 重叠 command 可能不唯一，或时间字段缺失；这是保守策略，不应手工把最近命令当成精确因果 |
| `timeline.html` 看不到函数 | 检查页面“函数调用链”分区的筛选条件，以及 `summary.json.runtime_function_calls` 是否大于 0；完整记录仍可查 `events.jsonl`、`enriched.json` 和 `provenance_graph.json` |
| 再次导出 C runtime 报 `FileExistsError` | 导出命令从不覆盖同名文件，请使用新目录 |

若 Python raw 为空，可让 Codex 在启用 trace 的同一 run 内执行下面的诊断命令，并从 app-server 命令输出检查实际解释器、`sitecustomize` 和 profiler：

```bash
python3 -c 'import sys, threading, sitecustomize; print(sys.implementation.name, sys.version); print(sitecustomize.__file__); print(sys.getprofile(), threading.getprofile())'
```

项目中更早加载的 `sitecustomize.py` 可能完全遮蔽 CodexScope bootstrap；目标代码也可能在启动后调用 `sys.setprofile`/`threading.setprofile` 替换它。当前“已有 profiler 时完整让行”本身还没有独立的 raw unavailable marker，所以它与“根本没有启动可追踪 Python”都可能表现为 raw 为空，需要结合上述命令和目标启动方式判断。`backend_error`、`limit_reached`、`stack_resync` 等控制记录目前应直接在 `raw/functions.jsonl` 中检查。

## 9. 开发者验证

```bash
python3.11 -m pytest -q tests/test_function_trace.py
python3.11 -m pytest -q
python3.11 -m compileall -q src tests

gcc -std=c11 -Wall -Wextra -Werror -fno-instrument-functions \
  -c src/codexscope/runtime/codexscope_function_trace.c \
  -o /tmp/codexscope_function_trace-gcc.o

# Clang：runtime translation unit 不添加 -finstrument-functions 即可。
clang -std=c11 -Wall -Wextra -Werror \
  -c src/codexscope/runtime/codexscope_function_trace.c \
  -o /tmp/codexscope_function_trace-clang.o
```

测试会启动真实 CPython 子进程，覆盖 fork/exec、既有 profiler、安装回滚和抑制变量；也会编译并运行真实 PIE/non-PIE C 程序，检查 enter/exit、嵌套调用、两类 ELF 地址符号化、callback 重入和 `errno` 保持。其余回归覆盖坏行隔离、有界关闭、保守命令关联，以及 graph 中 `EXECUTES/CALLS` 不会误变成 `MODIFIES`。
