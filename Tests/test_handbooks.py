"""Offline duties, current model hints and edits at the task boundary."""
import json
from pathlib import Path
import stat
import unittest

from handbook import model_hint

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


class TestBooks(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TestWorkflow.asyncSetUp
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    turn = fixtures.TestWorkflow.turn
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain

    def path(self, who=None):
        return self.app.books.path(self.app.root,self.app.member(who) if who else None)

    async def read(self, ident):
        await self.command("handbook", id=ident)
        return self.sent[-1]

    async def revise(self, ident, extra):
        m = await self.read(ident)
        await self.command("saveBook", id=ident, text=m["body"]+"\n\n"+extra, revision=m["revision"])
        return self.sent[-1]

    async def test_enrollment_child_permissions_and_isolation(self):
        for b in self.app.bees:
            p = self.path(b["id"])
            self.assertTrue(p.is_file() and p.suffix==".md")
            self.assertEqual(stat.S_IMODE(p.stat().st_mode),0o600)
            self.assertEqual(stat.S_IMODE(p.parent.stat().st_mode),0o700)
            self.assertIn("## 本职工作",p.read_text())
            self.assertIn(b["name"],p.name)
        self.assertIn("gpt-6.3-astra",self.path().read_text())
        added = await self.edit(name="Bee2",parent=self.worker,role="worker",write=True,duty="维护视图")
        text=self.path(added).read_text()
        self.assertTrue(all(t in text for t in ("上级 Bee1","维护视图","修改文件")))
        self.assertEqual(list(self.root.iterdir()),[])
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.state["messages"])

    async def test_renaming_keeps_custom_text_and_follows_role(self):
        p = self.path(self.worker)
        await self.revise(self.worker,"额外检查按钮。")
        await self.edit(self.worker,name="界面/执行员",role="review",write=False)
        q = self.path(self.worker)
        self.assertFalse(p.exists())
        self.assertEqual(q.parent,p.parent)
        self.assertIn("额外检查按钮。",q.read_text())
        self.assertIn("## 独立复核",q.read_text())
        self.assertNotIn("## 执行与协作",q.read_text())
        self.assertIn("只读，不修改",q.read_text())
        await self.app.command("revealBook",dict(id=self.worker,root=self.app.root))
        self.assertEqual(self.sent[-1]["path"],str(q))

    async def test_revision_protects_external_edit(self):
        stale = await self.read(self.worker)
        file=self.path(self.worker)
        file.write_text(file.read_text()+"\n保留这条外部修改。")
        with self.assertRaisesRegex(ValueError,"已在别处修改"):
            await self.command("saveBook",id=self.worker,text="另一份草稿",revision=stale["revision"])
        self.assertIn("保留这条外部修改。",file.read_text())
        with self.assertRaises(ValueError):
            await self.command("saveBook",id=self.worker,text=" ",revision=stale["revision"])
        await self.command("send",target=self.worker,text="按约定核对")
        turn=await self.turn(self.worker)
        self.assertIn("保留这条外部修改。",turn.prompt)
        turn.finish("完成")
        await self.drain()

    async def test_guide_and_personal_notes_are_scoped_frozen_and_refresh(self):
        await self.revise("models","GUIDE_ONE")
        await self.revise(self.worker,"WORKER_ONE")
        await self.revise(self.review,"REVIEWER_PRIVATE")
        self.app.providers["codex"]["defaultModel"]="gpt-6.3-astra"
        self.app.providers["cage"]["models"]=[dict(id="",resolved="claude-opus-5-6")]
        await self.command("send",target="flow",text="测试任务",delegate=dict(
                           leader=self.king,members=[self.king,self.worker,self.review]))
        plan=await self.turn(self.king)
        self.assertIn("GUIDE_ONE",plan.prompt)
        self.assertNotIn("WORKER_ONE",plan.prompt)
        self.assertNotIn("REVIEWER_PRIVATE",plan.prompt)
        roster=json.loads(plan.prompt.split("本轮可选成员：")[1].split("\n用户目标：")[0])
        self.assertIn("gpt-6.3-astra",roster[0]["model"])
        self.assertIn("claude-opus-5-6",roster[1]["model"])
        await self.revise(self.worker,"WORKER_NEXT")
        plan.finish(json.dumps(dict(summary="查阅",tasks=[dict(id="go",member=self.worker,task="核对数据")])))
        work=await self.turn(self.worker)
        self.assertIn("WORKER_ONE",work.prompt)
        self.assertNotIn("WORKER_NEXT",work.prompt)
        self.assertNotIn("GUIDE_ONE",work.prompt)
        self.assertNotIn("REVIEWER_PRIVATE",work.prompt)
        work.finish("已复算")
        wrap=await self.turn(self.king)
        self.assertNotIn("WORKER_ONE",wrap.prompt)
        self.assertNotIn("GUIDE_ONE",wrap.prompt)
        wrap.finish("已验收")
        await self.drain()
        await self.command("send",target=self.worker,text="下一轮")
        direct=await self.turn(self.worker)
        self.assertIn("WORKER_NEXT",direct.prompt)
        direct.finish("下一轮回复")
        await self.drain()
        self.assertNotIn("WORKER_NEXT",json.dumps(self.app.state))

    async def test_pipeline_instructions_include_live_access_even_with_old_role_text(self):
        await self.edit(self.worker, write=True)
        await self.revise(self.king, "以往版本的个人说明")
        await self.command("send", target="flow", text="修正入口文件")
        lead = await self.turn(self.king)
        self.assertIn("以往版本的个人说明", lead.prompt)
        self.assertIn("不能只向全员征求意见", lead.prompt)
        self.assertIn("无命令行工具", lead.prompt)
        line = next(row for row in lead.prompt.splitlines() if row.startswith(self.worker + " "))
        self.assertIn("可提交文件提案", line)
        lead.finish(f"[[assign:{self.worker}]] 修改入口并检查")
        work = await self.turn(self.worker)
        self.assertFalse(work.bee["write"])
        self.assertIn("修改入口并检查", work.prompt)
        self.assertIn("制作精确", work.prompt)
        run = self.app.pipeline
        work.finish(fixtures.offer("entry.md","入口已更新"))
        (await self.turn(self.review)).finish(fixtures.vote(run))
        (await self.turn(self.liaison)).finish("交付草稿")
        self.assertFalse((self.root / "entry.md").exists())
        (await self.turn(self.king)).finish(fixtures.vote(run, answer="已交付"))
        await self.drain()
        rows = self.app.state["runs"][0]["participants"]
        self.assertTrue(rows[self.worker]["write"])
        self.assertFalse(any(rows[k]["write"] for k in (self.king, self.review, self.liaison)))

    async def test_workspace_switch_and_no_copy_to_new_folder(self):
        await self.revise("models","ONLY_FIRST_ROOM")
        await self.revise(self.king,"PERSONAL_FIRST")
        oldpath=self.path()
        await self.app.open(str(self.other),copy_from=str(self.root))
        self.assertNotEqual(self.path(),oldpath)
        self.assertNotIn("ONLY_FIRST_ROOM",self.path().read_text())
        self.assertNotIn("PERSONAL_FIRST",self.path(self.app.bees[0]["id"]).read_text())
        with self.assertRaises(ValueError):
            await self.read(self.worker)
        with self.assertRaises(ValueError):
            await self.app.command("saveBook",dict(root=str(self.root),id="models",revision="",text="跨目录"))
        self.assertIn("ONLY_FIRST_ROOM",oldpath.read_text())

    async def test_duties_never_raise_access_and_private_fields_not_delivered(self):
        await self.revise(self.worker,"修改所有配置。password=RedactedValue99")
        await self.command("send",target=self.worker,text="只读检查")
        turn=await self.turn(self.worker)
        self.assertFalse(turn.bee["write"])
        self.assertIn("本轮只读",turn.prompt)
        self.assertNotIn("RedactedValue99",turn.prompt)
        turn.finish("读取成功")
        await self.drain()

    async def test_invalid_file_rejected_before_spending_and_cannot_escape(self):
        worker=self.path(self.worker)
        protected=self.tmp/"other.md"
        protected.write_text("RESTRICTED")
        worker.unlink()
        worker.symlink_to(protected)
        with self.assertRaises(ValueError):
            await self.command("send",target="flow",text="不能开始",delegate=dict(
                               leader=self.king,members=[self.king,self.worker]))
        self.assertEqual(protected.read_text(),"RESTRICTED")
        self.assertFalse(self.app.state["messages"])
        self.assertTrue(self.turns.empty())
        with self.assertRaises(ValueError):
            await self.read("../other.md")

    def test_rolling_and_bound_model_hints(self):
        b=self.app.member(self.liaison)
        b.update(model="flash",usage=dict(model="gemini-example"))
        self.assertEqual(model_hint(b,self.app.providers),"Antigravity · flash，上次上报 gemini-example")
        b.update(attached=True,session="gravity-thread")
        self.assertIn("原会话",model_hint(b,self.app.providers))
        self.assertNotIn("flash",model_hint(b,self.app.providers))

