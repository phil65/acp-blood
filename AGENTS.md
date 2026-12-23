# acp-blood

ACP v2 in Blood. `blood guide` prints the language guide; `blood check` and `blood test` are the checks.

| File | Holds |
|---|---|
| `schema.blood`, `methods.blood`, `roundtrip.blood` | **generated** by `tools/generate.py`; never edit |
| `wire.blood` | helpers of the generated codecs: lenient fields, unions, unknown members |
| `peer.blood` | framing and JSON-RPC, without I/O |
| `agent.blood`, `client.blood` | the two ends over stdio |

- Updating the schema: replace `schema/*.json`, run `python3 -I tools/generate.py`, then the codec check below.
  `tools/patch_fields.txt` lists the fields where omitted, `null` and a value differ. It comes from
  `MaybeUndefined` in the Rust schema crate, because JSON Schema cannot say it.
- Codec check: `blood build --dev acp.roundtrip.main -o build/roundtrip && python3 -I tools/roundtrip.py build/roundtrip [seed]`
- Conformance: [acp-tck](https://github.com/agentclientprotocol/acp-tck) with
  `--protocol-version 2 --cancel-prompt wait -- build/echo-agent`

## Specs

| Spec | URL | Targets | Code | Update check |
|---|---|---|---|---|
| ACP v2 (unstable schema) | https://github.com/agentclientprotocol/agent-client-protocol/tree/main/schema/v2 | commit `5ae7a2a51d74` (2026-12-22) | `schema/` | newer commits on `schema/v2` |
