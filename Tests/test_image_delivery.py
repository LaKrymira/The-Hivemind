"""Exercise image dispatch at the same offline boundary as the desktop bridge."""
import unittest
from unittest.mock import patch
from common import clean

if __package__:
    from . import test_attachments as pictures, test_workflow as fixtures, test_automatic as auto, test_cage as cli
else:
    import test_attachments as pictures, test_workflow as fixtures, test_automatic as auto, test_cage as cli

PNG = pictures.image(pictures.png(32, 20))
JPEG = pictures.image(pictures.JPEG, "image/jpeg")


class Retention(unittest.TestCase):
    def test_echoed_image_uris_are_removed_from_public_replies(self):
        text = "附件 data:image/png;base64," + PNG["data"] + " 结果"
        self.assertEqual(clean(text), "附件 [已隐藏图片数据] 结果")
        self.assertNotIn(PNG["data"][:16], clean(text, 51))
        self.assertEqual(clean("example.png"), "example.png")


class CageDelivery(cli.LocalCageFixture, unittest.IsolatedAsyncioTestCase):
    async def test_base64_on_stdin_never_in_argv_events_or_workspace(self):
        stub=self.cli.read_text().replace("assert content not in args", """
    if isinstance(content,list):
        assert [b['type'] for b in content]==['image','image','text']
        assert [b['source']['media_type'] for b in content[:2]]==['image/png','image/jpeg']
        assert all(b['source']['type']=='base64' and b['source']['data'] not in str(args) for b in content[:2])
        assert content[-1]['text']=='look'
        content='saw images'
    assert content not in args""")
        self.cli.write_text(stub)
        service=self.adapter(ephemeral=True)
        self.assertEqual(await service.run("look",images=(PNG,JPEG)), "success saw images")
        self.assertEqual(await service.run("next"), "success next")
        self.assertNotIn(PNG["data"],str(self.events))
        self.assertFalse(list(self.work.iterdir()))
        self.assertFalse(list(self.data.iterdir()))


