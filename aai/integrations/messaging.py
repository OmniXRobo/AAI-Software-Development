"""Message broker and integration platform connections: ActiveMQ / AMQ (STOMP) and Red Hat Fuse / Apache Camel.

Two independent parts, both optional within one ``message_broker`` connection:

* **Messaging** over STOMP 1.2, which ActiveMQ Classic, ActiveMQ Artemis and Red Hat AMQ 7 (the broker shipped
  with Fuse) all speak. A small built-in client is used, so no extra driver is installed. Agents can send a test
  message and receive messages from a queue to check an integration end to end.
* **Management** through Jolokia (the HTTP/JSON bridge to JMX that Fuse, Karaf, Artemis and ActiveMQ expose):
  the list of Camel routes with their state and exchange counters, and queue depths. Read only.

Safety: destinations must match the connection's ``destinations`` patterns; sending is off by default and never
allowed on production; receiving consumes messages, so it is also off on production; message bodies are size
limited and redacted before a model sees them; every send and receive is audited.
"""

from __future__ import annotations

import fnmatch
import re
import socket
import ssl
import time
from typing import Any

import httpx

from ..harness.tools import Tool, ToolContext, ToolRegistry, ToolResult
from ..security.redaction import redact_text

ENVIRONMENTS = ("development", "test", "uat", "production")
DEST = re.compile(r"^/(queue|topic)/[A-Za-z0-9_.\-:>*]{1,200}$")
MAX_BODY = 256_000


# Tests inject an httpx transport here (a Jolokia double); None means real HTTP.
JOLOKIA_TRANSPORT: httpx.BaseTransport | None = None


class MessagingError(ValueError):
    pass


def validate_message_broker(cfg: dict[str, Any]) -> dict[str, Any]:
    env = cfg.get("environment", "test")
    if env not in ENVIRONMENTS:
        raise MessagingError(f"environment must be one of {ENVIRONMENTS}")
    out: dict[str, Any] = {"environment": env, "product": str(cfg.get("product", "activemq")).strip() or "activemq"}
    host = str(cfg.get("host", "")).strip()
    if host:
        if any(c in host for c in "/ ;:"):
            raise MessagingError("'host' must be a host name or IP address")
        out.update({"host": host, "port": int(cfg.get("port") or 61613), "username": str(cfg.get("username", "")).strip(),
                    "vhost": str(cfg.get("vhost") or host), "tls": bool(cfg.get("tls", False))})
    mgmt = str(cfg.get("management_url", "")).strip().rstrip("/")
    if mgmt:
        if not re.match(r"^https?://[^\s/]+", mgmt):
            raise MessagingError("'management_url' must be the Jolokia URL, e.g. http://fuse-test:8181/hawtio/jolokia")
        out["management_url"] = mgmt
        out["management_username"] = str(cfg.get("management_username", "") or out.get("username", "")).strip()
        out["verify_tls"] = bool(cfg.get("verify_tls", True))
    if not host and not mgmt:
        raise MessagingError("Give the broker 'host' (STOMP), the 'management_url' (Jolokia), or both")
    dests = cfg.get("destinations") or []
    if isinstance(dests, str):
        dests = [d.strip() for d in dests.split(",")]
    dests = [d for d in dests if d]
    for d in dests:
        if not d.startswith(("/queue/", "/topic/")):
            raise MessagingError(f"destination pattern '{d}' must start with /queue/ or /topic/")
    if host and not dests:
        raise MessagingError("'destinations' is required: the queue/topic patterns agents may use, e.g. /queue/TRIP.*")
    out["destinations"] = dests
    out["allow_send"] = bool(cfg.get("allow_send", False))
    if out["allow_send"] and env == "production":
        raise MessagingError("Sending is never allowed on a production broker connection")
    out["allow_receive"] = bool(cfg.get("allow_receive", env != "production"))
    if out["allow_receive"] and env == "production":
        raise MessagingError("Receiving consumes messages, so it is not allowed on a production broker connection")
    out["timeout_seconds"] = max(1, min(120, int(cfg.get("timeout_seconds", 15))))
    return out


