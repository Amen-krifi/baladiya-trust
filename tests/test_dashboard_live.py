"""Tests for the dashboard's live listener against a real local WebSocket server.

The fake server copies the backend contract: Bearer token on the handshake,
HTTP 403 for a refused token, JSON events afterwards.
"""

import asyncio
import json
import threading
import time

import pytest
from websockets.asyncio.server import serve
from websockets.datastructures import Headers
from websockets.http11 import Response

from dashboard import live


class FakeEventServer:
    """ws://127.0.0.1:<port>/ws/municipalities/<id>/events/ accepting tokens in self.valid_tokens."""

    def __init__(self):
        self.valid_tokens = {"good"}
        self.clients = []
        self.handshakes = []
        self.loop = asyncio.new_event_loop()
        self.ready = threading.Event()
        self.thread = threading.Thread(target=self._run, daemon=True)
        self.thread.start()
        assert self.ready.wait(5)

    def _check(self, connection, request):
        auth = request.headers.get("Authorization", "")
        self.handshakes.append((request.path, auth))
        if auth.removeprefix("Bearer ") not in self.valid_tokens:
            return Response(403, "Forbidden", Headers(), b"")
        return None

    async def _handler(self, ws):
        self.clients.append(ws)
        try:
            await ws.wait_closed()
        finally:
            self.clients.remove(ws)

    def _run(self):
        asyncio.set_event_loop(self.loop)

        async def main():
            self.server = await serve(self._handler, "127.0.0.1", 0, process_request=self._check)
            self.port = self.server.sockets[0].getsockname()[1]
            self.ready.set()
            await self.server.serve_forever()

        try:
            self.loop.run_until_complete(main())
        except asyncio.CancelledError:
            pass

    @property
    def base(self):
        return f"http://127.0.0.1:{self.port}"

    def broadcast(self, event):
        async def send_all():
            for ws in list(self.clients):
                await ws.send(json.dumps(event) if not isinstance(event, str) else event)

        asyncio.run_coroutine_threadsafe(send_all(), self.loop).result(5)

    def drop_all(self):
        async def close_all():
            for ws in list(self.clients):
                await ws.close()

        asyncio.run_coroutine_threadsafe(close_all(), self.loop).result(5)

    def close(self):
        self.loop.call_soon_threadsafe(self.server.close)


def wait_for(condition, timeout=6.0):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if condition():
            return True
        time.sleep(0.05)
    return False


@pytest.fixture
def server():
    s = FakeEventServer()
    yield s
    s.close()


def make_feed(server, ids=("m1",), token="good", **kw):
    kw.setdefault("backoff", (0.1, 0.2))
    kw.setdefault("recv_tick", 0.1)
    return live.LiveFeed(server.base, list(ids), token, **kw).start()


# ---- helpers --------------------------------------------------------------------------
def test_ws_urls():
    assert live.ws_base("http://backend:8000/") == "ws://backend:8000"
    assert live.ws_base("https://api.example.tn") == "wss://api.example.tn"
    assert live.events_url("http://h:8000", "abc") == "ws://h:8000/ws/municipalities/abc/events/"


# ---- the listener ---------------------------------------------------------------------
def test_connects_with_bearer_header_and_receives_events(server):
    feed = make_feed(server, ids=("m1", "m2"))
    try:
        assert wait_for(lambda: feed.status() == live.LIVE and len(server.clients) == 2)
        assert {h for h in server.handshakes} == {
            ("/ws/municipalities/m1/events/", "Bearer good"),
            ("/ws/municipalities/m2/events/", "Bearer good")}
        server.broadcast({"event_type": "PROPOSAL_CREATED", "payload": {"category": "ROADS"}})
        assert wait_for(lambda: len(feed.poll()) == 2)  # one per connection
        seqs = [s for s, _ in feed.poll()]
        assert feed.poll(after_seq=seqs[0]) == feed.poll()[1:]
        assert feed.poll()[0][1]["event_type"] == "PROPOSAL_CREATED"
        assert "_received_at" in feed.poll()[0][1]
    finally:
        feed.stop()


