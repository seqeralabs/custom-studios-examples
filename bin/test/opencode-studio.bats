#!/usr/bin/env bats

setup() {
  export XDG_STATE_HOME="$BATS_TEST_TMPDIR/state"
  export TEST_CAPTURE_BODY="$BATS_TEST_TMPDIR/create-body.json"
  export TEST_CLIPBOARD="$BATS_TEST_TMPDIR/clipboard"
  stub_dir="$BATS_TEST_TMPDIR/stubs"
  mkdir -p "$XDG_STATE_HOME" "$stub_dir"
  cat > "$stub_dir/curl" <<'STUB'
#!/usr/bin/env bash
set -euo pipefail
method=GET
url=
body=
while (($#)); do
  case $1 in
    -X) method=$2; shift ;;
    -H) shift ;;
    --data-binary) shift; body=$(cat) ;;
    -*) ;;
    *) url=$1 ;;
  esac
  shift
done
case "$method $url" in
  'GET https://api.cloud.seqera.io/user-info')
    echo '{"user":{"id":15307}}'
    ;;
  'GET https://api.cloud.seqera.io/user/15307/workspaces')
    echo '{"orgsAndWorkspaces":[{"workspaceId":42,"orgName":"TestOrg","workspaceName":"Dev"}]}'
    ;;
  'GET https://api.cloud.seqera.io/compute-envs?workspaceId=42&status=AVAILABLE')
    echo '{"computeEnvs":[{"id":"ce-test","name":"test-ce"}]}'
    ;;
  'POST https://api.cloud.seqera.io/studios?workspaceId=42&autoStart=true')
    printf '%s' "$body" > "$TEST_CAPTURE_BODY"
    echo '{"studio":{"sessionId":"studio123"}}'
    ;;
  'GET https://api.cloud.seqera.io/studios/studio123?workspaceId=42')
    echo '{"sessionId":"studio123","name":"test-studio","statusInfo":{"status":"running"},"sshDetails":{"host":"connect.connect.cloud.seqera.io","port":2222,"user":"edmund-miller@abc123"},"computeEnv":{"name":"test-ce"}}'
    ;;
  *)
    echo "unexpected curl request: $method $url" >&2
    exit 2
    ;;
esac
STUB
  cat > "$stub_dir/pbcopy" <<'STUB'
#!/usr/bin/env bash
cat > "$TEST_CLIPBOARD"
STUB
  chmod +x "$stub_dir/"*
  export PATH="$stub_dir:$PATH"
}

@test "help lists the native SSH commands" {
  run "$BATS_TEST_DIRNAME/../opencode-studio" help
  [ "$status" -eq 0 ]
  [[ "$output" == *"ssh-command NAME"* ]]
  [[ "$output" != *"pair NAME"* ]]
}

@test "unknown command fails clearly" {
  run "$BATS_TEST_DIRNAME/../opencode-studio" nonsense
  [ "$status" -ne 0 ]
  [[ "$output" == *"unknown command nonsense"* ]]
}

@test "doctor fails without a token" {
  unset TOWER_ACCESS_TOKEN SEQERA_ACCESS_TOKEN
  run "$BATS_TEST_DIRNAME/../opencode-studio" doctor
  [ "$status" -ne 0 ]
  [[ "$output" == *"set TOWER_ACCESS_TOKEN"* ]]
}

@test "new creates a private SSH Studio without managing its password" {
  export TOWER_ACCESS_TOKEN=stub
  run "$BATS_TEST_DIRNAME/../opencode-studio" new test-studio --workspace TestOrg/Dev --compute-env test-ce --lifespan 8
  [ "$status" -eq 0 ]
  [[ "$output" == *"ssh -p 2222 -l edmund-miller@abc123 connect.connect.cloud.seqera.io"* ]]
  [ "$(cat "$TEST_CLIPBOARD")" = "ssh -p 2222 -l edmund-miller@abc123 connect.connect.cloud.seqera.io" ]
  jq -e '.isPrivate == true and .configuration.sshEnabled == true and .configuration.lifespanHours == 8' "$TEST_CAPTURE_BODY"
  ! jq -e '.configuration.environment.OPENCODE_SERVER_PASSWORD' "$TEST_CAPTURE_BODY"
  [ "$(stat -c '%a' "$XDG_STATE_HOME/opencode-studio/studios/studio123.json")" = 600 ]
}
