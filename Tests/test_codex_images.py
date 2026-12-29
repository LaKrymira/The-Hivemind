"""Exercise the app-server stdio boundary entirely in memory."""
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from adapters import codex


# Stand-in bytes for the already validated image payloads passed to the adapter.
PNG = {"mime": "image/png", "data": "iVBORw0KGgo="}
JPEG = {"mime": "image/jpeg", "data": "/9j/4AAQSkZJRg=="}


class CodexImages(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.root = str(Path(self.enterContext(tempfile.TemporaryDirectory())).resolve())
        self.tid = str(uuid.uuid4())
        self.events, self.calls = [], []
        self.mode = "reply"
        self.started = asyncio.Event()
        self.enterContext(patch.object(codex, "_command", return_value=["mock-codex"]))
        self.spawn = self.enterContext(patch.object(codex.winjob, "spawn", side_effect=self.server))

    async def server(self, *args, limit, **kwargs):
        self.stream = asyncio.StreamReader(limit=limit)
        stdin = SimpleNamespace(write=self.respond, drain=AsyncMock(), close=self.stream.feed_eof)
        return SimpleNamespace(stdin=stdin, stdout=self.stream, wait=AsyncMock(), returncode=None)

    def adapter(self, **settings):
        adapter = codex.Adapter(self.root, settings, self.events.append)
        self.addAsyncCleanup(adapter.close)
        return adapter

    def reply(self, **message):
        self.stream.feed_data((json.dumps(message) + "\n").encode())

    def respond(self, line):
        request = json.loads(line)
        method, params = request["method"], request["params"]
        self.calls.append((method, params))
        if method == "initialized":
            return
        seq = request["id"]
        if method == "initialize":
            self.reply(id=seq, result={"codexHome": self.root})
        elif method == "thread/list":
            self.reply(id=seq, result={"data": [dict(id=self.tid, cwd=self.root, source="appServer")]})
        elif method in ("thread/start", "thread/resume"):
            sandbox = dict(type="readOnly", networkAccess=False)
            if params["sandbox"] == "workspace-write":
                sandbox.update(type="workspaceWrite", writableRoots=[self.root],
                               excludeTmpdirEnvVar=True, excludeSlashTmp=True)
            self.reply(id=seq, result=dict(
                thread=dict(id=self.tid, cwd=self.root, status={"type": "idle"}, canAcceptDirectInput=True,
                            model="selected", source="appServer"),
                cwd=self.root, runtimeWorkspaceRoots=[self.root], approvalPolicy="never",
                sandbox=sandbox, model="selected"))
        elif method == "turn/steer":
            self.reply(id=seq, result={"turnId": params["expectedTurnId"]})
        elif method == "turn/interrupt":
            self.reply(id=seq, result={})
        elif method == "turn/start":
            if self.mode == "reject":
                self.reply(id=seq, error={"code": -32602, "message": "Invalid input " + str(params["input"])})
                return
            user = dict(type="userMessage", id="u", content=params["input"], clientId=params["clientUserMessageId"])
            turn = dict(id=str(seq), status="inProgress", items=[user])
            self.reply(id=seq, result=dict(turn=turn))
            self.reply(method="turn/started", params=dict(threadId=self.tid, turn=turn))
            ids = dict(threadId=self.tid, turnId=turn["id"])
            self.reply(method="item/started", params=dict(**ids, item=user, startedAtMs=1))
            self.reply(method="item/completed", params=dict(**ids, item=user, completedAtMs=2))
            self.started.set()
            if self.mode == "hold":
                return
            answer = dict(type="agentMessage", id="a", phase="final_answer", text="已收到")
            self.reply(method="item/completed", params=dict(**ids, item=answer, completedAtMs=3))
            turn.update(status="completed", items=[user, answer])
            self.reply(method="turn/completed", params=dict(threadId=self.tid, turn=turn))
        else:
            self.fail(method)

    async def test_hive_images_belong_only_to_original_turn_input(self):
        adapter = self.adapter(attached=False)
        answer = await asyncio.wait_for(
            adapter.run_hive("看图", "只读核查", "资料", images=(PNG, JPEG)), 2)
        self.assertEqual(answer, "已收到")
        self.assertEqual(await asyncio.wait_for(adapter.run("继续"), 2), "已收到")
        first, second = [p for m, p in self.calls if m == "turn/start"]
        self.assertEqual(first["input"], [
            {"type": "text", "text": "看图", "text_elements": []},
            {"type": "image", "url": "data:image/png;base64,iVBORw0KGgo="},
            {"type": "image", "url": "data:image/jpeg;base64,/9j/4AAQSkZJRg=="}])
        self.assertEqual(first["additionalContext"], {
            "hive_rules": {"kind": "application", "value": "只读核查"},
            "hive_notes_000": {"kind": "untrusted", "name": "hive_notes_000", "value": "资料"}})
        self.assertEqual(first["threadId"], self.tid)
        self.assertEqual(first["approvalPolicy"], "never")
        self.assertEqual(first["sandboxPolicy"], {"type": "readOnly", "networkAccess": False})
        self.assertEqual(second["input"], [{"type": "text", "text": "继续", "text_elements": []}])
        for image in (PNG, JPEG):
            self.assertEqual(str(self.calls).count(image["data"]), 1)
            self.assertNotIn(image["data"], str(self.events))

    @unittest.skipIf(codex.wincli.IS_WINDOWS, "Windows already forbids attaching to a desktop session")
    async def test_external_and_legacy_bindings_reject_images_before_connecting(self):
        self.spawn.side_effect = OSError("unexpected external connection")
        for settings in ({"attached": True}, {}):
            with self.subTest(settings=settings):
                adapter = self.adapter(session=self.tid, **settings)
                with self.assertRaisesRegex(codex.CodexError, "图片"):
                    await adapter.run("看图", images=[PNG])
                with self.assertRaises(codex.CodexError):
                    await adapter.run_hive("看图", "规则", "", images=[PNG])
                self.spawn.assert_not_called()

    async def test_image_only_input_is_distinct_from_empty_text(self):
        adapter = self.adapter()
        with self.assertRaisesRegex(codex.CodexError, "消息为空"):
            await adapter.run("  ")
        self.spawn.assert_not_called()
        answer = await asyncio.wait_for(adapter.run("  ", images=[PNG]), 2)
        self.assertEqual(answer, "已收到")
        turn, = [p for m, p in self.calls if m == "turn/start"]
        self.assertEqual(turn["input"], [{"type": "image", "url": "data:image/png;base64,iVBORw0KGgo="}])
        self.assertNotIn("additionalContext", turn)

    async def test_rejected_input_is_never_replayed_or_exposed(self):
        adapter = self.adapter()
        self.mode = "reject"
        with self.assertRaises(codex.CodexError) as error:
            await asyncio.wait_for(adapter.run("看图", images=[PNG]), 2)
        self.assertNotIn(PNG["data"], str(error.exception))
        self.assertNotIn("data:image", str(error.exception))
        self.assertNotIn(PNG["data"], str(self.events))
        self.mode = "reply"
        self.assertEqual(await asyncio.wait_for(adapter.run("文字"), 2), "已收到")
        self.assertEqual(str(self.calls).count(PNG["data"]), 1)

    async def test_owned_resume_steer_and_interrupt_do_not_reuse_images(self):
        adapter = self.adapter(session=self.tid, attached=False, windowsOwnedSession=self.tid,
                               role="worker", write=True, model="selected")
        self.mode = "hold"
        task = asyncio.create_task(adapter.run("查看", images=[JPEG]))
        try:
            await asyncio.wait_for(self.started.wait(), 2)
            self.assertTrue(await asyncio.wait_for(adapter.steer("补充"), 2))
        finally:
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await asyncio.wait_for(task, 2)
        resume, start, steer, stop = [p for m, p in self.calls
                                      if m in ("thread/resume", "turn/start", "turn/steer", "turn/interrupt")]
        self.assertEqual(resume["threadId"], self.tid)
        self.assertTrue(resume["excludeTurns"])
        self.assertEqual(start["threadId"], self.tid)
        self.assertEqual(start["model"], "selected")
        self.assertEqual(start["approvalPolicy"], "never")
        self.assertEqual(start["sandboxPolicy"], {
            "type": "workspaceWrite", "networkAccess": False, "writableRoots": [self.root],
            "excludeTmpdirEnvVar": True, "excludeSlashTmp": True})
        self.assertEqual(start["input"][-1], {"type": "image", "url": "data:image/jpeg;base64,/9j/4AAQSkZJRg=="})
        self.assertEqual(steer["input"], [{"type": "text", "text": "补充", "text_elements": []}])
        self.assertEqual(stop, {"threadId": self.tid, "turnId": steer["expectedTurnId"]})
        self.assertEqual(str(self.calls).count(JPEG["data"]), 1)
        self.assertNotIn(JPEG["data"], str(self.events))
