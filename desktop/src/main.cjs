const { app, BrowserWindow, Menu, dialog, ipcMain, session } = require("electron");
const { spawn } = require("node:child_process");
const { EventEmitter } = require("node:events");
const fs = require("node:fs");
const http = require("node:http");
const net = require("node:net");
const path = require("node:path");
const readline = require("node:readline");
const { fileURLToPath, pathToFileURL } = require("node:url");

app.enableSandbox();

const DESKTOP_ROOT = path.resolve(__dirname, "..");
const PROJECT_ROOT = path.resolve(DESKTOP_ROOT, "..");
const LAUNCHER_HTML = path.join(DESKTOP_ROOT, "ui", "index.html");
const LAUNCHER_URL = pathToFileURL(LAUNCHER_HTML).href;
const MAX_LOG_LINES = 80;

let launcherWindow = null;
let mainWindow = null;
let monitorHandle = null;
let workbenchHandle = null;
let workbenchUrl = null;
let starting = false;
let shutdownStarted = false;
let shutdownComplete = false;

let launcherState = {
  phase: "idle",
  title: "选择一个工作区开始保护",
  message: "灵眸会启动本地 Agent 监控、执行前策略门和安全工作台。",
  detail: "",
  lastWorkspace: null,
};

function appendLog(scope, message) {
  if (!app.isReady()) return;
  const line = `${new Date().toISOString()} [${scope}] ${String(message).replaceAll("\n", " ")}\n`;
  fs.appendFile(path.join(app.getPath("logs"), "lingmou-desktop.log"), line, () => {});
}

function safeLauncherState(next) {
  const allowedPhases = new Set(["idle", "starting", "ready", "error"]);
  return {
    phase: allowedPhases.has(next.phase) ? next.phase : "idle",
    title: String(next.title || "灵眸 Agent 安全中心").slice(0, 120),
    message: String(next.message || "").slice(0, 360),
    detail: String(next.detail || "").slice(0, 600),
    lastWorkspace: typeof next.lastWorkspace === "string" ? next.lastWorkspace.slice(0, 2_000) : null,
  };
}

function updateLauncher(next) {
  launcherState = safeLauncherState({ ...launcherState, ...next });
  if (launcherWindow && !launcherWindow.isDestroyed()) {
    launcherWindow.webContents.send("launcher:status", launcherState);
  }
}

function settingsPath() {
  return path.join(app.getPath("userData"), "settings.json");
}

function readSettings() {
  try {
    const value = JSON.parse(fs.readFileSync(settingsPath(), "utf8"));
    if (value && typeof value.lastWorkspace === "string" && value.lastWorkspace.length <= 2_000) {
      return { lastWorkspace: value.lastWorkspace };
    }
  } catch {
    // First launch or an invalid local preference file; start with no workspace.
  }
  return { lastWorkspace: null };
}

function saveLastWorkspace(workspace) {
  const target = settingsPath();
  fs.mkdirSync(path.dirname(target), { recursive: true, mode: 0o700 });
  const temporary = `${target}.tmp-${process.pid}`;
  fs.writeFileSync(temporary, `${JSON.stringify({ lastWorkspace: workspace }, null, 2)}\n`, { mode: 0o600 });
  fs.renameSync(temporary, target);
}

function executable(pathname) {
  try {
    fs.accessSync(pathname, fs.constants.X_OK);
    return pathname;
  } catch {
    return null;
  }
}

function executableOnPath(name) {
  const pathValue = process.env.PATH || "";
  for (const directory of pathValue.split(path.delimiter)) {
    if (!directory) continue;
    const candidate = executable(path.join(directory, name));
    if (candidate) return candidate;
  }
  return null;
}

function resolveBackendExecutable() {
  if (process.env.LINGMOU_CODEXSCOPE_BIN) return process.env.LINGMOU_CODEXSCOPE_BIN;

  const packaged = process.platform === "win32"
    ? path.join(process.resourcesPath, "lingmou-backend", "lingmou-backend.exe")
    : path.join(process.resourcesPath, "lingmou-backend", "lingmou-backend");
  if (app.isPackaged && executable(packaged)) return packaged;

  const development = process.platform === "win32"
    ? path.join(PROJECT_ROOT, ".venv", "Scripts", "codexscope.exe")
    : path.join(PROJECT_ROOT, ".venv", "bin", "codexscope");
  return executable(development) || "codexscope";
}