def check_destination(cfg: dict[str, Any], dest: str) -> str:
    dest = str(dest).strip()
    if not DEST.match(dest):
        raise MessagingError("Destination must look like /queue/NAME or /topic/NAME")
    if not any(fnmatch.fnmatchcase(dest, p) for p in cfg.get("destinations", [])):
        raise PermissionError(f"Destination {dest} is not in this connection's allowed destinations"
                              f" {cfg.get('destinations')}")
    return dest


# --- STOMP 1.2 ---------------------------------------------------------------------------------------
def _esc(v: str) -> str:
    return str(v).replace("\\", "\\\\").replace("\r", "\\r").replace("\n", "\\n").replace(":", "\\c")


def _unesc(v: str) -> str:
    out, i = [], 0
    while i < len(v):
        if v[i] == "\\" and i + 1 < len(v):
            out.append({"\\": "\\", "r": "\r", "n": "\n", "c": ":"}.get(v[i + 1], v[i + 1]))
            i += 2
        else:
            out.append(v[i])
            i += 1
    return "".join(out)


def encode_frame(command: str, headers: dict[str, Any], body: bytes = b"") -> bytes:
    lines = [command] + [f"{_esc(k)}:{_esc(v)}" for k, v in headers.items()]
    if body:
        lines.append(f"content-length:{len(body)}")
    return ("\n".join(lines) + "\n\n").encode("utf-8") + body + b"\x00"


class StompError(MessagingError):
    pass


class StompClient:
    """Minimal synchronous STOMP 1.2 client (CONNECT, SEND with receipt, SUBSCRIBE, ACK, DISCONNECT)."""

    def __init__(self, host: str, port: int, *, username: str = "", password: str | None = None, vhost: str = "",
                 tls: bool = False, timeout: float = 15.0) -> None:
        self.timeout = timeout
        sock = socket.create_connection((host, port), timeout=timeout)
        if tls:
            sock = ssl.create_default_context().wrap_socket(sock, server_hostname=host)
        self.sock = sock
        self.buf = b""
        self._receipt = 0
        headers = {"accept-version": "1.2", "host": vhost or host, "heart-beat": "0,0"}
        if username:
            headers["login"] = username
            headers["passcode"] = password or ""
        self._send("CONNECT", headers)
        cmd, h, body = self.read_frame()
        if cmd != "CONNECTED":
            raise StompError(f"Broker refused the connection: {h.get('message', cmd)} {body[:200]!r}")
        self.server = h.get("server", "")

    def _send(self, command: str, headers: dict[str, Any], body: bytes = b"") -> None:
        self.sock.sendall(encode_frame(command, headers, body))

    def read_frame(self, timeout: float | None = None) -> tuple[str, dict[str, str], bytes]:
        deadline = time.monotonic() + (self.timeout if timeout is None else timeout)
        while True:
            self.buf = self.buf.lstrip(b"\r\n")  # heart-beats
            head_end = self.buf.find(b"\n\n")
            if head_end >= 0:
                head = self.buf[:head_end].decode("utf-8").replace("\r", "").split("\n")
                command, headers = head[0], {}
                for line in head[1:]:
                    k, _, v = line.partition(":")
                    headers.setdefault(_unesc(k), _unesc(v))  # STOMP: the first repeated header wins
                start = head_end + 2
                if "content-length" in headers:
                    end = start + int(headers["content-length"])
                    if len(self.buf) > end:
                        body, self.buf = self.buf[start:end], self.buf[end + 1:]
                        return command, headers, body
                else:
                    nul = self.buf.find(b"\x00", start)
                    if nul >= 0:
                        body, self.buf = self.buf[start:nul], self.buf[nul + 1:]
                        return command, headers, body
            left = deadline - time.monotonic()
            if left <= 0:
                raise TimeoutError("No frame from the broker in time")
            self.sock.settimeout(left)
            try:
                chunk = self.sock.recv(65536)
            except socket.timeout:
                raise TimeoutError("No frame from the broker in time") from None
            if not chunk:
                raise StompError("The broker closed the connection")
            self.buf += chunk

    def _wait_receipt(self, rid: str) -> None:
        while True:
            cmd, h, body = self.read_frame()
            if cmd == "RECEIPT" and h.get("receipt-id") == rid:
                return
            if cmd == "ERROR":
                raise StompError(f"Broker error: {h.get('message', '')} {body[:300].decode('utf-8', 'replace')}")

    def send(self, destination: str, body: bytes, headers: dict[str, Any] | None = None) -> None:
        self._receipt += 1
        rid = f"aai-{self._receipt}"
        hdrs = {"destination": destination, "receipt": rid, "content-type": "text/plain;charset=utf-8",
                **(headers or {})}
        self._send("SEND", hdrs, body)
        self._wait_receipt(rid)

    def receive(self, destination: str, *, max_messages: int, wait: float) -> list[dict[str, Any]]:
        self._send("SUBSCRIBE", {"id": "aai-sub", "destination": destination, "ack": "client-individual"})
        out: list[dict[str, Any]] = []
        deadline = time.monotonic() + wait
        while len(out) < max_messages:
            left = deadline - time.monotonic()
            if left <= 0:
                break
            try:
                cmd, h, body = self.read_frame(timeout=left)
            except TimeoutError:
                break
            if cmd == "ERROR":
                raise StompError(f"Broker error: {h.get('message', '')}")
            if cmd != "MESSAGE":
                continue
            self._send("ACK", {"id": h.get("ack", h.get("message-id", ""))})
            out.append({"message_id": h.get("message-id"), "headers": {k: v for k, v in h.items() if k not in
                                                                         ("ack", "subscription")}, "body": body})
        self._send("UNSUBSCRIBE", {"id": "aai-sub"})
        return out

    def close(self) -> None:
        try:
            self._receipt += 1
            rid = f"aai-{self._receipt}"
            self._send("DISCONNECT", {"receipt": rid})
            self._wait_receipt(rid)
        except Exception:  # nosec B110 - best effort; the socket is closed below
            pass
        finally:
            self.sock.close()


