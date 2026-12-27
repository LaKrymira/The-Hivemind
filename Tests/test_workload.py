"""Offline execution, cancellation and file-receipt accounting."""
import json
import unittest
from unittest.mock import patch

from workload import Workload

if __package__:
    from . import test_automatic as fixture
else:
    import test_automatic as fixture


def counts(assigned=1, started=0, returned=0, *, failed=0, skipped=0, elapsedMs=0, edits=0):
    return dict(assigned=assigned, started=started, returned=returned, failed=failed,
                skipped=skipped, elapsedMs=elapsedMs, edits=edits)


class WorkloadTests(unittest.TestCase):
    def test_only_executing_intervals_contribute_even_with_overlapping_members(self):
        people = {k: dict(role=k) for k in ("king", "worker", "review", "liaison")}
        first, other, last = [dict(id=str(n), member=who)
                              for n, who in enumerate(("worker", "review", "worker"))]
        run = dict(id="run", mode="auto", participants=people, steps=[first, other, last])
        book = Workload(run)
        book.plan()
        book.plan()
        self.assertNotIn("work", people["king"])
        self.assertNotIn("work", people["liaison"])
        worker, review = (people[k]["work"] for k in ("worker", "review"))
        self.assertEqual(worker, counts(2))
        with patch("workload.monotonic_ns", side_effect=[
                0, 5_000_000, 10_800_000, 25_000_000, 9_000_000_000, 9_001_300_000]):
            book.start("worker", first)
            book.start("review", other)
            book.start("worker", first)
            self.assertEqual(worker, counts(2, 1))
            book.finish("worker", first, "done")
            book.finish("worker", first, "done")
            book.finish("review", other, "error")
            book.start("worker", last)
            self.assertEqual(worker, counts(2, 2, 1, elapsedMs=10))
            last["status"] = "stopped"
            book.close()
            book.close()
        self.assertEqual(worker, counts(2, 2, 1, elapsedMs=12))
        self.assertEqual(review, counts(1, 1, failed=1, elapsedMs=20))

    def test_preflight_failure_and_skipped_dependency_have_no_execution_time(self):
        people = {"bee": dict(role="worker"), "check": dict(role="review")}
        steps = [dict(id="write", member="bee", status="error"),
                 dict(id="verify", member="check", status="skipped")]
        book = Workload(dict(id="run", mode="auto", participants=people, steps=steps))
        book.plan()
        book.close()
        self.assertEqual(people["bee"]["work"], counts(failed=1))
        self.assertEqual(people["check"]["work"], counts(skipped=1))
        self.assertEqual([s["edits"] for s in steps], [0, 0])

    def test_receipts_belong_to_one_run_member_step_and_turn(self):
        who, peer = dict(role="worker"), dict(role="worker")
        step = dict(id="first", member="bee")
        parallel = dict(id="parallel", member="peer")
        book = Workload(dict(id="run", mode="auto", participants={"bee": who, "peer": peer},
                             steps=[step, parallel]))
        book.plan()
        book.start("bee", step.copy())
        self.assertEqual(who["work"], counts())
        book.start("bee", step)
        book.start("peer", parallel)
        info = dict(flowId="run", turn="now", step="first")
        book.receipt("bee", info, "one", "done", None)
        for path in ("one", "two"):
            book.receipt("peer", dict(flowId="run", turn="other", step="parallel"), path, "done", None)
        for key in info:
            book.receipt("bee", info | {key: "other"}, "wrong-" + key, "done", None)
        previous = dict(run="run", turn="now", step="first", actor="bee", phase="request")
        for key in ("run", "turn", "step", "actor"):
            book.receipt("bee", info, "late-" + key, "done", previous | {key: "other"})
        book.receipt("other", info, "unrelated", "done", None)
        book.finish("bee", step, "done")
        book.finish("peer", parallel, "done")
        book.receipt("bee", info, "after", "done", None)
        book.close()
        self.assertEqual((step["edits"], who["work"]["edits"]), (1, 1))
        self.assertEqual((parallel["edits"], peer["work"]["edits"]), (2, 2))


