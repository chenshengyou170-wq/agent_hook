const api = window.lingmouDesktop;
const title = document.querySelector("#status-title");
const message = document.querySelector("#status-message");
const detail = document.querySelector("#status-detail");
const progress = document.querySelector("#progress-track");
const errorBox = document.querySelector("#error-box");
const recent = document.querySelector("#last-workspace");
const recentName = document.querySelector("#last-workspace-name");
const recentPath = document.querySelector("#last-workspace-path");
const choose = document.querySelector("#choose-workspace");
const startLast = document.querySelector("#start-last");
const connectExisting = document.querySelector("#connect-existing");

function workspaceName(value) {
  return value.split(/[\\/]/).filter(Boolean).at(-1) || value;
}

function render(state) {
  const busy = state.phase === "starting" || state.phase === "ready";
  title.textContent = state.title;
  message.textContent = state.message;
  detail.textContent = state.detail || "";
  progress.hidden = !busy;
  errorBox.hidden = state.phase !== "error";
  errorBox.textContent = state.phase === "error" ? state.message : "";
  choose.disabled = busy;
  startLast.disabled = busy;
  connectExisting.disabled = busy;
  if (state.lastWorkspace) {
    recent.hidden = false;
    recentName.textContent = workspaceName(state.lastWorkspace);
    recentPath.textContent = state.lastWorkspace;
    recentPath.title = state.lastWorkspace;
  } else {
    recent.hidden = true;
  }
}

choose.addEventListener("click", () => { void api.chooseAndStart(); });
startLast.addEventListener("click", () => { void api.startLast(); });
connectExisting.addEventListener("click", () => { void api.connectExisting(); });
document.querySelector("#quit-app").addEventListener("click", () => api.quit());

api.onStatus(render);
void api.getState().then(render);
