"""Thread-safe bounded event bus for Server-Sent Events (SSE) streaming."""

from __future__ import annotations

import asyncio
import json
import threading
from collections import deque
from dataclasses import dataclass
from typing import Any

from app.simulator.metrics_generator import utc_now_iso


@dataclass(frozen=True)
class BusEvent:
    """Single SSE event envelope with monotonic ID."""

    event_id: int
    event_type: str
    timestamp: str
    data: dict[str, Any]

    def format_sse(self) -> str:
        """Format event according to the SSE wire protocol."""
        payload = json.dumps(
            {
                "event_id": self.event_id,
                "event_type": self.event_type,
                "timestamp": self.timestamp,
                "data": self.data,
            }
        )
        return f"id: {self.event_id}\nevent: {self.event_type}\ndata: {payload}\n\n"


class EventBus:
    """Thread-safe fan-out bus with bounded queues per SSE subscriber."""

    def __init__(self, history_limit: int = 250, subscriber_queue_size: int = 200) -> None:
        self._lock = threading.Lock()
        self._counter = 0
        self._history: deque[BusEvent] = deque(maxlen=history_limit)
        self._subscribers: dict[int, tuple[asyncio.AbstractEventLoop, asyncio.Queue[BusEvent]]] = {}
        self._sub_seq = 0
        self._queue_size = subscriber_queue_size

    def publish(self, event_type: str, data: dict[str, Any]) -> BusEvent:
        """Publish an event from any thread (e.g. pipeline worker) to all SSE subscribers."""
        with self._lock:
            self._counter += 1
            event = BusEvent(
                event_id=self._counter,
                event_type=event_type,
                timestamp=utc_now_iso(),
                data=data,
            )
            self._history.append(event)
            subscribers = list(self._subscribers.values())

        for loop, queue in subscribers:
            loop.call_soon_threadsafe(self._enqueue_drop_oldest, queue, event)

        return event

    @staticmethod
    def _enqueue_drop_oldest(queue: asyncio.Queue[BusEvent], event: BusEvent) -> None:
        if queue.full():
            try:
                queue.get_nowait()
            except asyncio.QueueEmpty:
                pass
        try:
            queue.put_nowait(event)
        except asyncio.QueueFull:
            pass

    def subscribe(self, loop: asyncio.AbstractEventLoop) -> tuple[int, asyncio.Queue[BusEvent], list[BusEvent]]:
        """Register a new SSE subscriber and return (sub_id, queue, recent_history)."""
        queue: asyncio.Queue[BusEvent] = asyncio.Queue(maxsize=self._queue_size)
        with self._lock:
            self._sub_seq += 1
            sub_id = self._sub_seq
            self._subscribers[sub_id] = (loop, queue)
            recent = list(self._history)[-40:]
        return sub_id, queue, recent

    def unsubscribe(self, sub_id: int) -> None:
        """Remove an SSE subscriber."""
        with self._lock:
            self._subscribers.pop(sub_id, None)
