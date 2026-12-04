"""Message broker (ActiveMQ/AMQ over STOMP), Fuse/Camel (Jolokia) and DB2 connections.

``StompBroker`` is a test double that speaks STOMP 1.2 over a real TCP socket (CONNECT, SEND with receipts,
SUBSCRIBE with client-individual ACK, UNSUBSCRIBE, DISCONNECT, ERROR on a bad login). The Jolokia double
answers the read/search requests Fuse and ActiveMQ answer. The DB2 double records the CLI connection string and
answers the SYSCAT queries from SQLite. None of them is a real ActiveMQ, Fuse or DB2 server.
"""

from __future__ import annotations

import json
import socket
import sqlite3
import sys
import threading
import types

import httpx
import pytest

from aai.integrations import messaging as mq
from aai.integrations.database import DbSession, db2_dsn, validate_database
from conftest import act


class StompBroker:
    def __init__(self, password: str = "s3cret") -> None:
        self.password = password
        self.queues: dict[str, list[tuple[dict[str, str], bytes]]] = {}
        self.acks: list[str] = []
        self.frames: list[str] = []
        self.srv = socket.socket()
        self.srv.bind(("127.0.0.1", 0))
        self.srv.listen(5)
        self.port = self.srv.getsockname()[1]
        self._n = 0
        threading.Thread(target=self._accept, daemon=True).start()

    def _accept(self) -> None:
        while True:
            try:
                conn, _ = self.srv.accept()
            except OSError:
                return
            threading.Thread(target=self._serve, args=(conn,), daemon=True).start()

    @staticmethod
    def _frames(conn: socket.socket):
        buf = b""
        while True:
            buf = buf.lstrip(b"\r\n")
            end = buf.find(b"\n\n")
            if end >= 0:
                lines = buf[:end].decode().split("\n")
                h = {mq._unesc(k): mq._unesc(v) for k, v in (ln.split(":", 1) for ln in lines[1:] if ":" in ln)}
                start = end + 2
                stop = start + int(h["content-length"]) if "content-length" in h else buf.find(b"\x00", start)
                if stop >= 0 and len(buf) > stop:
                    yield lines[0], h, buf[start:stop]
                    buf = buf[stop + 1:]
                    continue
            chunk = conn.recv(65536)
            if not chunk:
                return
            buf += chunk

    def _serve(self, conn: socket.socket) -> None:
        send = lambda cmd, h, body=b"": conn.sendall(mq.encode_frame(cmd, h, body))  # noqa: E731
        sub = None
        for cmd, h, body in self._frames(conn):
            self.frames.append(cmd)
            if cmd == "CONNECT":
                if h.get("login") != "aai" or h.get("passcode") != self.password:
                    send("ERROR", {"message": "User name [aai] or password is invalid."})
                    conn.close()
                    return
                send("CONNECTED", {"version": "1.2", "server": "ActiveMQ/double"})
            elif cmd == "SEND":
                self._n += 1
                hdrs = {k: v for k, v in h.items() if k not in ("receipt", "content-length")}
                hdrs["message-id"] = f"ID:double-{self._n}"
                self.queues.setdefault(h["destination"], []).append((hdrs, body))
                send("RECEIPT", {"receipt-id": h["receipt"]})
            elif cmd == "SUBSCRIBE":
                sub = h["id"]
                for i, (mh, mb) in enumerate(self.queues.get(h["destination"], [])):
                    send("MESSAGE", {**mh, "subscription": sub, "ack": f"ack-{mh['message-id']}"}, mb)
            elif cmd == "ACK":
                self.acks.append(h["id"])
                for dest, msgs in self.queues.items():
                    self.queues[dest] = [m for m in msgs if f"ack-{m[0]['message-id']}" != h["id"]]
            elif cmd == "DISCONNECT":
                send("RECEIPT", {"receipt-id": h["receipt"]})
                conn.close()
                return

    def close(self) -> None:
        self.srv.close()


@pytest.fixture
def broker():
    b = StompBroker()
    yield b
    b.close()