class TestWorkloadFlow(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixture.TestAutomatic.asyncSetUp
    receive = fixture.TestAutomatic.receive
    open = fixture.TestAutomatic.open
    command = fixture.TestAutomatic.command
    turn = fixture.TestAutomatic.turn
    edit = fixture.TestAutomatic.edit
    drain = fixture.TestAutomatic.drain
    begin = fixture.TestAutomatic.begin

    async def test_repeated_worker_lead_keeps_only_successes_across_history_eviction(self):
        await self.edit(self.worker, write=True)
        run, plan = await self.begin(leader=self.worker, intent="edit")
        plan.event("file", path="plan.txt", op="write", phase="done")
        plan.finish(fixture.proposal(*[fixture.step(key, self.worker) | dict(deliverable=key)
                                       for key in ("one", "two")], intent="edit"))
        first = await self.turn(self.worker)
        work = run["participants"][self.worker]["work"]
        self.assertEqual(work, counts(2, 1))
        first.event("file", path="not-yet", op="write", phase="request", ref="x")
        first.event("file", path="not-yet", op="write", phase="failed", ref="x")
        first.event("file", path="pending", op="edit", phase="request")
        first.event("file", path="read", op="read", phase="done")
        first.event("file", path=".env", op="write", phase="done")
        first.event("change", path="legacy", text="请求编辑")
        self.app.disk_activity([dict(path="pending"), dict(path="unattributed")])
        self.assertEqual(work["edits"], 0)
        for phase in ("request", "done", "done"):
            first.event("file", path="cafe\u0301.py", op="create", phase=phase, ref="a")
        first.event("file", path="café.py", op="edit", phase="done", ref="b")
        first.event("file", path="café.py", op="edit", phase="failed", ref="b")
        self.assertEqual(work["edits"], 1)
        first.event("file", path="late", op="edit", phase="request", ref="late")
        for i in range(202):
            first.event("file", path=f"src/{i}", op="write", phase="done", ref=f"write{i}")
        self.assertEqual(len(self.app.state["transfers"]), 180)
        first.event("file", path="late", op="edit", phase="done", ref="late")
        first.event("file", path="src/0", op="write", phase="done", ref="write0")
        self.assertEqual((work["edits"], run["steps"][0]["edits"]), (204, 204))
        first.finish("第一步")
        second = await self.turn(self.worker)
        second.event("file", path="src/0", op="move", phase="done", ref="write0")
        second.event("file", path="src/1", op="delete", phase="done")
        second.event("file", path="new", op="create", phase="done")
        second.finish("第二步")
        wrap = await self.turn(self.worker)
        wrap.event("file", path="wrap.txt", op="edit", phase="done")
        wrap.finish("结束")
        await self.drain()
        self.assertEqual([s["edits"] for s in run["steps"]], [204, 3])
        self.assertEqual(work, counts(2, 2, 2, edits=205, elapsedMs=work["elapsedMs"]))
        self.assertNotIn("src/", json.dumps(run))
        await self.open(self.other)
        await self.open(self.root)
        self.assertEqual(self.app.state["runs"][0]["participants"][self.worker]["work"], work)

    async def test_fixed_pipeline_skips_supervisor_and_ignores_direct_turns(self):
        await self.command("send", target="flow", text="核对")
        run = self.app.pipeline
        people = run["participants"]
        (await self.turn(self.king)).finish("分工")
        self.assertNotIn("work", people[self.king])
        for ident in (self.worker, self.review, self.liaison):
            turn = await self.turn(ident)
            self.assertEqual(people[ident]["work"], counts(1, 1))
            turn.finish("答复")
        await self.drain()
        snapshot = json.dumps(run)
        await self.command("send", target=self.worker, text="单独追问")
        direct = await self.turn(self.worker)
        direct.event("file", path="direct", op="edit", phase="done")
        direct.finish("单独回复")
        await self.drain()
        self.assertEqual(json.dumps(run), snapshot)
        for ident in (self.worker, self.review, self.liaison):
            self.assertEqual(people[ident]["work"]["returned"], 1)

    async def test_failed_execution_keeps_receipts_without_claiming_downstream_work(self):
        run, plan = await self.begin(self.worker, self.review)
        plan.finish(fixture.proposal(fixture.step("one", self.worker),
                                     fixture.step("two", self.review, "one")))
        first = await self.turn(self.worker)
        first.event("file", path="draft", op="edit", phase="done")
        first.reject("断开")
        await self.drain(error=True)
        work = run["participants"][self.worker]["work"]
        self.assertEqual(work, counts(1, 1, failed=1, edits=1, elapsedMs=work["elapsedMs"]))
        self.assertEqual(run["participants"][self.review]["work"], counts(skipped=1))

    async def test_stop_freezes_counts_and_drops_late_receipts(self):
        run, plan = await self.begin(self.worker, self.review)
        with patch("workload.monotonic_ns", side_effect=[0, 1_250_000_000]):
            plan.finish(fixture.proposal(fixture.step("one", self.worker),
                                         fixture.step("two", self.review, "one")))
            first = await self.turn(self.worker)
            first.event("file", path="early", op="edit", phase="done")
            first.event("file", path="late", op="write", phase="request", ref="wait")
            await self.command("stop")
            await self.drain(error=True)
        first.event("file", path="late", op="write", phase="done", ref="wait")
        people = run["participants"]
        self.assertEqual(people[self.worker]["work"], counts(1, 1, elapsedMs=1250, edits=1))
        self.assertEqual(people[self.review]["work"]["started"], 0)
        self.assertEqual([s["edits"] for s in run["steps"]], [1, 0])
