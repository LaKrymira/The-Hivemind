"""One explicit, bounded pass. Repair never grants access or starts a model."""
import asyncio
from copy import deepcopy
from unittest.mock import AsyncMock,patch
import unittest

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


class Repair(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=fixtures.TestWorkflow.asyncSetUp
    receive=fixtures.TestWorkflow.receive
    command=fixtures.TestWorkflow.command
    open=fixtures.TestWorkflow.open

    def ready(self, **values):
        return dict(available=True, codeStatus="ready", codeLogin="signed_in", desktopAccount="ready",
                    shared=True, guestReady=True, mounted=True, bridge="loaded", bridgeVerified=True,
                    desktopProject={"state":"ready","project":""}, cageDesktop="asleep",
                    detail="已登录", sessions=[], models=[], actions=[],
                    checks=[dict(label="Claude Code",status="ok",detail="已登录"),
                            dict(label="Claude Desktop",status="warn",detail="未唤醒")]) | values

    async def verify(self, repair=True, token="same"):
        await self.command("testConnections",token=token,**({"repair":True} if repair else {}))
        await asyncio.wait_for(asyncio.shield(self.app.connection_job),3)
        packet=next(p for p in reversed(self.sent) if p["type"]=="connectionResult" and p['done'] and p['token']==token)
        self.assertEqual(packet.get('repair',False),repair)
        return {r["provider"]:r for r in packet['reports']}

    async def test_default_profile_ready_sleeping_desktop_and_old_error(self):
        self.engines["cage"].test_connection=AsyncMock(side_effect=lambda _:self.ready())
        self.app.providers["cage"]=self.ready(available=False,authIssue="Code 未登录",codeLogin="signed_out")
        self.app.live(self.review).update(status="error")
        before=deepcopy(self.app.state)
        report=(await self.verify())['cage']
        self.assertEqual(report["status"],"ok")
        self.assertEqual(report['repair']['status'],'fixed')
        self.assertIn("Code",report['repair']['detail'])
        self.assertFalse(report["steps"])
        self.assertTrue(any("可选" in c["label"] and "未唤醒" in c["detail"] for c in report["checks"]))
        self.assertNotIn("authIssue",self.app.providers["cage"])
        self.assertEqual(self.app.live(self.review)["status"],"idle")
        self.assertEqual(self.app.state,before)
        again=(await self.verify(token="again"))["cage"]
        self.assertEqual(again["repair"]["status"],"ok")
        self.assertTrue(self.turns.empty())

    async def test_only_explicit_previously_authorized_match_may_switch(self):
        self.app.preferences.update(cageDesktopAuto=True)
        await self.app.relay.start()
        engine=self.engines["cage"]
        action="desktop_project_"+"1"*64
        def mismatch(root):
            return self.ready(desktopProject={"state":"switch"},actions=[dict(id=action,label="切换当前项目")])
        engine.test_connection=AsyncMock(side_effect=mismatch)
        async def select(root, ident, *, current):
            self.assertTrue(current())
            self.assertEqual(ident,action)
            self.assertEqual(root,self.app.root)
            engine.test_connection.side_effect=lambda _:self.ready()
        engine.activate_desktop=AsyncMock(side_effect=select)
        report=(await self.verify(False))["cage"]
        self.assertNotIn("repair",report)
        engine.activate_desktop.assert_not_called()
        for flag in (dict(cageDesktopAuto=False),dict(privateMode=True)):
            with patch.dict(self.app.preferences,flag):
                await self.verify()
                engine.activate_desktop.assert_not_called()
        with patch.dict(self.app.state, desktopLinkRevoked=True):
            await self.verify()
            engine.activate_desktop.assert_not_called()
        result=(await self.verify())["cage"]
        engine.activate_desktop.assert_awaited_once()
        self.assertEqual(result["repair"]["status"],"fixed")
        self.assertEqual(self.app.providers["cage"]["desktopProject"]["state"],"ready")
        self.assertFalse(engine.settings)
        self.assertFalse(self.app.state["peers"])
        self.assertTrue(self.turns.empty())

    async def test_never_repeat_an_unconfirmed_mount_or_automatically_share_or_login(self):
        self.app.preferences.update(cageDesktopAuto=True)
        await self.app.relay.start()
        engine=self.engines['cage']
        engine.activate_desktop=AsyncMock()
        for change in [dict(shared=False,mounted=False),dict(mounted=False,mountPending=True),
                       dict(authIssue="Code 未登录",codeLogin="signed_out",codeStatus="signed_out")]:
            with self.subTest(change=change):
                data=self.ready(available=False,actions=[dict(id="share",label="共享给 Cage")],
                     checks=[dict(label="项目检查",status="fail",detail="需确认")],**change)
                engine.test_connection=AsyncMock(return_value=data)
                report=(await self.verify())["cage"]
                self.assertIn(report["repair"]["status"],("manual","retry"))
                engine.test_connection.assert_awaited_once()
                self.assertFalse(engine.settings)
                engine.activate_desktop.assert_not_called()
        self.assertFalse(self.app.pending)
        self.assertTrue(self.turns.empty())

    async def test_repairs_only_a_missing_existing_message_relay(self):
        self.app.preferences.update(cageDesktopAuto=True)
        self.engines["cage"].test_connection=AsyncMock(side_effect=lambda _:self.ready(cageDesktop="awake"))
        update=AsyncMock(side_effect=self.app.relay.start)
        with patch.object(self.app,"update_relay",update):
            await self.verify(False)
            update.assert_not_called()
            await self.verify()
            await self.verify()
            update.assert_awaited_once()
        self.assertTrue(self.app.relay.server)
        self.assertFalse(self.app.state["peers"])
        self.assertTrue(self.turns.empty())

    async def test_wait_for_explicit_click_then_retry_one_transient_read(self):
        engine=self.engines['cage']
        unavailable=dict(available=False,detail="未就绪",actions=[],sessions=[],models=[],codeLogin="unknown")
        engine.test_connection=AsyncMock(side_effect=[unavailable.copy(),unavailable.copy(),self.ready()])
        await self.verify(False)
        engine.test_connection.assert_awaited_once()
        report=(await self.verify())["cage"]
        self.assertEqual(engine.test_connection.await_count,3)
        self.assertEqual(report["repair"]["status"],"fixed")
        self.assertTrue(self.turns.empty())

    async def test_invalid_mode_or_scope_cannot_turn_probe_into_repair(self):
        for flag in (None,1,"true",{},[]):
            with self.assertRaises(ValueError):
                await self.command("testConnections",token="bad",repair=flag)
        self.app.preferences.update(sources=["codex"])
        await self.verify()
        self.assertFalse(self.engines["cage"].settings)
        self.assertTrue(self.turns.empty())

    async def test_first_assignment_cannot_hide_a_required_code_login_behind_desktop(self):
        self.app.preferences.update(cageDesktopAuto=True)
        await self.app.relay.start()
        self.app.member(self.review).update(provider="cage",enabled=True)
        self.assertIsNone(self.app.project_dispatch(self.app.dispatch_scope()))
        self.engines["cage"].test_connection=AsyncMock(return_value=self.ready(
            available=False, codeLogin="signed_out",codeStatus="signed_out",
            cageDesktop="awake",authIssue="Claude Code 未登录",detail="Claude Code 未登录",
            steps=["在 Cage 核对 Code 授权。"],
            checks=[dict(label="Claude Code",status="fail",detail="未登录")]))
        with patch.object(self.app.relay,"prepare_desktop",return_value="ready"):
            report=(await self.verify())["cage"]
        self.assertEqual(report["status"],"fail")
        self.assertEqual(report["repair"]["status"],"manual")
        self.assertIn("Code",report["steps"][0])
        self.assertFalse(report.get("desktopOnly"))
        self.assertTrue(self.turns.empty())

    async def test_repeated_click_and_revocation_during_read_do_not_switch_projects(self):
        self.app.preferences.update(cageDesktopAuto=True)
        await self.app.relay.start()
        engine=self.engines["cage"]
        started,finish=asyncio.Event(),asyncio.Event()
        async def deferred(root):
            started.set()
            await finish.wait()
            return self.ready(desktopProject={"state":"switch"},
                              actions=[dict(id="desktop_project_"+"1"*64,label="切换当前项目")])
        engine.test_connection=AsyncMock(side_effect=deferred)
        engine.activate_desktop=AsyncMock()
        await self.command("testConnections",token="first",repair=True)
        await asyncio.wait_for(started.wait(),3)
        job=self.app.connection_job
        await self.command("testConnections",token="second",repair=True)
        self.assertIs(job,self.app.connection_job)
        self.app.preferences.update(cageDesktopAuto=False)
        finish.set()
        await asyncio.wait_for(job,3)
        engine.test_connection.assert_awaited_once()
        engine.activate_desktop.assert_not_called()
        self.assertTrue(any(m["type"]=="notice" and m.get("token")=="second" for m in self.sent))
        self.assertFalse(any(m["type"]=="connectionResult" and m["done"] for m in self.sent))
        self.assertTrue(self.turns.empty())

    async def test_conflict_remains_distinct_from_sign_out_after_focus_and_preflight(self):
        engine=self.engines["cage"]
        engine.account_issue=AsyncMock(return_value="默认账号未登录")
        conflict=self.ready(available=False,authIssue="Code 账号不一致",codeStatus="conflict")
        engine.test_connection=AsyncMock(return_value=conflict)
        engine.check_connection=AsyncMock(return_value=dict(available=False,authIssue="默认账号未登录"))
        self.app.providers["cage"]=conflict.copy()
        await self.app.discover("cage",automatic=True)
        await self.app.check_cage_login(self.review,None)
        self.assertEqual(self.app.providers["cage"]["authIssue"],"Code 账号不一致")
        self.assertEqual(self.app.providers["cage"]["codeStatus"],"conflict")
        conflict.update(codeLogin="conflict")
        self.app.providers["cage"]=conflict.copy()
        await self.app.check_cage_login(self.review,None)
        self.assertEqual(self.app.providers["cage"]["codeStatus"],"conflict")
        engine.check_connection.assert_not_called()
        engine.test_connection.return_value=dict(available=False,detail="Cage 外网未开启",actions=[],sessions=[])
        await self.app.discover("cage",automatic=True)
        self.assertNotIn("authIssue",self.app.providers["cage"])
        self.assertFalse(self.app.providers["cage"]["available"])
