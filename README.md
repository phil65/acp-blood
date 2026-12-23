# acp-blood

The [Agent Client Protocol](https://agentclientprotocol.com) v2 for [Blood](https://github.com/anomalyco/blood):
types, JSON codecs, and both ends of a stdio connection. An experiment, written against Blood 0.0.19;
both Blood and ACP v2 still change.

## An agent

`acp.serve` calls your handler with typed events. Everything the handler queues is written after it returns.

```blood
pub fn main() fails { std.sys.IoError } {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let state = State {}
        acp.serve(mut state) { mut s, move event, mut agent => s.on(event, mut agent) }?
    }
}
```

[`examples/echo_agent.blood`](examples/echo_agent.blood) is a whole agent with sessions, replay, cancellation
and permission requests.

## A client

`acp.Client` starts an agent as a child process. Typed methods such as `new_session` wait for their
answer; `next` gives the events that arrive in between. See [`examples/ask.blood`](examples/ask.blood).

```sh
blood build --dev acp.echo.main -o build/echo-agent
blood build --dev acp.ask.main -o build/ask
build/ask "hello there" build/echo-agent
```

## Not there yet

- HTTP and WebSocket transports, and the proxy methods (their types exist)
- ACP v1
- The agent's stderr is discarded

## License

MIT
