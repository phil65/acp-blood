"""Checks what an ACP server over HTTP answers, rule by rule: `http_check.py PORT [ORIGIN]`.

The rules are those of the Rust crate `agent-client-protocol-http` 5.10.0, so this also passes against
its server when that serves this repository's echo agent. With the
ORIGIN that the server allows it also checks what only this repository's does. Only the standard
library is needed.
"""

import base64
import http.client
import json
import os
import socket
import sys
import time

PORT = int(sys.argv[1])
INIT = {
    "jsonrpc": "2.0",
    "id": 1,
    "method": "initialize",
    "params": {"protocolVersion": 2, "info": {"name": "check", "version": "1"}},
}
failed = 0


def check(name, got, want):
    global failed
    if got != want:
        failed += 1
        print(f"{name}: got {got!r}, want {want!r}")


def request(method, body=None, path="/acp", **headers):
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    named = {k.replace("_", "-"): v for k, v in headers.items()}
    c.request(method, path, body, named)
    r = c.getresponse()
    return r.status, {k.lower(): v for k, v in r.getheaders()}, r.read()


def post(message, **headers):
    body = message if isinstance(message, (str, bytes)) else json.dumps(message)
    return request("POST", body, content_type="application/json", **headers)


def connect():
    status, headers, body = post(INIT)
    check("initialize", (status, json.loads(body)["result"]["protocolVersion"]), (200, 2))
    return headers["acp-connection-id"]


class Events:
    """One event stream."""

    def __init__(self, connection, session=None):
        self.c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
        headers = {"accept": "text/event-stream", "acp-connection-id": connection}
        if session:
            headers["acp-session-id"] = session
        self.c.request("GET", "/acp", headers=headers)
        self.r = self.c.getresponse()
        self.status = self.r.status

    def next(self):
        while line := self.r.readline():
            if line.startswith(b"data:"):
                return json.loads(line[5:])
        return None

    def close(self):
        # The response holds the socket as well.
        self.r.close()
        self.c.close()


def call(n, method, **params):
    return {"jsonrpc": "2.0", "id": n, "method": method, "params": params}


def eventually(name, probe, want):
    """For what the server only learns a little later, such as a reader that left."""
    for _ in range(50):
        if (got := probe()) == want:
            return
        time.sleep(0.05)
    check(name, got, want)