def test_ignores_messages_that_are_not_json_objects(server):
    feed = make_feed(server)
    try:
        assert wait_for(lambda: len(server.clients) == 1)
        server.broadcast("not json")
        server.broadcast([1, 2])
        server.broadcast({"event_type": "OK"})
        assert wait_for(lambda: len(feed.poll()) == 1)
        assert feed.poll()[0][1]["event_type"] == "OK"
    finally:
        feed.stop()


def test_refused_token_waits_for_a_new_one(server):
    feed = make_feed(server, token="expired")
    try:
        assert wait_for(lambda: feed.status() == live.DENIED)
        time.sleep(0.5)
        tries = len(server.handshakes)
        time.sleep(0.5)
        assert len(server.handshakes) == tries  # no hammering with the same bad token
        feed.set_token("good")
        assert wait_for(lambda: feed.status() == live.LIVE)
        assert server.handshakes[-1][1] == "Bearer good"
    finally:
        feed.stop()


def test_reconnects_after_the_server_drops_the_connection(server):
    feed = make_feed(server)
    try:
        assert wait_for(lambda: len(server.clients) == 1)
        server.drop_all()
        assert wait_for(lambda: len(server.handshakes) >= 2 and feed.status() == live.LIVE)
        server.broadcast({"event_type": "AFTER_RECONNECT"})
        assert wait_for(lambda: any(e["event_type"] == "AFTER_RECONNECT" for _, e in feed.poll()))
    finally:
        feed.stop()


def test_backend_down_means_retrying_not_a_crash():
    feed = live.LiveFeed("http://127.0.0.1:9", ["m1"], "good", backoff=(0.1,), recv_tick=0.1).start()
    try:
        assert wait_for(lambda: feed.status() == live.RETRYING)
        assert feed.running
    finally:
        feed.stop()


def test_stop_and_idle_timeout_end_the_thread(server):
    feed = make_feed(server)
    assert wait_for(lambda: feed.status() == live.LIVE)
    feed.stop()
    assert wait_for(lambda: not feed.running)
    assert feed.status() == live.STOPPED

    idle = make_feed(server, idle_timeout=0.4)
    assert wait_for(lambda: not idle.running, timeout=5)  # nobody polled: it stopped itself


def test_buffer_keeps_only_the_newest_events(server):
    feed = make_feed(server, max_events=3)
    try:
        assert wait_for(lambda: len(server.clients) == 1)
        for i in range(5):
            server.broadcast({"event_type": "E", "n": i})
        assert wait_for(lambda: feed.last_seq == 5)
        assert [e["n"] for _, e in feed.poll()] == [2, 3, 4]
    finally:
        feed.stop()


# ---- describe() -----------------------------------------------------------------------------
def test_describe_inspection_inside_and_outside():
    titles = {"p1": "Market road"}
    inside = {"event_type": "INSPECTION_RECORDED",
              "payload": {"project_id": "p1", "within_worksite_radius": True, "progress_percentage": 40}}
    outside = {"event_type": "INSPECTION_RECORDED",
               "payload": {"project_id": "p1", "within_worksite_radius": False, "distance_to_worksite_m": 1210.5}}
    icon, kind, title, detail = live.describe(inside, titles)
    assert (kind, title) == ("aqua", "New field report · Market road") and "40%" in detail
    icon, kind, title, detail = live.describe(outside, titles)
    assert kind == "serious" and "Market road" in title
    assert "human should look" in detail and "fraud" not in detail.lower()
    assert detail.startswith("1 210 m")


def test_describe_other_events():
    assert live.describe({"event_type": "ANOMALY_RECORDED",
                          "payload": {"severity": "CRITICAL", "anomaly_type": "DUPLICATE_EVIDENCE"}})[1] == "critical"
    assert live.describe({"event_type": "SETTLEMENT_RECEIPT_UPDATED",
                          "payload": {"status": "SETTLEMENT_CONFIRMED"}})[1] == "good"
    assert live.describe({"event_type": "PROPOSAL_CREATED", "payload": {"category": "GREEN_SPACES"}})[3] == \
        "category: green spaces"
    assert live.describe({"event_type": "AGENT_RUN_FINISHED", "entity_type": "AGENT_EXECUTION"})[2] == \
        "Agent run finished"