class ImageTasks(unittest.IsolatedAsyncioTestCase):
    receive=fixtures.TestWorkflow.receive
    open=fixtures.TestWorkflow.open
    edit=fixtures.TestWorkflow.edit
    turn=fixtures.TestWorkflow.turn
    drain=fixtures.TestWorkflow.drain

    async def command(self, op, **params):
        if op=="send" and params.get("images") and "imageRecipient" not in params:
            ident=params["target"]
            if ident=="flow":
                request=params.get("delegate") or {}
                ident=next((i for i in request.get("members",()) if self.app.member(i)["role"]=="router"),
                           request.get("leader", self.king))
            params["imageRecipient"]={k:self.app.member(ident)[k] for k in ("id","provider","model")}
        await fixtures.TestWorkflow.command(self,op,**params)

    async def asyncSetUp(self):
        await fixtures.TestWorkflow.asyncSetUp(self)
        original=fixtures.Adapter.run
        self.calls=[]
        async def capture(instance,prompt,*,images=()):
            self.calls.append((instance.bee["id"],images))
            return await original(instance,prompt)
        self.enterContext(patch.object(fixtures.Adapter,"run",capture))

    def assert_private(self):
        self.app.save()
        for doc in (self.sent,self.app.snapshot(),self.app.state):
            self.assertNotIn(PNG["data"],str(doc))
        for f in self.tmp.rglob("*"):
            if f.is_file():
                self.assertNotIn(PNG["data"].encode(),f.read_bytes())
        self.assertFalse(list(self.root.iterdir()))

    async def test_direct_once_then_text_and_no_silent_steering(self):
        await self.command("send",target=self.review,text="检查",images=[PNG],token="photo")
        turn=await self.turn(self.review)
        self.assertEqual(self.calls,[(self.review,(PNG,))])
        self.assertNotIn(PNG["data"],turn.prompt)
        self.assertTrue(any(p.get("token")=="photo" and p["type"]=="submitted" for p in self.sent))
        turn.adapter.steering=True
        with self.assertRaisesRegex(ValueError,"本轮|图片"):
            await self.command("send",target=self.review,text="不能漏图",interrupt=True,images=[PNG])
        self.assertFalse(turn.adapter.steers)
        turn.finish("处理完毕")
        await self.drain()
        await self.command("send",target=self.review,text="继续")
        (await self.turn(self.review)).finish("处理完毕")
        await self.drain()
        self.assertEqual(self.calls[-1],(self.review,()))
        self.assertEqual(self.app.state["messages"][0].get("imageCount"),1)
        self.assert_private()

    async def test_auto_only_the_planner_sees_images(self):
        await self.command("send",target="flow",text="以图为准",images=[PNG],
                           delegate=dict(leader=self.king,members=[self.king,self.worker]))
        plan=await self.turn(self.king)
        self.assertIn("图片",plan.prompt)
        plan.finish(auto.proposal(auto.step("t1",self.worker)))
        (await self.turn(self.worker)).finish("已核对")
        (await self.turn(self.king)).finish("已汇总")
        await self.drain()
        self.assertEqual(self.calls,[(self.king,(PNG,)),(self.worker,()),(self.king,())])
        self.assert_private()

    async def test_router_sees_pixels_and_supervisor_receives_text(self):
        await self.edit(self.review,role="router",write=False,parent="")
        await self.command("send",target="flow",text="查看附图",images=[PNG],
                           delegate=dict(leader=self.king,members=[self.king,self.worker,self.review]))
        plan=await self.turn(self.review)
        self.assertIn("图片",plan.prompt)
        plan.finish(auto.proposal(auto.step("job",self.worker)|dict(deliverable="核对结果"),intent="deliver"))
        (await self.turn(self.worker)).finish("已核对")
        (await self.turn(self.king)).finish("已汇总")
        await self.drain()
        self.assertEqual(self.calls,[(self.review,(PNG,)),(self.worker,()),(self.king,())])
        self.assert_private()

    async def test_pipeline_only_initial_supervisor_gets_pixels(self):
        self.app.preferences["supervisorOnly"]=True
        await self.command("send",target="flow",text="说明图中内容",images=[PNG])
        (await self.turn(self.king)).finish("[[readonly]]\n[[assign:"+self.worker+"]] 核对")
        (await self.turn(self.worker)).finish("结果")
        (await self.turn(self.review)).finish("核对")
        (await self.turn(self.liaison)).finish("草拟")
        (await self.turn(self.king)).finish("交付")
        await self.drain()
        self.assertEqual(self.calls[0],(self.king,(PNG,)))
        self.assertFalse(any(group for _,group in self.calls[1:]))
        self.assert_private()

    async def test_reject_unsupported_unknown_corrupt_or_attached_before_submit(self):
        for payload in (dict(target=self.liaison,images=[PNG]),dict(target=self.worker,images=[PNG]*5),
                        dict(target=self.worker,images=[PNG|{"path":"/opaque"}]),dict(target=self.worker,images=None)):
            with self.subTest(payload=payload["target"]), self.assertRaisesRegex(ValueError,"图"):
                await self.command("send",text="保留草稿",token="blocked",**payload)
        self.app.member(self.king).update(session="codex-thread",attached=True)
        for payload in (dict(target=self.king),dict(target="flow"),
                        dict(target="flow",delegate=dict(leader=self.king,members=[self.king,self.worker]))):
            with self.subTest(payload=payload), self.assertRaisesRegex(ValueError,"图"):
                await self.command("send",text="保留草稿",token="blocked",images=[PNG],**payload)
        self.assertFalse(self.calls or self.app.jobs or self.app.state["messages"] or self.app.state["runs"])
        self.assertFalse(any(p.get("token")=="blocked" for p in self.sent))

    async def test_stale_image_recipient_after_edit_cannot_dispatch(self):
        old=self.app.member(self.worker)
        identity={k:old[k] for k in ("id","provider","model")}
        await self.command("edit",bee=old|dict(provider="cage",model="sonnet"))
        self.assertEqual([p["type"] for p in self.sent[-2:]],["state","saved"])
        for target,rev in ((self.worker,identity),("flow",identity),(self.worker,None)):
            with self.subTest(target=target), self.assertRaisesRegex(ValueError,"收件人"):
                await self.command("send",text="不能换目的地",target=target,images=[PNG],imageRecipient=rev)
        self.assertFalse(self.app.state["messages"])