function resolveCodexExecutable() {
  if (process.env.LINGMOU_CODEX_BIN) return process.env.LINGMOU_CODEX_BIN;
  const binaryName = process.platform === "win32" ? "codex.exe" : "codex";
  const development = path.resolve(PROJECT_ROOT, "..", "codex", "codex-rs", "target", "debug", binaryName);
  const home = app.getPath("home");
  const commonLocations = process.platform === "win32"
    ? [path.join(home, "AppData", "Roaming", "npm", binaryName)]
    : [
        path.join(home, ".local", "bin", binaryName),
        path.join(home, ".npm-global", "bin", binaryName),
        path.join("/usr/local/bin", binaryName),
      ];
  return executable(development)
    || commonLocations.map(executable).find(Boolean)
    || executableOnPath(binaryName);
}

function spawnLogged(args, cwd, label) {
  const command = resolveBackendExecutable();
  appendLog(label, `spawn ${command} ${args.join(" ")}`);
  const child = spawn(command, args, {
    cwd,
    env: { ...process.env, PYTHONUNBUFFERED: "1", NO_COLOR: "1" },
    stdio: ["ignore", "pipe", "pipe"],
    windowsHide: true,
  });
  const emitter = new EventEmitter();
  const handle = { child, emitter, lines: [], exited: false, code: null, signal: null, label };

  const collect = (stream, channel) => {
    const reader = readline.createInterface({ input: stream });
    reader.on("line", (line) => {
      const value = String(line).slice(0, 4_000);
      handle.lines.push(value);
      if (handle.lines.length > MAX_LOG_LINES) handle.lines.splice(0, handle.lines.length - MAX_LOG_LINES);
      appendLog(`${label}:${channel}`, value);
      emitter.emit("line", value);
    });
  };
  collect(child.stdout, "out");
  collect(child.stderr, "err");
  child.on("error", (error) => {
    appendLog(label, `error ${error.message}`);
    emitter.emit("failure", error);
  });
  child.on("exit", (code, signal) => {
    handle.exited = true;
    handle.code = code;
    handle.signal = signal;
    appendLog(label, `exit code=${code} signal=${signal}`);
    emitter.emit("exit", code, signal);
  });
  return handle;
}

function processFailure(handle, fallback) {
  const useful = handle.lines
    .filter((line) => /cannot|error|failed|not found|unavailable|active|拒绝|失败/i.test(line))
    .slice(-3);
  return useful.length ? useful.join(" · ") : fallback;
}

function waitForLine(handle, fragment, timeoutMs) {
  if (handle.lines.some((line) => line.includes(fragment))) return Promise.resolve();
  return new Promise((resolve, reject) => {
    const timeout = setTimeout(() => finish(new Error(`等待 ${fragment} 超时`)), timeoutMs);
    const onLine = (line) => { if (line.includes(fragment)) finish(); };
    const onExit = () => finish(new Error(processFailure(handle, `${handle.label} 已提前退出`)));
    const onFailure = (error) => finish(error);
    const finish = (error) => {
      clearTimeout(timeout);
      handle.emitter.off("line", onLine);
      handle.emitter.off("exit", onExit);
      handle.emitter.off("failure", onFailure);
      if (error) reject(error); else resolve();
    };
    handle.emitter.on("line", onLine);
    handle.emitter.once("exit", onExit);
    handle.emitter.once("failure", onFailure);
  });
}

function reservePort() {
  return new Promise((resolve, reject) => {
    const server = net.createServer();
    server.unref();
    server.once("error", reject);
    server.listen(0, "127.0.0.1", () => {
      const address = server.address();
      const port = typeof address === "object" && address ? address.port : null;
      server.close((error) => {
        if (error) reject(error);
        else if (port === null) reject(new Error("无法分配本机工作台端口"));
        else resolve(port);
      });
    });
  });
}