def jolokia_double(seen: list[dict]):
    routes = {'org.apache.camel:context="fleet",type=routes,name="trip-approved"':
              {"RouteId": "trip-approved", "State": "Started", "ExchangesTotal": 12, "ExchangesFailed": 1,
               "MeanProcessingTime": 8, "LastExchangeFailureTimestamp": "2026-12-01T10:00:00Z"}}
    queues = {"org.apache.activemq:type=Broker,brokerName=amq,destinationType=Queue,destinationName=TRIP.APPROVED":
              {"Name": "TRIP.APPROVED", "QueueSize": 3, "ConsumerCount": 1, "EnqueueCount": 40, "DequeueCount": 37}}

    def handler(req: httpx.Request) -> httpx.Response:
        if req.headers.get("authorization") is None:
            return httpx.Response(401)
        body = json.loads(req.content)
        seen.append(body)
        if body["type"] == "version":
            return httpx.Response(200, json={"status": 200, "value": {"agent": "2.1.0"}})
        if body["type"] == "search":
            src = routes if "camel" in body["mbean"] else queues if "destinationType=Queue" in body["mbean"] else {}
            return httpx.Response(200, json={"status": 200, "value": list(src)})
        if body["type"] == "read":
            v = {**routes, **queues}.get(body["mbean"])
            return httpx.Response(200, json={"status": 200 if v else 404, "value": v, "error": "not found"})
        return httpx.Response(200, json={"status": 400, "error": "unsupported"})
    return httpx.MockTransport(handler)


def test_broker_config_validation():
    ok = mq.validate_message_broker({"host": "amq-test", "username": "aai", "destinations": "/queue/TRIP.*, /topic/FLEET"})
    assert ok["port"] == 61613 and ok["destinations"] == ["/queue/TRIP.*", "/topic/FLEET"] and not ok["allow_send"]
    assert ok["allow_receive"] is True
    for bad, msg in [({"host": "amq", "destinations": ["TRIP"]}, "must start with"),
                     ({"host": "amq"}, "destinations"), ({}, "host"),
                     ({"host": "amq", "destinations": ["/queue/A"], "environment": "production", "allow_send": True},
                      "never allowed on a production"),
                     ({"management_url": "fuse:8181"}, "Jolokia URL")]:
        with pytest.raises(mq.MessagingError, match=msg):
            mq.validate_message_broker(bad)
    prod = mq.validate_message_broker({"host": "amq", "destinations": ["/queue/A"], "environment": "production"})
    assert prod["allow_receive"] is False
    with pytest.raises(PermissionError):
        mq.check_destination(ok, "/queue/PAYROLL")
    with pytest.raises(mq.MessagingError):
        mq.check_destination(ok, "/queue/TRIP.A\nreceipt:x")


def test_stomp_client_round_trip_escaping_and_bad_login(broker):
    c = mq.StompClient("127.0.0.1", broker.port, username="aai", password="s3cret", timeout=5)
    assert c.server == "ActiveMQ/double"
    c.send("/queue/TRIP.APPROVED", "رحلة 42 approved\x00?".encode(), {"trip-id": "42", "note": "a:b\nc"})
    c.send("/queue/TRIP.APPROVED", b"second")
    msgs = c.receive("/queue/TRIP.APPROVED", max_messages=5, wait=1)
    c.close()
    assert [m["body"] for m in msgs] == ["رحلة 42 approved\x00?".encode(), b"second"]  # content-length keeps NUL
    assert msgs[0]["headers"]["note"] == "a:b\nc" and msgs[0]["headers"]["trip-id"] == "42"
    assert broker.acks == ["ack-ID:double-1", "ack-ID:double-2"] and broker.queues["/queue/TRIP.APPROVED"] == []
    assert broker.frames[-1] == "DISCONNECT"
    with pytest.raises(mq.StompError, match="password is invalid"):
        mq.StompClient("127.0.0.1", broker.port, username="aai", password="wrong", timeout=5)


def test_jolokia_routes_queues_and_read_only():
    seen: list[dict] = []
    cfg = mq.validate_message_broker({"management_url": "http://fuse-test:8181/hawtio/jolokia",
                                      "management_username": "admin"})
    t = jolokia_double(seen)
    routes = mq.camel_routes(cfg, "pw", transport=t)
    assert routes == [{"context": "fleet", "route": "trip-approved", "state": "Started", "exchanges": 12, "failed": 1,
                       "mean_ms": 8, "last_failure": "2026-12-01T10:00:00Z"}]
    assert mq.queue_stats(cfg, "pw", transport=t)[0] == {"queue": "TRIP.APPROVED", "depth": 3, "consumers": 1,
                                                          "enqueued": 40, "dequeued": 37}
    with pytest.raises(PermissionError, match="read-only"):
        mq.jolokia(cfg, "pw", {"type": "exec", "mbean": "x", "operation": "stop"}, transport=t)
    assert {r["type"] for r in seen} == {"search", "read"}