def _client(cfg: dict[str, Any], secret: str | None) -> StompClient:
    if not cfg.get("host"):
        raise MessagingError("This connection has no broker host (management only)")
    return StompClient(cfg["host"], cfg["port"], username=cfg.get("username", ""), password=secret,
                       vhost=cfg.get("vhost", ""), tls=cfg.get("tls", False), timeout=cfg["timeout_seconds"])


# --- Jolokia (Fuse / Camel / broker management) --------------------------------------------------------
def jolokia(cfg: dict[str, Any], secret: str | None, request: dict[str, Any], *,
            transport: httpx.BaseTransport | None = None) -> Any:
    url = cfg.get("management_url")
    if not url:
        raise MessagingError("This connection has no management_url (Jolokia)")
    if request.get("type") not in ("read", "search", "list", "version"):
        raise PermissionError("Only read-only Jolokia requests are allowed")
    auth = (cfg.get("management_username", ""), secret or "") if cfg.get("management_username") else None
    with httpx.Client(timeout=cfg.get("timeout_seconds", 15), verify=cfg.get("verify_tls", True),
                      transport=transport or JOLOKIA_TRANSPORT) as c:
        r = c.post(url + "/", json=request, auth=auth, headers={"Origin": url})
    if r.status_code in (401, 403):
        raise MessagingError(f"Jolokia refused the credentials (HTTP {r.status_code})")
    r.raise_for_status()
    data = r.json()
    if data.get("status") != 200:
        raise MessagingError(f"Jolokia error: {data.get('error', data.get('status'))}")
    return data.get("value")