function workbenchConnected(url) {
  return new Promise((resolve) => {
    const request = http.get(url, { timeout: 800 }, (response) => {
      let body = "";
      response.setEncoding("utf8");
      response.on("data", (chunk) => {
        if (body.length < 65_536) body += chunk;
      });
      response.on("end", () => {
        try {
          const state = JSON.parse(body);
          resolve(response.statusCode === 200 && state?.connected === true);
        } catch {
          resolve(false);
        }
      });
    });
    request.on("timeout", () => { request.destroy(); resolve(false); });
    request.on("error", () => resolve(false));
  });
}

async function waitForHttp(url, handle, timeoutMs) {
  const deadline = Date.now() + timeoutMs;
  while (Date.now() < deadline) {
    if (handle.exited) throw new Error(processFailure(handle, "工作台服务已提前退出"));
    if (await workbenchConnected(url)) return;
    await new Promise((resolve) => setTimeout(resolve, 180));
  }
  throw new Error("工作台服务未能连接 monitor");
}

function waitForExit(handle, timeoutMs) {
  if (!handle || handle.exited) return Promise.resolve(true);
  return new Promise((resolve) => {
    const timeout = setTimeout(() => finish(false), timeoutMs);
    const onExit = () => finish(true);
    const finish = (value) => {
      clearTimeout(timeout);
      handle.emitter.off("exit", onExit);
      resolve(value);
    };
    handle.emitter.once("exit", onExit);
  });
}

async function stopHandle(handle, signal, gracefulMs) {
  if (!handle || handle.exited) return;
  try { handle.child.kill(signal); } catch { return; }
  if (await waitForExit(handle, gracefulMs)) return;
  try { handle.child.kill("SIGTERM"); } catch { return; }
  if (await waitForExit(handle, 3_000)) return;
  try { handle.child.kill("SIGKILL"); } catch { /* Process already ended. */ }
  await waitForExit(handle, 1_000);
}

async function stopOwnedSession() {
  const currentWorkbench = workbenchHandle;
  const currentMonitor = monitorHandle;
  workbenchHandle = null;
  monitorHandle = null;
  workbenchUrl = null;
  await stopHandle(currentWorkbench, "SIGTERM", 3_000);
  await stopHandle(currentMonitor, "SIGINT", 18_000);
}

async function validateWorkspace(workspace) {
  const resolved = await fs.promises.realpath(workspace);
  const stat = await fs.promises.stat(resolved);
  if (!stat.isDirectory()) throw new Error("所选路径不是文件夹");
  return resolved;
}

async function startMonitor(workspace) {
  updateLauncher({
    phase: "starting",
    title: "正在启动 Agent 防护",
    message: "加载执行前阻断、文件审计和系统行为证据…",
    detail: "步骤 1 / 3 · 启动本地 monitor",
  });
  const args = [
    "monitor", "-C", workspace,
    "--file-audit", "auto",
    "--os-audit", "auto",
    "--os-audit-profile", "behavior",
    "--security-policy", "enforce",
  ];
  const codex = resolveCodexExecutable();
  if (codex) args.push("--codex-bin", codex);
  monitorHandle = spawnLogged(args, workspace, "monitor");
  await waitForLine(monitorHandle, "CodexScope interactive monitor is ready.", 60_000);
}

async function startWorkbench() {
  updateLauncher({
    phase: "starting",
    title: "防护已就绪",
    message: "正在连接 Agent 工作台和实时安全事件流…",
    detail: "步骤 2 / 3 · 启动本机工作台",
  });
  const port = await reservePort();
  workbenchUrl = `http://127.0.0.1:${port}/`;
  workbenchHandle = spawnLogged(
    ["workbench", "--host", "127.0.0.1", "--port", String(port)],
    PROJECT_ROOT,
    "workbench",
  );
  await waitForHttp(`${workbenchUrl}api/v1/state`, workbenchHandle, 25_000);
}

function configureRendererSecurity(window, allowedOrigin, allowedFileUrl = null) {
  window.webContents.setWindowOpenHandler(() => ({ action: "deny" }));
  window.webContents.on("will-navigate", (event, target) => {
    try {
      const url = new URL(target);
      if (allowedFileUrl && target === allowedFileUrl) return;
      if (allowedOrigin && url.origin === allowedOrigin) return;
    } catch {
      // Invalid navigation target is denied below.
    }
    event.preventDefault();
  });
  window.webContents.session.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  window.webContents.session.on("will-download", (event) => event.preventDefault());
}

