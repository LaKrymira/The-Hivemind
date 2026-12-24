"""Codex bridge checks. Real CLI talks only to a loopback Responses fixture."""
import asyncio
import json
import os
from pathlib import Path
import select
import sqlite3
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch
import uuid

from adapters import codex


class FakeResponses:
    """Stand-in for a model, with an event-controlled end of each stream."""

    def __init__(self):
        self.requests = []
        self.answers = {}
        self.started = asyncio.Queue()
        self.release = asyncio.Event()
        self.release.set()
        self.writers = set()

    async def start(self):
        self.server = await asyncio.start_server(self.handle, "127.0.0.1", 0)
        return self.server.sockets[0].getsockname()[1]

    async def close(self):
        self.release.set()
        self.server.close()
        await self.server.wait_closed()
        for writer in list(self.writers):
            writer.close()

    async def handle(self, reader, writer):
        self.writers.add(writer)
        try:
            headers = (await reader.readuntil(b"\r\n\r\n")).decode()
            length = next(int(h.split(":", 1)[1]) for h in headers.splitlines()
                          if h.lower().startswith("content-length:"))
            body = await reader.readexactly(length)
            self.requests.append(body)
            index = len(self.requests)
            self.started.put_nowait(index)
            answer = self.answers.get(index, f"回执 {index}")
            msg = {"type": "message", "role": "assistant", "id": f"msg_{index}",
                   "phase": "final_answer", "content": [{"type": "output_text", "text": answer}]}

            async def push(kind, **rest):
                data = json.dumps({"type": kind, **rest})
                writer.write(f"data: {data}\n\n".encode())
                await writer.drain()

            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n"
                         b"X-Codex-Primary-Used-Percent: 19\r\nX-Codex-Primary-Window-Minutes: 300\r\n"
                         b"X-Codex-Primary-Reset-At: 1898000000\r\n"
                         b"X-Codex-Secondary-Used-Percent: 33\r\nX-Codex-Secondary-Window-Minutes: 10080\r\n\r\n")
            await push("response.created", response={"id": f"resp_{index}"})
            await push("response.output_item.added", item={**msg, "content": []})
            await push("response.output_text.delta", item_id=msg["id"], delta=answer[:3])
            await self.release.wait()
            await push("response.output_text.delta", item_id=msg["id"], delta=answer[3:])
            await push("response.output_item.done", item=msg)
            await push("response.completed", response={"id": f"resp_{index}", "status": "completed",
                       "usage": {"input_tokens": 412, "output_tokens": 85, "total_tokens": 497,
                                 "input_tokens_details": {"cached_tokens": 222},
                                 "output_tokens_details": {"reasoning_tokens": 35}}})
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()
            self.writers.discard(writer)


