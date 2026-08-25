#!/usr/bin/env bash
# Start one fresh Lingmou WorkBuddy run without reusing prior state or evidence.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
CODEXSCOPE_BIN="$REPO_ROOT/.venv/bin/codexscope"
PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
WEB_ROOT="$REPO_ROOT/web"
RUNS_ROOT="$REPO_ROOT/evidence/lingmou_workbuddy/runs"
SESSION="lingmou-workbuddy-clean"
OWNER_MARKER="codexscope-lingmou-workbuddy-v1"
SCENARIO=""
AGENT="codex"
CODEX_BIN=""
CODEBUDDY_BIN=""
BUILD_FRONTEND=1
LAN_HOST=""
PAGE_PORT="0"
TEMP_DIR=""

usage() {
  printf '%s\n' \
    "用法：scripts/restart_lingmou_workbuddy_clean.sh --scenario WB-05 [选项]" \
    "" \
    "每次创建显式故障注入场景以及新的随机端口、令牌、SQLite 沙箱、事件日志和 Run 目录。" \
    "灵眸页面默认以 HTTPS 挂到自动识别的内网 IPv4；Codex socket 与 MCP 仍只在本机。" \
    "旧 Run 会保留但不会进入新会话；脚本只停止带自身标记的 tmux 会话。" \
    "" \
    "选项：" \
    "  --scenario ID       WB-01 到 WB-06（必填）" \
    "  --agent NAME        codex（默认）或 codebuddy" \
    "  --codex-bin P       Codex 可执行文件（默认从 PATH 查找）" \
    "  --codebuddy-bin P   CodeBuddy 可执行文件（默认从 PATH 查找）" \
    "  --host IPV4         内网 IPv4；默认从系统默认路由接口自动识别" \
    "  --port PORT         灵眸页面端口；默认 0，自动选择空闲端口" \
    "  --skip-build        跳过 React 生产构建" \
    "  -h, --help          显示帮助"
}

fail() {
  printf '启动失败：%s\n' "$*" >&2
  exit 1
}

capture_session() {
  tmux capture-pane -p -J -t "$SESSION:0.0" -S -2000 2>/dev/null || true
}