function installApplicationMenu() {
  const navigate = (fragment) => {
    if (mainWindow && !mainWindow.isDestroyed() && workbenchUrl) {
      void mainWindow.loadURL(`${workbenchUrl}#/${fragment}`);
    }
  };
  const template = [
    {
      label: "灵眸",
      submenu: [
        { label: "安全总览", accelerator: "CmdOrCtrl+1", click: () => navigate("overview") },
        { label: "Agent 工作台", accelerator: "CmdOrCtrl+2", click: () => navigate("workbench") },
        { label: "系统调用", accelerator: "CmdOrCtrl+3", click: () => navigate("syscalls") },
        { label: "调查回放", accelerator: "CmdOrCtrl+4", click: () => navigate("investigations") },
        { label: "策略中心", accelerator: "CmdOrCtrl+5", click: () => navigate("policies") },
        { type: "separator" },
        { label: "结束保护并退出", accelerator: "CmdOrCtrl+Q", click: () => app.quit() },
      ],
    },
    {
      label: "视图",
      submenu: [
        { role: "reload", label: "重新载入" },
        { role: "togglefullscreen", label: "切换全屏" },
        ...(!app.isPackaged ? [{ role: "toggleDevTools", label: "开发者工具" }] : []),
      ],
    },
  ];
  Menu.setApplicationMenu(Menu.buildFromTemplate(template));
}

async function openWorkbenchWindow() {
  updateLauncher({
    phase: "ready",
    title: "Agent 防护已开启",
    message: "正在打开灵眸安全中心。",
    detail: "步骤 3 / 3 · 加载安全总览",
  });
  const target = workbenchUrl;
  if (!target) throw new Error("工作台地址不可用");
  const allowedOrigin = new URL(target).origin;
  const window = new BrowserWindow({
    title: "灵眸 Agent 安全中心",
    width: 1440,
    height: 900,
    minWidth: 1120,
    minHeight: 720,
    show: false,
    backgroundColor: "#f2f5f7",
    autoHideMenuBar: false,
    icon: path.join(DESKTOP_ROOT, "assets", "icon.png"),
    webPreferences: {
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      devTools: !app.isPackaged,
    },
  });
  configureRendererSecurity(window, allowedOrigin);
  mainWindow = window;
  window.once("ready-to-show", () => {
    if (launcherWindow && !launcherWindow.isDestroyed()) launcherWindow.destroy();
    launcherWindow = null;
    window.show();
  });
  window.on("closed", () => {
    if (mainWindow === window) mainWindow = null;
    if (!shutdownStarted) app.quit();
  });
  await window.loadURL(`${target}#/overview`);
  installApplicationMenu();
}

async function startProtectedWorkspace(workspace) {
  if (starting) return { ok: false, error: "启动正在进行中" };
  starting = true;
  try {
    const resolved = await validateWorkspace(workspace);
    await stopOwnedSession();
    await startMonitor(resolved);
    await startWorkbench();
    saveLastWorkspace(resolved);
    launcherState.lastWorkspace = resolved;
    await openWorkbenchWindow();
    return { ok: true };
  } catch (error) {
    appendLog("desktop", error?.stack || error);
    await stopOwnedSession();
    const message = error instanceof Error ? error.message : String(error);
    updateLauncher({
      phase: "error",
      title: "未能启动 Agent 防护",
      message,
      detail: "请确认 Codex 已安装并登录，或查看桌面应用日志后重试。",
    });
    return { ok: false, error: message };
  } finally {
    starting = false;
  }
}

