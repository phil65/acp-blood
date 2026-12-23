#!/bin/sh
# Every check of this repository. The conformance kit runs through `uvx`; $TCK can name a local copy.
set -eu
cd "$(dirname "$0")/.."
tck=${TCK:-"uvx --from git+https://github.com/agentclientprotocol/acp-tck@v0.6.0 acp-tck"}

python3 -I tools/generate.py --check
blood check
blood lint
blood test
for p in roundtrip:roundtrip echo:echo-agent ask:ask prefix:prefix-proxy; do
    blood build --dev "acp.${p%:*}.main" -o "build/${p#*:}"
done
for seed in 1 2 3 4 5 6; do python3 -I tools/roundtrip.py build/roundtrip $seed; done

work=$(mktemp -d)
servers=
# shellcheck disable=SC2086 # several process IDs
trap 'kill $servers 2>/dev/null || true; rm -rf "$work"' EXIT
for v in "" --v1; do
    build/echo-agent $v --http 0 https://a.test >"$work/port$v" &
    servers="$servers $!"
    while ! [ -s "$work/port$v" ]; do sleep 0.1; done
    port=$(cat "$work/port$v")
    for agent in "build/echo-agent $v" "http://127.0.0.1:$port" "ws://127.0.0.1:$port"; do
        # shellcheck disable=SC2086 # the agent's argument is a word of its own
        test "$(build/ask 'hello there' $agent)" = "hello there"
        # shellcheck disable=SC2086
        test "$(build/ask ask $agent)" = allowed
    done
done
python3 -I tools/http_check.py "$(cat "$work/port")" https://a.test
# The Rust SDK's conductor, when it is there: cargo install agent-client-protocol-conductor --features unstable_protocol_v2
if conductor=$(command -v agent-client-protocol-conductor); then
    for v in "" " --v1"; do
        said=$(build/ask "hello there" "$conductor" agent "$PWD/build/prefix-proxy A" "$PWD/build/prefix-proxy B" "$PWD/build/echo-agent$v")
        test "$said" = "BAhello there"
    done
fi

for v in 1 2; do
    $tck --protocol-version $v --agent-cwd "$work" --timeout 5 --test-timeout 20 --cancel-prompt wait -- "$PWD/build/echo-agent"
done
