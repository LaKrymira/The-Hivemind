"""Owner conflict recovery. Only temporary CODEX_HOME and loopback model traffic."""
import asyncio
import os
from pathlib import Path
import select
import tempfile
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from adapters import codex
if __package__:
    from .test_codex import FakeResponses
else:
    from test_codex import FakeResponses


class LocalCodexFixture:
    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = base / "isolated-cli"
        self.home.mkdir()
        self.root = str(base / "临时 项目")
        Path(self.root).mkdir()
        self.other = str(base / "different")
        Path(self.other).mkdir()
        try:
            binary = codex._binary(self.root)
        except codex.CodexError:
            self.skipTest("Codex CLI missing")
        self.server = FakeResponses()
        port = await self.server.start()
        self.addAsyncCleanup(self.server.close)
        self.enterContext(patch.dict(os.environ, {
            "HOME": str(base), "CODEX_HOME": str(self.home), "PATH": "/usr/bin:/bin",
            "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
            "HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9",
        }, clear=True))
        self.enterContext(patch.object(codex, "_binary", return_value=binary))
        self.model = "gpt-6.3-astra"
        (self.home / "config.toml").write_text(
            f'model="{self.model}"\nmodel_provider="fixture"\n[model_providers.fixture]\n'
            f'name="fixture"\nbase_url="http://127.0.0.1:{port}/v1"\nwire_api="responses"\n')
        self.calls, self.events = [], []
        allowed = set()
        original = codex._RPC.call

        async def checked(rpc, method, params, *args, **kw):
            if method != "initialize":
                self.assertEqual(rpc.home, self.home)
            if method in ("thread/resume", "thread/fork", "turn/start", "thread/queue/add"):
                self.assertIn(params["threadId"], allowed)
            if method == "thread/list":
                self.assertIs(params["currentAccountOnly"], True)
                self.assertIs(params["archived"], False)
            self.calls.append((method, params))
            result = await original(rpc, method, params, *args, **kw)
            if method in ("thread/start", "thread/fork", "thread/resume"):
                self.assertEqual(result["modelProvider"], "fixture")
                self.assertEqual(result["cwd"], self.root)
                allowed.add(result["thread"]["id"])
            return result

        self.enterContext(patch.object(codex._RPC, "call", checked))
        self.owner = self.make()
        self.assertEqual(await asyncio.wait_for(self.owner.run("原始问题"), 6), "回执 1")
        self.tid = self.owner.session
        self.assertTrue(self.owner.owns_session)
        self.events.clear()
        self.calls.clear()

    def make(self, **settings):
        adapter = codex.Adapter(self.root, settings, self.events.append)
        self.addAsyncCleanup(adapter.close)
        return adapter


