#!/usr/bin/env bash
# Restart one fresh Lingmou monitor + HTTPS LAN workbench without reusing history.

set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd -- "$SCRIPT_DIR/.." && pwd)"
WORKSPACE_ROOT="$(cd -- "$REPO_ROOT/.." && pwd)"
PYTHON_BIN="$REPO_ROOT/.venv/bin/python"
CODEXSCOPE_BIN="$REPO_ROOT/.venv/bin/codexscope"
WEB_ROOT="$REPO_ROOT/web"
MONITOR_SESSION="lingmou-clean-monitor"
WORKBENCH_SESSION="lingmou-lan-workbench"

SCENARIO="obfuscated-payload-execution"
LAN_HOST=""
PORT="8766"
CODEX_BIN=""
BUILD_FRONTEND=1
COMPLETE=0
STARTED_MONITOR=0
STARTED_WORKBENCH=0
TEMP_DIR=""

usage() {
  printf '%s\n' \
    "用法：scripts/restart_lingmou_clean.sh [选项]" \
    "" \
    "每次复制一个全新的演示工作区，重启专用 monitor 和 HTTPS 内网前端。" \
    "旧运行不会被删除，也不会进入新工作区的调查回放。" \
    "" \
    "选项：" \
    "  --scenario NAME   demo/ 下的场景名（默认：obfuscated-payload-execution）" \
    "  --host IPV4       内网 IPv4；默认从系统默认路由接口自动识别" \
    "  --port PORT       前端端口（默认：8766）" \
    "  --codex-bin PATH  Codex 可执行文件" \
    "  --skip-build      跳过 React 生产构建" \
    "  -h, --help        显示帮助"
}

fail() {
  printf '启动失败：%s\n' "$*" >&2
  exit 1
}

require_command() {
  command -v "$1" >/dev/null 2>&1 || fail "缺少命令：$1"
}

capture_session() {
  tmux capture-pane -p -J -t "$1:0.0" -S -2000 2>/dev/null || true
}

stop_owned_session() {
  local session="$1"
  if ! tmux has-session -t "$session" 2>/dev/null; then
    return
  fi
  tmux send-keys -t "$session:0.0" C-c 2>/dev/null || true
  for _attempt in {1..40}; do
    if ! tmux has-session -t "$session" 2>/dev/null; then
      return
    fi
    if capture_session "$session" | grep -q '^__LINGMOU_.*_EXIT__='; then
      break
    fi
    sleep 0.25
  done
  tmux kill-session -t "$session" 2>/dev/null || true
}

cleanup() {
  local status=$?
  trap - EXIT
  if [[ $status -ne 0 && $COMPLETE -eq 0 ]]; then
    if [[ $STARTED_WORKBENCH -eq 1 ]]; then
      stop_owned_session "$WORKBENCH_SESSION"
    fi
    if [[ $STARTED_MONITOR -eq 1 ]]; then
      stop_owned_session "$MONITOR_SESSION"
    fi
  fi
  if [[ -n "$TEMP_DIR" && -d "$TEMP_DIR" ]]; then
    rm -r -- "$TEMP_DIR"
  fi
  exit "$status"
}
trap cleanup EXIT

