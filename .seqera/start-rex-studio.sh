#!/usr/bin/env bash
# Serve Rex on Connect's tool port; keep the Unix socket for SSH clients.
set -euo pipefail

: "${CONNECT_TOOL_PORT:?CONNECT_TOOL_PORT must be set}"
if [[ ! "$CONNECT_TOOL_PORT" =~ ^[0-9]{1,5}$ ]] ||
    (( 10#$CONNECT_TOOL_PORT < 1 || 10#$CONNECT_TOOL_PORT > 65535 )); then
    echo "CONNECT_TOOL_PORT must be an integer between 1 and 65535" >&2
    exit 1
fi

umask 077
export XDG_RUNTIME_DIR="${XDG_RUNTIME_DIR:-/run/user/$(id -u)}"
if [[ -L "$XDG_RUNTIME_DIR" ]]; then
    echo "Rex runtime directory must not be a symlink" >&2
    exit 1
fi
mkdir -p "$XDG_RUNTIME_DIR"
if [[ ! -O "$XDG_RUNTIME_DIR" ]]; then
    echo "Rex runtime directory must belong to the current user" >&2
    exit 1
fi
chmod 700 "$XDG_RUNTIME_DIR"

# Deployed Connect SSH gateways support TCP forwarding but may reject Unix
# socket forwarding. Keep one fixed loopback port for the Lua action's launcher.
args=()
if (( 10#$CONNECT_TOOL_PORT != 7297 )); then
    args+=(--extra-listen http://127.0.0.1:7297)
fi

# Connect dials the tool on localhost. Only local Docker testing needs a
# non-loopback bind; publish that container port on the host's loopback only.
exec rex server run \
    --state-dir "${REX_STATE_DIR:-${XDG_STATE_HOME:-$HOME/.local/state}/rex}" \
    --extra-listen "http://${REX_HTTP_BIND:-127.0.0.1}:$CONNECT_TOOL_PORT" \
    --allow-anonymous \
    "${args[@]}" \
    "$@"
