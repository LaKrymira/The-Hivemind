"""Offline checks of the preference bridge and per-project dispatch presets."""
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from common import Store
from studio import Studio
if __package__:
    from . import test_workflow as fixtures, test_automatic as auto
else:
    import test_workflow as fixtures, test_automatic as auto


DEFAULTS = dict(mode="auto", intent="", teamwork="balanced", router=True, helperLimit=None, callLimit=0)
CUSTOM = dict(mode="full", intent="deliver", teamwork="shared", router=False, helperLimit=4, callLimit=7)


class DispatchPreferences(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        home = tempfile.TemporaryDirectory()
        self.addCleanup(home.cleanup)
        self.store = Store(Path(home.name) / "state")
        self.messages = []
        self.app = self.client()

    def client(self):
        app = Studio(self.messages.append, self.store, interactive=True)
        async def shutdown():
            if not app.closed:
                await app.close()
        self.addAsyncCleanup(shutdown)
        return app

    async def save(self, **params):
        self.messages.clear()
        await self.app.command("savePreferences", params)
        return next(msg for msg in self.messages if msg["type"] == "preferencesResult")

    async def project(self):
        await self.app.command("setSources", dict(sources=["local"]))
        self.assertTrue((await self.save(preferences=dict(
            local=dict(enabled=True, model="offline"), dispatchDefaults=CUSTOM)))["ok"])
        for name in ("one", "two"):
            (self.store.directory.parent / name).mkdir()
        await self.app.open(str(self.store.directory.parent / "one"))
        return dict(root=self.app.root, token="project", projectDefault=True,
                    dispatchScope=self.app.public_preferences().get("dispatchScope"),
                    dispatchDefaults=DEFAULTS, leader=self.app.bees[0]["id"],
                    members=[b["id"] for b in self.app.bees[:2]])

    async def test_project_survives_restart_but_never_follows_a_roster_copy(self):
        request = await self.project()
        machine = self.app.preference_file.read_bytes()
        reply = await self.save(**request)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual((reply["operation"], reply["token"]), ("dispatch", "project"))
        self.assertEqual(self.app.preference_file.read_bytes(), machine)
        saved = reply["preferences"]["projectDispatch"]
        self.assertTrue(saved["valid"])
        self.assertEqual(saved["defaults"], DEFAULTS)
        self.assertEqual(saved["members"], request["members"])
        self.assertEqual(saved["leader"], request["leader"])
        self.assertFalse(self.app.snapshot()["runs"])
        self.assertFalse(list(Path(self.app.root).iterdir()))
        await self.app.open(str(self.store.directory.parent / "two"), copy_from=request["root"])
        self.assertIsNone(self.app.public_preferences()["projectDispatch"])
        self.assertFalse((await self.save(**request))["ok"])
        await self.app.close()
        self.app = self.client()
        await self.app.open(request["root"])
        self.assertEqual(self.app.snapshot()["preferences"]["projectDispatch"], saved)
        reply = await self.save(root=self.app.root, projectDefault=True, dispatchDefaults=None)
        self.assertTrue(reply["ok"])
        self.assertIsNone(reply["preferences"]["projectDispatch"])
        self.assertEqual(reply["preferences"]["dispatchDefaults"], CUSTOM)
        self.assertNotIn("projectDispatch", self.store.load(request["root"]))
        self.assertEqual(self.app.preference_file.read_bytes(), machine)

    async def test_session_transfer_budget_expires_without_forgetting_the_project(self):
        request = await self.project()
        await self.app.command("trust", dict(root=self.app.root, on=True))
        request["dispatchScope"] = self.app.dispatch_scope()
        self.assertTrue((await self.save(**request))["ok"])
        await self.app.close()
        self.app = self.client()
        await self.app.open(request["root"])
        self.assertFalse(self.app.state["trust"])
        self.assertTrue(self.app.public_preferences()["projectDispatch"]["valid"])

    async def test_bad_project_data_does_not_break_machine_preferences_or_reuse_old_scope(self):
        request = await self.project()
        self.assertTrue((await self.save(**request))["ok"])
        path = self.store.path(self.app.root)
        machine, contents = self.app.preference_file.read_bytes(), path.read_bytes()
        for change in (dict(members=["unknown"]), dict(members=request["members"] * 2),
                       dict(members=[]), dict(leader=request["members"][1]), dict(dispatchScope="stale"),
                       dict(projectDefault=1), dict(dispatchDefaults=DEFAULTS | dict(shareFollow=True))):
            with self.subTest(change=change):
                self.assertFalse((await self.save(**(request | change)))["ok"])
        prior = self.app.public_preferences()
        with patch.object(self.store, "save", side_effect=OSError("offline")):
            self.assertFalse((await self.save(**(request | dict(dispatchDefaults=None))))["ok"])
        self.assertEqual(self.app.public_preferences(), prior)
        self.assertEqual((self.app.preference_file.read_bytes(), path.read_bytes()), (machine, contents))
        await self.app.close()
        data = json.loads(path.read_bytes())
        data["projectDispatch"]["defaults"]["callLimit"] = "bad"
        path.write_text(json.dumps(data), encoding="utf8")
        self.app = self.client()
        await self.app.open(request["root"])
        self.assertIsNone(self.app.snapshot()["preferences"]["projectDispatch"])
        self.assertEqual(self.app.public_preferences()["dispatchDefaults"], CUSTOM)

    async def test_remembering_does_not_duplicate_the_pending_project_write(self):
        request = await self.project()
        await self.app.command("layout", dict(root=self.app.root, points={request["leader"]:[12, 30]}))
        pending = self.app.save_handle
        self.assertIsNotNone(pending)
        with patch.object(self.store, "save", wraps=self.store.save) as writes:
            for _ in range(2):
                self.assertTrue((await self.save(**request))["ok"])
            self.assertEqual(writes.call_count, 1)
            self.assertTrue(pending.cancelled())
        disk = self.store.load(self.app.root)
        self.assertEqual(disk["positions"], self.app.state["positions"])
        self.assertIn("projectDispatch", disk)

    async def test_quick_send_is_bound_to_the_selected_team_and_exact_budget(self):
        request = await self.project()
        preset = DEFAULTS | dict(intent="deliver", callLimit=8)
        reply = await self.save(**(request | dict(dispatchDefaults=preset)))
        saved = reply["preferences"]["projectDispatch"]
        policy = dict(privateMode=False, supervisorOnly=True, members=request["members"])
        delegate = dict(**policy, leader=request["leader"], temporary=request["members"],
                        helperLimit=0, intent="deliver", teamwork="balanced", callLimit=8)
        command = dict(target="flow", root=self.app.root, projectRevision=saved["revision"],
                       delegate=delegate, text="offline")
        self.app.check_project_dispatch(command)
        follow = command | dict(delegate=delegate | dict(follow="previous"))
        with self.assertRaises(ValueError):
            self.app.check_project_dispatch(follow)
        owner = request["leader"]
        run = dict(id="previous", end=1, leader=owner, participants={owner:dict(provider="local")})
        with patch.dict(self.app.state, runs=[run]):
            self.app.check_project_dispatch(follow)
            for change in [dict(leader="another"), dict(participants={owner:dict(provider="codex")}),
                           dict(participants={}), dict(end=0)]:
                with patch.dict(run, change), self.assertRaises(ValueError):
                    self.app.check_project_dispatch(follow)
        for change in (dict(target="other"), dict(root="other"), dict(projectRevision=None),
                       dict(projectRevision="old"), dict(flow={}), dict(delegate=None)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.app.check_project_dispatch(command | change)
        for change in (dict(privateMode=True), dict(supervisorOnly=False), dict(helperLimit=8),
                       dict(teamwork="shared"), dict(members=request["members"][:1]),
                       dict(callLimit=0), dict(callLimit=True), dict(leader=request["members"][1]),
                       dict(shareFollow=True), dict(temporary=[]), dict(intent="edit")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.app.check_project_dispatch(command | dict(delegate=delegate | change))
        self.app.bees[0]["usage"] = dict(total=25)
        self.app.bees[0]["session"] = "managed-session"
        self.assertTrue(self.app.public_preferences()["projectDispatch"]["valid"])
        worker = self.app.bees[1]
        for key, changed in (("model","other"), ("provider","codex"), ("role","review"),
                             ("parent","other"), ("write",True), ("enabled",False), ("attached",True)):
            with self.subTest(key=key), patch.dict(worker, {key:changed}):
                self.assertFalse(self.app.public_preferences()["projectDispatch"]["valid"])
                with self.assertRaises(ValueError):
                    self.app.check_project_dispatch(command)
        self.app.preferences["local"]["baseURL"] = "http://localhost:9999/v1"
        with self.assertRaises(ValueError):
            self.app.check_project_dispatch(command)
        self.assertFalse(self.app.snapshot()["runs"])

    async def test_pipeline_never_reuses_history_sharing_or_external_consent(self):
        request = await self.project()
        members = [b["id"] for b in self.app.bees]
        request.update(members=members, dispatchDefaults=CUSTOM)
        reply = await self.save(**request)
        saved = reply["preferences"]["projectDispatch"]
        flow = dict(members=members, primary="", temporary=members, privateMode=False, supervisorOnly=True)
        command = dict(target="flow", root=self.app.root, projectRevision=saved["revision"], flow=flow)
        self.app.check_project_dispatch(command)
        for change in (dict(follow="prior"), dict(members=members[1:]), dict(temporary=[]), dict(primary=members[0])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.app.check_project_dispatch(command | dict(flow=flow | change))
        self.app.bees[1].update(attached=True, session="private-session")
        request.update(dispatchScope=self.app.public_preferences()["dispatchScope"])
        reply = await self.save(**request)
        saved = reply["preferences"]["projectDispatch"]
        self.assertNotIn("private-session", str(saved))
        with self.assertRaises(ValueError):
            self.app.check_project_dispatch(command | dict(projectRevision=saved["revision"]))
        self.app.bees[1]["session"] = "new-session"
        self.assertFalse(self.app.public_preferences()["projectDispatch"]["valid"])

    async def test_defaults_survive_restart_and_unrelated_legacy_saves(self):
        await self.app.command("setSources", dict(sources=["local"]))
        self.assertEqual(self.app.snapshot()["preferences"].get("dispatchDefaults"), DEFAULTS)
        prefs = dict(local=dict(enabled=True, model="offline-model"), privateMode=True)
        reply = await self.save(preferences=prefs | dict(dispatchDefaults=CUSTOM))
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(reply["preferences"]["dispatchDefaults"], CUSTOM)
        reply = await self.save(preferences=prefs | dict(accent="mint"))
        self.assertTrue(reply["ok"], reply)
        await self.app.close()
        self.app = self.client()
        loaded = self.app.snapshot()["preferences"]
        self.assertEqual(loaded["dispatchDefaults"], CUSTOM)
        self.assertEqual(loaded["accent"], "mint")
        self.assertTrue(loaded["privateMode"])
        self.assertNotIn("dispatchDefaults", self.app.with_settings(dict(provider="local"))["settings"])
        reply = await self.save(preferences=prefs | dict(dispatchDefaults=DEFAULTS))
        self.assertEqual(reply["preferences"]["dispatchDefaults"], DEFAULTS)

    async def test_reject_invalid_fields_and_never_persist_confirmation_scope(self):
        await self.app.command("setSources", dict(sources=["local"]))
        settings = dict(local=dict(enabled=True, model="offline-model"), privateMode=True)
        self.assertTrue((await self.save(preferences=settings | dict(dispatchDefaults=CUSTOM)))["ok"])
        original = self.app.preference_file.read_bytes()
        invalid = [None, {}, [], False]
        for key, values in {
            "mode": ("direct", []), "intent": ("write", None), "teamwork": ("all", True),
            "router": (0, "yes", None), "helperLimit": (-1, 3, 17, 1.0, True, "2"),
            "callLimit": (-1, 129, 2.5, False, "7", None),
            "members": (["worker-id"],), "leader": ("worker-id",), "shareFollow": (True,),
            "attachments": (["local-file"],), "privateMode": (False,), "write": (True,),
        }.items():
            invalid.extend(CUSTOM | {key: value} for value in values)
        for dispatch in invalid:
            with self.subTest(dispatch=dispatch):
                reply = await self.save(preferences=settings | dict(dispatchDefaults=dispatch))
                self.assertFalse(reply["ok"])
                self.assertEqual(self.app.preference_file.read_bytes(), original)
                self.assertEqual(self.app.public_preferences()["dispatchDefaults"], CUSTOM)

    async def test_remember_from_confirmation_changes_only_the_six_controls(self):
        await self.app.command("setSources", dict(sources=["local"]))
        prefs = dict(local=dict(enabled=True, model="private-model"), accent="mint",
                     privateMode=True, supervisorOnly=False, trimInternal=False)
        self.assertTrue((await self.save(preferences=prefs))["ok"])
        original = self.app.public_preferences()
        request = dict(root=self.app.root, dispatchDefaults=CUSTOM, token="save-from-sheet")
        reply = await self.save(**request)
        self.assertTrue(reply["ok"], reply)
        self.assertEqual(reply["operation"], "dispatch")
        self.assertEqual(reply["token"], "save-from-sheet")
        self.assertEqual(reply["preferences"], original | dict(dispatchDefaults=CUSTOM))
        for change in [dict(root="another-room"), dict(dispatchDefaults=CUSTOM | dict(callLimit=129)),
                       dict(dispatchDefaults=CUSTOM | dict(shareFollow=True))]:
            self.assertFalse((await self.save(**(request | change)))["ok"])
        self.assertFalse(self.app.snapshot()["runs"])
        await self.app.close()
        self.app = self.client()
        self.assertEqual(self.app.public_preferences(), original | dict(dispatchDefaults=CUSTOM))


class ProjectDispatch(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TestWorkflow.asyncSetUp
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    turn = fixtures.TestWorkflow.turn
    edit = fixtures.TestWorkflow.edit
    drain = fixtures.TestWorkflow.drain

    async def test_two_sends_across_drag_and_managed_session_then_role_change(self):
        members = [self.king, self.worker]
        await self.command("savePreferences", projectDefault=True,
                           dispatchScope=self.app.snapshot()["preferences"]["dispatchScope"],
                           dispatchDefaults=DEFAULTS | dict(intent="deliver", callLimit=6),
                           leader=self.king, members=members)
        preset = self.app.snapshot()["preferences"]["projectDispatch"]
        delegate = dict(leader=self.king, members=members, temporary=[self.worker], supervisorOnly=False,
                        privateMode=False, intent="deliver", teamwork="balanced", helperLimit=0, callLimit=6)
        params = dict(target="flow", projectRevision=preset["revision"], delegate=delegate, text="核对入口")
        for changed in (dict(projectRevision="old"), dict(delegate=delegate | dict(callLimit=0))):
            with self.assertRaisesRegex(ValueError, "项目默认"):
                await self.command("send", **(params | changed))
        self.assertFalse(self.app.snapshot()["messages"])
        for i in range(2):
            await self.command("send", **params)
            plan = await self.turn(self.king)
            if not i:
                plan.event("session", id="managed-session")
                await self.command("layout", points={self.worker:[13, 21], self.review:[4, 21]})
            plan.finish(auto.proposal(auto.step("work", self.worker) | dict(deliverable="入口说明"),
                                      intent="deliver"))
            (await self.turn(self.worker)).finish("入口已核对")
            (await self.turn(self.king)).finish("核对完成")
            await self.drain()
            self.assertEqual(self.app.snapshot()["preferences"]["projectDispatch"], preset)
            self.assertEqual(self.app.member(self.king)["session"], "managed-session")
        await self.edit(self.worker, role="review")
        self.assertFalse(self.app.public_preferences()["projectDispatch"]["valid"])
        with self.assertRaisesRegex(ValueError, "项目默认"):
            await self.command("send", **params)
        self.assertEqual(len(self.app.state["runs"]), 2)
        self.assertTrue(self.turns.empty())

    async def test_saved_router_preserves_worker_scope_and_supervisor_approval(self):
        self.app.preferences["supervisorOnly"] = True
        await self.edit(self.worker, write=True)
        router = await self.edit(role="router")
        members = [self.king, self.worker, self.review, router]
        await self.command("savePreferences", projectDefault=True,
                           dispatchScope=self.app.snapshot()["preferences"]["dispatchScope"],
                           dispatchDefaults=DEFAULTS | dict(intent="edit"), leader=self.king, members=members)
        preset = self.app.snapshot()["preferences"]["projectDispatch"]
        delegate = dict(leader=self.king, members=members, temporary=members[1:], supervisorOnly=True,
                        privateMode=False, intent="edit", teamwork="balanced", helperLimit=2)
        for excess in (4, 16):
            with self.assertRaisesRegex(ValueError, "项目默认"):
                await self.command("send", target="flow", text="准备说明并核实",
                                   projectRevision=preset["revision"], delegate=delegate | dict(helperLimit=excess))
        self.assertTrue(self.turns.empty())
        path = self.root / "proof.txt"
        await self.command("send", target="flow", text="准备说明并核实",
                           projectRevision=preset["revision"], delegate=delegate)
        run = self.app.pipeline
        self.assertEqual(run["helperLimit"], 2)
        (await self.turn(router)).finish(auto.proposal(
            auto.step("work", self.worker) | dict(deliverable="说明文件"),
            auto.step("review", self.review, "work"), intent="edit"))
        worker = await self.turn(self.worker)
        self.assertFalse(worker.bee["write"])
        worker.finish(fixtures.offer(path.name, "checked"))
        (await self.turn(self.review)).finish(fixtures.vote(run))
        supervisor = await self.turn(self.king)
        self.assertFalse(path.exists())
        supervisor.finish(fixtures.vote(run, answer="文件已核对"))
        await self.drain()
        self.assertEqual(path.read_text(), "checked")
        self.assertEqual(run["approval"]["status"], "published")
        self.assertTrue(self.app.public_preferences()["projectDispatch"]["valid"])
        self.assertTrue(self.turns.empty())
