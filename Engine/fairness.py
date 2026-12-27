"""Single-loop, work-conserving admission by parent, FIFO within each parent."""
import asyncio
from collections import OrderedDict, deque
from contextlib import asynccontextmanager


class FairSlots:
    def __init__(self, capacity):
        if type(capacity) is not int or capacity < 1:
            raise ValueError("并发位数量必须为正整数。")
        self._capacity = self._free = capacity
        self._ready = OrderedDict()
        self._next = OrderedDict()
        self._served = set()
        self._scheduled = None

    @asynccontextmanager
    async def group(self, parent_id):
        await self.acquire(parent_id)
        try:
            yield
        finally:
            self.release()

    async def __aenter__(self):
        await self.acquire()

    async def __aexit__(self, exc_type, exc, tb):
        self.release()

    def locked(self):
        return not self._free or bool(self._ready or self._next)

    async def acquire(self, parent_id=None):
        if not self.locked() and parent_id not in self._served:
            self._free -= 1
            self._served.add(parent_id)
            return True

        # A second sibling yields once so other parents arriving in the same
        # event-loop turn can join this round before we lend it a spare slot.
        waiter = asyncio.get_running_loop().create_future()
        line = self._next if parent_id in self._served else self._ready
        queue = line.setdefault(parent_id, deque())
        queue.append(waiter)
        self._schedule()
        try:
            await waiter
        except asyncio.CancelledError:
            if not waiter.cancelled():
                # Dispatch reserved the slot just before this task was cancelled.
                self.release()
            elif waiter in queue:
                queue.remove(waiter)
                if not queue:
                    self._ready.pop(parent_id, None)
                    self._next.pop(parent_id, None)
                self._schedule()
            raise
        return True

    def release(self):
        if self._free == self._capacity:
            raise ValueError("并发位已释放。")
        self._free += 1
        self._schedule()

    def _schedule(self):
        if not (self._ready or self._next):
            if self._scheduled is not None:
                self._scheduled.cancel()
                self._scheduled = None
            if self._free == self._capacity:
                self._served.clear()
        elif self._free and self._scheduled is None:
            self._scheduled = asyncio.get_running_loop().call_soon(self._dispatch)

    def _dispatch(self):
        self._scheduled = None
        while self._free and (self._ready or self._next):
            if not self._ready:
                self._ready, self._next = self._next, self._ready
                self._served.clear()
            parent, queue = self._ready.popitem(last=False)
            while queue and queue[0].cancelled():
                queue.popleft()
            if not queue:
                continue
            waiter = queue.popleft()
            if queue:
                self._next[parent] = queue
            self._free -= 1
            self._served.add(parent)
            waiter.set_result(True)
        self._schedule()
