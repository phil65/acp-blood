# acp-blood

The [Agent Client Protocol](https://agentclientprotocol.com) for [Blood](https://github.com/anomalyco/blood):
types, JSON codecs, clients, agents and proxies, in v1 and v2, over stdio, HTTP and WebSocket. An
experiment, written against Blood 0.0.30; both Blood and ACP v2 still change.

## Install

In your `package.blood`, with the grants that Blood wants for what the library itself uses:

```blood
deps: [Dep { name: "acp", source: .Git { url: "https://github.com/phil65/acp-blood", branch: "main" }, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler, .Stdio] }]
grants: [
    Grant { source: .Blood, via: ["acp", "http"], caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    Grant { source: .Blood, via: ["acp", "http", "schedule"], caps: [.Clock] }
    Grant { source: .Blood, via: ["acp", "tls"], caps: [.Fs] }
    Grant { source: .Blood, via: ["acp", "tls.io"], caps: [.Fs, .Net] }
]
```

## An agent

`acp.serve` calls your handler with typed events. Everything the handler queues is written after it returns.

```blood
pub fn main() fails { std.sys.IoError } {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let state = State {}
        acp.serve(mut state, [2]) { mut s, move event, mut agent => s.on(event, mut agent) }?
    }
}
```

The list names the protocol versions the handler speaks. With `[1, 2]` the library picks one during
`initialize`, and a v1 connection gives `V1Call` and `V1Note` with the types of `acp.v1`.

`acp.server.serve` takes the same handler and serves it over HTTP and WebSocket. Clients reach it as
`localhost` or by IP address; put any other name into `Options.hosts`, and the origins of web pages that may
connect into `Options.origins`.

[`examples/echo_agent.blood`](examples/echo_agent.blood) is a whole agent with sessions, replay, cancellation
and permission requests, for both versions and all transports.

## A client

`acp.Client` starts an agent as a child process, and `acp.remote.connect` gives the same client for a URL.
Typed methods such as `new_session` wait for their answer; `next` gives the events that arrive in
between. See [`examples/ask.blood`](examples/ask.blood).

A program that uses `acp.remote` provides `http.DnsLookup` and a `tls.Tls`: `tls.Unaudited` is Blood's own, and
`tls.Disabled` allows no `https`. So it has `http` and `tls` among its own `deps`, with the `caps` of their
grants above. Blood then wants those two grants gone.

```sh
blood build --dev acp.echo.main -o build/echo-agent
blood build --dev acp.ask.main -o build/ask
build/ask "hello there" build/echo-agent
build/echo-agent --http 8080 &
build/ask "hello there" ws://127.0.0.1:8080
```

## A proxy

`acp.serve_proxy` runs a component of a [proxy chain](https://agentclientprotocol.com/rfds/proxy-chains):
its handler sees every message in both directions and may change, answer or add some. A conductor
starts it, such as the one of the Rust SDK. See [`examples/prefix_proxy.blood`](examples/prefix_proxy.blood).

## What is covered

| | |
|---|---|
| Schema | every type and method of the unstable v1 and v2 schemas, which include the stable ones |
| Versions | negotiation on both sides, with the fallback to v1 |
| Client and agent | stdio, Streamable HTTP and WebSocket; `https` and `wss` for the client |
| Proxy | `proxy/initialize`, `proxy/successor`, cancellation from hop to hop, over stdio |
| MCP over ACP | the `mcp/message` calls and their answers, for clients, agents and proxies |

It is checked with the [conformance kit](https://github.com/agentclientprotocol/acp-tck) in both versions,
and by hand against the server, the client and the conductor of the Rust SDK 5.10.

## What is not

- HTTP/2, which the specification asks for: both sides speak HTTP/1.1. A reverse proxy can add HTTP/2 and TLS in front of the server, which has neither.
- A conductor. Chains need one from elsewhere.
- MCP itself: what is inside `mcp/message` is plain JSON here.
- Resuming a broken HTTP connection. The client reports it, and also does not follow redirects or use an HTTP proxy.
- The agent's stderr, which the client discards.

The client connects to new addresses one at a time, and moves no other messages meanwhile. Blood's TLS has had no audit.

## License

MIT
