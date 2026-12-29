"""Workspace entry and connection reports for the opt-in Cage Desktop transport."""
import asyncio
import unittest
from unittest.mock import AsyncMock, patch

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


class DesktopProjects(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TestWorkflow.asyncSetUp
    receive = fixtures.TestWorkflow.receive
    command = fixtures.TestWorkflow.command
    open = fixtures.TestWorkflow.open

    def ready(self, switch=False):
        return dict(available=False, desktopAccount="ready", bridgeVerified=True, bridge="loaded",
                    shared=True, guestReady=True, cageDesktop="awake", codeLogin="signed_out",
                    desktopProject={"state":"switch"} if switch else {"state":"ready","project":"中/文"},
                    sessions=[], models=[], authIssue="Claude Code 未登录", detail="Code 未登录",
                    actions=[dict(id="desktop_project_"+"a"*64,label="切换 Cage 项目")] if switch else [])

    async def report(self, *, state="ready", include_code=False, switch=False, presence="awake", mounted=True):
        team=[self.king,self.worker,self.liaison]
        self.app.member(self.liaison).update(provider="gravity",session="")
        self.app.member(self.worker).update(provider="codex",session="")
        self.app.member(self.king).update(provider="codex",session="")
        self.app.member(self.review).update(provider="cage",session="")
        if include_code:
            team.append(self.review)
        defaults=dict(mode="auto",intent="",teamwork="balanced",router=True,helperLimit=0,callLimit=0)
        self.app.save_project_dispatch(dict(projectDefault=True,dispatchScope=self.app.dispatch_scope(),
                                           dispatchDefaults=defaults,leader=self.king,members=team))
        self.engines["cage"].test_connection=AsyncMock(return_value=self.ready(switch) | dict(
            cageDesktop=presence,mounted=mounted,checks=[dict(label="Claude Desktop",status="ok",detail="已登录"),
                dict(label="Claude Code",status="fail",detail="未登录")],
            steps=["在 Mac 执行 cage login。"]))
        with patch.object(self.app.relay,"prepare_desktop",return_value=state,create=True):
            await self.command("testConnections",token="local")
            await asyncio.wait_for(self.app.connection_job,3)
        reports=next(d for d in reversed(self.sent) if d["type"]=="connectionResult" and d["done"])
        return next(row for row in reports["reports"] if row["provider"]=="cage")

    async def test_desktop_is_connected_even_when_optional_code_is_signed_out(self):
        self.app.preferences["cageDesktopAuto"] = True
        await self.app.relay.start()
        report=await self.report()
        self.assertEqual(report["status"],"ok")
        self.assertIn("Desktop",report["detail"])
        self.assertIn("已登录",report["detail"])
        self.assertIn("自动接入",report["detail"])
        self.assertFalse(report["selected"])
        self.assertNotIn("cage login",str(report["steps"]))
        self.assertNotIn("fail",[c["status"] for c in report["checks"]])
        self.assertNotIn("中/文",str(report))
        self.assertFalse(self.app.providers["cage"]["available"])
        self.assertFalse(self.app.state["peers"])
        required=await self.report(include_code=True)
        self.assertEqual(required["status"],"fail")
        self.assertIn("Code",required["detail"])
        self.assertTrue(required["selected"])
        self.assertTrue(self.turns.empty())

    async def test_missing_project_match_is_distinct_from_login_failure(self):
        await self.app.relay.start()
        report=await self.report(state="off",switch=True)
        self.assertEqual(report["status"],"warn")
        self.assertIn("项目",report["detail"])
        self.assertIn("切换",str(report["steps"]))
        self.assertNotIn("cage login",str(report["steps"]))
        self.assertNotIn("自动接入已就绪",report["detail"])

    async def test_optional_code_does_not_distract_from_a_failed_mount(self):
        await self.app.relay.start()
        report=await self.report(mounted=False)
        self.assertEqual(report["status"],"warn")
        self.assertIn("挂载",str(report["steps"]))
        self.assertNotIn("cage login",str(report["steps"]))

    async def test_only_sleeping_desktop_needs_to_wake_not_code_login(self):
        self.app.preferences["cageDesktopAuto"] = True
        await self.app.relay.start()
        for presence in ("asleep", "unknown"):
            with self.subTest(presence=presence):
                report=await self.report(presence=presence)
                self.assertEqual(report["status"],"warn")
                self.assertIn("Desktop",report["detail"])
                self.assertIn("未唤醒" if presence=="asleep" else "待确认",report["detail"])
                self.assertNotIn("cage login",str(report["steps"]))
                self.assertFalse(report["selected"])
                self.assertNotIn("自动接入已就绪",report["detail"])
                self.assertFalse(self.app.state["peers"])

    async def test_switch_only_on_workspace_entry_with_explicit_opt_in(self):
        engine = self.engines["cage"]
        self.app.preferences["cageDesktopAuto"] = True
        await self.app.relay.start()
        engine.discover = AsyncMock(side_effect=lambda _:self.ready(True))
        engine.check_connection = AsyncMock(side_effect=lambda _:self.ready())
        engine.activate_desktop = AsyncMock()
        with patch.object(self.app.relay, "prepare_desktop", create=True, return_value="ready") as prepare:
            await self.app.open(str(self.other))
            await asyncio.gather(*list(self.app.background))
            engine.activate_desktop.assert_awaited_once()
            self.assertEqual(engine.activate_desktop.await_args.args[0], str(self.other))
            self.assertEqual(self.app.providers["cage"]["desktopLink"],"ready")
            self.assertEqual(prepare.call_args.args[0]["desktopProject"]["state"],"ready")
            self.assertFalse(self.app.providers["cage"]["available"])
            self.assertFalse(self.app.state["peers"])
            self.assertFalse(self.app.state["runs"])
            engine.activate_desktop.reset_mock()
            await self.app.discover("cage", diagnostic=True)
            await self.app.discover("cage", automatic=True)
            for setting in ({"cageDesktopAuto":False},{"privateMode":True}):
                with patch.dict(self.app.preferences,setting):
                    await self.app.discover("cage",desktop_connect=True)
            with patch.dict(self.app.state,desktopLinkRevoked=True):
                await self.app.discover("cage",desktop_connect=True)
            engine.activate_desktop.assert_not_called()
            self.assertTrue(self.turns.empty())

    async def test_switch_never_clears_a_failed_login_or_overrides_a_hung_mount(self):
        engine=self.engines["cage"]
        self.app.preferences["cageDesktopAuto"]=True
        await self.app.relay.start()
        engine.activate_desktop=AsyncMock()
        engine.check_connection=AsyncMock(return_value=self.ready() | dict(available=True,authIssue=""))
        self.app.providers["cage"]=self.ready(True) | dict(mounted=False)
        engine.test_connection=AsyncMock(return_value=self.ready(True) | dict(mounted=False,mountPending=True))
        await self.app.discover("cage",desktop_connect=True)
        engine.activate_desktop.assert_not_awaited()
        self.assertTrue(self.app.providers["cage"]["mountPending"])
        self.assertFalse(self.app.providers["cage"]["available"])
        engine.test_connection=AsyncMock(side_effect=[self.ready(True) | dict(mounted=True),
                                                      self.ready() | dict(mounted=True)])
        await self.app.discover("cage",desktop_connect=True)
        engine.activate_desktop.assert_awaited_once()
        out=self.app.providers["cage"]
        self.assertEqual(out["desktopProject"]["state"],"ready")
        self.assertFalse(out["available"])
        self.assertTrue(out["mounted"])
        self.assertEqual(out["codeLogin"],"signed_out")
        self.assertTrue(out["authIssue"])
