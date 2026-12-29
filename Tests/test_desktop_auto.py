"""Opt-in Desktop handshakes over a disposable project, private socket and stdio MCP."""
import asyncio
import json
import os
from pathlib import Path
import stat
import unittest
from unittest.mock import AsyncMock, patch

if __package__:
    from . import test_desktop_bridge as fixtures
else:
    import test_desktop_bridge as fixtures


@unittest.skipIf(os.name == "nt", "Cage Desktop uses the local Unix socket")
class DesktopAuto(unittest.IsolatedAsyncioTestCase):
    receive = fixtures.DesktopBridge.receive
    command = fixtures.DesktopBridge.command
    decide = fixtures.DesktopBridge.decide
    read = fixtures.DesktopBridge.read
    write = fixtures.DesktopBridge.write
    invoke = fixtures.DesktopBridge.invoke
    project = fixtures.DesktopBridge.project
    open = fixtures.DesktopBridge.open
    reply = fixtures.DesktopBridge.reply
    join = fixtures.DesktopBridge.join

    async def asyncSetUp(self):
        await fixtures.DesktopBridge.asyncSetUp(self)
        self.app.preferences["cageDesktopAuto"] = True
        self.relay = self.app.relay
        self.access = self.engines["cage"].desktop_access = AsyncMock(return_value=True)

    def info(self, **changes):
        return dict(available=False, shared=True, mounted=True, bridge="loaded", bridgeVerified=True,
                    desktopProject=dict(state="ready", project=self.project), guestReady=True,
                    desktopAccount="ready", codeLogin="signed_out", models=[], sessions=[], actions=[]) | changes

    def prepare(self, **changes):
        info = self.info(**changes)
        info["desktopLink"] = self.relay.prepare_desktop(info)
        self.app.providers["cage"] = info
        return info["desktopLink"]

    def pair(self):
        path, = (self.store.directory / "relay-keys").glob("*/pair")
        return path

    async def test_approved_roster_claims_one_message_only_member_without_code(self):
        before = len(self.app.bees)
        self.assertEqual(self.prepare(), "ready")
        path = self.pair()
        key = path.read_text("ascii")
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertEqual(self.prepare(), "ready")
        self.assertEqual(self.pair().read_text("ascii"), key)
        self.assertEqual(len(self.app.bees), before)
        self.assertFalse(self.app.state["peers"])
        self.assertFalse(list(Path(self.app.root).iterdir()))
        peer = await self.invoke(self.mcp, "swarm_roster", project=self.project)
        self.assertRegex(peer["name"], r"^Bee\d+$")
        self.assertFalse(self.app.member(peer["id"])["enabled"])
        self.assertTrue(self.app.state["peers"][peer["id"]]["desktopAuto"])
        self.assertEqual(self.app.snapshot()["providers"]["cage"]["desktopLink"], "paired")
        again = await self.invoke(self.mcp, "swarm_join", name="Bee44", project=self.project)
        self.assertEqual(again["id"], peer["id"])
        self.assertEqual(self.prepare(), "paired")
        self.assertEqual(len(self.app.bees), before + 1)
        self.assertEqual(self.access.await_count, 2)
        self.assertNotIn(key, json.dumps([self.app.snapshot(), self.app.state, self.sent]))
        self.assertNotIn(key.encode(), b"".join(self.rpc_log))
        self.assertTrue(self.decisions.empty() and self.turns.empty())

    async def test_requires_explicit_consent_and_an_available_verified_shared_project(self):
        for options in (dict(cageDesktopAuto=False), dict(cageDesktopAuto=1),
                        dict(privateMode=True), dict(sources=["codex"])):
            with self.subTest(options), patch.dict(self.app.preferences, options):
                self.assertEqual(self.prepare(), "off")
        for changes in (dict(shared=False), dict(mounted=False), dict(mountPending=True),
                        dict(bridge="disabled"), dict(bridgeVerified=False), dict(guestReady=False),
                        dict(desktopProject={"state": "inactive"}), dict(desktopAccount="signed_out")):
            with self.subTest(changes):
                self.assertEqual(self.prepare(**changes), "unavailable")
        self.assertEqual(self.prepare(desktopProject=dict(state="ready", project="../别处")), "conflict")
        self.assertFalse((self.store.directory / "relay-keys").exists())
        self.assertEqual(self.prepare(), "ready")
        slot = self.pair().parent
        await self.relay.close()
        self.assertFalse(list(slot.iterdir()))
        self.assertEqual(self.prepare(), "unavailable")
        self.assertFalse(self.app.state["peers"])

    async def test_first_receive_keeps_manual_approval_for_inference(self):
        self.assertEqual(self.prepare(), "ready")
        key = self.pair().read_text("ascii")
        for request in (dict(op="roster"), dict(op="roster", key="x" * 43),
                        dict(op="receive", key=key, timeout=-1), dict(op="receive", key=key, after=False),
                        dict(op="receive", key=key, after="wrong")):
            with self.assertRaises(ValueError):
                await self.relay.handle(dict(workspace=self.app.root, **request))
        await self.invoke(self.mcp, "swarm_roster", project="子项目 2", fail=True)
        await self.invoke(self.mcp, "swarm_send", project=self.project, to=self.king, text="test", fail=True)
        self.assertTrue(self.decisions.empty())
        await self.join(allow=False, rePair=True)
        self.assertFalse(self.app.state["peers"])
        self.access.assert_not_awaited()
        reply = await self.invoke(self.mcp, "swarm_receive", project=self.project, timeout=0)
        self.assertEqual(reply["messages"], [])
        self.assertEqual(len(self.app.state["peers"]), 1)
        await self.invoke(self.mcp, "swarm_send", project=self.project, to="user", text="test", fail=True)
        self.app.state["trust"], self.app.auto_budget = True, 3
        await self.invoke(self.mcp, "swarm_send", project=self.project, to=self.king, text="test")
        await self.decide("forward", False)
        await fixtures.DesktopBridge.drain(self)
        self.assertTrue(self.turns.empty())

    async def test_only_current_verified_reply_reaches_the_supervisor(self):
        self.assertEqual(self.prepare(), "ready")
        peer = (await self.invoke(self.mcp, "swarm_roster", project=self.project))["id"]
        async with asyncio.timeout(3), asyncio.TaskGroup() as group:
            answer = group.create_task(self.relay.ask(peer, "核对", self.king))
            received = await self.invoke(self.mcp, "swarm_receive", project=self.project, timeout=1)
            message, = received["messages"]
            self.assertEqual(message["text"], "核对")
            args = dict(project=self.project, to=self.king, text="已核对", replyTo=message["id"])
            await self.invoke(self.mcp, "swarm_send", **args)
            await self.invoke(self.mcp, "swarm_send", **args, fail=True)
        self.assertEqual(answer.result(), "已核对")
        self.assertTrue(self.decisions.empty() and self.turns.empty())

    async def test_stale_or_unverified_first_request_never_claims_a_member(self):
        self.assertEqual(self.prepare(), "ready")
        path = self.pair()
        expired = path.read_text("ascii")
        self.relay.reset()
        self.assertFalse(list(path.parent.iterdir()))
        self.assertEqual(self.prepare(), "ready")
        with self.assertRaises(ValueError):
            await self.relay.handle(dict(workspace=self.app.root, op="roster", key=expired))
        self.access.return_value = False
        await self.invoke(self.mcp, "swarm_roster", project=self.project, fail=True)
        self.assertFalse(path.exists())
        self.assertEqual(self.prepare(), "ready")
        checking, release = asyncio.Event(), asyncio.Event()

        async def slow_verify(*args):
            checking.set()
            await release.wait()
            return True

        self.access.side_effect = slow_verify
        rid = await self.write(self.mcp, "tools/call", dict(name="swarm_roster", arguments=dict(project=self.project)))
        await asyncio.wait_for(checking.wait(), 2)
        self.assertEqual(self.prepare(shared=False), "unavailable")
        release.set()
        await self.reply(rid, denied=True)
        self.assertFalse(path.exists())
        self.assertFalse(self.app.state["peers"])

    async def test_interrupted_prepare_rotates_key_and_changed_share_discards_inflight_claim(self):
        from adapters.desktop_link import DesktopLink
        stale = DesktopLink(self.relay)
        self.assertEqual(stale.prepare(self.info()), "ready")
        path = self.pair()
        expired = path.read_text("ascii")
        self.assertEqual(self.prepare(), "ready")
        stale.reset()
        self.assertNotEqual(path.read_text("ascii"), expired)

        async def change_project(*args):
            # Same local folder, but Cage switched from a shared ancestor to
            # the project itself while checking the old plugin request.
            self.assertEqual(self.prepare(desktopProject=dict(state="ready", project="")), "ready")
            return True

        self.access.side_effect = change_project
        await self.invoke(self.mcp, "swarm_roster", project=self.project, fail=True)
        self.assertFalse(self.app.state["peers"])
        self.assertTrue(path.is_file())
        self.assertEqual(self.app.providers["cage"]["desktopLink"], "ready")

    async def listening(self, peer):
        rid = await self.write(self.mcp, "tools/call", dict(
            name="swarm_receive", arguments=dict(project=self.project, timeout=4)))
        async with asyncio.timeout(3):
            while True:
                state = await self.states.get()
                if any(b["id"] == peer and b.get("listening") for b in state["bees"]):
                    return rid

    async def test_sleep_blocks_claim_and_interrupts_receive_without_losing_the_message(self):
        self.assertEqual(self.prepare(cageDesktop="asleep"), "unavailable")
        self.assertEqual(self.prepare(), "ready")
        self.app.desktop = "asleep"
        await self.invoke(self.mcp, "swarm_roster", project=self.project, fail=True)
        self.assertFalse(self.app.state["peers"])
        self.access.assert_not_awaited()
        self.assertEqual(self.prepare(), "unavailable")
        self.app.desktop = "awake"
        self.assertEqual(self.prepare(), "ready")
        peer = (await self.invoke(self.mcp, "swarm_roster", project=self.project))["id"]
        rid = await self.listening(peer)
        self.relay.notify(peer, {"id": "item", "text": "on hold"})
        self.app.desktop = "asleep"
        self.relay.desktop_sleep()
        self.assertIs(self.relay.peer_active(peer), False)
        await self.reply(rid, denied=True)
        self.assertNotIn(peer, self.relay.receiving)
        await self.invoke(self.mcp, "swarm_receive", project=self.project, timeout=0, fail=True)
        self.assertNotIn(b"on hold", b"".join(self.rpc_log))
        self.app.desktop = "awake"
        self.assertEqual(self.prepare(), "paired")
        self.assertIs(self.relay.peer_active(peer), True)
        received = await self.invoke(self.mcp, "swarm_receive", project=self.project, timeout=0)
        self.assertEqual([m["text"] for m in received["messages"]], ["on hold"])
        self.assertEqual(list(self.app.state["peers"]), [peer])

    async def test_revalidate_waiting_receiver_and_disable_existing_auto_peer(self):
        self.assertEqual(self.prepare(), "ready")
        peer = (await self.invoke(self.mcp, "swarm_roster", project=self.project))["id"]
        rid = await self.listening(peer)
        self.access.return_value = False
        answer = asyncio.create_task(self.relay.ask(peer, "private payload", self.king))
        await self.reply(rid, denied=True)
        with self.assertRaises(ValueError):
            await asyncio.wait_for(answer, 2)
        self.assertNotIn(b"private payload", b"".join(self.rpc_log))
        self.assertFalse(self.app.state["peers"][peer]["queue"])
        self.assertNotIn(peer, self.relay.receiving)
        self.access.return_value = True
        for change in (dict(cageDesktopAuto=False), dict(privateMode=True), dict(sources=["codex"])):
            self.assertEqual(self.prepare(), "paired")
            with patch.dict(self.app.preferences, change):
                await self.invoke(self.mcp, "swarm_receive", project=self.project, timeout=0, fail=True)
                await self.invoke(self.mcp, "swarm_leave", project=self.project, fail=True)
                self.assertEqual(self.prepare(), "off")
        self.assertEqual(self.prepare(), "paired")
        await self.invoke(self.mcp, "swarm_leave", project=self.project)
        self.assertEqual(self.prepare(), "revoked")
        self.assertFalse(self.app.state["peers"])
        self.assertFalse(list((self.store.directory / "relay-keys").glob("*/*")))
        manual = await self.join()
        self.assertEqual(self.prepare(), "paired")
        self.assertNotIn("desktopAuto", self.app.state["peers"][manual["id"]])
        self.assertTrue(self.app.state["desktopLinkRevoked"])

    async def test_reopening_projects_restores_only_the_current_pairing_and_honors_removal(self):
        async def switch(project):
            self.project = project
            self.engines["cage"].discover.return_value = self.info()
            await self.app.open(str(self.root / project))
            tasks = self.app.background - set(self.app.observers.values())
            if self.app.changes.task:
                tasks.add(self.app.changes.task)
            await asyncio.wait_for(asyncio.gather(*tasks), 3)
            return self.app.providers["cage"]["desktopLink"]

        first, second = self.project, ""
        self.assertEqual(self.prepare(), "ready")
        unused = self.pair()
        self.assertEqual(await switch(second), "ready")
        self.assertFalse(unused.exists())
        other = (await self.invoke(self.mcp, "swarm_roster"))["id"]
        self.assertEqual(await switch(first), "ready")
        await self.invoke(self.mcp, "swarm_roster", fail=True)
        member = (await self.invoke(self.mcp, "swarm_roster", project=first))["id"]
        self.assertNotEqual(other, member)
        self.assertEqual(await switch(second), "paired")
        self.assertEqual((await self.invoke(self.mcp, "swarm_roster"))["id"], other)
        await self.command("remove", id=other)
        self.assertEqual(await switch(first), "paired")
        self.assertEqual((await self.invoke(self.mcp, "swarm_roster", project=first))["id"], member)
        self.assertEqual(await switch(second), "revoked")
        await self.invoke(self.mcp, "swarm_roster", fail=True)
        self.assertTrue(self.decisions.empty() and self.turns.empty())

    async def test_repair_cannot_replace_auto_member_even_when_disabled(self):
        self.assertEqual(self.prepare(), "ready")
        original = (await self.invoke(self.mcp, "swarm_roster", project=self.project))["id"]
        slot = self.pair().parent
        before = {f.name: f.read_bytes() for f in slot.iterdir()}
        self.assertIs(self.relay.peer_active("unknown"), False)
        for active in (True, False):
            if not active:
                self.app.preferences["cageDesktopAuto"] = False
                await self.relay.close()
                await self.relay.start()
            self.assertIs(self.relay.peer_active(original), active)
            with patch.object(self.app, "approve", new=AsyncMock(return_value=True)) as approval:
                error = await self.invoke(self.mcp, "swarm_join", project=self.project,
                                          name="Bee44", rePair=True, fail=True)
                self.assertIn("成员设置", error)
                self.assertIn("移除", error)
                approval.assert_not_awaited()
            self.assertEqual(list(self.app.state["peers"]), [original])
            self.assertEqual({f.name: f.read_bytes() for f in slot.iterdir()}, before)
        await self.command("remove", id=original)
        self.assertFalse(list(slot.iterdir()))
        self.assertIs(self.relay.peer_active(original), False)
        manual = (await self.join(rePair=True))["id"]
        self.assertIs(self.relay.peer_active(manual), True)
        for options in (dict(sources=["codex"]), dict(privateMode=True)):
            with patch.dict(self.app.preferences, options):
                self.assertIs(self.relay.peer_active(manual), False)
        self.access.assert_awaited_once()
        self.assertTrue(self.turns.empty())

    async def test_auto_claim_during_manual_approval_must_not_create_a_second_member(self):
        self.assertEqual(self.prepare(), "ready")
        args = dict(name="Bee44", project=self.project, rePair=True)
        rid = await self.write(self.mcp, "tools/call", dict(name="swarm_join", arguments=args))
        choice = await asyncio.wait_for(self.decisions.get(), 2)
        self.assertEqual(choice["type"], "join")
        original = (await self.invoke(self.mcp, "swarm_roster", project=self.project))["id"]
        await self.command("approve", id=choice["id"], allow=True)
        await self.reply(rid, denied=True)
        self.assertEqual(list(self.app.state["peers"]), [original])
        self.assertEqual((await self.invoke(self.mcp, "swarm_roster", project=self.project))["id"], original)
        self.assertFalse(self.app.member(original)["enabled"])
        self.assertTrue(self.turns.empty())

    async def test_manual_and_unknown_credentials_are_never_adopted_or_modified(self):
        original = (await self.join())["id"]
        path = self.pair()
        before = path.read_bytes()
        self.assertEqual(self.prepare(), "paired")
        with patch.dict(self.app.preferences, cageDesktopAuto=False):
            self.assertEqual(self.prepare(), "off")
            self.assertEqual((await self.invoke(self.mcp, "swarm_roster", project=self.project))["id"], original)
        self.access.assert_not_awaited()
        self.assertEqual(path.read_bytes(), before)
        await self.command("remove", id=original)
        self.assertEqual(self.prepare(), "revoked")
        self.assertEqual(path.read_bytes(), before)
        self.app.state.pop("desktopLinkRevoked")
        self.assertEqual(self.prepare(), "conflict")
        self.assertEqual(path.read_bytes(), before)
        other = path.with_name("unrelated")
        path.rename(other)
        path.symlink_to(other)
        self.assertEqual(self.prepare(), "conflict")
        self.assertTrue(path.is_symlink())
        path.unlink()
        self.assertEqual(self.prepare(), "ready")
        os.replace(other, path)
        self.relay.reset()
        self.assertEqual(path.read_bytes(), before)
        self.assertEqual(self.prepare(), "conflict")
