"""Reviewer opt-in handbook tests. All projects and providers are isolated fixtures."""
from copy import deepcopy
from pathlib import Path
from unittest import IsolatedAsyncioTestCase, mock

import handbook

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


class TestNoviceReview(IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TestWorkflow.asyncSetUp
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    edit = fixtures.TestWorkflow.edit
    turn = fixtures.TestWorkflow.turn
    drain = fixtures.TestWorkflow.drain

    async def book(self, ident):
        await self.command("handbook", id=ident)
        packet = self.sent[-1]
        self.assertEqual((packet["type"], packet["id"]), ("handbook", ident))
        self.assertNotIn("path", packet)
        return packet

    async def test_only_the_reviewer_editor_receives_the_optional_rubric(self):
        books = self.app.books
        reviewer = self.app.member(self.review)
        path = books.path(self.app.root, reviewer)
        original = path.read_bytes()
        before = deepcopy(self.app.bees)
        for ident in (self.king, self.worker, self.liaison, "models"):
            self.assertNotIn("noviceTemplate", await self.book(ident))
        packet = await self.book(self.review)
        template = packet["noviceTemplate"]
        self.assertEqual(packet["body"], books.defaults["review"])
        self.assertNotIn("新手体验评审", packet["body"])
        self.assertLessEqual(len(packet["body"] + "\n\n" + template), packet["limit"])
        self.assertEqual([line.split("　", 1)[0][2:] for line in template.splitlines() if line.startswith("- ")],
                         ["接入和选项目", "读懂状态和自救", "首次跨端分工", "权限理解与可撤销", "进度与结果"])
        for item in ("每项 20 分", "5 分", "3 分", "0 分", "≥90/100", "无阻断", "无隐式扩权", "证据位置", "最小改法", "未验证"):
            self.assertIn(item, template)
        self.assertNotIn("noviceTemplate", repr(self.app.snapshot()))
        self.assertNotIn("新手体验评审", repr(self.app.state))
        self.assertEqual(path.read_bytes(), original)
        self.assertEqual(self.app.bees, before)
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.state["messages"])

    async def test_enrollment_and_prompts_do_not_read_the_add_on(self):
        # There is no template I/O on a normal task, even for a Reviewer.
        with mock.patch.object(handbook, "TEMPLATES", self.tmp / "absent"):
            self.assertNotIn("noviceTemplate", await self.book(self.review))
        with mock.patch.object(Path, "read_text", side_effect=AssertionError("unexpected template read")):
            self.app.books.sync(self.app.root, self.app.bees)
            text = self.app.books.role(self.app.root, self.app.bees, self.app.member(self.review))
        self.assertNotIn("新手体验评审", text)
        self.assertTrue(self.turns.empty())

    async def test_explicit_save_is_scoped_to_one_member_and_project(self):
        second = await self.edit(name="Reviewer2", role="review", write=False)
        member = self.app.member(self.review)
        before = deepcopy(self.app.bees)
        initial = await self.book(self.review)
        custom = initial["body"] + "\n\n## 本项目\n\n保留我的自定义检查。"
        await self.command("saveBook", id=self.review, revision=initial["revision"], text=custom)
        saved = await self.book(self.review)
        self.assertEqual(saved["body"], custom)
        preview = custom + "\n\n" + saved["noviceTemplate"]
        self.assertNotIn("新手体验评审", self.app.books.role(self.app.root, self.app.bees, member))
        with self.assertRaisesRegex(ValueError, "已在别处修改"):
            await self.command("saveBook", id=self.review, revision=initial["revision"], text=preview)
        with self.assertRaisesRegex(ValueError, "正文限"):
            await self.command("saveBook", id=self.review, revision=saved["revision"],
                               text=preview + "字" * saved["limit"])
        self.assertEqual((await self.book(self.review))["body"], custom)
        await self.command("saveBook", id=self.review, revision=saved["revision"], text=preview)
        self.assertTrue(self.sent[-1]["saved"])
        self.assertEqual((await self.book(self.review))["body"], preview)
        self.assertNotIn("新手体验评审", (await self.book(second))["body"])
        self.assertEqual(self.app.bees, before)
        self.assertTrue(self.turns.empty())
        await self.command("send", target=self.review, text="检查新手引导")
        task = await self.turn(self.review)
        self.assertEqual(task.prompt.count("## 新手体验评审"), 1)
        self.assertIn("保留我的自定义检查", task.prompt)
        self.assertFalse(task.bee["write"])
        task.finish("缺少操作记录，无法验证。")
        await self.drain()
        await self.app.open(str(self.other), copy_from=str(self.root))
        copied = next(b for b in self.app.bees if b["role"] == "review")
        self.assertNotIn("新手体验评审", (await self.book(copied["id"]))["body"])
        self.assertFalse(list(self.root.iterdir()) or list(self.other.iterdir()))
