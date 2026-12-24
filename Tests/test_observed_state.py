"""Offline remote status events. Only disposable SQLite stores and synthetic notifications."""
import asyncio
import json
from pathlib import Path
import select
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from adapters import codex, gravity
from adapters.gravity_sidecar import Paths


class Observed(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.root = self.home / "selected"
        self.root.mkdir()
        self.session = str(uuid.uuid4())
        self.other = str(uuid.uuid4())
        self.queue = asyncio.Queue()
        self.published = []

    def db(self, path, schema):
        path.parent.mkdir(parents=True, exist_ok=True)
        db = sqlite3.connect(path, isolation_level=None)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL").fetchall()
        db.executescript(schema)
        return db

    def emit(self, event):
        self.published.append(event)
        self.queue.put_nowait(event)

    def states(self):
        events = [e for e in self.published if e["type"] == "remote"]
        for event in events:
            self.assertEqual(set(event), {"type", "status"})
        return [event["status"] for event in events]

    async def event(self, kind):
        async with asyncio.timeout(3):
            while True:
                event = await self.queue.get()
                if event["type"] == kind:
                    return event

    async def status(self, expected):
        self.assertEqual(await self.event("remote"), dict(type="remote", status=expected))

    async def observe(self, agent):
        listener = asyncio.create_task(agent.observe())

        async def cleanup():
            await agent.close()
            await asyncio.gather(listener, return_exceptions=True)

        self.addAsyncCleanup(cleanup)
        await self.event("status")
        self.assertFalse(listener.done())
        return listener

    def tearDown(self):
        self.assertNotIn("PRIVATE", str(self.published))


class CodexState(Observed):
    def adapter(self):
        return codex.Adapter(str(self.root), dict(session=self.session, attached=True), self.emit)

    def database(self):
        """Replace only the startup identity lookup. Exercise the real read-only WAL subscription."""
        agent = self.adapter()
        rpc = SimpleNamespace(workspace=str(self.root), home=self.home, start=AsyncMock(), close=AsyncMock())
        self.lookup = rpc
        self.enterContext(patch.object(codex, "_RPC", return_value=rpc))
        self.enterContext(patch.object(codex, "_threads", AsyncMock(return_value=[dict(historyMode="paginated")])))
        state = self.db(self.home / "state_5.sqlite", """
            CREATE TABLE threads(id, cwd, model, archived, agent_nickname, agent_path, tokens_used);
            CREATE TABLE thread_spawn_edges(parent_thread_id, child_thread_id);
        """)
        state.execute("INSERT INTO threads VALUES (?,?,NULL,0,NULL,NULL,0)", (self.session, str(self.root)))
        self.history = self.db(self.home / "thread_history_1.sqlite", """
            CREATE TABLE thread_turns(thread_id,turn_id,rollout_ordinal,status,final_agent_item_id,root_turn_id);
            CREATE TABLE thread_items(thread_id,turn_id,item_id,item_type,updated_at_ordinal,item_json);
        """)
        return agent

    def turn(self, index, status, *, session=None):
        self.history.execute("INSERT INTO thread_turns VALUES(?,?,?,?,NULL,NULL)",
                             (session or self.session, f"turn-{index}", index, status))

    def activity(self, index):
        self.history.execute("INSERT INTO thread_items VALUES (?, 'turn-2', ?, 'plan', ?, ?)",
                             (self.session, f"item-{index}", index, '{"text":"PRIVATE"}'))

    @unittest.skipUnless(hasattr(select, "kqueue"), "macOS WAL observer")
    async def test_existing_and_new_turns_drive_only_the_selected_agent(self):
        agent = self.database()
        self.turn(1, "completed")
        self.history.execute("INSERT INTO thread_items VALUES (?, 'turn-1', 'old', 'agentMessage', 1, ?)",
                             (self.session, '{"text":"PRIVATE"}'))
        await self.observe(agent)
        self.assertEqual(self.states(), ["idle"])
        self.turn(2, "inProgress", session=self.other)
        self.activity(2)
        await self.event("activity")
        self.assertEqual(self.states(), ["idle"])
        self.turn(2, "inProgress")
        await self.status("running")
        self.activity(3)
        await self.event("activity")
        self.assertEqual(self.states(), ["idle", "running"])
        self.history.execute("UPDATE thread_turns SET status='interrupted' WHERE thread_id=? AND rollout_ordinal=2",
                             (self.session,))
        await self.status("idle")
        self.turn(3, "failed")
        await self.status("error")
        self.assertEqual(self.states(), ["idle", "running", "idle", "error"])

    @unittest.skipUnless(hasattr(select, "kqueue"), "macOS WAL observer")
    async def test_attaching_mid_turn_reports_running_without_queue_only_side_effects(self):
        agent = self.database()
        self.turn(1, "inProgress")
        agent._subscribe(self.lookup, {"historyMode": "paginated"})
        self.addAsyncCleanup(agent.close)
        self.assertFalse(self.states())
        await self.observe(agent)
        self.assertEqual(self.states(), ["running"])
        self.history.execute("UPDATE thread_turns SET status='completed' WHERE thread_id=?", (self.session,))
        await self.status("idle")
        self.assertEqual(self.states(), ["running", "idle"])

    @unittest.skipUnless(hasattr(select, "kqueue"), "macOS WAL observer")
    async def test_empty_history_unknown_codes_and_batched_commits(self):
        agent = self.database()
        await self.observe(agent)
        self.assertFalse(self.states())
        self.turn(1, "futureStatus")
        self.activity(1)
        await self.event("activity")
        self.assertFalse(self.states())
        self.history.execute("BEGIN")
        self.turn(2, "completed")
        self.turn(3, "inProgress")
        self.history.execute("COMMIT")
        await self.status("running")
        self.assertEqual(self.states(), ["running"])

    async def test_owned_thread_flags_require_observation_and_do_not_cross_turns(self):
        agent = self.adapter()
        agent._owned = True  # No app-server process. Deliver typed notifications directly.

        def changed(kind, flags=None, tid=None):
            state = dict(type=kind)
            if flags is not None:
                state["activeFlags"] = flags
            agent._event("thread/status/changed", dict(threadId=tid or self.session, status=state))

        changed("active", [])
        self.assertFalse(self.states())
        await self.observe(agent)
        changed("active", [], self.other)
        changed("notLoaded")
        changed("active", ["unknown"])
        self.assertFalse(self.states())
        changed("active", [])
        agent._event("turn/started", dict(threadId=self.session, turn=dict(id="live", status="inProgress")))
        changed("active", ["waitingOnApproval"])
        changed("active", ["waitingOnUserInput"])
        agent._event("turn/completed", dict(threadId=self.session, turn=dict(id="stale", status="failed")))
        changed("active", [])
        changed("systemError")
        agent._event("turn/completed", dict(threadId=self.session, turn=dict(id="live", status="failed")))
        changed("idle")
        await agent.close()
        changed("active", [])
        self.assertEqual(self.states(), ["running", "waiting", "running", "error", "idle"])


@unittest.skipUnless(hasattr(select, "kqueue"), "macOS WAL observer")
class GravityState(Observed):
    def setUp(self):
        super().setUp()
        self.paths = Paths(self.home)
        self.enterContext(patch.object(gravity, "Paths", return_value=self.paths))
        self.enterContext(patch.object(gravity, "_bindings", return_value=[]))
        self.summaries = self.db(self.paths.db, """
            CREATE TABLE conversation_summaries(conversation_id TEXT PRIMARY KEY, project_id,
                workspace_uris,status,killed,not_fully_idle,step_count,agent_name,parent_conversation_id);
        """)
        self.agent = gravity.Adapter(str(self.root), dict(session=self.session), self.emit)

    def row(self, code, *, killed=0, pending=0, child=False, elsewhere=False):
        uri = (self.home if elsewhere else self.root).as_uri()
        self.summaries.execute("INSERT OR REPLACE INTO conversation_summaries VALUES(?,?,?,?,?,?,0,'Agent',?)",
                               (self.other if child else self.session, "project", json.dumps([uri]),
                                "CASCADE_RUN_STATUS_" + code, killed, pending, self.session if child else None))

    async def test_observed_summary_states_are_scoped_and_deduplicated(self):
        self.row("IDLE")
        await self.observe(self.agent)
        self.assertEqual(self.states(), ["idle"])
        self.row("RUNNING", child=True)
        await self.event("child")
        self.assertEqual(self.states(), ["idle"])
        for code, expected in (("RUNNING", "running"), ("WAITING", "waiting"),
                               ("ERROR", "error"), ("COMPLETED", "idle")):
            self.row(code)
            await self.status(expected)
        self.row("IDLE", pending=1)
        await self.status("running")
        self.row("RUNNING", killed=1)
        await self.status("idle")
        self.assertEqual(self.states(), ["idle", "running", "waiting", "error", "idle", "running", "idle"])

    async def test_unknown_status_and_local_wait_are_not_remote_signals(self):
        self.row("UNSPECIFIED")
        await self.observe(self.agent)
        self.assertFalse(self.states())
        self.agent._current = gravity.Turn("project", 10, b"fixture")
        self.agent._activity({"status": "done", "steps": 1}, [])
        self.assertFalse(self.states())
        self.row("ACTIVE")
        await self.status("running")
        self.assertEqual(self.states(), ["running"])

    async def test_active_turn_does_not_publish_remote_without_observation(self):
        self.row("RUNNING")
        with patch.object(self.agent, "_advance", return_value="fixture"):
            self.assertEqual(await self.agent._watch(), "fixture")
        self.assertFalse(self.states())
        self.assertEqual((await self.event("status"))["text"], "Antigravity · 执行中")
        listener = asyncio.create_task(self.agent.observe())
        try:
            await self.status("running")
            self.assertEqual(self.states(), ["running"])
        finally:
            await self.agent.close()
            await asyncio.gather(listener, return_exceptions=True)

    async def test_other_projects_cannot_set_state(self):
        self.row("RUNNING", elsewhere=True)
        with self.assertRaises(gravity.Problem):
            await self.agent.observe()
        self.assertFalse(self.states())


if __name__ == "__main__":
    unittest.main()
