#!/usr/bin/env bash
# Exercise the built image, not a stubbed Rex executable.
set -euo pipefail
image="${1:?Usage: rex-connect-smoke.sh IMAGE [PLATFORM] [TOOL_PORT]}"
platform="${2:-linux/amd64}"
tool_port="${3:-3000}"
container=
cleanup() {
    result=$?
    trap - EXIT
    if [[ -n "$container" ]]; then
        if (( result != 0 )); then docker logs "$container" >&2 || true; fi
        docker rm -f "$container" >/dev/null
    fi
    exit "$result"
}
trap cleanup EXIT

# Missing, nonnumeric and out-of-range ports must fail before starting Rex.
for port in '' abc 0 65536; do
    if docker run --rm --platform "$platform" -e CONNECT_TOOL_PORT="$port" \
        --entrypoint /usr/local/bin/start-rex-studio.sh "$image"; then
        echo "Unexpected successful startup with port '$port'" >&2
        exit 1
    fi
done

if docker run --rm --platform "$platform" -e CONNECT_TOOL_PORT=3000 \
    --entrypoint bash "$image" -c \
    'ln -s /tmp /tmp/unsafe-runtime; export XDG_RUNTIME_DIR=/tmp/unsafe-runtime; exec /usr/local/bin/start-rex-studio.sh'; then
    echo "Unexpected successful startup with a symlink runtime directory" >&2
    exit 1
fi

container=$(docker run -d --platform "$platform" \
    --label rex-connect-smoke=true -e CONNECT_TOOL_PORT="$tool_port" \
    --entrypoint /usr/local/bin/start-rex-studio.sh "$image")

wait_for_rex() {
    for (( attempt=0; attempt<30; attempt++ )); do
        if docker exec "$container" rex --autostart=false \
            -S "http://127.0.0.1:$tool_port" ls --json >/dev/null 2>&1; then
            return 0
        fi
        if [[ $(docker inspect --format '{{.State.Running}}' "$container") != true ]]; then
            echo "Rex exited before becoming ready" >&2
            return 1
        fi
        sleep 1
    done
    echo "Rex HTTP API did not become ready" >&2
    return 1
}
wait_for_rex

# Default HTTP must not listen on the container's non-loopback interface.
container_ip=$(docker inspect --format '{{range .NetworkSettings.Networks}}{{.IPAddress}}{{end}}' "$container")
if docker exec "$container" curl --noproxy '*' --silent --max-time 2 \
    --output /dev/null "http://$container_ip:$tool_port/"; then
    echo "Rex HTTP unexpectedly accepts non-loopback traffic" >&2
    exit 1
fi

docker exec "$container" grep -Eq '^Name:[[:space:]]*rex$' /proc/1/status
[[ $(docker exec "$container" stat -c '%a' /run/user/0) == 700 ]]
docker exec "$container" rex --autostart=false ls --json
# The HTTP listener and local Unix socket must reach the same server.
docker exec "$container" rex --autostart=false \
    -S "http://127.0.0.1:$tool_port" new rex-connect-smoke --json

docker exec "$container" rex --autostart=false ls --json |
    grep -F '"label": "rex-connect-smoke"'
docker exec "$container" rex --autostart=false -S http://127.0.0.1:7297 ls --json |
    grep -F '"label": "rex-connect-smoke"'
if docker exec "$container" curl --noproxy '*' --silent --max-time 2 \
    --output /dev/null "http://$container_ip:7297/"; then
    echo "Rex SSH-forwarding port unexpectedly accepts non-loopback traffic" >&2
    exit 1
fi
docker exec "$container" rex --autostart=false \
    run -s rex-connect-smoke --wait -- sh -c 'printf "terminal-ok\n" > /tmp/rex-terminal-proof'
docker exec "$container" grep -x terminal-ok /tmp/rex-terminal-proof

# A clean stop must save state and a restart must restore the session.
docker stop --time 15 "$container" >/dev/null
[[ $(docker inspect --format '{{.State.ExitCode}}' "$container") == 0 ]]
docker start "$container" >/dev/null
wait_for_rex
docker exec "$container" rex --autostart=false ls --json |
    grep -F '"label": "rex-connect-smoke"'
printf 'PASS: %s loopback HTTP API, Unix socket, terminal, shutdown and restore\n' "$platform"
