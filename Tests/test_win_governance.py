"""Portable approval flows using a real temporary project and an offline Codex team."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from common import Store
from studio import Studio

if __package__:
    from . import test_workflow as fixtures
    from .test_automatic import proposal, step
else:
    import test_workflow as fixtures
    from test_automatic import proposal, step


def encode(value):
    return json.dumps(value, ensure_ascii=False)


class Codex(fixtures.Adapter):
    async def run_hive(self, goal, rules, materials):
        self.rules = rules
        return await self.run(materials)


class OfflineEngine(fixtures.Engine):
    def Adapter(self, root, bee, emit):
        if bee["provider"] != "codex" or bee["write"]:
            raise AssertionError("The approval workflow opened a writable or unexpected adapter")
        return Codex(self, root, bee, emit)


class TestGovernance(unittest.IsolatedAsyncioTestCase):
    command = fixtures.TestWorkflow.command
    open = fixtures.TestWorkflow.open
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain

    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "审批工作间"
        self.root.mkdir()
        self.store = Store(base / "profile")
        self.turns = asyncio.Queue()
        self.engines = {"codex": OfflineEngine("codex", self.turns)}
        self.events = asyncio.Queue()
        self.app = Studio(self.events.put_nowait, self.store, modules=self.engines)
        self.addAsyncCleanup(self.app.close)
        await self.app.command("setSources", {"sources": ["codex"]})
        self.assertEqual(self.app.selected_sources, ("codex",))
        await self.open(self.root)
        self.king, self.author, self.reviewer, self.liaison = [b["id"] for b in self.app.bees]
        self.parent = await self.edit(role="worker", name="组长")
        await self.edit(self.author, parent=self.parent, write=True)
        self.before = {}

    def assert_tree(self, expected):
        # Include empty directories, hidden files and exact line endings.
        got = {p.relative_to(self.root).as_posix(): p.read_bytes() if p.is_file() else None
               for p in self.root.rglob("*")}
        self.assertEqual(got, expected)

    async def turn(self, ident):
        turn = await fixtures.TestWorkflow.turn(self, ident)
        self.assertFalse(turn.bee["write"])
        self.assertTrue(turn.bee.get("ephemeral"))
        self.assertFalse(turn.bee["session"])
        self.assert_tree(self.before)
        return turn

    async def begin(self, members, tasks, intent="edit"):
        request = dict(leader=self.king, members=[self.king, *members],
                       intent="" if intent == "review" else intent)
        await self.command("send", text="按分工完成并逐级核验", target="flow", delegate=request)
        self.run_record = self.app.pipeline
        (await self.turn(self.king)).finish(proposal(*tasks, intent=intent))

    async def submit(self, ident, change):
        self.finish_proposal(await self.turn(ident), change)

    def finish_proposal(self, author, change):
        self.assertEqual(self.run_record["approval"]["status"], "pending")
        self.assertIn('"changes"', author.adapter.rules)
        raw = encode(dict(summary="核对了替换范围", changes=[change]))
        author.event("delta", text=raw)
        self.assertNotIn("CANDIDATE-", encode(self.app.snapshot()))
        author.finish(raw)

    async def ballot(self, ident):
        turn = await self.turn(ident)
        data = json.loads(turn.prompt)
        board = self.run_record["approval"]
        self.assertEqual(board["status"], "reviewing")
        self.assertTrue(data["revision"])
        self.assertEqual(data["revision"], board["revision"])
        self.assertIn(data["revision"], turn.adapter.rules)
        return turn, data

    def vote(self, turn, data, **choice):
        vote = dict(revision=data["revision"], decision="approve", reason="已核对提交范围和边界")
        if turn.bee["id"] == self.king:
            vote["answer"] = "主管统一交付"
        turn.finish(encode(vote | choice))

    def assert_no_publication(self):
        self.assert_tree(self.before)
        self.assertFalse(any(m["to"] == "user" for m in self.app.state["messages"]))
        self.assertFalse(any(t.get("approved") for t in self.app.state["transfers"]))
        self.assertTrue(self.turns.empty())
        self.assertIsNone(self.app.pipeline)

    async def failed(self, status="blocked"):
        await self.drain(error=True)
        self.assert_no_publication()
        self.assertEqual(self.run_record["status"], "error")
        self.assertEqual(self.run_record["approval"]["status"], status)

    async def parent_vote(self, change=None):
        task = step("build", self.author) | dict(deliverable="交付入口")
        await self.begin([self.author, self.parent], [task])
        await self.submit(self.author, change or dict(path="entry.txt", before=None, after="CANDIDATE-ENTRY"))
        return await self.ballot(self.parent)

    async def final_vote(self, change=None):
        parent, data = await self.parent_vote(change)
        self.vote(parent, data)
        final, body = await self.ballot(self.king)
        self.assertEqual(body["revision"], data["revision"])
        return final, body

    async def test_siblings_merge_before_one_review_one_parent_and_one_final_vote(self):
        second = await self.edit(role="worker", write=True, parent=self.parent)
        self.before = {"entry.txt": b"old\r\nend\r\n"}
        (self.root / "entry.txt").write_bytes(self.before["entry.txt"])
        first_change = dict(path="entry.txt", before="old", after="CANDIDATE-A")
        next_change = dict(path="docs/help.txt", before=None, after="CANDIDATE-B\n")
        # The reviewer was only told to wait for A. It must see both proposals
        # in a single ballot, even when the second author has not yet replied.
        tasks = [step("a", self.author) | dict(deliverable="更新入口"),
                 step("audit", self.reviewer, "a"),
                 step("b", second, "a") | dict(deliverable="新建帮助")]
        await self.begin([self.author, second, self.reviewer, self.parent], tasks)
        await self.submit(self.author, first_change)
        await self.submit(second, next_change)
        expected = [dict(author=self.author, **first_change), dict(author=second, **next_change)]
        revisions = set()
        for ident in (self.reviewer, self.parent, self.king):
            turn, data = await self.ballot(ident)
            self.assertCountEqual(data["evidence"], expected)
            self.assertCountEqual(data["acceptance"], ["更新入口", "新建帮助"])
            revisions.add(data["revision"])
            if ident == self.king:
                self.assertEqual([r["reviewer"] for r in data["receipts"]], [self.reviewer, self.parent])
            self.vote(turn, data)
        await self.drain()
        self.assertEqual(len(revisions), 1)
        self.assert_tree({"entry.txt": b"CANDIDATE-A\r\nend\r\n", "docs": None,
                          "docs/help.txt": b"CANDIDATE-B\n"})
        self.app.save()
        saved = self.store.load(self.app.root)
        run = saved["runs"][0]
        self.assertEqual((run["status"], run["verification"]), ("done", "published"))
        self.assertEqual((run["approval"]["status"], run["approval"]["checks"]), ("published", 3))
        self.assertCountEqual(run["approval"]["files"], ["entry.txt", "docs/help.txt"])
        self.assertNotIn("CANDIDATE-", encode(saved))
        finals = [m for m in saved["messages"] if m["to"] == "user"]
        self.assertEqual([(m["from"], m["stage"]) for m in finals], [(self.king, "final")])
        self.assertIn("主管统一交付", finals[0]["text"])
        self.assertTrue(self.turns.empty())

    async def test_scheduled_reviewer_above_worker_parent_casts_one_vote_in_tree_order(self):
        await self.edit(self.parent, parent=self.reviewer)
        tasks = [step("build", self.author) | dict(deliverable="交付入口"),
                 step("audit", self.reviewer, "build")]
        await self.begin([self.author, self.parent, self.reviewer], tasks)
        change = dict(path="entry.txt", before=None, after="CANDIDATE-ENTRY")
        await self.submit(self.author, change)
        revisions = set()
        for ident in (self.parent, self.reviewer, self.king):
            turn, data = await self.ballot(ident)
            self.assertEqual(data["evidence"], [dict(author=self.author, **change)])
            revisions.add(data["revision"])
            if ident == self.king:
                self.assertEqual([r["reviewer"] for r in data["receipts"]], [self.parent, self.reviewer])
            self.vote(turn, data)
        await self.drain()
        self.assertEqual(len(revisions), 1)
        self.assertEqual(self.run_record["approval"]["checks"], 3)
        self.assertEqual((self.run_record["done"], self.run_record["total"]), (5, 5))
        self.assert_tree({"entry.txt": b"CANDIDATE-ENTRY"})
        self.assertTrue(self.turns.empty())

    async def fixed_plan(self, workers, *, readonly=False):
        await self.command("send", text="各组逐项核对交付范围", target="flow")
        self.run_record = self.app.pipeline
        plan = await self.turn(self.king)
        self.assertIn("[[readonly]]", plan.adapter.rules)
        lines = ["[[readonly]]"] if readonly else []
        lines.extend(f"[[assign:{worker}]] {task}" for worker, task in workers.items())
        plan.finish("\n".join(lines))

    async def three_teams(self, *, fixed):
        reviewers = [self.parent, self.reviewer, self.liaison]
        changes, acceptance, teams, tasks = {}, {}, {}, []
        for index, gate in enumerate(reviewers):
            await self.edit(gate, role="review", name=f"复核组长{index}")
            teams[gate] = []
            steps = []
            for n in range(4):
                worker = self.author if not changes else await self.edit(parent=gate, write=True)
                key = f"w{index}{n}"
                steps.append(key)
                teams[gate].append(worker)
                changes[worker] = dict(path=key + ".txt", before=None, after="CANDIDATE-" + key)
                acceptance[worker] = "核对并交付 " + key
                tasks.append(step(key, worker) | dict(deliverable=acceptance[worker]))
            tasks.append(step(f"audit{index}", gate, *steps))
        if fixed:
            await self.fixed_plan(acceptance)
        else:
            await self.begin([*reviewers, *changes], tasks)
        pending = set(changes)
        for _ in range(12):
            worker = await self.turn(None)
            ident = worker.bee["id"]
            self.assertIn(ident, pending)
            pending.remove(ident)
            self.assertIn(acceptance[ident], json.loads(worker.prompt)["task"])
            self.finish_proposal(worker, changes[ident])

        # Every branch votes on the same frozen version, seeing its own four
        # originals. Only the supervisor sees the whole twelve and all receipts.
        pending = set(reviewers)
        revisions = set()
        for _ in range(4):
            turn, data = await self.ballot(None)
            gate = turn.bee["id"]
            self.assertEqual(set(self.app.live_tasks), {gate})
            if pending:
                self.assertIn(gate, pending)
                pending.remove(gate)
                scope = teams[gate]
                self.assertNotIn("receipts", data)
                for other in changes.keys() - set(scope):
                    self.assertNotIn(changes[other]["after"], turn.prompt)
            else:
                self.assertEqual(gate, self.king)
                self.assertCountEqual([r["reviewer"] for r in data["receipts"]], reviewers)
                scope = changes
            self.assertCountEqual(data["evidence"], [dict(author=i, **changes[i]) for i in scope])
            self.assertCountEqual(data["acceptance"], [] if fixed else [acceptance[i] for i in scope])
            revisions.add(data["revision"])
            self.vote(turn, data)
        await self.drain()
        self.assertEqual(len(revisions), 1)
        self.assertTrue(self.turns.empty())
        self.assert_tree({c["path"]: c["after"].encode() for c in changes.values()})
        run = self.run_record
        self.assertEqual((run["done"], run["total"]), (17, 17))
        self.assertEqual((run["approval"]["status"], run["approval"]["checks"]), ("published", 4))
        self.assertEqual(set(run["participants"]), {self.king, *reviewers, *changes})
        edges = [(i, gate) for gate, workers in teams.items() for i in workers]
        edges.extend((gate, self.king) for gate in reviewers)
        edges.append((self.king, "folder"))
        self.assertCountEqual([(e["source"], e["target"]) for e in run["approval"]["edges"]], edges)
        writes = [t for t in self.app.state["transfers"] if t["target"] == "folder"]
        self.assertCountEqual([(t["source"], t["actor"], t["path"], t["approved"]) for t in writes],
                              [(self.king, i, change["path"], True) for i, change in changes.items()])
        for ident in [*reviewers, *changes]:
            work = run["participants"][ident]["work"]
            self.assertEqual((work["assigned"], work["started"], work["returned"]), (1, 1, 1), work)
            self.assertEqual(work["edits"], 1 if ident in changes else 0)

    async def test_auto_sixteen_participants_approve_once_each_with_branch_scoped_evidence(self):
        async with asyncio.timeout(10):
            await self.three_teams(fixed=False)

    async def test_fixed_sixteen_participants_approve_once_each_with_branch_scoped_evidence(self):
        async with asyncio.timeout(10):
            await self.three_teams(fixed=True)

    async def fixed_siblings(self):
        await self.edit(self.liaison, role="review")
        await self.edit(self.author, parent="")
        await self.edit(self.parent, role="review")
        await self.fixed_plan({self.author: "核对入口"})
        change = dict(path="entry.txt", before=None, after="CANDIDATE-ENTRY")
        await self.submit(self.author, change)
        return change

    async def test_fixed_ready_sibling_reviewers_vote_serially(self):
        change = await self.fixed_siblings()
        inspections = []
        for gate, reason in [(self.reviewer, "入口核对通过"), (self.liaison, "核对了说明"),
                             (self.parent, "核对了路径")]:
            turn, data = await self.ballot(gate)
            self.assertEqual(set(self.app.live_tasks), {gate})
            self.assertTrue(self.turns.empty())
            self.assertEqual(data["evidence"], [dict(author=self.author, **change)])
            self.assertFalse(data.get("inspections"))
            if gate != self.reviewer:
                inspections.append(dict(reviewer=gate, reason=reason, steps=[], revision=data["revision"]))
            self.vote(turn, data, reason=reason)
        final, body = await self.ballot(self.king)
        self.assertEqual(body["receipts"], [dict(reviewer=self.reviewer, reason="入口核对通过")])
        self.assertEqual(body["inspections"], inspections)
        self.vote(final, body)
        await self.drain()
        self.assertEqual(self.run_record["approval"]["checks"], 4)
        self.assert_tree({"entry.txt": b"CANDIDATE-ENTRY"})

    async def test_fixed_sibling_rejection_prevents_other_reviews_and_final(self):
        for rejector, checks in ((self.reviewer, 1), (self.liaison, 2)):
            with self.subTest(rejector=rejector):
                await self.fixed_siblings()
                if rejector != self.reviewer:
                    first, data = await self.ballot(self.reviewer)
                    self.vote(first, data)
                turn, data = await self.ballot(rejector)
                self.assertTrue(self.turns.empty())
                self.vote(turn, data, decision="reject", reason="入口未验证")
                await self.failed("rejected")
                self.assertEqual(self.run_record["approval"]["checks"], checks)
                self.assertEqual(self.run_record["approval"]["reason"], "入口未验证")

    async def test_fixed_readonly_disables_all_granted_proposals_for_one_run(self):
        await self.edit(self.liaison, enabled=False)
        await self.edit(self.reviewer, enabled=False)
        await self.edit(self.parent, write=True)
        self.before = {"entry.txt": b"original"}
        (self.root / "entry.txt").write_bytes(self.before["entry.txt"])
        await self.fixed_plan({self.author: "核对入口", self.parent: "校对说明"}, readonly=True)
        for ident in (self.author, self.parent):
            turn = await self.turn(ident)
            self.assertNotIn('"changes"', turn.adapter.rules)
            self.assertFalse(self.run_record["participants"][ident]["write"])
            # A proposal-shaped reply in a read-only run is just text.
            turn.finish(encode(dict(summary="建议", changes=[
                dict(path="entry.txt", before="original", after="replacement")])))
        for gate in (self.parent, self.king):
            turn, data = await self.ballot(gate)
            self.assertTrue(self.run_record["approval"]["textOnly"])
            self.vote(turn, data)
        await self.drain()
        board = self.run_record["approval"]
        self.assertEqual((board["status"], board["checks"], board["files"]), ("approved", 2, []))
        self.assertFalse(any(t["target"] == "folder" for t in self.app.state["transfers"]))
        self.assertTrue(all(self.app.member(i)["write"] for i in (self.author, self.parent)))
        self.assert_tree(self.before)

    async def test_missing_parent_is_refused_before_any_provider_call(self):
        with self.assertRaisesRegex(ValueError, "上级"):
            await self.begin([self.author], [])
        self.assertFalse(self.app.state["runs"])
        self.assert_no_publication()

    async def test_parent_cannot_approve_own_files_or_leave_the_room_busy(self):
        await self.edit(self.parent, write=True)
        tasks = [step("write", self.author) | dict(deliverable="入口"),
                 step("other", self.parent) | dict(deliverable="帮助")]
        await self.begin([self.author, self.parent], tasks)
        await self.failed()
        self.assertIn("审批", self.run_record["summary"])

    async def test_review_as_a_required_input_to_the_same_proposal_never_starts(self):
        tasks = [step("inspect", self.reviewer),
                 step("write", self.author, "inspect") | dict(deliverable="入口")]
        await self.begin([self.author, self.reviewer, self.parent], tasks)
        await self.drain(error=True)
        self.assert_no_publication()
        self.assertEqual(self.run_record["status"], "error")
        self.assertIn("循环", self.run_record["summary"])

    async def test_explicit_parent_rejection_keeps_the_end_of_the_reason_and_stops_delivery(self):
        parent, data = await self.parent_vote()
        reason = "核对详细说明。" * 35 + "末项仍缺少撤销入口，整批退回"
        self.vote(parent, data, decision="reject", reason=reason)
        await self.failed("rejected")
        self.assertEqual(self.run_record["approval"]["reason"], reason)
        self.assertEqual(self.run_record["approval"]["checks"], 1)
        self.app.save()
        self.assertEqual(self.store.load(self.app.root)["runs"][0]["approval"]["reason"], reason)

    async def test_stale_approval_cannot_be_replayed_for_the_same_proposal(self):
        parent, old = await self.parent_vote()
        self.vote(parent, old, decision="reject")
        await self.failed("rejected")
        parent, current = await self.parent_vote()
        self.assertNotEqual(old["revision"], current["revision"])
        self.vote(parent, current, revision=old["revision"])
        await self.failed()

    async def test_invalid_or_forged_final_vote_cannot_publish(self):
        for injected in (dict(revision="forged"), dict(decision="ok"), dict(reason=""),
                         dict(answer=""), dict(approved=True)):
            with self.subTest(injected=injected):
                final, data = await self.final_vote()
                self.vote(final, data, **injected)
                await self.failed()

    async def test_final_rejection_cannot_release_the_draft_answer(self):
        final, data = await self.final_vote()
        self.vote(final, data, decision="reject", reason="缺少验收数据", answer="不可发出的草稿")
        await self.failed("rejected")
        self.assertNotIn("不可发出的草稿", encode(self.app.state))

    async def test_bad_second_proposal_stops_the_entire_batch_before_review(self):
        second = await self.edit(role="worker", write=True, parent=self.parent)
        tasks = [step("first", self.author) | dict(deliverable="入口"),
                 step("second", second, "first") | dict(deliverable="帮助")]
        await self.begin([self.author, second, self.reviewer, self.parent], tasks)
        await self.submit(self.author, dict(path="entry.txt", before=None, after="CANDIDATE-FIRST"))
        # Two different authors cannot take ownership of the same file.
        await self.submit(second, dict(path="entry.txt", before="CANDIDATE-FIRST", after="CANDIDATE-NEXT"))
        await self.failed()
        self.assertEqual(self.run_record["approval"]["checks"], 0)
        self.assertNotIn("CANDIDATE-", encode(self.app.state))

    async def test_selected_reviewer_sees_a_long_tail_even_if_omitted_by_the_plan(self):
        task = step("build", self.author) | dict(deliverable="核验完整说明")
        await self.begin([self.author, self.parent, self.reviewer], [task])
        contents = "CANDIDATE-LONG\n" + "正文" * 7500 + "末尾缺失复核项"
        change = dict(path="notes.txt", before=None, after=contents)
        await self.submit(self.author, change)
        reviewer, data = await self.ballot(self.reviewer)
        self.assertEqual(data["evidence"], [dict(author=self.author, **change)])
        self.vote(reviewer, data, decision="reject", reason="末尾缺失复核项")
        await self.failed("rejected")
        self.assertEqual(self.run_record["approval"]["checks"], 1)
        self.assertNotIn("CANDIDATE-LONG", encode(self.app.state))

    async def test_existing_target_changed_during_final_review_keeps_the_external_edit(self):
        original = self.root / "entry.txt"
        original.write_bytes(b"previous value\n")
        self.before = {"entry.txt": original.read_bytes()}
        final, data = await self.final_vote(dict(path="entry.txt", before="previous", after="proposed"))
        original.write_bytes(b"external edit\n")
        self.before = {"entry.txt": b"external edit\n"}
        self.vote(final, data)
        await self.failed()

    async def test_new_target_created_during_review_is_never_overwritten(self):
        final, data = await self.final_vote()
        (self.root / "entry.txt").write_bytes(b"independent document")
        self.before = {"entry.txt": b"independent document"}
        self.vote(final, data)
        await self.failed()

    async def test_revoked_proposal_grant_invalidates_even_a_matching_final_vote(self):
        final, data = await self.final_vote()
        # Simulate revocation after the final packet was issued. Normal UI
        # edits are locked until the run ends, so change only this fixture.
        self.app.member(self.author)["write"] = False
        self.vote(final, data)
        await self.failed()
        self.assertIn("授权", self.run_record["summary"])

    async def test_stop_after_final_vote_while_paused_still_prevents_writes(self):
        final, data = await self.final_vote()
        await self.command("pause")
        self.vote(final, data)
        async with asyncio.timeout(3):
            while True:
                event = await self.events.get()
                if (event.get("type") == "state" and event["paused"] and event["runs"]
                        and event["runs"][0]["approval"]["checks"] == 2):
                    break
        self.assert_tree(self.before)
        await self.command("stop")
        await self.drain(error=True)
        self.assertEqual(self.run_record["status"], "stopped")
        self.assertEqual(self.run_record["approval"]["status"], "blocked")
        self.assert_no_publication()

    async def test_interrupted_snapshot_reopens_blocked_without_automatic_replay(self):
        final, _ = await self.final_vote()
        # Freeze exactly what would survive an unclean shutdown, then let the
        # original Studio stop normally without overwriting the frozen store.
        crash = Store(self.root.parent / "interrupted")
        crash.save(self.app.state)
        self.assertNotIn("CANDIDATE-ENTRY", crash.path(self.app.root).read_text("utf8"))
        await self.command("stop")
        await self.drain(error=True)
        self.assertTrue(final.completion.cancelled())
        self.assert_no_publication()
        self.app = Studio(self.events.put_nowait, crash, modules=self.engines)
        self.addAsyncCleanup(self.app.close)
        await self.app.command("setSources", {"sources": ["codex"]})
        await self.open(self.root)
        run = self.app.snapshot()["runs"][0]
        self.assertEqual((run["id"], run["status"]), (self.run_record["id"], "stopped"))
        self.assertEqual(run["approval"]["status"], "blocked")
        self.assertFalse(any(e["status"] in ("reviewing", "pending") for e in run["approval"]["edges"]))
        self.assertFalse(self.app.jobs)
        self.assert_no_publication()

    async def test_text_deliverables_and_reviews_follow_the_whole_tree_without_writes(self):
        # A parent may also contribute text. Only its own parent may vote on
        # that contribution, and every higher level sees the original words.
        await self.edit(self.parent, parent=self.reviewer)
        for intent in ("deliver", "review"):
            with self.subTest(intent=intent):
                tasks = [step("leaf", self.author), step("area", self.parent, "leaf")]
                if intent == "deliver":
                    tasks[0]["deliverable"] = "第一节正文"
                    tasks[1]["deliverable"] = "第二节正文"
                await self.begin([self.author, self.parent, self.reviewer], tasks, intent)
                first = "第一节原始内容 " + intent
                second = "第二节原始内容 " + intent
                (await self.turn(self.author)).finish(first)
                writer = await self.turn(self.parent)
                self.assertIn(first, writer.prompt)
                writer.finish(second)
                expected = {self.author: [first]}
                revisions = set()
                for ident in (self.parent, self.reviewer, self.king):
                    turn, data = await self.ballot(ident)
                    self.assertEqual(data["evidence"], expected)
                    revisions.add(data["revision"])
                    self.vote(turn, data)
                    expected[self.parent] = [second]
                await self.drain()
                self.assertEqual(len(revisions), 1)
                board = self.run_record["approval"]
                self.assertTrue(board["textOnly"])
                self.assertEqual((board["status"], board["checks"], board["files"]), ("approved", 3, []))
                self.assertTrue(all(e["status"] == "approved" and e["target"] != "folder"
                                    for e in board["edges"]))
                self.assertFalse(any(t["target"] == "folder" for t in self.app.state["transfers"]))
                finals = [m for m in self.app.state["messages"]
                          if m.get("run") == self.run_record["id"] and m["to"] == "user"]
                self.assertEqual([(m["from"], m["text"]) for m in finals], [(self.king, "主管统一交付")])
                self.assert_tree({})
                self.assertTrue(self.turns.empty())
