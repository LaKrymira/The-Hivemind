"""Supervisor contact and fixed-pipeline handoffs using only offline fixtures."""
import asyncio
import unittest

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


class TestContactSafety(unittest.IsolatedAsyncioTestCase):
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    turn = fixtures.TestWorkflow.turn
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain
    decide = fixtures.TestWorkflow.decide
    peer = fixtures.TestWorkflow.peer
    occupied = fixtures.TestWorkflow.occupied

    async def asyncSetUp(self):
        await fixtures.TestWorkflow.asyncSetUp(self)
        self.app.preferences["supervisorOnly"] = True

    async def test_held_supervisor_questions_never_fork_or_replace_the_binding(self):
        owner, original = self.occupied()
        for question in ("先问一句", "再问一句"):
            await self.command("send", target=self.king, text=question)
            turn = await self.turn(self.king)
            self.assertTrue(turn.bee["ephemeral"])
            self.assertTrue(turn.bee["noFork"])
            self.assertFalse(turn.bee.get("forkOnConflict"))
            self.assertEqual(turn.bee["session"], "")
            self.assertFalse(turn.bee["write"])
            self.assertIn(question, turn.prompt)
            turn.finish("答复")
            await self.drain()
            self.assertTrue(turn.adapter.closed)
            self.assertFalse(self.app.temporary)
            self.assertNotIn(self.king, self.app.adapters)
            self.assertEqual(owner["session"], original["id"])
            self.assertFalse(owner["attached"])
        self.assertEqual([m["from"] for m in self.app.state["messages"] if m["to"] == "user"],
                         [self.king, self.king])
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())

    async def test_available_supervisor_resumes_without_fork_on_late_conflict(self):
        _, original = self.occupied()
        original.update(status="可接续", queueable=False)
        await self.command("send", target=self.king, text="继续已有对话")
        turn = await self.turn(self.king)
        self.assertEqual(turn.bee["session"], original["id"])
        self.assertFalse(turn.bee.get("ephemeral"))
        self.assertTrue(turn.bee["noFork"])
        self.assertFalse(turn.bee["forkOnConflict"])
        turn.reject("原会话刚被接管")
        await self.drain(error=True)
        self.assertEqual(self.app.member(self.king)["session"], original["id"])
        self.assertEqual(self.app.state["messages"][-1]["delivery"], "异常")
        self.assertTrue(self.turns.empty())

    async def test_explicitly_attached_supervisor_keeps_the_original_queue(self):
        await self.edit(self.king, session="codex-thread")
        self.app.providers["codex"]["sessions"][0].update(status="已打开", queueable=True)
        await self.command("send", target=self.king, text="交给原会话")
        turn = await self.turn(self.king)
        self.assertTrue(turn.bee["attached"])
        self.assertEqual(turn.bee["session"], "codex-thread")
        self.assertFalse(turn.bee.get("ephemeral"))
        self.assertNotIn("forkOnConflict", turn.bee)
        turn.finish("已答复")
        await self.drain()
        self.assertTrue(self.turns.empty())

    async def external_worker(self):
        peer, auth = await self.peer("外部执行者")
        await self.edit(peer, enabled=True)
        for ident in (self.worker, self.review, self.liaison):
            await self.edit(ident, enabled=False)
        return peer, auth

    async def listen(self, peer, auth):
        listener = asyncio.create_task(self.app.relay.handle(dict(auth, op="receive", timeout=3)))
        self.addAsyncCleanup(self.disconnect, listener)
        await asyncio.sleep(0)
        self.assertIn(peer, self.app.relay.receiving)
        return listener

    @staticmethod
    async def disconnect(listener):
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)

    async def test_inactive_peer_stops_fixed_pipeline_before_planning(self):
        peer, _ = await self.external_worker()
        with self.assertRaisesRegex(ValueError, "外部执行者.*原客户端.*取消参与"):
            await self.command("send", target="flow", text="整理材料", flow=self.app.snapshot()["room"])
        self.assertFalse(self.app.pipeline)
        self.assertFalse(self.app.jobs)
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.state["peers"][peer]["queue"])
        self.assertFalse(self.app.relay.pending)
        self.assertTrue(self.turns.empty())

    async def test_peer_disconnect_during_plan_never_records_or_sends_a_handoff(self):
        peer, auth = await self.external_worker()
        listener = await self.listen(peer, auth)
        await self.command("send", target="flow", text="整理材料")
        run = self.app.pipeline
        plan = await self.turn(self.king)
        await self.disconnect(listener)
        plan.finish(f"[[assign:{peer}]] 整理数据")
        await self.drain(error=True)
        self.assertEqual(run["status"], "error")
        self.assertIn("未投递本步", run["summary"])
        self.assertFalse(any(m["to"] == peer for m in self.app.state["messages"]))
        self.assertFalse(any(t["target"] == peer for t in self.app.state["transfers"]))
        self.assertFalse(self.app.state["peers"][peer]["queue"])
        self.assertFalse(self.app.relay.pending)
        self.assertTrue(self.turns.empty())

    async def test_listening_peer_replies_once_through_supervisor(self):
        peer, auth = await self.external_worker()
        listener = await self.listen(peer, auth)
        await self.command("send", target="flow", text="整理材料")
        run = self.app.pipeline
        (await self.turn(self.king)).finish(f"[[assign:{peer}]] 整理数据")
        request, = (await listener)["messages"]
        self.assertIn("整理数据", request["text"])
        await self.app.relay.handle(dict(auth, op="send", to=request["from"],
                                         replyTo=request["id"], text="整理后的表格"))
        wrap = await self.turn(self.king)
        self.assertIn("整理后的表格", wrap.prompt)
        wrap.finish("统一交付")
        await self.drain()
        self.assertEqual(run["status"], "done")
        self.assertEqual([(m["from"], m["text"]) for m in self.app.state["messages"] if m["to"] == "user"],
                         [(self.king, "统一交付")])
        self.assertFalse(self.app.relay.pending)
        self.assertTrue(self.turns.empty())
