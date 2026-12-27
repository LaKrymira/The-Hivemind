"""Delegated calls must not create more durable chats or adopt an existing one."""
import asyncio
from contextlib import closing
import json
from pathlib import Path
import select
import sqlite3
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from adapters import cage, codex
if __package__:
    from .test_cage import LocalCageFixture, SESSION
    from .test_codex_recovery import LocalCodexFixture
else:
    from test_cage import LocalCageFixture, SESSION
    from test_codex_recovery import LocalCodexFixture


class TemporaryClaude(LocalCageFixture, unittest.IsolatedAsyncioTestCase):
    async def test_transient_result_never_binds_or_resumes(self):
        worker = self.adapter(ephemeral=True, attached=False, session="")
        self.addAsyncCleanup(worker.close)
        with patch.object(cage, "_remember") as remember:
            for _ in range(2):
                self.assertEqual(await worker.run("temporary"), "success temporary")
                self.assertFalse(worker.session)
            remember.assert_not_called()
        self.assertFalse(cage._session_file(self.work).exists())
        self.assertFalse(any(e["type"] == "session" for e in self.events))
        self.assertEqual([(e.get("scope"), e.get("total")) for e in self.events
                          if e["type"] == "usage"], [("session", 50), ("session", 50)])
        self.assertEqual([e["text"] for e in self.events if e["type"] == "delta"], ["ok", "ok"])

    async def test_existing_session_is_never_accepted(self):
        for invalid in ({"session": SESSION}, {"attached": True}, {"session": None}):
            with self.subTest(**invalid), self.assertRaises(cage.CageError):
                self.adapter(ephemeral=True, **invalid)
        with self.assertRaises(cage.CageError):
            cage._command({"ephemeral": True}, SESSION)

    async def test_task_keeps_model_and_worker_only_write_scope(self):
        for role, write in (("worker", True), ("worker", False), ("review", True)):
            spec = dict(ephemeral=True, model="claude-opus-5-6", role=role, write=write)
            args = cage._command(spec, "")
            self.assertIn("--no-session-persistence", args)
            self.assertNotIn("--resume", args)
            self.assertEqual(args[args.index("--model") + 1], "claude-opus-5-6")
            tools = {"Read", "Glob", "Grep"}
            if role == "worker" and write:
                tools.update(("Write", "Edit", "NotebookEdit"))
            for flag in ("--tools", "--allowedTools"):
                self.assertEqual(set(args[args.index(flag) + 1].split(",")), tools)
        regular = cage._command(self.bee, SESSION)
        self.assertEqual(regular[regular.index("--resume") + 1], SESSION)
        self.assertIn("Agent", regular[regular.index("--tools") + 1])
        self.assertNotIn("--no-session-persistence", regular)

    async def test_managed_claude_keeps_session_and_limits_tools_for_one_call(self):
        spec = self.bee | {"managed": True, "attached": False}
        for selected in ("", SESSION):
            args = cage._command(spec, selected)
            self.assertNotIn("--no-session-persistence", args)
            self.assertNotIn("--forward-subagent-text", args)
            self.assertEqual("--resume" in args, bool(selected))
            for flag in ("--tools", "--allowedTools"):
                self.assertNotIn("Agent", args[args.index(flag) + 1].split(","))
        for unmanaged in (spec | {"managed": False}, spec | {"attached": True}):
            args = cage._command(unmanaged, SESSION)
            self.assertIn("Agent", args[args.index("--tools") + 1].split(","))
        main = self.adapter(managed=True, attached=False)
        self.addAsyncCleanup(main.close)
        self.assertEqual(await main.run("plan"), "success plan")
        self.assertEqual(await main.run("followup"), "success followup")
        self.assertEqual(main.session, SESSION)
        self.assertEqual(list(cage._known(self.work)), [SESSION])


