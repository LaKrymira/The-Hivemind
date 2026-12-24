"""Isolated status subscriptions. Real SQLite commits and macOS vnode delivery only."""
import asyncio
import json
import os
from pathlib import Path
import select
import sqlite3
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from adapters import codex, gravity, status_watch
from adapters.gravity_sidecar import Paths
if __package__:
    from .test_codex_recovery import LocalCodexFixture
else:
    from test_codex_recovery import LocalCodexFixture


class Subscription:
    async def stop(self, task):
        task.cancel()
        result, = await asyncio.wait_for(asyncio.gather(task, return_exceptions=True), 3)
        if result is not None and not isinstance(result, asyncio.CancelledError):
            raise result

    async def expect(self, queue, status):
        self.assertEqual(await asyncio.wait_for(queue.get(), 3), dict(type="remote", status=status))


@unittest.skipUnless(hasattr(select, "kqueue"), "Requires macOS vnode notifications")
class StatusWatch(Subscription, unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))).resolve()
        self.root = self.home / "当前工作间"
        self.root.mkdir()
        self.cid, self.other, self.pid = (str(uuid.uuid4()) for _ in range(3))
        self.paths = Paths(self.home)
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.home)))
        self.enterContext(patch.object(gravity, "Paths", return_value=self.paths))
        self.binding = self.enterContext(patch.object(gravity, "_bindings", return_value=[]))
        self.spawn = self.enterContext(patch.object(asyncio, "create_subprocess_exec",
                                                    side_effect=AssertionError("unexpected process")))
        self.queries = []
        original = status_watch._open

        def audited(stack, path):
            db = original(stack, path)
            self.assertEqual(db.execute("PRAGMA query_only").fetchone()[0], 1)
            db.set_trace_callback(self.queries.append)
            return db

        self.enterContext(patch.object(status_watch, "_open", audited))
        self.addCleanup(self.verify)

    def verify(self):
        self.spawn.assert_not_called()
        self.assertFalse(status_watch._groups)
        queries = "\n".join(self.queries).lower()
        for value in ("thread_items", "item_json", "title", "message", "preview", "transcript",
                      "tokens_used", "select *", "insert ", "update ", "delete "):
            self.assertNotIn(value, queries)

    def database(self, path, schema):
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, isolation_level=None)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL").fetchall()
        db.executescript(schema)
        return db

    def codex(self):
        self.state = self.database(self.home / "state_5.sqlite", """
            CREATE TABLE threads(id TEXT PRIMARY KEY, cwd TEXT, archived INT DEFAULT 0,
                                 history_mode TEXT DEFAULT 'paginated', title TEXT DEFAULT 'PRIVATE');
        """)
        self.history = self.database(self.home / "thread_history_1.sqlite", """
            CREATE TABLE thread_turns(thread_id TEXT, status TEXT, rollout_ordinal INT,
                                      PRIMARY KEY(thread_id, rollout_ordinal));
        """)
        self.state.executemany("INSERT INTO threads(id,cwd) VALUES(?,?)",
                               [(tid, str(self.root)) for tid in (self.cid, self.other)])

    def turn(self, status, ordinal=1, cid=None):
        self.history.execute("INSERT OR REPLACE INTO thread_turns VALUES(?,?,?)",
                             (cid or self.cid, status, ordinal))

    def gravity(self):
        self.summaries = self.database(self.paths.db, """
            CREATE TABLE conversation_summaries(conversation_id TEXT PRIMARY KEY, project_id TEXT,
                workspace_uris TEXT, status TEXT, killed INT, not_fully_idle INT, is_archived INT,
                title TEXT DEFAULT 'PRIVATE');
        """)

    def summary(self, status, *, pending=0, killed=0, archived=0, uris=None, cid=None):
        folders = [self.root.as_uri()] if uris is None else uris
        self.summaries.execute("INSERT OR REPLACE INTO conversation_summaries VALUES(?,?,?,?,?,?,?,'PRIVATE')",
                               (cid or self.cid, self.pid, json.dumps(folders), "CASCADE_RUN_STATUS_" + status,
                                killed, pending, archived))

    def watch(self, provider, cid=None):
        queue = asyncio.Queue()
        task = asyncio.create_task(provider.watch_status(str(self.root), cid or self.cid, queue.put_nowait))
        self.addAsyncCleanup(self.stop, task)
        return task, queue

    async def test_codex_latest_committed_turn_only_and_no_idle_checks(self):
        self.codex()
        self.turn("inProgress", 4)
        self.turn("failed", 1)
        task, q = self.watch(codex)
        await self.expect(q, "running")
        count = len(self.queries)
        await asyncio.sleep(.23)
        self.assertEqual(count, len(self.queries))
        self.turn("completed", 3)
        self.turn("failed", 7, self.other)
        self.history.execute("BEGIN")
        self.turn("failed", 4)
        self.turn("completed", 5)
        self.history.execute("COMMIT")
        await self.expect(q, "idle")
        self.turn("failed", 6)
        await self.expect(q, "error")
        self.turn("futureCode", 7)
        await self.expect(q, "unknown")
        self.turn("interrupted", 8)
        await self.expect(q, "idle")
        await self.stop(task)
        self.turn("inProgress", 9)
        await asyncio.sleep(.09)
        self.assertTrue(q.empty())

    async def test_codex_no_history_legacy_moved_and_archived(self):
        self.codex()
        _, q = self.watch(codex)
        await self.expect(q, "unknown")
        self.turn("completed")
        await self.expect(q, "idle")
        self.state.execute("UPDATE threads SET archived=1")
        await self.expect(q, "unknown")
        self.state.execute("UPDATE threads SET archived=0,cwd=?", (str(self.home),))
        self.turn("inProgress", 2)
        await asyncio.sleep(.13)
        self.assertTrue(q.empty())
        self.state.execute("UPDATE threads SET cwd=?,history_mode='legacy'", (str(self.root),))
        await asyncio.sleep(.13)
        self.assertTrue(q.empty())
        self.state.execute("UPDATE threads SET history_mode='paginated'")
        await self.expect(q, "running")

    async def test_shared_subscription_isolates_members_and_closes_its_vnodes(self):
        self.codex()
        self.turn("inProgress")
        self.turn("completed", cid=self.other)
        task, a = self.watch(codex)
        await self.expect(a, "running")
        second, b = self.watch(codex, self.other)
        await self.expect(b, "idle")
        self.assertEqual(len(status_watch._groups), 1)
        group = next(iter(status_watch._groups.values()))
        self.assertTrue(group.notices.handles)
        self.turn("failed", cid=self.other)
        await self.expect(b, "error")
        self.assertTrue(a.empty())
        await self.stop(task)
        self.assertFalse(group.notices.queue.closed)
        self.turn("inProgress", cid=self.other)
        await self.expect(b, "running")
        await self.stop(second)
        self.assertTrue(group.task.done() and group.notices.queue.closed)
        self.assertFalse(group.notices.handles)

    async def test_switch_during_snapshot_ignores_old_answer_and_wakes_new_member(self):
        self.codex()
        self.turn("inProgress")
        self.turn("completed", cid=self.other)
        started, release = asyncio.Event(), threading.Event()
        read, loop = status_watch._read, asyncio.get_running_loop()

        def delayed(*args):
            values = read(*args)
            loop.call_soon_threadsafe(started.set)
            release.wait(timeout=3)
            return values

        self.enterContext(patch.object(status_watch, "_read", delayed))
        old, a = self.watch(codex)
        await asyncio.wait_for(started.wait(), 3)
        _, b = self.watch(codex, self.other)
        await asyncio.sleep(0)
        try:
            await self.stop(old)
        finally:
            release.set()
        await self.expect(b, "idle")
        self.assertTrue(a.empty())

    async def test_gravity_explicit_state_and_not_fully_idle(self):
        self.gravity()
        self.summary("IDLE", pending=1)
        _, q = self.watch(gravity)
        await self.expect(q, "running")
        self.summary("WAITING_FOR_USER_INPUT")
        await self.expect(q, "waiting")
        self.summary("IDLE")
        await self.expect(q, "idle")
        self.summary("ACTIVE", cid=self.other)
        self.summary("RUNNING")
        await self.expect(q, "running")
        self.summary("RUNNING", killed=1)
        await self.expect(q, "idle")
        self.summary("ERROR")
        await self.expect(q, "error")
        self.summary("UNSPECIFIED")
        await self.expect(q, "unknown")
        self.binding.assert_not_called()

    async def test_gravity_project_membership_and_archive_checked_on_each_change(self):
        self.gravity()
        self.summary("RUNNING", uris=[])
        _, q = self.watch(gravity)
        await self.expect(q, "unknown")
        self.binding.return_value = [SimpleNamespace(project_id=self.pid)]
        self.summary("WAITING", uris=[])
        await self.expect(q, "waiting")
        self.summary("RUNNING", uris=[self.home.as_uri(), self.root.as_uri()])
        await self.expect(q, "unknown")
        self.summary("RUNNING")
        await self.expect(q, "running")
        self.summary("RUNNING", archived=1)
        await self.expect(q, "unknown")

    async def test_offline_database_creates_no_side_files_then_tracks_wal_replacement(self):
        self.gravity()
        self.summary("IDLE")
        self.summaries.close()
        files = set(self.paths.app.iterdir())
        self.assertEqual(files, {self.paths.db})
        _, q = self.watch(gravity)
        await self.expect(q, "idle")
        self.assertEqual(set(self.paths.app.iterdir()), files)
        self.summaries = self.database(self.paths.db, "")
        self.summary("ACTIVE")
        await self.expect(q, "running")
        self.summaries.close()
        self.summaries = self.database(self.paths.db, "")
        self.summary("COMPLETED")
        await self.expect(q, "idle")

    async def test_unrelated_sibling_creation_skips_offline_index_but_detects_new_wal(self):
        self.gravity()
        self.summary("IDLE")
        self.summaries.close()
        _, q = self.watch(gravity)
        await self.expect(q, "idle")
        count = len(self.queries)
        notices = next(iter(status_watch._groups.values())).notices
        flush, seen = notices._flush, asyncio.Event()

        def flushed():
            flush()
            seen.set()

        self.enterContext(patch.object(notices, "_flush", flushed))
        sibling = self.paths.db.with_name("another-workspace")
        sibling.touch()
        sibling.unlink()
        await asyncio.wait_for(seen.wait(), 2)
        await asyncio.sleep(.08)
        self.assertEqual(count, len(self.queries))
        self.summaries = self.database(self.paths.db, "")
        self.summary("RUNNING")
        await self.expect(q, "running")

    async def test_wal_burst_has_one_callback_per_batch_and_skips_unchanged_queues(self):
        self.codex()
        self.turn("completed")
        batches = []
        class Measured(status_watch._IndexNotices):
            def _notify(self):
                batches.append(self.batch is None)
                super()._notify()

        self.enterContext(patch.object(status_watch, "_IndexNotices", Measured))
        _, q = self.watch(codex)
        await self.expect(q, "idle")
        group = next(iter(status_watch._groups.values()))
        waiting = next(iter(group.subscribers))
        put = self.enterContext(patch.object(waiting, "put_nowait", wraps=waiting.put_nowait))
        for index in range(18):
            self.turn("inProgress", index, self.other)
            await asyncio.sleep(.003)
        await asyncio.sleep(.1)
        self.assertTrue(batches and all(batches))
        put.assert_not_called()
        self.turn("inProgress", 2)
        await self.expect(q, "running")
        self.turn("completed", 2)
        await self.expect(q, "idle")
        self.assertEqual(put.call_count, 2)

    async def test_missing_or_linked_indices_do_not_read_another_directory(self):
        self.codex()
        self.turn("inProgress")
        self.history.close()
        p = self.home / "thread_history_1.sqlite"
        p.rename(self.home / "other")
        p.symlink_to(self.home / "other")
        _, q = self.watch(codex)
        await self.expect(q, "unknown")
        self.assertFalse(self.queries)

    async def test_terminal_watcher_failure_clears_visible_activity(self):
        self.gravity()
        self.summary("ACTIVE")
        task, q = self.watch(gravity)
        await self.expect(q, "running")
        self.summaries.close()
        self.paths.db.rename(self.home / "other")
        self.paths.db.symlink_to(self.home / "other")
        await self.expect(q, "unknown")
        await asyncio.wait_for(task, 3)
        self.assertFalse(status_watch._groups)

    async def test_absent_store_rechecks_when_created_not_on_a_timer(self):
        _, q = self.watch(gravity)
        await self.expect(q, "unknown")
        self.gravity()
        self.summary("ACTIVE")
        await self.expect(q, "running")


@unittest.skipUnless(hasattr(select, "kqueue"), "Requires macOS vnode notifications")
class LocalStatus(Subscription, LocalCodexFixture, unittest.IsolatedAsyncioTestCase):
    """One real isolated app-server using the temporary HOME and loopback fixture."""

    async def test_observing_does_not_start_a_client_or_acquire_a_writer(self):
        q = asyncio.Queue()
        observer = asyncio.create_task(codex.watch_status(self.root, self.tid, q.put_nowait))
        self.addAsyncCleanup(self.stop, observer)
        await self.expect(q, "idle")
        self.assertFalse(self.calls)
        self.server.release.clear()
        worker = asyncio.create_task(self.owner.run("仅发送到隔离的回环服务"))
        try:
            await self.expect(q, "running")
        finally:
            self.server.release.set()
            self.assertEqual(await asyncio.wait_for(worker, 6), "回执 2")
        await self.expect(q, "idle")
        self.assertEqual([m for m, _ in self.calls], ["turn/start"])
        self.assertTrue(self.owner.owns_session)
        await self.owner.close()
        self.assertFalse(codex._writer_busy(self.home, self.tid))
        self.assertFalse(observer.done())
