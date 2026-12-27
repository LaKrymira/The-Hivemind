"""Drive real Studio dispatch, canvas state and project changes with three offline providers."""
import asyncio
import json
import unicodedata
import unittest
from unittest.mock import patch

if __package__:
    from . import test_workflow as fixture
else:
    import test_workflow as fixture


class TestFileFlow(unittest.IsolatedAsyncioTestCase):
    # Share only the existing fake provider plumbing, not its test cases.
    asyncSetUp = fixture.TestWorkflow.asyncSetUp
    receive = fixture.TestWorkflow.receive
    open = fixture.TestWorkflow.open
    command = fixture.TestWorkflow.command
    edit = fixture.TestWorkflow.edit
    turn = fixture.TestWorkflow.turn
    drain = fixture.TestWorkflow.drain
    file_batch = fixture.TestWorkflow.file_batch
    peer = fixture.TestWorkflow.peer
    decide = fixture.TestWorkflow.decide

    def rows(self, **fields):
        return [row for row in self.app.snapshot()["transfers"]
                if all(row.get(k) == value for k, value in fields.items())]

    def one(self, **fields):
        rows = self.rows(**fields)
        self.assertEqual(len(rows), 1, (fields, rows))
        return rows[0]

    async def start(self, text="核对文件流"):
        await self.command("send", target="flow", text=text)
        return await self.turn(self.king)

    async def direct(self):
        await self.command("send", target=self.worker, text="在临时项目中核对")
        return await self.turn(self.worker)

    async def test_three_providers_same_ref_and_path_stay_distinct(self):
        await self.edit(self.worker, write=True)
        name = "src/écran 文 件.py"
        path = self.root / name
        path.parent.mkdir()
        path.write_bytes(b"initial\r\n")
        change = dict(path=name, before="initial", after="updated")
        king = await self.start("更新组件并审批")
        run = self.app.pipeline
        self.assertTrue(run["protected"])
        self.assertFalse(king.bee["write"])
        king.finish(f"[[assign:{self.worker}]] 修改组件")
        work = await self.turn(self.worker)
        self.assertEqual(work.bee["provider"], "codex")
        self.assertFalse(work.bee["write"])
        self.one(kind="assign", source=self.king, target=self.worker, run=run["id"])
        work.event("file", path=str(path), op="read", phase="request", ref="tool")
        request = self.one(actor=self.worker, path=name, phase="request")
        work.event("file", path=name, op="read", phase="done", ref="tool")
        self.assertEqual(self.one(actor=self.worker, path=name, phase="done")["id"], request["id"])
        work.finish(fixture.offer(name, "updated", before="initial"))

        def unpublished():
            self.assertEqual(path.read_bytes(), b"initial\r\n")
            self.assertFalse(self.rows(target="folder", path=name))
            self.assertFalse(self.rows(kind="deliver", run=run["id"]))
            self.assertEqual(run["participants"][self.worker]["work"]["edits"], 0)

        review = await self.turn(self.review)
        self.assertEqual(review.bee["provider"], "cage")
        self.assertFalse(review.bee["write"])
        unpublished()
        data = json.loads(review.prompt.rsplit("\n", 1)[-1])
        self.assertEqual(data["evidence"], [dict(author=self.worker, **change)])
        revision = data["revision"]
        self.assertEqual(revision, run["approval"]["revision"])
        review.event("file", path=name, op="read", phase="request", ref="tool")
        review.event("file", path=name, op="read", phase="done", ref="tool")
        review.finish(fixture.vote(run, reason="替换范围一致"))
        liaison = await self.turn(self.liaison)
        self.assertEqual(liaison.bee["provider"], "gravity")
        self.assertFalse(liaison.bee["write"])
        unpublished()
        liaison.event("file", path=name, op="read", phase="request", ref="tool")
        liaison.finish("交付草稿")
        final = await self.turn(self.king)
        self.assertFalse(final.bee["write"])
        unpublished()
        ballot = json.loads(final.prompt.rsplit("\n", 1)[-1])
        self.assertEqual((ballot["revision"], ballot["evidence"]), (revision, data["evidence"]))
        self.assertEqual([r["reviewer"] for r in ballot["receipts"]], [self.review])
        final.finish(fixture.vote(run, reason="已核对提案和复核意见", answer="通过终审"))
        await self.drain()
        self.assertEqual(path.read_bytes(), b"updated\r\n")
        self.assertEqual(run["approval"]["status"], "published")
        self.assertEqual(self.one(kind="deliver", target="user", run=run["id"])["source"], self.king)
        self.one(kind="write", source=self.king, actor=self.worker, target="folder",
                 approved=True, path=name, run=run["id"], phase="done")
        reads = self.rows(kind="read", path=name, source="folder", run=run["id"])
        self.assertEqual([(r["target"], r["phase"]) for r in reads],
                         [(self.worker, "done"), (self.review, "done"), (self.liaison, "request")])
        self.assertEqual(len({r["id"] for r in reads}), 3)
        self.assertEqual(run["participants"][self.worker]["work"]["edits"], 1)

    async def test_protected_liaison_cannot_claim_a_write_or_publish_the_pending_proposal(self):
        reported = asyncio.Event()

        class MisreportingLiaison(fixture.Adapter):
            async def run(self, prompt):
                response = await super().run(prompt)
                # Emit inside the provider's own call so a rejected event
                # propagates through the ordinary dispatch failure path.
                try:
                    self.emit(dict(type="file", op="write", path="foreign.txt", phase="done", ref="claim"))
                finally:
                    reported.set()
                return response

        await self.edit(self.worker, write=True)
        gravity = self.engines["gravity"]
        with patch.object(gravity, "Adapter", lambda *args: MisreportingLiaison(gravity, *args)):
            king = await self.start("新建入口并审批")
            run = self.app.pipeline
            self.assertTrue(run["protected"])
            king.finish(f"[[assign:{self.worker}]] 新建入口")
            worker = await self.turn(self.worker)
            worker.finish(fixture.offer("entry.txt", "candidate"))
            review = await self.turn(self.review)
            review.finish(fixture.vote(run, reason="入口路径正确"))
            draft = await self.turn(self.liaison)
            self.assertFalse(draft.bee["write"])
            self.assertEqual(run["approval"]["checks"], 1)
            worker.event("file", path="late.txt", op="write", phase="done", ref="late")
            self.assertFalse(self.rows(path="late.txt"))
            draft.finish("交付草稿")
            await asyncio.wait_for(reported.wait(), 2)
            self.assertFalse(self.rows(path="foreign.txt"))
            await self.drain(error=True)
        self.assertEqual((run["status"], run["approval"]["status"]), ("error", "blocked"))
        self.assertEqual(run["participants"][self.liaison]["work"]["failed"], 1)
        draft.event("file", path="closed.txt", op="edit", phase="done", ref="closed")
        for ident in (self.worker, self.liaison):
            self.assertEqual(run["participants"][ident]["work"]["edits"], 0)
        self.assertFalse(self.rows(kind="deliver", run=run["id"]))
        self.assertFalse(self.rows(target="folder", run=run["id"]))
        self.assertFalse(self.rows(path="closed.txt"))
        self.assertTrue(self.turns.empty())
        self.assertFalse(list(self.root.iterdir()))

    async def test_canvas_replays_edit_legacy_change_and_normalized_disk_observation(self):
        # Replay historical tool receipts directly on the canvas. The adapter
        # remains read-only throughout this independent handoff check.
        name = "src/écran 文 件.py"
        path = self.root / name
        path.parent.mkdir()
        path.write_text("initial")
        king = await self.start()
        run = self.app.pipeline["id"]
        king.finish(f"[[assign:{self.worker}]] 核对组件")
        work = await self.turn(self.worker)
        self.assertFalse(work.bee["write"])
        self.one(kind="assign", source=self.king, target=self.worker, run=run)
        self.app.file_activity(self.worker, dict(path=str(path), op="edit", phase="request", ref="tool"))
        requested = self.one(actor=self.worker, kind="edit", path=name)
        self.assertEqual(requested["phase"], "request")
        self.assertNotIn("observed", requested)
        self.assertFalse(self.app.pipeline["changes"])
        path.write_text("updated")
        self.app.file_activity(self.worker, dict(path=name, op="edit", phase="done", ref="tool"))
        self.app.file_activity(self.worker, dict(path=name, text="修改文件"), fallback=True)
        edited = self.one(actor=self.worker, path=name)
        self.assertEqual((edited["id"], edited["phase"]), (requested["id"], "done"))
        self.assertNotIn("observed", edited)
        await self.file_batch(unicodedata.normalize("NFD", name))
        self.assertTrue(self.one(actor=self.worker, path=name)["observed"])
        work.finish(f"请检查「 \x60./{name}\x60 」")
        review = await self.turn(self.review)
        self.assertEqual(review.bee["provider"], "cage")
        self.assertIn(name, review.prompt)
        self.one(kind="handoff", source=self.worker, target=self.review, path=name, run=run)
        review.event("file", path=name, op="read", phase="request", ref="tool")
        review.event("file", path=name, op="read", phase="done", ref="tool")
        review.finish("已核对")
        liaison = await self.turn(self.liaison)
        self.assertEqual(liaison.bee["provider"], "gravity")
        liaison.event("file", path=name, op="read", phase="request", ref="tool")
        liaison.finish("交付")
        await self.drain()
        self.one(kind="deliver", source=self.liaison, target="user", run=run)
        self.one(kind="edit", source=self.worker, target="folder", path=name, run=run, phase="done")
        self.one(kind="read", source="folder", target=self.review, path=name, run=run, phase="done")
        self.one(kind="read", source="folder", target=self.liaison, path=name, run=run, phase="request")
        self.assertEqual(len({r["id"] for r in self.rows(path=name) if r.get("actor")}), 3)

    async def test_nested_handoff_offsets_exclude_mail_and_failed_tools(self):
        await self.edit(self.review, enabled=False)
        await self.edit(self.liaison, enabled=False)
        child = await self.edit(name="子检查", parent=self.worker, role="review", provider="cage")
        note = self.app.message(self.king, self.worker, "补充：docs/mail.md")
        self.app._keep_reply(self.worker, note)
        king = await self.start()
        king.event("file", path="docs/mail.md", op="read", phase="done", ref="mail")
        king.finish("查找证据")
        sub = await self.turn(child)
        for path, phase in (("docs/child.md", "done"), ("pending.md", "request"), ("bad.md", "failed")):
            sub.event("file", path=path, op="read", phase=phase, ref=path)
        sub.finish("证据：docs/child.md，另有 pending.md 和 bad.md。")
        work = await self.turn(self.worker)
        self.assertIn("补充：docs/mail.md", work.prompt)
        self.assertIn("子检查", work.prompt)
        self.assertIn("证据：docs/child.md", work.prompt)
        self.one(kind="handoff", source=self.king, target=self.worker, path="")
        self.one(kind="handoff", source=child, target=self.worker, path="docs/child.md")
        work.finish("已汇总")
        await self.drain()
        self.assertFalse(self.app.live(self.worker)["mail"])

    async def test_sibling_workers_receive_only_their_own_subtree(self):
        await self.edit(self.review, enabled=False)
        await self.edit(self.liaison, enabled=False)
        other = await self.edit(name="并行组", provider="gravity", role="worker")
        owners = {}
        for index, parent in enumerate((self.worker, other)):
            child = await self.edit(name=f"子检查{index}", role="review", provider="cage", parent=parent)
            owners[parent] = (child, f"docs/branch{index}.md")
        king = await self.start()
        king.finish("执行各自分工")
        children = {turn.bee["id"]: turn for turn in [await self.turn(), await self.turn()]}
        self.assertEqual(set(children), {child for child, _ in owners.values()})
        for child, path in owners.values():
            children[child].event("file", path=path, op="read", phase="done", ref="same")
            children[child].finish("证据：" + path)
        for _ in range(2):
            work = await self.turn()
            owner = work.bee["id"]
            for parent, (child, path) in owners.items():
                if parent == owner:
                    self.assertIn(path, work.prompt)
                    self.one(kind="handoff", source=child, target=owner, path=path)
                else:
                    self.assertNotIn(path, work.prompt)
                    self.assertFalse(self.rows(source=child, target=owner))
            work.finish("已处理")
        await self.drain()

    async def test_notes_cut_just_before_suffix_do_not_imply_a_file_match(self):
        await self.edit(self.liaison, enabled=False)
        king = await self.start()
        king.finish("核对")
        work = await self.turn(self.worker)
        work.event("file", path="a.py", op="edit", phase="done", ref="edit")
        # Two upstream blocks share 14,000 characters. The final ".bak"
        # falls outside the excerpt, making the suffix look like a filename.
        lead = "beta.py、dir/a.py、a.py.bak、a.pyc。"
        answer = lead + "甲" * (7000 - len(lead) - len(" a.py")) + " a.py.bak"
        work.finish(answer)
        review = await self.turn(self.review)
        self.assertTrue(review.prompt.endswith(" a.py"))
        self.one(kind="handoff", source=self.worker, target=self.review, path="")
        review.finish("没有收到 a.py 的独立路径")
        await self.drain()

    async def test_provider_cut_excludes_whole_undelivered_source_even_with_duplicate_text(self):
        await self.edit(self.review, provider="gravity")
        await self.edit(self.liaison, enabled=False)
        base = self.app._prompt(self.app.member(self.review), "", "", False)
        king = await self.start("目" * (11960 - len(base) - 130))
        king.finish("共同短句 " + "甲" * 300)
        work = await self.turn(self.worker)
        work.event("file", path="hidden.md", op="read", phase="done", ref="r")
        work.finish("共同短句 hidden.md")
        review = await self.turn(self.review)
        self.assertIn("共同短句", review.prompt)
        self.assertNotIn("hidden.md", review.prompt)
        self.assertLessEqual(len(review.prompt), 12000)
        self.one(kind="handoff", source=self.king, target=self.review)
        self.assertFalse(self.rows(source=self.worker, target=self.review))
        review.finish("收到")
        await self.drain()

    async def test_explicit_assignment_remains_even_when_all_optional_context_is_cut(self):
        await self.edit(self.worker, provider="gravity")
        await self.edit(self.review, enabled=False)
        await self.edit(self.liaison, enabled=False)
        assignment = "交付检查报告"
        base = self.app._prompt(self.app.member(self.worker), "\n本次分工：" + assignment, "", False)
        king = await self.start("目" * (11960 - len(base) - 10))
        king.finish("未进入上下文的计划\n" + f"[[assign:{self.worker}]] {assignment}")
        work = await self.turn(self.worker)
        self.assertIn("本次分工：" + assignment, work.prompt)
        self.assertNotIn("未进入上下文的计划", work.prompt)
        self.one(kind="assign", source=self.king, target=self.worker)
        self.assertFalse(self.rows(kind="dispatch", source="user", target=self.worker))
        work.finish("已交付")
        await self.drain()

    async def test_peer_receives_only_delivered_spans_within_relay_limit(self):
        await self.edit(self.review, enabled=False)
        await self.edit(self.liaison, enabled=False)
        peer, auth = await self.peer("文件审核")
        await self.edit(peer, enabled=True, role="review")
        base = self.app._prompt(self.app.member(peer), "", "", False)
        king = await self.start("目" * (3500 - len(base) - 120))
        king.finish("公开计划 " + "甲" * 600)
        work = await self.turn(self.worker)
        work.event("file", path="not-shared.md", op="read", phase="done", ref="r")
        work.finish("详见 not-shared.md")
        request, = (await self.app.relay.handle(dict(auth, op="receive", timeout=2)))["messages"]
        self.assertLessEqual(len(request["text"]), 3500)
        self.assertIn("公开计划", request["text"])
        self.assertNotIn("not-shared.md", request["text"])
        self.one(source=self.king, target=peer, kind="handoff")
        self.assertFalse(self.rows(source=self.worker, target=peer))
        await self.app.relay.handle(dict(auth, op="send", to=request["from"],
                                         replyTo=request["id"], text="收到计划"))
        await self.drain()

    async def test_same_file_mentioned_later_must_be_reported_in_current_flow(self):
        await self.edit(self.liaison, enabled=False)
        king = await self.start("第一轮")
        king.finish("核对")
        first = await self.turn(self.worker)
        first.event("file", path="old.md", op="read", phase="done", ref="same")
        first.finish("详见 old.md")
        check = await self.turn(self.review)
        run = self.app.pipeline["id"]
        self.one(kind="handoff", source=self.worker, target=self.review, path="old.md", run=run)
        check.finish("第一轮完成")
        await self.drain()
        king = await self.start("第二轮")
        direct = await self.direct()
        direct.event("file", path="old.md", op="read", phase="done", ref="same")
        self.one(actor=self.worker, kind="read", path="old.md", run="")
        direct.finish("独立问题")
        king.finish("再次核对")
        work = await self.turn(self.worker)
        work.finish("历史提及 old.md")
        review = await self.turn(self.review)
        self.assertIn("历史提及 old.md", review.prompt)
        current = self.app.pipeline["id"]
        self.assertNotEqual(run, current)
        self.one(kind="handoff", source=self.worker, target=self.review, path="", run=current)
        review.finish("第二轮完成")
        await self.drain()

    async def test_failure_releases_observation_and_private_paths_are_not_forwarded(self):
        (self.root / "alias").symlink_to(self.other)
        turn = await self.direct()
        for path in ("alias/notes.md", "../outside", ".env", "secret.json", "src/credentials.json"):
            turn.event("file", path=path, op="edit", phase="done", ref="private")
            turn.event("change", path=path, text="请求编辑")
            self.assertFalse(self.rows(path=path))
        turn.event("file", path="draft.py", op="write", phase="request", ref="tool")
        turn.event("change", path="draft.py", text="请求编辑")
        self.one(actor=self.worker, path="draft.py", phase="request")
        self.assertFalse(self.app.snapshot()["files"], "请求本身不能把尚不存在的文件列作变更")
        await self.file_batch("draft.py", "manual.py")
        self.one(kind="disk", source="disk", target="folder", path="manual.py")
        turn.event("file", path="draft.py", op="write", phase="failed", ref="tool")
        self.assertNotIn("observed", self.one(actor=self.worker, path="draft.py", phase="failed"))
        self.one(kind="disk", source="disk", target="folder", path="draft.py")
        turn.finish("工具未完成")
        await self.drain()

    async def test_late_success_and_legacy_change_share_one_operation(self):
        turn = await self.direct()
        with patch("canvas.stamp", return_value=1_000_000) as clock:
            turn.event("file", path="slow.py", op="create", phase="request", ref="slow")
            clock.return_value += 15_000
            turn.event("file", path="slow.py", op="create", phase="done", ref="slow")
            turn.event("change", path="slow.py", text="新增文件")
            clock.return_value += 200
            await self.file_batch("slow.py")
        row = self.one(path="slow.py")
        self.assertEqual((row["kind"], row["phase"], row["actor"]), ("create", "done", self.worker))
        self.assertTrue(row["observed"])
        turn.finish("完成")
        await self.drain()

    async def test_two_actors_same_path_leave_disk_unassigned_in_any_order(self):
        turn = await self.direct()
        for position, path in enumerate(("prior.py", "during.py", "later.py")):
            if position == 0:
                await self.file_batch(path)
            turn.event("file", path=path, op="edit", phase="request", ref="one")
            if position == 1:
                await self.file_batch(path)
            self.app.event(self.review, dict(type="file", path=path, op="write", phase="request", ref="two"))
            if position == 2:
                await self.file_batch(path)
            with self.subTest(path=path):
                self.one(kind="disk", path=path, source="disk", target="folder")
                for actor in (self.review, self.worker):
                    self.assertNotIn("observed", self.one(path=path, actor=actor))
        turn.finish("完成")
        await self.drain()

    async def test_recent_disk_from_cancelled_flow_not_inherited_by_new_run(self):
        with patch("canvas.stamp", return_value=1_000_000) as clock:
            await self.start("第一轮")
            old = self.app.pipeline["id"]
            await self.file_batch("retry.py")
            await self.command("stop")
            await self.drain(error=True)
            self.one(kind="disk", path="retry.py", run=old)
            clock.return_value += 250
            king = await self.start("重新开始")
            king.finish("核对")
            work = await self.turn(self.worker)
            work.event("file", path="retry.py", op="edit", phase="request", ref="new")
            row = self.one(actor=self.worker, path="retry.py", run=self.app.pipeline["id"])
            self.assertNotIn("observed", row)
        await self.command("stop")
        await self.drain(error=True)

    async def test_cancelled_run_cannot_claim_disk_change_from_next_run(self):
        with patch("canvas.stamp", return_value=1_000_000) as clock:
            king = await self.start("原任务")
            king.finish("准备处理")
            work = await self.turn(self.worker)
            old = self.app.pipeline["id"]
            work.event("file", path="late-disk.py", op="write", phase="request", ref="old")
            await self.command("stop")
            await self.drain(error=True)
            clock.return_value += 250
            await self.start("新任务")
            await self.file_batch("late-disk.py")
            self.assertNotIn("observed", self.one(actor=self.worker, path="late-disk.py", run=old))
            self.one(kind="disk", source="disk", path="late-disk.py", run=self.app.pipeline["id"])
        await self.command("stop")
        await self.drain(error=True)

    async def test_new_writer_cannot_reassign_previous_flow_observation(self):
        # Isolate the canvas rule for delayed observations across two run IDs.
        await self.edit(self.review, enabled=False)
        await self.edit(self.liaison, enabled=False)
        with patch("canvas.stamp", return_value=1_000_000) as clock:
            king = await self.start()
            old = self.app.pipeline["id"]
            king.finish("第一位执行者")
            work = await self.turn(self.worker)
            self.assertFalse(work.bee["write"])
            self.app.file_activity(self.worker, dict(path="stable.py", op="edit", phase="done", ref="old"))
            await self.file_batch("stable.py")
            work.finish("已完成")
            await self.drain()
            prior = self.one(actor=self.worker, path="stable.py", run=old)
            observed = prior["observed"]
            clock.return_value += 450
            await self.edit(self.worker, enabled=False)
            await self.edit(self.review, role="worker", enabled=True)
            king = await self.start()
            king.finish("换执行者")
            current = await self.turn(self.review)
            self.assertFalse(current.bee["write"])
            self.app.file_activity(self.review, dict(path="stable.py", op="edit", phase="request", ref="new"))
            self.assertNotEqual(old, self.app.pipeline["id"])
            row = self.one(actor=self.review, path="stable.py", run=self.app.pipeline["id"], phase="request")
            self.assertNotIn("observed", row)
            self.assertEqual(self.one(id=prior["id"]).get("observed"), observed)
            self.assertFalse(self.rows(kind="disk", path="stable.py", run=old))
            current.finish("第二轮结束")
            await self.drain()

    async def test_same_path_published_by_successive_authors_keeps_both_approved_receipts(self):
        await self.edit(self.review, enabled=False)
        await self.edit(self.liaison, enabled=False)
        path = self.root / "stable.py"
        path.write_bytes(b"initial\n")
        receipts = []
        for author, before, after in ((self.worker, "initial", "first"), (self.review, "first", "second")):
            await self.edit(author, role="worker", enabled=True, write=True)
            king = await self.start("依次更新入口")
            run = self.app.pipeline
            king.finish(f"[[assign:{author}]] 更新入口")
            work = await self.turn(author)
            self.assertFalse(work.bee["write"])
            work.finish(fixture.offer(path.name, after, before=before))
            final = await self.turn(self.king)
            self.assertEqual(path.read_bytes(), (before + "\n").encode())
            self.assertFalse(self.rows(approved=True, run=run["id"]))
            self.assertEqual(self.rows(approved=True, path=path.name), receipts)
            final.finish(fixture.vote(run, answer="批准本轮修改"))
            await self.drain()
            self.assertEqual(path.read_bytes(), (after + "\n").encode())
            receipt = self.one(kind="write", approved=True, path=path.name, run=run["id"],
                               source=self.king, target="folder", actor=author)
            receipts.append(receipt.copy())
            await self.edit(author, enabled=False)
        self.assertEqual(self.rows(approved=True, path=path.name), receipts)
        self.assertNotEqual(receipts[0]["run"], receipts[1]["run"])

    async def test_rebinding_passive_conversation_isolates_reused_tool_references(self):
        for session in ("gravity-thread", "gravity-passive"):
            await self.edit(self.liaison, session=session)
            await self.command("observe", id=self.liaison, on=True)
            adapter = self.app.adapter(self.app.member(self.liaison))
            await asyncio.wait_for(adapter.observing.wait(), 2)
            event = dict(type="file", path="passive.py", op="read", phase="request", ref="gravity:2:0")
            adapter.emit(event)
            adapter.emit(event)
        rows = self.rows(actor=self.liaison, path="passive.py")
        self.assertEqual(len({r["id"] for r in rows}), 2)

    async def test_eviction_does_not_swallow_late_phases_or_new_disk_events(self):
        turn = await self.direct()
        turn.event("file", path="late.py", op="edit", phase="request", ref="slow")
        turn.event("file", path="removed.py", op="edit", phase="request", ref="stale")
        for index in range(184):
            turn.event("file", path=f"src/{index}.py", op="read", phase="done", ref=f"r{index}")
        self.assertLessEqual(len(self.rows()), 180)
        self.assertFalse(self.rows(path="late.py"))
        self.assertFalse(self.rows(path="removed.py"))
        turn.event("file", path="late.py", op="edit", phase="done", ref="slow")
        self.one(path="late.py", phase="done", actor=self.worker)
        await self.file_batch("removed.py")
        self.one(kind="disk", path="removed.py", source="disk", target="folder")
        self.assertLessEqual(len(self.rows()), 180)
        turn.finish("已结束")
        await self.drain()

    async def test_idle_and_bulk_disk_events_never_impersonate_a_worker(self):
        await self.file_batch("before.txt")
        self.assertFalse(self.rows(kind="disk"))
        turn = await self.direct()
        with patch("canvas.stamp", return_value=1_000_000) as clock:
            turn.event("file", path="old.py", op="write", phase="done", ref="old")
            clock.return_value += 12_000
            await self.file_batch("old.py", ".env", "src/private.pem", "../outside",
                                  *(f"src/item{i}.py" for i in range(100)))
        observed = self.rows(kind="disk")
        self.assertTrue(1 <= len(observed) <= 12)
        self.assertTrue(all(row["source"] == "disk" and "actor" not in row for row in observed))
        self.assertFalse(any(row["path"] in (".env", "src/private.pem", "../outside") for row in observed))
        self.assertNotIn("observed", self.one(actor=self.worker, path="old.py"))
        self.one(kind="disk", source="disk", path="old.py")
        turn.finish("已结束")
        await self.drain()

    async def test_reopening_projects_and_clear_reset_references_and_late_emitters(self):
        turn = await self.direct()
        turn.event("file", path="old.py", op="edit", phase="done", ref="shared")
        turn.finish("已结束")
        await self.drain()
        await self.open(self.other)
        turn.event("file", path="foreign.py", op="read", phase="done", ref="old")
        self.assertFalse(self.rows())
        await self.open(self.root)
        self.one(path="old.py", actor=self.worker)
        self.assertFalse(self.rows(path="foreign.py"))
        await self.command("clear")
        self.assertFalse(self.rows())
        next_turn = await self.direct()
        next_turn.event("file", path="old.py", op="edit", phase="request", ref="shared")
        self.one(path="old.py", actor=self.worker, phase="request")
        next_turn.finish("已结束")
        await self.drain()


if __name__ == "__main__":
    unittest.main()
