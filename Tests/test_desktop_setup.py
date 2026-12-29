"""The desktop route is a single project edit, never a retry of a blocked send."""
import asyncio
from copy import deepcopy
import json
import unittest
from unittest.mock import AsyncMock, patch

if __package__:
    from . import test_connections as fixtures
else:
    import test_connections as fixtures


class DesktopSetup(unittest.IsolatedAsyncioTestCase):
    receive = fixtures.ConnectionButton.receive
    command = fixtures.ConnectionButton.command
    open = fixtures.ConnectionButton.open
    results = fixtures.ConnectionButton.results
    agy_team = fixtures.ConnectionButton.agy_team

    async def asyncSetUp(self):
        await fixtures.ConnectionButton.asyncSetUp(self)
        self.agy_team()
        self.gravity = self.engines["gravity"]
        self.original = self.plan()
        self.request = dict(repair=True, desktopSetup={"revision": self.original["revision"]})

    def plan(self):
        return self.app.project_dispatch(self.app.dispatch_scope())

    def options(self, **overrides):
        return dict(projectDefault=True, dispatchScope=self.app.dispatch_scope(),
                    leader=self.original["leader"], members=self.original["members"],
                    dispatchDefaults=self.original["defaults"] | overrides)

    async def finish(self, token):
        await asyncio.wait_for(asyncio.shield(self.app.connection_job), 4)
        final = [r for r in self.results() if r["done"] and r["token"] == token]
        self.assertEqual(len(final), 1)
        self.assertTrue(self.turns.empty())
        return final[0]

    async def setup(self, token="apply"):
        await self.command("testConnections", token=token, **self.request)
        return await self.finish(token)

    def check_outcome(self, packet, status):
        result = packet["desktopSetup"]
        self.assertEqual(set(result), {"status", "before", "after", "detail"})
        self.assertEqual(result["status"], status)
        self.assertEqual(result["before"], self.request["desktopSetup"]["revision"])
        self.assertEqual(result["after"], self.plan()["revision"] if status == "applied" else result["before"])
        self.assertTrue(result["detail"])

    def gravity_report(self, packet):
        return next(r for r in packet["reports"] if r["provider"] == "gravity")

    async def test_four_member_desktop_health_belongs_only_to_the_checked_project_plan(self):
        # The global helper limit is unrelated to a saved project with no
        # helpers or Router member, even with the router preference enabled.
        self.app.member(self.worker).update(provider="codex", model="")
        self.app.member(self.review).update(provider="cage", model="", enabled=True)
        self.app.save_project_dispatch(self.options(helperLimit=0, router=True) |
                                       dict(members=[self.king, self.worker, self.review, self.liaison]))
        before = deepcopy(self.app.state)
        for repair in (False, True):
            token = "desktop-" + str(repair)
            await self.command("testConnections", token=token, **({"repair": True} if repair else {}))
            report = self.gravity_report(await self.finish(token))
            self.assertEqual(report["status"], "ok")
            self.assertEqual(report.get("desktopReadyFor"), self.plan()["revision"])
            self.assertNotIn("desktopRevision", report)
            self.assertIn("默认分工", report["detail"])
            self.assertIn("无需重复登录", report["detail"])
            self.assertNotIn("暂不可用", report["detail"])
            self.assertEqual(report["isolation"], dict(available=False, reason="isolated_login"))
            self.assertTrue(any("可选" in c["label"] for c in report["checks"]))
            if repair:
                self.assertEqual(report["repair"]["status"], "ok")
        self.assertEqual(before, self.app.state)
        self.gravity.probe_readonly.return_value = dict(available=False, reason="unknown_login")
        await self.command("testConnections", token="uncertain")
        self.assertNotIn("desktopReadyFor", self.gravity_report(await self.finish("uncertain")))

    async def test_one_authorized_save_then_report_then_conditional_undo(self):
        before = deepcopy(self.app.state)
        await self.command("testConnections", token="ordinary", repair=True)
        ordinary = await self.finish("ordinary")
        self.assertNotIn("desktopSetup", ordinary)
        report = self.gravity_report(ordinary)
        self.assertIn("一键设置并复测", str(report["steps"]))
        self.assertEqual(report["desktopRevision"], self.original["revision"])
        self.assertEqual(before, self.app.state)
        self.gravity.probe_readonly.reset_mock()
        with patch.object(self.app.store, "save", wraps=self.app.store.save) as save:
            result = await self.setup()
            save.assert_called_once()
        self.gravity.probe_readonly.assert_awaited_once_with(self.app.root)
        self.check_outcome(result, "applied")
        self.assertFalse(any("desktopSetup" in r for r in self.results() if not r["done"]))
        self.assertEqual(self.sent[-2]["type"], "state")
        self.assertEqual(self.sent[-2]["preferences"]["projectDispatch"], self.plan())
        self.assertEqual(self.sent[-1], result)
        self.assertTrue(self.plan()["valid"])
        self.assertNotEqual(self.plan()["revision"], self.original["revision"])
        before["projectDispatch"]["defaults"]["helperLimit"] = 0
        before["projectDispatch"]["revision"] = self.plan()["revision"]
        self.assertEqual(self.app.state, before)
        desktop = self.gravity_report(result)
        self.assertNotIn("desktopRevision", desktop)
        self.assertEqual((desktop["status"], desktop["repair"]["status"]), ("ok", "fixed"))
        self.assertEqual(desktop["isolation"], dict(available=False, reason="isolated_login"))
        undo = self.options() | dict(expectedRevision=self.plan()["revision"])
        await self.command("savePreferences", token="undo", **undo)
        self.assertEqual(self.plan(), self.original)
        self.assertTrue(self.sent[-1]["ok"])

    async def test_stale_settings_cannot_replace_or_delete_a_newer_budget(self):
        undo = self.options() | dict(expectedRevision=self.original["revision"])
        self.app.save_project_dispatch(self.options(callLimit=5))
        self.assertEqual(self.app.dispatch_scope(), undo["dispatchScope"])
        for defaults in (self.original["defaults"], None):
            await self.command("savePreferences", token="stale", **(undo | dict(dispatchDefaults=defaults)))
            self.assertFalse(self.sent[-1]["ok"])
            self.assertEqual(self.plan()["defaults"]["callLimit"], 5)
        self.check_outcome(await self.setup(), "failed")
        self.assertEqual(self.plan()["defaults"]["callLimit"], 5)

    async def test_strict_request_and_cancellation_shape(self):
        for invalid in (None, True, {}, {"revision": "stale"}, {"revision": True},
                        self.request["desktopSetup"] | dict(members=[])):
            with self.assertRaises(ValueError):
                await self.command("testConnections", token="bad", repair=True, desktopSetup=invalid)
        for fields in (dict(desktopSetup=self.request["desktopSetup"]), self.request | dict(members=[]),
                       self.request | dict(cancelDesktopSetup=True), dict(cancelDesktopSetup=False)):
            with self.assertRaises(ValueError):
                await self.command("testConnections", token="bad", **fields)
        self.gravity.probe_readonly.assert_not_called()
        self.assertEqual(self.plan(), self.original)

    async def test_fresh_probe_wins_and_failure_never_claims_recovery(self):
        self.app.providers["gravity"]["readonly"] = dict(available=False, reason="isolated_login")
        self.gravity.probe_readonly.return_value = dict(available=True, models=[dict(id="x")])
        self.check_outcome(await self.setup("working"), "unchanged")
        self.gravity.probe_readonly.side_effect = OSError("PRIVATE DIAGNOSTIC")
        failure = await self.setup("network")
        self.check_outcome(failure, "failed")
        self.assertNotIn("PRIVATE", json.dumps(failure))
        self.assertEqual(self.plan(), self.original)

    async def test_failed_write_keeps_the_previous_confirmation(self):
        with patch.object(self.app.store, "save", side_effect=OSError("PRIVATE LOCATION")):
            failure = await self.setup()
        self.check_outcome(failure, "failed")
        self.assertNotIn("PRIVATE", json.dumps(failure))
        self.assertNotEqual(self.gravity_report(failure)["repair"]["status"], "fixed")
        self.assertEqual(self.plan(), self.original)

    async def test_header_and_preflight_share_isolation_decision_with_assistants_off(self):
        member = self.app.member(self.worker)
        for values, mode, intent, required in (
                ({}, "auto", "", False),
                (dict(write=True, provider="codex"), "auto", "", True),
                (dict(write=True, provider="codex"), "auto", "deliver", False),
                (dict(parent=self.liaison), "auto", "", True),
                (dict(role="router"), "auto", "", True),
                (dict(write=True, provider="codex"), "full", "", True),
                ({}, "full", "", False)):
            with self.subTest(values=values, mode=mode, intent=intent), patch.dict(member, values):
                opts = self.options(helperLimit=0, mode=mode, intent=intent)
                if mode == "full":
                    opts["members"] = list(self.app.pipeline_rows({b["id"]: b for b in self.app.bees if b["enabled"]}))
                self.app.save_project_dispatch(opts)
                state = self.app.snapshot()["preferences"]
                self.assertIs(state["projectUsesIsolation"], required)
                self.assertNotIn("projectUsesIsolation", self.app.state["projectDispatch"])
                token = "check-path-" + str(len(self.results()))
                await self.command("testConnections", token=token)
                report = self.gravity_report(await self.finish(token))
                self.assertEqual(report["status"], "fail" if required else "ok")
                self.assertNotIn("desktopRevision", report)
                if required:
                    self.assertNotIn("desktopReadyFor", report)
                    cause = ("文件改动提案" if values.get("write") else
                             "多级审批" if values.get("parent") else "独立 Router")
                    self.assertIn(cause, report["detail"])
                    self.assertNotIn("临时助手", report["detail"])
                    self.assertNotIn("关闭独立 Router", str(report["steps"]))
                    self.assertIn("改选", str(report["steps"]))
                else:
                    self.assertEqual(report.get("desktopReadyFor"), self.plan()["revision"])

    async def test_no_grant_for_incompatible_or_unknown_routes(self):
        member = self.app.member(self.worker)
        for values in (dict(parent=self.liaison), dict(write=True), dict(role="router"),
                       dict(attached=True), dict(model="missing"), dict(role="review")):
            with self.subTest(values=values), patch.dict(member, values):
                self.app.save_project_dispatch(self.options())
                prior = self.plan()
                self.request["desktopSetup"]["revision"] = prior["revision"]
                result = await self.setup(str(values))
                self.check_outcome(result, "failed")
                self.assertNotIn("desktopRevision", self.gravity_report(result))
                self.assertEqual(prior, self.plan())
        self.app.save_project_dispatch(dict(projectDefault=True, dispatchDefaults=None))
        self.check_outcome(await self.setup("missing"), "failed")
        self.assertIsNone(self.plan())

    async def hold(self):
        entered, release = asyncio.Event(), asyncio.Event()
        async def wait(root):
            entered.set()
            await release.wait()
            return await self.engines["codex"].discover(root)
        self.engines["codex"].test_connection = AsyncMock(side_effect=wait)
        await self.command("testConnections", token="checking", **self.request)
        await asyncio.wait_for(entered.wait(), 2)
        return release

    async def test_cancel_only_live_matching_request_without_cancelling_diagnostics(self):
        release = await self.hold()
        first = self.app.connection_job
        await self.command("testConnections", token="checking", cancelDesktopSetup=True)
        # An identical late packet cannot reinstate the cancelled authorization.
        await self.command("testConnections", token="checking", **self.request)
        self.assertIs(first, self.app.connection_job)
        release.set()
        result = await self.finish("checking")
        self.check_outcome(result, "unchanged")
        self.assertIn("desktopRevision", self.gravity_report(result))
        self.assertEqual(self.plan(), self.original)
        self.engines["codex"].test_connection = None
        await self.command("testConnections", token="next", **self.request)
        await self.command("testConnections", token="checking", cancelDesktopSetup=True)
        self.check_outcome(await self.finish("next"), "applied")

    async def test_approval_or_new_project_plan_while_reading_prevents_commit(self):
        release = await self.hold()
        with patch.dict(self.app.pending, temporary=({"type": "pending"}, None)):
            release.set()
            self.check_outcome(await self.finish("checking"), "failed")
        self.assertEqual(self.plan(), self.original)
        self.sent.clear()
        release = await self.hold()
        self.app.save_project_dispatch(self.options(callLimit=7))
        release.set()
        self.check_outcome(await self.finish("checking"), "failed")
        self.assertEqual(self.plan()["defaults"]["callLimit"], 7)

    async def test_unverified_model_or_provider_cannot_lower_the_project_default(self):
        # Even an available provider must not turn a missing selected model into a success.
        for ident in (self.king, self.worker):
            with self.subTest(ident=ident), patch.dict(self.app.member(ident), model="unknown"):
                self.app.save_project_dispatch(self.options())
                self.request["desktopSetup"]["revision"] = self.plan()["revision"]
                self.check_outcome(await self.setup(ident), "failed")
                self.assertEqual(self.plan()["defaults"]["helperLimit"], 8)
        self.app.save_project_dispatch(self.options())
        self.request["desktopSetup"]["revision"] = self.plan()["revision"]
        self.gravity.test_connection = AsyncMock(return_value=dict(
            available=False, detail="项目未连接", models=[], sessions=[], actions=[]))
        self.check_outcome(await self.setup("offline"), "failed")
        self.assertEqual(self.plan(), self.original)

    async def test_no_desktop_setup_when_private_on_windows_or_reading_another_root(self):
        with patch.dict(self.app.preferences, privateMode=True):
            self.app.save_project_dispatch(self.options())
            self.request["desktopSetup"]["revision"] = self.plan()["revision"]
            self.check_outcome(await self.setup("private"), "failed")
            self.assertEqual(self.plan()["defaults"]["helperLimit"], 8)
        self.app.save_project_dispatch(self.options())
        self.request["desktopSetup"]["revision"] = self.plan()["revision"]
        with patch("connection.WINDOWS", True):
            self.check_outcome(await self.setup("windows"), "failed")
        with self.assertRaises(ValueError):
            await self.app.command("testConnections", dict(root=str(self.other), token="wrong", **self.request))
        release = await self.hold()
        self.app.generation += 1
        release.set()
        await asyncio.wait_for(self.app.connection_job, 3)
        self.assertFalse(any(r["done"] and r["token"] == "checking" for r in self.results()))
        self.assertEqual(self.plan(), self.original)

    async def test_expired_or_replaced_connection_cannot_be_saved(self):
        for change in ("replaced", "expired", "changed_policy"):
            with self.subTest(change=change):
                self.sent.clear()
                release = await self.hold()
                async with asyncio.timeout(2):
                    while "gravity" not in self.app.connection_test.reports:
                        await asyncio.sleep(0)
                if change == "replaced":
                    self.app.providers["gravity"] = self.app.providers["gravity"] | dict(available=False)
                elif change == "expired":
                    self.app.providers["gravity"]["readonly"]["at"] -= 61000
                else:
                    self.app.member(self.worker)["write"] = True
                release.set()
                final = await self.finish("checking")
                self.check_outcome(final, "failed")
                self.assertFalse(any(r.get("desktopRevision") for r in final["reports"]))
                self.assertEqual(self.app.state["projectDispatch"]["defaults"]["helperLimit"], 8)

    async def test_regular_repair_supersedes_an_uncommitted_setup(self):
        release = await self.hold()
        initial = self.app.connection_job
        await self.command("testConnections", token="ordinary", repair=True)
        self.assertIsNot(initial, self.app.connection_job)
        await self.command("testConnections", token="ordinary", cancelDesktopSetup=True)
        release.set()
        packet = await self.finish("ordinary")
        self.assertNotIn("desktopSetup", packet)
        self.assertFalse(any(r["done"] and r["token"] == "checking" for r in self.results()))
        self.assertEqual(self.plan(), self.original)

    async def test_preserves_exclusions_collaboration_and_budget_with_an_unselected_outage(self):
        self.engines["cage"].test_connection = AsyncMock(side_effect=OSError("PRIVATE"))
        self.app.preferences["supervisorOnly"] = True
        self.app.member(self.liaison)["role"] = "review"
        self.app.save_project_dispatch(self.options(helperLimit=4, callLimit=17, intent="deliver",
                                                  router=False, teamwork="shared"))
        prior = self.plan()
        self.request["desktopSetup"]["revision"] = prior["revision"]
        result = await self.setup("edited")
        self.check_outcome(result, "applied")
        self.assertEqual(self.plan()["defaults"], prior["defaults"] | dict(helperLimit=0))
        self.assertEqual(self.plan()["members"], prior["members"])
        self.assertNotIn(self.review, self.plan()["members"])
        self.assertNotIn("PRIVATE", json.dumps(result))

    async def test_never_disable_the_only_supervision_for_a_shared_assignment(self):
        self.app.member(self.liaison)["role"] = "review"
        self.app.save_project_dispatch(self.options(teamwork="shared"))
        self.request["desktopSetup"]["revision"] = self.plan()["revision"]
        self.check_outcome(await self.setup("shared"), "failed")
        self.assertEqual(self.plan()["defaults"]["helperLimit"], 8)

    async def test_explicit_undo_never_updates_machine_defaults_or_skips_an_approval(self):
        original = deepcopy(self.app.preferences)
        undo = self.options(helperLimit=4) | dict(expectedRevision=self.original["revision"])
        del undo["projectDefault"]
        await self.command("savePreferences", token="not-project", **undo)
        self.assertFalse(self.sent[-1]["ok"])
        self.assertEqual(self.app.preferences, original)
        with patch.dict(self.app.pending, temporary=({"type": "pending"}, None)):
            await self.command("savePreferences", token="approval", projectDefault=True, **undo)
            self.assertFalse(self.sent[-1]["ok"])
        self.assertEqual(self.plan(), self.original)