@unittest.skipUnless(hasattr(select, "kqueue"), "Mac kqueue required")
class TemporaryCodex(LocalCodexFixture, unittest.IsolatedAsyncioTestCase):
    """Real CLI with isolated HOME, one durable leader and a loopback model."""

    async def test_four_codex_roles_keep_one_answer_thread_after_restart(self):
        from common import Store, preset
        from studio import Studio

        store = Store(self.home.parent / "room")
        last, tid = "", ""
        goals = ["核查入口是否能接收键盘操作", "继续核查入口的空状态"]
        for n, goal in enumerate(goals):
            app = Studio(lambda packet: None, store)
            app.preferences["supervisorOnly"] = False  # legacy one-room behavior
            self.addAsyncCleanup(app.close)
            app.state = store.load(self.root)
            if not n:
                app.state["bees"] = preset(False)
            app.providers["codex"] = dict(available=True, sessions=[])
            king, worker, reviewer, liaison = app.bees
            mode = app.snapshot()["room"]
            self.assertEqual(mode, dict(primary=liaison["id"],
                                        temporary=[king["id"],worker["id"],reviewer["id"]]))
            await app.command("send", dict(root=self.root, target="flow", text=goal, flow=mode | {"follow":last}))
            await asyncio.wait_for(asyncio.gather(*app.jobs), 24)
            run = app.state["runs"][0]
            self.assertEqual((run["done"], run["status"], run["summary"]), (4, "done", f"回执 {5+n*4}"))
            self.assertEqual(run["thread"], last or run["id"])
            last = run["id"]
            self.assertTrue(liaison["session"])
            self.assertNotEqual(liaison["session"], self.tid)
            tid = tid or liaison["session"]
            self.assertEqual([b["session"] for b in app.bees], ["", "", "", tid])
            self.assertEqual([m["stage"] for m in app.state["messages"] if m["run"]==last], ["goal","final"])
            self.assertEqual(run["retiredMessages"], 3)
            self.assertTrue(run["compacted"])
            self.assertEqual(run["participants"][worker["id"]]["work"]["returned"], 1)
            self.assertIn(f"回执 {4+n*4}", self.server.requests[-1].decode())
            self.assertIn("## 本职工作",self.server.requests[-1].decode())
            if n:
                self.assertIn("回执 5",self.server.requests[-4].decode())
            await app.close()
        # The initial fixture thread is unrelated. No worker, reviewer or
        # supervisor placeholder may be present, including in the archive.
        with closing(sqlite3.connect(f"file:{self.home}/state_5.sqlite?mode=ro", uri=True)) as db:
            self.assertEqual(db.execute("SELECT id,title,first_user_message,archived FROM threads WHERE id<>?",
                                        (self.tid,)).fetchall(), [(tid,goals[0],goals[0],0)])
        with closing(sqlite3.connect(f"file:{self.home}/thread_history_1.sqlite?mode=ro",uri=True)) as db:
            items = db.execute("SELECT item_json FROM thread_items WHERE thread_id=? AND item_type='userMessage'",
                               (tid,)).fetchall()
            self.assertEqual(len(items),2)
            messages = [json.loads(row[0])["content"][0]["text"] for row in items]
            self.assertCountEqual(messages,goals)
        self.assertEqual([p.get("ephemeral",False) for m,p in self.calls if m=="thread/start"],
                         [True,True,True,False,True,True,True])
        self.assertEqual([p["threadId"] for m,p in self.calls if m=="thread/resume"],[tid])
        self.assertFalse(any(m in ("thread/queue/add","thread/fork","thread/name/set") for m,_ in self.calls))

    async def test_supervised_pipeline_persists_only_the_actual_goal_and_one_answer_thread(self):
        from common import Store, preset
        from studio import Studio
        app = Studio(lambda packet: None, Store(self.home.parent / "supervised"))
        self.addAsyncCleanup(app.close)
        app.state.update(path=self.root, bees=preset(False))
        app.providers["codex"] = dict(available=True, sessions=[])
        lead,worker,review,_ = app.bees
        self.server.answers = {2: json.dumps(dict(intent="deliver", summary="独立复核", tasks=[
            dict(id="one",member=worker["id"],task="交付正文",deliverable="文稿",after=[]),
            dict(id="two",member=review["id"],task="复核",after=["one"])
        ]),ensure_ascii=False)}
        goal = "给首次使用者写一份上手指南"
        request = dict(leader=lead["id"], members=[lead["id"],worker["id"],review["id"]],
                       teamwork="shared", intent="deliver")
        await app.command("send",dict(root=self.root,target="flow",text=goal,delegate=request))
        await asyncio.wait_for(asyncio.gather(*app.jobs),20)
        self.assertEqual([m["text"] for m in app.state["messages"]],[goal,"回执 5"])
        self.assertEqual([p.get("ephemeral",False) for m,p in self.calls if m=="thread/start"],
                         [True, True, True, False])
        self.assertFalse(any(m in ("thread/queue/add","thread/fork") for m,_ in self.calls))
        self.assertIn("回执 4", self.server.requests[-1].decode())
        await app.close()
        with closing(sqlite3.connect(f"file:{self.home}/state_5.sqlite?mode=ro",uri=True)) as db:
            threads=db.execute("SELECT id,title,first_user_message,archived FROM threads WHERE id<>?",
                              (self.tid,)).fetchall()
            self.assertEqual(threads,[(lead["session"],goal,goal,0)])

    async def test_large_context_keeps_user_text_separate_and_complete(self):
        agent = self.make(ephemeral=True,attached=False,session="")
        notes = "前" * 7400 + "UNTRUSTED_MIDDLE" + "后" * 8000 + "TAIL_INTACT"
        self.assertEqual(await agent.run_hive("检查长资料", "只读核查", notes),"回执 2")
        args = next(p for m,p in self.calls if m=="turn/start")
        self.assertEqual(args["input"][0]["text"],"检查长资料")
        self.assertEqual([e["value"] for e in args["additionalContext"].values()
                          if e["kind"]=="application"],["只读核查"])
        original = json.loads(self.server.requests[-1])
        for part in ("UNTRUSTED_MIDDLE","TAIL_INTACT","检查长资料"):
            self.assertIn(part, str(original))
        self.assertNotIn("UNTRUSTED_MIDDLE", str([i for i in original["input"] if i.get("role")=="developer"]))

    async def check_followup(self, held):
        from common import Store, preset
        from studio import Studio

        if not held:
            await self.owner.close()
        app = Studio(lambda packet: None, Store(self.home.parent / "studio"))
        app.preferences["supervisorOnly"] = False  # legacy one-room behavior
        self.addAsyncCleanup(app.close)
        app.state.update(path=self.root, bees=preset(False))
        leader, worker, reviewer, liaison = app.bees
        leader["session"] = self.tid
        session = await codex.inspect_session(self.root, self.tid)
        app.providers["codex"] = dict(available=True, sessions=[session])
        answer = json.dumps({"summary": "两步交付", "tasks": [
            dict(id="t1", member=worker["id"], task="整理结果", after=[]),
            dict(id="t2", member=reviewer["id"], task="核对结果", after=["t1"])
        ]}, ensure_ascii=False)
        self.server.answers = {2: answer, 6: answer}
        previous = ""
        for n in range(2):
            request = dict(leader=leader["id"], members=[b["id"] for b in app.bees], follow=previous)
            await app.command("send", dict(root=self.root, target="flow", text=f"目标 {n + 1}",
                                           token=str(n), delegate=request))
            await asyncio.wait_for(asyncio.gather(*app.jobs), 12)
            run = app.state["runs"][0]
            self.assertEqual((run["done"], run["total"], run["status"]), (4, 4, "done"))
            self.assertEqual(run["summary"], f"回执 {5 + n * 4}")
            self.assertEqual(run["thread"], previous or run["id"])
            previous = run["id"]
            self.assertNotIn(liaison["id"], run["participants"])
            self.assertFalse(app.temporary)
            counts = [b.get("usage", {}).get("total", 0) for b in app.snapshot()["bees"][1:]]
            self.assertEqual(counts, [497 * (n + 1)] * 2 + [0])
            # The reviewer receives the worker's answer. The leader receives
            # the review even when each ran in its own temporary process.
            self.assertIn(f"回执 {3 + n * 4}", self.server.requests[3 + n * 4].decode())
            self.assertIn(f"回执 {4 + n * 4}", self.server.requests[4 + n * 4].decode())
        self.assertIn("回执 5", self.server.requests[5].decode())
        self.assertFalse(any(m in ("thread/queue/add", "thread/fork") for m, _ in self.calls))
        starts = [p.get("ephemeral") for m, p in self.calls if m == "thread/start"]
        self.assertEqual(starts, [True] * (8 if held else 4))
        app.save()
        self.assertEqual(len(list(app.store.groups.glob("*.json"))), 1)
        restored = app.store.load(self.root)
        self.assertEqual([b["session"] for b in restored["bees"]], [self.tid, "", "", ""])
        self.assertEqual(restored["runs"][0]["thread"], restored["runs"][1]["thread"])
        rpc = self.owner.rpc if held else app.adapters[leader["id"]].rpc
        self.assertEqual([r["id"] for r in await codex._threads(rpc)], [self.tid])

    async def test_auto_followup_reuses_released_main_thread(self):
        await self.check_followup(False)

    async def test_auto_followup_leaves_desktop_main_thread_alone(self):
        await self.check_followup(True)

    async def test_leader_is_only_persistent_thread(self):
        for n, write in enumerate((False, True), start=2):
            node = self.make(ephemeral=True, session="", attached=False, forkOnConflict=True,
                             model=self.model, write=write, role="worker")
            self.assertEqual(await asyncio.wait_for(node.run("仅本次分工"), 6), f"回执 {n}")
            self.assertNotEqual(node.session, self.tid)
            request = json.loads(self.server.requests[-1])
            self.assertNotIn("原始问题", str(request))
            self.assertNotIn("spawn_agent", str(request))
            start = next(p for m, p in self.calls if m == "thread/start")
            turn = next(p for m, p in self.calls if m == "turn/start")
            self.assertIs(start["ephemeral"], True)
            self.assertIs(start["config"]["agents"]["enabled"], False)
            self.assertEqual([m for m, _ in self.calls if m.startswith(("thread/", "turn/"))],
                             ["thread/start", "turn/start"])
            self.assertEqual(turn["model"], self.model)
            self.assertEqual(turn["threadId"], node.session)
            self.assertEqual(turn["approvalPolicy"], "never")
            self.assertEqual(turn["sandboxPolicy"]["type"], "workspaceWrite" if write else "readOnly")
            self.assertIs(turn["sandboxPolicy"]["networkAccess"], False)
            if write:
                self.assertEqual(turn["sandboxPolicy"]["writableRoots"], [self.root])
                self.assertIs(turn["sandboxPolicy"]["excludeTmpdirEnvVar"], True)
                self.assertIs(turn["sandboxPolicy"]["excludeSlashTmp"], True)
            self.assertFalse(any(e["type"] == "session" for e in self.events))
            self.assertEqual([(e.get("scope"), e.get("total")) for e in self.events if e.get("total")],
                             [("session", 497)])
            await node.close()
            self.events.clear()
            self.calls.clear()
        self.assertEqual([r["id"] for r in await codex._threads(self.owner.rpc)], [self.tid])
        for table, query in (("state_5.sqlite", "SELECT id FROM threads"),
                             ("thread_history_1.sqlite", "SELECT DISTINCT thread_id FROM thread_turns")):
            with closing(sqlite3.connect(f"file:{self.home}/{table}?mode=ro", uri=True)) as db:
                self.assertEqual(db.execute(query).fetchall(), [(self.tid,)])
        self.assertEqual(await asyncio.wait_for(self.owner.run("继续主会话"), 6), "回执 4")
        self.assertNotIn("仅本次分工", self.server.requests[-1].decode())

    async def test_no_fork_overrides_old_recovery_and_keeps_explicit_binding(self):
        for old_flag in (True, False):
            protected = self.make(session=self.tid, attached=False, noFork=True,
                                  forkOnConflict=old_flag, managed=True)
            with self.assertRaisesRegex(codex.CodexError, "未创建分支"):
                await protected.run("不能自动分支")
            self.assertEqual(protected.session, self.tid)
            self.assertEqual(len(self.server.requests), 1)
            self.assertTrue(self.owner.owns_session)
            if old_flag:
                await protected.close()
        queue = self.make(session=self.tid, attached=True, noFork=True, forkOnConflict=True)
        await queue._connect()
        self.assertFalse(queue.owns_session)
        self.assertIsNotNone(queue._watch)
        self.assertEqual(queue.session, self.tid)
        self.assertFalse(any(m in ("thread/fork", "thread/start", "turn/start", "thread/queue/add")
                             for m, _ in self.calls))
        await queue.close()
        await self.owner.close()
        self.assertEqual(await asyncio.wait_for(protected.run("主会话已释放"), 6), "回执 2")
        self.assertEqual(protected.session, self.tid)
        self.assertIn("原始问题", self.server.requests[-1].decode())
        self.assertNotIn("不能自动分支", self.server.requests[-1].decode())
        self.assertFalse(any(m in ("thread/fork", "thread/start", "thread/queue/add") for m, _ in self.calls))
        resumed = next(p for m, p in self.calls if m == "thread/resume")
        self.assertNotIn("agents", resumed.get("config", {}))

    async def test_managed_durable_leader_preserves_ordinary_tools(self):
        node = self.make(managed=True, attached=False, noFork=True, forkOnConflict=False)
        self.assertEqual(await asyncio.wait_for(node.run("规划"), 6), "回执 2")
        self.assertEqual(await asyncio.wait_for(node.run("汇总"), 6), "回执 3")
        starts = [params for name, params in self.calls if name == "thread/start"]
        self.assertEqual(len(starts), 1)
        self.assertNotIn("agents", starts[0].get("config", {}))
        self.assertFalse(starts[0].get("ephemeral"))
        self.assertEqual([e["id"] for e in self.events if e["type"] == "session"], [node.session])
        self.assertIn("规划", self.server.requests[-1].decode())


