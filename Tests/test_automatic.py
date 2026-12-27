"""Exercise automatic dispatch through Studio's public commands, entirely offline."""
import asyncio
import json
import unittest

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


def step(ident, member, *after):
    return dict(id=ident, member=member, task="执行步骤 " + ident, after=list(after))


def proposal(*tasks, answer="", **fields):
    return json.dumps(dict(summary="拆分并核对结果", tasks=tasks, answer=answer, **fields), ensure_ascii=False)


class TestAutomatic(unittest.IsolatedAsyncioTestCase):
    # Share the temporary Store, actual Studio instance and controllable provider
    # turns, without importing or inheriting the other module's test methods.
    asyncSetUp = fixtures.TestWorkflow.asyncSetUp
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    turn = fixtures.TestWorkflow.turn
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain
    occupied = fixtures.TestWorkflow.occupied
    peer = fixtures.TestWorkflow.peer
    decide = fixtures.TestWorkflow.decide

    async def begin(self, *others, leader=None, text="核查入口并汇总", **options):
        lead = leader or self.king
        delegate = dict(leader=lead, members=[lead, *others], **options)
        await self.command("send", target="flow", text=text, delegate=delegate)
        turn = await self.turn(lead)
        run = self.app.pipeline
        self.assertEqual((run["mode"], run["leader"], run["stage"]), ("auto", lead, "plan"))
        self.assertIn(text, turn.prompt)
        return run, turn

    async def state_when(self, predicate):
        async with asyncio.timeout(3):
            while True:
                snap = await self.states.get()
                if predicate(snap):
                    return snap

    def shown(self, ident):
        return next(b for b in self.app.snapshot()["bees"] if b["id"] == ident)

    def ballot(self, turn, run):
        # The plain-text fixture receives the rules and one final JSON data line.
        self.assertFalse(turn.bee["write"])
        self.assertTrue(turn.bee["ephemeral"])
        self.assertFalse(turn.bee["session"])
        self.assertFalse(any(m["to"] == "user" for m in self.app.state["messages"]))
        self.assertEqual(run["approval"]["status"], "reviewing")
        body = json.loads(turn.prompt.splitlines()[-1])
        self.assertTrue(body["revision"])
        self.assertEqual(body["revision"], run["approval"]["revision"])
        return body

    async def test_manual_output_requires_a_selected_worker_before_any_model_call(self):
        for mode, members in (("edit", [self.worker]), ("deliver", [self.review]),
                              ("edit", []), ("review", [self.review]), (None, [])):
            with self.subTest(mode=mode, members=members), self.assertRaises(ValueError):
                await self.begin(*members, intent=mode)
        await self.edit(self.worker, write=True)
        with self.assertRaisesRegex(ValueError, "Worker"):
            await self.begin(self.review, intent="edit")
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.jobs)

    async def test_background_refresh_of_available_provider_does_not_break_dispatch(self):
        # Hold rediscovery across the gap between the plan and the execution.
        # A real remote completion can trigger this while the next step wakes.
        engine = self.engines["codex"]
        original = engine.discover
        started, release = asyncio.Event(), asyncio.Event()

        async def held_discovery(root):
            started.set()
            await release.wait()
            return await original(root)

        engine.discover = held_discovery
        refresh = asyncio.create_task(self.app.discover("codex", automatic=True))
        try:
            await asyncio.wait_for(started.wait(), 2)
            run, plan = await self.begin(self.worker, intent="deliver")
            plan.finish(proposal(step("work", self.worker) | dict(deliverable="完整补丁和检查依据"),
                                 intent="deliver"))
            work = await self.turn(self.worker)
            self.assertFalse(work.bee["write"])
            release.set()
            await asyncio.wait_for(refresh, 2)
            self.assertEqual(self.app.live(self.worker)["status"], "running")
            work.finish("补丁内容和验证结果")
            (await self.turn(self.king)).finish("已交付")
            await self.drain()
            self.assertEqual((run["status"], run["done"]), ("done", 3))
            self.assertTrue(self.turns.empty())
        finally:
            release.set()
            await asyncio.gather(refresh, return_exceptions=True)

    async def test_declared_edit_rejects_advice_only_before_dispatch_without_retry(self):
        await self.edit(self.worker, write=True)
        for raw in (proposal(step("audit", self.review), intent="review"),
                    proposal(step("tell", self.worker), intent="edit"),
                    proposal(answer="建议", intent="answer"), proposal(answer="旧版答复")):
            run, plan = await self.begin(self.worker, self.review, text="修复并验收", intent="edit")
            plan.finish(raw)
            await self.drain(error=True)
            self.assertEqual(run["status"], "error")
            self.assertEqual(run["steps"], [])
            self.assertIn("未派出", run["summary"])
            self.assertEqual(set(run["participants"]), {self.king})
            self.assertTrue(self.turns.empty())
            self.assertFalse(self.app.temporary)

    async def test_worker_lead_cannot_authorize_file_changes_by_request_or_plan(self):
        await self.edit(self.worker, write=True)
        with self.assertRaisesRegex(ValueError, "Supervisor"):
            await self.begin(leader=self.worker, intent="edit", text="修改入口并复查")
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.state["messages"])
        self.assertTrue(self.turns.empty())

        # Automatic intent selection cannot bypass the same final authority.
        run, plan = await self.begin(leader=self.worker, text="检查入口")
        self.assertFalse(plan.bee["write"])
        plan.finish(proposal(step("build", self.worker) | dict(deliverable="修改入口"), intent="edit"))
        await self.drain(error=True)
        self.assertEqual(run["status"], "error")
        self.assertIn("Supervisor", run["summary"])
        self.assertEqual(set(run["participants"]), {self.worker})
        self.assertEqual([m["stage"] for m in self.app.state["messages"]], ["goal"])
        self.assertTrue(self.turns.empty())
        self.assertFalse(list(self.root.iterdir()))
        self.assertTrue(self.app.member(self.worker)["write"])

    async def test_worker_lead_can_deliver_and_recheck_a_text_patch_without_writing(self):
        await self.edit(self.worker, write=True)
        entry = self.root / "entry.py"
        before = b"def main(): pass\n"
        entry.write_bytes(before)
        run, plan = await self.begin(leader=self.worker, intent="deliver", text="给出入口补丁并复查，不改文件")
        self.assertFalse(plan.bee["write"])
        self.assertIn("用户已选择 deliver", plan.prompt)
        owner = self.app.member(self.worker)
        _, rules = self.app._codex_turn(owner, "", False, None, "plan")
        self.assertIn("用户已选择 deliver", rules)
        self.assertIn("禁止修改文件", rules)
        plan.event("session", id="lead-session")
        output = "提供入口 entry.py 的补丁并说明启动路径"
        plan.finish(proposal(step("build", self.worker) | dict(deliverable=output),
                             step("verify", self.worker, "build"), intent="deliver"))
        build = await self.turn(self.worker)
        self.assertFalse(build.bee["write"])
        self.assertIn(output, build.prompt)
        self.assertIn("不能只提建议", build.prompt)
        build.event("file", path="entry.py", op="read", phase="done", ref="read")
        build.finish("entry.py 建议补丁：+main()，尚未写入")
        verify = await self.turn(self.worker)
        self.assertFalse(verify.bee["write"])
        self.assertIn("本轮只读", verify.prompt)
        self.assertIn(output, verify.prompt)
        self.assertIn("+main()，尚未写入", verify.prompt)
        verify.finish("复查通过")
        wrap = await self.turn(self.worker)
        self.assertFalse(wrap.bee["write"])
        self.assertIn("实际执行者", wrap.prompt)
        self.assertIn(output, wrap.prompt)
        self.assertIn("复查通过", wrap.prompt)
        self.assertIn("实际执行者", self.app._codex_turn(owner, "", False, None, "wrap")[1])
        wrap.finish("补丁已复核，尚未写入")
        await self.drain()
        self.assertTrue(owner["write"])
        self.assertEqual(owner["session"], "lead-session")
        self.assertEqual((run["requestedIntent"], run["intent"], run["blocker"]), ("deliver", "deliver", ""))
        self.assertEqual([s["write"] for s in run["steps"]], [False, False])
        self.assertEqual(run["steps"][1]["after"], ["build"])
        self.assertEqual(run["steps"][0]["deliverable"], output)
        self.assertNotIn("approval", run)
        self.assertEqual(list(self.root.iterdir()), [entry])
        self.assertEqual(entry.read_bytes(), before)
        self.assertFalse(any(t.get("approved") for t in self.app.state["transfers"]))
        self.assertTrue(self.turns.empty())

    async def test_supervisor_ratifies_a_read_only_proposal_before_the_host_writes(self):
        await self.edit(self.worker, write=True)
        entry = self.root / "entry.py"
        entry.write_bytes(b"def main(): return 0\n")
        run, plan = await self.begin(self.worker, self.review, intent="edit", text="修改入口并复查")
        self.assertFalse(plan.bee["write"])
        self.assertTrue(plan.bee["ephemeral"])
        self.assertIn("用户已选择 edit", plan.prompt)
        output = "修改入口 entry.py，验证返回值"
        plan.finish(proposal(step("build", self.worker) | dict(deliverable=output),
                             step("verify", self.review, "build"), intent="edit"))
        build = await self.turn(self.worker)
        self.assertFalse(build.bee["write"])
        self.assertTrue(build.bee["ephemeral"])
        self.assertIn(output, build.prompt)
        self.assertIn("只读", build.prompt)
        build.event("file", path="entry.py", op="read", phase="done", ref="baseline")
        change = dict(path="entry.py", before="return 0", after="return 1")
        build.finish(json.dumps(dict(summary="已核对唯一替换位置，未运行", changes=[change])))
        review = await self.turn(self.review)
        material = self.ballot(review, run)
        self.assertEqual(material["evidence"], [dict(author=self.worker, **change)])
        self.assertEqual(material["acceptance"], [output])
        self.assertEqual(entry.read_bytes(), b"def main(): return 0\n")
        vote = dict(revision=material["revision"], decision="approve", reason="已核对入口返回值")
        review.finish(json.dumps(vote))
        final = await self.turn(self.king)
        body = self.ballot(final, run)
        self.assertEqual(body["revision"], material["revision"])
        self.assertEqual(body["evidence"], material["evidence"])
        self.assertEqual(body["receipts"], [dict(reviewer=self.review, reason=vote["reason"])])
        self.assertEqual(entry.read_bytes(), b"def main(): return 0\n")
        self.assertFalse(any(t.get("approved") for t in self.app.state["transfers"]))
        final.finish(json.dumps(vote | dict(reason="终审核实唯一替换", answer="入口返回值已核对")))
        await self.drain()
        self.assertEqual((run["requestedIntent"], run["intent"], run["blocker"]), ("edit", "edit", ""))
        self.assertEqual(run["approval"]["status"], "published")
        self.assertEqual(run["approval"]["checks"], 2)
        self.assertTrue(run["participants"][self.worker]["write"])
        self.assertEqual([s["write"] for s in run["steps"]], [True, False])
        self.assertEqual(run["steps"][0]["deliverable"], output)
        self.assertEqual(run["steps"][1]["after"], ["build"])
        self.assertEqual(entry.read_bytes(), b"def main(): return 1\n")
        self.assertEqual([(t["source"], t["actor"], t["path"]) for t in self.app.state["transfers"]
                          if t.get("approved")], [(self.king, self.worker, "entry.py")])
        self.assertEqual([m["from"] for m in self.app.state["messages"] if m["to"] == "user"], [self.king])
        self.assertTrue(self.app.member(self.worker)["write"])
        self.assertFalse(self.app.temporary)
        self.assertTrue(self.turns.empty())

    async def test_targeted_review_sees_only_its_step_when_one_worker_submits_two_proposals(self):
        await self.edit(self.worker, write=True)
        target = await self.edit(role="review", name="定向验收", provider="cage")
        run, plan = await self.begin(self.worker, self.review, target, intent="edit")
        plan.finish(proposal(step("a", self.worker) | dict(deliverable="甲组文档"),
                             step("b", self.worker, "a") | dict(deliverable="乙组文档"),
                             step("batch", self.review, "a", "b"), step("target", target, "b"),
                             intent="edit"))
        # A path filter is also insufficient when two proposals edit one index.
        first = [dict(path="a.md", before=None, after="FIRST-CANDIDATE"),
                 dict(path="index.md", before=None, after="FIRST-INDEX\nplaceholder")]
        second = [dict(path="b.md", before=None, after="SECOND-CANDIDATE"),
                  dict(path="index.md", before="placeholder", after="SECOND-INDEX")]
        for changes in (first, second):
            worker = await self.turn(self.worker)
            self.assertFalse(worker.bee["write"])
            worker.finish(json.dumps(dict(summary="已核对文档及索引", changes=changes)))

        # Both reviews can start together. The narrow one must not inherit
        # either the author's prior changes or the full reviewer's scope.
        turns = [await self.turn(), await self.turn()]
        reviews = {t.bee["id"]: t for t in turns}
        self.assertEqual(set(reviews), {target, self.review})
        self.assertEqual(next(s["after"] for s in run["steps"] if s["id"] == "target"), ["b"])
        full = self.ballot(reviews[self.review], run)
        self.assertEqual(full["evidence"], [dict(author=self.worker, **change) for change in first + second])
        self.assertCountEqual(full["acceptance"], ["甲组文档", "乙组文档"])
        narrow = reviews[target]
        self.assertFalse(narrow.bee["write"])
        self.assertTrue(narrow.bee["ephemeral"])
        scope = json.loads(narrow.prompt.splitlines()[-1])
        self.assertEqual(scope["evidence"], [dict(author=self.worker, **change) for change in second])
        self.assertEqual(scope["acceptance"], ["乙组文档"])
        for hidden in ("a.md", "FIRST-CANDIDATE", "FIRST-INDEX", "甲组文档"):
            self.assertNotIn(hidden, narrow.prompt)
        for reviewer, body in ((narrow, scope), (reviews[self.review], full)):
            reviewer.finish(json.dumps(dict(revision=body["revision"], decision="approve", reason="已核对所列内容")))

        supervisor = await self.turn(self.king)
        final = self.ballot(supervisor, run)
        self.assertEqual(final["evidence"], full["evidence"])
        self.assertEqual(final["revision"], full["revision"])
        self.assertFalse(list(self.root.iterdir()))
        supervisor.finish(json.dumps(dict(revision=final["revision"], decision="reject",
                                          reason="验收说明仍待补齐", answer="尚未提交")))
        await self.drain(error=True)
        self.assertEqual(run["approval"]["status"], "rejected")
        self.assertFalse(list(self.root.iterdir()))
        self.assertFalse(any(m["to"] == "user" for m in self.app.state["messages"]))
        self.assertTrue(self.turns.empty())

    async def test_read_only_outputs_and_review_do_not_reuse_write_access(self):
        await self.edit(self.worker, write=True)
        for mode in ("deliver", "review"):
            options = dict(intent=mode) if mode == "deliver" else {}
            run, plan = await self.begin(self.worker, text="提供补丁供评估，请勿修改文件", **options)
            task = step("product", self.worker)
            if mode == "deliver":
                task["deliverable"] = "给出补丁及适用依据"
            plan.finish(proposal(task, intent=mode))
            worker = await self.turn(self.worker)
            self.assertFalse(worker.bee["write"])
            self.assertFalse(run["steps"][0]["write"])
            self.assertIn("本轮只读", worker.prompt)
            self.assertTrue(self.app.member(self.worker)["write"])
            worker.finish("只读产物")
            wrap = await self.turn(self.king)
            self.assertIn("只读产物", wrap.prompt)
            wrap.finish("交付")
            await self.drain()
            self.assertEqual(run["intent"], mode)
            self.assertTrue(self.turns.empty())

    async def test_blocked_answer_discloses_missing_input_without_dispatch_or_new_chats(self):
        run, plan = await self.begin(self.worker, intent="deliver")
        plan.finish(proposal(answer="缺少原始表格，未生成报告。", intent="blocked", blocker="缺少表格"))
        await self.drain()
        self.assertEqual((run["intent"], run["blocker"]), ("blocked", "缺少表格"))
        self.assertEqual([m["stage"] for m in self.app.state["messages"]], ["goal", "final"])
        self.assertEqual((run["steps"], run["done"], run["total"]), ([], 1, 1))
        self.assertEqual(set(run["participants"]), {self.king})
        self.assertTrue(self.turns.empty())
        self.app.save()
        self.assertEqual(self.store.load(self.app.root)["runs"][0]["blocker"], "缺少表格")

    async def test_attached_cage_worker_rejects_edits_and_reuses_only_read_only_tools(self):
        await self.edit(self.worker, write=True, provider="cage", session="cage-thread")
        with self.assertRaisesRegex(ValueError, "原会话"):
            await self.begin(self.worker, intent="edit")
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.state["messages"])
        run, plan = await self.begin(self.worker, intent="deliver", text="交付校对后的文字，不写文件")
        plan.finish(proposal(step("draft", self.worker) | dict(deliverable="提供修订文稿并校对"),
                             step("verify", self.worker, "draft"), intent="deliver"))
        draft = await self.turn(self.worker)
        self.assertFalse(draft.bee["write"])
        draft.finish("修订文稿正文")
        verify = await self.turn(self.worker)
        self.assertIs(draft.adapter, verify.adapter)
        for turn in (draft, verify):
            self.assertFalse(turn.bee["write"])
            self.assertTrue(turn.bee["attached"])
            self.assertEqual(turn.bee["session"], "cage-thread")
            self.assertIn("本轮只读", turn.prompt)
        self.assertIn("修订文稿正文", verify.prompt)
        verify.finish("已核对")
        wrap = await self.turn(self.king)
        self.assertFalse(wrap.bee["write"])
        self.assertIn("修订文稿正文", wrap.prompt)
        self.assertIn("已核对", wrap.prompt)
        wrap.finish("交付")
        await self.drain()
        self.assertTrue(self.app.member(self.worker)["write"])
        self.assertEqual(self.app.member(self.worker)["session"], "cage-thread")
        self.assertEqual([s["write"] for s in run["steps"]], [False, False])
        self.assertNotIn("approval", run)
        self.assertFalse(list(self.root.iterdir()))
        self.assertTrue(self.turns.empty())

    async def test_unmanaged_native_child_cannot_expand_a_protected_run(self):
        await self.edit(self.worker, write=True)
        run, plan = await self.begin(self.worker, intent="edit")
        with self.assertRaisesRegex(ValueError, "原生子代理"):
            plan.event("child", id="unapproved", status="running", text="未批准的资料")
        plan.finish(proposal(step("a", self.worker) | dict(deliverable="补丁"), intent="edit"))
        await self.drain(error=True)
        self.assertEqual(run["status"], "error")
        self.assertFalse(self.turns.qsize())
        self.assertFalse(self.app.state["children"])
        self.assertFalse(list(self.root.iterdir()))

    async def test_native_child_progress_is_linked_to_its_observed_turn(self):
        run, plan = await self.begin(self.worker, intent="deliver")
        plan.finish(proposal(step("b", self.worker) | dict(deliverable="只读正文"), intent="deliver"))
        worker = await self.turn(self.worker)
        worker.event("child", id="host-child", status="done", text="蓝色标记")
        self.assertEqual(self.app.state["children"][0]["run"], run["id"])
        self.assertEqual(self.app.state["children"][0]["step"], "b")
        worker.finish("蓝色标记已核对")
        (await self.turn(self.king)).finish("核验通过")
        await self.drain()

    async def test_one_goal_parallel_branches_child_review_and_single_delivery(self):
        child = await self.edit(name="Bee2", role="worker", parent=self.worker, provider="cage")
        roster = [b["id"] for b in self.app.bees]
        run, plan = await self.begin(self.worker, child, self.review)
        self.assertNotIn(self.liaison, plan.prompt)
        self.assertNotIn("Liaison1", plan.prompt)
        plan.finish(proposal(step("merge", self.review, "a", "b"),
                             step("a", self.worker), step("b", child)))
        parallel = [await self.turn(), await self.turn()]
        by_id = {t.bee["id"]: t for t in parallel}
        self.assertEqual(set(by_id), {self.worker, child})
        self.assertEqual(set(self.app.live_tasks), set(by_id))
        a, b = by_id[self.worker], by_id[child]
        for turn in (plan, a, b):
            self.assertFalse(turn.bee["write"])
            self.assertTrue(turn.bee["ephemeral"])
        a.event("file", path="entry.py", op="read", phase="done")
        a.finish("入口 entry.py 可用")
        await self.state_when(lambda s: s["runs"] and s["runs"][0]["done"] == 2)
        self.assertTrue(self.turns.empty())
        b.finish("蓝色标记已核对")
        review = await self.turn(self.review)
        self.assertIn("入口 entry.py 可用", review.prompt)
        self.assertIn("蓝色标记已核对", review.prompt)
        self.assertFalse(review.bee["write"])
        review.finish("独立验证通过")

        # The parent also submitted its own work. It can approve only the
        # child contribution, and the independent review still goes to the lead.
        parent = await self.turn(self.worker)
        packet = self.ballot(parent, run)
        self.assertEqual(run["stage"], "approval")
        self.assertTrue(run["approval"]["textOnly"])
        self.assertEqual(packet["evidence"], {child: ["蓝色标记已核对"]})
        self.assertTrue(self.turns.empty())
        vote = dict(revision=packet["revision"], decision="approve", reason="已核对下级的标记证据")
        parent.finish(json.dumps(vote))
        wrap = await self.turn(self.king)
        body = self.ballot(wrap, run)
        self.assertEqual(body["revision"], packet["revision"])
        self.assertEqual(body["receipts"], [dict(reviewer=self.worker, reason=vote["reason"])])
        self.assertEqual(body["evidence"], {self.worker: ["入口 entry.py 可用"], child: ["蓝色标记已核对"],
                                            self.review: ["独立验证通过"]})
        wrap.finish(json.dumps(vote | dict(reason="入口和标记均有复核证据", answer="已核实入口和标记")))
        await self.drain()
        self.assertEqual((run["status"], run["done"], run["total"]), ("done", 6, 6))
        self.assertEqual((run["approval"]["status"], run["approval"]["checks"]), ("approved", 2))
        self.assertCountEqual([(e["source"], e["target"], e["status"]) for e in run["approval"]["edges"]],
                              [(child, self.worker, "approved"), (self.worker, self.king, "approved"),
                               (self.review, self.king, "approved")])
        self.assertEqual(set(run["participants"]), {self.king, self.worker, child, self.review})
        self.assertEqual(self.app.live(self.liaison)["status"], "idle")
        self.assertEqual([b["id"] for b in self.app.bees], roster)
        self.assertEqual(len(self.app.state["runs"]), 1)
        messages = self.app.state["messages"]
        self.assertEqual([m["stage"] for m in messages], ["goal", "work", "work", "work", "final"])
        self.assertTrue(all(m["run"] == run["id"] for m in messages))
        self.assertTrue(all(m["replyTo"] == messages[0]["id"] for m in messages[1:]))
        self.assertEqual([m["from"] for m in messages if m["to"] == "user"], [self.king])
        self.assertEqual(messages[-1]["text"], "已核实入口和标记")
        self.assertEqual(len([p for p in self.sent if p["type"] == "inbox"]), 1)
        self.assertFalse(self.app.state["children"])
        edges = self.app.state["transfers"]
        self.assertTrue(all(e["run"] == run["id"] for e in edges))
        self.assertTrue(any(e["kind"] == "handoff" and e["target"] == self.review
                            and e["path"] == "entry.py" for e in edges))
        self.assertEqual({e["target"] for e in edges if e["kind"] == "assign"},
                         {self.worker, child, self.review})
        self.app.save()
        self.assertEqual(list(self.store.groups.iterdir()), [self.store.path(self.app.root)])
        self.assertEqual(list(self.root.iterdir()), [])

    async def test_parent_rejection_stops_nested_text_before_supervisor_delivery(self):
        child = await self.edit(role="worker", parent=self.worker, provider="cage")
        run, plan = await self.begin(self.worker, child)
        plan.finish(proposal(step("check", child)))
        (await self.turn(child)).finish("尚无验证证据")
        parent = await self.turn(self.worker)
        packet = self.ballot(parent, run)
        self.assertEqual(packet["evidence"], {child: ["尚无验证证据"]})
        parent.finish(json.dumps(dict(decision="reject", revision=packet["revision"], reason="缺少核验记录")))
        await self.drain(error=True)
        self.assertEqual((run["status"], run["approval"]["status"], run["approval"]["checks"]),
                         ("error", "rejected", 1))
        self.assertIn("缺少核验记录", run["summary"])
        self.assertFalse(any(m["to"] == "user" for m in self.app.state["messages"]))
        self.assertFalse(any(t["kind"] == "deliver" for t in self.app.state["transfers"]))
        self.assertTrue(self.turns.empty())
        self.assertFalse(list(self.root.iterdir()))

    async def test_worker_as_leader_keeps_legacy_steps_read_only_in_the_same_session(self):
        await self.edit(self.worker, write=True)
        await self.command("send", target=self.worker, text="前一轮")
        earlier = await self.turn(self.worker)
        earlier.event("session", id="dedicated")
        earlier.finish("已答复")
        await self.drain()
        run, plan = await self.begin(self.review, leader=self.worker)
        self.assertTrue(earlier.adapter.closed)
        self.assertFalse(plan.bee["write"])
        self.assertIn("本轮只读", plan.prompt)
        self.assertNotIn(self.king, plan.prompt)
        self.assertEqual(run["temporary"], [self.review])
        plan.finish(proposal(step("own", self.worker), step("audit", self.review, "own")))
        own = await self.turn(self.worker)
        self.assertIs(own.adapter, plan.adapter)
        self.assertFalse(own.bee["write"])
        self.assertIn("本轮只读", own.prompt)
        self.assertNotIn("修改任务必需的文件", own.prompt)
        self.assertEqual([s["write"] for s in run["steps"]], [False, False])
        own.finish("本步产物")
        audit = await self.turn(self.review)
        self.assertTrue(audit.bee["ephemeral"])
        self.assertFalse(audit.bee["write"])
        self.assertIn("本步产物", audit.prompt)
        audit.finish("仅复核")
        wrap = await self.turn(self.worker)
        self.assertIs(wrap.adapter, own.adapter)
        self.assertFalse(wrap.bee["write"])
        self.assertIn("本轮只读", wrap.prompt)
        self.assertIn("仅复核", wrap.prompt)
        for turn in (plan, own, wrap):
            self.assertEqual(turn.bee["session"], "dedicated")
            self.assertFalse(turn.bee["forkOnConflict"])
            self.assertTrue(turn.bee["managed"])
            self.assertFalse(turn.bee["write"])
        wrap.finish("已交付")
        await self.drain()
        self.assertEqual(self.app.state["messages"][-1]["from"], self.worker)
        self.assertTrue(self.app.member(self.worker)["write"])
        self.assertNotIn("approval", run)
        self.assertFalse(list(self.root.iterdir()))
        self.assertFalse(any(t["target"] == t["source"] for t in self.app.state["transfers"]))

    async def test_independent_work_assigned_twice_to_one_member_is_serialized(self):
        run, plan = await self.begin(self.worker, temporary=[self.worker])
        plan.finish(proposal(step("one", self.worker), step("two", self.worker)))
        first = await self.turn(self.worker)
        self.assertEqual(run["steps"][1]["after"], ["one"])
        self.assertEqual(run["steps"][1]["status"], "waiting")
        self.assertTrue(first.bee["ephemeral"])
        self.assertFalse(first.bee["write"])
        self.assertEqual(first.bee["session"], "")
        with self.assertRaisesRegex(ValueError, "持久会话"):
            first.event("session", id="unexpected")
        first.event("usage", scope="session", total=6)
        first.event("usage", scope="session", total=14)
        first.finish("第一个结果")
        second = await self.turn(self.worker)
        self.assertTrue(first.adapter.closed)
        self.assertIsNot(second.adapter, first.adapter)
        self.assertIn("第一个结果", second.prompt)
        first.event("usage", total=12345)
        second.event("usage", total=27, context=8, window=100)
        second.finish("第二个结果")
        wrap = await self.turn(self.king)
        self.assertIn("第一个结果", wrap.prompt)
        self.assertIn("第二个结果", wrap.prompt)
        wrap.finish("已汇总")
        await self.drain()
        self.assertFalse(self.app.temporary)
        self.assertTrue(second.adapter.closed)
        self.assertEqual(self.shown(self.worker)["session"], "")
        self.assertEqual(self.shown(self.worker)["usage"]["total"], 41)
        self.assertEqual(self.shown(self.worker)["usage"]["context"], 8)
        self.assertNotIn("shortUsage", self.shown(self.worker))
        self.app.save()
        saved = next(b for b in self.store.load(self.app.root)["bees"] if b["id"] == self.worker)
        self.assertEqual(saved["shortUsage"]["total"], 41)
        self.assertFalse(saved["session"])
        await self.edit(self.worker, session="codex-thread")
        self.assertFalse(self.shown(self.worker).get("usage"))

    async def test_occupied_owner_uses_temporary_turns_and_preserves_attached_reviewer(self):
        await self.edit(self.review, session="cage-thread")
        owner, original = self.occupied()
        run, plan = await self.begin(self.review, temporary=[self.king])
        plan.event("usage", scope="session", total=12)
        plan.finish(proposal(step("check", self.review)))
        check = await self.turn(self.review)
        self.assertTrue(check.bee["attached"])
        self.assertEqual(check.bee["session"], "cage-thread")
        self.assertFalse(check.bee.get("ephemeral"))
        check.finish("原会话复核结果")
        wrap = await self.turn(self.king)
        self.assertTrue(plan.adapter.closed)
        for active in (plan, wrap):
            self.assertTrue(active.bee["ephemeral"])
            self.assertTrue(active.bee["noFork"])
            self.assertEqual(active.bee["session"], "")
        wrap.event("usage", total=14, scope="turn", model="x")
        wrap.finish("交付")
        await self.drain()
        self.assertEqual(run["status"], "done")
        self.assertFalse(owner["attached"])
        self.assertEqual(owner["session"], original["id"])
        self.assertEqual(owner["usage"]["total"], 470)
        self.assertEqual(self.shown(self.king)["usage"]["total"], 496)
        self.app.event(self.king, dict(type="usage", scope="session", total=600))
        self.assertEqual(self.shown(self.king)["usage"]["total"], 626)
        self.assertNotIn(self.king, self.app.adapters)
        self.assertTrue(self.shown(self.king)["codexInUse"])
        self.assertFalse(self.app.temporary)
        await self.command("clear")
        self.assertFalse(self.shown(self.king).get("usage"))
        self.assertFalse(owner.get("shortUsage"))
        self.assertEqual(owner["session"], original["id"])

    async def test_followup_after_reload_uses_previous_goal_result_and_one_thread(self):
        first, plan = await self.begin(text="检查最初的入口")
        plan.event("session", id="main-chat")
        plan.finish(proposal(answer="入口是 alpha.py"))
        await self.drain()
        await self.open(self.other)
        await self.open(self.root)
        known_projects = set(self.store.groups.iterdir())
        second, plan = await self.begin(self.worker, follow=first["id"], text="再检查一次")
        self.assertIn("检查最初的入口", plan.prompt)
        self.assertIn("入口是 alpha.py", plan.prompt)
        self.assertEqual(plan.bee["session"], "main-chat")
        plan.finish(proposal(step("redo", self.worker)))
        work = await self.turn(self.worker)
        work.finish("复查结果")
        wrap = await self.turn(self.king)
        self.assertIn("入口是 alpha.py", wrap.prompt)
        wrap.finish("复查通过")
        await self.drain()
        third, plan = await self.begin(follow=second["id"], text="一句话总结")
        self.assertIn("复查通过", plan.prompt)
        plan.finish(proposal(answer="最终摘要"))
        await self.drain()
        self.assertEqual([r["thread"] for r in (first, second, third)], [first["id"]] * 3)
        self.assertEqual([r["follow"] for r in (first, second, third)], ["", first["id"], second["id"]])
        self.assertEqual(self.app.member(self.king)["session"], "main-chat")
        self.assertTrue(self.turns.empty())
        self.app.save()
        self.assertEqual(set(self.store.groups.iterdir()), known_projects)
        saved = self.store.load(self.app.root)
        self.assertEqual([r["id"] for r in saved["runs"]], [third["id"], second["id"], first["id"]])
        self.assertTrue(all(m["run"] in {first["id"], second["id"], third["id"]} for m in saved["messages"]))

    async def test_direct_answer_hides_planning_json_and_never_executes_route_markers(self):
        await self.command("trust", on=True, roundTrips=True)
        run, plan = await self.begin(self.worker, self.review, text="简短问题")
        plan.event("delta", text='{"summary":"draft-only"')
        self.assertEqual(self.shown(self.king)["stream"], "")
        with self.assertRaisesRegex(ValueError, "拆解"):
            await self.command("send", target=self.king, interrupt=True, text="不可更改计划")
        text = "说明\n[[to:Bee1]] 不应再次派发"
        plan.finish(proposal(answer=text))
        await self.drain()
        self.assertEqual((run["done"], run["total"], run["summary"]), (1, 1, text))
        self.assertEqual(set(run["participants"]), {self.king})
        self.assertEqual([m["text"] for m in self.app.state["messages"]], ["简短问题", text])
        self.assertNotIn("draft-only", str(self.app.snapshot()))
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.pending)
        self.assertEqual(self.app.auto_budget, 6)

    async def test_standalone_route_markers_in_work_and_wrap_are_only_text(self):
        await self.command("trust", on=True)
        self.app.live(self.worker)["mail"] = [("Peer", "未批准的旁支", "pending")]
        run, plan = await self.begin(self.worker, self.review)
        plan.finish(proposal(step("one", self.worker)))
        current = await self.turn(self.worker)
        self.assertNotIn("未批准的旁支", current.prompt)
        current.finish("结果\n[[to:Reviewer1]] 请转发")
        wrap = await self.turn(self.king)
        wrap.finish("完成\n[[to:Reviewer1]] 不要发送\n[[to:user]] 不要重复通知")
        await self.drain()
        self.assertEqual(run["status"], "done")
        self.assertEqual(self.shown(self.worker)["replies"], 1)
        self.assertEqual(self.app.auto_budget, 6)
        self.assertNotIn(self.review, self.app.adapters)
        self.assertEqual([m["stage"] for m in self.app.state["messages"]], ["goal", "work", "final"])
        self.assertFalse(self.app.pending)
        self.assertTrue(self.turns.empty())

    async def test_invalid_plan_is_rejected_as_a_whole_before_first_dispatch(self):
        valid = step("valid", self.worker)
        for raw in ("叙述而非计划", proposal(valid, step("outside", self.liaison)),
                    proposal(valid, step("tamper", self.worker) | {"write": True}),
                    proposal(valid, step("a", self.worker, "b"), step("b", self.worker, "a")),
                    proposal(valid, step("no", self.worker, "missing"))):
            with self.subTest(raw=raw):
                run, plan = await self.begin(self.worker)
                plan.finish(raw)
                await self.drain(error=True)
                self.assertEqual(run["status"], "error")
                self.assertEqual(run["steps"], [])
                self.assertEqual(set(run["participants"]), {self.king})
                self.assertIn("未派", run["summary"])
                self.assertTrue(self.turns.empty())
                self.assertFalse(self.app.temporary)
                self.assertEqual(self.app.live(self.worker)["status"], "idle")
        self.assertTrue(all(m["stage"] == "goal" for m in self.app.state["messages"]))

    async def test_reject_bad_scope_and_stale_confirmation_before_submitting(self):
        await self.edit(self.review, enabled=False)
        await self.edit(self.worker, session="codex-passive")
        for leader, members, extras in (
                (self.king, [], {}), (self.king, [self.king, self.king], {}),
                (self.king, [self.worker], {}), (self.king, [self.king, self.worker], {}),
                (self.king, [self.king, self.review], {}), (self.king, [self.king, "unknown"], {}),
                (self.liaison, [self.liaison], {}), (self.king, [self.king], {"temporary": [self.king]}),
                (self.king, [self.king], {"follow": "not-a-local-task"})):
            with self.subTest(leader=leader, members=members, extras=extras), self.assertRaises(ValueError):
                await self.command("send", target="flow", text="拒绝",
                                   delegate=dict(leader=leader, members=members, **extras))
        with self.assertRaises(ValueError):
            await self.command("send", target=self.king, text="不能在私聊启动",
                               delegate=dict(leader=self.king, members=[self.king]))
        await self.edit(self.king, provider="gravity")
        with self.assertRaisesRegex(ValueError, "上限"):
            await self.command("send", target="flow", text="长" * 12000,
                               delegate=dict(leader=self.king, members=[self.king]))
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.jobs)
        self.assertTrue(self.turns.empty())

    async def test_partial_failure_keeps_success_and_skips_only_dependents(self):
        run, plan = await self.begin(self.worker, self.review, self.liaison)
        plan.finish(proposal(step("bad", self.worker), step("kept", self.review),
                             step("blocked", self.liaison, "bad", "kept")))
        parallel = [await self.turn(), await self.turn()]
        by_id = {t.bee["id"]: t for t in parallel}
        by_id[self.worker].reject("工作中断")
        by_id[self.review].finish("独立结果保留")
        await self.drain(error=True)
        self.assertEqual(run["status"], "error")
        self.assertIn("工作中断", run["summary"])
        self.assertEqual([s["status"] for s in run["steps"]], ["error", "done", "skipped"])
        self.assertEqual(run["steps"][-1]["start"], 0)
        self.assertIn("独立结果保留", [m["text"] for m in self.app.state["messages"]])
        self.assertFalse(any(m["to"] == "user" for m in self.app.state["messages"]))
        self.assertNotIn(self.liaison, self.app.adapters)
        self.assertTrue(self.turns.empty())

    async def test_pause_holds_work_and_wrap_until_resumed(self):
        run, plan = await self.begin(self.worker)
        await self.command("pause")
        plan.finish(proposal(step("one", self.worker)))
        await self.state_when(lambda s: s["paused"] and s["runs"][0]["done"] == 1)
        self.assertTrue(self.turns.empty())
        self.assertEqual(run["steps"][0]["status"], "waiting")
        await self.command("pause")
        active = await self.turn(self.worker)
        await self.command("pause")
        active.finish("暂停期间完成的步骤")
        await self.state_when(lambda s: s["paused"] and s["runs"][0]["done"] == 2)
        self.assertTrue(self.turns.empty())
        await self.command("pause")
        (await self.turn(self.king)).finish("汇总")
        await self.drain()
        self.assertEqual(run["status"], "done")
        self.assertFalse(self.app.snapshot()["paused"])

    async def test_interrupt_stop_and_crash_recovery_preserve_run_without_retry(self):
        run, plan = await self.begin(self.worker, self.review)
        plan.finish(proposal(step("busy", self.worker), step("waiting", self.review, "busy")))
        active = await self.turn(self.worker)
        active.adapter.steering = True
        await self.command("send", target=self.worker, interrupt=True, text="补充")
        self.assertEqual(active.adapter.steers, ["补充"])
        steering = self.app.state["messages"][-1]
        self.assertEqual((steering["run"], steering["step"]), (run["id"], "busy"))
        await self.command("pause")
        self.app.save()
        recovered = self.store.load(self.app.root)["runs"][0]
        self.assertEqual(recovered["status"], "stopped")
        self.assertTrue(all(s["status"] == "stopped" for s in recovered["steps"]))
        self.assertTrue(recovered["end"])
        await self.command("stop")
        await self.drain(error=True)
        self.assertEqual(run["status"], "stopped")
        self.assertTrue(all(s["status"] == "stopped" for s in run["steps"]))
        self.assertTrue(active.adapter.cancelled)
        self.assertTrue(active.adapter.closed)
        self.assertFalse(self.app.temporary)
        self.assertIsNone(self.app.pipeline)
        self.assertTrue(self.app.gate.is_set())
        self.assertTrue(self.turns.empty())

    async def test_unsupported_steering_never_spawns_private_replacement(self):
        run, plan = await self.begin(self.review)
        plan.finish(proposal(step("one", self.review)))
        work = await self.turn(self.review)
        self.assertTrue(work.bee["ephemeral"])
        with self.assertRaisesRegex(ValueError, "追加"):
            await self.command("send", target=self.review, text="待补充", interrupt=True)
        self.assertEqual(len(self.app.jobs), 1)
        self.assertEqual(self.app.state["messages"][-1]["stage"], "goal")
        work.finish("只执行原步骤")
        (await self.turn(self.king)).finish("已完成")
        await self.drain()
        self.assertEqual(run["status"], "done")
        self.assertTrue(self.turns.empty())
        self.assertNotIn(self.review, self.app.adapters)
        self.assertFalse(self.app.member(self.review)["session"])

    async def test_concurrent_private_chat_is_not_adopted_by_active_goal(self):
        run, plan = await self.begin(self.worker)
        plan.finish(proposal(step("one", self.worker)))
        work = await self.turn(self.worker)
        await self.command("send", target=self.liaison, text="单独的消息")
        (await self.turn(self.liaison)).finish("单独的回复")
        work.finish("分工结果")
        wrap = await self.turn(self.king)
        self.assertNotIn("单独的回复", wrap.prompt)
        wrap.finish("交付")
        await self.drain()
        private = [m for m in self.app.state["messages"] if m["text"].startswith("单独的")]
        self.assertEqual(len(private), 2)
        self.assertTrue(all(not m.get("run") for m in private))
        main = [m for m in self.app.state["messages"] if m.get("run") == run["id"]]
        self.assertEqual([m["stage"] for m in main], ["goal", "work", "final"])

    async def test_direct_side_discussion_retains_its_topic_across_handoffs(self):
        await self.command("trust", on=True)
        await self.command("send", target=self.worker, text="单独核对")
        (await self.turn(self.worker)).finish("需要复核\n[[to:Reviewer1]] 查阅")
        (await self.turn(self.review)).finish("需要确认\n[[to:Liaison1]] 询问")
        (await self.turn(self.liaison)).finish("已确认")
        await self.drain()
        messages = self.app.state["messages"]
        self.assertEqual(len(messages), 6)
        self.assertEqual(messages[1]["replyTo"], messages[0]["id"])
        self.assertTrue(all(m.get("topic") == messages[0]["id"] for m in messages[2:]))
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())

    async def test_disconnected_receiver_during_planning_does_not_wait_forever(self):
        peer, auth = await self.peer("Bee3")
        await self.edit(peer, enabled=True)
        listener = asyncio.create_task(self.app.relay.handle(dict(auth, op="receive", timeout=3)))
        await self.state_when(lambda s: any(b.get("listening") for b in s["bees"]))
        run, plan = await self.begin(peer)
        listener.cancel()
        await asyncio.gather(listener, return_exceptions=True)
        plan.finish(proposal(step("outside", peer)))
        await self.drain(error=True)
        self.assertEqual(run["status"], "error")
        self.assertEqual(run["steps"][0]["start"], 0)
        self.assertFalse(self.app.relay.pending)
        self.assertFalse(self.app.state["peers"][peer]["queue"])

    async def test_paired_member_replies_to_correct_step_in_same_conversation(self):
        peer, auth = await self.peer("Bee3")
        await self.edit(peer, enabled=True)
        with self.assertRaisesRegex(ValueError, "等待接收"):
            await self.command("send", target="flow", text="先等待",
                               delegate=dict(leader=self.king, members=[self.king, peer]))
        receive = asyncio.create_task(self.app.relay.handle(dict(auth, op="receive", timeout=3)))
        await self.state_when(lambda s: any(b.get("listening") for b in s["bees"]))
        run, plan = await self.begin(peer)
        plan.finish(proposal(step("outside", peer)))
        msg = (await receive)["messages"][0]
        await self.app.relay.handle(dict(auth, op="send", to=msg["from"], replyTo=msg["id"], text="外部结果"))
        wrap = await self.turn(self.king)
        self.assertIn("外部结果", wrap.prompt)
        wrap.finish("统一回复")
        await self.drain()
        messages = self.app.state["messages"]
        self.assertEqual([m["from"] for m in messages], ["user", "flow", peer, self.king])
        self.assertTrue(all(m["run"] == run["id"] for m in messages))
        self.assertEqual([m["step"] for m in messages[1:3]], ["outside", "outside"])
        self.assertEqual(messages[2]["replyTo"], msg["id"])

    async def test_limited_recipient_gets_each_long_dependency_without_overflow(self):
        run, plan = await self.begin(self.worker, self.review, self.liaison)
        plan.finish(proposal(step("a", self.worker), step("b", self.review), step("c", self.liaison, "a", "b")))
        for _ in range(2):
            turn = await self.turn()
            turn.finish(turn.bee["name"] + " 证据 " + "x" * 15000 + "已截去的结尾")
        liaison = await self.turn(self.liaison)
        self.assertLessEqual(len(liaison.prompt), 12000)
        self.assertNotIn(self.liaison, run["temporary"])
        self.assertFalse(liaison.bee.get("ephemeral"))
        liaison.event("session", id="gravity-project-conversation")
        liaison.event("usage", scope="session", total=130, context=102, window=500)
        for label in ("Reviewer1 证据", "Bee1 证据"):
            self.assertIn(label, liaison.prompt)
        self.assertNotIn("已截去的结尾", liaison.prompt)
        liaison.finish("汇总草稿")
        final = await self.turn(self.king)
        self.assertIn("汇总草稿", final.prompt)
        final.finish("交付")
        await self.drain()
        self.assertEqual(run["status"], "done")
        self.assertEqual(self.shown(self.liaison)["session"], "gravity-project-conversation")
        self.assertEqual(self.shown(self.liaison)["usage"]["total"], 130)
        next_run, plan = await self.begin(self.liaison, follow=run["id"])
        plan.finish(proposal(step("next", self.liaison)))
        follow = await self.turn(self.liaison)
        self.assertIs(follow.adapter, liaison.adapter)
        follow.event("usage", scope="session", total=170)
        follow.finish("补充交付草稿")
        (await self.turn(self.king)).finish("补充交付")
        await self.drain()
        self.assertEqual(self.shown(self.liaison)["usage"]["total"], 170)
        self.assertEqual(next_run["thread"], run["thread"])
