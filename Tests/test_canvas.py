"""Per-workspace geometry and the distinction between local tasks and passive sessions."""
import asyncio
import json
import math
import unittest

if __package__:
    from . import test_workflow as fixture
else:
    import test_workflow as fixture


class CanvasTests(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixture.TestWorkflow.asyncSetUp
    receive = fixture.TestWorkflow.receive
    open = fixture.TestWorkflow.open
    command = fixture.TestWorkflow.command
    edit = fixture.TestWorkflow.edit
    turn = fixture.TestWorkflow.turn
    drain = fixture.TestWorkflow.drain

    async def test_inline_add_move_while_running_and_restore(self):
        await self.command("edit", bee=dict(provider="codex", role="worker", parent=self.worker), point=[63.231, 54])
        new = self.app.bees[-1]
        self.assertEqual(new["name"], "Bee2")
        self.assertEqual(self.app.snapshot()["positions"][new["id"]], [63.23,54])
        await self.command("send", target=self.worker, text="layout")
        turn = await self.turn(self.worker)
        before = self.app.snapshot()["bees"]
        points = {self.worker:[17,-45], "folder":[100,30]}
        await self.command("layout", points=points)
        self.assertEqual(before,self.app.snapshot()["bees"])
        self.assertEqual(self.app.live(self.worker)["status"],"running")
        turn.finish("ok")
        await self.drain()
        await self.open(self.other)
        self.assertFalse(self.app.snapshot()["positions"])
        self.assertFalse(self.app.snapshot()["transfers"])
        await self.open(self.root)
        self.assertEqual(self.app.snapshot()["positions"],points | {new["id"]:[63.23,54]})
        self.assertEqual([e["kind"] for e in self.app.snapshot()["transfers"]],["dispatch","reply"])
        self.assertFalse(list(self.root.iterdir()))

    async def test_stale_or_invalid_move_is_atomic(self):
        saved={self.king:[20,30]}
        await self.command("layout",points=saved)
        cases=[None,{},[1],[1,2,3],[False,1],["1",0],[1e100,5],[math.inf,0],[1,math.nan],[24001,42]]
        for coords in cases[1:]:
            with self.subTest(value=coords):
                with self.assertRaises(ValueError):
                    await self.command("layout",reset=True,points={self.worker:[8,9],self.review:coords})
                self.assertEqual(self.app.snapshot()["positions"],saved)
                with self.assertRaises(ValueError):
                    await self.command("edit",bee=dict(role="worker"),point=coords)
                self.assertEqual(len(self.app.bees),4)
        with self.assertRaises(ValueError):
            await self.command("layout",points={"__proto__":[0,1]})
        with self.assertRaises(ValueError):
            await self.command("layout",root=str(self.other),points={self.king:[90,20]})
        self.assertEqual(self.app.snapshot()["positions"],saved)
        await self.command("layout",points={self.king:None})
        self.assertEqual(self.app.snapshot()["positions"],{})

    async def test_native_slot_is_unique_by_owner_and_pruned(self):
        for id_ in [self.worker,self.review]:
            self.app.event(id_,dict(type="child",id="shared-token",status="done"))
        x,y = [c["slot"] for c in self.app.state["children"]]
        self.assertNotEqual(x,y)
        await self.command("layout",points={x:[20,25],y:[30,40],self.worker:[0,99],self.king:[90,-85]})
        await self.command("remove",id=self.worker)
        self.assertEqual(self.app.snapshot()["positions"],{y:[30,40],self.king:[90,-85]})
        await self.command("clear")
        self.assertEqual(self.app.snapshot()["positions"],{self.king:[90,-85]})
        await self.command("preset",mixed=True)
        self.assertFalse(self.app.snapshot()["positions"])

    async def test_history_clear_and_old_project_upgrade(self):
        self.app.event(self.worker,dict(type="child",id="original",status="done"))
        await self.command("layout",points={self.king:[0,12]})
        await self.open(self.other)
        file=self.store.path(str(self.root))
        state=json.loads(file.read_text())
        del state["positions"],state["transfers"],state["children"][0]["slot"]
        file.write_text(json.dumps(state))
        await self.open(self.root)
        self.assertEqual(self.app.member(self.worker)["name"],"Bee1")
        self.assertIn("slot",self.app.snapshot()["children"][0])
        self.assertFalse(self.app.snapshot()["transfers"] or self.app.snapshot()["positions"])
        self.app.event(self.worker,dict(type="file",op="read",path="a.txt",ref="a",phase="request"))
        await self.command("clear")
        self.assertEqual(self.app.snapshot()["transfers"],[])
        self.assertEqual(len(self.app.file_refs),0)

    async def test_observed_status_is_transient_and_cannot_own_a_local_turn(self):
        await self.command("observe", id=self.liaison,on=True)
        # Sessions are observed only after the member has a binding.
        self.app.member(self.liaison)["session"]="demo"
        await self.command("observe",id=self.liaison,on=True)
        watcher=self.app.adapter(self.app.member(self.liaison))
        await asyncio.wait_for(watcher.observing.wait(),1)
        for status in ("running","waiting","error","idle"):
            watcher.emit(dict(type="remote",status=status))
            row=self.app.snapshot()["bees"][-1]
            self.assertTrue(row["observing"])
            self.assertEqual((row["remoteStatus"],row["status"]),(status,"idle"))
            self.assertFalse(self.app.snapshot()["busy"])
            self.assertNotIn("remoteStatus",self.app.member(self.liaison))
        watcher.emit(dict(type="remote",status="bogus"))
        self.assertEqual(self.app.live(self.liaison)["remoteStatus"],"idle")
        await self.command("observe",id=self.liaison,on=False)
        watcher.emit(dict(type="remote",status="running"))
        self.assertNotIn("remoteStatus",self.app.live(self.liaison))