async function connectExistingMonitor() {
  if (starting) return { ok: false, error: "启动正在进行中" };
  starting = true;
  try {
    await stopHandle(workbenchHandle, "SIGTERM", 3_000);
    workbenchHandle = null;
    updateLauncher({
      phase: "starting",
      title: "正在连接现有监控",
      message: "不会启动或接管另一个 monitor。",
      detail: "正在建立本机工作台连接…",
    });
    await startWorkbench();
    await openWorkbenchWindow();
    return { ok: true };
  } catch (error) {
    await stopHandle(workbenchHandle, "SIGTERM", 2_000);
    workbenchHandle = null;
    const message = error instanceof Error ? error.message : String(error);
    updateLauncher({
      phase: "error",
      title: "没有可连接的监控",
      message,
      detail: "可以选择一个工作区，让桌面应用直接启动完整保护。",
    });
    return { ok: false, error: message };
  } finally {
    starting = false;
  }
}

function launcherSenderAllowed(event) {
  try {
    return path.normalize(fileURLToPath(event.senderFrame.url)) === path.normalize(LAUNCHER_HTML);
  } catch {
    return false;
  }
}

function requireLauncherSender(event) {
  if (!launcherSenderAllowed(event)) throw new Error("launcher IPC refused");
}

function registerLauncherIpc() {
  ipcMain.handle("launcher:get-state", (event) => {
    requireLauncherSender(event);
    return launcherState;
  });
  ipcMain.handle("launcher:choose-and-start", async (event) => {
    requireLauncherSender(event);
    const result = await dialog.showOpenDialog(launcherWindow, {
      title: "选择要保护的 Agent 工作区",
      buttonLabel: "保护此工作区",
      properties: ["openDirectory"],
    });
    if (result.canceled || !result.filePaths[0]) return { ok: false, canceled: true };
    return startProtectedWorkspace(result.filePaths[0]);
  });
  ipcMain.handle("launcher:start-last", async (event) => {
    requireLauncherSender(event);
    if (!launcherState.lastWorkspace) return { ok: false, error: "没有最近使用的工作区" };
    return startProtectedWorkspace(launcherState.lastWorkspace);
  });
  ipcMain.handle("launcher:connect-existing", async (event) => {
    requireLauncherSender(event);
    return connectExistingMonitor();
  });
  ipcMain.on("launcher:quit", (event) => {
    requireLauncherSender(event);
    app.quit();
  });
}

function createLauncherWindow() {
  const window = new BrowserWindow({
    title: "灵眸 Agent 安全中心",
    width: 860,
    height: 640,
    minWidth: 760,
    minHeight: 560,
    show: false,
    backgroundColor: "#eef3f1",
    autoHideMenuBar: true,
    icon: path.join(DESKTOP_ROOT, "assets", "icon.png"),
    webPreferences: {
      preload: path.join(__dirname, "preload.cjs"),
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      devTools: !app.isPackaged,
    },
  });
  configureRendererSecurity(window, null, LAUNCHER_URL);
  launcherWindow = window;
  window.once("ready-to-show", () => window.show());
  window.on("closed", () => {
    if (launcherWindow === window) launcherWindow = null;
    if (!mainWindow && !shutdownStarted) app.quit();
  });
  void window.loadFile(LAUNCHER_HTML);
}

app.whenReady().then(() => {
  const settings = readSettings();
  launcherState = safeLauncherState({ ...launcherState, lastWorkspace: settings.lastWorkspace });
  registerLauncherIpc();
  session.defaultSession.setPermissionRequestHandler((_contents, _permission, callback) => callback(false));
  createLauncherWindow();
  app.on("activate", () => {
    if (!BrowserWindow.getAllWindows().length) createLauncherWindow();
  });
});

app.on("before-quit", (event) => {
  if (shutdownComplete) return;
  event.preventDefault();
  if (shutdownStarted) return;
  shutdownStarted = true;
  if (mainWindow && !mainWindow.isDestroyed()) mainWindow.hide();
  if (launcherWindow && !launcherWindow.isDestroyed()) launcherWindow.hide();
  void stopOwnedSession().finally(() => {
    shutdownComplete = true;
    app.quit();
  });
});

app.on("window-all-closed", () => {
  if (process.platform !== "darwin") app.quit();
});

process.on("uncaughtException", (error) => {
  appendLog("uncaught", error?.stack || error);
  if (app.isReady()) dialog.showErrorBox("灵眸桌面应用发生错误", error?.message || String(error));
});
