"""Offline project fixtures, local Unix sockets and real macOS vnode notifications."""
import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch
import uuid

from adapters import gravity as g, gravity_sidecar as sc
from adapters.gravity_events import Snapshot, transcript


def uid():
    return str(uuid.uuid4())


def save(path, obj):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    path.write_text(json.dumps(obj), encoding="utf8")


def answer(i, text):
    return dict(step_index=i, type="PLANNER_RESPONSE", status="DONE", model="mock-model",
                content=text, thinking="HIDDEN_THINKING")


def user(i, text):
    return dict(step_index=i, type="USER_INPUT", content=text)


async def next_matching(queue, predicate):
    # The fixture launches a separate simulated CLI. A cold start on a busy
    # Mac can take more than two seconds even before the first socket receipt.
    async with asyncio.timeout(6):
        while True:
            event = await queue.get()
            if predicate(event):
                return event


class Gravity(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.paths = sc.Paths(Path(tmp.name).resolve())
        override = patch.object(g, "Paths", return_value=self.paths)
        override.start()
        self.addCleanup(override.stop)
        work = self.paths.home / "蜂群 workspace"
        work.mkdir()
        self.root = str(work)
        self.project = uid()
        self.cid = uid()
        self.uri = work.as_uri()
        self.config = self.paths.config / "config.json"
        save(self.config, {"other": 17, "sidecars": {"other": {"enabled": True}}})
        self._project(self.project)
        self.paths.agentapi.parent.mkdir(parents=True)
        self.paths.agentapi.write_text("""#!/usr/bin/env python3
import json,sys
from pathlib import Path
a = sys.argv[1:]
Path(__file__).with_name('record').write_text(json.dumps(a))
if a[0] == 'new-conversation':
    receipt = {'newConversation': {'conversationId': '%s'}}
else:
    receipt = {'sendMessage': {'recipientId': a[-2], 'content': a[-1], 'asUser': True}}
print(json.dumps({'response': receipt}))
""" % self.cid)
        self.paths.agentapi.chmod(0o700)
        self.db = sqlite3.connect(self.paths.db)
        self.addCleanup(self.db.close)
        self.db.execute("PRAGMA journal_mode=wal")
        self.db.execute("""CREATE TABLE conversation_summaries (
                conversation_id TEXT PRIMARY KEY, project_id TEXT, workspace_uris TEXT, title TEXT,
                status TEXT, step_count INTEGER, killed INTEGER, not_fully_idle INTEGER,
                last_modified_time INTEGER, agent_name TEXT, parent_conversation_id TEXT)""")
        self.db.commit()
        self.items = []
        self.events = asyncio.Queue()
        self.sent = []
        self.agent = None
        self.addAsyncCleanup(self._close)

    def _project(self, project, uri=None, owner=None):
        data = dict(id=project, projectResources={"resources": [{"folderUri": uri or self.uri}]})
        if owner:
            data["sidecar"] = {"sidecarId": owner}
        save(self.paths.config / "projects" / (project + ".json"), data)

    def _row(self, steps, status="IDLE", *, cid=None, pid=None, title="会话", uris=None, parent=None):
        self.db.execute("INSERT OR REPLACE INTO conversation_summaries VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                        (cid or self.cid, pid or self.project, json.dumps([self.uri] if uris is None else uris),
                         title, "CASCADE_RUN_STATUS_" + status, steps, 0, 0, 5, "子代理", parent))
        self.db.commit()

    def _steps(self, *steps, replace=False):
        path = transcript(self.paths, self.cid)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".tmp") if replace else path
        with tmp.open("w" if replace else "a") as f:
            for step in steps:
                f.write(json.dumps(step) + "\n")
        if replace:
            os.replace(tmp, path)

    def _emit(self, event):
        self.items.append(event)
        self.events.put_nowait(event)

    async def _event(self, kind, text=None):
        return await next_matching(self.events, lambda e: e["type"] == kind
                                   and (not text or text in e.get("text", "")))

    def _agent(self, cid="", model=""):
        self.agent = g.Adapter(self.root, dict(name="工蜂", model=model, session=cid), self._emit)
        return self.agent

    async def _close(self):
        if self.agent:
            await self.agent.close()

    async def _server(self, legacy=False, uncertain=False):
        if legacy:
            key = sc.key_for(self.root)
            name = "codex-monitor-" + key
            doc = sc.read_json(self.config)
            doc["sidecars"][name] = {"enabled": True, "projectId": self.project}
            save(self.config, doc)
            save(self.paths.state(True) / (key + ".binding.json"),
                 dict(workspace=self.root, project_id=self.project, sidecar=name))
        else:
            await g.configure(self.root, "bind")
        path = self.paths.socket(self.root, legacy)

        async def handle(reader, writer):
            try:
                req = json.loads(await reader.readline())
                if req["op"] == "ping":
                    rsp = dict(project_id=self.project, followup_as_user=True, online=True,
                               model_selection=not legacy)
                else:
                    self.sent.append(req)
                    if uncertain:
                        return
                    if legacy:
                        rsp = dict(project_id=self.project, status="accepted", conversation_id=self.cid,
                                   request_id=req["request_id"], deduplicated=False)
                    else:
                        rsp = await sc.perform(self.paths, self.root, self.project, req)
                writer.write(json.dumps(rsp).encode() + b"\n")
                await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        srv = await asyncio.start_unix_server(handle, path=str(path))
        path.chmod(0o600)

        async def cleanup():
            srv.close()
            await srv.wait_closed()
            path.unlink(missing_ok=True)

        self.addAsyncCleanup(cleanup)

    async def test_discovery_never_binds_or_leaks(self):
        self._row(4)
        self._row(0, cid=uid(), pid=uid(), uris=["file:///tmp/other"], title="OTHER_PROJECT")
        self._row(0, cid=uid(), uris=[self.uri, "file:///tmp"], title="OTHER_SHARED_FOLDER")
        before = self.config.read_bytes()
        found = await g.discover(self.root)
        self.assertEqual(found["sessions"], [{"id": self.cid, "label": "会话", "status": "空闲",
                                              "mode": "仅观察", "model": ""}])
        self.assertFalse(found["available"])
        self.assertEqual([a["id"] for a in found["actions"]], ["bind"])
        self.assertFalse(self.paths.state().exists())
        self.assertEqual(before, self.config.read_bytes())
        with self.assertRaisesRegex(sc.Problem, "仅支持观察"):
            await self._agent(self.cid).run("no dispatch")
        self.assertFalse(self.paths.agentapi.with_name("record").exists())

    async def test_binding_lifecycle_and_migration(self):
        before = sc.read_json(self.config)
        await g.configure(self.root, "bind")
        directory = self.paths.directory(self.root)
        self.assertEqual((directory / "gravity_sidecar.py").read_bytes(), Path(sc.__file__).read_bytes())
        binding = sc.find_binding(self.paths, self.root)
        self.assertEqual(binding.project_id, self.project)
        self.assertFalse((await g.discover(self.root))["available"])
        new_project = uid()
        self._project(new_project, owner=directory.name)
        settings = sc.read_json(self.config)
        settings["sidecars"][directory.name]["projectId"] = new_project
        save(self.config, settings)
        self.assertEqual(sc.find_binding(self.paths, self.root).project_id, new_project)
        self._project(new_project, uri="file:///tmp/other", owner=directory.name)
        with self.assertRaises(sc.Problem):
            sc.find_binding(self.paths, self.root)
        await g.configure(self.root, "unbind")
        self.assertEqual(sc.read_json(self.config), before)
        self.assertFalse(directory.exists())
        self.assertTrue((self.paths.config / "projects" / (new_project + ".json")).exists())

    async def test_private_permissions_and_duplicate_projects(self):
        self._project(uid())
        with self.assertRaisesRegex(sc.Problem, "多个普通"):
            await g.configure(self.root, "bind")
        self.assertFalse(self.paths.directory(self.root).exists())
        self.paths.state().chmod(0o755)
        with self.assertRaisesRegex(sc.Problem, "独占"):
            await g.configure(self.root, "bind")
        with self.assertRaises(sc.Problem):
            await g.configure("/", "bind")
        with self.assertRaises(sc.Problem):
            await g.configure(self.root, "anything")

    async def test_sidecar_model_and_no_duplicate_submission(self):
        await g.configure(self.root, "bind")
        req = dict(project_id=self.project, op="dispatch", title="这是测试", prompt="--literal $(echo NEVER)",
                   request_id=uid(), model="pro")
        result = await sc.perform(self.paths, self.root, self.project, req)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["conversation_id"], self.cid)
        record = self.paths.agentapi.with_name("record")
        self.assertEqual(json.loads(record.read_text()), ["new-conversation", "--model=pro", "--title=这是测试",
                                                         "--", req["prompt"]])
        record.unlink()
        with self.assertRaisesRegex(sc.Problem, "未重复发送"):
            await sc.perform(self.paths, self.root, self.project, req)
        self.assertFalse(record.exists())
        with self.assertRaisesRegex(sc.Problem, "跨项目"):
            await sc.perform(self.paths, self.root, uid(), req)
        with self.assertRaisesRegex(sc.Problem, "型号"):
            await sc.perform(self.paths, self.root, self.project, dict(req, model="foo --title=bar"))
        self.assertNotIn(req["prompt"].encode(), (self.paths.state() / "receipts.sqlite3").read_bytes())

    async def test_existing_monitor_does_not_silently_change_models(self):
        await self._server(legacy=True)
        self._row(1)
        result = await g.discover(self.root)
        self.assertTrue(result["available"])
        self.assertEqual(result["sessions"][0]["mode"], "双向")
        self.assertEqual([m["id"] for m in result["models"]], [""])
        with self.assertRaisesRegex(sc.Problem, "默认模型"):
            await self._agent(self.cid, "pro").run("no")
        self.assertFalse(self.sent)
        self.agent.model = ""
        task = asyncio.create_task(self.agent.run("new"))
        await self._event("activity", "收件")
        self.assertNotIn("model", self.sent[0])
        self._steps(user(1, "new"), answer(2, "NEW"))
        self._row(3)
        self.assertEqual(await asyncio.wait_for(task, 2), "NEW")

    async def test_run_and_followup_no_old_answers(self):
        await self._server()
        agent = self._agent(model="flash_lite")
        found = await g.discover(self.root)
        self.assertTrue(found["available"])
        self.assertIn("pro", [x["id"] for x in found["models"]])
        task = asyncio.create_task(agent.run("first"))
        self.assertEqual((await self._event("session"))["id"], self.cid)
        self._row(0)
        await self._event("status")
        self.assertFalse(task.done())
        self._steps(user(0, "first"), answer(1, "FIRST"))
        self._row(2)
        self.assertEqual(await asyncio.wait_for(task, 2), "FIRST")
        task = asyncio.create_task(agent.run("second"))
        await self._event("activity", "实际模型")
        await self._event("activity", "收件")
        self.assertEqual(json.loads(self.paths.agentapi.with_name("record").read_text()),
                         ["send-message", "--as-user", "--model=flash_lite", self.cid, "second"])
        self._steps(answer(2, "STALE"))
        self._row(3, "RUNNING")
        await self._event("status", "执行中")
        self.assertFalse(task.done())
        self._steps(user(3, "second"), answer(4, "SECOND"))
        self._row(5)
        self.assertEqual(await asyncio.wait_for(task, 2), "SECOND")
        self.assertEqual(len(self.sent), 2)
        self.assertEqual(len([e for e in self.items if e["type"] == "session"]), 1)
        self.assertNotIn("STALE", str(self.items))

    async def test_uncertain_delivery_does_not_fall_back(self):
        await self._server(uncertain=True)
        await self._server(legacy=True)
        with self.assertRaisesRegex(sc.Problem, "回执"):
            await self._agent().run("one request only")
        self.assertEqual(len(self.sent), 1)

    async def test_steer_while_running_only_returns_latest_confirmed_reply(self):
        await self._server()
        agent = self._agent()
        self.assertFalse(await agent.steer("before start"))
        running = asyncio.create_task(agent.run("initial"))
        await self._event("session")
        self._steps(user(0, "initial"))
        self._row(1, "RUNNING")
        await self._event("status", "执行中")
        self.assertTrue(await agent.steer("revised"))
        self._steps(answer(1, "OBSOLETE"), user(2, "revised"), answer(3, "LATEST"))
        self._row(4)
        self.assertEqual(await asyncio.wait_for(running, 2), "LATEST")
        self.assertEqual([item["op"] for item in self.sent], ["dispatch", "followup"])
        self.assertFalse(await agent.steer("after finish"))

    async def test_observe_real_vnodes_idle_no_polling_children_and_public_events(self):
        self._row(2)
        self._steps(user(0, "PRIVATE_INPUT"), answer(1, "OLD"))
        agent = self._agent(self.cid)
        calls = []
        old = Snapshot.read

        def count(source):
            calls.append(1)
            return old(source)
        with patch.object(Snapshot, "read", count):
            observer = asyncio.create_task(agent.observe())
            await self._event("status")
            with self.assertRaises(TimeoutError):
                await asyncio.wait_for(self.events.get(), .22)
            self.assertEqual(len(calls), 1)
            child, grandchild = uid(), uid()
            self._row(3, "RUNNING", cid=child, parent=self.cid)
            self._row(2, cid=grandchild, parent=child, uris=[])
            self._row(5, cid=uid(), parent=child, pid=uid(), title="OTHER_PROJECT")
            self.assertEqual((await self._event("child"))["parent"], "")
            self.assertEqual((await self._event("child"))["parent"], child)
            self._steps(user(2, "PRIVATE_INPUT"),
                        dict(step_index=3, type="PLANNER_RESPONSE", tool_calls=[
                            dict(name="write_to_file", args=dict(TargetFile=self.root + "/src/main.py",
                                                                 Content="PRIVATE_TOOL_RESULT")),
                            dict(name="write_to_file", args=dict(TargetFile="/etc/secret.txt"))]))
            self._row(4, "RUNNING")
            self.assertEqual((await self._event("change"))["path"], "src/main.py")
            self._steps(user(2, "PRIVATE_INPUT"), answer(4, "PUBLIC"), replace=True)
            self._row(5)
            self.assertEqual((await self._event("incoming"))["text"], "PUBLIC")
            await agent.close()
            with self.assertRaises(asyncio.CancelledError):
                await observer
        output = json.dumps(self.items)
        for private in ("OLD", "PRIVATE_INPUT", "PRIVATE_TOOL_RESULT", "HIDDEN_THINKING",
                        "OTHER_PROJECT", "secret.txt"):
            self.assertNotIn(private, output)
        self.assertEqual(len([p for p in self.items if p["type"] == "child"]), 2)

    async def test_passive_observer_avoids_active_reply_duplication(self):
        await self._server()
        self._row(0)
        agent = self._agent(self.cid)
        listener = asyncio.create_task(agent.observe())
        await self._event("status")
        task = asyncio.create_task(agent.run("work"))
        await self._event("activity", "收件")
        self._steps(user(0, "work"), answer(1, "TASK"))
        self._row(2)
        self.assertEqual(await asyncio.wait_for(task, 2), "TASK")
        self._steps(user(2, "other"), answer(3, "PASSIVE"))
        self._row(4)
        self.assertEqual((await self._event("incoming"))["text"], "PASSIVE")
        self.assertEqual(len([e for e in self.items if e["type"] == "incoming"]), 1)
        await agent.close()
        with self.assertRaises(asyncio.CancelledError):
            await listener

    async def test_cancel_stops_wait_not_native_job(self):
        await self._server()
        agent = self._agent()
        task = asyncio.create_task(agent.run("cancel"))
        await self._event("session")
        with self.assertRaisesRegex(sc.Problem, "桌面端停止"):
            await agent.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertEqual(len(self.sent), 1)
        self.assertFalse(await agent.steer("test"))

    async def test_same_folder_other_project_is_observe_only(self):
        await self._server()
        self._row(1, pid=uid())
        found = await g.discover(self.root)
        self.assertEqual(found["sessions"][0]["mode"], "仅观察")
        with self.assertRaisesRegex(sc.Problem, "仅支持观察"):
            await self._agent(self.cid).run("unsafe")
        self.assertFalse(self.sent)

    async def test_no_transcript_link_escape(self):
        self._row(1)
        path = transcript(self.paths, self.cid)
        path.parent.mkdir(parents=True)
        path.symlink_to(self.config)
        with self.assertRaisesRegex(sc.Problem, "其他位置"):
            await self._agent(self.cid).observe()

    async def test_native_socket_standalone_server(self):
        await g.configure(self.root, "bind")
        ready = asyncio.Event()
        original = asyncio.start_unix_server

        async def started(*args, **kwargs):
            server = await original(*args, **kwargs)
            ready.set()
            return server

        previous = os.umask(0o077)
        try:
            with patch.object(asyncio, "start_unix_server", started):
                task = asyncio.create_task(sc.serve(self.paths, self.root, self.project))
                try:
                    await asyncio.wait_for(ready.wait(), 2)
                    found = await g.discover(self.root)
                    self.assertTrue(found["available"])
                    binding = sc.find_binding(self.paths, self.root)
                    sent = await g._call(binding, dict(op="dispatch", prompt="ok",
                                                       request_id=uid(), model="flash"))
                    self.assertEqual(sent["conversation_id"], self.cid)
                finally:
                    task.cancel()
                    with suppress(asyncio.CancelledError):
                        await task
        finally:
            os.umask(previous)
        self.assertFalse(self.paths.socket(self.root).exists())

    async def test_same_step_file_requests_are_distinct_and_replay_safe(self):
        calls = [dict(name="view_file", args={"AbsolutePath": self.root + "/" + file})
                 for file in ("a.py", "b.py", ".env", "../outside.md")]
        calls.append(dict(name="write_to_file", args={"TargetFile": self.root + "/c.py",
                                                      "CodeContent": "PRIVATE_BODY"}))
        self._row(2)
        self._steps(user(0, "ASK"), dict(answer(1, ""), tool_calls=calls))
        events = Snapshot(self.paths, self.root, self.cid, {self.project}).read()[2]
        adapter = self._agent(self.cid)
        adapter._progress(events, 0)
        adapter._progress(events, 0)
        files = [e for e in self.items if e["type"] == "file"]
        self.assertEqual([(e["op"], e["path"]) for e in files],
                         [("read", "a.py"), ("read", "b.py"), ("write", "c.py")])
        self.assertEqual(len({e["ref"] for e in files}), len(files))
        self.assertEqual({e["phase"] for e in files}, {"request"})
        self.assertEqual([e["path"] for e in self.items if e["type"] == "change"], ["c.py"])
        for private in ("PRIVATE_BODY", self.root, ".env", "outside.md"):
            self.assertNotIn(private, str(self.items))

    async def test_usage_scopes_and_real_cache_arithmetic(self):
        self._row(4)
        self._steps(user(0, "ASK"),
                    dict(answer(1, "A"), input_tokens=10, output_tokens=4, cache_read_tokens=6,
                         thinking_output_tokens=2),
                    user(2, "NEXT"),
                    dict(answer(3, "B"), chatModel={
                        "usage": {"inputTokens": "34", "cacheReadTokens": 8,
                                  "cacheWriteTokens": 5, "outputTokens": 6},
                        "chatStartMetadata": {"contextWindowMetadata": {"maxContextTokens": 150000}},
                        "quotaInfo": {"remainingFraction": .63, "resetTime": "2030-01-01T00:00:00Z"}}))
        snap = Snapshot(self.paths, self.root, self.cid, {self.project})
        read = lambda: snap.read()[0]["usage"]
        current = read()
        self.assertEqual(current, dict(type="usage", scope="session", model="mock-model",
                                       input=63, cached=14, output=10, total=73,
                                       context=53, window=150000,
                                       limits=[dict(name="mock-model", percent=37, reset=1893456000)]))
        self.assertEqual(read(), current)
        # Streaming revisions, inode rotation and repeated steps cannot inflate totals.
        self._steps(dict(answer(3, "B"), input_tokens=34, cache_read_tokens=1, output_tokens=9))
        self.assertEqual(read()["total"], 64)
        self.assertNotIn("window", read())
        self._steps(user(0, "AFTER"), dict(answer(1, "C"), input_tokens=7, output_tokens=3), replace=True)
        self.assertEqual(read()["total"], 10)
        self.assertNotIn("cached", read())
        self.assertNotIn("limits", read())

    async def test_usage_never_invents_missing_or_partial_counters(self):
        self._row(3)
        path = transcript(self.paths, self.cid)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"x" * (2 * 1024 * 1024 + 256) + b"\n")
        self._steps(dict(answer(2, "old"), input_tokens=400, output_tokens=1))
        snap = Snapshot(self.paths, self.root, self.cid, {self.project})
        value = snap.read()[0]["usage"]
        self.assertNotIn("total", value)
        self.assertEqual(value["context"], 401)
        self.assertNotIn("window", value)
        self._steps(user(3, "new"), dict(answer(4, "answer"), input_tokens=700, output_tokens=8))
        value = snap.read()[0]["usage"]
        self.assertEqual(value["scope"], "turn")
        self.assertEqual(value["total"], 708)
        self._steps(dict(answer(5, "unknown"), input_tokens=None, output_tokens=-1,
                         quotaInfo=dict(remainingFraction=1.1, resetTime=1893456000)))
        value = snap.read()[0]["usage"]
        for key in ("total", "context", "limits", "window", "input", "output"):
            self.assertNotIn(key, value)

    async def test_numeric_window_follows_metadata_events_and_checks_step(self):
        from adapters.gravity_usage import metadata_file
        def varint(n):
            return bytes([n]) if n < 128 else bytes([128 + (n & 127)]) + varint(n >> 7)

        def field(number, item):
            if type(item) is int:
                return varint(number * 8) + varint(item)
            return varint(number * 8 + 2) + varint(len(item)) + item

        def metadata(step):
            # Synthetic CortexStepGeneratorMetadata with a large skipped field.
            return (field(2, varint(step)) + field(1, field(7, b"HIDDEN" * 20000)
                    + field(9, field(10, field(1, 9876) + field(4, 512000)))))

        self._row(2)
        self._steps(user(0, "typed"), dict(answer(1, "answer"), input_tokens=31310,
                                           output_tokens=66, cache_read_tokens=0))
        dbfile = metadata_file(self.paths, self.cid)
        dbfile.parent.mkdir()
        db = sqlite3.connect(dbfile)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=wal")
        db.execute("CREATE TABLE gen_metadata (idx INTEGER PRIMARY KEY, data BLOB)")
        db.execute("INSERT INTO gen_metadata VALUES(0,?)", (metadata(7),))
        db.commit()
        agent = self._agent(self.cid)
        listener = asyncio.create_task(agent.observe())
        original = await self._event("usage")
        self.assertNotIn("window", original)
        self.assertEqual(original["context"], 31376)
        db.execute("INSERT INTO gen_metadata VALUES(1,?)", (metadata(1),))
        db.commit()
        event = await self._event("usage")
        self.assertEqual(event["window"], 512000)
        self.assertEqual(event["context"], 31376)
        self.assertNotIn("HIDDEN", str(self.items))
        await agent.close()
        with self.assertRaises(asyncio.CancelledError):
            await listener

    async def test_immutable_read_of_closed_db_creates_no_wal_or_shm(self):
        self._row(2)
        self.db.close()
        found = await g.discover(self.root)
        self.assertEqual(found["sessions"][0]["id"], self.cid)
        for suffix in ("-wal", "-shm"):
            self.assertFalse(Path(str(self.paths.db) + suffix).exists())

    async def test_missing_wal_and_transcript_created_after_attach(self):
        self._row(0)
        self.db.close()
        agent = self._agent(self.cid)
        listener = asyncio.create_task(agent.observe())
        await self._event("status")
        self.db = sqlite3.connect(self.paths.db)
        self.addCleanup(self.db.close)
        self._steps(user(0, "user"), answer(1, "visible"))
        self._row(2)
        self.assertEqual((await self._event("incoming"))["text"], "visible")
        self.db.close()  # Checkpoint removes WAL. The next process creates a different inode.
        await asyncio.to_thread(lambda: None)
        self.db = sqlite3.connect(self.paths.db)
        self.addCleanup(self.db.close)
        self._row(3, "RUNNING")
        await self._event("status", "执行中")
        self._steps(user(2, "user"), answer(3, "later"))
        self._row(4)
        self.assertEqual((await self._event("incoming"))["text"], "later")
        await agent.close()
        with self.assertRaises(asyncio.CancelledError):
            await listener

    async def test_window_after_public_reply_without_another_turn_or_poll(self):
        from adapters.gravity_usage import metadata_file
        await self._server(legacy=True)
        agent = self._agent()
        task = asyncio.create_task(agent.run("probe"))
        await self._event("session")
        self._steps(user(0, "<USER_REQUEST>\nprobe\n</USER_REQUEST>\n<ADDITIONAL_METADATA>\n"
                             "PRIVATE_INPUT\n</ADDITIONAL_METADATA>"),
                    dict(answer(1, "READY"), input_tokens=10, output_tokens=5))
        self._row(2)
        self.assertEqual(await asyncio.wait_for(task, 2), "READY")
        initial = await self._event("usage")
        self.assertNotIn("window", initial)
        self.assertEqual(initial["context"], 15)
        file = metadata_file(self.paths, self.cid)
        file.parent.mkdir()
        db = sqlite3.connect(file)
        self.addCleanup(db.close)
        db.execute("CREATE TABLE gen_metadata (idx INTEGER PRIMARY KEY, data BLOB)")
        # A packed step id 1 with max_context_tokens=512000 in field 1/9/10/4.
        db.execute("INSERT INTO gen_metadata VALUES(0, ?)",
                   (bytes.fromhex("120101 0a08 4a06 5204 2080a01f"),))
        db.commit()
        latest = await self._event("usage")
        self.assertEqual(latest["window"], 512000)
        self.assertEqual(latest["total"], 15)
        self.assertEqual(len(self.sent), 1)
        self.assertNotIn("PRIVATE_INPUT", str(self.items))

    async def test_closed_client_removes_pending_window_subscription(self):
        await self._server(legacy=True)
        agent = self._agent()
        task = asyncio.create_task(agent.run("probe"))
        await self._event("session")
        self._steps(user(0, "probe"), dict(answer(1, "finish"), input_tokens=10, output_tokens=5))
        self._row(2)
        self.assertEqual(await asyncio.wait_for(task, 2), "finish")
        watcher = agent._late_window
        self.assertIsNotNone(watcher)
        await agent.close()
        self.assertTrue(watcher.done())
