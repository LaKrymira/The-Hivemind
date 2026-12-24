"""Bound session state and opt-in metric projections share provider vnode queues."""
import asyncio
from contextlib import ExitStack, closing
import os
from pathlib import Path
import select
import sqlite3

from .gravity_events import Notices
from .gravity_sidecar import Problem


_groups = {}
_unavailable = (OSError, sqlite3.Error, Problem, ValueError)


class _IndexNotices(Notices):
    """Coalesce a write burst in kqueue, before it can wake asyncio repeatedly."""
    def _notify(self):
        # Leave the vnode notifications queued during the existing commit
        # window. EV_CLEAR combines writes and preserves rename/delete flags.
        self.loop.remove_reader(self.queue.fileno())
        self._schedule()

    def _flush(self):
        self.batch = None
        events = self.queue.control(None, max(1, len(self.targets)), 0)
        self.loop.add_reader(self.queue.fileno(), self._notify)
        if not events:
            return
        ancestors = {fd for p, fd in self.handles.items() if p not in self.targets}
        writes = select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND
        if ancestors and all(e.ident in ancestors and not e.fflags & ~writes for e in events):
            # When WAL files or a log don't exist, an unrelated directory
            # entry shouldn't reopen databases or invalidate token counters.
            try:
                if self._targets() == self.handles.keys():
                    return
            except _unavailable:
                pass  # Let wait() propagate the regular lost-watch result.
        self.ready.set()

    def arm(self):
        # In steady state the files are usually siblings. Validate the
        # parent paths just once and confirm each inode without following links.
        if self.handles.keys() == set(self.targets):
            try:
                if (all(p.resolve() == p for p in {t.parent for t in self.targets})
                        and all(os.path.samestat(os.fstat(fd), p.lstat()) for p, fd in self.handles.items())):
                    return
            except FileNotFoundError:
                pass
        super().arm()


class _Index(sqlite3.Connection):
    """Look up optional columns once per snapshot, even for a large team."""
    def columns(self, table):
        if table not in self.schema:
            fields = self.execute("SELECT name FROM pragma_table_info(?)", (table,))
            self.schema[table] = {row[0] for row in fields}
        return self.schema[table]


def _open(stack, path):
    wal, shm = Path(str(path) + "-wal"), Path(str(path) + "-shm")
    if not path.is_file() or any(p.is_symlink() for p in (path, wal, shm)):
        raise OSError("Status index unavailable")
    # With no open writer SQLite may otherwise create WAL/SHM on a read.
    # Never ignore a live WAL or reconstruct a missing shared memory file.
    live = wal.is_file() and wal.stat().st_size > 0
    if live and not shm.is_file():
        raise OSError("Incomplete WAL")
    uri = path.as_uri() + ("?mode=ro" if live else "?mode=ro&immutable=1")
    db = stack.enter_context(closing(sqlite3.connect(uri, uri=True, timeout=.1, factory=_Index)))
    db.schema = {}
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    db.execute("BEGIN")
    return db


def _read(paths, subscribers):
    with ExitStack() as stack:
        try:
            inputs = [_open(stack, p) for p in paths]
        except _unavailable:
            return ["unknown"] * len(subscribers)
        result = []
        for probe in subscribers.values():
            try:
                result.append(probe(*inputs) or "unknown")
            except _unavailable:
                result.append("unknown")
        return result


class _Group:
    """A second member can join while the first snapshot is in progress."""

    def __init__(self, paths):
        self.paths = paths
        self.subscribers = {}
        self.delivered = {}
        self.notices = _IndexNotices(*(Path(str(p) + ext) for p in paths for ext in ("", "-wal", "-shm")))
        self.task = asyncio.create_task(self.run())

    async def run(self):
        try:
            with closing(self.notices):
                while self.subscribers:
                    subscribers = self.subscribers.copy()
                    values = await asyncio.to_thread(_read, self.paths, subscribers)
                    for q, value in zip(subscribers, values):
                        # An unrelated thread can commit to the same WAL. Do not
                        # wake every waiting member with the same projection.
                        if q in self.subscribers and self.delivered.get(q) != value:
                            self.delivered[q] = value
                            q.put_nowait(value)
                    if self.subscribers:
                        await self.notices.wait()
        except _unavailable:
            pass
        finally:
            # A lost vnode or replaced index must not leave the last state
            # looking current, or strand callers waiting on their queues.
            for queue in self.subscribers:
                queue.put_nowait(None)


async def _wake_on_files(targets, changed):
    """A late token report need not change the summary's activity state."""
    try:
        with closing(_IndexNotices(*targets)) as notices:
            while True:
                await notices.wait()
                changed()
    except _unavailable:
        pass  # Missing optional metadata must never disable the status source.


async def watch(paths, probe, emit, *, files=(), invalidate=None):
    """Recheck scope on every commit. Only state transitions reach the caller."""
    key = (asyncio.get_running_loop(), paths)
    group = _groups.get(key)
    if group is None or group.task.done():
        try:
            group = _groups[key] = _Group(paths)
        except _unavailable:
            emit(dict(type="remote", status="unknown"))
            return
    else:
        group.notices.ready.set()
    queue = asyncio.Queue()
    group.subscribers[queue] = probe
    def changed():
        if invalidate:
            invalidate()
        group.notices.ready.set()
    extra = asyncio.create_task(_wake_on_files(files, changed)) if files else None
    previous = sample = None
    try:
        while True:
            value = await queue.get()
            latest, counters = value if isinstance(value, tuple) else (value, None)
            latest = latest or "unknown"
            if latest != previous:
                emit(dict(type="remote", status=latest))
                previous = latest
            if counters != sample:
                if counters:
                    emit(counters)
                sample = counters
            if value is None:
                return
    finally:
        del group.subscribers[queue]
        group.delivered.pop(queue, None)
        if extra:
            extra.cancel()
            await asyncio.gather(extra, return_exceptions=True)
        if not group.subscribers:
            if _groups.get(key) is group:
                _groups.pop(key)
            # Let any in-flight read close its own connections before returning.
            group.notices.ready.set()
            await group.task
