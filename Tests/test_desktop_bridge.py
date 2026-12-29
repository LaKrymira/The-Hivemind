"""Offline Desktop MCP client → real Studio approval and Supervisor handoff."""
import asyncio
import json
import os
import unittest
from unittest.mock import AsyncMock, patch

if __package__:
    from . import test_cage, test_workflow
else:
    import test_cage, test_workflow


@unittest.skipIf(os.name == "nt", "Cage Desktop uses the local Unix socket")
class DesktopBridge(unittest.IsolatedAsyncioTestCase):
    # Keep the Studio and its real socket. Only model turns and the user's
    # approval decisions are synthetic. Use the actual shipped stdio plugin.
    receive = test_workflow.TestWorkflow.receive
    command = test_workflow.TestWorkflow.command
    decide = test_workflow.TestWorkflow.decide
    edit = test_workflow.TestWorkflow.edit
    turn = test_workflow.TestWorkflow.turn
    drain = test_workflow.TestWorkflow.drain
    read = test_cage.TestBridge.read
    write = test_cage.TestBridge.write
    invoke = test_cage.TestBridge.invoke
    project = "中文 工作区/子项目 2"

    async def open(self, base):
        # The plugin opens the shared ancestor. The same last component also
        # exists directly below it, so guessing the basename must be rejected.
        room = base / self.project
        room.mkdir(parents=True)
        (base / room.name).mkdir()
        await test_workflow.TestWorkflow.open(self, room)

    async def asyncSetUp(self):
        await test_workflow.TestWorkflow.asyncSetUp(self)
        self.app.preferences["supervisorOnly"] = True
        self.engines["cage"].discover = AsyncMock(return_value=dict(
            available=False, shared=True, mounted=True, desktopAccount="ready", bridge="loaded",
            cageDesktop="awake", codeLogin="signed_out", authIssue="Claude Code 未登录",
            detail="Claude Code 未登录", sessions=[], models=[], actions=[]))
        await self.app.discover("cage")
        await self.app.relay.start()
        self.request_id, self.rpc_log = 0, []
        with patch.dict(os.environ, HOME=str(self.tmp), SWARM_STUDIO_HOME=str(self.store.directory), clear=True):
            self.mcp = await test_cage.TestBridge.start_mcp(self, "cage")
        rid = await self.write(self.mcp, "initialize", {"protocolVersion": "2025-06-18"})
        self.assertEqual((await self.read(self.mcp))["id"], rid)
        await self.write(self.mcp, "notifications/initialized", {}, True)

    async def reply(self, rid, *, denied=False):
        packet = await self.read(self.mcp)
        self.assertEqual(packet["id"], rid)
        body = packet["result"]
        self.assertIs(body["isError"], denied)
        if not denied:
            return json.loads(body["content"][0]["text"])

    async def join(self, allow=True, **options):
        args = dict(name="Bee44", project=self.project, **options)
        rid = await self.write(self.mcp, "tools/call", dict(name="swarm_join", arguments=args))
        choice = await self.decide("join", allow)
        self.assertEqual((choice["client"], choice["name"]), ("cage", "Bee44"))
        return await self.reply(rid, denied=not allow)

    async def test_nested_desktop_reply_reaches_supervisor_without_a_code_login(self):
        peer = (await self.join())["id"]
        roster = await self.invoke(self.mcp, "swarm_roster", project=self.project)
        self.assertEqual(roster["id"], peer)
        self.assertFalse(self.app.member(peer)["enabled"])
        await self.edit(peer, enabled=True)
        for ident in (self.worker, self.review, self.liaison):
            await self.edit(ident, enabled=False)
        rid = await self.write(self.mcp, "tools/call", dict(
            name="swarm_receive", arguments=dict(project=self.project, timeout=4)))
        async with asyncio.timeout(3):
            while True:
                state = await self.states.get()
                if any(b["id"] == peer and b.get("listening") for b in state["bees"]):
                    break
        self.assertFalse(state["providers"]["cage"]["available"])
        self.assertEqual(state["providers"]["cage"]["codeLogin"], "signed_out")
        await self.command("send", target="flow", text="整理材料")
        (await self.turn(self.king)).finish(f"[[assign:{peer}]] 核对材料")
        message, = (await self.reply(rid))["messages"]
        self.assertIn("核对材料", message["text"])
        args = dict(project=self.project, to=message["from"], text="桌面已核对")
        await self.invoke(self.mcp, "swarm_send", replyTo="wrong", fail=True, **args)
        self.assertTrue(self.turns.empty())
        posted = await self.invoke(self.mcp, "swarm_send", replyTo=message["id"], **args)
        self.assertEqual(posted["status"], "已回复")
        await self.invoke(self.mcp, "swarm_send", replyTo=message["id"], fail=True, **args)
        final = await self.turn(self.king)
        self.assertIn(args["text"], final.prompt)
        final.finish("主管已汇总")
        await self.drain()
        self.assertEqual(self.app.state["runs"][0]["status"], "done")
        self.assertEqual([(m["from"], m["text"]) for m in self.app.state["messages"] if m["to"] == "user"],
                         [(self.king, "主管已汇总")])
        self.assertTrue(self.turns.empty())

    async def test_wrong_project_and_revoked_pairing_cannot_silently_rejoin(self):
        await self.invoke(self.mcp, "swarm_join", name="Bee44", project="子项目 2", fail=True)
        self.assertTrue(self.decisions.empty())
        await self.join(allow=False)
        self.assertFalse(self.app.state["peers"])
        original = (await self.join())["id"]
        await self.command("remove", id=original)
        await self.invoke(self.mcp, "swarm_roster", project=self.project, fail=True)
        await self.invoke(self.mcp, "swarm_join", name="Bee44", project=self.project, fail=True)
        self.assertTrue(self.decisions.empty())
        replacement = (await self.join(rePair=True))["id"]
        self.assertNotEqual(replacement, original)
        await self.invoke(self.mcp, "swarm_leave", project=self.project)
        self.assertFalse(self.app.state["peers"])
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())
