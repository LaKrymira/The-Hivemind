"""Offline execution, cancellation and file-receipt accounting."""
import json
import unittest
from unittest.mock import patch

from workload import Workload

if __package__:
    from . import test_automatic as fixture
    from .test_workflow import offer, vote
else:
    import test_automatic as fixture
    from test_workflow import offer, vote


def counts(assigned=1, started=0, returned=0, *, failed=0, skipped=0, elapsedMs=0, edits=0):
    return dict(assigned=assigned, started=started, returned=returned, failed=failed,
                skipped=skipped, elapsedMs=elapsedMs, edits=edits)


class WorkloadTests(unittest.TestCase):
    def test_partial_overlap_distinguishes_run_duration_active_time_and_member_time(self):
        run = dict(id="fixed", participants={"a": dict(role="worker"), "b": dict(role="review")})
        with patch("workload.monotonic_ns", return_value=0) as clock:
            book = Workload(run)
            book.plan()
            book.start("a", None)
            clock.return_value = 5_000_000_000
            book.start("b", None)
            clock.return_value = 10_000_000_000
            book.finish("a", None, "done")
            clock.return_value = 15_000_000_000
            book.finish("b", None, "done")
            self.assertNotIn("work", run)
            clock.return_value = 20_000_000_000
            book.close()
            clock.return_value = 30_000_000_000
            book.close()
        self.assertEqual(run["work"], dict(elapsedMs=20_000, activeMs=15_000, memberMs=20_000))

    def test_three_running_members_share_one_cutoff_on_cancellation(self):
        people = {role: dict(role=role, status="stopped") for role in ("king", "worker", "review", "liaison")}
        run = dict(id="cancelled", participants=people)
        with patch("workload.monotonic_ns", side_effect=[0, 2_000_000_000, 2_000_000_000,
                                                        2_000_000_000, 8_000_000_000]):
            book = Workload(run)
            book.plan()
            for ident in people:
                book.start(ident, None)
            book.close()
        self.assertNotIn("work", people["king"])
        self.assertEqual(run["work"], dict(elapsedMs=8000, activeMs=6000, memberMs=18000))
        for ident in ("worker", "review", "liaison"):
            self.assertEqual(people[ident]["work"], counts(1, 1, elapsedMs=6000))

    def test_only_executing_intervals_contribute_even_with_overlapping_members(self):
        people = {k: dict(role=k) for k in ("king", "worker", "review", "liaison")}
        first, other, last = [dict(id=str(n), member=who)
                              for n, who in enumerate(("worker", "review", "worker"))]
        run = dict(id="run", mode="auto", participants=people, steps=[first, other, last])
        with patch("workload.monotonic_ns", return_value=0):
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
        self.assertEqual(run["work"], dict(elapsedMs=9001, activeMs=26, memberMs=32))

    def test_preflight_failure_and_skipped_dependency_have_no_execution_time(self):
        people = {"bee": dict(role="worker"), "check": dict(role="review")}
        steps = [dict(id="write", member="bee", status="error"),
                 dict(id="verify", member="check", status="skipped")]
        run = dict(id="run", mode="auto", participants=people, steps=steps)
        with patch("workload.monotonic_ns", side_effect=[0, 1_000_000_000]):
            book = Workload(run)
            book.plan()
            book.close()
        self.assertEqual(run["work"], dict(elapsedMs=1000, activeMs=0, memberMs=0))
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
    ballot = fixture.TestAutomatic.ballot

    async def test_worker_cannot_lead_an_edit_even_with_proposal_permission(self):
        await self.edit(self.worker, write=True)
        with self.assertRaisesRegex(ValueError, "Supervisor"):
            await self.begin(leader=self.worker, intent="edit")
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.state["runs"])
        self.assertFalse(self.app.jobs)
        self.assertFalse(list(self.root.iterdir()))

    async def test_serial_proposals_credit_each_step_and_unique_files_only_after_final_approval(self):
        self.app.preferences["trimInternal"] = True
        await self.edit(self.worker, write=True)
        source = self.root / "source.txt"
        source.write_bytes(b"old\n")
        clock = self.enterContext(patch("workload.monotonic_ns", return_value=0))
        run, plan = await self.begin(self.worker, self.review, intent="edit")
        self.assertFalse(plan.bee["write"])
        clock.return_value = 3_000_000_000
        plan.finish(fixture.proposal(*[fixture.step(key, self.worker) | dict(deliverable=key)
                                       for key in ("one", "two")], intent="edit"))
        first = await self.turn(self.worker)
        work = run["participants"][self.worker]["work"]
        self.assertFalse(first.bee["write"])
        self.assertTrue(self.turns.empty())
        self.assertEqual(work, counts(2, 1))
        initial = [dict(path="source.txt", before="old", after="draft"),
                   dict(path="source.txt", before="draft", after="revised")]
        follow = [dict(path="source.txt", before="revised", after="final"),
                  dict(path="docs/help.txt", before=None, after="help\n")]

        def unpublished():
            self.assertEqual(list(self.root.iterdir()), [source])
            self.assertEqual(source.read_bytes(), b"old\n")
            self.assertEqual([s["edits"] for s in run["steps"]], [0, 0])
            self.assertEqual(work["edits"], 0)
            self.assertFalse(any(t.get("approved") for t in self.app.state["transfers"]))

        clock.return_value = 5_000_000_000
        first.finish(json.dumps(dict(summary="完成第一步候选", changes=initial)))
        second = await self.turn(self.worker)
        self.assertFalse(second.bee["write"])
        self.assertEqual(run["steps"][1]["after"], ["one"])
        self.assertEqual((work["started"], work["returned"]), (2, 1))
        self.assertEqual(json.loads(second.prompt.rsplit("\n", 1)[-1])["priorChanges"],
                         [dict(author=self.worker, **c) for c in initial])
        unpublished()
        clock.return_value = 8_000_000_000
        second.finish(json.dumps(dict(summary="核对两步改动", changes=follow)))
        for ident in (self.review, self.king):
            turn = await self.turn(ident)
            self.assertEqual(work["returned"], 2)
            unpublished()
            data = self.ballot(turn, run)
            self.assertEqual(data["evidence"], [dict(author=self.worker, **c) for c in initial + follow])
            clock.return_value += 10_000_000_000
            turn.finish(vote(run, answer="终审通过" if ident == self.king else None))
        await self.drain()
        self.assertEqual((run["status"], run["verification"]), ("done", "published"))
        self.assertEqual(source.read_bytes(), b"final\n")
        self.assertEqual((self.root / "docs/help.txt").read_bytes(), b"help\n")
        self.assertEqual([s["edits"] for s in run["steps"]], [1, 2])
        self.assertEqual(work, counts(2, 2, 2, edits=2, elapsedMs=5000))
        self.assertEqual(run["work"], dict(elapsedMs=28_000, activeMs=5000, memberMs=5000))
        for ident in (self.review, self.king):
            self.assertNotIn("work", run["participants"][ident])
        writes = [r for r in self.app.state["transfers"] if r.get("approved")]
        self.assertEqual([(r["step"], r["path"]) for r in writes],
                         [("one", "source.txt"), ("two", "source.txt"), ("two", "docs/help.txt")])
        self.assertTrue(all(r["source"] == self.king and r["actor"] == self.worker for r in writes))
        await self.open(self.other)
        await self.open(self.root)
        restored = self.app.state["runs"][0]
        self.assertTrue(restored["compacted"])
        self.assertEqual(restored["work"], run["work"])
        self.assertEqual(restored["participants"][self.worker]["work"], work)
        self.assertEqual([s["edits"] for s in restored["steps"]], [1, 2])
        self.assertNotIn("draft", json.dumps(restored))

    async def test_refused_or_cancelled_proposal_keeps_the_reply_without_crediting_a_write(self):
        await self.edit(self.worker, write=True)
        for action in ("reject", "stop"):
            with self.subTest(action=action):
                run, plan = await self.begin(self.worker, intent="edit")
                item = fixture.step("one", self.worker) | dict(deliverable="新建说明")
                plan.finish(fixture.proposal(item, intent="edit"))
                author = await self.turn(self.worker)
                self.assertFalse(author.bee["write"])
                author.finish(offer("docs/draft.txt", "unpublished"))
                final = await self.turn(self.king)
                self.ballot(final, run)
                self.assertFalse(list(self.root.iterdir()))
                if action == "reject":
                    final.finish(vote(run, decision="reject", reason="说明缺少安装步骤", answer="退回"))
                else:
                    await self.command("stop")
                await self.drain(error=True)
                expected = ("error", "rejected") if action == "reject" else ("stopped", "blocked")
                self.assertEqual((run["status"], run["approval"]["status"]), expected)
                work = run["participants"][self.worker]["work"]
                self.assertEqual((work["returned"], work["edits"], run["steps"][0]["edits"]), (1, 0, 0))
                self.assertFalse(any(t.get("approved") for t in self.app.state["transfers"]))
                self.assertFalse(list(self.root.iterdir()))

    async def test_canvas_replay_keeps_only_successes_across_serial_steps_and_history_eviction(self):
        # Replay old file-tool phases at the aggregation boundary. This read-only
        # task exercises a worker's distinct planning, execution and wrap turns.
        def record(path, op, phase="done", ref=""):
            self.app.file_activity(self.worker, dict(path=path, op=op, phase=phase, ref=ref))

        run, plan = await self.begin(leader=self.worker, intent="deliver")
        self.assertFalse(plan.bee["write"])
        record("plan.txt", "write")
        plan.finish(fixture.proposal(*[fixture.step(key, self.worker) | dict(deliverable=key)
                                       for key in ("one", "two")], intent="deliver"))
        first = await self.turn(self.worker)
        self.assertFalse(first.bee["write"])
        work = run["participants"][self.worker]["work"]
        self.assertEqual(work, counts(2, 1))
        record("not-yet", "write", "request", "x")
        record("not-yet", "write", "failed", "x")
        record("pending", "edit", "request")
        record("read", "read")
        record(".env", "write")
        self.app.file_activity(self.worker, dict(path="legacy", text="请求编辑"), fallback=True)
        self.app.disk_activity([dict(path="pending"), dict(path="unattributed")])
        self.assertEqual(work["edits"], 0)
        for phase in ("request", "done", "done"):
            record("cafe\u0301.py", "create", phase, "a")
        record("café.py", "edit", "done", "b")
        record("café.py", "edit", "failed", "b")
        self.assertEqual(work["edits"], 1)
        record("late", "edit", "request", "late")
        for i in range(202):
            record(f"src/{i}", "write", ref=f"write{i}")
        self.assertEqual(len(self.app.state["transfers"]), 180)
        record("late", "edit", ref="late")
        record("src/0", "write", ref="write0")
        self.assertEqual((work["edits"], run["steps"][0]["edits"]), (204, 204))
        first.finish("第一步")
        second = await self.turn(self.worker)
        self.assertFalse(second.bee["write"])
        record("src/0", "move", ref="write0")
        record("src/1", "delete")
        record("new", "create")
        second.finish("第二步")
        wrap = await self.turn(self.worker)
        self.assertFalse(wrap.bee["write"])
        record("wrap.txt", "edit")
        wrap.finish("结束")
        await self.drain()
        self.assertEqual([s["edits"] for s in run["steps"]], [204, 3])
        self.assertEqual(work, counts(2, 2, 2, edits=205, elapsedMs=work["elapsedMs"]))
        self.assertNotIn("src/", json.dumps(run))
        self.assertFalse(list(self.root.iterdir()))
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
        self.assertFalse(direct.bee["write"])
        self.app.file_activity(self.worker, dict(path="direct", op="edit", phase="done"))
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
        self.assertFalse(first.bee["write"])
        self.app.file_activity(self.worker, dict(path="draft", op="edit", phase="done"))
        first.reject("断开")
        await self.drain(error=True)
        work = run["participants"][self.worker]["work"]
        self.assertEqual(work, counts(1, 1, failed=1, edits=1, elapsedMs=work["elapsedMs"]))
        self.assertEqual(run["participants"][self.review]["work"], counts(skipped=1))

    async def test_stop_freezes_counts_and_drops_late_receipts(self):
        with patch("workload.monotonic_ns", return_value=0) as clock:
            run, plan = await self.begin(self.worker, self.review)
            clock.return_value = 2_000_000_000
            plan.finish(fixture.proposal(fixture.step("one", self.worker),
                                         fixture.step("two", self.review, "one")))
            first = await self.turn(self.worker)
            self.assertFalse(first.bee["write"])
            self.app.file_activity(self.worker, dict(path="early", op="edit", phase="done"))
            self.app.file_activity(self.worker, dict(path="late", op="write", phase="request", ref="wait"))
            self.app.save()
            interrupted = self.store.load(self.app.root)["runs"][0]
            self.assertEqual(interrupted["status"], "stopped")
            self.assertNotIn("work", interrupted)
            clock.return_value = 3_250_000_000
            await self.command("stop")
            await self.drain(error=True)
        first.event("file", path="late", op="write", phase="done", ref="wait")
        people = run["participants"]
        self.assertEqual(people[self.worker]["work"], counts(1, 1, elapsedMs=1250, edits=1))
        self.assertEqual(run["work"], dict(elapsedMs=3250, activeMs=1250, memberMs=1250))
        self.assertEqual(people[self.review]["work"]["started"], 0)
        self.assertEqual([s["edits"] for s in run["steps"]], [1, 0])
