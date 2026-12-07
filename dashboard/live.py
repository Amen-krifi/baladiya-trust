"""Live event listener for the dashboard (Person D). No Streamlit code here.

One background thread per signed-in dashboard session keeps a WebSocket open
to ``/ws/municipalities/<id>/events/`` for every municipality in scope and
stores incoming events in a small buffer. The Streamlit page polls that buffer.

* Login: ``Authorization: Bearer <access token>`` on the handshake (never in the URL).
* Refused handshake (HTTP 403 / close 4403): the token expired or the role may
  not see that municipality. It waits for a new token before trying again.
* Any other failure: reconnect with a growing pause (1, 2, 5, 10, 10 ... s).
* If the page stops polling (tab closed), the thread stops by itself.
"""

from collections import deque
import asyncio
import json
import threading
import time

from websockets.asyncio.client import connect
from websockets.exceptions import ConnectionClosed, InvalidStatus

DENIED_CODE = 4403
BACKOFF = (1, 2, 5, 10)

CONNECTING, LIVE, RETRYING, DENIED, STOPPED = "connecting", "live", "retrying", "denied", "stopped"


def ws_base(http_base):
    """http://host:8000 -> ws://host:8000 (https -> wss)."""
    base = http_base.rstrip("/")
    if base.startswith("https://"):
        return "wss://" + base[len("https://"):]
    if base.startswith("http://"):
        return "ws://" + base[len("http://"):]
    return base


def events_url(base, municipality_id):
    return f"{ws_base(base)}/ws/municipalities/{municipality_id}/events/"


class LiveFeed:
    def __init__(self, base_url, municipality_ids, token, idle_timeout=180.0,
                 max_events=60, backoff=BACKOFF, recv_tick=1.0):
        self.base_url = base_url
        self.municipality_ids = [str(m) for m in municipality_ids]
        self.idle_timeout = idle_timeout
        self.backoff = backoff
        self.recv_tick = recv_tick
        self._token = token
        self._events = deque(maxlen=max_events)
        self._seq = 0
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self._last_poll = time.monotonic()
        self._status = {m: CONNECTING for m in self.municipality_ids}
        self._thread = None

    # ---- called from Streamlit ---------------------------------------------------
    def start(self):
        if self._thread is None:
            self._thread = threading.Thread(target=self._run, name="baladiya-live", daemon=True)
            self._thread.start()
        return self

    def stop(self):
        self._stop.set()

    @property
    def running(self):
        return self._thread is not None and self._thread.is_alive()

    def set_token(self, token):
        """Hand over a refreshed access token (used on the next reconnect)."""
        with self._lock:
            self._token = token

    def poll(self, after_seq=0):
        """Events newer than ``after_seq`` as (seq, event) pairs, oldest first. Also a keep-alive."""
        with self._lock:
            self._last_poll = time.monotonic()
            return [(s, e) for s, e in self._events if s > after_seq]

    @property
    def last_seq(self):
        with self._lock:
            return self._seq

    def status(self):
        """One word for the whole feed: live / connecting / retrying / denied / stopped."""
        with self._lock:
            states = set(self._status.values())
        if not self.running and self._thread is not None:
            return STOPPED
        for state in (DENIED, RETRYING, CONNECTING):
            if state in states:
                return state
        return LIVE if states else STOPPED

    # ---- background thread -----------------------------------------------------------
    def _token_now(self):
        with self._lock:
            return self._token

    def _set_status(self, municipality_id, state):
        with self._lock:
            self._status[municipality_id] = state

    def _add(self, event):
        with self._lock:
            self._seq += 1
            self._events.append((self._seq, event))

    def _should_stop(self):
        with self._lock:
            idle = time.monotonic() - self._last_poll > self.idle_timeout
        return self._stop.is_set() or idle

    def _run(self):
        try:
            asyncio.run(self._main())
        finally:
            with self._lock:
                self._status = {m: STOPPED for m in self._status}

    async def _main(self):
        await asyncio.gather(*(self._listen(m) for m in self.municipality_ids))

    async def _pause(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end and not self._should_stop():
            await asyncio.sleep(min(0.2, seconds))

    async def _listen(self, municipality_id):
        url = events_url(self.base_url, municipality_id)
        attempt = 0
        denied_token = None
        while not self._should_stop():
            token = self._token_now()
            if denied_token is not None and token == denied_token:
                await self._pause(0.5)  # wait for a refreshed token
                continue
            try:
                async with connect(url, additional_headers={"Authorization": f"Bearer {token}"},
                                   open_timeout=5, ping_interval=20, ping_timeout=20) as ws:
                    self._set_status(municipality_id, LIVE)
                    attempt, denied_token = 0, None
                    while not self._should_stop():
                        try:
                            raw = await asyncio.wait_for(ws.recv(), timeout=self.recv_tick)
                        except asyncio.TimeoutError:
                            continue
                        try:
                            event = json.loads(raw)
                        except (TypeError, ValueError):
                            continue
                        if isinstance(event, dict):
                            event["_received_at"] = time.time()
                            self._add(event)
                    return
            except InvalidStatus as exc:
                if exc.response.status_code == 403:
                    self._set_status(municipality_id, DENIED)
                    denied_token = token
                    continue
            except ConnectionClosed as exc:
                if exc.rcvd is not None and exc.rcvd.code == DENIED_CODE:
                    self._set_status(municipality_id, DENIED)
                    denied_token = token
                    continue
            except (OSError, asyncio.TimeoutError, Exception):  # noqa: BLE001 - keep retrying
                pass
            self._set_status(municipality_id, RETRYING)
            await self._pause(self.backoff[min(attempt, len(self.backoff) - 1)])
            attempt += 1


# ---- turning events into words ---------------------------------------------------------------
def describe(event, project_titles=None):
    """(icon, kind, title, detail) for one event. kind is a pill kind from the UI vocabulary."""
    titles = project_titles or {}
    kind_of = event.get("event_type", "")
    p = event.get("payload") or {}
    if kind_of == "INSPECTION_RECORDED":
        where = titles.get(p.get("project_id"), "a worksite")
        if p.get("within_worksite_radius"):
            return ("📡", "aqua", f"New field report · {where}",
                    f"{p.get('progress_percentage', '?')}% progress · inside the worksite radius")
        dist = p.get("distance_to_worksite_m")
        dist = f"{float(dist):,.0f}".replace(",", " ") if isinstance(dist, (int, float)) else "?"
        return ("📡", "serious", f"Field report to check · {where}",
                f"{dist} m from the centre · outside the radius, a human should look")
    if kind_of == "PROPOSAL_CREATED":
        cat = str(p.get("category", "")).replace("_", " ").lower()
        return ("💬", "info", "New citizen proposal", f"category: {cat}" if cat else "")
    if kind_of == "ANOMALY_RECORDED":
        sev = str(p.get("severity", "")).title()
        typ = str(p.get("anomaly_type", "")).replace("_", " ").lower()
        return ("🚨", "critical" if sev == "Critical" else "serious", f"Anomaly flagged · {sev}",
                f"{typ} · a human decides" if typ else "a human decides")
    if kind_of == "SETTLEMENT_RECEIPT_UPDATED":
        status = str(p.get("status", "")).replace("SETTLEMENT_", "").replace("_", " ").lower()
        return ("🔗", "good" if "confirmed" in status else "warning", "On-chain settlement update",
                f"status: {status}" if status else "")
    nice = kind_of.replace("_", " ").capitalize() or "Event"
    return ("•", "neutral", nice, str(event.get("entity_type", "")).replace("_", " ").lower())