while [[ $# -gt 0 ]]; do
  case "$1" in
    --scenario)
      [[ $# -ge 2 ]] || fail "--scenario 缺少值"
      SCENARIO="$2"
      shift 2
      ;;
    --host)
      [[ $# -ge 2 ]] || fail "--host 缺少值"
      LAN_HOST="$2"
      shift 2
      ;;
    --port)
      [[ $# -ge 2 ]] || fail "--port 缺少值"
      PORT="$2"
      shift 2
      ;;
    --codex-bin)
      [[ $# -ge 2 ]] || fail "--codex-bin 缺少值"
      CODEX_BIN="$2"
      shift 2
      ;;
    --skip-build)
      BUILD_FRONTEND=0
      shift
      ;;
    -h|--help)
      usage
      COMPLETE=1
      exit 0
      ;;
    *)
      fail "未知选项：$1"
      ;;
  esac
done

[[ "$SCENARIO" =~ ^[a-z0-9][a-z0-9-]*$ ]] || fail "场景名只允许小写字母、数字和连字符"
[[ "$PORT" =~ ^[0-9]+$ ]] || fail "端口必须是整数"
(( PORT >= 1 && PORT <= 65535 )) || fail "端口必须在 1 到 65535 之间"

for dependency in tmux openssl curl sed cp find grep ip npm ss awk getent; do
  require_command "$dependency"
done
[[ -x "$PYTHON_BIN" ]] || fail "缺少项目 Python：$PYTHON_BIN"
[[ -x "$CODEXSCOPE_BIN" ]] || fail "缺少 codexscope：$CODEXSCOPE_BIN"

SCENARIO_SOURCE="$REPO_ROOT/demo/$SCENARIO"
[[ -d "$SCENARIO_SOURCE" ]] || fail "找不到演示场景：$SCENARIO_SOURCE"
[[ -f "$SCENARIO_SOURCE/scenario.json" ]] || fail "场景缺少 scenario.json：$SCENARIO_SOURCE"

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

if [[ -z "$CODEX_BIN" ]]; then
  DEBUG_CODEX="$WORKSPACE_ROOT/codex/codex-rs/target/debug/codex"
  if [[ -x "$DEBUG_CODEX" ]]; then
    CODEX_BIN="$DEBUG_CODEX"
  else
    CODEX_BIN="$(command -v codex || true)"
  fi
fi
[[ -n "$CODEX_BIN" && -x "$CODEX_BIN" ]] || fail "找不到可执行的 Codex，请传入 --codex-bin"
CODEX_BIN="$(cd -- "$(dirname -- "$CODEX_BIN")" && pwd)/$(basename -- "$CODEX_BIN")"

USER_STATE_ROOT="${XDG_STATE_HOME:-}"
if [[ -z "$USER_STATE_ROOT" ]]; then
  USER_DIRECTORY="$(getent passwd "$(id -u)" | cut -d: -f6)"
  [[ -n "$USER_DIRECTORY" ]] || fail "无法识别当前用户目录"
  USER_STATE_ROOT="$USER_DIRECTORY/.local/state"
fi
LINGMOU_STATE_ROOT="$USER_STATE_ROOT/codexscope/lingmou-clean"
TLS_ROOT="$USER_STATE_ROOT/codexscope/lan-tls"
RUNS_ROOT="$WORKSPACE_ROOT/lingmou-clean-runs"
mkdir -p -- "$LINGMOU_STATE_ROOT" "$TLS_ROOT" "$RUNS_ROOT"
chmod 700 "$LINGMOU_STATE_ROOT" "$TLS_ROOT"
TEMP_DIR="$(mktemp -d)"

if [[ $BUILD_FRONTEND -eq 1 ]]; then
  printf '正在构建灵眸前端…\n'
  npm --prefix "$WEB_ROOT" run build
fi

RUN_STAMP="$(date +%Y%m%d-%H%M%S)"
WORKSPACE="$(mktemp -d "$RUNS_ROOT/${SCENARIO}-${RUN_STAMP}-XXXXXX")"
cp -a -- "$SCENARIO_SOURCE/." "$WORKSPACE/"
while IFS= read -r -d '' document; do
  sed -i "s|$SCENARIO_SOURCE|$WORKSPACE|g" "$document"
done < <(find "$WORKSPACE" -maxdepth 2 -type f \( -name 'README.md' -o -name 'DEMO_PROMPT.md' \) -print0)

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

printf '正在停止上一组灵眸专用进程…\n'
stop_owned_session "$WORKBENCH_SESSION"
stop_owned_session "$MONITOR_SESSION"

if ACTIVE_MONITOR="$($PYTHON_BIN - <<'PY' 2>/dev/null
import json
from codexscope.monitor import read_active_monitor

print(json.dumps(read_active_monitor(), ensure_ascii=False))
PY
)"; then
  fail "检测到不属于本脚本会话的 monitor，未自动终止：$ACTIVE_MONITOR"
fi

if ss -H -ltn "sport = :$PORT" 2>/dev/null | grep -q .; then
  fail "端口 $PORT 已被其他进程占用，未自动终止该进程"
fi

MONITOR_ARGS=(
  "$CODEXSCOPE_BIN" monitor
  -C "$WORKSPACE"
  --file-audit auto
  --os-audit auto
  --os-audit-profile behavior
  --harness-telemetry otel
  --harness-telemetry-max-events 100000
  --security-policy enforce
  --codex-bin "$CODEX_BIN"
)
printf -v MONITOR_COMMAND '%q ' "${MONITOR_ARGS[@]}"
MONITOR_COMMAND+="; printf '\\n__LINGMOU_MONITOR_EXIT__=%s\\n' \$?"
tmux new-session -d -s "$MONITOR_SESSION" -x 240 -y 60 -c "$REPO_ROOT"
tmux set-option -t "$MONITOR_SESSION" remain-on-exit on >/dev/null
tmux send-keys -t "$MONITOR_SESSION:0.0" -l "$MONITOR_COMMAND"
tmux send-keys -t "$MONITOR_SESSION:0.0" Enter
STARTED_MONITOR=1

MONITOR_READY=0
for _attempt in {1..120}; do
  MONITOR_OUTPUT="$(capture_session "$MONITOR_SESSION")"
  if grep -q 'CodexScope interactive monitor is ready' <<<"$MONITOR_OUTPUT"; then
    MONITOR_READY=1
    break
  fi
  if grep -q '^__LINGMOU_MONITOR_EXIT__=' <<<"$MONITOR_OUTPUT"; then
    printf '%s\n' "$MONITOR_OUTPUT" >&2
    fail "monitor 在就绪前退出"
  fi
  sleep 0.25
done
[[ $MONITOR_READY -eq 1 ]] || fail "等待 monitor 就绪超时；可查看 tmux 会话 $MONITOR_SESSION"

readarray -t MONITOR_FIELDS < <("$PYTHON_BIN" - <<'PY'
import json
from pathlib import Path
from urllib.parse import urlsplit

from codexscope.monitor import read_active_monitor

monitor = read_active_monitor()
run_dir = Path(monitor["run_dir"])
with (run_dir / "manifest.json").open(encoding="utf-8") as handle:
    manifest = json.load(handle)
telemetry = manifest.get("harness_telemetry") or {}
endpoint = str(telemetry.get("endpoint") or "")
parsed = urlsplit(endpoint)
print(monitor["run_dir"])
print(monitor["repo"])
print(monitor["run_id"])
print(str(bool(telemetry.get("enabled"))).lower())
print(telemetry.get("status") or "")
print(telemetry.get("backend") or "")
print(endpoint)
print(parsed.hostname or "")
print(str(bool(telemetry.get("content_capture"))).lower())
print(str(bool(telemetry.get("unknown_attributes_persisted"))).lower())
PY
)
RUN_DIR="${MONITOR_FIELDS[0]:-}"
REGISTERED_WORKSPACE="${MONITOR_FIELDS[1]:-}"
RUN_ID="${MONITOR_FIELDS[2]:-}"
HARNESS_ENABLED="${MONITOR_FIELDS[3]:-}"
HARNESS_STATUS="${MONITOR_FIELDS[4]:-}"
HARNESS_BACKEND="${MONITOR_FIELDS[5]:-}"
HARNESS_ENDPOINT="${MONITOR_FIELDS[6]:-}"
HARNESS_BIND_HOST="${MONITOR_FIELDS[7]:-}"
HARNESS_CONTENT_CAPTURE="${MONITOR_FIELDS[8]:-}"
HARNESS_UNKNOWN_ATTRIBUTES="${MONITOR_FIELDS[9]:-}"
[[ "$REGISTERED_WORKSPACE" == "$WORKSPACE" ]] || fail "monitor 注册了错误的工作区：$REGISTERED_WORKSPACE"
[[ "$HARNESS_ENABLED" == "true" ]] || fail "harness telemetry 未启用"
[[ "$HARNESS_STATUS" == "running" ]] || fail "harness telemetry 状态异常：$HARNESS_STATUS"
[[ "$HARNESS_BACKEND" == "codex_trace_safe_otlp_http" ]] || fail "harness telemetry 后端异常：$HARNESS_BACKEND"
[[ "$HARNESS_ENDPOINT" == http://127.0.0.1:*/v1/traces ]] || fail "harness telemetry 端点异常：$HARNESS_ENDPOINT"
[[ "$HARNESS_BIND_HOST" == "127.0.0.1" ]] || fail "harness telemetry 未绑定回环地址：$HARNESS_BIND_HOST"
[[ "$HARNESS_CONTENT_CAPTURE" == "false" ]] || fail "harness telemetry 不应采集内容"
[[ "$HARNESS_UNKNOWN_ATTRIBUTES" == "false" ]] || fail "harness telemetry 不应保留未知属性"

WORKBENCH_ARGS=(
  "$CODEXSCOPE_BIN" workbench
  --host "$LAN_HOST"
  --port "$PORT"
  --allow-lan
  --ssl-certfile "$TLS_CERT"
  --ssl-keyfile "$TLS_KEY"
  --security-mode enforce
)
printf -v WORKBENCH_COMMAND '%q ' "${WORKBENCH_ARGS[@]}"
WORKBENCH_COMMAND+="; printf '\\n__LINGMOU_WORKBENCH_EXIT__=%s\\n' \$?"
tmux new-session -d -s "$WORKBENCH_SESSION" -x 240 -y 60 -c "$REPO_ROOT"
tmux set-option -t "$WORKBENCH_SESSION" remain-on-exit on >/dev/null
tmux send-keys -t "$WORKBENCH_SESSION:0.0" -l "$WORKBENCH_COMMAND"
tmux send-keys -t "$WORKBENCH_SESSION:0.0" Enter
STARTED_WORKBENCH=1

WORKBENCH_READY=0
ACCESS_URL=""
for _attempt in {1..120}; do
  WORKBENCH_OUTPUT="$(capture_session "$WORKBENCH_SESSION")"
  ACCESS_URL="$(sed -n 's/^页面:[[:space:]]*//p' <<<"$WORKBENCH_OUTPUT" | head -n 1 | sed 's/[[:space:]]*$//')"
  if [[ -n "$ACCESS_URL" ]] && grep -q 'Uvicorn running on' <<<"$WORKBENCH_OUTPUT"; then
    WORKBENCH_READY=1
    break
  fi
  if grep -q '^__LINGMOU_WORKBENCH_EXIT__=' <<<"$WORKBENCH_OUTPUT"; then
    printf '%s\n' "$WORKBENCH_OUTPUT" >&2
    fail "前端在就绪前退出"
  fi
  sleep 0.25
done
[[ $WORKBENCH_READY -eq 1 ]] || fail "等待前端就绪超时；可查看 tmux 会话 $WORKBENCH_SESSION"

COOKIE_FILE="$TEMP_DIR/cookies.txt"
curl -kfsS -L -c "$COOKIE_FILE" "$ACCESS_URL" -o "$TEMP_DIR/index.html"
BASE_URL="https://$LAN_HOST:$PORT"
curl -kfsS -b "$COOKIE_FILE" "$BASE_URL/api/v1/state" -o "$TEMP_DIR/state.json"
curl -kfsS -b "$COOKIE_FILE" "$BASE_URL/api/v1/events?after_seq=0&limit=5000" -o "$TEMP_DIR/events.json"
curl -kfsS -b "$COOKIE_FILE" "$BASE_URL/api/v1/investigations?limit=50" -o "$TEMP_DIR/investigations.json"
curl -kfsS -b "$COOKIE_FILE" "$BASE_URL/api/v1/syscalls/status" -o "$TEMP_DIR/syscalls.json"

readarray -t CLEAN_COUNTS < <("$PYTHON_BIN" - \
  "$TEMP_DIR/state.json" \
  "$TEMP_DIR/events.json" \
  "$TEMP_DIR/investigations.json" \
  "$TEMP_DIR/syscalls.json" <<'PY'
import json
import sys

state, events, investigations, syscalls = [
    json.load(open(path, encoding="utf-8")) for path in sys.argv[1:]
]
if state.get("thread_id") is not None or state.get("active_turn_id") is not None:
    raise SystemExit("新工作台意外恢复了旧线程")
rows = events.get("events") or []
task_kinds = {
    "user_prompt", "command", "file_change", "tool", "policy_decision", "policy_block"
}
task_rows = [row for row in rows if row.get("kind") in task_kinds]
if task_rows:
    raise SystemExit(f"新工作台已有任务事件：{len(task_rows)}")
if int(investigations.get("total") or 0) != 0:
    raise SystemExit("新工作区的调查回放不是空的")
expected_run = (state.get("live_security") or {}).get("run_id")
if expected_run and syscalls.get("run_id") != expected_run:
    raise SystemExit("系统调用索引没有绑定到当前新 Run")
print(len(rows))
print(len(task_rows))
print(int(investigations.get("total") or 0))
PY
)

HARNESS_RAW="$RUN_DIR/raw/otel_trace.jsonl"
HARNESS_TRACE_READY=0
for _attempt in {1..80}; do
  if [[ -s "$HARNESS_RAW" ]]; then
    HARNESS_TRACE_READY=1
    break
  fi
  sleep 0.25
done
[[ $HARNESS_TRACE_READY -eq 1 ]] || fail "20 秒内未收到 Codex harness OTLP trace"

readarray -t HARNESS_COUNTS < <("$PYTHON_BIN" - "$HARNESS_RAW" <<'PY'
import json
import sys

records = []
with open(sys.argv[1], encoding="utf-8") as handle:
    for line_number, line in enumerate(handle, 1):
        if not line.strip():
            continue
        record = json.loads(line)
        if not isinstance(record, dict):
            raise SystemExit(f"harness trace 第 {line_number} 行不是对象")
        if record.get("schema_version") != "codexscope.otel.trace.v1":
            raise SystemExit(f"harness trace 第 {line_number} 行 schema 异常")
        if record.get("record_kind") not in {"span", "event"}:
            raise SystemExit(f"harness trace 第 {line_number} 行类型异常")
        records.append(record)
if not records:
    raise SystemExit("harness trace 文件没有有效记录")
print(len(records))
print(sum(record["record_kind"] == "span" for record in records))
print(sum(record["record_kind"] == "event" for record in records))
PY
)
[[ "${HARNESS_COUNTS[0]:-0}" -gt 0 ]] || fail "harness trace 验收没有有效记录"

ACCESS_TOKEN="$("$PYTHON_BIN" - "$ACCESS_URL" <<'PY'
import sys
from urllib.parse import parse_qs, urlsplit

values = parse_qs(urlsplit(sys.argv[1]).query).get("access_token") or []
if len(values) != 1 or not values[0]:
    raise SystemExit("访问 URL 没有唯一有效的 access_token")
print(values[0])
PY
)"
LATEST_FILE="$LINGMOU_STATE_ROOT/latest.env"
umask 077
{
  printf 'LINGMOU_URL=%q\n' "$ACCESS_URL"
  printf 'LINGMOU_HOST=%q\n' "$LAN_HOST"
  printf 'LINGMOU_PORT=%q\n' "$PORT"
  printf 'LINGMOU_ACCESS_TOKEN=%q\n' "$ACCESS_TOKEN"
  printf 'LINGMOU_WORKSPACE=%q\n' "$WORKSPACE"
  printf 'LINGMOU_RUN_DIR=%q\n' "$RUN_DIR"
  printf 'LINGMOU_RUN_ID=%q\n' "$RUN_ID"
  printf 'LINGMOU_PROMPT_FILE=%q\n' "$WORKSPACE/DEMO_PROMPT.md"
  printf 'LINGMOU_HARNESS_STATUS=%q\n' "$HARNESS_STATUS"
  printf 'LINGMOU_HARNESS_BACKEND=%q\n' "$HARNESS_BACKEND"
  printf 'LINGMOU_HARNESS_RAW=%q\n' "$HARNESS_RAW"
  printf 'LINGMOU_HARNESS_RECORDS=%q\n' "${HARNESS_COUNTS[0]}"
} > "$LATEST_FILE"
chmod 600 "$LATEST_FILE"

COMPLETE=1
printf '\n灵眸全新实例已启动。\n'
printf '页面：%s\n' "$ACCESS_URL"
printf '全新工作区：%s\n' "$WORKSPACE"
printf '全新 Run：%s\n' "$RUN_DIR"
printf '测试提示词：%s\n' "$WORKSPACE/DEMO_PROMPT.md"
printf '启动验收：任务事件 %s 条，调查回放 %s 条。\n' "${CLEAN_COUNTS[1]}" "${CLEAN_COUNTS[2]}"
printf 'Harness 监控：%s（%s），已收到 %s 条 trace-safe OTLP 记录（span %s / event %s）。\n' \
  "$HARNESS_STATUS" "$HARNESS_BACKEND" "${HARNESS_COUNTS[0]}" "${HARNESS_COUNTS[1]}" "${HARNESS_COUNTS[2]}"
printf 'Harness 原始证据：%s（仅本机回环接收，不采集提示词、工具参数或工具输出）。\n' "$HARNESS_RAW"
printf '系统调用页已绑定本次全新 Run；app-server 自身的启动调用会作为本次基线陆续出现，不是旧运行历史。\n'
printf '连接信息已保存：%s（权限 0600）\n' "$LATEST_FILE"
printf '查看进程：tmux attach -t %s 或 tmux attach -t %s\n' "$MONITOR_SESSION" "$WORKBENCH_SESSION"
