"""Thread-safe live event bus -> WebSocket clients on the dashboard.

Several web servers can run at once (the dashboard on HTTP, the phones' live camera on HTTPS,
the customers' internet link), each with its own event loop. Every client queue remembers the
loop it belongs to, and messages are handed to that loop, so no server steals another's clients."""
from __future__ import annotations

import asyncio
import json
import logging

log = logging.getLogger("stallsync.events")


class EventBus:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None  # the first server's loop (kept for compatibility)
        self.clients: dict[asyncio.Queue, asyncio.AbstractEventLoop] = {}

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        if self.loop is None or self.loop.is_closed():
            self.loop = loop

    def subscribe(self) -> asyncio.Queue:
        """Call from inside the event loop of the server the client is connected to."""
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.clients[q] = asyncio.get_running_loop()
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.clients.pop(q, None)

    def _deliver(self, q: asyncio.Queue, msg: str) -> None:
        if q not in self.clients:
            return
        try:
            q.put_nowait(msg)
        except asyncio.QueueFull:  # slow client: drop it, it will reconnect and reload
            self.clients.pop(q, None)

    def publish(self, kind: str, **data) -> None:
        """Call from any thread."""
        if not self.clients:
            return
        msg = json.dumps({"type": kind, **data}, default=str)
        for q, loop in list(self.clients.items()):
            if loop.is_closed():
                self.clients.pop(q, None)
                continue
            try:
                loop.call_soon_threadsafe(self._deliver, q, msg)
            except RuntimeError:
                self.clients.pop(q, None)