def camel_routes(cfg: dict[str, Any], secret: str | None, *, transport: httpx.BaseTransport | None = None
                 ) -> list[dict[str, Any]]:
    names = jolokia(cfg, secret, {"type": "search", "mbean": "org.apache.camel:type=routes,*"}, transport=transport)
    out = []
    for mbean in sorted(names or []):
        v = jolokia(cfg, secret, {"type": "read", "mbean": mbean, "attribute": [
            "RouteId", "State", "ExchangesTotal", "ExchangesFailed", "MeanProcessingTime", "LastExchangeFailureTimestamp"]},
            transport=transport) or {}
        ctx = re.search(r"context=([^,]+)", mbean)
        out.append({"context": ctx.group(1).strip('"') if ctx else "", "route": v.get("RouteId"),
                    "state": v.get("State"), "exchanges": v.get("ExchangesTotal"), "failed": v.get("ExchangesFailed"),
                    "mean_ms": v.get("MeanProcessingTime"), "last_failure": v.get("LastExchangeFailureTimestamp")})
    return out


def queue_stats(cfg: dict[str, Any], secret: str | None, *, transport: httpx.BaseTransport | None = None
                ) -> list[dict[str, Any]]:
    """Queue depths: ActiveMQ Classic (destinationType=Queue) or Artemis/AMQ 7 (component=addresses,...queue)."""
    names = jolokia(cfg, secret, {"type": "search", "mbean": "org.apache.activemq:type=Broker,*,destinationType=Queue"},
                    transport=transport) or []
    classic = bool(names)
    if not classic:
        names = jolokia(cfg, secret, {"type": "search", "mbean": "org.apache.activemq.artemis:*,subcomponent=queues"},
                        transport=transport) or []
    out = []
    for mbean in sorted(names):
        attrs = ["Name", "QueueSize", "ConsumerCount", "EnqueueCount", "DequeueCount"] if classic else \
            ["Name", "MessageCount", "ConsumerCount", "MessagesAdded", "MessagesAcknowledged"]
        v = jolokia(cfg, secret, {"type": "read", "mbean": mbean, "attribute": attrs}, transport=transport) or {}
        out.append({"queue": v.get("Name"), "depth": v.get(attrs[1]), "consumers": v.get("ConsumerCount"),
                    "enqueued": v.get(attrs[3]), "dequeued": v.get(attrs[4])})
    return out


def tester(cfg: dict[str, Any], secret: str | None) -> tuple[bool, str]:
    parts = []
    if cfg.get("host"):
        c = _client(cfg, secret)
        try:
            parts.append(f"STOMP connected to {c.server or cfg['host']}")
        finally:
            c.close()
    if cfg.get("management_url"):
        v = jolokia(cfg, secret, {"type": "version"})
        parts.append(f"Jolokia {v.get('agent', '?') if isinstance(v, dict) else '?'} reachable")
    return True, "; ".join(parts)


# --- agent tools ----------------------------------------------------------------------------------------
def _conn(ctx: ToolContext, args: dict[str, Any]) -> tuple[dict[str, Any], str | None]:
    store = ctx.services.get("connections")
    if store is None:
        raise RuntimeError("Connection store not available.")
    conn = store.for_project(ctx.project_id, "message_broker", args.get("connection") or None)
    return conn, store.secret(conn["id"])


def _audit(ctx: ToolContext, conn: dict[str, Any], action: str, details: dict[str, Any], result: str = "ok") -> None:
    audit = ctx.services.get("audit")
    if audit:
        audit.record(actor=f"agent:task{ctx.task_id}", actor_type="agent", action=action, project_id=ctx.project_id,
                     target=f"connection:{conn['id']}", details=details, result=result)


