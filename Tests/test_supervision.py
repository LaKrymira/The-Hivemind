"""Exercise supervisor-owned public delivery with isolated stores and simulated providers."""
import unittest

if __package__:
    from . import test_workflow as fixtures
    from .test_automatic import proposal, step
else:
    import test_workflow as fixtures
    from test_automatic import proposal, step


class TestSupervision(unittest.IsolatedAsyncioTestCase):
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    turn = fixtures.TestWorkflow.turn
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain
    decide = fixtures.TestWorkflow.decide
    peer = fixtures.TestWorkflow.peer

    async def asyncSetUp(self):
        await fixtures.TestWorkflow.asyncSetUp(self)
        self.app.preferences["supervisorOnly"] = True
        self.app.preferences["trimInternal"] = True

    def extras(self):
        # Install fixture adapters before enabling either provider. No real
        # sessions, credentials, executables or network calls are involved.
        for name in ("local", "dsh"):
            self.app.modules[name] = fixtures.Engine(name, self.turns)
            self.app.preferences[name]["enabled"] = True
        self.app.preferences["local"]["model"] = "offline-model"
        path = str(self.tmp / "fixture" / "bin.js")
        self.app.runtime_info = dict(path=path, version="offline")
        self.app.keys["dsh"] = (path, "fixture-only")
        self.app.sync_extras()

    async def start(self, *members, leader=None, text="检查界面并交付报告", **options):
        owner = leader or self.king
        delegate = dict(leader=owner, members=[owner, *members], **options)
        await self.command("send", target="flow", text=text, delegate=delegate)
        return self.app.pipeline, await self.turn(owner)

    def public(self, run=None):
        return [(m["from"], m["text"]) for m in self.app.state["messages"]
                if m["to"] == "user" and (not run or m.get("run") == run["id"])]

    async def test_each_engine_can_supervise_edit_and_wrap_without_writing(self):
        self.extras()
        await self.edit(self.worker, write=True)
        for name in ("codex", "gravity", "cage", "local", "dsh"):
            with self.subTest(provider=name):
                await self.edit(self.king, provider=name)
                run, plan = await self.start(self.worker, self.review, intent="edit", text="修复界面并检查")
                self.assertTrue(run["supervised"])
                self.assertEqual(plan.bee["provider"], name)
                self.assertFalse(plan.bee["write"])
                self.assertIn("只有 Supervisor 对接用户", plan.prompt)
                self.assertIn("不同组员并行交付", plan.prompt)
                self.assertNotIn('"intent":"answer"', plan.prompt)
                self.assertTrue(plan.bee["ephemeral"])
                if name in ("local", "dsh"):
                    self.assertIn("不能访问文件或调用工具", plan.prompt)
                    self.assertIn(self.king, run["temporary"])
                implementation = step("implement", self.worker) | dict(deliverable="修复界面并给出验证步骤")
                plan.finish("~~~json\n" + proposal(implementation, step("verify", self.review, "implement"),
                                                  intent="edit") + "\n~~~")
                work = await self.turn(self.worker)
                self.assertFalse(work.bee["write"])
                self.assertTrue(work.bee["ephemeral"])
                self.assertIn("修复界面并给出验证步骤", work.prompt)
                path = self.root / (name + ".js")
                work.finish(fixtures.offer(path.name, "const ready = true", summary="作者自报已全部完成"))
                audit = await self.turn(self.review)
                self.assertFalse(audit.bee["write"])
                self.assertIn("const ready = true", audit.prompt)
                self.assertNotIn("作者自报", audit.prompt)
                audit.finish(fixtures.vote(run, reason="复核完成，未发现异常"))
                wrap = await self.turn(self.king)
                self.assertEqual(wrap.bee["provider"], name)
                self.assertFalse(wrap.bee["write"])
                self.assertIn("const ready = true", wrap.prompt)
                self.assertIn("复核完成", wrap.prompt)
                self.assertIn("最后独立终审", wrap.prompt)
                self.assertEqual(self.public(run), [])
                self.assertFalse(path.exists())
                wrap.finish(fixtures.vote(run, answer=name + " 汇总"))
                await self.drain()
                self.assertEqual((run["done"], run["total"], run["status"]), (4, 4, "done"))
                self.assertEqual(path.read_text(), "const ready = true")
                self.assertEqual(self.public(run), [(self.king, name + " 汇总\n\n工作台已核验审批并写入 1 个文件。")])
                self.assertFalse(self.app.temporary)
                self.assertTrue(self.turns.empty())
        self.assertNotIn("fixture-only", str(self.app.snapshot()))

    async def test_promoted_reviewer_replaces_supervisor_without_an_extra_public_contact(self):
        await self.edit(self.review, role="king")
        self.assertEqual(self.app.member(self.king)["role"], "worker")
        for target in (self.king, self.worker, self.liaison):
            with self.assertRaisesRegex(ValueError, "Supervisor"):
                await self.command("send", target=target, text="交办", interrupt=True)
            with self.assertRaisesRegex(ValueError, "Supervisor"):
                self.app.route("user", target, "交办")
            with self.assertRaisesRegex(ValueError, "Supervisor"):
                self.app.route(target, "user", "不应直接发布")
        with self.assertRaisesRegex(ValueError, "Supervisor"):
            await self.start(self.worker)
        self.assertFalse(self.turns.qsize())
        self.assertFalse(self.app.state["messages"])
        run, plan = await self.start(self.worker, leader=self.review)
        self.assertEqual((run["leader"], run["primary"]), (self.review, self.review))
        plan.finish(proposal(step("inspect", self.worker), intent="review"))
        (await self.turn(self.worker)).finish("查验完成")
        (await self.turn(self.review)).finish("新主管汇总")
        await self.drain()
        self.assertEqual(self.public(), [(self.review, "新主管汇总")])

    async def test_fixed_pipeline_finishes_with_a_single_supervisor_reply_and_real_handoffs(self):
        await self.command("trust", on=True, roundTrips=True)
        room = self.app.snapshot()["room"]
        self.assertEqual(room, dict(primary=self.king, temporary=[self.worker, self.review]))
        await self.command("send", target="flow", text="交付补丁和核验报告", flow=room)
        run = self.app.pipeline
        self.assertEqual((run["leader"], run["total"]), (self.king, 5))
        plan = await self.turn(self.king)
        self.assertTrue(plan.bee["ephemeral"])
        self.assertFalse(plan.bee["write"])
        self.assertIn("[[assign:", plan.prompt)
        plan.finish(f"[[assign:{self.worker}]] 制作补丁并给出验证过程\n[[to:user]] 不要发布")
        work = await self.turn(self.worker)
        self.assertIn("本次分工：制作补丁并给出验证过程", work.prompt)
        self.assertTrue(work.bee["ephemeral"])
        work.finish("补丁正文\n[[to:user]] 不要发布\n[[to:Reviewer1]] 不要另外派发")
        audit = await self.turn(self.review)
        self.assertIn("补丁正文", audit.prompt)
        audit.finish("独立复核通过")
        draft = await self.turn(self.liaison)
        self.assertIn("草稿", draft.prompt)
        self.assertIn("独立复核通过", draft.prompt)
        draft.finish("内部交付草稿\n[[to:user]] 不要发布")
        wrap = await self.turn(self.king)
        self.assertEqual(run["stage"], "wrap")
        self.assertFalse(wrap.bee["write"])
        self.assertFalse(wrap.bee.get("ephemeral"))
        self.assertTrue(plan.adapter.closed)
        for excerpt in ("补丁正文", "独立复核通过", "内部交付草稿"):
            self.assertIn(excerpt, wrap.prompt)
        self.assertEqual(self.public(), [])
        wrap.finish("统一报告")
        await self.drain()
        self.assertEqual((run["status"], run["done"]), ("done", 5))
        self.assertEqual(self.public(), [(self.king, "统一报告")])
        self.assertEqual([m["from"] for m in self.app.state["messages"] if m.get("stage") == "final"], [self.king])
        self.assertEqual([t["source"] for t in self.app.state["transfers"] if t["target"] == "user"], [self.king])
        self.assertEqual([t["from"] for t in self.sent if t["type"] == "inbox"], ["Supervisor1"])
        self.assertEqual(self.app.auto_budget, 6)
        self.assertTrue(self.turns.empty())

    async def test_fixed_pipeline_without_assignment_does_not_let_two_workers_rewrite_the_goal(self):
        await self.edit(self.review, enabled=False)
        await self.edit(self.liaison, enabled=False)
        await self.edit(self.worker, write=True)
        other = await self.edit(role="worker", write=True)
        await self.command("send", target="flow", text="修改并覆盖边界条件")
        run = self.app.pipeline
        (await self.turn(self.king)).finish("请给出意见")
        received = [await self.turn(), await self.turn()]
        turns = {t.bee["id"]: t for t in received}
        self.assertIn("主要成果", turns[self.worker].prompt)
        self.assertIn("边界案例", turns[other].prompt)
        self.assertFalse(turns[self.worker].bee["write"])
        self.assertFalse(turns[other].bee["write"])
        self.assertFalse(run["participants"][other]["write"])
        turns[self.worker].finish(fixtures.offer("result.txt", "实际修改"))
        turns[other].finish("独立验证")
        wrap = await self.turn(self.king)
        self.assertFalse((self.root / "result.txt").exists())
        wrap.finish(fixtures.vote(run, answer="验收交付"))
        await self.drain()
        self.assertTrue(self.app.member(other)["write"])
        self.assertEqual((self.root / "result.txt").read_text(), "实际修改")
        self.assertEqual(self.public(), [(self.king, "验收交付\n\n工作台已核验审批并写入 1 个文件。")])

    async def test_empty_plan_redirects_to_confirmed_read_only_member_without_forwarding_owner_answer(self):
        await self.edit(self.worker, write=True)
        for member, model_answer in ((self.worker, proposal(intent="answer", answer="丢弃的主管草稿")),
                                     (self.review, proposal(answer="丢弃的主管草稿"))):
            run, plan = await self.start(member)
            plan.finish(model_answer)
            work = await self.turn(member)
            self.assertFalse(work.bee["write"])
            self.assertIn("完整的只读成果", work.prompt)
            self.assertNotIn("丢弃的主管草稿", work.prompt)
            work.finish("执行者产物")
            wrap = await self.turn(self.king)
            self.assertIn("执行者产物", wrap.prompt)
            self.assertNotIn("丢弃的主管草稿", wrap.prompt)
            wrap.finish("已经交付")
            await self.drain()
            self.assertEqual(self.public(run), [(self.king, "已经交付")])
            self.assertEqual(run["intent"], "review")
        self.assertTrue(self.app.member(self.worker)["write"])
        self.assertNotIn("丢弃的主管草稿", str(self.app.snapshot()))

    async def test_explicit_conditions_and_blockers_never_trigger_fallback(self):
        await self.edit(self.worker, write=True)
        for mode, response in (("edit", proposal(intent="answer", answer="我的建议")),
                               ("deliver", proposal(step("only", self.review), intent="review")),
                               ("", proposal(step("only", self.liaison), intent="review")),
                               ("", proposal(step("only", self.king), intent="review")),
                               ("", "并非 JSON 的直接答复")):
            run, plan = await self.start(self.worker, self.review, self.liaison, intent=mode)
            plan.finish(response)
            await self.drain(error=True)
            self.assertEqual((run["status"], run["steps"]), ("error", []))
            self.assertTrue(self.turns.empty())
        run, plan = await self.start(self.worker, intent="edit")
        plan.finish(proposal(intent="blocked", blocker="缺少目标文件", answer="请指定文件"))
        await self.drain()
        self.assertEqual((run["blocker"], run["steps"]), ("缺少目标文件", []))
        self.assertEqual(self.public(), [(self.king, "请指定文件")])

    async def test_direct_supervisor_questions_allowed_when_team_is_incomplete(self):
        await self.edit(self.worker, enabled=False)
        await self.edit(self.review, enabled=False)
        for team in ([], [self.liaison]):
            with self.assertRaisesRegex(ValueError, "Worker"):
                await self.start(*team)
        with self.assertRaisesRegex(ValueError, "Worker"):
            await self.command("send", target="flow", text="需要执行")
        self.assertFalse(self.app.state["messages"])
        self.assertTrue(self.turns.empty())
        await self.command("send", target=self.king, text="简单问题")
        turn = await self.turn(self.king)
        self.assertFalse(turn.bee["write"])
        self.assertIn("简短问答", turn.prompt)
        turn.finish("简短答复")
        await self.drain()
        self.assertEqual(self.public(), [(self.king, "简短答复")])

    async def test_direct_team_replies_stay_internal_and_return_to_supervisor(self):
        await self.command("trust", on=True)
        self.app.route(self.worker, self.review, "请核对")
        check = await self.turn(self.review)
        self.assertTrue(check.bee["ephemeral"])
        check.finish("核对完毕\n[[to:user]] 不要发布")
        await self.drain()
        self.app.resume_mail(self.worker)
        summary = await self.turn(self.worker)
        self.assertIn("核对完毕", summary.prompt)
        summary.finish("执行者报告")
        await self.drain()
        self.assertEqual(self.public(), [])
        self.assertFalse([t for t in self.app.state["transfers"] if t["target"] == "user"])
        self.assertEqual(self.app.state["messages"][-1]["to"], self.king)
        await self.command("send", target=self.king, text="组员的反馈如何？")
        public = await self.turn(self.king)
        self.assertIn("执行者报告", public.prompt)
        public.finish("已核对")
        await self.drain()
        self.assertEqual(self.public(), [(self.king, "已核对")])

    async def test_private_policy_blocks_incompatible_channels_in_both_directions(self):
        peer, auth = await self.peer("Bee2")
        with self.assertRaisesRegex(ValueError, "Supervisor"):
            await self.app.relay.handle(dict(auth, op="send", to="user", text="不对外发布"))
        await self.edit(self.review, session="cage-thread")
        self.app.preferences["privateMode"] = True
        for source in (self.liaison, self.review, peer):
            with self.assertRaises(ValueError):
                await self.start(source)
            with self.assertRaises(ValueError):
                self.app.route(self.king, source, "私密消息")
            with self.assertRaises(ValueError):
                self.app.route(source, self.king, "外部消息", external=True)
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.pending)
        self.assertTrue(self.turns.empty())

    async def test_private_pipeline_filters_whole_branches_before_planning_and_preserves_roster(self):
        peer, _ = await self.peer("External1")
        await self.edit(peer, enabled=True)
        await self.edit(self.review, session="cage-thread")
        child = await self.edit(role="worker", parent=self.liaison)
        grandchild = await self.edit(role="review", parent=child)
        attached_child = await self.edit(role="worker", parent=self.review)
        peer_child = await self.edit(role="worker", parent=peer)
        excluded = [peer, self.liaison, self.review, child, grandchild, attached_child, peer_child]
        self.app.preferences["privateMode"] = True
        room = self.app.snapshot()["room"]
        self.assertEqual(room, dict(primary="", temporary=[self.king, self.worker]))
        with self.assertRaisesRegex(ValueError, "重新确认"):
            await self.command("send", target="flow", text="名单已变化", flow=dict(primary="", temporary=[self.king]))
        self.assertTrue(self.turns.empty())
        confirmation = dict(room, privateMode=True, supervisorOnly=True, members=[self.king, self.worker])
        await self.command("send", target="flow", text="私密流水线", flow=confirmation)
        run = self.app.pipeline
        self.assertEqual(set(run["participants"]), {self.king, self.worker})
        self.assertEqual(run["total"], 3)
        plan = await self.turn(self.king)
        for ident in excluded:
            self.assertNotIn(ident, plan.prompt)
        plan.finish(f"[[assign:{child}]] 被排除成员\n[[assign:{self.worker}]] 完成已批准的工作")
        work = await self.turn(self.worker)
        work.finish("工作已完成")
        wrap = await self.turn(self.king)
        wrap.finish("验收结果")
        await self.drain()
        self.assertTrue(all(turn.bee["ephemeral"] for turn in (plan, work, wrap)))
        self.assertTrue(all(self.app.member(i)["enabled"] for i in excluded))
        self.assertFalse(self.app.state["peers"][peer]["queue"])
        self.assertFalse(any(t["target"] in excluded for t in self.app.state["transfers"]))
        self.assertEqual(self.public(), [(self.king, "验收结果")])
        self.assertTrue(self.turns.empty())

    async def test_stale_policy_or_roster_cannot_add_unconfirmed_persistent_recipients(self):
        room = self.app.snapshot()["room"]
        # An Antigravity member does not appear among temporary recipients,
        # so a session-only comparison would silently admit this extra member.
        stale = dict(room, members=[self.king, self.worker, self.review])
        with self.assertRaisesRegex(ValueError, "参与成员"):
            await self.command("send", target="flow", text="名单变化", flow=stale)
        for changed in (dict(privateMode=True), dict(supervisorOnly=False), dict(privateMode=0)):
            with self.assertRaisesRegex(ValueError, "协作设置"):
                await self.command("send", target="flow", text="设置变化", flow=room | changed)
            with self.assertRaisesRegex(ValueError, "协作设置"):
                await self.start(self.worker, **changed)
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())
        run, plan = await self.start(self.worker, privateMode=False, supervisorOnly=True)
        plan.finish(proposal(step("audit", self.worker), intent="review"))
        (await self.turn(self.worker)).finish("核对完成")
        (await self.turn(self.king)).finish("已验收")
        await self.drain()
        self.assertEqual(self.public(run), [(self.king, "已验收")])

    async def test_private_pipeline_rejects_incompatible_supervisor_and_empty_filtered_team(self):
        self.app.preferences["privateMode"] = True
        await self.edit(self.king, provider="gravity")
        await self.edit(self.worker, provider="gravity")
        await self.edit(self.review, parent=self.worker)
        with self.assertRaisesRegex(ValueError, "Antigravity"):
            await self.command("send", target="flow", text="不应由组员替代主管")
        await self.edit(self.king, provider="cage")
        with self.assertRaisesRegex(ValueError, "Worker"):
            await self.command("send", target="flow", text="缺少执行者")
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())

    async def test_private_dispatch_never_resumes_or_replaces_a_dedicated_session(self):
        king = self.app.member(self.king)
        king["session"] = "existing"
        self.app.preferences["privateMode"] = True
        await self.edit(self.liaison, enabled=False)
        self.assertEqual(self.app.snapshot()["room"],
                         dict(primary="", temporary=[self.king, self.worker, self.review]))
        run, plan = await self.start(self.review, temporary=[self.king, self.review])
        plan.finish(proposal(step("verify", self.review), intent="review"))
        audit = await self.turn(self.review)
        audit.finish("复核报告")
        wrap = await self.turn(self.king)
        wrap.finish("已汇总")
        await self.drain()
        await self.command("send", target=self.king, text="补充问题")
        direct = await self.turn(self.king)
        direct.finish("补充答复")
        await self.drain()
        self.assertEqual(run["primary"], "")
        for turn in (plan, audit, wrap, direct):
            self.assertTrue(turn.bee["ephemeral"])
            self.assertFalse(turn.bee["session"])
            self.assertTrue(turn.adapter.closed)
        self.assertEqual(self.app.member(self.king)["session"], "existing")
        self.assertFalse(self.app.temporary)

    async def test_unavailable_supervisor_and_worker_errors_never_trigger_substitution(self):
        await self.edit(self.king, provider="gravity")
        self.app.preferences["privateMode"] = True
        with self.assertRaisesRegex(ValueError, "Antigravity"):
            await self.start(self.worker)
        with self.assertRaisesRegex(ValueError, "Antigravity"):
            await self.command("send", target=self.king, text="普通问题")
        self.assertTrue(self.turns.empty())
        self.app.preferences["privateMode"] = False
        await self.command("send", target="flow", text="完整任务")
        run = self.app.pipeline
        (await self.turn(self.king)).finish(f"[[assign:{self.worker}]] 执行并验收")
        (await self.turn(self.worker)).reject("工作中断")
        await self.drain(error=True)
        self.assertEqual(run["status"], "error")
        self.assertIn("工作中断", run["summary"])
        self.assertEqual(self.public(), [])
        self.assertTrue(self.turns.empty())

    async def test_text_member_can_deliver_an_artifact_without_receiving_project_access(self):
        self.extras()
        await self.edit(self.worker, provider="local")
        with self.assertRaisesRegex(ValueError, "Worker"):
            await self.start(self.worker, intent="edit")
        run, plan = await self.start(self.worker, intent="deliver")
        self.assertIn("不能访问项目文件或运行工具", plan.prompt)
        plan.finish(proposal(step("write", self.worker) | dict(deliverable="制作可直接使用的正文"),
                             intent="deliver"))
        author = await self.turn(self.worker)
        self.assertTrue(author.bee["ephemeral"])
        self.assertFalse(author.bee["write"])
        author.finish("交付正文")
        (await self.turn(self.king)).finish("最终正文")
        await self.drain()
        self.assertEqual(self.public(run), [(self.king, "最终正文")])
