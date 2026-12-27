"""User-facing retention controls, complete deliveries and recovery after interruptions."""
from copy import deepcopy
import json
import unittest
from unittest.mock import patch

from common import Store

if __package__:
    from . import test_workflow as fixtures
    from .test_automatic import proposal, step
else:
    import test_workflow as fixtures
    from test_automatic import proposal, step


class History(unittest.IsolatedAsyncioTestCase):
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    turn = fixtures.TestWorkflow.turn
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain

    async def asyncSetUp(self):
        await fixtures.TestWorkflow.asyncSetUp(self)
        self.app.preferences.update(supervisorOnly=True, trimInternal=True)

    async def dispatch(self, follow="", *, edit=False):
        if edit:
            await self.edit(self.worker, write=True)
        plan = dict(leader=self.king, members=[self.king, self.worker, self.review],
                    teamwork="shared", intent="edit" if edit else "deliver", follow=follow)
        await self.command("send", text="新目标" if follow else "原始目标", target="flow", delegate=plan)
        run = self.app.pipeline
        supervisor = await self.turn(self.king)
        if follow:
            self.assertIn("原始目标", supervisor.prompt)
            self.assertIn("最终交付", supervisor.prompt)
        supervisor.finish(proposal(step("make", self.worker) | dict(deliverable="界面原型"),
                                   step("audit", self.review,"make"), intent=plan["intent"]))
        worker = await self.turn(self.worker)
        worker.event("child", id="fixture-child", status="done", text="子任务临时文本")
        worker.finish("仅供内部核验" + "甲乙丙" * 1100)
        audit = await self.turn(self.review)
        self.assertIn("仅供内部核验", audit.prompt)
        audit.finish("内部复核通过")
        return run, await self.turn(self.king)

    async def preview(self):
        await self.command("historyPreview")
        self.assertEqual(self.sent[-1]["type"], "historyPreview")
        return self.sent[-1]

    async def test_success_has_one_exchange_keeps_evidence_and_can_follow(self):
        run, wrap = await self.dispatch()
        self.assertIn("内部复核通过", wrap.prompt)
        self.assertIn("仅供内部核验", wrap.prompt)
        wrap.finish("最终交付")
        await self.drain()
        self.app.save()
        restored = self.store.load(self.app.root)
        self.assertEqual([m["text"] for m in restored["messages"]], ["原始目标","最终交付"])
        self.assertTrue(run["compacted"])
        self.assertEqual(run["retiredMessages"], 2)
        self.assertEqual(run["participants"][self.review]["work"]["returned"], 1)
        self.assertEqual(restored["children"][0]["status"], "done")
        self.assertEqual(run["steps"][0]["deliverable"], "界面原型")
        self.assertTrue(any(t["kind"] == "handoff" for t in restored["transfers"]))
        for text in ("仅供内部核验", "子任务临时文本", "内部复核通过"):
            self.assertNotIn(text, json.dumps(self.app.snapshot(), ensure_ascii=False))
            self.assertNotIn(text, self.store.path(self.app.root).read_text())
        another, final = await self.dispatch(run["id"])
        final.finish("第二次交付")
        await self.drain()
        self.assertEqual(another["thread"], run["thread"])
        self.assertEqual((await self.preview())["messages"], 0)

    async def test_opt_out_preview_cancel_stale_storage_failure_and_confirm(self):
        self.app.preferences["trimInternal"] = False
        run, wrap = await self.dispatch()
        with self.assertRaises(ValueError):
            await self.preview()
        wrap.finish("最终交付")
        await self.drain()
        self.app.save()
        before = self.store.path(self.app.root).read_bytes()
        original = deepcopy(self.app.state)
        info = await self.preview()
        self.assertEqual((info["messages"],info["runs"]), (2,1))
        self.assertGreater(info["bytes"], 9000)
        self.assertEqual(original,self.app.state)
        self.assertNotIn("仅供内部核验", str(info))
        self.app.message("user",self.king,"不属于派工的补充")
        with self.assertRaisesRegex(ValueError,"重新预览"):
            await self.command("trimHistory",revision=info["revision"])
        next_info = await self.preview()
        with self.assertRaises(ValueError):
            await self.command("trimHistory",root=str(self.other),revision=next_info["revision"])
        with patch.object(Store,'save', side_effect=OSError("disk full")), self.assertRaises(OSError):
            await self.command("trimHistory",revision=next_info["revision"])
        self.assertFalse(run.get("compacted"))
        self.assertEqual(self.store.path(self.app.root).read_bytes(), before)
        self.app.save()
        previous = self.store.path(self.app.root).stat().st_size
        await self.command("trimHistory",revision=next_info["revision"])
        self.assertEqual(previous-self.store.path(self.app.root).stat().st_size, next_info["bytes"])
        self.assertEqual([m["text"] for m in self.store.load(self.app.root)["messages"]],
                         ["原始目标","最终交付","不属于派工的补充"])
        self.assertNotIn("仅供内部核验", self.store.path(self.app.root).read_text())
        self.assertNotIn("子任务临时文本", self.store.path(self.app.root).read_text())
        self.assertNotIn("仅供内部核验", json.dumps(self.app.snapshot(), ensure_ascii=False))
        self.assertEqual((await self.preview())["messages"],0)
        with self.assertRaisesRegex(ValueError,"重新预览"):
            await self.command("trimHistory",revision=next_info["revision"])

    async def test_no_loss_on_unverified_edits_or_failure_or_stopped(self):
        for why in ("unverified", "error", "stopped"):
            run, wrap = await self.dispatch()
            if why == "unverified":
                # Unverified legacy edits must be preserved, even if a final
                # answer was recorded before versioned approval was introduced.
                run.update(verification="unverified", intent="edit")
            if why == "error":
                wrap.reject("断线")
            elif why == "stopped":
                await self.app.stop()
            else:
                wrap.finish("声称完成")
            await self.drain(error=why=="error")
            self.assertFalse(run.get("compacted"))
            self.assertEqual(run.get("verification",run["status"]),why)
            self.assertTrue(any(m["text"].startswith("仅供内部核验") and m.get("run")==run["id"]
                                for m in self.app.state["messages"]))
        self.assertEqual((await self.preview())["messages"],0)

    async def test_pending_mail_survives_rotation_and_consumed_local_pairs_retire(self):
        await self.command("trust",on=True)
        self.app.route(self.king,self.worker,"内部问题")
        (await self.turn(self.worker)).finish("待回传答复")
        await self.drain()
        for i in range(190):
            self.app.message("user", self.king, "问" * 1200 + str(i))
        self.app.save()
        messages = self.store.load(self.app.root)["messages"]
        self.assertTrue(any(m.get("pending") and m["text"]=="待回传答复" for m in messages))
        self.assertTrue(any(m["text"]=="内部问题" for m in messages))
        self.assertEqual((await self.preview())["messages"],0)
        await self.command("send",target=self.king,text="请汇总")
        turn=await self.turn(self.king)
        self.assertIn("待回传答复",turn.prompt)
        turn.finish("已核实")
        await self.drain()
        self.assertEqual(self.app.snapshot()["bees"][0]["replies"],0)
        self.assertFalse(any(m["text"] in ("内部问题","待回传答复") for m in self.app.state["messages"]))

    async def test_long_partial_replies_references_and_queues_protect_internal_mail(self):
        app = self.app
        for why in ("long","parent","queue","passive"):
            a=app.message(self.king,self.worker,"问题",delivery="已回复")
            b=app.message(self.worker,self.king,"回复"* (1300 if why=="long" else 1),replyTo=a["id"],
                          delivery="已回传",passive=why=="passive")
            if why=="parent":
                app.message(self.king,"user","回复依赖上一条",replyTo=b["id"])
            if why=="queue":
                app.state["peers"]["fixture"]={"queue":[dict(id=b["id"],read=False,awaiting=True)]}
        self.assertEqual((await self.preview())["messages"],0)

    async def test_sixteen_outputs_do_not_evict_the_existing_exchange(self):
        app=self.app
        original=app.message("user",self.king,"不应被长交接挤掉")
        members=[self.worker]+[await self.edit(name=f"Bee{i}",role="worker",provider="codex") for i in range(2,17)]
        await self.command("send",target="flow",text="并行整理",delegate=dict(
            leader=self.king,members=[self.king,*members],teamwork="shared",intent="deliver"))
        (await self.turn(self.king)).finish(proposal(*[
            step(f"t{i}",m)|dict(deliverable=f"章节{i}") for i,m in enumerate(members)],intent="deliver"))
        for i in range(16):
            (await self.turn()).finish(f"结果{i}。" + "测" * 18000)
        wrap=await self.turn(self.king)
        self.assertIn("结果15。",wrap.prompt)
        wrap.finish("总稿")
        await self.drain()
        self.assertEqual(app.state["runs"][0]["retiredMessages"],16)
        self.assertEqual([m["text"] for m in app.state["messages"]],[original["text"],"并行整理","总稿"])
        app.save()
        self.assertLess(self.store.path(app.root).stat().st_size,100000)