def _send(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    cfg = conn["config"]
    dest = check_destination(cfg, args["destination"])
    if cfg["environment"] == "production" or not cfg.get("allow_send"):
        _audit(ctx, conn, "mq.send", {"destination": dest}, result="denied")
        raise PermissionError(f"Broker connection '{conn['name']}' does not allow sending ({cfg['environment']},"
                              f" allow_send={cfg.get('allow_send')}).")
    body = str(args.get("body", "")).encode("utf-8")
    if len(body) > MAX_BODY:
        raise MessagingError(f"Message body is larger than {MAX_BODY // 1000} KB")
    headers = {str(k): str(v) for k, v in (args.get("headers") or {}).items()
               if re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", str(k)) and str(k).lower() not in
               ("destination", "receipt", "content-length", "transaction")}
    c = _client(cfg, secret)
    try:
        c.send(dest, body, headers)
    finally:
        c.close()
    _audit(ctx, conn, "mq.send", {"destination": dest, "bytes": len(body), "headers": sorted(headers)})
    return ToolResult(True, f"Sent {len(body)} bytes to {dest} on '{conn['name']}' (broker receipt received).",
                      {"destination": dest, "bytes": len(body)})


def _receive(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    cfg = conn["config"]
    dest = check_destination(cfg, args["destination"])
    if not cfg.get("allow_receive"):
        raise PermissionError(f"Broker connection '{conn['name']}' does not allow receiving (it consumes messages).")
    n = max(1, min(50, int(args.get("max_messages") or 10)))
    wait = max(0.5, min(float(cfg["timeout_seconds"]), float(args.get("wait_seconds") or 3)))
    c = _client(cfg, secret)
    try:
        msgs = c.receive(dest, max_messages=n, wait=wait)
    finally:
        c.close()
    _audit(ctx, conn, "mq.receive", {"destination": dest, "messages": len(msgs)})
    if not msgs:
        return ToolResult(True, f"No messages on {dest} within {wait:g} s.", {"messages": 0})
    lines = []
    for m in msgs:
        text = m["body"].decode("utf-8", "replace")
        lines.append(f"- {m['message_id']} {redact_text(str({k: v for k, v in m['headers'].items() if k != 'message-id'}))}"
                     f"\n  {redact_text(text if len(text) <= 2000 else text[:2000] + '...')}")
    return ToolResult(True, f"{len(msgs)} message(s) from {dest}:\n" + "\n".join(lines), {"messages": len(msgs)})


def _routes(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    routes = camel_routes(conn["config"], secret, transport=None)
    if not routes:
        return ToolResult(True, "No Camel routes found through Jolokia.", {"routes": 0})
    lines = [f"{r['context']}/{r['route']}: {r['state']}, exchanges {r['exchanges']}, failed {r['failed']},"
             f" mean {r['mean_ms']} ms" for r in routes]
    return ToolResult(True, "\n".join(lines), {"routes": len(routes),
                                              "failing": [r["route"] for r in routes if r["failed"]]})


def _queues(ctx: ToolContext, args: dict[str, Any]) -> ToolResult:
    conn, secret = _conn(ctx, args)
    qs = queue_stats(conn["config"], secret, transport=None)
    if not qs:
        return ToolResult(True, "No queues found through Jolokia.", {"queues": 0})
    return ToolResult(True, "\n".join(f"{q['queue']}: depth {q['depth']}, consumers {q['consumers']}, enqueued"
                                      f" {q['enqueued']}, dequeued {q['dequeued']}" for q in qs), {"queues": len(qs)})


def register(reg: ToolRegistry) -> None:
    s = {"type": "string"}
    conn = {"type": "string", "description": "Connection name (optional; default: the project's message broker)"}

    def obj(props: dict[str, Any], req: list[str]) -> dict[str, Any]:
        return {"type": "object", "properties": props, "required": req}

    reg.register(Tool("mq_send", "Send ONE test message to an allowed queue or topic (ActiveMQ/AMQ over STOMP)."
                      " Only on development/test brokers whose connection allows sending.",
                      obj({"destination": {"type": "string", "description": "/queue/NAME or /topic/NAME"},
                           "body": s, "headers": {"type": "object"}, "connection": conn}, ["destination", "body"]),
                      "external", _send))
    reg.register(Tool("mq_receive", "Receive (and acknowledge) up to max_messages from an allowed queue, waiting up to"
                      " wait_seconds. Consumes the messages; not available on production.",
                      obj({"destination": s, "max_messages": {"type": "integer"}, "wait_seconds": {"type": "number"},
                           "connection": conn}, ["destination"]), "external", _receive))
    reg.register(Tool("camel_routes", "List the Red Hat Fuse / Apache Camel routes with state and exchange counters"
                      " (read only, through Jolokia).", obj({"connection": conn}, []), "read", _routes))
    reg.register(Tool("mq_queue_stats", "Queue depths and consumer counts of the broker (read only, through Jolokia).",
                      obj({"connection": conn}, []), "read", _queues))
