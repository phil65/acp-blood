# acp-blood

ACP v2 in Blood. `blood guide` prints the language guide; `blood check` and `blood test` are the checks.

| File | Holds |
|---|---|
| `schema.blood`, `methods.blood`, `roundtrip.blood` | **generated** by `tools/generate.py`; never edit |
| `wire.blood` | helpers of the generated codecs: lenient fields, unions, unknown members |
| `peer.blood` | framing and JSON-RPC, without I/O |
| `agent.blood`, `client.blood` | the two ends over stdio |

`tools/check.sh` runs every check (about two minutes), CI included: generated files, `blood check`, `lint` and `test`,
the codec round trip (random valid values of every type), both examples, and the
[acp-tck](https://github.com/agentclientprotocol/acp-tck) conformance kit.

`.repodeck.toml` lists the upstream sources to watch (ACP schemas, Rust SDK, TCK, Blood) with their pins, for
[repodeck](https://github.com/phil65/repodeck).

## Updating the schema

`python3 -I tools/generate.py --fetch COMMIT` downloads both schemas, writes `schema/COMMIT` and generates the code.
The generator stops at shapes its codecs would get wrong. `tools/patch_fields.txt` lists the fields where omitted,
`null` and a value differ; it comes from `MaybeUndefined` in the Rust schema crate, because JSON Schema cannot say it.

## Specs

| Spec | URL | Targets | Code | Update check |
|---|---|---|---|---|
| ACP v2 (unstable schema) | https://github.com/agentclientprotocol/agent-client-protocol/tree/main/schema/v2 | commit in `schema/COMMIT` (2026-12-22) | `schema/v2/` | newer commits on `schema/v2` |