def test_agent_tests_integration_end_to_end(factory, fake_server, broker, monkeypatch):
    seen: list[dict] = []
    monkeypatch.setattr(mq, "JOLOKIA_TRANSPORT", jolokia_double(seen))
    o = factory.orchestrator
    pid = o.create_project(name="Fleet", created_by="admin", automation_mode="fully_automatic")
    assert factory.adapter_status()["message_broker"][0] is False
    ok, missing = factory.catalog.availability("messaging_integration_testing")
    assert not ok and missing == ["message_broker"]
    cfg = {"product": "fuse", "host": "127.0.0.1", "port": broker.port, "username": "aai",
           "destinations": ["/queue/TRIP.*"], "management_url": "http://fuse-test:8181/hawtio/jolokia"}
    cid = factory.connections.create(kind="message_broker", name="amq-test", project_id=pid, created_by="admin",
                                     config=cfg, secret="s3cret")
    assert factory.connections.test(cid, actor="admin")[0]
    assert factory.catalog.availability("messaging_integration_testing")[0]
    fake_server.replies = [act("camel_routes"), act("mq_queue_stats"),
                           act("mq_send", destination="/queue/TRIP.REQUESTED", body='{"trip": 42}'),
                           act("finish", summary="sending is off")]
    tid = o.create_task(project_id=pid, title="Check trip route", agent_id="messaging_integration_testing",
                        created_by="admin")
    assert o.run_once() == "succeeded"
    text = json.dumps([e["data"] for e in o.events(tid)])
    assert "fleet/trip-approved: Started, exchanges 12, failed 1" in text and "TRIP.APPROVED: depth 3" in text
    assert "does not allow sending" in text and broker.queues == {}
    factory.connections.update(cid, actor="admin", config={**cfg, "allow_send": True})
    fake_server.replies = [act("mq_send", destination="/queue/TRIP.REQUESTED", body='{"trip": 42}',
                               headers={"test-run": "aai-1", "destination": "/queue/OTHER"}),
                           act("mq_send", destination="/queue/PAYROLL", body="x"),
                           act("mq_receive", destination="/queue/TRIP.REQUESTED", wait_seconds=1),
                           act("finish", summary="round trip ok")]
    tid = o.create_task(project_id=pid, title="Round trip", agent_id="messaging_integration_testing", created_by="admin")
    assert o.run_once() == "succeeded"
    text = json.dumps([e["data"] for e in o.events(tid)])
    assert "Sent 12 bytes to /queue/TRIP.REQUESTED" in text and "not in this connection's allowed" in text
    assert "1 message(s) from /queue/TRIP.REQUESTED" in text and "ID:double-1" in text and "aai-1" in text
    assert "/queue/OTHER" not in json.dumps(broker.frames) and "OTHER" not in str(broker.queues)
    acts = [(e["action"], e["result"]) for e in factory.audit.list(limit=200)]
    assert ("mq.send", "denied") in acts and ("mq.send", "ok") in acts and ("mq.receive", "ok") in acts