def own_rules(origin, upgrade):
    headers = post(INIT, origin=origin)[1]
    check("initialize for a web page", headers.get("access-control-allow-origin"), origin)
    status, refused, _ = post(INIT, origin="https://b.test")
    check("a page of another site", (status, refused.get("access-control-allow-origin")), (403, None))
    for method in ("GET", "DELETE", "OPTIONS"):
        check(f"{method} by a page of another site", request(method, origin="https://b.test", accept="text/event-stream", acp_connection_id="x")[0], 403)
        check(f"{method} for another host", request(method, host="b.test", accept="text/event-stream", acp_connection_id="x")[0], 403)
    check("another host", post(INIT, host=f"b.test:{PORT}")[0], 403)
    for host in ("localhost", f"LOCALHOST:{PORT}", f"[::1]:{PORT}", "192.0.2.1"):
        check(f"as {host}", post(INIT, host=host)[0], 200)
    check("a page on this computer", post(INIT, origin="http://localhost:3000")[0], 200)
    check("health for another host", request("GET", path="/health", host="b.test")[0], 200)
    status = request("POST", json.dumps(INIT), content_type="Application/JSON; charset=utf-8")[0]
    check("content type in capitals", status, 200)
    check("another content type", request("POST", "{}", content_type="application/json-seq")[0], 415)

    def accepting(*lines):
        s = socket.create_connection(("127.0.0.1", PORT), 5)
        listed = "".join(f"Accept: {line}\r\n" for line in lines)
        s.sendall(f"GET /acp HTTP/1.1\r\nHost: localhost\r\n{listed}Acp-Connection-Id: {headers['acp-connection-id']}\r\n\r\n".encode())
        return s.recv(100).split()[1]

    check("Accept without events", accepting("application/json", "*/*"), b"406")
    check("Accept in two lines", accepting("application/json", "Text/Event-Stream"), b"200")

    # Who has nothing more to say still gets the answer.
    s = socket.create_connection(("127.0.0.1", PORT), 5)
    s.sendall(b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n" * 2)
    s.shutdown(socket.SHUT_WR)
    check("half-closed", s.makefile("rb").read().count(b"\r\n\r\nok"), 2)

    # Who does not read gets no more requests in, and loses nothing.
    s = socket.create_connection(("127.0.0.1", PORT), 5)
    s.settimeout(0.5)
    ask = b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n"
    sent, block = 0, ask * 2000
    try:
        while sent < 200_000_000:
            sent += s.send(block[sent % len(ask) :])
    except TimeoutError:
        pass
    check("a client that does not read is held up", sent < 200_000_000, True)
    s.settimeout(5)
    want, got, tail = sent // len(ask), 0, b""
    while got < want:
        data = tail + s.recv(1 << 20)
        got += data.count(b"\r\n\r\nok")
        tail = data[-5:] if not data.endswith(b"\r\n\r\nok") else b""
    check("and gets all of it", got, want)

    head, key = upgrade.rsplit(" ", 1)
    for wrong in ("", "not-a-key", key.strip()[4:]):
        s = socket.create_connection(("127.0.0.1", PORT), 5)
        s.sendall(f"{head} {wrong}\r\n\r\n".encode())
        check(f"WebSocket key {wrong!r}", s.recv(100).split()[1], b"400")

    s = socket.create_connection(("127.0.0.1", PORT), 5)
    s.sendall(f"{upgrade}\r\n".encode() + b"\x01\x81\0\0\0\0{" + b"\x82\x81\0\0\0\0x")
    check("binary amid text", s.makefile("rb").read()[-4:], b"\x88\x02\x03\xea")

    s = socket.create_connection(("127.0.0.1", PORT), 5)
    s.sendall(f"{upgrade}\r\n".encode() + b"\x02\x81\0\0\0\0x" + b"\x81\x81\0\0\0\0{")
    check("text amid binary", s.makefile("rb").read()[-4:], b"\x88\x02\x03\xea")


def main():
    # What is refused before any connection matters.
    check("health", request("GET", path="/health")[::2], (200, b"ok"))
    check("other path", request("GET", path="/other")[0], 404)
    check("content type", request("POST", "{}", content_type="text/plain")[0], 415)
    check("not UTF-8", post(b'"\xff"')[0], 400)
    status, _, body = post([INIT])
    answer = json.loads(body)
    check("batch", (status, answer["id"], answer["error"]["code"]), (400, None, -32600))
    check("no connection", post(call(2, "session/new"))[0], 400)
    check("unknown connection", post(call(2, "session/new"), acp_connection_id="x")[0], 404)
    # The length alone is enough to refuse it.
    c = http.client.HTTPConnection("127.0.0.1", PORT, timeout=5)
    c.putrequest("POST", "/acp")
    c.putheader("content-type", "application/json")
    c.putheader("content-length", str(16 * 1024 * 1024 + 1))
    c.endheaders()
    check("too large", c.getresponse().status, 413)
    check("method", request("PUT", "{}")[0], 405)
    check("events: accept", request("GET", acp_connection_id="x")[0], 406)
    check("events: no connection", request("GET", accept="text/event-stream")[0], 400)
    check("events: unknown", request("GET", accept="text/event-stream", acp_connection_id="x")[0], 404)
    check("delete: no connection", request("DELETE")[0], 400)
    check("delete: unknown", request("DELETE", acp_connection_id="x")[0], 404)

    # A refused `initialize` leaves no connection.
    status, headers, body = post(call(1, "initialize", protocolVersion="?"))
    check("bad initialize", (status, "acp-connection-id" in headers, "error" in json.loads(body)), (200, False, True))

    # An ID that v2 does not allow comes back as `null`, for later requests as well.
    status, headers, body = post(INIT | {"id": 2**53})
    answer = json.loads(body)
    check("bad ID", (status, "acp-connection-id" in headers, answer["id"], answer["error"]["code"]), (200, False, None, -32600))

    # Requests sent at once are answered in order.
    s = socket.create_connection(("127.0.0.1", PORT), 5)
    body = json.dumps(INIT).encode()
    first = f"POST /acp HTTP/1.1\r\nHost: localhost\r\nContent-Type: application/json\r\nContent-Length: {len(body)}\r\n\r\n"
    start = time.monotonic()
    s.sendall(first.encode() + body + b"GET /health HTTP/1.1\r\nHost: x\r\n\r\n")
    got = b""
    while got.count(b"HTTP/1.1 200") < 2 and (more := s.recv(4096)):
        got += more
    check("pipelined", (got.count(b"HTTP/1.1 200"), time.monotonic() - start < 0.4), (2, True))

    # A session, with everything where it belongs.
    a = connect()
    general = Events(a)
    check("events", (general.status, general.r.getheader("acp-connection-id")), (200, a))
    check("second reader", Events(a).status, 409)
    # A repeated `initialize` stays on its connection.
    status, headers, _ = post(INIT | {"id": "again"}, acp_connection_id=a)
    check("repeated initialize", (status, "acp-connection-id" in headers), (202, False))
    answer = general.next()
    check("its answer", (answer["id"], answer["result"]["protocolVersion"]), ("again", 2))
    check("initialize for no connection", post(INIT, acp_connection_id="x")[0], 404)
    check("new", post(call(2, "session/new", cwd="/tmp", mcpServers=[]), acp_connection_id=a)[0], 202)
    session = general.next()["result"]["sessionId"]
    text = [{"type": "text", "text": "one two"}]
    check("no session", post(call(3, "session/prompt", prompt=text), acp_connection_id=a)[0], 400)
    clash = post(call(3, "session/prompt", sessionId="x", prompt=text), acp_connection_id=a, acp_session_id=session)
    check("other session", clash[0], 400)
    odd = post(call(3, "session/prompt", sessionId=1, prompt=text), acp_connection_id=a, acp_session_id=session)
    check("session is no string", odd[0], 400)
    stream = Events(a, session)
    check("session events", (stream.status, stream.r.getheader("acp-session-id")), (200, session))
    # The session of the header reaches the agent.
    check("prompt", post(call(3, "session/prompt", prompt=text), acp_connection_id=a, acp_session_id=session)[0], 202)
    check("prompt's answer", stream.next()["id"], 3)
    said = ""
    while (update := stream.next()["params"]["update"]).get("state") != "idle":
        if update["sessionUpdate"] == "agent_message_chunk":
            said += update["content"]["text"]
    check("turn", said, "one two")
    # An error about a session that does not exist goes to the connection.
    post(call(4, "session/prompt", sessionId="none", prompt=text), acp_connection_id=a)
    check("unknown session", general.next()["id"], 4)
    # What is no JSON is the agent's to answer.
    check("broken", post("{", acp_connection_id=a)[0], 202)
    check("broken's answer", general.next()["error"]["code"], -32700)
    check("later bad ID", post(call(2**53, "session/list"), acp_connection_id=a)[0], 202)
    answer = general.next()
    check("its answer", (answer["id"], answer["error"]["code"]), (None, -32600))

    # A stream waits for its reader, and a session nobody named is forgotten with it.
    stream.close()
    eventually("reader left", lambda: Events(a, session).status, 200)
    early = [Events(a, f"early-{i}") for i in range(16)]
    check("early streams", {e.status for e in early}, {200})
    check("one too many", Events(a, "early-16").status, 404)
    early[0].close()
    eventually("room again", lambda: Events(a, "early-17").status, 200)

    # Ending a session, then the connection.
    post(call(5, "session/delete", sessionId=session), acp_connection_id=a)
    got = Events(a, session)
    check("deleted", got.status in (200, 404, 409), True)
    check("delete", request("DELETE", acp_connection_id=a)[0], 202)
    check("the stream ends", general.next() is None or general.next() is None, True)
    check("gone", post(call(6, "session/new"), acp_connection_id=a)[0], 404)

    # WebSocket, by hand.
    s = socket.create_connection(("127.0.0.1", PORT), 5)
    f = s.makefile("rb")
    key = base64.b64encode(os.urandom(16)).decode()
    upgrade = f"GET /acp HTTP/1.1\r\nHost: localhost\r\nConnection: keep-alive, Upgrade\r\nUpgrade: WebSocket\r\nSec-WebSocket-Version: 13\r\nSec-WebSocket-Key: {key}\r\n"
    s.sendall(f"{upgrade}\r\n".encode())
    head = b""
    while not head.endswith(b"\r\n\r\n"):
        head += f.read(1)
    check("upgrade", (head.split()[1], b"acp-connection-id:" in head.lower()), (b"101", True))

    def send(op, data, fin=0x80):
        size = bytes([0x80 | len(data)]) if len(data) < 126 else b"\xfe" + len(data).to_bytes(2, "big")
        s.sendall(bytes([fin | op]) + size + b"\0\0\0\0" + data)

    def receive():
        op, size = f.read(2)
        if size == 126:
            size = int.from_bytes(f.read(2), "big")
        return op & 15, f.read(size)

    raw = json.dumps(INIT).encode()
    send(2, b"ignored")
    send(2, b"ignored ", fin=0)
    send(0, b"as ", fin=0)
    send(0, b"well")
    send(1, raw[:20], fin=0)
    send(9, b"ping")
    send(0, raw[20:])
    got = sorted([receive(), receive()])
    check("frames", [op for op, _ in got], [1, 10])
    check("over WebSocket", json.loads(got[0][1])["result"]["protocolVersion"], 2)
    send(1, b"[]")
    check("batch over WebSocket", json.loads(receive()[1])["error"]["code"], -32600)
    send(8, b"\x03\xe8")
    # A close frame, at most, and then the end.
    check("closed", f.read() in (b"", b"\x88\x02\x03\xe8"), True)

    s = socket.create_connection(("127.0.0.1", PORT), 5)
    s.sendall(f"{upgrade}Origin: https://example.com\r\n\r\n".encode())
    check("origin", s.recv(100).split()[1], b"403")

    if len(sys.argv) > 2:
        own_rules(sys.argv[2], upgrade)

    print(f"{failed} of the HTTP rules are broken" if failed else "every HTTP rule holds")
    sys.exit(failed > 0)


main()
