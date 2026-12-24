"""Offline checks of the guest Desktop signal, independent of Code and plugins."""
import asyncio
import json
from pathlib import Path
import select
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from adapters import cage, cage_presence as presence


def _line(message, source="task"):
    return (json.dumps(dict(source=source, message=message)) + "\n").encode()


class Probe(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.status = self.enterContext(patch.object(cage, "_agent", new_callable=AsyncMock))
        self.status.return_value = dict(vm_running=True, ready=True, network_open=False)
        self.get = self.enterContext(patch.object(cage, "_short", new_callable=AsyncMock))

    async def test_vm_off_locked_or_starting_never_enters_guest(self):
        for state, expected in [
            ({"vm_running": False}, "asleep"),
            ({"vm_running": True, "ready": False}, "unknown"),
            ({"vm_running": False, "account_locked": True}, "unknown"),
            ({"ready": True, "network_open": True}, "unknown"),
            (None, "unknown"),
        ]:
            self.status.return_value = state
            self.assertEqual(await presence._probe(), expected)
            self.status.assert_called_with("status")
        self.status.side_effect = cage.CageError("unavailable")
        self.assertEqual(await presence._probe(), "unknown")
        self.get.assert_not_awaited()

    async def test_presence_comes_only_from_read_only_desktop_state(self):
        for body, expected in [
            (dict(running=False, any_running=True), "awake"),
            (dict(running=False, any_running=False, managed=True, installed=True), "asleep"),
            (dict(running=True), "awake"),
            (dict(running=False), "asleep"),
            (dict(running=False, failed=True), "unknown"),
            (dict(running=True, any_running=False), "unknown"),
            (dict(any_running="false"), "unknown"),
            (dict(installed=True, managed=True), "unknown"),
            (None, "unknown"),
        ]:
            self.get.return_value = (0, json.dumps(dict(status="completed", data=dict(
                http_status=200, body=body))).encode())
            self.assertEqual(await presence._probe(), expected)
            self.get.assert_called_with(["agent", "request", "GET", "/api/claude-desktop"], timeout=5)

    async def test_inaccessible_or_malformed_is_not_sleep(self):
        for rc, data in [(3, b""), (0, b"?"), (0, b"[]"), (0, b'{"status":"accepted"}'),
                         (0, b'{"status":"completed","data":{"http_status":403,"body":{"running":false}}}')]:
            self.get.return_value = rc, data
            self.assertEqual(await presence._probe(), "unknown")
        self.get.side_effect = TimeoutError()
        self.assertEqual(await presence._probe(), "unknown")


class Watch(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.enterContext(patch.object(presence, "_home", return_value=self.home))
        self.log = self.home / "logs/events.jsonl"
        self.log.parent.mkdir()
        self.log.write_bytes(_line("claude-desktop-start completed"))
        self.probe = self.enterContext(patch.object(presence, "_probe", new_callable=AsyncMock))
        self.queue = asyncio.Queue()

    def watch(self):
        watcher = presence.watch_presence(self.queue.put_nowait)
        self.addAsyncCleanup(watcher.aclose)
        return watcher

    async def next(self):
        return await asyncio.wait_for(self.queue.get(), 2)

    def append(self, data):
        with self.log.open("ab") as f:
            f.write(data)

    async def test_cursor_ignores_history_unrelated_events_and_split_records(self):
        events = presence._Events(self.home)
        self.assertFalse(events.changed())
        self.append(_line("proxy-network started") + _line("claude-desktop-stop completed", "http"))
        self.assertFalse(events.changed())
        row = _line("desktop-instance-start completed")
        self.append(b"bad json\n" + row[:20])
        self.assertFalse(events.changed())
        self.append(row[20:])
        self.assertTrue(events.changed())
        self.assertFalse(events.changed())
        self.log.write_bytes(b"")
        self.assertTrue(events.changed())
        self.log.rename(self.log.with_suffix(".old"))
        self.log.write_bytes(row[:20])
        self.assertTrue(events.changed())
        self.append(row[20:])
        self.assertTrue(events.changed())
        self.append(_line("stop completed"))
        with patch.object(presence.os, "open", side_effect=FileNotFoundError):
            self.assertTrue(events.changed())
        self.append(_line("start completed"))
        self.assertTrue(events.changed())
        (self.home / "control.json").write_bytes(b"")
        self.assertTrue(events.changed())
        self.assertFalse(events.changed())

    async def test_symlinked_events_are_never_read(self):
        events = presence._Events(self.home)
        target = self.log.rename(self.log.with_suffix(".old"))
        self.log.symlink_to(target)
        with self.assertRaises(OSError):
            events.changed()

    @unittest.skipUnless(hasattr(select, "kqueue"), "requires macOS vnode notifications")
    async def test_real_kqueue_transitions_without_manual_refresh_or_polling(self):
        self.probe.side_effect = ["asleep", "awake", "asleep", "unknown"]
        watcher = self.watch()
        self.assertEqual(await self.next(), "asleep")
        self.append(_line("claude-desktop-start completed"))
        self.assertEqual(await self.next(), "awake")
        self.append(_line("claude-desktop-stop completed"))
        self.assertEqual(await self.next(), "asleep")
        (self.home / "control.json").write_bytes(b"")
        self.assertEqual(await self.next(), "unknown")
        self.assertEqual(self.probe.await_count, 4)
        watcher()
        await watcher.aclose()
        self.assertTrue(all(task.done() for task in watcher.tasks))

    async def test_unavailable_notices_keep_manual_refresh_and_suppress_duplicates(self):
        self.enterContext(patch.object(presence, "Notices", side_effect=OSError()))
        stale = asyncio.Event()
        complete = asyncio.Event()

        async def read():
            if self.probe.await_count == 2:
                stale.set()
                await complete.wait()
                return "asleep"
            return "awake" if self.probe.await_count < 4 else "unknown"

        self.probe.side_effect = read
        watcher = self.watch()
        self.assertEqual(await self.next(), "awake")
        watcher.refresh()
        await asyncio.wait_for(stale.wait(), 2)
        watcher.refresh()
        watcher.refresh()
        complete.set()
        await asyncio.sleep(0)
        self.assertEqual(self.probe.await_count, 3)
        self.assertTrue(self.queue.empty())
        watcher.refresh()
        self.assertEqual(await self.next(), "unknown")
        watcher.close()
        watcher.refresh()
        await watcher.aclose()
        self.assertEqual(self.probe.await_count, 4)

    async def test_shutdown_cancels_inflight_read_and_suppresses_late_callback(self):
        started = asyncio.Event()

        async def slow_read():
            started.set()
            try:
                await asyncio.Event().wait()
            except asyncio.CancelledError:
                return "awake"

        self.probe.side_effect = slow_read
        watcher = self.watch()
        await asyncio.wait_for(started.wait(), 2)
        await asyncio.wait_for(watcher.aclose(), 2)
        self.assertTrue(self.queue.empty())
