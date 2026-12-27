"""Offline end-to-end checks of per-run call limits and withdrawal before publication."""
import asyncio
from contextlib import asynccontextmanager
import json
import unittest
from unittest.mock import patch

if __package__:
    from . import test_win_router as router
    from . import test_workflow as fixtures
    from .test_automatic import proposal, step
else:
    import test_win_router as router
    import test_workflow as fixtures
    from test_automatic import proposal, step


MISSING = object()


class Dispatches(asyncio.Queue):
    """Count real entries into the fake adapter, independently of workflow bookkeeping."""

    def __init__(self, app):
        super().__init__()
        self.app = app
        self.calls = []

    def put_nowait(self, turn):
        run = self.app.pipeline
        ident = turn.bee["id"]
        self.calls.append((ident, self.app.live(ident)["phase"], dict(run.get("budget", {}))))
        super().put_nowait(turn)


class TestBudget(unittest.IsolatedAsyncioTestCase):
    open = router.TestRouter.open
    command = router.TestRouter.command
    edit = router.TestRouter.edit
    drain = router.TestRouter.drain
    book_contents = router.TestRouter.book_contents

    async def asyncSetUp(self):
        await router.TestRouter.asyncSetUp(self)
        self.turns = self.engines["codex"].turns = Dispatches(self.app)
        self.notifications = asyncio.Queue()
        self.app.send = self.notifications.put_nowait

    def public(self):
        return [m for m in self.app.state["messages"]
                if m["to"] == "user" and m.get("run") == self.batch["id"]]

    async def turn(self, expected=None):
        turn = await fixtures.TestWorkflow.turn(self, expected)
        self.assertFalse(turn.bee["write"])
        self.assertEqual(self.public(), [])
        self.assertEqual(list(self.root.iterdir()), [])
        return turn

    async def plan(self, calls, tasks, *, members=None, helpers=0, intent="review", answer=None):
        self.turns.calls.clear()
        request = dict(leader=self.king, members=members or self.members,
                       helperLimit=helpers, intent="" if intent == "review" else intent)
        if calls is not MISSING:
            request["callLimit"] = calls
        await self.command("send", target="flow", text="核验入口和异常分支", delegate=request)
        self.batch = self.app.pipeline
        planner = self.router if self.router in request["members"] else self.king
        first = await self.turn(planner)
        first.finish(answer or proposal(*tasks, intent=intent))

    def check_budget(self, limit, required, used):
        self.assertEqual(len(self.turns.calls), used)
        for index, (_, phase, snapshot) in enumerate(self.turns.calls, start=1):
            self.assertEqual((snapshot["limit"], snapshot["used"], snapshot["remaining"]),
                             (limit, index, limit - index))
            if phase != "plan":
                self.assertEqual(snapshot["required"], required)
        self.app.save()
        stored = self.store.load(self.app.root)["runs"][0]
        self.assertEqual(stored["id"], self.batch["id"])
        for run in (self.batch, self.app.snapshot()["runs"][0], stored):
            budget = run["budget"]
            self.assertEqual((budget["limit"], budget["required"], budget["used"], budget["remaining"]),
                             (limit, required, used, limit - used))
        self.assertTrue(self.turns.empty())
        self.assertIsNone(self.app.pipeline)

    async def blocked(self, limit, required, used):
        await self.drain(error=True)
        self.check_budget(limit, required, used)
        self.assertNotEqual(self.batch["status"], "done")
        self.assertFalse(self.public())
        self.assertEqual(list(self.root.iterdir()), [])
        self.assertFalse(any(t.get("approved") for t in self.app.state["transfers"]))
        if required > limit:
            self.assertIn(str(required), self.batch["summary"])
            self.assertIn(str(limit), self.batch["summary"])

    def vote(self, turn, decision="approve"):
        body = json.loads(turn.prompt)
        data = dict(revision=body["revision"], decision=decision, reason="已逐项核验")
        if turn.bee["id"] == self.king:
            data["answer"] = router.FINAL
        turn.finish(json.dumps(data, ensure_ascii=False))

    async def test_invalid_limits_never_reach_the_planner(self):
        for value in (-1, 129, False, True, 6.5, "6", None):
            with self.subTest(value=value), self.assertRaises(ValueError):
                await self.plan(value, [step("work", self.worker)])
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.turns.calls)

    async def test_missing_zero_and_explicit_ceiling_have_the_same_hard_limit(self):
        for value in (MISSING, 0, 128):
            with self.subTest(value=value):
                await self.plan(value, [step("work", self.worker)], members=[self.king, self.worker])
                (await self.turn(self.worker)).finish(router.WORK)
                (await self.turn(self.king)).finish(router.FINAL)
                await self.drain()
                self.check_budget(128, 3, 3)
                self.assertEqual([m["from"] for m in self.public()], [self.king])

    async def test_blocked_router_must_also_reserve_a_supervisor_wrap(self):
        response = proposal(intent="blocked", blocker="缺少入口文件", answer="路由草稿")
        await self.plan(1, [], answer=response)
        await self.blocked(1, 2, 1)
        await self.plan(2, [], answer=response)
        final = await self.turn(self.king)
        self.assertIn("缺少入口文件", final.prompt)
        final.finish("请提供入口文件。")
        await self.drain()
        self.check_budget(2, 2, 2)
        self.assertEqual([m["text"] for m in self.public()], ["请提供入口文件。"])

    async def test_text_tree_counts_each_review_no_extra_wrap_or_file(self):
        await self.edit(self.worker, parent=self.reviewer)
        await self.plan(4, [step("check", self.worker)], members=[self.king, self.worker, self.reviewer])
        (await self.turn(self.worker)).finish(router.WORK)
        for gate in (self.reviewer, self.king):
            self.vote(await self.turn(gate))
        await self.drain()
        self.check_budget(4, 4, 4)
        self.assertTrue(self.batch["approval"]["textOnly"])
        self.assertEqual(self.batch["approval"]["checks"], 2)
        self.assertEqual(list(self.root.iterdir()), [])

    async def ask_plan(self, calls):
        task = step("edit", self.worker) | dict(helpers="ask", deliverable="更新入口")
        await self.plan(calls, [task], helpers=1, intent="edit")

    async def test_five_cannot_skip_the_helper_or_final_review_to_fit(self):
        await self.ask_plan(5)
        await self.blocked(5, 6, 1)
        self.assertEqual(self.batch["assistants"], [])

    async def test_six_pays_for_every_turn_including_both_reviews(self):
        await self.ask_plan(6)
        (await self.turn(self.worker)).finish('{"helpers":["只读核查入口"]}')
        helper = await self.turn()
        self.assertEqual(helper.bee["parent"], self.worker)
        helper.finish("已核对入口")
        self.vote(await self.turn(self.worker))
        (await self.turn(self.worker)).finish(fixtures.offer("entry.txt", "核验完成"))
        self.vote(await self.turn(self.king))
        await self.drain()
        self.check_budget(6, 6, 6)
        self.assertEqual([phase for _, phase, _ in self.turns.calls],
                         ["plan", "helper_plan", "helper", "helper_check", "proposal", "approval"])
        self.assertEqual(self.batch["approval"]["status"], "published")
        self.assertEqual((self.root / "entry.txt").read_text("utf8"), "核验完成")

    async def test_declined_helper_returns_two_unused_slots_without_changing_forecast(self):
        await self.ask_plan(6)
        (await self.turn(self.worker)).finish('{"helpers":[]}')
        (await self.turn(self.worker)).finish(fixtures.offer("entry.txt", "核验完成"))
        self.vote(await self.turn(self.king))
        await self.drain()
        self.check_budget(6, 6, 4)
        self.assertEqual(self.batch["assistants"], [])

    async def full_plan(self, limit):
        owners = [self.worker] + [await self.edit(model="x") for _ in range(7)]
        tasks = [step(f"w{i}", owner) | dict(helpers=[f"核实入口{i}", f"核对边界{i}"])
                 for i, owner in enumerate(owners)]
        await self.plan(limit, tasks, members=[self.king, self.router, *owners], helpers=16)
        return owners

    async def test_thirty_three_blocks_a_full_batch_before_any_child_runs(self):
        await self.full_plan(33)
        await self.blocked(33, 34, 1)
        self.assertFalse(self.batch["assistants"])
        self.assertFalse(self.app.snapshot()["children"])

    async def test_thirty_four_exactly_covers_sixteen_helpers_eight_parents_and_wrap(self):
        owners = await self.full_plan(34)
        approved, completed = set(), set()
        async with asyncio.timeout(10):
            for _ in range(32):
                turn = await self.turn()
                ident = turn.bee["id"]
                if ident not in owners:
                    self.assertIn(turn.bee["parent"], owners)
                    turn.finish("独立核验完成")
                elif ident not in approved:
                    self.vote(turn)
                    approved.add(ident)
                else:
                    self.assertNotIn(ident, completed)
                    completed.add(ident)
                    turn.finish(router.WORK)
            self.assertEqual(completed, set(owners))
            (await self.turn(self.king)).finish(router.FINAL)
            await self.drain()
        self.check_budget(34, 34, 34)
        self.assertEqual(len(self.batch["assistants"]), 16)
        self.assertTrue(all(h["review"] == "approved" for h in self.batch["assistants"]))

    async def approval_chain(self, calls):
        # A scheduled Reviewer is also the author's grandparent. The intervening
        # Worker must review first, but the grandparent must not be billed twice.
        parent = await self.edit(parent=self.reviewer)
        await self.edit(self.worker, parent=parent)
        tasks = [step("edit", self.worker) | dict(deliverable="校订入口"),
                 step("review", self.reviewer, "edit")]
        await self.plan(calls, tasks, members=[self.king, self.worker, self.reviewer, parent], intent="edit")
        return parent

    async def test_hidden_parent_review_is_reserved_before_dispatch(self):
        await self.approval_chain(4)
        await self.blocked(4, 5, 1)

    async def test_scheduled_ancestor_vote_is_counted_once(self):
        parent = await self.approval_chain(5)
        (await self.turn(self.worker)).finish(fixtures.offer("entry.txt", "核验完成"))
        for gate in (parent, self.reviewer, self.king):
            self.vote(await self.turn(gate))
        await self.drain()
        self.check_budget(5, 5, 5)
        self.assertEqual(self.batch["approval"]["checks"], 3)

    async def test_parent_rejection_stops_remaining_votes_and_preserves_unused_budget(self):
        parent = await self.approval_chain(5)
        (await self.turn(self.worker)).finish(fixtures.offer("entry.txt", "不能发布"))
        self.vote(await self.turn(parent), "reject")
        await self.blocked(5, 5, 3)
        self.assertEqual(self.batch["approval"]["status"], "rejected")

    async def test_second_check_sees_role_change_during_adapter_setup(self):
        original = self.app.turn_adapter

        @asynccontextmanager
        async def revoke(bee, mode):
            async with original(bee, mode) as adapter:
                if bee["id"] == self.worker:
                    await asyncio.sleep(0)
                    self.app.member(self.worker)["role"] = "review"
                yield adapter

        with patch.object(self.app, "turn_adapter", revoke):
            await self.plan(3, [step("work", self.worker)])
            await self.blocked(3, 3, 1)
        self.assertIn("角色", self.batch["summary"])

    def test_single_pass_roster_detects_duplicates_and_missing_members_without_fallback(self):
        from governance import _identity, same_roster
        from types import SimpleNamespace

        class Roster(list):
            traversals = 0
            def __iter__(self):
                self.traversals += 1
                return super().__iter__()

        rows = Roster(dict(id=str(i), enabled=True, role="worker") for i in range(32))
        frozen = {row["id"]: _identity(row) for row in rows}
        app = SimpleNamespace(bees=rows, policy_issue=lambda row: "")
        rows.traversals = 0
        self.assertTrue(same_roster(app, frozen, policies=True))
        self.assertEqual(rows.traversals, 1)
        rows.append(rows[0].copy())
        self.assertFalse(same_roster(app, frozen))
        rows.pop()
        removed = rows.pop()
        app.helpers = {removed["id"]: removed}
        self.assertFalse(same_roster(app, frozen))
        rows.append(removed)
        app.policy_issue = lambda row: "disabled" if row["id"] == removed["id"] else ""
        self.assertFalse(same_roster(app, frozen, policies=True))

    async def test_adapter_setup_failure_before_dispatch_does_not_consume_a_call(self):
        engine = self.engines["codex"]
        original = engine.Adapter

        def open_adapter(root, bee, emit):
            if bee["id"] == self.worker:
                raise RuntimeError("执行端初始化失败，未发送")
            return original(root, bee, emit)

        with patch.object(engine, "Adapter", side_effect=open_adapter) as opened:
            await self.plan(3, [step("work", self.worker)])
            await self.blocked(3, 3, 1)
        self.assertEqual([args[1]["id"] for args, _ in opened.call_args_list], [self.router, self.worker])

    async def test_dispatched_failure_counts_but_queued_siblings_never_start(self):
        readers = [await self.edit() for _ in range(4)]
        tasks = [step("edit", self.worker) | dict(deliverable="校订入口"),
                 *(step(f"check{n}", who) for n, who in enumerate(readers))]
        await self.plan(7, tasks, members=[self.king, self.worker, *readers], intent="edit")
        active = {t.bee["id"]: t for t in [await self.turn() for _ in range(3)]}
        author = active.pop(self.worker)
        failed_id, failed = active.popitem()
        job = self.app.live_tasks[failed_id]
        failed.reject(RuntimeError("已派出的核验请求失败"))
        async with asyncio.timeout(3):
            await asyncio.gather(job, return_exceptions=True)
        # If a transport still returns after the failure, it cannot publish.
        if not author.completion.done():
            author.finish(fixtures.offer("entry.txt", "迟到的提案"))
        for reader in active.values():
            if not reader.completion.done():
                reader.finish(router.WORK)
        await self.blocked(7, 7, 4)

    async def pending_final(self):
        task = step("edit", self.worker) | dict(deliverable="校订入口")
        await self.plan(3, [task], members=[self.king, self.worker], intent="edit")
        author = await self.turn(self.worker)
        with self.assertRaises(ValueError):
            await self.command("returnBatch", run=self.batch["id"], revision="")
        author.finish(fixtures.offer("entry.txt", "校订完成"))
        final = await self.turn(self.king)
        self.assertEqual(self.batch["approval"]["status"], "reviewing")
        return final, dict(run=self.batch["id"], revision=self.batch["approval"]["revision"])

    async def notice(self, condition):
        async with asyncio.timeout(3):
            while True:
                event = await self.notifications.get()
                if condition(event):
                    return event

    async def test_permitted_return_requires_an_actual_approval_batch(self):
        await self.plan(3, [step("check", self.worker)])
        worker = await self.turn(self.worker)
        self.assertNotIn("approval", self.batch)
        with self.assertRaises(ValueError):
            await self.command("returnBatch", run=self.batch["id"], revision="absent")
        worker.finish(router.WORK)
        (await self.turn(self.king)).finish(router.FINAL)
        await self.drain()
        self.check_budget(3, 3, 3)

    async def test_return_validates_run_revision_and_never_undoes_a_published_file(self):
        final, token = await self.pending_final()
        for invalid in (dict(run="other"), dict(revision="stale"), dict(revision="")):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                await self.command("returnBatch", **(token | invalid))
        self.assertIs(self.app.pipeline, self.batch)
        self.vote(final)
        await self.drain()
        self.check_budget(3, 3, 3)
        with self.assertRaises(ValueError):
            await self.command("returnBatch", **token)
        self.assertEqual((self.root / "entry.txt").read_text("utf8"), "校订完成")
        while not self.notifications.empty():
            self.assertNotEqual(self.notifications.get_nowait()["type"], "batchReturned")

    async def test_return_while_supervisor_is_active_rejects_a_late_approval(self):
        final, token = await self.pending_final()
        await self.command("returnBatch", **token)
        if not final.completion.done():
            self.vote(final)
        receipt = await self.notice(lambda e: e["type"] == "batchReturned")
        self.assertEqual((receipt["root"], receipt["run"]), (self.app.root, token["run"]))
        await self.blocked(3, 3, 3)
        self.assertEqual(self.batch["approval"]["status"], "blocked")
        self.assertEqual(self.batch["status"], "stopped")
        with self.assertRaises(ValueError):
            await self.command("returnBatch", **token)

    async def test_return_after_final_vote_before_commit_keeps_folder_untouched(self):
        final, token = await self.pending_final()
        await self.command("pause")
        self.vote(final)
        await self.notice(lambda e: e["type"] == "state" and e["paused"] and e["runs"]
                          and e["runs"][0]["approval"]["checks"] == 1)
        await self.command("returnBatch", **token)
        await self.notice(lambda e: e["type"] == "batchReturned")
        await self.blocked(3, 3, 3)
