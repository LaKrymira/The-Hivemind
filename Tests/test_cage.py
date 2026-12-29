"""No live accounts: exercise the Cage app boundaries and the real local event socket."""

import asyncio
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import AsyncMock, patch

from adapters import cage
from CagePlugin import server
from relay import Relay

SESSION = "7df526c8-8f26-43dc-ba96-51acd6b259d1"


class LocalCageFixture:
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.path = Path(tmp.name).resolve()
        self.work = self.path / "work 两"
        self.work.mkdir()
        self.data = self.path / "user"
        self.data.mkdir(mode=0o700)
        self.env = patch.dict(os.environ, {"SWARM_STUDIO_HOME": str(self.data)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.status = {"ready": True, "vm_running": True, "network_open": True,
                       "projects": [str(self.work)]}
        self.events = []
        self.bee = {"role": "review", "model": "sonnet", "write": True}
        # A tiny substitute for the Cage binary uses real subprocess pipes.
        self.cli = self.path / "fake-cage"
        self.cli.write_text("#!" + sys.executable + "\n" + textwrap.dedent("""
            import json,os,sys,time
            from pathlib import Path
            args=sys.argv[1:]
            def send(**kwargs): print(json.dumps(kwargs),flush=True)
            home=Path(os.environ['SWARM_STUDIO_HOME'])
            cwd=os.getcwd()
            if args[0]=='agent':
                if args[1:]==["call","claude-accounts.get"]:
                    send(status='completed',data=dict(default_account='test',accounts=[
                        dict(id='test',enabled=True,status='ready')]))
                    sys.exit(0)
                assert args[1:]==["call","status"]
                send(status='completed',data={'ready':True,'vm_running':True,'network_open':True,'projects':[str(home.parent/'work 两')]})
            elif args[0]=='run':
                assert args[1:]==['--here','/bin/pwd','-P']
                print(cwd)
            elif args[0]=='claude':
                assert '--strict-mcp-config' in args and '--restricted' in args
                assert '--dangerously-skip-permissions' not in args
                assert args[args.index('--permission-prompts')+1]=='none'
                sid='7df526c8-8f26-43dc-ba96-51acd6b259d1'
                data=json.loads(sys.stdin.readline())
                content=data['message']['content']
                assert content not in args
                if content=='followup':
                    assert args[args.index('--resume')+1]==sid
                    assert data['session_id']==sid
                if content=='temporary':
                    assert '--no-session-persistence' in args
                    assert '--resume' not in args and data['session_id']==''
                    for flag in ('--tools','--allowedTools'):
                        assert 'Agent' not in args[args.index(flag)+1]
                print('opaque non-json diagnostic',flush=True)
                send(type='system',subtype='init',session_id=sid,cwd=cwd)
                if content=='hold':
                    time.sleep(20)
                if content=='bad':
                    print('secret diagnostics',file=sys.stderr)
                    sys.exit(1)
                send(type='stream_event',event={'type':'content_block_delta','delta':{'type':'text_delta','text':'ok'}})
                usage={'sonnet':{'inputTokens':40,'outputTokens':10}} if content=='temporary' else {}
                send(type='result',subtype='success',is_error=False,session_id=sid,result='success '+content,
                     modelUsage=usage)
                if content=='nonzero':
                    sys.exit(1)
            else:
                sys.exit(8)
        """))
        self.cli.chmod(0o700)
        binpatch = patch.object(cage, "_binary", return_value=str(self.cli))
        binpatch.start()
        self.addCleanup(binpatch.stop)

    def adapter(self, **params):
        return cage.Adapter(str(self.work), {**self.bee, **params}, self.events.append)


class CageTest(LocalCageFixture, unittest.IsolatedAsyncioTestCase):
    async def test_stream_resume_and_scope(self):
        nested = self.work / "子目录"
        nested.mkdir()
        bee = cage.Adapter(str(nested), self.bee, self.events.append)
        msg = "第一行\n第二行 ' \" ; 测试消息内容"
        self.assertEqual(await bee.run(msg), "success " + msg)
        self.assertEqual(await bee.run("followup"), "success followup")
        self.assertEqual(bee.session, SESSION)
        self.assertEqual([e["text"] for e in self.events if e["type"] == "delta"], ["ok", "ok"])
        self.assertFalse(await bee.steer("请排队"))
        self.assertNotIn("non-json", str(self.events))
        self.assertEqual(cage._known(self.work), {})
        self.assertIn(SESSION, cage._known(nested))
        meta = cage._session_file(nested)
        self.assertEqual(stat.S_IMODE(meta.stat().st_mode), 0o600)
        self.assertNotIn("followup", meta.read_text())
        self.assertFalse(any(nested.iterdir()))
        await bee.close()
        with self.assertRaises(cage.CageError):
            await bee.run("closed")
        with self.assertRaises(cage.CageError):
            await self.adapter(session=SESSION).run("wrong project")
        saved = cage.Adapter(str(nested), {**self.bee, "session": SESSION}, self.events.append)
        self.assertEqual(await saved.run("followup"), "success followup")

    async def test_safety_and_errors(self):
        self.assertFalse(cage._enrolled(self.work.parent / "work 两2", self.status))
        with self.assertRaises(cage.CageError):
            cage._workspace("/")
        read = cage._command(self.bee, "")
        self.assertNotIn("Edit", read[read.index("--tools") + 1])
        worker = cage._command({**self.bee, "role": "worker"}, "")
        self.assertIn("Edit", worker[worker.index("--tools") + 1])
        self.assertNotIn("Bash", str(worker))
        with self.assertRaises(cage.CageError):
            cage._command({"model": "--approval=always"}, "")
        for topic in ("bad", "nonzero"):
            with self.assertRaises(cage.CageError) as err:
                await self.adapter().run(topic)
            self.assertNotIn("secret", str(err.exception))
        self.assertFalse(cage._known(self.work))
        with patch.object(cage, "_agent", return_value={**self.status, "projects": []}):
            with self.assertRaisesRegex(cage.CageError, "共享"):
                await self.adapter().run("no share")
        with patch.object(cage, "_agent", side_effect=self.ready_host), patch.object(cage, "_short", return_value=(0, b"/elsewhere\n")):
            with self.assertRaisesRegex(cage.CageError, "挂载"):
                await self.adapter().run("wrong mount")

    async def test_cancel(self):
        ready = asyncio.Event()
        bee = cage.Adapter(str(self.work), self.bee, lambda evt: ready.set())
        task = asyncio.create_task(bee.run("hold"))
        await asyncio.wait_for(ready.wait(), timeout=5)
        self.assertFalse(await bee.steer("later"))
        await asyncio.wait_for(bee.cancel(), timeout=5)
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(cage._known(self.work))
        self.assertEqual(await bee.run("again"), "success again")

    def ready_host(self, name):
        if name == "status":
            return self.status
        self.assertEqual(name, "claude-accounts.get")
        return dict(default_account="test", accounts=[dict(id="test", enabled=True, status="ready")])

    async def test_status_refresh_does_not_start_a_guest_process(self):
        with patch.object(cage, "_agent", side_effect=self.ready_host), \
             patch.object(cage, "_host_tools", return_value=(self.path,{})), \
             patch.object(cage, "_short") as invoke:
            self.assertTrue((await cage.check_connection(str(self.work)))["available"])
            invoke.assert_not_called()

    async def test_explicit_configure_and_refresh(self):
        plugins = self.path / "plugins"
        plugins.mkdir()
        unshared = {**self.status, "projects": []}
        agent = AsyncMock(return_value=unshared)
        with patch.object(cage, "_agent", agent), patch.object(cage, "_host_tools", return_value=(plugins, {})):
            info = await cage.discover(str(self.work))
            self.assertFalse(info["available"])
            self.assertEqual([a["id"] for a in info["actions"]], ["share", "install_plugin"])
            self.assertFalse(any(plugins.iterdir()))
            agent.assert_any_await("status")
            agent.assert_any_await("claude-accounts.get")
            await cage.refresh(str(self.work))
            self.assertTrue(all(c.args in (("status",), ("claude-accounts.get",))
                                for c in agent.await_args_list))
            agent.side_effect = [unshared, {}, self.status, self.status, {}]
            await cage.configure(str(self.work), "share")
            agent.assert_any_await("project.open", {"workspace": str(self.work), "add": True, "activate": False})
            await cage.refresh(str(self.work))
            agent.assert_awaited_with("project.refresh")
            await cage.configure(str(self.work), "install_plugin")
            manifest = plugins / "swarm-bridge/plugin.json"
            self.assertEqual(json.loads(manifest.read_text())["kind"], "host")
            manifest.write_text("existing")
            with self.assertRaisesRegex(cage.CageError, "未覆盖"):
                await cage.configure(str(self.work), "install_plugin")
            self.assertEqual(manifest.read_text(), "existing")

    async def test_only_fresh_default_quota_is_exposed(self):
        now = 1_800_000_000
        def profile(ident, percent):
            return {"id": ident, "name": "private", "email": "not-shared",
                    "enabled": True, "status": "ready", "usage_status": "reported",
                    "quota": {"observed_at": now - 10,
                              "five_hour": {"used_percentage": percent, "resets_at": now + 700},
                              "seven_day": {"used_percentage": 33, "resets_at": now - 30}}}
        roster = {"default_account": "account-b", "accounts": [profile("account-a", 88), profile("account-b", 7)]}
        async def fake(name):
            return self.status if name == "status" else roster
        with patch.object(cage, "_agent", side_effect=fake) as agent, \
                patch.object(cage, "_host_tools", return_value=(self.path, {})), \
                patch.object(cage.time, "time", return_value=now):
            info = await cage.discover(str(self.work))
            self.assertEqual(info["limits"], [{"name": "5 小时", "percent": 7, "reset": now + 700}])
            self.assertFalse(any(s in str(info) for s in ("private", "not-shared", "account-b")))
            self.assertEqual(agent.await_count, 2)
            self.assertTrue(all(c.args in (("status",), ("claude-accounts.get",))
                                for c in agent.await_args_list))
            roster["accounts"][1]["quota"]["observed_at"] -= 950
            self.assertNotIn("limits", await cage.discover(str(self.work)))
            roster["default_account"] = "missing"
            self.assertNotIn("limits", await cage.discover(str(self.work)))
        roster["default_account"] = "account-b"
        with patch.object(cage, "_agent", side_effect=[self.status, roster, roster]) as agent:
            await cage.configure(str(self.work), "refresh_limits")
            agent.assert_awaited_with("claude-accounts.change", {"action": "refresh", "id": "account-b"})

    async def test_session_usage_separate_last_context_and_quotas(self):
        stream = cage._Stream(self.work, self.events.append)
        stream.feed(dict(type="system", subtype="init", session_id=SESSION, model="sonnet"))
        now = 1_800_000_000
        with patch.object(cage.time, "time", return_value=now):
            stream.feed({"type": "rate_limit_event", "rate_limit_info": {
                "status": "allowed", "rateLimitType": "five_hour", "unifiedWindows": {
                    "five_hour": {"utilization": .125, "resetsAt": now + 50},
                    "seven_day": {"utilization": .9, "resetsAt": now + 3000},
                    "seven_day_opus": {"utilization": .98, "resetsAt": now + 100}}}})
        model = "claude-sonnet-4-6"
        def step(size, parent=None):
            stream.feed({"type": "assistant", "parent_tool_use_id": parent,
                         "message": {"model": model, "id": "not-relayed", "usage": {
                             "input_tokens": size, "cache_read_input_tokens": 40,
                             "cache_creation_input_tokens": 60, "output_tokens": 1}}})
        step(1100)
        step(55)
        step(55)
        step(9900, "subagent")
        stream.feed({"type": "result", "session_id": SESSION, "subtype": "success",
                     "result": "ok", "is_error": False, "total_cost_usd": .125,
                     "usage": {"input_tokens": 1000, "output_tokens": 70},
                     "modelUsage": {
                         model: {"inputTokens": 2000, "cacheReadInputTokens": 700, "cacheCreationInputTokens": 100,
                                 "outputTokens": 250, "thinkingTokens": 37, "contextWindow": 200000},
                         "claude-haiku": {"inputTokens": 40, "cacheReadInputTokens": 90, "cacheCreationInputTokens": 80,
                                          "outputTokens": 20, "contextWindow": 64000}
                     }})
        final = self.events[-1]
        self.assertEqual(final["scope"], "session")
        self.assertEqual(final["model"], model)
        self.assertEqual(final["context"], 155)
        self.assertEqual(final["window"], 200000)
        self.assertEqual(final["cached"], 790)
        self.assertEqual(final["cacheWrite"], 180)
        self.assertEqual(final["costUSD"], .125)
        self.assertEqual(final["costScope"], "session")
        self.assertIs(final["mixedModels"], True)
        self.assertEqual(final["input"], 3010)
        self.assertEqual(final["output"], 270)
        self.assertEqual(final["total"], 3280)
        self.assertEqual(final["limits"], [{"name": "5 小时", "percent": 12.5, "reset": now + 50},
                                          {"name": "7 天", "percent": 90, "reset": now + 3000}])
        self.assertEqual(len([e for e in self.events if "total" in e]), 1)
        self.assertNotIn("not-relayed", str(self.events))

    async def test_usage_turn_fallback_without_fake_context(self):
        stream = cage._Stream(self.work, self.events.append)
        stream.feed({"type": "result", "session_id": SESSION, "subtype": "error_during_execution",
                     "is_error": True, "total_cost_usd": .25,
                     "usage": {"input_tokens": 17, "cache_read_input_tokens": 6,
                     "cache_creation_input_tokens": 8, "output_tokens": 43}})
        self.assertEqual(self.events, [{"type": "usage", "input": 31, "cached": 6, "cacheWrite": 8,
                                       "costUSD": .25, "costScope": "session",
                                       "output": 43, "total": 74, "scope": "turn"}])
        with self.assertRaises(cage.CageError):
            stream.answer(1)
        self.assertFalse(cage._rate_event({"rateLimitType": "five_hour", "utilization": 17}))
        self.assertFalse(cage._rate_event({"rateLimitType": "seven_day_opus", "utilization": .1}))

    async def test_only_finite_nonnegative_result_estimate_is_public(self):
        for cost in (False, True, -1, -.1, float("inf"), float("-inf"), float("nan"),
                     "0.2", "NOT_PUBLIC", {}, None, 10**500):
            with self.subTest(cost=cost):
                events = []
                stream = cage._Stream(self.work, events.append)
                stream.feed(dict(type="result", session_id=SESSION, total_cost_usd=cost, costUSD=2,
                                 account_balance="NOT_PUBLIC", usage=dict(input_tokens=4, output_tokens=1,
                                 total_cost_usd=9, cache_creation_input_tokens=0)))
                self.assertEqual(events, [dict(type="usage", input=4, output=1, total=5,
                                               cacheWrite=0, scope="turn")])
        for cost in (0, .0, 2, .000001):
            events = []
            stream = cage._Stream(self.work, events.append)
            stream.feed(dict(type="result", session_id=SESSION, total_cost_usd=cost, balance=43))
            self.assertEqual(events, [dict(type="usage", costUSD=cost, costScope="session")])

    async def test_incomplete_cache_write_bucket_is_omitted_for_session(self):
        stream = cage._Stream(self.work, self.events.append)
        stream.feed(dict(type="result", session_id=SESSION, modelUsage={
            "sonnet": dict(inputTokens=8, outputTokens=1, cacheCreationInputTokens=4, costUSD=.5),
            "haiku": dict(inputTokens=2, outputTokens=1)}))
        self.assertEqual(self.events, [dict(type="usage", scope="session", input=14,
                                           output=2, total=16, mixedModels=True)])

    async def test_safe_frames_and_tree(self):
        stream = cage._Stream(self.work, self.events.append)
        stream.feed(dict(type="system", subtype="init", session_id=SESSION, cwd=str(self.work)))
        def assistant(*blocks, parent=None):
            stream.feed(dict(type="assistant", parent_tool_use_id=parent, message={"content": list(blocks)}))
        def tool_result(ref, failed=False):
            stream.feed(dict(type="user", message={"content": [dict(type="tool_result", tool_use_id=ref,
                                                                      content="raw-diagnostic", is_error=failed)]}))
        assistant({"type": "thinking", "thinking": "private thoughts"},
                  {"type": "tool_use", "name": "Agent", "id": "a", "input": {"prompt": "private prompt"}})
        assistant({"type": "text", "text": "private child"},
                  {"type": "tool_use", "name": "Agent", "id": "b", "input": {}}, parent="a")
        assistant({"type": "tool_use", "name": "Write", "id": "w", "input": {"file_path": "a.py"}})
        assistant({"type": "tool_use", "name": "Edit", "id": "x", "input": {"file_path": "../outside"}})
        assistant({"type": "tool_use", "name": "Edit", "id": "y", "input": {"file_path": "failed.py"}})
        assistant({"type": "tool_use", "name": "Edit", "id": "z", "input": {"file_path": ".env"}})
        self.assertFalse(any(e["type"] == "change" for e in self.events))
        for key in ("a", "b", "w", "x", "y", "z"):
            tool_result(key, key == "y")
        stream.feed(dict(type="stream_event", event={"type": "content_block_delta", "delta":
                                                    {"type": "thinking_delta", "thinking": "private stream"}}))
        stream.feed(dict(type="stream_event", event={"type": "content_block_delta", "delta":
                                                    {"type": "text_delta", "text": "public"}}))
        assistant({"type": "text", "text": "public"})
        self.assertNotIn("private", str(self.events))
        self.assertNotIn("raw-diagnostic", str(self.events))
        self.assertEqual([e["path"] for e in self.events if e["type"] == "change"], ["a.py"])
        self.assertEqual([e["text"] for e in self.events if e["type"] == "delta"], ["public"])
        self.assertEqual(stream.children["b"]["parent"], "a")
        self.assertEqual(stream.children["a"]["status"], "done")
        with self.assertRaises(cage.CageError):
            stream.feed(dict(type="result", subtype="success", session_id="wrong"))


class TestBridge(unittest.IsolatedAsyncioTestCase):
    """A temporary project + real AF_UNIX + separate stdio processes, no model."""

    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        directory = Path(tmp.name).resolve()
        self.root = str(directory / "project")
        Path(self.root).mkdir()
        self.store = type("Scratch", (), {"directory": directory / "store"})()
        self.store.directory.mkdir(mode=0o700)
        from handbook import Books
        self.books = Books(self.store.directory)
        self.env = patch.dict(os.environ, {"SWARM_STUDIO_HOME": str(self.store.directory)})
        self.env.start()
        self.addCleanup(self.env.stop)
        self.switching = False
        self.closed = self.stopping = False
        self.state = {"peers": {}}
        self.bees = []
        self.logs = []
        self.sent = []
        self.accept = False
        self.requested = asyncio.Event()
        self.configuring = self.private_mode = self.needs_setup = False
        self.source_enabled = lambda source: source in {"codex", "gravity", "cage","cli"}
        self.relay = Relay(self)
        await self.relay.start()
        self.addAsyncCleanup(self.relay.close)
        self.pid = 1
        self.request_id = 0
        self.mcp = await self.start_mcp("cage")
        self.rpc_log = []

    def changed(self, save=True):
        pass

    def member(self, ident):
        return next(b for b in self.bees if b["id"] == ident)

    def add_peer(self, name, client):
        self.pid += 1
        ident = str(self.pid)
        self.bees.append({"name": name, "id": ident, "provider": "peer", "enabled": True,
                          "role": "worker", "client": client, "model":"", "write":False})
        return ident

    async def approve(self, kind, **data):
        self.logs.append((kind, data))
        return self.accept

    async def remove(self, ident, remote):
        self.relay.revoke(ident)
        self.bees.remove(self.member(ident))

    def message(self, source, target, text, **extra):
        msg = {"id": str(len(self.sent) + 1), "from": source, "target": target, "text": text,
               "name": self.member(source)["name"] if source != "user" else "User", **extra}
        self.sent.append(msg)
        return msg

    def route(self, ident, target, text, reply_to, external):
        self.assertTrue(external)
        msg = self.message(ident, target, text, replyTo=reply_to)
        if target != "user":
            self.relay.notify(target, msg)
        return {"id": msg["id"], "status": "received"}

    async def start_mcp(self, client):
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", str(Path(server.__file__).resolve()), "--project-dir", self.root,
            "--client", client, stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
            stderr=asyncio.subprocess.PIPE)

        async def stop():
            proc.stdin.close()
            try:
                await asyncio.wait_for(proc.wait(), 2)
            except TimeoutError:
                proc.kill()
                await proc.wait()
            self.assertEqual(proc.returncode, 0, (await proc.stderr.read()).decode())

        self.addAsyncCleanup(stop)
        return proc

    async def write(self, proc, method, args, notification=False):
        self.request_id += 1
        obj = {"jsonrpc": "2.0", "method": method, "params": args}
        if not notification:
            obj["id"] = self.request_id
        proc.stdin.write(server.encoded(obj) + b"\n")
        await proc.stdin.drain()
        return self.request_id

    async def read(self, proc):
        raw = await asyncio.wait_for(proc.stdout.readline(), 3)
        self.rpc_log.append(raw)
        return json.loads(raw)

    async def invoke(self, proc, tool, fail=False, **args):
        rid = await self.write(proc, "tools/call", {"name": tool, "arguments": args})
        reply = await self.read(proc)
        self.assertEqual(reply["id"], rid)
        result = reply["result"]
        self.assertIs(result["isError"], fail, result)
        text = result["content"][0]["text"]
        return text if fail else json.loads(text)

    async def test_mcp_pair_and_event_only_duplex(self):
        rid = await self.write(self.mcp, "initialize", {"protocolVersion": "2025-06-18"})
        self.assertEqual((await self.read(self.mcp))["id"], rid)
        await self.write(self.mcp, "notifications/initialized", {}, True)
        await self.write(self.mcp, "tools/list", {})
        catalog = (await self.read(self.mcp))["result"]["tools"]
        self.assertEqual(len(catalog), 5)
        self.assertNotIn("workspace", str(catalog))
        self.assertNotIn("key", str(catalog))
        await self.invoke(self.mcp, "swarm_roster", fail=True)
        await self.invoke(self.mcp, "swarm_join", fail=True, name="桌面")
        self.assertFalse(self.bees)
        self.accept = True
        claude = await self.invoke(self.mcp, "swarm_join", name="桌面")
        self.assertIn("## 本职工作", claude["roleMarkdown"])
        self.assertNotIn("模型与分工指南", claude["roleMarkdown"])
        joined = await self.invoke(self.mcp, "swarm_join", name="桌面")
        self.assertEqual(joined["id"], claude["id"])
        self.assertEqual(len(self.logs), 2)  # denial + one acceptance only
        codex_proc = await self.start_mcp("codex")
        codex = await self.invoke(codex_proc, "swarm_join", name="本机")
        files = list(self.store.directory.glob("relay-keys/*/pair"))
        self.assertEqual(len(files), 2)
        for key_file in files:
            self.assertEqual(stat.S_IMODE(key_file.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(key_file.parent.stat().st_mode), 0o700)
            self.assertNotIn(key_file.read_bytes(), b"".join(self.rpc_log))
        self.assertFalse(list(Path(self.root).iterdir()))
        wait = await self.write(self.mcp, "tools/call", {"name": "swarm_receive", "arguments": {"timeout": 20}})
        ping = await self.write(self.mcp, "ping", {})
        self.assertEqual((await self.read(self.mcp))["id"], ping)
        receipt = await self.invoke(codex_proc, "swarm_send", to=claude["id"], text="进度如何？")
        incoming = await self.read(self.mcp)
        self.assertEqual(incoming["id"], wait)
        message = json.loads(incoming["result"]["content"][0]["text"])["messages"][0]
        self.assertEqual(message["text"], "进度如何？")
        self.assertEqual(message["id"], receipt["id"])
        await self.invoke(self.mcp, "swarm_send", replyTo=message["id"], text="测试通过", to="user", fail=True)
        await self.invoke(self.mcp, "swarm_send", replyTo=message["id"], text="测试通过", to=codex["id"])
        data = await self.invoke(codex_proc, "swarm_receive", timeout=0)
        self.assertEqual(data["messages"][0]["replyTo"], receipt["id"])
        await self.invoke(self.mcp, "swarm_send", to="user", text="交付")
        self.assertEqual(self.sent[-1]["target"], "user")
        self.assertEqual(self.sent[-1]["text"], "交付")
        follow = asyncio.create_task(self.relay.ask(claude["id"], "检查一下", codex["id"]))
        request = (await self.invoke(self.mcp, "swarm_receive"))["messages"][0]
        await self.invoke(self.mcp, "swarm_send", replyTo=request["id"], to=codex["id"], text="完毕")
        self.assertEqual(await asyncio.wait_for(follow, timeout=1), "完毕")
        await self.invoke(self.mcp, "swarm_leave")
        await self.invoke(self.mcp, "swarm_roster", fail=True)
        await self.invoke(codex_proc, "swarm_leave")
        self.assertFalse(self.state["peers"])
        self.assertFalse(list(self.store.directory.glob("relay-keys/*/pair")))

    async def test_private_keys_cancellation_and_limits(self):
        self.accept = True
        result = await self.invoke(self.mcp, "swarm_join", name="审稿")
        key_file, = self.store.directory.glob("relay-keys/*/pair")
        key_file.chmod(0o644)
        await self.invoke(self.mcp, "swarm_roster", fail=True)
        key_file.chmod(0o600)
        await self.invoke(self.mcp, "swarm_receive", timeout=23, fail=True)
        await self.invoke(self.mcp, "swarm_receive", timeout=True, fail=True)
        await self.invoke(self.mcp, "swarm_send", to="user", text="文" * 1400, fail=True)
        await self.invoke(self.mcp, "swarm_send", to="user", text="X", workspace="/", fail=True)
        self.assertFalse(self.sent)
        # Cancel the blocking receive only after the event reached the real local server.
        original = self.relay.handle
        async def hooked(req):
            if req["op"] == "receive":
                self.requested.set()
            return await original(req)
        self.relay.handle = hooked
        rid = await self.write(self.mcp, "tools/call", {"name": "swarm_receive", "arguments": {}})
        await asyncio.wait_for(self.requested.wait(), 2)
        await self.write(self.mcp, "notifications/cancelled", {"requestId": rid}, True)
        response = await self.read(self.mcp)
        self.assertTrue(response["result"]["isError"])
        self.assertNotIn(key_file.read_bytes(), b"".join(self.rpc_log))
        self.assertEqual((await self.invoke(self.mcp, "swarm_roster"))["id"], result["id"])

    async def test_cage_parent_share_requires_exact_scoped_project(self):
        # The stdio process was started with the larger, already shared folder.
        base = Path(self.root)
        room = base / "蜂群工作间"
        room.mkdir()
        self.root = str(room)
        (base / "alias").symlink_to(room, target_is_directory=True)
        (base / "outside").symlink_to(base.parent, target_is_directory=True)
        self.accept = True
        for invalid in ("..", ".", "alias", "outside/project/蜂群工作间", "x/../蜂群工作间",
                        str(room), "C:\\work", "~/folder", "missing", "蜂群工作间//no"):
            await self.invoke(self.mcp, "swarm_join", name="桌面", project=invalid, fail=True)
        await self.invoke(self.mcp, "swarm_join", name="桌面", fail=True)
        self.assertFalse(self.logs)  # Wrong path never reaches human approval.
        peer = await self.invoke(self.mcp, "swarm_join", name="桌面", project=room.name)
        await self.invoke(self.mcp, "swarm_roster", fail=True)
        self.assertEqual((await self.invoke(self.mcp, "swarm_roster", project=room.name))["id"], peer["id"])
        await self.invoke(self.mcp, "swarm_send", to="user", text="子目录已接入", project=room.name)
        self.relay.notify(peer["id"], self.message("user", peer["id"], "收到"))
        message = (await self.invoke(self.mcp, "swarm_receive", project=room.name))["messages"][0]
        self.assertEqual(message["text"], "收到")
        await self.invoke(self.mcp, "swarm_leave", project=room.name)
