"""Offline exercise of the manual, workspace-scoped connection button."""
import asyncio
from copy import deepcopy
import json
import unittest
from unittest.mock import AsyncMock, patch

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


class ConnectionButton(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TestWorkflow.asyncSetUp
    receive = fixtures.TestWorkflow.receive
    command = fixtures.TestWorkflow.command
    open = fixtures.TestWorkflow.open

    def results(self):
        return [p for p in self.sent if p['type']=='connectionResult']

    async def probe(self, token="manual-1"):
        await self.command("testConnections",token=token)
        await asyncio.wait_for(asyncio.shield(self.app.connection_job), 4)
        self.assertTrue(self.results()[-1]['done'])
        return {p['provider']:p for p in self.results()[-1]['reports']}

    async def test_manual_button_checks_real_channel_and_keeps_desktop_distinct(self):
        before=deepcopy(self.app.state)
        cage=self.engines['cage']
        cage.test_connection=AsyncMock(return_value=dict(available=False, detail="Code 未登录",
            steps=["在终端运行 cage login"],authIssue="Code 未登录",cageDesktop="awake",
            checks=[dict(label="Desktop",status="ok",detail="已登录"),dict(label="Code",status="fail",detail="未登录")],
            sessions=[],models=[],actions=[dict(id="share",label="共享目录",warning="private")]))
        self.engines['gravity'].probe_readonly=AsyncMock(return_value=dict(available=False,
            detail="只读 CLI 未就绪",steps=["核对只读配置"],checks=[dict(label="只读 CLI",status="fail",detail="未就绪")]))
        self.engines['codex'].test_connection=AsyncMock(return_value=dict(available=True,detail="已连接",models=[],
            sessions=[dict(id="s",label="PRIVATE TITLE")],checks=[],steps=[],actions=[]))
        replies=await self.probe()
        self.assertEqual(set(replies),{"codex","gravity","cage"})
        self.assertEqual(replies['codex']['status'],'ok')
        self.assertEqual(replies['cage']['status'],'fail')
        self.assertEqual(replies['cage']['steps'],["在终端运行 cage login"])
        self.assertEqual(self.app.desktop,'awake')
        self.assertFalse(self.app.providers['cage']['available'])
        self.assertEqual(self.app.providers['cage']['authIssue'],'Code 未登录')
        self.assertEqual(replies["gravity"]["status"],"ok")
        self.assertTrue(self.app.providers['gravity']['available'])
        self.assertFalse(self.app.providers['gravity']['readonly']['available'])
        self.assertTrue(any(c['status']=='ok' for c in replies['gravity']['checks']))
        self.assertTrue(any(c['status']=='warn' and '可选' in c['label'] for c in replies['gravity']['checks']))
        self.assertNotIn("fail",[c["status"] for c in replies["gravity"]["checks"]])
        self.assertFalse(replies["gravity"]["steps"])
        self.engines['gravity'].probe_readonly.assert_awaited_once_with(self.app.root)
        self.assertGreaterEqual(len(self.results()),3)
        self.assertEqual(self.results()[-1]["token"],"manual-1")
        self.assertNotIn('private',json.dumps(replies).lower())
        for k in ['runs','messages','events','bees']:
            self.assertEqual(before[k],self.app.state[k])
        self.assertTrue(self.turns.empty())
        cage.test_connection.assert_awaited_once_with(self.app.root)

    async def test_only_selected_providers_no_unknown_error_leak(self):
        self.app.preferences['sources']=['codex']
        self.engines['codex'].test_connection=AsyncMock(side_effect=RuntimeError('PRIVATE PATH'))
        self.engines['gravity'].probe_readonly=AsyncMock()
        reply=await self.probe()
        self.assertEqual(list(reply),['codex'])
        self.assertEqual(reply['codex']['status'],'fail')
        self.assertTrue(reply['codex']['steps'])
        self.assertNotIn('PRIVATE',json.dumps(reply))
        self.engines['gravity'].probe_readonly.assert_not_called()

    def agy_team(self, helpers=8):
        rows=[self.king,self.worker,self.liaison]
        for b in self.app.bees:
            b.update(write=False,attached=False,session="",parent="")
        self.app.member(self.worker).update(provider="gravity",model="")
        self.app.member(self.liaison).update(provider="gravity",model="")
        defaults=dict(mode="auto",intent="",teamwork="balanced",helperLimit=helpers,router=True,callLimit=0)
        self.app.save_project_dispatch(dict(projectDefault=True,dispatchScope=self.app.dispatch_scope(),
            dispatchDefaults=defaults,leader=self.king,members=rows))
        self.engines["gravity"].probe_readonly=AsyncMock(return_value=dict(available=False,
            reason="isolated_login",detail="本机已登录，隔离环境未就绪。",steps=["无需重复登录。"]))
        return dict(leader=self.king,members=rows,helperLimit=helpers)

    async def test_protected_preflight_preserves_goal_and_stops_before_planning(self):
        params=self.agy_team()
        before=deepcopy(self.app.state)
        with self.assertRaisesRegex(ValueError,"测试连接") as err:
            await self.command("send",target="flow",text="not a paid plan",delegate=params)
        self.assertEqual(self.app.state,before)
        self.assertTrue(self.turns.empty())
        self.assertEqual(err.exception.report["provider"],"gravity")
        self.assertEqual(err.exception.report["desktopRevision"],before["projectDispatch"]["revision"])
        self.assertEqual(err.exception.report["status"],"fail")
        self.engines["gravity"].probe_readonly.assert_awaited_once_with(self.app.root)

    async def test_desktop_only_project_is_usable_without_isolated_cli(self):
        params=self.agy_team(0)
        report=(await self.probe())["gravity"]
        self.assertEqual(report["status"],"ok")
        self.assertTrue(all(m["status"]=="ok" for m in report["members"]))
        self.assertNotIn("fail",[c["status"] for c in report["checks"]])
        self.assertTrue(any(c["status"]=="warn" and "可选" in c["label"] for c in report["checks"]))
        self.assertIn("无需重复登录",report["detail"])
        self.assertFalse(report["steps"])
        self.assertNotIn("desktopRevision",report)
        self.engines["gravity"].probe_readonly.reset_mock()
        await self.command("send",target="flow",text="regular task",delegate=params)
        self.engines["gravity"].probe_readonly.assert_not_called()
        self.assertIsNotNone(self.app.pipeline)
        self.assertFalse(self.app.pipeline.get("protected"))

    async def test_request_with_helpers_overrides_an_ordinary_desktop_default(self):
        params=self.agy_team(0)
        before=deepcopy(self.app.state)
        self.assertEqual((await self.probe())["gravity"]["status"],"ok")
        with self.assertRaisesRegex(ValueError,"测试连接") as err:
            await self.command("send",target="flow",text="temporary assistants",
                               delegate=params | dict(helperLimit=3))
        report=err.exception.report
        self.assertEqual(report["status"],"fail")
        self.assertIn("本次派工需要隔离执行",report["detail"])
        self.assertIn("临时助手",report["detail"])
        self.assertNotIn("独立 Router",report["detail"])
        self.assertNotIn("desktopReadyFor",report)
        self.assertNotIn("desktopRevision",report)
        self.assertEqual(self.app.state,before)
        self.assertTrue(self.turns.empty())

    async def test_routes_never_downgrade_proposals_or_an_unconfirmed_team(self):
        params=self.agy_team()
        self.app.member(self.worker)["write"]=True
        report=(await self.probe())["gravity"]
        self.assertNotIn("desktopRevision",report)
        with self.assertRaisesRegex(ValueError,"测试连接") as isolated:
            await self.command("send",target="flow",text="no plan",delegate=params)
        self.assertIn("文件改动提案",isolated.exception.report["detail"])
        self.assertIn("临时助手",isolated.exception.report["detail"])
        self.assertTrue(self.turns.empty())
        with self.assertRaisesRegex(ValueError,"测试连接") as fixed:
            await self.command("send",target="flow",text="fixed pipeline")
        self.assertIn("文件改动提案",fixed.exception.report["detail"])
        self.assertNotIn("临时助手",fixed.exception.report["detail"])
        self.assertTrue(self.turns.empty())

    async def test_model_mismatch_prevents_planner_and_does_not_split_team(self):
        params=self.agy_team()
        self.app.member(self.worker)["model"]="chosen-missing"
        self.engines["gravity"].probe_readonly.return_value=dict(available=True,
            models=[dict(id=""),dict(id="other")],checks=[],steps=[])
        with self.assertRaisesRegex(ValueError,"模型"):
            await self.command("send",target="flow",text="no plan",delegate=params)
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.state["runs"])

    async def test_unknown_route_never_marks_desktop_member_as_failed(self):
        params=self.agy_team()
        self.app.save_project_dispatch(dict(projectDefault=True,dispatchDefaults=None))
        report=(await self.probe())["gravity"]
        self.assertEqual(report["status"],"ok")
        self.assertIn("普通派工",report["detail"])
        self.assertEqual(report["isolation"],{"available":False,"reason":"isolated_login"})
        self.assertIn("不需要单独申请只读授权",str(report["checks"]))
        self.assertIn("临时子智能体",str(report["checks"]))
        self.assertNotIn("fail",[c["status"] for c in report["checks"]])
        self.assertFalse(report["steps"])
        self.assertTrue(all(m["status"]=="ok" for m in report["members"]))
        self.assertNotIn("desktopRevision",report)
        # A manual test with no preset cannot promise that a future request
        # including temporary helpers will be able to run.
        before=deepcopy(self.app.state)
        with self.assertRaisesRegex(ValueError,"测试连接") as err:
            await self.command("send",target="flow",text="no paid plan",delegate=params)
        blocked=err.exception.report
        self.assertEqual(blocked["status"],"fail")
        self.assertIn("隔离",blocked["detail"])
        self.assertIn("不需要单独申请只读授权",str(blocked))
        self.assertTrue(blocked["steps"])
        self.assertNotIn("desktopRevision",blocked)
        self.assertTrue(any(m["status"]=="fail" for m in blocked["members"]))
        self.assertEqual(self.app.state,before)
        self.assertTrue(self.turns.empty())

    async def test_stale_or_other_provider_default_does_not_require_an_isolated_cli(self):
        params=self.agy_team()
        self.app.member(self.worker)["write"]=True
        stale=(await self.probe())["gravity"]
        self.assertNotIn("selected",stale)
        self.app.member(self.review).update(provider="codex",model="")
        self.app.save_project_dispatch(dict(projectDefault=True,dispatchScope=self.app.dispatch_scope(),
            dispatchDefaults=self.app.state["projectDispatch"]["defaults"],leader=self.king,
            members=[self.king,self.review]))
        unused=(await self.probe("unused"))["gravity"]
        self.assertIs(unused["selected"],False)
        for report in (stale,unused):
            self.assertEqual(report["status"],"ok")
            self.assertNotIn("desktopReadyFor",report)
            self.assertIn("普通派工",report["detail"])
            self.assertNotIn("fail",[c["status"] for c in report["checks"]])
            self.assertNotIn("desktopRevision",report)
            self.assertFalse(report["steps"])
        before=deepcopy(self.app.state)
        with self.assertRaisesRegex(ValueError,"测试连接") as err:
            await self.command("send",target="flow",text="explicit team",delegate=params)
        self.assertEqual(err.exception.report["status"],"fail")
        self.assertIn("本次派工需要隔离执行",err.exception.report["detail"])
        self.assertNotIn("desktopRevision",err.exception.report)
        self.assertEqual(self.app.state,before)
        self.assertTrue(self.turns.empty())

    async def test_unbound_desktop_is_primary_when_isolation_is_optional(self):
        self.agy_team(0)
        self.engines["gravity"].probe_readonly.return_value.update(
            reason="login",steps=["在终端运行 agy login"])
        self.engines["gravity"].test_connection=AsyncMock(return_value=dict(available=False,
            detail="尚未绑定此项目。",models=[],steps=[],checks=[],actions=[],sessions=[]))
        report=(await self.probe())["gravity"]
        self.assertEqual(report["status"],"fail")
        self.assertIn("桌面",report["detail"])
        self.assertIn("项目",str(report["steps"]))
        self.assertNotIn("agy login",str(report["steps"]))
        self.assertNotIn("desktopRevision",report)

    async def test_changed_default_invalidates_in_progress_probe(self):
        self.agy_team()
        entered,release=asyncio.Event(),asyncio.Event()
        async def slow(root):
            entered.set()
            await release.wait()
            return dict(available=True,models=[],detail="ok",sessions=[],actions=[])
        self.engines["cage"].test_connection=AsyncMock(side_effect=slow)
        await self.command("testConnections",token="slow")
        await asyncio.wait_for(entered.wait(),1)
        initial=self.app.connection_job
        self.agy_team(0)
        await self.command("testConnections",token="fresh")
        release.set()
        self.assertIsNot(self.app.connection_job,initial)
        await asyncio.wait_for(self.app.connection_job,3)
        latest=self.results()[-1]
        self.assertTrue(latest["done"])
        self.assertEqual(latest["token"],"fresh")
        self.assertEqual(next(r for r in latest['reports'] if r['provider']=='gravity')['status'],'ok')
        self.assertFalse(any(p["done"] and p["token"]=="slow" for p in self.results()))

    async def test_guest_login_failure_not_cleared_by_shallow_refresh(self):
        cage=self.engines["cage"]
        cage.test_connection=AsyncMock(return_value=dict(available=False,codeLogin="signed_out",
            authIssue="Code 未登录",detail="Code 未登录",sessions=[],models=[],actions=[]))
        await self.probe()
        await self.app.discover("cage",automatic=True)
        self.assertFalse(self.app.providers['cage']['available'])
        cage.test_connection.return_value=dict(available=True,codeLogin="signed_in",mounted=True,
            detail="已连接",sessions=[],models=[],actions=[])
        await self.app.discover("cage",automatic=True)
        self.assertTrue(self.app.providers['cage']['available'])
        self.assertEqual(cage.test_connection.await_count,3)

    async def test_cage_mount_waits_for_user_retry_while_login_can_refresh(self):
        cage=self.engines["cage"]
        blocked=dict(available=False,codeLogin="signed_out",mounted=False,mountPending=True,
                     detail="文件夹权限待确认",sessions=[],models=[],actions=[])
        ready=dict(available=True,codeLogin="signed_in",mounted=True,
                   detail="已连接",sessions=[],models=[],actions=[])
        cage.test_connection=AsyncMock(side_effect=[blocked | {"authIssue":"需要登录"},
                                                   blocked | {"codeLogin":"signed_in"},ready])
        await self.probe()
        await self.app.discover("cage",automatic=True)
        cage.test_connection.assert_awaited_with(self.app.root,defer_mount=True)
        self.assertFalse(self.app.providers["cage"]["available"])
        self.assertEqual(self.app.providers["cage"]["codeLogin"],"signed_in")
        self.assertNotIn("authIssue",self.app.providers["cage"])
        await self.probe(token="retry")
        cage.test_connection.assert_awaited_with(self.app.root)
        self.assertTrue(self.app.providers["cage"]["available"])
        self.assertNotIn("mountPending",self.app.providers["cage"])
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.state["runs"])

    async def test_account_event_during_timeout_does_not_repeat_access(self):
        async def check(root, *, defer_mount=False):
            if not defer_mount and self.engines["cage"].test_connection.await_count==1:
                self.app.refresh_status("cage",wake=True)
            return dict(available=False,detail="目录超时",mounted=False,mountPending=True,
                        codeLogin="signed_in",sessions=[],models=[],actions=[])
        cage=self.engines["cage"]
        cage.test_connection=AsyncMock(side_effect=check)
        await self.probe()
        self.assertEqual(cage.test_connection.await_count,2)
        cage.test_connection.assert_awaited_with(self.app.root,defer_mount=True)
        self.assertFalse(self.app.providers["cage"]["available"])
        self.assertTrue(self.turns.empty())

    async def test_positive_test_separates_previous_error_from_current_activity(self):
        info=self.app.live(self.king)
        info.update(status="error",end=100,summary="older")
        await self.probe()
        member=next(b for b in self.app.snapshot()["bees"] if b["id"]==self.king)
        self.assertEqual(member["status"],"idle")
        self.assertEqual(member["lastOutcome"],"error")
        self.assertEqual(info["summary"],"older")
        self.assertTrue(self.turns.empty())

    async def test_rapid_reopen_joins_and_no_late_project_result(self):
        seen,release=asyncio.Event(),asyncio.Event()
        async def pending(_):
            seen.set()
            await release.wait()
            return dict(available=True,models=[],detail='verified',sessions=[],actions=[])
        self.app.preferences['sources']=['codex']
        self.engines['codex'].test_connection=AsyncMock(side_effect=pending)
        await self.command('testConnections',token='first')
        await asyncio.wait_for(seen.wait(),1)
        first=self.app.connection_job
        await self.command('testConnections',token='second')
        self.assertIs(first,self.app.connection_job)
        release.set()
        await asyncio.wait_for(first,2)
        self.assertEqual(self.results()[-1]['token'],'second')
        self.engines['codex'].test_connection.assert_awaited_once()
        self.sent.clear()
        seen.clear()
        release.clear()
        await self.command('testConnections',token='old')
        await asyncio.wait_for(seen.wait(),1)
        self.app.generation+=1
        release.set()
        await asyncio.wait_for(self.app.connection_job,2)
        self.assertFalse([p for p in self.results() if p['done']])

    async def test_non_billable_model_index_and_missing_key(self):
        self.app.preferences["sources"]=['local','dsh']
        for k in ('local','dsh'):
            self.app.preferences[k]['enabled']=True
        with patch.object(self.app,"probe_local",return_value=['model']) as listing:
            replies=await self.probe()
            listing.assert_awaited_once()
        self.assertEqual(set(replies),{'local','dsh'})
        self.assertEqual(replies['dsh']['status'],'fail')
        self.assertTrue(replies['dsh']['steps'])
        self.assertTrue(self.turns.empty())

    async def test_stale_folder_or_task_does_not_begin_diagnostics(self):
        with self.assertRaises(ValueError):
            await self.app.command("testConnections",{"root":str(self.other),"token":"wrong"})
        self.app.configuring=True
        try:
            with self.assertRaises(ValueError):
                await self.command("testConnections",token="busy")
        finally:
            self.app.configuring=False
        self.assertFalse(self.results())
