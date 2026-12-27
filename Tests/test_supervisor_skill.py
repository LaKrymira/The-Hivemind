"""Offline supervisor runs, from Studio commands to provider turns and saved history."""
import unittest

if __package__:
    from . import test_supervision as supervision, test_workflow as fixtures
    from .test_automatic import proposal, step
else:
    import test_supervision as supervision, test_workflow as fixtures
    from test_automatic import proposal, step


class CodexAdapter(fixtures.Adapter):
    async def run_hive(self, goal, rules, materials):
        # Exercise Codex's three-part interface with the same controllable turns.
        self.hive_input = (goal, rules, materials)
        engine = self.engine
        engine.active += 1
        engine.peak = max(engine.peak, engine.active)
        try:
            return await self.run("\n".join((goal, rules, materials)))
        finally:
            engine.active -= 1


class CodexEngine(fixtures.Engine):
    active = peak = 0

    def Adapter(self, root, bee, emit):
        return CodexAdapter(self, root, bee, emit)


class TestSupervisorSkill(unittest.IsolatedAsyncioTestCase):
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    turn = fixtures.TestWorkflow.turn
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain
    start = supervision.TestSupervision.start
    extras = supervision.TestSupervision.extras
    public = supervision.TestSupervision.public

    async def asyncSetUp(self):
        await supervision.TestSupervision.asyncSetUp(self)
        self.codex = CodexEngine("codex", self.turns)
        self.app.modules["codex"] = self.codex

    async def test_first_plan_and_wrap_get_only_the_current_skill_stage(self):
        self.extras()
        marker = "Skill: hivemind-supervisor"
        planning = "按能独立交付的结果拆解"
        acceptance = "每项区分已分派、已接手、已回复和证据充分"
        for provider in ("codex", "gravity", "cage", "local", "dsh"):
            with self.subTest(provider=provider):
                await self.edit(self.king, provider=provider)
                run, plan = await self.start(self.worker, text="核对清单")
                self.assertEqual(run["skill"], "hivemind-supervisor")
                self.assertEqual(plan.bee["provider"], provider)
                self.assertEqual(plan.prompt.count(marker), 1)
                self.assertIn(planning, plan.prompt)
                self.assertNotIn(acceptance, plan.prompt)
                plan.finish(proposal(step("check", self.worker), intent="review"))
                worker = await self.turn(self.worker)
                self.assertNotIn(marker, worker.prompt)
                worker.finish("清单共四项")
                wrap = await self.turn(self.king)
                self.assertEqual(wrap.bee["provider"], provider)
                self.assertEqual(wrap.prompt.count(marker), 1)
                self.assertIn(acceptance, wrap.prompt)
                self.assertNotIn(planning, wrap.prompt)
                for turn in (plan, wrap):
                    self.assertNotIn("从外部协作时", turn.prompt)
                wrap.finish("清单共有四项")
                await self.drain()
                self.assertEqual(self.public(run), [(self.king, "清单共有四项")])
                self.assertTrue(self.turns.empty())

    async def test_codex_receives_only_static_skill_in_application_rules(self):
        marker="Skill: hivemind-supervisor"
        await self.edit(self.king,duty="DUTY-NOTE")
        _,plan=await self.start(self.worker,text="USER-ONLY")
        goal,rules,notes=plan.adapter.hive_input
        self.assertEqual(goal,"USER-ONLY")
        self.assertIn(marker,rules)
        self.assertNotIn(marker,notes)
        self.assertNotIn("USER-ONLY",rules)
        self.assertNotIn("DUTY-NOTE",rules)
        self.assertIn("DUTY-NOTE",notes)
        self.assertIn("最多 16 步",rules)
        self.assertNotIn("最多 16 步",notes)
        plan.finish(proposal(step("check",self.worker),intent="review"))
        (await self.turn(self.worker)).finish("EXTERNAL-RESULT")
        wrap=await self.turn(self.king)
        goal,rules,notes=wrap.adapter.hive_input
        self.assertEqual(goal,"USER-ONLY")
        self.assertIn(marker,rules)
        self.assertNotIn("EXTERNAL-RESULT",rules)
        self.assertIn("EXTERNAL-RESULT",notes)
        self.assertNotIn(marker,notes)
        wrap.finish("已汇总")
        await self.drain()

    async def test_sixteen_independent_workers_share_three_slots_until_handoff(self):
        members = [self.worker] + [await self.edit(role="worker") for _ in range(15)]
        jobs = {ident: f"第 {i:02d} 章" for i, ident in enumerate(members, 1)}
        run, plan = await self.start(*members, intent="deliver", teamwork="shared", text="汇编十六章")
        self.assertEqual(set(run["eligible"]), set(members))
        self.assertEqual(len(run["eligible"]), 16)
        tasks = []
        for i, (ident, chapter) in enumerate(jobs.items(), 1):
            self.assertIn(ident, plan.prompt)
            tasks.append(step(f"t{i}", ident) | dict(deliverable=chapter + "正文及校对结果"))
        plan.finish(proposal(*tasks, intent="deliver"))

        # Keep the first three busy. Release just one slot at a time and
        # measure peak calls at the provider, including between queue reads.
        active = [await self.turn() for _ in range(3)]
        self.assertEqual(self.codex.active, 3)
        people = run["participants"]
        self.assertNotIn("work", people[self.king])
        self.assertEqual(sum(people[i]["work"]["assigned"] for i in members), 16)
        self.assertEqual(sum(people[i]["work"]["started"] for i in members), 3)
        self.assertEqual(sum(people[i]["work"]["returned"] for i in members), 0)
        seen = set()
        while active:
            worker = active.pop(0)
            ident = worker.bee["id"]
            self.assertIn(ident, jobs)
            self.assertNotIn(ident, seen)
            self.assertIn(jobs[ident] + "正文及校对结果", worker.prompt)
            seen.add(ident)
            worker.finish(jobs[ident] + "已校对")
            if len(seen) + len(active) < 16:
                active.append(await self.turn())
        wrap = await self.turn(self.king)
        self.assertEqual(seen, set(members))
        self.assertEqual(self.codex.peak, 3)
        for ident, chapter in jobs.items():
            self.assertIn(chapter + "已校对", wrap.prompt)
            work = people[ident]["work"]
            self.assertEqual((work["assigned"], work["started"], work["returned"]), (1, 1, 1))
        self.assertFalse(self.public(run))
        wrap.finish("已汇编十六章")
        await self.drain()
        self.assertEqual(self.codex.active, 0)
        self.assertEqual((run["status"], run["done"], run["total"]), ("done", 18, 18))
        self.assertEqual(self.public(run), [(self.king, "已汇编十六章")])
        self.assertTrue(self.turns.empty())

    async def test_shared_edit_adds_an_independent_check_and_tracks_only_successful_receipts(self):
        await self.edit(self.worker, write=True)
        for receipt in (False, True):
            with self.subTest(receipt=receipt):
                run, plan = await self.start(self.worker, self.review, intent="edit", teamwork="shared",
                                             text="修改入口并独立复核")
                # The plan names just one person. A real second turn must
                # receive the product before the supervisor can deliver it.
                product = step("edit", self.worker) | dict(deliverable="修改入口并完成自测")
                plan.finish(proposal(product, intent="edit"))
                writer = await self.turn(self.worker)
                self.assertFalse(writer.bee["write"])
                self.assertTrue(self.turns.empty())
                path = self.root / "entry.py"
                if not receipt:
                    writer.finish("已修改 entry.py，自测通过")
                    await self.drain(error=True)
                    self.assertEqual(run["approval"]["status"], "blocked")
                    self.assertEqual(run["participants"][self.worker]["work"]["edits"], 0)
                    self.assertEqual([s["edits"] for s in run["steps"]], [0, 0])
                    self.assertFalse(path.exists())
                    self.assertFalse(self.public(run))
                    self.assertTrue(self.turns.empty())
                    continue
                writer.finish(fixtures.offer("entry.py", "print(42)"))
                audit = await self.turn(self.review)
                self.assertFalse(audit.bee["write"])
                self.assertIn("print(42)", audit.prompt)
                self.assertEqual(run["steps"][1]["after"], ["edit"])
                audit.finish(fixtures.vote(run, reason="已核对入口逻辑"))
                wrap = await self.turn(self.king)
                self.assertIn("已核对入口逻辑", wrap.prompt)
                self.assertEqual(self.public(run), [])
                self.assertEqual([s["member"] for s in run["steps"]], [self.worker, self.review])
                for ident in (self.worker, self.review):
                    work = run["participants"][ident]["work"]
                    self.assertEqual((work["assigned"], work["returned"], work["edits"]), (1, 1, 0))
                self.assertFalse(path.exists())
                wrap.finish(fixtures.vote(run, answer="入口已审核"))
                await self.drain()
                self.assertEqual(path.read_text(), "print(42)")
                self.assertEqual(self.public(run), [(self.king, run["summary"])])
                self.assertEqual(run["participants"][self.worker]["work"]["edits"], 1)
                self.assertEqual([s["edits"] for s in run["steps"]], [1, 0])
                self.assertEqual(run["verification"], "published")
                changes = [t for t in self.app.snapshot()["transfers"] if t.get("run") == run["id"]
                           and t["kind"] == "write" and t["phase"] == "done"]
                self.assertEqual([(t["source"], t["actor"], t["step"], t["path"]) for t in changes],
                                 [(self.king, self.worker, "edit", "entry.py")])
                self.assertTrue(self.turns.empty())

    async def test_partial_return_survives_reopen_without_credit_for_the_skipped_review(self):
        run, plan = await self.start(self.worker, self.review, intent="deliver", teamwork="shared")
        plan.finish(proposal(step("body", self.worker) | dict(deliverable="正文"),
                             step("notes", self.worker, "body") | dict(deliverable="注释"),
                             intent="deliver"))
        (await self.turn(self.worker)).finish("正文已交付")
        (await self.turn(self.worker)).reject("注释未完成")
        await self.drain(error=True)
        await self.open(self.other)
        await self.open(self.root)
        saved = self.app.snapshot()["runs"][0]
        self.assertEqual((saved["id"], saved["status"]), (run["id"], "error"))
        author = saved["participants"][self.worker]["work"]
        reviewer = saved["participants"][self.review]["work"]
        self.assertEqual((author["assigned"], author["returned"], author["failed"]), (2, 1, 1))
        self.assertEqual((reviewer["assigned"], reviewer["returned"], reviewer["skipped"]), (1, 0, 1))
        self.assertFalse(self.public(saved))
        self.assertTrue(self.turns.empty())

    async def test_followup_excerpts_reach_only_the_leader_until_explicitly_shared(self):
        goal = "查找编号 REF-613 的入口"
        answer = "入口是 alpha_613.py"
        first, plan = await self.start(self.worker, text=goal)
        plan.finish(proposal(step("identify", self.worker), intent="review"))
        (await self.turn(self.worker)).finish("组内核查细节 INT-384")
        (await self.turn(self.king)).finish(answer)
        await self.drain()
        await self.open(self.other)
        await self.open(self.root)

        for options, shared in (({}, False), ({"shareFollow": True}, True), ({"shareFollow": False}, False)):
            with self.subTest(options=options):
                run, plan = await self.start(self.worker, self.review, text="再检查同一个入口",
                                             follow=first["id"], teamwork="shared", **options)
                self.assertIs(run["shareFollow"], shared)
                self.assertEqual(run["thread"], first["id"])
                plan.finish(proposal(step("check", self.worker), step("confirm", self.review, "check"),
                                     intent="review"))
                worker = await self.turn(self.worker)
                worker.finish("入口检查完毕")
                reviewer = await self.turn(self.review)
                reviewer.finish("复核完毕")
                wrap = await self.turn(self.king)
                for turn in (plan, worker, reviewer, wrap):
                    self.assertNotIn("INT-384", turn.prompt)
                    visible = turn in (plan, wrap) or shared
                    for excerpt in (goal, answer):
                        self.assertEqual(excerpt in turn.prompt, visible)
                wrap.finish("检查完成")
                await self.drain()
                self.assertEqual(self.public(run), [(self.king, "检查完成")])
                self.assertTrue(self.turns.empty())

    async def test_sharing_requires_a_previous_run_and_a_boolean_choice(self):
        for value in (True, "false", 1, 0):
            with self.subTest(value=value), self.assertRaises(ValueError):
                await self.start(self.worker, shareFollow=value)
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.state["messages"])
        self.assertTrue(self.turns.empty())
