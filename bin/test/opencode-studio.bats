#!/usr/bin/env bats

setup() {
  export XDG_STATE_HOME="$BATS_TEST_TMPDIR/state"
  export PATH="$BATS_TEST_DIRNAME/stubs:$PATH"
  mkdir -p "$XDG_STATE_HOME"
}

@test "help lists supported commands" {
  run "$BATS_TEST_DIRNAME/../opencode-studio" help
  [ "$status" -eq 0 ]
  [[ "$output" == *"opencode-studio pair NAME"* ]]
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

@test "connect without local Studio fails without contacting Platform" {
  export TOWER_ACCESS_TOKEN=stub
  run "$BATS_TEST_DIRNAME/../opencode-studio" connect missing
  [ "$status" -ne 0 ]
  [[ "$output" == *"no locally managed Studio"* ]]
}
