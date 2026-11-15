"""Push events to open pages (SSE). Audiences: 'course:<id>', 'lecturer'."""
import asyncio
import json


class EventHub:
    def __init__(self):
        self._subs = {}          # audience -> set of asyncio.Queue
        self._loop = None
        self.published = []      # last events, for tests and debugging

    def attach_loop(self, loop):
        self._loop = loop

    def subscribe(self, audiences):
        q = asyncio.Queue(maxsize=100)
        for a in audiences:
            self._subs.setdefault(a, set()).add(q)
        return q

    def unsubscribe(self, audiences, q):
        for a in audiences:
            self._subs.get(a, set()).discard(q)

    def publish(self, audience, event, data=None):
        data = data or {}
        self.published.append((audience, event, data))
        del self.published[:-200]
        msg = {"event": event, "data": json.dumps(data)}
        for q in list(self._subs.get(audience, ())):
            if self._loop is not None:
                self._loop.call_soon_threadsafe(self._put, q, msg)

    @staticmethod
    def _put(q, msg):
        try:
            q.put_nowait(msg)
        except asyncio.QueueFull:
            pass     # a stuck page misses events; it re-reads /api/state when it wakes up