@unittest.skipUnless(hasattr(select, "kqueue"), "Mac kqueue required")
class LocalRecovery(LocalCodexFixture, unittest.IsolatedAsyncioTestCase):
    async def check_branch(self, write):
        branch = self.make(session=self.tid, attached=False, forkOnConflict=True,
                           model=self.model, role="worker" if write else "review", write=True)
        self.assertEqual(await asyncio.wait_for(branch.run("只交给独立分支"), 6), "回执 2")
        self.assertTrue(branch.owns_session)
        self.assertNotEqual(branch.session, self.tid)
        self.assertEqual([e for e in self.events if e["type"] == "session"],
                         [{"type": "session", "id": branch.session, "forkedFrom": self.tid}])
        self.assertIn("回执 1", self.server.requests[1].decode())
        self.assertEqual([(m, p.get("threadId")) for m, p in self.calls
                          if m in ("thread/resume", "thread/fork", "thread/queue/add", "turn/start")],
                         [("thread/resume", self.tid), ("thread/fork", self.tid),
                          ("turn/start", branch.session)])
        fork = next(p for m, p in self.calls if m == "thread/fork")
        turn = next(p for m, p in self.calls if m == "turn/start")
        self.assertEqual(fork["sandbox"], "workspace-write" if write else "read-only")
        self.assertEqual(fork["runtimeWorkspaceRoots"], [self.root])
        self.assertIs(fork["excludeTurns"], True)
        self.assertEqual(fork["model"], self.model)
        self.assertEqual(turn["model"], self.model)
        policy = turn["sandboxPolicy"]
        self.assertIs(policy["networkAccess"], False)
        self.assertEqual(policy["type"], "workspaceWrite" if write else "readOnly")
        if write:
            self.assertEqual(policy["writableRoots"], [self.root])
            self.assertTrue(policy["excludeTmpdirEnvVar"] and policy["excludeSlashTmp"])
        self.assertTrue(codex._writer_busy(self.home, self.tid))
        self.assertTrue(codex._writer_busy(self.home, branch.session))
        self.assertEqual(await asyncio.wait_for(self.owner.run("原窗口继续"), 6), "回执 3")
        self.assertNotIn("回执 2", self.server.requests[2].decode())
        self.assertNotIn("只交给独立分支", self.server.requests[2].decode())
        await branch.close()
        self.assertFalse(branch.owns_session)
        self.assertTrue(codex._writer_busy(self.home, self.tid))
        self.assertFalse(codex._writer_busy(self.home, branch.session))

    async def test_supervisor_keeps_busy_original_without_fork_or_queue(self):
        from common import Store
        from studio import Studio
        app = Studio(lambda packet: None, Store(self.home.parent / "contact-studio"))
        self.addAsyncCleanup(app.close)
        app.state.update(path=self.root)
        member = app.bees[0]
        member.update(session=self.tid, model="", attached=False)
        info = await codex.inspect_session(self.root, self.tid)
        app.providers["codex"] = dict(available=True, sessions=[info])
        self.assertTrue(app.supervisor_only and app.snapshot()["bees"][0]["codexInUse"])
        await app.command("send", dict(root=self.root, target=member["id"], text="只发临时主管问答", token="1"))
        await asyncio.wait_for(asyncio.gather(*app.jobs), timeout=10)
        self.assertEqual(app.state["messages"][-1]["text"], "回执 2")
        self.assertEqual(member["session"], self.tid)
        self.assertTrue(self.owner.owns_session)
        self.assertFalse(app.temporary)
        self.assertEqual([p.get("ephemeral") for m,p in self.calls if m == "thread/start"], [True])
        self.assertFalse(any(m in ("thread/fork","thread/queue/add","thread/resume") for m,_ in self.calls))
        self.assertEqual(await self.owner.run("原对话仍然可以继续"), "回执 3")
        self.assertNotIn("只发临时主管问答", self.server.requests[-1].decode())

    async def test_private_member_in_desktop(self):
        from common import Store
        from studio import Studio
        app = Studio(lambda packet: None, Store(self.home.parent / "studio"))
        self.addAsyncCleanup(app.close)
        app.state.update(path=self.root)
        app.preferences["supervisorOnly"] = False  # Explicit direct member chat retains fork-on-conflict.
        member=app.bees[0]
        member.update(session=self.tid, model='', attached=False)
        info=await codex.inspect_session(self.root, self.tid)
        app.providers['codex']={'available':True,'sessions':[info]}
        self.assertTrue(app.snapshot()['bees'][0].get('codexInUse'))
        for n in range(3):
            app.message('user',member['id'],f'之前未成功的测试消息 {n}',delivery='异常')
        await app.command('send',dict(root=self.root,target=member['id'],text='这次只发给原进度的分支',token='1',interrupt=True))
        await asyncio.wait_for(asyncio.gather(*app.jobs),timeout=10)
        self.assertNotEqual(member['session'],self.tid)
        self.assertTrue(self.owner.owns_session)
        self.assertFalse(member['attached'])
        self.assertFalse(app.snapshot()['bees'][0].get('codexInUse'))
        self.assertEqual(len([m for m,_ in self.calls if m=='thread/fork']),1)
        self.assertEqual(len([m for m,_ in self.calls if m=='thread/queue/add']),0)
        self.assertEqual(len([m for m,_ in self.calls if m=='turn/start']),1)
        self.assertEqual(len(self.server.requests),2)
        self.assertTrue(all(m['delivery']=='异常' for m in app.state['messages'][:3]))
        self.assertEqual(app.state['messages'][-1]['text'],'回执 2')
        self.assertTrue(any('专属分支' in e['text'] for e in app.state['events']))
        app.save()
        self.assertEqual(app.store.load(self.root)['bees'][0]['session'],member['session'])
        self.assertEqual(await self.owner.run('原窗口仍能继续'), '回执 3')
        self.assertNotIn('这次只发给原进度的分支',self.server.requests[-1].decode())
        self.assertNotIn('之前未成功的测试消息',self.server.requests[1].decode())

    async def test_reader_branch(self):
        await self.check_branch(False)

    async def test_worker_branch(self):
        await self.check_branch(True)

    async def test_rejected_binding_does_not_send_or_hold_a_branch(self):
        branch = self.make(session=self.tid, attached=False, forkOnConflict=True)
        rejected = []

        def veto(e):
            if e["type"] == "session":
                rejected.append(e["id"])
                raise RuntimeError("stale binding")

        branch.emit = veto
        with self.assertRaisesRegex(RuntimeError, "stale binding"):
            await asyncio.wait_for(branch.run("不应发送"), 6)
        self.assertEqual(branch.session, self.tid)
        self.assertFalse(branch.owns_session)
        self.assertEqual(len(rejected), 1)
        self.assertFalse(codex._writer_busy(self.home, rejected[0]))
        self.assertTrue(codex._writer_busy(self.home, self.tid))
        self.assertEqual(len(self.server.requests), 1)
        self.assertFalse(any(m in ("turn/start", "thread/queue/add") for m, _ in self.calls))

    async def test_observer_and_inspector_never_claim_writer(self):
        view = self.make(session=self.tid, attached=True, forkOnConflict=True)
        ready = asyncio.Event()
        view.emit = lambda e: ready.set() if "已订阅" in e.get("text", "") else None
        task = asyncio.create_task(view.observe())
        try:
            await asyncio.wait_for(ready.wait(), 6)
            self.assertFalse(view.owns_session)
            opened = await codex.inspect_session(self.root, self.tid)
            self.assertTrue(opened["queueable"])
            self.assertEqual(opened, (await codex.discover(self.root))["sessions"][0])
            with self.assertRaises(codex.CodexError):
                await codex.inspect_session(self.other, self.tid)
            await self.owner.close()
            self.assertFalse(self.owner.owns_session)
            released = await codex.inspect_session(self.root, self.tid)
            self.assertEqual(released["status"], "可接续")
            self.assertFalse(released["queueable"])
            self.assertFalse(codex._writer_busy(self.home, self.tid))
            # A stale positive from a peer exiting immediately before resume
            # must not fork a thread the server can already resume.
            managed = self.make(session=self.tid, attached=False, forkOnConflict=True)
            with patch.object(codex, "_writer_busy", return_value=True):
                self.assertEqual(await asyncio.wait_for(managed.run("接续"), 6), "回执 2")
            self.assertEqual(managed.session, self.tid)
            self.assertFalse(any(m in ("thread/fork", "thread/queue/add") for m, _ in self.calls))
        finally:
            await view.close()
            await asyncio.wait_for(task, 6)


