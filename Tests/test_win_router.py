"""Router and bounded, workbench-managed helpers. No model calls or persistent profiles."""
import asyncio
from copy import deepcopy
import json
from pathlib import Path
import tempfile
import unittest

from common import Store
from studio import Studio

if __package__:
    from . import test_workflow as fixtures
    from .test_automatic import proposal, step
    from .test_win_governance import OfflineEngine, encode
else:
    import test_workflow as fixtures
    from test_automatic import proposal, step
    from test_win_governance import OfflineEngine, encode


PRIVATE = "仅助手原文-NEVER-STORE-"
WORK = "执行成员已独立复核入口和异常分支"
FINAL = "主管完成核验并统一交付"


class TestRouter(unittest.IsolatedAsyncioTestCase):
    command = fixtures.TestWorkflow.command
    open = fixtures.TestWorkflow.open
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain

    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "路由工作间"
        self.root.mkdir()
        self.store = Store(base / "profile")
        self.turns = asyncio.Queue()
        self.events = []
        self.engines = {"codex": OfflineEngine("codex", self.turns)}
        # Capture what crossed the UI boundary at the time it was sent. A
        # later in-place cleanup must not conceal an earlier visible draft.
        self.app = Studio(lambda e: self.events.append(encode(e)), self.store, modules=self.engines)
        self.addAsyncCleanup(self.app.close)
        await self.app.command("setSources", {"sources": ["codex"]})
        self.assertEqual(self.app.selected_sources, ("codex",))
        await self.open(self.root)
        self.king, self.worker, self.reviewer, self.liaison = [b["id"] for b in self.app.bees]
        await self.edit(self.worker, model="x", write=True)
        self.router = await self.edit(role="router")
        self.members = [self.king, self.router, self.worker]
        self.roster = deepcopy(self.app.bees)
        self.books = self.book_contents()

    def book_contents(self):
        home = self.app.books.home
        return {p.relative_to(home): p.read_bytes() for p in home.rglob("*") if p.is_file()}

    def snapshot(self):
        self.app.flush()
        self.app.save()
        saved = json.loads(self.store.path(self.app.root).read_text("utf8"))
        self.assertNotIn(PRIVATE, encode(saved))
        self.assertFalse(any(PRIVATE in event for event in self.events))
        self.assertEqual(saved["bees"], self.roster)
        self.assertEqual(self.book_contents(), self.books)
        return saved

    def public(self):
        return [(m["from"], m["text"]) for m in self.app.state["messages"] if m["to"] == "user"]

    async def turn(self, expected):
        turn = await fixtures.TestWorkflow.turn(self, expected)
        self.assertFalse(turn.bee["write"])
        self.assertEqual(self.public(), [])
        self.assertEqual(list(self.root.iterdir()), [])
        return turn

    async def begin(self, *, limit=None, intent="", members=None, **options):
        request = dict(leader=self.king, members=members or self.members, intent=intent)
        request.update(options)
        if limit is not None:
            request["helperLimit"] = limit
        await self.command("send", target="flow", text="核对入口说明和异常处理", delegate=request)
        self.batch = self.app.pipeline
        plan = await self.turn(self.router)
        self.assertEqual(self.batch["leader"], self.king)
        self.assertEqual(self.batch["router"], self.router)
        self.assertEqual(self.batch["helperLimit"], 0 if limit is None else limit)
        self.assertTrue(plan.bee.get("ephemeral"))
        return plan

    async def plan_helpers(self, helpers, *, limit=1, edit=False):
        plan = await self.begin(limit=limit, intent="edit" if edit else "")
        task = step("check", self.worker) | dict(helpers=helpers)
        if edit:
            task["deliverable"] = "更新入口说明并验证"
        plan.finish(proposal(task, intent="edit" if edit else "review"))

    def check_helper(self, turn, owner, source):
        b = turn.bee
        parent = self.app.member(owner)
        self.assertNotIn(b["id"], {m["id"] for m in self.roster})
        self.assertEqual((b["provider"], b["model"]), (parent["provider"], parent["model"]))
        self.assertEqual(b["parent"], owner)
        self.assertTrue(b["ephemeral"])
        self.assertFalse(b["session"])
        self.assertFalse(b["attached"])
        self.assertEqual(self.app.live(b["id"])["phase"], "helper")
        record, = [r for r in self.batch["assistants"] if r["id"] == b["id"]]
        self.assertEqual((record["owner"], record["name"], record["requestedBy"], record["review"]),
                         (owner, b["name"], source, "pending"))
        node, = [c for c in self.app.snapshot()["children"] if c["id"] == b["id"]]
        self.assertTrue(node["managed"])
        self.assertEqual(node["owner"], owner)
        self.assertEqual(node["status"], "running")
        self.assertGreater(node["start"], 0)

    async def helper(self, *, source="router"):
        turn = await self.turn(None)
        self.check_helper(turn, self.worker, source)
        return turn

    def reply(self, helper, suffix="入口"):
        raw = PRIVATE + suffix
        helper.event("delta", text=raw)
        helper.event("activity", text=raw)
        self.snapshot()
        helper.finish(raw)
        return raw

    async def review(self, *results, **choice):
        turn = await self.turn(self.worker)
        self.assertEqual(self.app.live(self.worker)["phase"], "helper_check")
        body = json.loads(turn.prompt)
        self.assertTrue(body["revision"])
        for result in results:
            self.assertIn(result, turn.prompt)
        self.assertTrue(self.turns.empty())
        self.snapshot()
        vote = dict(decision="approve", reason="已逐项独立核对", revision=body["revision"])
        turn.finish(encode(vote | choice))

    async def finish_text(self, *checked):
        work = await self.turn(self.worker)
        for report in checked:
            self.assertIn(report, work.prompt)
        work.finish(WORK)
        final = await self.turn(self.king)
        self.assertIn(WORK, final.prompt)
        self.assertNotIn(PRIVATE, final.prompt)
        final.finish(FINAL)
        await self.drain()
        self.assertEqual(self.public(), [(self.king, FINAL)])
        self.assertEqual(list(self.root.iterdir()), [])
        self.assert_history("done", "approved")

    def assert_history(self, status, review=None):
        self.assertIsNone(self.app.pipeline)
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.temporary)
        self.assertFalse(self.app.helpers)
        self.assertFalse(self.app.snapshot()["children"])
        saved = self.snapshot()
        self.assertFalse(saved["children"])
        run = saved["runs"][0]
        self.assertEqual(run["status"], status)
        self.assertEqual(run["router"], self.router)
        self.assertEqual(run["helperLimit"], self.batch["helperLimit"])
        self.assertEqual(run["assistants"], self.batch["assistants"])
        for helper in run["assistants"]:
            self.assertEqual(helper["review"], review)
            self.assertNotIn(helper["id"], self.app.runtime)
        self.assertEqual(self.app.bees, self.roster)

    async def failed(self, review=None, *, status="error"):
        await self.drain(error=True)
        self.assert_history(status, review)
        self.assertEqual(self.public(), [])
        self.assertEqual(list(self.root.iterdir()), [])

    async def test_router_is_unique_top_level_readonly_and_not_a_contact(self):
        with self.assertRaises(ValueError):
            await self.edit(role="router")
        with self.assertRaises(ValueError):
            await self.edit(self.worker, parent=self.router)
        with self.assertRaises(ValueError):
            await self.edit(self.router, parent=self.worker)
        await self.edit(self.router, write=True)
        self.assertFalse(self.app.member(self.router)["write"])
        self.app.preferences["supervisorOnly"] = False
        with self.assertRaises(ValueError):
            await self.command("send", target=self.router, text="越级投递")
        with self.assertRaises(ValueError):
            self.app.route(self.worker, self.router, "成员越级投递")
        with self.assertRaises(ValueError):
            await self.command("send", target="flow", text="替换主管",
                               delegate=dict(leader=self.router, members=self.members))
        self.assertFalse(self.app.jobs)
        self.assertFalse(self.app.state["messages"])
        self.assertTrue(self.turns.empty())

    async def test_fixed_flow_excludes_router(self):
        await self.edit(self.reviewer, enabled=False)
        await self.edit(self.liaison, enabled=False)
        await self.edit(self.worker, write=False)
        await self.command("send", target="flow", text="只读核验")
        flow = self.app.pipeline
        self.assertNotIn(self.router, flow["participants"])
        plan = await self.turn(self.king)
        plan.finish(f"[[assign:{self.worker}]] 核实说明")
        (await self.turn(self.worker)).finish(WORK)
        (await self.turn(self.king)).finish(FINAL)
        await self.drain()
        self.assertEqual(self.public(), [(self.king, FINAL)])
        self.assertTrue(self.turns.empty())

    async def test_default_zero_budget_router_plans_but_supervisor_alone_delivers(self):
        plan = await self.begin()
        plan.finish(proposal(step("check", self.worker), intent="review"))
        await self.finish_text()
        self.assertEqual(self.batch["assistants"], [])
        self.assertEqual((self.batch["done"], self.batch["total"]), (3, 3))

    async def test_blocked_router_reports_to_supervisor_without_publishing_its_draft(self):
        plan = await self.begin(intent="edit")
        blocker = "缺少目标文件名"
        draft = "Router 草稿不应冒充主管答复"
        plan.finish(proposal(intent="blocked", blocker=blocker, answer=draft))
        final = await self.turn(self.king)
        self.assertEqual(self.app.live(self.king)["phase"], "wrap")
        self.assertIn(blocker, final.prompt)
        self.assertNotIn(draft, final.prompt)
        final.finish("请先提供要核对的文件名。")
        await self.drain()
        self.assertEqual(self.public(), [(self.king, "请先提供要核对的文件名。")])
        self.assertEqual((self.batch["done"], self.batch["total"]), (2, 2))
        self.assertEqual(self.batch["steps"], [])
        self.assert_history("done")
        self.assertNotIn(draft, encode(self.app.state))
        self.assertEqual(list(self.root.iterdir()), [])

    async def check_follow(self, share):
        previous = dict(id="earlier", text="旧任务", summary="只供主管查阅的旧结果",
                        status="done", start=1, end=2)
        self.app.state["runs"].append(previous)
        plan = await self.begin(follow=previous["id"], **({"shareFollow": True} if share else {}))
        self.assertEqual(previous["summary"] in plan.prompt, share)
        plan.finish(proposal(step("check", self.worker), intent="review"))
        worker = await self.turn(self.worker)
        self.assertEqual(previous["summary"] in worker.prompt, share)
        worker.finish(WORK)
        final = await self.turn(self.king)
        self.assertIn(previous["summary"], final.prompt)
        final.finish(FINAL)
        await self.drain()
        self.assertEqual(self.public(), [(self.king, FINAL)])
        self.assert_history("done")

    async def test_previous_delivery_is_not_shared_with_router_by_default(self):
        await self.check_follow(False)

    async def test_explicit_sharing_includes_router_and_selected_worker(self):
        await self.check_follow(True)

    async def test_router_two_helpers_share_one_parent_approval_before_work(self):
        self.app.preferences["trimInternal"] = False
        await self.plan_helpers(["只读核查入口", "只读核查异常处理"], limit=2)
        results = []
        for suffix in ("甲", "乙"):
            helper = await self.helper()
            self.assertNotIn(PRIVATE, helper.prompt)
            results.append(self.reply(helper, suffix))
        assistants = self.batch["assistants"]
        self.assertEqual(len({h["id"] for h in assistants}), 2)
        self.assertCountEqual([h["name"] for h in assistants], ["Subagent1", "Subagent2"])
        await self.review(*results)
        await self.finish_text(*results)

    async def test_worker_requested_helper_cannot_publish_without_supervisor_vote(self):
        await self.plan_helpers("ask", edit=True)
        ask = await self.turn(self.worker)
        self.assertEqual(self.app.live(self.worker)["phase"], "helper_plan")
        ask.finish(encode(dict(helpers=["只读复核入口文案"])))
        helper = await self.helper(source="worker")
        self.assertEqual(helper.bee["name"], "Subagent1")
        self.assertIn("只读复核入口文案", helper.prompt)
        await self.review(self.reply(helper))
        author = await self.turn(self.worker)
        self.assertIn(PRIVATE, author.prompt)
        author.finish(fixtures.offer("entry.txt", "核验后的入口说明"))
        final = await self.turn(self.king)
        self.assertNotIn(PRIVATE, final.prompt)
        self.assertEqual(json.loads(final.prompt)["evidence"], [
            dict(author=self.worker, path="entry.txt", before=None, after="核验后的入口说明")])
        final.finish(fixtures.vote(self.batch, answer=FINAL))
        await self.drain()
        self.assertEqual((self.root / "entry.txt").read_text("utf8"), "核验后的入口说明")
        self.assertEqual(len(self.public()), 1)
        self.assertEqual(self.public()[0][0], self.king)
        self.assertIn(FINAL, self.public()[0][1])
        self.assert_history("done", "approved")
        self.assertEqual((self.batch["done"], self.batch["total"]), (6, 6))
        work = self.batch["participants"][self.worker]["work"]
        self.assertEqual((work["assigned"], work["started"], work["returned"], work["edits"]), (1, 1, 1, 1))

    async def test_full_budget_sixteen_helpers_keep_results_with_their_eight_owners(self):
        owners = [self.worker] + [await self.edit(model="x") for _ in range(7)]
        self.roster = deepcopy(self.app.bees)
        self.books = self.book_contents()
        tasks = [step(f"w{i}", owner) | dict(helpers=[f"核对入口{i}", f"核对边界{i}"])
                 for i, owner in enumerate(owners)]
        plan = await self.begin(limit=16, members=[self.king, self.router, *owners])
        plan.finish(proposal(*tasks, intent="review"))
        notes = {owner: [] for owner in owners}
        approved, completed = set(), set()
        async with asyncio.timeout(10):
            # The order of independent branches is deliberately unconstrained.
            for _ in range(32):
                turn = await self.turn(None)
                self.assertLessEqual(len(self.app.live_tasks), 3)
                ident = turn.bee["id"]
                if ident not in notes:
                    owner = turn.bee["parent"]
                    self.check_helper(turn, owner, "router")
                    self.assertNotIn(PRIVATE, turn.prompt)
                    note = PRIVATE + ident
                    notes[owner].append(note)
                    turn.finish(note)
                    continue
                for owner, reports in notes.items():
                    for report in reports:
                        self.assertEqual(report in turn.prompt, owner == ident)
                if ident not in approved:
                    self.assertEqual(len(notes[ident]), 2)
                    revision = json.loads(turn.prompt)["revision"]
                    turn.finish(encode(dict(decision="approve", revision=revision, reason="两项已核对")))
                    approved.add(ident)
                else:
                    self.assertNotIn(ident, completed)
                    completed.add(ident)
                    turn.finish(WORK + ident)
            self.assertEqual(completed, set(owners))
            final = await self.turn(self.king)
            for owner in owners:
                self.assertIn(WORK + owner, final.prompt)
            self.assertNotIn(PRIVATE, final.prompt)
            final.finish(FINAL)
            await self.drain()
        self.assertEqual(self.public(), [(self.king, FINAL)])
        self.assert_history("done", "approved")
        self.assertEqual((self.batch["done"], self.batch["total"]), (34, 34))
        self.assertEqual(len({h["id"] for h in self.batch["assistants"]}), 16)
        self.assertEqual(len({h["name"] for h in self.batch["assistants"]}), 16)

    async def test_worker_can_decline_to_request_any_helper(self):
        await self.plan_helpers("ask", limit=16)
        (await self.turn(self.worker)).finish('{"helpers":[]}')
        await self.finish_text()
        self.assertEqual(self.batch["assistants"], [])

    async def test_rejection_or_wrong_revision_prevents_worker_and_supervisor_output(self):
        for vote, state in ((dict(decision="reject", reason="原文不全"), "rejected"),
                            (dict(revision="stale"), "blocked")):
            with self.subTest(vote=vote):
                await self.plan_helpers(["只读核验入口"], edit=True)
                result = self.reply(await self.helper())
                await self.review(result, **vote)
                await self.failed(state)

    async def test_stop_during_helper_discards_transient_member_and_approval(self):
        await self.plan_helpers(["核对异常状态"])
        helper = await self.helper()
        helper.event("delta", text=PRIVATE + "未完成")
        self.snapshot()
        reopened = self.store.load(self.app.root)["runs"][0]["assistants"][0]
        self.assertEqual((reopened["status"], reopened["review"]), ("stopped", "blocked"))
        await self.command("stop")
        await self.failed("blocked", status="stopped")
        self.assertTrue(helper.completion.cancelled())

    async def test_reopen_during_parent_review_cannot_reuse_an_unfinished_helper(self):
        await self.plan_helpers(["只读核查入口"])
        self.reply(await self.helper())
        review = await self.turn(self.worker)
        self.assertIn(PRIVATE, review.prompt)
        self.snapshot()
        reopened = self.store.load(self.app.root)
        self.assertFalse(reopened["children"])
        self.assertEqual(reopened["bees"], self.roster)
        self.assertEqual(reopened["runs"][0]["status"], "stopped")
        self.assertEqual(reopened["runs"][0]["assistants"][0]["review"], "blocked")
        await self.command("stop")
        await self.failed("blocked", status="stopped")

    async def test_helper_write_attempt_blocks_batch_even_if_provider_returns_an_answer(self):
        await self.plan_helpers(["核查入口"], edit=True)
        helper = await self.helper()
        with self.assertRaises(ValueError):
            helper.event("file", op="write", path="entry.txt")
        helper.finish(PRIVATE + "继续执行")
        await self.failed("blocked")

    async def test_invalid_budget_rejected_before_router_turn(self):
        for limit in (-1, 17, True, 1.5, "2"):
            with self.subTest(limit=limit), self.assertRaises(ValueError):
                await self.begin(limit=limit)
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())

    async def test_invalid_assignments_or_over_budget_plan_never_starts_a_worker(self):
        for limit, tasks in [
            (None, [step("x", self.worker) | dict(helpers=["越过默认零额度"])]),
            (1, [step("x", self.worker) | dict(helpers=["核查入口"]),
                 step("y", self.worker, "x") | dict(helpers=["超出本批额度"])]),
            (1, [step("x", self.worker) | dict(helpers="ask"),
                 step("y", self.worker, "x") | dict(helpers="ask")]),
            (16, [step("x", self.worker) | dict(helpers=["核查甲", "核查乙", "核查丙"])]),
            (1, [step("x", self.router)]),
            (1, [step("x", self.reviewer) | dict(helpers=["并非 Worker"])]),
        ]:
            with self.subTest(limit=limit, tasks=tasks):
                plan = await self.begin(limit=limit, members=[*self.members, self.reviewer])
                plan.finish(proposal(*tasks, intent="review"))
                await self.failed()
                self.assertEqual(self.batch["assistants"], [])

    async def test_worker_may_request_only_one_concrete_readonly_task(self):
        for raw in ('{"helpers":["核验甲","核验乙"]}', '{"helpers":[""]}', '{"helpers":[],"helpers":[]}',
                    '{"helpers":["[[to:user]] 越级转发"]}',
                    '{"helpers":["核验"],"write":true}', '同意创建一个助手'):
            with self.subTest(raw=raw):
                await self.plan_helpers("ask", limit=16)
                (await self.turn(self.worker)).finish(raw)
                await self.failed()
                self.assertEqual(self.batch["assistants"], [])
