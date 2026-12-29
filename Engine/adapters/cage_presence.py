"""Read-only Claude Desktop presence for the local Debian Cage profile.

Cage's lifecycle log wakes the observer. Only the Cage status API establishes
presence. Never start a VM, a desktop or a CLI session to answer this question.
"""
from __future__ import annotations

import asyncio
from contextlib import closing
import json
import os
from pathlib import Path
import stat

from . import cage
from .gravity_events import Notices
from .gravity_sidecar import Problem


def _desktop(data):
    if not isinstance(data, dict):
        return "unknown"
    # A dedicated account's Desktop can be running while the default one is off.
    any_running = data.get("any_running", data.get("running"))
    if any_running is True:
        return "awake"
    if any_running is False and data.get("running") is not True and not data.get("failed"):
        return "asleep"
    return "unknown"


async def _probe():
    try:
        status = await cage._agent("status")
        if not isinstance(status, dict) or status.get("account_locked"):
            return "unknown"
        if status.get("vm_running") is False:
            return "asleep"
        if status.get("vm_running") is not True or status.get("ready") is not True:
            return "unknown"
        return await desktop_presence()
    except (cage.CageError, OSError, ValueError, TypeError, RecursionError):
        return "unknown"


async def desktop_presence():
    """Read Desktop only after the caller has verified the VM is awake."""
    # A Desktop can stay open without internet, a CLI login or a bound project.
    try:
        rc, output = await cage._short(["agent", "request", "GET", "/api/claude-desktop"], timeout=5)
        if not rc:
            reply = json.loads(output)
            if isinstance(reply, dict) and reply.get("status") == "completed":
                data = reply.get("data")
                if isinstance(data, dict) and data.get("http_status") == 200:
                    return _desktop(data.get("body"))
    except (cage.CageError, OSError, ValueError, TypeError, RecursionError):
        pass
    return "unknown"


def _lifecycle(line):
    if b'"task"' not in line:
        return False
    try:
        row = json.loads(line)
    except (ValueError, RecursionError):
        return False
    if not isinstance(row, dict) or row.get("source") != "task":
        return False
    message = row.get("message")
    if not isinstance(message, str):
        return False
    job, _, phase = message.partition(" ")
    return (job in ("start", "stop", "restart") or
            job.startswith(("claude-desktop-", "desktop-instance-"))) and phase != ""


def _stamp(path):
    try:
        info = path.lstat()
    except FileNotFoundError:
        return None
    if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or path.resolve() != path:
        raise OSError("Invalid Cage event path")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


class _Events:
    """Tail new lifecycle records only. Never retain log lines or replay history."""

    def __init__(self, home):
        self.log = home / "logs/events.jsonl"
        # Watch only the directory entry, never read the account file. Its
        # atomic replacement need not change the Desktop process at all.
        self.markers = tuple(home / name for name in ("control.json", "environment.json", "account.json",
                                                      "claude-accounts.json"))
        self.account_changed = False
        self.previous = self._snapshot()
        self.offset = self.previous[0][2] if self.previous[0] else 0

    def _snapshot(self):
        return _stamp(self.log), tuple(_stamp(path) for path in self.markers)

    def changed(self):
        old, before = self.previous
        current, now = self.previous = self._snapshot()
        self.account_changed = before[-1] != now[-1]
        if current == old:
            return now != before
        start = self.offset
        self.offset = current[2] if current else 0
        if not current:
            return True
        # Rotation or truncation needs one fresh snapshot. Keep the cursor at
        # the last newline in case the new log starts with a partial event.
        replaced = not old or old[:2] != current[:2] or current[2] <= old[2]
        if replaced:
            start = 0
        if self.offset - start > 128 * 1024:
            return True
        try:
            fd = os.open(self.log, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return True  # Rotated between stat and open. Keep the queue armed.
        try:
            info = os.fstat(fd)
            if (info.st_dev, info.st_ino) != current[:2]:
                return True
            data = os.pread(fd, self.offset - start, start)
        finally:
            os.close(fd)
        # A writer may split a JSON record across two vnode notifications.
        complete = data.rfind(b"\n") + 1
        self.offset = start + complete
        return replaced or now != before or any(_lifecycle(line) for line in data[:complete].splitlines())


def _home():
    config = os.environ.get("CLAUDE_CAGE_CONFIG")
    return Path(config).expanduser().absolute().parent if config else Path.home() / ".claude-cage"


class _Presence:
    def __init__(self, emit):
        self.emit = emit
        self.on_account_change = None
        self.closed = False
        self.requested = asyncio.Event()
        self.tasks = asyncio.create_task(self._listen()), asyncio.create_task(self._read())
        self.refresh()

    async def _listen(self):
        try:
            events = _Events(_home())
            with closing(Notices(events.log, *events.markers)) as notices:
                while not self.closed:
                    if events.changed():
                        if events.account_changed and self.on_account_change:
                            self.on_account_change()
                        self.refresh()
                    await notices.wait()
        except (Problem, OSError, ValueError, NotImplementedError):
            # Older Cage builds or unsupported event backends retain read-only
            # startup, app-activation and manual snapshots without polling.
            self.refresh()

    async def _read(self):
        previous = None
        while not self.closed:
            await self.requested.wait()
            self.requested.clear()
            current = await _probe()
            if not self.closed and not self.requested.is_set() and current != previous:
                self.emit(current)
                previous = current

    def refresh(self):
        if not self.closed:
            self.requested.set()

    def close(self):
        if not self.closed:
            self.closed = True
            for task in self.tasks:
                task.cancel()

    __call__ = close

    async def aclose(self):
        self.close()
        await asyncio.gather(*self.tasks, return_exceptions=True)


def watch_presence(emit):
    """Emit awake/asleep/unknown transitions. Call the returned handle to stop."""
    return _Presence(emit)
