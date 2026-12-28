# acp-blood

ACP v1 and v2 in Blood. `blood guide` prints the language guide; `blood check` and `blood test` are the checks.

| File | Holds |
|---|---|
| `schema*.blood`, `methods*.blood`, `examples/roundtrip.blood` | **generated** by `tools/generate.py`; never edit. v2 is `acp`, v1 is `acp.v1` |
| `wire.blood` | helpers of the generated codecs: lenient fields, unions, unknown members |
| `versions.blood`, `v1.blood` | version negotiation, and what `initialize` for a newer version means |
| `peer.blood` | framing and JSON-RPC, without I/O |
| `agent.blood`, `client.blood`, `proxy.blood` | the two ends and the proxy, over stdio |
| `server.blood` (`acp.server`) | an agent over HTTP and WebSocket: one thread, one poll loop |
| `remote.blood` (`acp.remote`) | a client over HTTP and WebSocket: a task moves the messages of an ordinary `Client` |
| `net.blood`, `message.blood` (`acp.net`) | what the two share: sockets, TLS, WebSocket frames, and which stream a message belongs to |

`tools/check.sh` runs every check (about four minutes), CI included: generated files, `blood check`, `lint` and `test`,
the codec round trip (random valid values of every type), the examples over every
transport, the HTTP rules (`tools/http_check.py`), a proxy chain if the Rust conductor is installed, and the
[acp-tck](https://github.com/agentclientprotocol/acp-tck) conformance kit.

`.repodeck.toml` lists the upstream sources to watch (ACP schemas, Rust SDK, TCK, Blood) with their pins, and the
recurring jobs with their steps (`[[tasks]]`, e.g. `sync-schema`: look there before a sync), for
[repodeck](https://github.com/phil65/repodeck).

## Updating the schema

`python3 -I tools/generate.py --fetch COMMIT` downloads both schemas, writes `schema/COMMIT` and generates the code.
The generator stops at shapes its codecs would get wrong. `tools/patch_fields_v*.txt` list the fields where omitted,
`null` and a value differ; they come from `MaybeUndefined` in the Rust schema crate, because JSON Schema cannot say it.
It also stops at a field that is not listed although its description says that `null` clears it; not all say so.

## Specs

| Spec | URL | Targets | Code | Update check |
|---|---|---|---|---|
| ACP v1 (unstable schema) | https://github.com/agentclientprotocol/agent-client-protocol/tree/main/schema/v1 | commit in `schema/COMMIT` | `schema/v1/` | newer commits on `schema/v1` |
| ACP v2 (unstable schema) | https://github.com/agentclientprotocol/agent-client-protocol/tree/main/schema/v2 | commit in `schema/COMMIT` | `schema/v2/` | newer commits on `schema/v2` |
| ACP over HTTP and WebSocket | https://agentclientprotocol.com/rfds/streamable-http-websocket-transport | the behaviour of `agent-client-protocol-http` in the Rust SDK release in `.repodeck.toml` | `server.blood`, `remote.blood`, `message.blood` | newer releases of the Rust SDK |
| Proxy chains | https://agentclientprotocol.com/rfds/proxy-chains | commit in `.repodeck.toml` | `proxy.blood` | the RFD's revision history |
| MCP over ACP | https://agentclientprotocol.com/rfds/mcp-over-acp | `schema/COMMIT` | `McpAnswer` in `wire.blood` | as the schemas |