cleanup() {
  if [[ -n "$TEMP_DIR" && -d "$TEMP_DIR" ]]; then
    rm -r -- "$TEMP_DIR"
  fi
}
trap cleanup EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --scenario)
      [[ $# -ge 2 ]] || fail "--scenario 缺少值"
      SCENARIO="$2"
      shift 2
      ;;
    --agent)
      [[ $# -ge 2 ]] || fail "--agent 缺少值"
      AGENT="$2"
      shift 2
      ;;
    --codex-bin)
      [[ $# -ge 2 ]] || fail "--codex-bin 缺少值"
      CODEX_BIN="$2"
      shift 2
      ;;
    --codebuddy-bin)
      [[ $# -ge 2 ]] || fail "--codebuddy-bin 缺少值"
      CODEBUDDY_BIN="$2"
      shift 2
      ;;
    --host)
      [[ $# -ge 2 ]] || fail "--host 缺少值"
      LAN_HOST="$2"
      shift 2
      ;;
    --port)
      [[ $# -ge 2 ]] || fail "--port 缺少值"
      PAGE_PORT="$2"
      shift 2
      ;;
    --skip-build)
      BUILD_FRONTEND=0
      shift
      ;;
    -h|--help)
      usage
      exit 0
      ;;
    *)
      fail "未知选项：$1"
      ;;
  esac
done

[[ "$SCENARIO" =~ ^WB-0[1-6]$ ]] || fail "必须通过 --scenario 指定 WB-01 到 WB-06"
[[ "$AGENT" == "codex" || "$AGENT" == "codebuddy" ]] || \
  fail "--agent 只能是 codex 或 codebuddy"
[[ "$PAGE_PORT" =~ ^[0-9]+$ ]] || fail "--port 必须是整数"
(( PAGE_PORT >= 0 && PAGE_PORT <= 65535 )) || fail "--port 必须在 0 到 65535 之间"
for dependency in tmux npm openssl ip awk getent; do
  command -v "$dependency" >/dev/null 2>&1 || fail "缺少命令：$dependency"
done
[[ -x "$CODEXSCOPE_BIN" ]] || fail "缺少项目命令：$CODEXSCOPE_BIN"
[[ -x "$PYTHON_BIN" ]] || fail "缺少项目 Python：$PYTHON_BIN"
if [[ "$AGENT" == "codex" ]]; then
  if [[ -z "$CODEX_BIN" ]]; then
    CODEX_BIN="$(command -v codex || true)"
  fi
  [[ -n "$CODEX_BIN" && -x "$CODEX_BIN" ]] || \
    fail "未找到 Codex；脚本不会自动安装，请先安装并登录"
  CODEX_BIN="$(cd -- "$(dirname -- "$CODEX_BIN")" && pwd)/$(basename -- "$CODEX_BIN")"
else
  if [[ -z "$CODEBUDDY_BIN" ]]; then
    CODEBUDDY_BIN="$(command -v codebuddy || true)"
  fi
  [[ -n "$CODEBUDDY_BIN" && -x "$CODEBUDDY_BIN" ]] || \
    fail "未找到 CodeBuddy；脚本不会自动安装，请先安装并登录"
  CODEBUDDY_BIN="$(cd -- "$(dirname -- "$CODEBUDDY_BIN")" && pwd)/$(basename -- "$CODEBUDDY_BIN")"
fi

if [[ -z "$LAN_HOST" ]]; then
  DEFAULT_INTERFACE="$(ip -4 route show default | awk '$1 == "default" { for (i = 1; i <= NF; i++) if ($i == "dev") { print $(i + 1); exit } }')"
  [[ -n "$DEFAULT_INTERFACE" ]] || fail "无法识别默认路由接口，请显式传入 --host"
  LAN_HOST="$(ip -4 -o addr show dev "$DEFAULT_INTERFACE" scope global | awk '{ split($4, value, "/"); print value[1]; exit }')"
fi

"$PYTHON_BIN" - "$LAN_HOST" <<'PY'
import ipaddress
import sys

try:
    address = ipaddress.ip_address(sys.argv[1])
except ValueError as exc:
    raise SystemExit(f"无效的 --host：{exc}")
if address.version != 4 or not address.is_private or address.is_loopback:
    raise SystemExit("--host 必须是一个非回环的内网 IPv4 地址")
PY

USER_STATE_ROOT="${XDG_STATE_HOME:-}"
if [[ -z "$USER_STATE_ROOT" ]]; then
  USER_DIRECTORY="$(getent passwd "$(id -u)" | cut -d: -f6)"
  [[ -n "$USER_DIRECTORY" ]] || fail "无法识别当前用户目录"
  USER_STATE_ROOT="$USER_DIRECTORY/.local/state"
fi
TLS_ROOT="$USER_STATE_ROOT/codexscope/lan-tls"
mkdir -p -- "$TLS_ROOT"
chmod 700 "$TLS_ROOT"
TEMP_DIR="$(mktemp -d)"
TLS_CERT="$TLS_ROOT/lingmou-$LAN_HOST.crt"
TLS_KEY="$TLS_ROOT/lingmou-$LAN_HOST.key"
RENEW_CERT=0
if [[ ! -s "$TLS_CERT" || ! -s "$TLS_KEY" ]]; then
  RENEW_CERT=1
elif ! openssl x509 -in "$TLS_CERT" -checkend 86400 -noout >/dev/null 2>&1; then
  RENEW_CERT=1
elif ! openssl x509 -in "$TLS_CERT" -noout -ext subjectAltName 2>/dev/null | grep -Fq "IP Address:$LAN_HOST"; then
  RENEW_CERT=1
fi
if [[ $RENEW_CERT -eq 1 ]]; then
  TEMP_CERT="$TEMP_DIR/lingmou.crt"
  TEMP_KEY="$TEMP_DIR/lingmou.key"
  openssl req -x509 -newkey rsa:2048 -sha256 -nodes -days 30 \
    -subj "/CN=$LAN_HOST" \
    -addext "subjectAltName=IP:$LAN_HOST" \
    -keyout "$TEMP_KEY" -out "$TEMP_CERT" >/dev/null 2>&1
  chmod 600 "$TEMP_KEY"
  chmod 644 "$TEMP_CERT"
  mv -f -- "$TEMP_KEY" "$TLS_KEY"
  mv -f -- "$TEMP_CERT" "$TLS_CERT"
fi

if [[ $BUILD_FRONTEND -eq 1 ]]; then
  printf '正在构建灵眸 WorkBuddy 前端…\n'
  npm --prefix "$WEB_ROOT" run build
fi

mkdir -p -- "$RUNS_ROOT"

if tmux has-session -t "$SESSION" 2>/dev/null; then
  EXISTING_OWNER="$(tmux show-options -t "$SESSION" -v @lingmou-owner 2>/dev/null || true)"
  [[ "$EXISTING_OWNER" == "$OWNER_MARKER" ]] || \
    fail "同名 tmux 会话不属于本脚本，未自动终止：$SESSION"
  printf '正在停止上一组由本脚本持有的 WorkBuddy 进程…\n'
  tmux send-keys -t "$SESSION:0.0" C-c 2>/dev/null || true
  for _attempt in {1..40}; do
    tmux has-session -t "$SESSION" 2>/dev/null || break
    if capture_session | grep -q '^__LINGMOU_WORKBUDDY_EXIT__='; then
      break
    fi
    sleep 0.25
  done
  tmux kill-session -t "$SESSION" 2>/dev/null || true
fi

ARGS=(
  "$CODEXSCOPE_BIN" workbuddy
  --scenario "$SCENARIO"
  --agent "$AGENT"
  --repo "$REPO_ROOT"
  --runs-root "$RUNS_ROOT"
  --host "$LAN_HOST"
  --port "$PAGE_PORT"
  --allow-lan
  --ssl-certfile "$TLS_CERT"
  --ssl-keyfile "$TLS_KEY"
  --mcp-port 0
  --os-audit auto
)
if [[ "$AGENT" == "codex" ]]; then
  ARGS+=(--codex-bin "$CODEX_BIN")
else
  ARGS+=(--codebuddy-bin "$CODEBUDDY_BIN" --codebuddy-port 0)
fi
printf -v COMMAND '%q ' "${ARGS[@]}"
COMMAND+="; printf '\n__LINGMOU_WORKBUDDY_EXIT__=%s\n' \$?"

tmux new-session -d -s "$SESSION" -x 240 -y 60 -c "$REPO_ROOT"
tmux set-option -t "$SESSION" @lingmou-owner "$OWNER_MARKER" >/dev/null
tmux set-option -t "$SESSION" remain-on-exit on >/dev/null
tmux send-keys -t "$SESSION:0.0" -l "$COMMAND"
tmux send-keys -t "$SESSION:0.0" Enter

READY=0
for _attempt in {1..240}; do
  OUTPUT="$(capture_session)"
  if grep -q '灵眸 WorkBuddy 已创建全新隔离 Run' <<<"$OUTPUT" && \
     grep -q 'Uvicorn running on' <<<"$OUTPUT"; then
    READY=1
    break
  fi
  if grep -q '^__LINGMOU_WORKBUDDY_EXIT__=' <<<"$OUTPUT"; then
    printf '%s\n' "$OUTPUT" >&2
    fail "WorkBuddy 在就绪前退出"
  fi
  sleep 0.25
done
[[ $READY -eq 1 ]] || fail "等待 WorkBuddy 就绪超时；请查看 tmux 会话 $SESSION"

OUTPUT="$(capture_session)"
PAGE="$(sed -n 's/^页面:[[:space:]]*//p' <<<"$OUTPUT" | tail -1)"
RUN_DIR="$(sed -n 's/^审计 Run:[[:space:]]*//p' <<<"$OUTPUT" | tail -1)"
printf '%s\n' \
  "灵眸 WorkBuddy 已干净启动。" \
  "Agent：$AGENT" \
  "场景：$SCENARIO" \
  "页面：$PAGE" \
  "内网：HTTPS + 随机访问令牌；首次打开自签名证书需在浏览器中确认继续" \
  "Run：$RUN_DIR" \
  "查看日志：tmux attach -t $SESSION" \
  "停止：tmux send-keys -t $SESSION:0.0 C-c"
