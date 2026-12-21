"""Thread-safe live event bus -> WebSocket clients on the dashboard."""
from __future__ import annotations

import asyncio
import json
import logging

log = logging.getLogger("stallsync.events")


class EventBus:
    def __init__(self) -> None:
        self.loop: asyncio.AbstractEventLoop | None = None
        self.clients: set[asyncio.Queue] = set()

    def attach(self, loop: asyncio.AbstractEventLoop) -> None:
        self.loop = loop

    def subscribe(self) -> asyncio.Queue:
        q: asyncio.Queue = asyncio.Queue(maxsize=500)
        self.clients.add(q)
        return q

    def unsubscribe(self, q: asyncio.Queue) -> None:
        self.clients.discard(q)

    def _deliver(self, msg: str) -> None:
        for q in list(self.clients):
            try:
                q.put_nowait(msg)
            except asyncio.QueueFull:  # slow client: drop it, it will reconnect and reload
                self.clients.discard(q)

    def publish(self, kind: str, **data) -> None:
        """Call from any thread."""
        if self.loop is None or self.loop.is_closed():
            return
        msg = json.dumps({"type": kind, **data}, default=str)
        try:
            self.loop.call_soon_threadsafe(self._deliver, msg)
        except RuntimeError:
            pass