class RecoveryGuards(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = str(self.home)
        self.old, self.new = str(uuid.uuid4()), str(uuid.uuid4())

    def make(self, **settings):
        self.events, self.calls = [], []
        self.reply = {
            "thread": {"id": self.new, "forkedFromId": self.old, "cwd": self.root,
                       "canAcceptDirectInput": True, "status": {"type": "idle"}, "model": "selected"},
            "cwd": self.root, "runtimeWorkspaceRoots": [self.root], "model": "selected",
            "approvalPolicy": "never", "sandbox": {"type": "readOnly", "networkAccess": False},
        }
        self.error = codex._OwnedElsewhere()
        self.fork_error = None
        self.visible = {self.old, self.new}
        spec = {"session": self.old, "attached": False, "forkOnConflict": True, "model": "selected"}
        a = codex.Adapter(self.root, spec | settings, self.events.append)
        a.rpc.start = AsyncMock()
        a.rpc.home = self.home

        async def call(method, params):
            self.calls.append(method)
            if method == "thread/list":
                tid, = params["includedThreadIds"]
                return {"data": [{"id": tid, "cwd": self.root, "historyMode": "paginated",
                                  "model": "selected"}] if tid in self.visible else []}
            if method == "thread/resume":
                raise self.error
            if method == "thread/fork":
                if self.fork_error:
                    raise self.fork_error
                return self.reply
            self.fail("Unexpected RPC " + method)

        a.rpc.call = call
        self.addAsyncCleanup(a.close)
        return a

    async def denied(self, a):
        with self.assertRaises(codex.CodexError):
            await a.run("不要投递")
        self.assertEqual(a.session, self.old)
        self.assertFalse(a.owns_session)
        self.assertFalse(any(e["type"] == "session" for e in self.events))
        self.assertFalse({"turn/start", "thread/queue/add"} & set(self.calls))

    async def test_conflict_requires_exact_server_evidence(self):
        msg = f"thread {self.old} already has an active writer"
        for error in (codex.CodexError("timeout"),
                      codex._rpc_error("thread/resume", {"message": msg, "code": -32600}, self.new),
                      codex._rpc_error("thread/resume", {"message": msg, "code": -32603}, self.old),
                      codex._rpc_error("thread/resume", {"message": "unknown active writer", "code": -32600}, self.old)):
            with self.subTest(error=str(error)):
                a = self.make()
                self.error = error
                with patch.object(codex, "_writer_busy", return_value=True):
                    await self.denied(a)
                self.assertEqual(self.calls, ["thread/list", "thread/resume"])

    async def test_missing_opt_in_unknown_lock_and_unrelated_account(self):
        for options in ({"attached": None}, {"attached": 0}, {"forkOnConflict": 1},
                        {"forkOnConflict": False}, {"forkOnConflict": None}):
            with self.subTest(options=options):
                await self.denied(self.make(**options))
                self.assertNotIn("thread/fork", self.calls)
        a = self.make()
        self.visible.clear()
        await self.denied(a)
        self.assertEqual(self.calls, ["thread/list"])
        a = self.make()
        locks = self.home / "thread-writer-locks"
        locks.mkdir()
        (locks / (self.old + ".lock")).symlink_to(self.home)
        self.assertIsNone(codex._writer_busy(self.home, self.old))
        self.assertFalse(codex._session_row(a.rpc, {"id": self.old, "historyMode": "paginated"})["queueable"])
        await self.denied(a)
        self.assertEqual(self.calls, ["thread/list"])

    async def test_explicit_external_queue_ignores_recovery_policy(self):
        a = self.make(attached=True)
        with patch.object(codex, "_writer_busy", return_value=True), patch.object(a, "_subscribe") as sub:
            await a._connect()
        sub.assert_called_once()
        self.assertEqual(self.calls, ["thread/list"])
        self.assertEqual(a.session, self.old)
        self.assertFalse(a.owns_session)

    async def test_invalid_branch_receipts_are_never_used(self):
        for section, key, invalid in (
                ("thread", "id", self.old), ("thread", "forkedFromId", self.new),
                ("thread", "canAcceptDirectInput", None), ("thread", "model", "changed"),
                ("thread", "cwd", "/"), ("thread", "status", {"type": "active"}),
                ("sandbox", "type", "dangerFullAccess"), ("sandbox", "networkAccess", True),
                ("sandbox", "networkAccess", None), (None, "approvalPolicy", "on-request"),
                (None, "model", "changed"), (None, "runtimeWorkspaceRoots", [self.root, "/"]),
                (None, "thread", None)):
            with self.subTest(section=section, key=key):
                a = self.make()
                dest = self.reply[section] if section else self.reply
                dest[key] = invalid
                await self.denied(a)
                self.assertEqual(self.calls.count("thread/fork"), 1)
        a = self.make()
        self.visible.remove(self.new)
        await self.denied(a)
        self.assertEqual(self.calls[-1], "thread/list")
        a = self.make()
        self.fork_error = codex.CodexError("timeout")
        await self.denied(a)
        self.assertEqual(self.calls, ["thread/list", "thread/resume", "thread/fork"])


if __name__ == "__main__":
    unittest.main()