# --- IBM DB2 -------------------------------------------------------------------------------------------
class _Db2Double:
    """Stands in for ibm_db / ibm_db_dbi: SYSCAT views over SQLite, qmark parameters like the real driver."""

    def __init__(self) -> None:
        self.dsn = None
        self.options = None
        self.autocommit = None
        db = sqlite3.connect(":memory:", check_same_thread=False)
        db.executescript("""
            CREATE TABLE "SYSCAT.TABLES" (TABSCHEMA TEXT, TABNAME TEXT, TYPE TEXT);
            CREATE TABLE "SYSCAT.COLUMNS" (TABSCHEMA TEXT, TABNAME TEXT, COLNAME TEXT, TYPENAME TEXT, NULLS TEXT,
                                           KEYSEQ INTEGER, COLNO INTEGER);
            CREATE TABLE "SYSCAT.KEYCOLUSE" (TABSCHEMA TEXT, TABNAME TEXT, COLNAME TEXT, CONSTNAME TEXT);
            CREATE TABLE "SYSCAT.REFERENCES" (TABSCHEMA TEXT, TABNAME TEXT, CONSTNAME TEXT, REFTABNAME TEXT);
            INSERT INTO "SYSCAT.TABLES" VALUES ('FLEET', 'BUSES', 'T'), ('FLEET', 'DRIVERS', 'T'),
                                              ('FLEET', 'ACTIVE_TRIPS', 'V'), ('SYSIBM', 'SYSDUMMY1', 'T');
            INSERT INTO "SYSCAT.COLUMNS" VALUES ('FLEET', 'DRIVERS', 'ID', 'INTEGER', 'N', 1, 0),
                                               ('FLEET', 'DRIVERS', 'BUS_ID', 'INTEGER', 'Y', NULL, 1);
            INSERT INTO "SYSCAT.KEYCOLUSE" VALUES ('FLEET', 'DRIVERS', 'BUS_ID', 'FK_BUS');
            INSERT INTO "SYSCAT.REFERENCES" VALUES ('FLEET', 'DRIVERS', 'FK_BUS', 'BUSES');
        """)
        self.db = db

    def module(self):
        dbi = types.ModuleType("ibm_db_dbi")
        outer = self

        class Conn:
            def cursor(self):
                return outer.db.cursor()

            def set_autocommit(self, v):
                outer.autocommit = v

            def rollback(self):
                outer.db.rollback()

            def close(self):
                pass

        def connect(dsn, user="", password="", conn_options=None):
            outer.dsn, outer.options = dsn, conn_options
            outer.db.create_function("RTRIM", 1, lambda s: s.rstrip() if s else s)
            return Conn()

        dbi.connect = connect
        ibm = types.ModuleType("ibm_db")
        ibm.SQL_ATTR_QUERY_TIMEOUT = 0
        return ibm, dbi


def test_db2_connection_string_catalog_and_read_only_checks(monkeypatch):
    cfg = validate_database({"engine": "db2", "host": "db2-test.company.local", "database": "FLEETDB",
                             "username": "aai_ro", "schema": "fleet", "tls": True})
    assert cfg["port"] == 50000
    assert db2_dsn(cfg, "p;w{d") == ("DATABASE=FLEETDB;HOSTNAME=db2-test.company.local;PORT=50000;PROTOCOL=TCPIP;"
                                     "UID=aai_ro;PWD={p;w{d};SECURITY=SSL;CURRENTSCHEMA=FLEET;")
    double = _Db2Double()
    ibm, dbi = double.module()
    monkeypatch.setitem(sys.modules, "ibm_db", ibm)
    monkeypatch.setitem(sys.modules, "ibm_db_dbi", dbi)
    # the double keeps SYSCAT views as quoted SQLite tables, so map the real catalog names onto them
    real_run = DbSession.run
    monkeypatch.setattr(DbSession, "run", lambda self, sql, params=(), max_rows=None: real_run(
        self, sql.replace("SYSCAT.TABLES", '"SYSCAT.TABLES"').replace("SYSCAT.COLUMNS", '"SYSCAT.COLUMNS"')
        .replace("SYSCAT.KEYCOLUSE", '"SYSCAT.KEYCOLUSE"').replace("SYSCAT.REFERENCES", '"SYSCAT.REFERENCES"'),
        params, max_rows))
    s = DbSession(cfg, "pw")
    try:
        assert double.autocommit is False and double.options == {0: cfg["timeout_seconds"]}
        assert "PWD=pw;" in double.dsn
        assert s.tables() == [("FLEET.ACTIVE_TRIPS", "view"), ("FLEET.BUSES", "table"), ("FLEET.DRIVERS", "table")]
        cols = s.describe("drivers")
        assert cols == [{"column": "ID", "type": "INTEGER", "nullable": False, "primary_key": True, "references": None},
                        {"column": "BUS_ID", "type": "INTEGER", "nullable": True, "primary_key": False,
                         "references": "BUSES"}]
    finally:
        s.close()
    with pytest.raises(Exception, match="cannot contain"):
        db2_dsn(cfg, "bad}")
