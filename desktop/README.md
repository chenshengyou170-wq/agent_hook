# 灵眸 Agent 安全中心桌面版

桌面版把现有 React 工作台、`codexscope monitor` 和本机工作台服务收进同一个应用。用户不再需要记两条终端命令：选择工作区后，应用会自动开启文件审计、系统审计和 `enforce` 强制策略，随后进入安全总览。

当前交付目标是 Linux x64（Ubuntu/Debian 系）。后端已经随安装包内置；用户机器仍需安装并登录 Codex，因为模型会话继续使用 Codex 自己的本机身份和 provider 配置。

## 用户使用

安装 `.deb`：

```bash
sudo apt install ./lingmou-agent-security_0.1.0_amd64.deb
```

也可以解压 ZIP，直接运行其中的 `lingmou-agent-security`。

首次启动：

1. 确认终端中 `codex login status` 正常；
2. 打开“灵眸 Agent 安全中心”，选择要保护的工作区；
3. 等待三步启动完成，应用会自动进入“安全总览”；
4. 在“Agent 工作台”提交任务，在“Harness”查看安全的内部遥测，在“系统调用”查看已降噪的行为轨迹，在“策略中心”查看当前 52 条分组策略（43 条通用/业务策略 + 9 条 WorkBuddy 策略）；
5. 关闭应用或选择“结束保护并退出”，灵眸会先结束工作台，再向自己启动的 monitor 发送 `SIGINT`，等待最终报告收尾。

如果 monitor 已经由终端启动，可在启动页选择“连接已在运行的 monitor”。应用不会接管或结束这个外部 monitor；同一时刻只能有一个工作台前端连接它。

## 开发与打包

准备依赖：

```bash
uv sync --extra test --extra desktop
cd web && npm install
cd ../desktop && npm install
```

从源码运行桌面壳：

```bash
cd desktop
npm start
```

生成带自包含 Python 后端的 `.deb` 和 ZIP：

```bash
cd desktop
npm run make
```

产物位于：

```text
desktop/out/make/deb/x64/lingmou-agent-security_0.1.0_amd64.deb
desktop/out/make/zip/linux/x64/灵眸 Agent 安全中心-linux-x64-0.1.0.zip
```

只重建桌面壳时可用 `npm run make:shell`；它要求 `desktop/dist/backend/lingmou-backend` 已存在。

开发环境可用以下变量覆盖可执行文件：

```text
LINGMOU_CODEXSCOPE_BIN=/absolute/path/to/codexscope
LINGMOU_CODEX_BIN=/absolute/path/to/codex
```

## 进程与安全边界

```text
Electron 主进程
  ├─ lingmou-backend monitor（应用拥有时才负责收尾）
  ├─ lingmou-backend workbench（随机 loopback 端口）
  └─ 两个受限渲染页面
       ├─ 本地启动页：仅暴露选择目录、开始、连接、退出
       └─ React 工作台：无 Node 或 Electron API
```

- 两个渲染页面都启用 `contextIsolation`、sandbox 和 `webSecurity`，禁用 Node 集成、新窗口、下载与权限申请；
- 启动页使用固定 CSP，并通过窄化的 preload bridge 调用主进程；工作台只允许导航到启动时分配的 loopback origin；
- Python sidecar 只打包灵眸运行、策略和工作台所需模块，不包含多模态或隐藏 Token 调研模块；
- 策略判断仍发生在真实执行前审批门。界面提示或风险预测不会冒充已阻断；
- 应用日志位于 Electron 的用户日志目录下，文件名为 `lingmou-desktop.log`。凭据在灵眸数据路径中仍遵守既有脱敏规则。

## 验证

```bash
cd web && npm test && npm run build
cd ../desktop && npm test
cd .. && .venv/bin/pytest -q \
  tests/test_workbench.py \
  tests/test_security_policy.py \
  tests/test_business_policy.py
```

冻结后端还应单独验证 `lingmou-backend --help`，并用隔离的运行目录启动 monitor 与 workbench，检查 `/api/v1/state` 和 `/api/v1/policies`。这属于本地集成验收；只有真实提交模型任务并验证动作、阻断和 OS 旁证，才能记为真实上游验收。

## 当前限制

- 当前只生成 Linux x64 包，尚未为 Windows 或 macOS 构建、签名和验收；
- Codex CLI 及其登录态不是安装包的一部分；
- 当前为本机单用户应用，不支持远程控制台、多用户权限或云端设备管理；
- `enforce` 只能在 Codex 发出真实审批请求的操作上做执行前决定。