class TemporaryGuards(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.root = str(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve())

    async def test_invalid_binding_stops_before_cli(self):
        for invalid in ({"session": SESSION}, {"attached": True}, {"session": None}):
            with self.subTest(**invalid), self.assertRaises(codex.CodexError):
                codex.Adapter(self.root, dict(ephemeral=True, **invalid), lambda e: None)

    async def test_uncertain_start_never_submits_or_falls_back(self):
        for field, value in (
            ("ephemeral", None), ("ephemeral", False), ("ephemeral", 1), ("path", "/saved"),
            ("forkedFromId", SESSION), ("parentThreadId", SESSION), ("attachedToThreadId", SESSION),
            ("status", {"type": "active"}), ("canAcceptDirectInput", False),
            ("cwd", "/"), ("model", "other"), ("sandbox", {"type": "readOnly", "networkAccess": True}),
            ("runtimeWorkspaceRoots", [self.root, "/"]), ("approvalPolicy", "on-request"), ("error", None)
        ):
            with self.subTest(field=field, value=value):
                events = []
                node = codex.Adapter(self.root, dict(ephemeral=True, model="selected"), events.append)
                self.addAsyncCleanup(node.close)
                node.rpc.start = AsyncMock()
                thread = dict(id=str(uuid.uuid4()), cwd=self.root, model="selected", ephemeral=True,
                              path=None, status={"type": "idle"}, canAcceptDirectInput=True)
                result = dict(thread=thread, cwd=self.root, model="selected", approvalPolicy="never",
                              runtimeWorkspaceRoots=[self.root], sandbox={"type": "readOnly", "networkAccess": False})
                if field == "error":
                    node.rpc.call = AsyncMock(side_effect=codex.CodexError("timeout"))
                else:
                    (result if field in ("approvalPolicy", "runtimeWorkspaceRoots", "sandbox") else thread)[field] = value
                    node.rpc.call = AsyncMock(return_value=result)
                with self.assertRaises(codex.CodexError):
                    await node.run("不可提交")
                self.assertEqual([call.args[0] for call in node.rpc.call.await_args_list], ["thread/start"])
                self.assertEqual(node.session, "")
                self.assertFalse(events)
