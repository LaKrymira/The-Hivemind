"""Watch only bound project sockets and the lifetime of their local servers."""
import select
import stat

from .gravity_events import Notices
from .gravity_sidecar import Problem


def _identity(path):
    try:
        info = path.lstat()
        if stat.S_ISSOCK(info.st_mode):
            return info.st_dev, info.st_ino, info.st_ctime_ns
    except OSError:
        pass
    return None


class Connection(Notices):
    def __init__(self, sockets, changed):
        self.sockets = sockets
        self.changed = changed
        self.exited = False
        self.previous = self._snapshot()
        # Never open a Unix socket as a regular vnode. Notices follows absent
        # directories down from the nearest existing parent as they appear.
        super().__init__(*(path.parent for path in sockets))
        if self.ready.is_set() or self._snapshot() != self.previous:
            self._schedule()

    def _snapshot(self):
        return tuple(_identity(path) for path in self.sockets)

    def track(self, writer):
        # A terminated sidecar can leave its .sock behind. Ask the kernel for
        # the peer PID of this private ping connection, never trust a JSON PID.
        if self.queue.closed:
            return
        try:
            pid = writer.get_extra_info("socket").getsockopt(0, 2)  # Darwin SOL_LOCAL, LOCAL_PEERPID
            self.queue.control([select.kevent(
                pid, filter=select.KQ_FILTER_PROC, flags=select.KQ_EV_ADD | select.KQ_EV_ONESHOT,
                fflags=select.KQ_NOTE_EXIT)], 0)
        except ProcessLookupError:
            self.exited = True
            self._schedule()
        except OSError:
            pass  # Directory notifications still work without process access.

    def _notify(self):
        events = self.queue.control(None, 32, 0)
        if events:
            self.exited |= any(e.filter == select.KQ_FILTER_PROC for e in events)
            self._schedule()

    def _flush(self):
        self.batch = None
        self.ready.clear()
        try:
            self.arm()
        except (Problem, OSError):
            self.close()
            self.changed()
            return
        if self.ready.is_set():
            self._schedule()
        current = self._snapshot()
        if self.exited or current != self.previous:
            self.previous, self.exited = current, False
            self.changed()

    def close(self):
        if not self.queue.closed:
            super().close()
