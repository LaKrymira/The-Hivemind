"""Cage Desktop uses its own approved project pairing, independently of Code."""
import unittest
from unittest.mock import patch

if __package__:
    from . import test_workflow as fixtures
else:
    import test_workflow as fixtures


class DesktopPeer(unittest.IsolatedAsyncioTestCase):
    asyncSetUp = fixtures.TestWorkflow.asyncSetUp
    receive = fixtures.TestWorkflow.receive
    open = fixtures.TestWorkflow.open
    command = fixtures.TestWorkflow.command
    edit = fixtures.TestWorkflow.edit
    peer = fixtures.TestWorkflow.peer
    decide = fixtures.TestWorkflow.decide
    file_batch = fixtures.TestWorkflow.file_batch

    def desktop_only(self):
        self.app.providers["cage"] = dict(available=False, shared=True, mounted=True,
            bridge="loaded", desktopAccount="ready", codeLogin="signed_out",
            authIssue="Claude Code 未登录", detail="Claude Code 未登录", sessions=[], actions=[])

    async def test_paired_worker_receives_file_refresh_but_cannot_authorize_code(self):
        self.desktop_only()
        cage = self.engines["cage"]
        peer, auth = await self.peer("Bee2")
        await self.file_batch("paired-only.txt")
        self.assertFalse(cage.refreshed)

        await self.edit(peer, enabled=True)
        await self.file_batch("source.txt", "source.txt", "other.txt")
        self.assertEqual(cage.refreshed, [str(self.root)])
        with self.assertRaisesRegex(ValueError, "Claude Code 未登录"):
            await self.command("send", target=self.review, text="不应调用模型")
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.providers["cage"]["available"])

        await self.app.relay.handle(dict(auth, op="leave"))
        await self.file_batch("after-leave.txt")
        self.assertEqual(cage.refreshed, [str(self.root)])

    async def test_pairing_for_messages_preserves_the_exact_three_person_default(self):
        self.app.preferences["supervisorOnly"] = True
        await self.edit(self.worker, provider="gravity")
        team = [self.king, self.worker, self.liaison]
        defaults = dict(mode="auto", intent="", teamwork="balanced", router=True, helperLimit=0, callLimit=0)
        await self.command("savePreferences", projectDefault=True, dispatchDefaults=defaults,
                           dispatchScope=self.app.public_preferences()["dispatchScope"],
                           leader=self.king, members=team)
        original = self.app.public_preferences()["projectDispatch"]
        self.assertTrue(original["valid"])
        request = dict(root=self.app.root, target="flow", projectRevision=original["revision"],
                       delegate=dict(supervisorOnly=True, privateMode=False, leader=self.king,
                                     intent="", teamwork="balanced", helperLimit=0,
                                     members=team, temporary=[]))
        self.app.check_project_dispatch(request)
        peer, auth = await self.peer("Bee2")
        self.assertFalse(self.app.member(peer)["enabled"])
        self.assertEqual(self.app.public_preferences()["projectDispatch"], original)
        self.app.check_project_dispatch(request)
        with self.assertRaises(ValueError):
            self.app.check_project_dispatch(request | dict(
                delegate=request["delegate"] | dict(members=team + [peer])))
        await self.app.relay.handle(dict(auth, op="leave"))
        self.assertEqual(self.app.public_preferences()["projectDispatch"], original)

        peer, _ = await self.peer("Bee3")
        await self.edit(peer, enabled=True)
        self.assertFalse(self.app.public_preferences()["projectDispatch"]["valid"])
        with self.assertRaises(ValueError):
            self.app.check_project_dispatch(request)
        await self.edit(peer, enabled=False)
        self.assertEqual(self.app.public_preferences()["projectDispatch"], original)
        await self.edit(self.worker, write=True)
        self.assertFalse(self.app.public_preferences()["projectDispatch"]["valid"])
        with self.assertRaises(ValueError):
            self.app.check_project_dispatch(request)
        self.assertTrue(self.turns.empty())

    async def test_file_refresh_requires_current_pairing_source_and_share(self):
        self.desktop_only()
        cage = self.engines["cage"]
        peer, _ = await self.peer("Bee2")
        await self.edit(peer, enabled=True)
        info = self.app.providers["cage"]
        for change in (dict(shared=False), dict(mounted=False), dict(mountPending=True), dict(bridge="disabled")):
            with self.subTest(change=change), patch.dict(info, change):
                await self.file_batch("changed.txt")
                self.assertFalse(cage.refreshed)
        for change in (dict(privateMode=True), dict(sources=["codex", "gravity"])):
            with self.subTest(change=change), patch.dict(self.app.preferences, change):
                await self.file_batch("changed.txt")
                self.assertFalse(cage.refreshed)
        peers = self.app.state["peers"]
        with patch.dict(peers[peer], desktopAuto=True):
            await self.file_batch("inactive.txt")
            self.assertFalse(cage.refreshed)
            with patch.dict(self.app.preferences, cageDesktopAuto=True):
                await self.file_batch("unmatched.txt")
                self.assertFalse(cage.refreshed)
        for record in (None, "invalid", {"client": "cage"}, peers[peer] | {"client": "gravity"},
                       peers[peer] | {"hash": "invalid"}):
            with self.subTest(record=type(record).__name__), patch.dict(peers, {peer: record}):
                await self.app.refresh_cage()
                self.assertFalse(cage.refreshed)
        await self.file_batch("changed.txt")
        self.assertEqual(cage.refreshed, [str(self.root)])
        await self.open(self.other)
        self.desktop_only()
        await self.file_batch("changed.txt")
        self.assertEqual(cage.refreshed, [str(self.root)])
        self.assertTrue(self.turns.empty())