class Logic(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()

    async def test_filters_local_items_and_children(self):
        out = []
        adapter = codex.Adapter(str(self.root), {"write": True, "role": "review"}, out.append)
        self.assertFalse(adapter.write)
        adapter._owned = True
        adapter.session = "root"
        adapter._event("turn/started", {"threadId": "root", "turn": {"id": "t"}})
        for item in [
            {"type": "reasoning", "content": ["sensitive"]},
            {"type": "agentMessage", "text": "sensitive", "phase": "final_answer",
             "moderation": {"display": {"mode": "hide"}}},
            {"type": "commandExecution", "aggregatedOutput": "sensitive"},
            {"type": "fileChange", "status": "completed", "changes": [
                {"path": "src/a.py", "kind": {"type": "update"}, "diff": "sensitive"},
                {"path": "../sensitive", "kind": {"type": "add"}}]},
            {"type": "subAgentActivity", "kind": "started", "agentThreadId": "a", "agentPath": "/root/a"},
        ]:
            adapter._event("item/completed", {"threadId": "root", "turnId": "t", "item": item})
        adapter._event("item/completed", {"threadId": "a", "turnId": "ta", "item": {
            "type": "collabAgentToolCall", "tool": "spawnAgent", "receiverThreadIds": ["b"],
            "agentsStates": {"b": {"status": "completed", "message": "sensitive"}}}})
        adapter._event("item/completed", {"threadId": "foreign", "item": {
            "type": "agentMessage", "phase": "commentary", "text": "sensitive"}})
        adapter._event("item/started", {"threadId": "root", "turnId": "t", "item": {
            "id": "m", "type": "agentMessage", "phase": "final_answer"}})
        for chunk in ("api", "_k", "ey", "=", "sensitive"):
            adapter._event("item/agentMessage/delta", {"threadId": "root", "turnId": "t",
                                                       "itemId": "m", "delta": chunk})
        self.assertNotIn("sensitive", str(out))
        self.assertEqual([e["path"] for e in out if e["type"] == "change"], ["src/a.py"])
        self.assertEqual([(e["id"], e["parent"], e["status"]) for e in out if e["type"] == "child"],
                         [("a", "", "running"), ("b", "a", "done")])
        self.assertNotIn("abc123456789", codex._public("api_key=abc123456789"))
        await adapter.close()

    async def test_reject_unrelated_threads_and_directories(self):
        with self.assertRaises(codex.CodexError):
            codex.Adapter(str(self.root), {"session": "../private"}, lambda _: None)
        with self.assertRaises(codex.CodexError):
            codex.Adapter("relative", {}, lambda _: None)

    async def test_usage_is_sparse_thread_scoped_and_uninverted(self):
        out = []
        a = codex.Adapter(str(self.root), {}, out.append)
        a._owned = True
        a.session = "root"
        usage = {"total": {"totalTokens": 2300, "cachedInputTokens": 0, "outputTokens": -1},
                 "last": {"totalTokens": 1024}, "modelContextWindow": None}
        a._event("thread/tokenUsage/updated", {"threadId": "foreign", "tokenUsage": usage})
        self.assertFalse(out)
        a._event("thread/tokenUsage/updated", {"threadId": "root", "tokenUsage": usage})
        self.assertEqual(out[-1], {"type": "usage", "scope": "session", "cached": 0,
                                  "total": 2300, "context": 1024})
        snapshot = {"accountId": "hidden", "rateLimitsByLimitId": {
            "codex": {"primary": {"usedPercent": 12.25, "windowDurationMins": 300, "resetsAt": 1898000000},
                      "secondary": {"usedPercent": 200}},
            "team": {"limitName": "团队", "secondary": {"usedPercent": 55, "windowDurationMins": 10080}}}}
        self.assertEqual(codex._limits(snapshot), [
            {"name": "5 小时", "percent": 12.25, "reset": 1898000000}, {"name": "团队 · 7 天", "percent": 55}])
        a._event("account/rateLimits/updated", {"rateLimits": snapshot["rateLimitsByLimitId"]["codex"]})
        a._event("account/rateLimits/updated", {"rateLimits": {
            "primary": {"usedPercent": 15, "windowDurationMins": 300}}})
        self.assertEqual(out[-1]["limits"], [{"name": "5 小时", "percent": 15, "reset": 1898000000}])
        await a.close()


@unittest.skipUnless(hasattr(select, "kqueue"), "Mac kqueue required")
class History(unittest.IsolatedAsyncioTestCase):
    """Small synthetic tables, never a live user's store."""

    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        base = Path(tmp.name).resolve()
        self.rpc = SimpleNamespace(home=base, workspace=str(base))

        def connect(name, definitions):
            db = sqlite3.connect(base / name, isolation_level=None)
            self.addCleanup(db.close)
            db.execute("PRAGMA journal_mode=WAL").fetchall()
            db.executescript(definitions)
            return db

        self.state = connect("state_5.sqlite", """
            CREATE TABLE threads (id, cwd, model, archived, agent_nickname, agent_path, tokens_used);
            CREATE TABLE thread_spawn_edges (parent_thread_id,child_thread_id);
        """)
        for tid in ("root", "child", "sub", "other"):
            self.state.execute("INSERT INTO threads VALUES (?,?,?,0,?,?,0)",
                               (tid, str(base), "test", tid, "/" + tid))
        self.history = connect("thread_history_1.sqlite", """
            CREATE TABLE thread_turns (thread_id,turn_id,rollout_ordinal,status,final_agent_item_id,root_turn_id);
            CREATE TABLE thread_items (thread_id,turn_id,item_id,item_type,updated_at_ordinal,item_json);
            INSERT INTO thread_turns VALUES ('root','old',1,'completed','oldm','old');
            INSERT INTO thread_items VALUES ('root','old','oldm','agentMessage',1,'{"text":"old answer"}');
        """)
        self.events = []
        self.wake = asyncio.Event()

        def receive(kind, data):
            self.events.append((kind, data))
            if kind in ("end", "child", "usage"):
                self.wake.set()

        self.watch = codex._Watch(self.rpc, "root", receive, lambda text: receive("lost", text))
        self.addCleanup(self.watch.close)

    async def test_updates_only_after_write_and_only_public_fields(self):
        self.assertFalse(self.events)
        with patch.object(self.watch, "_read", wraps=self.watch._read) as projection:
            await asyncio.sleep(.23)
            self.assertEqual(projection.call_count, 0)
        self.state.executescript("""
            INSERT INTO thread_spawn_edges VALUES ('root','child'),('child','sub');
            UPDATE threads SET tokens_used=150 WHERE id='root';
        """)
        self.history.executescript("""
            BEGIN;
            INSERT INTO thread_turns VALUES ('root','new',2,'completed','b','new');
            INSERT INTO thread_turns VALUES ('child','x',1,'completed',NULL,'new');
            INSERT INTO thread_turns VALUES ('sub','y',1,'inProgress',NULL,'new');
            INSERT INTO thread_turns VALUES ('other','q',1,'completed','r','q');
            INSERT INTO thread_items VALUES ('other','q','r','agentMessage',1,'{"text":"foreign"}');
            INSERT INTO thread_items VALUES ('root','new','s','userMessage',2,
                '{"clientId":"client-2","text":"prompt"}');
            INSERT INTO thread_items VALUES ('root','new','x','commandExecution',3,
                '{"command":"sensitive cmd","aggregatedOutput":"sensitive output"}');
            INSERT INTO thread_items VALUES ('root','new','i','fileChange',4,
                '{"changes":[{"path":"file.py","kind":{"type":"add"},"diff":"sensitive diff"}]}');
            INSERT INTO thread_items VALUES ('root','new','b','agentMessage',5,
                '{"text":"new answer","phase":"final_answer"}');
            COMMIT;
        """)
        await asyncio.wait_for(self.wake.wait(), 2)
        self.assertIn(("end", ("new", "completed", "new answer")), self.events)
        self.assertIn(("client", ("new", "client-2")), self.events)
        self.assertEqual([d["path"] for k, d in self.events if k == "change"], ["file.py"])
        self.assertEqual([(d["id"], d["parent"], d["status"]) for k, d in self.events if k == "child"],
                         [("child", "", "done"), ("sub", "child", "running")])
        for secret in ("sensitive", "foreign", "old answer", "prompt"):
            self.assertNotIn(secret, str(self.events))
        self.wake.clear()
        self.state.execute("UPDATE threads SET tokens_used=165 WHERE id='root'")
        await asyncio.wait_for(self.wake.wait(), 2)
        self.assertEqual([d["total"] for k, d in self.events if k == "usage"], [150, 165])
        self.assertEqual(sum(k == "end" for k, _ in self.events), 1)

    async def test_no_recovery_of_hidden_answer(self):
        self.history.executescript("""
            INSERT INTO thread_turns VALUES ('root','new',2,'completed','b','new');
            INSERT INTO thread_items VALUES ('root','new','b','agentMessage',2,
                '{"text":"sensitive","phase":"final_answer","moderation":{"display":{"mode":"hide"}}}');
        """)
        await asyncio.wait_for(self.wake.wait(), 2)
        self.assertIn(("end", ("new", "completed", "")), self.events)
        self.assertNotIn("sensitive", str(self.events))


@unittest.skipUnless(hasattr(select, "kqueue"), "Mac kqueue required")
class LocalCLI(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        base = Path(self.tmp.name).resolve()
        self.home = base / "isolated-cli"
        self.home.mkdir()
        self.root = str(base / "测试 项目")
        Path(self.root).mkdir()
        self.other = str(base / "different")
        Path(self.other).mkdir()
        try:
            binary = codex._binary(self.root)
        except codex.CodexError:
            self.skipTest("Codex CLI missing")
        self.server = FakeResponses()
        port = await self.server.start()
        self.addAsyncCleanup(self.server.close)
        env = {"HOME": str(base), "CODEX_HOME": str(self.home),
               "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
               "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
               "PATH": "/usr/bin:/bin:" + str(Path(binary).parent)}
        self.enterContext(patch.dict(os.environ, env, clear=True))
        (self.home / "config.toml").write_text(
            'model="gpt-6.3-astra"\nmodel_provider="fixture"\n[model_providers.fixture]\n'
            f'name="fixture"\nbase_url="http://127.0.0.1:{port}/v1"\nwire_api="responses"\n')
        original = codex._RPC.call

        async def check(rpc, method, params, *args, **kw):
            if method in ("turn/start", "turn/steer", "thread/queue/add"):
                self.assertEqual(rpc.home, self.home)
                self.assertIn(params["threadId"], allowed)
            result = await original(rpc, method, params, *args, **kw)
            if method in ("thread/start", "thread/resume"):
                self.assertEqual(rpc.home, self.home)
                self.assertEqual(result["modelProvider"], "fixture")
                allowed.add(result["thread"]["id"])
            return result

        allowed = set()
        self.enterContext(patch.object(codex._RPC, "call", check))
        self.events = []
        self.queue = asyncio.Queue()
        self.tasks = []

    def make(self, **settings):
        def emit(e):
            self.events.append(e)
            self.queue.put_nowait(e)
        obj = codex.Adapter(self.root, settings, emit)
        self.addAsyncCleanup(obj.close)
        return obj

    async def wait_event(self, name, wording=""):
        async with asyncio.timeout(6):
            while True:
                item = await self.queue.get()
                if item["type"] == name and wording in item.get("text", ""):
                    return item

    def launch(self, coroutine):
        task = asyncio.create_task(coroutine)
        self.tasks.append(task)
        return task

    async def asyncTearDown(self):
        self.server.release.set()
        for task in self.tasks:
            if not task.done():
                task.cancel()
        await asyncio.gather(*self.tasks, return_exceptions=True)

    async def test_managed_roundtrip_and_resume(self):
        a = self.make(role="worker", write=True)
        self.assertEqual(await asyncio.wait_for(a.run("第一次"), 6), "回执 1")
        tid = a.session
        self.assertTrue(tid)
        self.assertIn("回执 1", "".join(x["text"] for x in self.events if x["type"] == "delta"))
        self.assertEqual(await asyncio.wait_for(a.run("继续"), 6), "回执 2")
        self.assertEqual(a.session, tid)
        usage = [e for e in self.events if e["type"] == "usage" and "input" in e][-1]
        self.assertEqual([usage[k] for k in ("input", "output", "cached", "total", "context")],
                         [824, 170, 444, 994, 497])
        self.assertGreater(usage["window"], 0)
        self.assertEqual(usage["scope"], "session")
        limits = [e for e in self.events if e["type"] == "usage" and "limits" in e][-1]["limits"]
        self.assertEqual(limits[0], {"name": "5 小时", "percent": 19, "reset": 1898000000})
        self.assertEqual(limits[1]["percent"], 33)
        self.assertIn("回执 1", self.server.requests[1].decode(errors="ignore"))
        self.assertFalse(await a.steer("不再运行"))
        foreign = await codex.discover(self.other)
        self.assertTrue(foreign["available"])
        self.assertFalse(foreign["sessions"])
        await a.close()
        b = self.make(session=tid)
        self.assertEqual(await asyncio.wait_for(b.run("接续"), 6), "回执 3")
        self.assertEqual(b.session, tid)
        self.assertIn("回执 2", self.server.requests[2].decode(errors="ignore"))

    async def test_desktop_queue_correlates_only_own_message(self):
        owner = self.make()
        self.server.release.clear()
        original = self.launch(owner.run("原客户端消息"))
        await self.wait_event("delta")
        catalog = await codex.discover(self.root)
        self.assertEqual(catalog["sessions"][0]["status"], "已打开")
        self.assertEqual(catalog["sessions"][0]["id"], owner.session)
        listener = self.make(session=owner.session)
        observe = self.launch(listener.observe())
        await self.wait_event("status", "已订阅")
        self.assertIsNone(listener.rpc.process)
        request = self.launch(listener.run("发给原线程的消息"))
        await self.wait_event("status", "已送入")
        self.assertFalse(request.done())
        self.assertFalse(await listener.steer("不能抢占原客户端"))
        self.server.release.set()
        self.assertEqual(await asyncio.wait_for(original, 5), "回执 1")
        self.assertEqual(await asyncio.wait_for(request, 15), "回执 2")
        # The desktop observer now projects the timestamped per-request counters
        # as well as the cumulative total. The owner's RPC has no sampleAt.
        reports = [e for e in self.events if e["type"] == "usage" and e.get("sampleAt")]
        self.assertIn(994, [e.get("total") for e in reports])
        self.assertIn((994, 497), [(e.get("total"),e.get("context")) for e in reports])
        incoming = [x["text"] for x in self.events if x["type"] == "incoming"]
        self.assertEqual(incoming, ["回执 1"])
        self.assertEqual(len(self.server.requests), 2)
        self.assertIn("发给原线程的消息", self.server.requests[1].decode(errors="ignore"))
        await listener.close()
        await asyncio.wait_for(observe, 1)
        self.assertFalse(owner.rpc.closed)

    async def test_cancel_waiting_turn_does_not_emit_an_unhandled_receipt(self):
        self.server.release.clear()
        owner = self.make()
        loop = asyncio.get_running_loop()
        old, faults = loop.get_exception_handler(), []
        loop.set_exception_handler(lambda _loop, context: faults.append(context.get("message")))
        try:
            task = self.launch(owner.run("cancel local fixture"))
            await asyncio.wait_for(self.server.started.get(), 6)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 6)
            await asyncio.sleep(0)
            self.assertIsNone(owner._answer)
            self.assertEqual(faults, [])
        finally:
            self.server.release.set()
            loop.set_exception_handler(old)

    async def test_cancel_queued_only(self):
        self.server.release.clear()
        owner = self.make()
        original = self.launch(owner.run("原始"))
        await self.wait_event("delta")
        listener = self.make(session=owner.session)
        request = self.launch(listener.run("排队后取消"))
        await self.wait_event("status", "已送入")
        await listener.cancel()
        with self.assertRaises(codex.CodexError):
            await request
        self.assertFalse(original.done())
        self.server.release.set()
        self.assertEqual(await asyncio.wait_for(original, 5), "回执 1")
        self.assertEqual(len(self.server.requests), 1)

    async def test_interrupt_owned_and_steer(self):
        self.server.release.clear()
        owner = self.make()
        task = self.launch(owner.run("协作"))
        await self.wait_event("delta")
        self.assertTrue(await owner.steer("补充"))
        await owner.cancel()
        with self.assertRaises(codex.CodexError):
            await task

    async def test_no_external_thread_binding(self):
        a = self.make(session=str(uuid.uuid4()))
        with self.assertRaises(codex.CodexError):
            await a.run("不能越过目录边界")
        self.assertEqual(self.server.requests, [])

    async def test_owner_change_requires_explicit_rebinding(self):
        a = self.make()
        self.assertEqual(await asyncio.wait_for(a.run("第一轮"), 6), "回执 1")
        b = self.make(session=a.session, attached=False)
        with self.assertRaisesRegex(codex.CodexError, "接管"):
            await b.run("未获允许")
        self.assertEqual(len(self.server.requests), 1)


if __name__ == "__main__":
    unittest.main()
