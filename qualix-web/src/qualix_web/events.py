"""Fan-out of live events from worker threads to async SSE subscribers."""

from __future__ import annotations

import asyncio
import threading
from typing import Any, List, Tuple


class Subscription:
    def __init__(self, loop: asyncio.AbstractEventLoop, maxsize: int = 10000) -> None:
        self.loop = loop
        self.queue: "asyncio.Queue[Any]" = asyncio.Queue(maxsize=maxsize)
        self.overflowed = False

    def push(self, item: Any) -> None:
        try:
            self.queue.put_nowait(item)
        except asyncio.QueueFull:  # a stuck client: drop it rather than grow without bound
            self.overflowed = True


class EventBus:
    def __init__(self) -> None:
        self._subscribers: List[Subscription] = []
        self._lock = threading.Lock()

    def subscribe(self) -> Subscription:
        subscription = Subscription(asyncio.get_running_loop())
        with self._lock:
            self._subscribers.append(subscription)
        return subscription

    def unsubscribe(self, subscription: Subscription) -> None:
        with self._lock:
            if subscription in self._subscribers:
                self._subscribers.remove(subscription)

    def publish(self, event: str, data: Any) -> None:
        """Thread safe; never blocks."""
        with self._lock:
            subscribers: Tuple[Subscription, ...] = tuple(self._subscribers)
        for subscription in subscribers:
            try:
                subscription.loop.call_soon_threadsafe(subscription.push, (event, data))
            except RuntimeError:  # loop closed
                self.unsubscribe(subscription)
