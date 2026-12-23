#!/bin/sh
# Every check of this repository. The conformance kit runs through `uvx`; $TCK can name a local copy.
set -eu
cd "$(dirname "$0")/.."
tck=${TCK:-"uvx --from git+https://github.com/agentclientprotocol/acp-tck@v0.6.0 acp-tck"}

python3 -I tools/generate.py --check
blood check
blood lint
blood test
for p in roundtrip:roundtrip echo:echo-agent ask:ask; do
    blood build --dev "acp.${p%:*}.main" -o "build/${p#*:}"
done
for seed in 1 2 3 4 5 6; do python3 -I tools/roundtrip.py build/roundtrip $seed; done
test "$(build/ask 'hello there' build/echo-agent)" = "hello there"
test "$(build/ask ask build/echo-agent)" = allowed
test "$(build/ask 'hello there' build/echo-agent --v1)" = "hello there"
test "$(build/ask ask build/echo-agent --v1)" = allowed

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
for v in 1 2; do
    $tck --protocol-version $v --agent-cwd "$work" --timeout 5 --test-timeout 20 --cancel-prompt wait -- "$PWD/build/echo-agent"
done
