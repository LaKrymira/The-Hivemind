"""Offline regressions for the two failing Claude steps and login transitions."""
import asyncio
import json
import os
from pathlib import Path
import select
import sys
import tempfile
import unittest
from unittest.mock import AsyncMock, patch

from adapters import cage, cage_presence
if __package__:
    from . import test_cage as cli, test_automatic as auto
else:
    import test_cage as cli, test_automatic as auto


def roster(state="signed_out"):
    return dict(default_account="private-id", accounts=[
        dict(id="private-id", enabled=True, status=state, desktop_status="ready",
             email="private@example.net", usage_status="identity_changed" if state=="signed_out" else "cached"),
        dict(id="do-not-switch", enabled=True, status="ready")])


class Account(cli.LocalCageFixture, unittest.IsolatedAsyncioTestCase):
    async def test_shared_read_survives_one_cancellation_but_never_caches_success(self):
        started, release = asyncio.Event(), asyncio.Event()

        async def probe(root):
            started.set()
            await release.wait()
            return True

        with patch.object(cage, "_check_guest", side_effect=probe) as reads:
            first = asyncio.create_task(cage._preflight(self.work))
            await asyncio.wait_for(started.wait(), 1)
            second = asyncio.create_task(cage._preflight(self.work))
            await asyncio.sleep(0)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            release.set()
            self.assertTrue(await asyncio.wait_for(second, 1))
            self.assertEqual(reads.await_count, 1)
            self.assertTrue(await cage._preflight(self.work))
            self.assertEqual(reads.await_count, 2)
            self.assertFalse(cage._CHECKING)

    async def test_desktop_is_not_a_code_login(self):
        rows = roster()
        async def local(name):
            return {"status":self.status, "claude-accounts.get":rows}[name]
        with patch.object(cage, "_agent", side_effect=local), \
             patch.object(cage, "_host_tools", return_value=(self.path, {})), \
             patch.object(cage, "_short") as call:
            info = await cage.check_connection(str(self.work))
            self.assertFalse(info["available"])
            self.assertIn("未登录", info["authIssue"])
            self.assertIn("Claude Code", info["detail"])
            self.assertNotIn("private", str(info))
            self.assertNotIn("do-not-switch", str(info))
            self.assertFalse(info.get("limits"))
            self.assertFalse(any(a["id"]=="refresh_limits" for a in info["actions"]))
            with self.assertRaisesRegex(cage.CageError, "未登录"):
                await self.adapter(ephemeral=True).run("never sent")
            call.assert_not_awaited()
            rows.update(roster("ready"))
            ready = await cage.check_connection(str(self.work))
            self.assertTrue(ready["available"])
            self.assertNotIn("authIssue", ready)
            self.assertFalse(self.events)

    async def test_transient_check_recovers_before_one_and_only_one_turn(self):
        original = cage._short
        invokes = []
        async def flaky(args, **options):
            if args[:3] == ["agent", "call", "status"]:
                invokes.append("status")
                if len(invokes) == 1:
                    return 1, b""
            if args[:3] == ["agent", "call", "claude-accounts.get"]:
                return 0,json.dumps(dict(status="completed",data=roster("ready"))).encode()
            return await original(args, **options)
        with patch.object(cage, "_short", side_effect=flaky):
            self.assertEqual(await self.adapter(ephemeral=True).run("temporary"), "success temporary")
        self.assertEqual(invokes, ["status","status"])
        self.assertEqual(sum(e.get("text")=="Claude Code 已连接" for e in self.events),1)
        self.assertTrue(any("恢复" in e.get("text","") for e in self.events))

    async def test_unavailable_account_probe_does_not_mean_ready(self):
        calls=[]
        async def unavailable(name):
            if name=="status":
                return self.status
            calls.append(name)
            raise cage._Transient("timed out")
        with patch.object(cage, "_agent", side_effect=unavailable), \
             patch.object(cage, "_host_tools",return_value=(self.path,{})), \
             patch.object(cage, "_short") as run:
            info=await cage.check_connection(str(self.work))
            self.assertFalse(info["available"])
            calls.clear()
            with self.assertRaises(cage.CageError):
                await self.adapter(ephemeral=True).run("no submission")
            self.assertEqual(calls,["claude-accounts.get"]*2)
            run.assert_not_awaited()

    async def test_disabled_or_unlinked_account_never_switches_to_another(self):
        for updates in (dict(enabled=False), dict(code_unlinked=True), dict(status="expired")):
            data=roster("ready")
            data["accounts"][0].update(updates)
            with self.subTest(updates=updates), patch.object(cage, "_agent", return_value=data) as agent:
                problem=await cage.account_issue()
                self.assertTrue(problem)
                self.assertNotIn("private", problem)
                agent.assert_awaited_once_with("claude-accounts.get")

    async def test_incomplete_roster_is_not_proof_of_login(self):
        for data in (None, {}, dict(accounts="invalid"), dict(default_account="x", accounts=[dict(id="x")]),
                     dict(default_account="x", accounts=[dict(id="x",status="ready",enabled="false")])):
            with self.subTest(data=data), patch.object(cage, "_agent", return_value=data):
                issue = await cage.account_issue()
                self.assertTrue(issue)
                self.assertNotIn("未登录",issue)

    @unittest.skipUnless(hasattr(select, "kqueue"), "requires macOS vnode notifications")
    async def test_atomic_account_change_wakes_code_even_if_desktop_does_not_change(self):
        (self.path/"logs").mkdir()
        marker=self.path/"claude-accounts.json"
        marker.write_bytes(b"opaque")
        with patch.object(cage_presence, "_home", return_value=self.path), \
             patch.object(cage_presence, "_probe", return_value="awake"):
            q=asyncio.Queue()
            watcher=cage.watch_presence(q.put_nowait)
            try:
                watcher.on_account_change=lambda:q.put_nowait("account")
                self.assertEqual(await asyncio.wait_for(q.get(),2),"awake")
                other=marker.with_suffix(".new")
                other.write_bytes(b"different")
                other.replace(marker)
                self.assertEqual(await asyncio.wait_for(q.get(),2),"account")
            finally:
                await watcher.aclose()


class Receipts(unittest.TestCase):
    def setUp(self):
        self.events=[]
        self.stream=cage._Stream(Path("/tmp"),self.events.append)
        self.sid=cli.SESSION
        self.stream.feed(dict(type="system",subtype="init",session_id=self.sid,cwd="/tmp"))
        self.reply=dict(type="assistant",session_id=self.sid,parent_tool_use_id=None,
                        message=dict(role="assistant",id="msg_a",content=[dict(type="text",text="本轮完整答复")],
                                     stop_reason="end_turn"))
        self.end=dict(type="result",subtype="success",is_error=False,session_id=self.sid,
                      terminal_reason="completed",stop_reason="end_turn",result="")

    def test_empty_result_falls_back_only_to_complete_main_message(self):
        self.stream.feed(self.reply)
        self.stream.feed(self.end)
        self.assertEqual(self.stream.answer(0),"本轮完整答复")
        self.assertEqual(sum(e.get("text")=="本轮完整答复" for e in self.events),1)
        self.assertTrue(any("恢复" in e.get("text","") for e in self.events))

    def test_intervening_content_never_becomes_an_answer(self):
        for interference in [
                dict(type="user",message={"content":[]}), dict(type="stream_event", event={"type":"message_start"}),
                self.reply | {"error":"authentication_failed"}, self.reply | {"session_id":"wrong"},
                self.reply | {"message":dict(content=[dict(type="text",text="prelude")],stop_reason="tool_use")},
                dict(type="assistant",message={"content":[dict(type="tool_use",name="Read",id="read")]}),
                dict(type="rate_limit_event",rate_limit_info={"status":"rejected"})]:
            self.setUp()
            self.stream.feed(self.reply)
            with self.subTest(kind=interference["type"]), self.assertRaises(cage.CageError):
                self.stream.feed(interference)
                self.stream.feed(self.end)
                self.stream.answer(0)

    def test_main_success_precedes_fallback_but_not_errors_or_truncation(self):
        self.stream.feed(self.reply)
        self.stream.feed(self.end | {"result":"真实终态"})
        self.assertEqual(self.stream.answer(0),"真实终态")
        for patch_end,rc in [({"parent_tool_use_id":"helper"},0),({"stop_reason":"tool_use"},0),
                             ({"is_error":True},0),({"stop_reason":"refusal"},0),
                             ({"stop_reason":"max_tokens"},0),({"permission_denials":["opaque"]},0),
                             ({"session_id":"wrong"},0),({},1)]:
            self.setUp()
            self.stream.feed(self.reply)
            with self.subTest(end=patch_end), self.assertRaises(cage.CageError):
                self.stream.feed(self.end|{"result":"not completed"}|patch_end)
                self.stream.answer(rc)
        self.setUp()
        self.stream.feed(dict(type="rate_limit_event",rate_limit_info={"status":"rejected"}))
        self.stream.feed(self.end|{"result":"not completed"})
        with self.assertRaisesRegex(cage.CageError,"额度"):
            self.stream.answer(0)

    def test_failure_kind_without_private_output(self):
        for signal,expect in [("authentication_failed","登录"),("rate_limit","额度"),("invalid_request","请求")]:
            self.setUp()
            self.stream.feed(self.reply | {"error":signal})
            self.stream.feed(self.end | {"result":"private diagnostics","is_error":True,"subtype":"error_during_execution"})
            with self.assertRaisesRegex(cage.CageError,expect) as exc:
                self.stream.answer(1)
            self.assertNotIn("private",str(exc.exception))
        self.setUp()
        with self.assertRaisesRegex(cage.CageError,"终态|退出"):
            self.stream.answer(1)


class Dispatch(unittest.IsolatedAsyncioTestCase):
    asyncSetUp=auto.TestAutomatic.asyncSetUp
    receive=auto.TestAutomatic.receive
    open=auto.TestAutomatic.open
    command=auto.TestAutomatic.command
    edit=auto.TestAutomatic.edit
    turn=auto.TestAutomatic.turn
    drain=auto.TestAutomatic.drain

    async def test_signout_after_confirmation_omits_only_optional_members(self):
        self.engines["cage"].account_issue=AsyncMock(return_value="Claude Code 未登录。")
        self.app.preferences["supervisorOnly"]=True
        await self.edit(self.review, role="worker", write=False)
        ids=[self.king,self.worker,self.review]
        await self.command("send",target="flow",text="用已确认的组员核对",
                           delegate=dict(leader=self.king,members=ids,temporary=[self.worker,self.review]))
        run=self.app.pipeline
        plan=await self.turn(self.king)
        self.assertNotIn(self.review,run["eligible"])
        self.assertNotIn(self.review,plan.prompt)
        self.assertFalse(self.app.providers["cage"]["available"])
        self.assertTrue(any("跳过" in e["text"] for e in self.app.state["events"]))
        plan.finish(auto.proposal(auto.step("t1",self.worker)|dict(deliverable="实际结果"),intent="deliver"))
        (await self.turn(self.worker)).finish("已验证")
        (await self.turn(self.king)).finish("已汇总")
        await self.drain()
        self.assertEqual((run["status"],run["budget"]["used"]),("done",3))
        self.assertTrue(self.turns.empty())
        self.assertTrue(self.app.member(self.review)["enabled"])

    async def test_login_cannot_be_bypassed_by_dropping_a_required_reviewer_or_owner(self):
        self.engines["cage"].account_issue=AsyncMock(return_value="Claude Code 未登录。")
        await self.edit(self.worker,write=True)
        for params in [dict(target=self.review),dict(target="flow"),
                       dict(target="flow",delegate=dict(leader=self.king,members=[self.king,self.worker,self.review],intent="edit"))]:
            with self.subTest(params=params), self.assertRaisesRegex(ValueError,"登录"):
                await self.command("send", text="不要绕过审批", **params)
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.state["runs"])
        self.assertTrue(self.turns.empty())

    async def test_two_steps_emit_one_metered_error_each(self):
        await self.edit(self.review,role="worker")
        await self.command("send",target="flow",text="并行处理",
                           delegate=dict(leader=self.king,members=[self.king,self.worker,self.review]))
        run=self.app.pipeline
        (await self.turn(self.king)).finish(auto.proposal(auto.step("t2",self.worker),auto.step("t3",self.review)))
        pair=[await self.turn(),await self.turn()]
        for t in pair:
            t.reject("Claude Code 未登录。")
        await self.drain(error=True)
        self.assertEqual(run["budget"]["used"],3)
        self.assertEqual(run["summary"].count("Claude Code 未登录。"),1)
        for step in ("t2","t3"):
            self.assertIn(step,run["summary"])
        for ident in (self.worker,self.review):
            errors=[e for e in self.app.state["events"] if e["kind"]=="error" and e["bee"]==ident]
            self.assertEqual(len(errors),1)
            self.assertIn("turn",errors[0])

    async def test_login_change_during_connection_read_wins_over_stale_status(self):
        entered,release=asyncio.Event(),asyncio.Event()
        checks=[]
        async def probe(_root):
            checks.append(1)
            if len(checks)==1:
                entered.set()
                await release.wait()
                return dict(available=False,authIssue="Claude Code 未登录。",detail="请登录")
            return dict(available=True, detail="已连接")
        self.engines["cage"].check_connection=probe
        refresh=asyncio.create_task(self.app.discover("cage",automatic=True))
        try:
            await asyncio.wait_for(entered.wait(),2)
            self.app.refresh_status("cage",wake=True)
            self.app.refresh_status("cage",wake=True)
        finally:
            release.set()
            await asyncio.wait_for(refresh,2)
        self.assertTrue(self.app.providers["cage"]["available"])
        self.assertEqual(len(checks),2)

    async def test_signout_blocks_old_quota_even_if_new_login_is_ready(self):
        await self.command("send",target=self.review,text="交付中")
        active=await self.turn(self.review)
        self.app.cage_unavailable("Code 未登录")
        for state in ("before","after"):
            if state=="after":
                await self.app.discover("cage",automatic=True)
                self.assertTrue(self.app.providers["cage"]["available"])
            active.event("usage",input=12,output=8,limits=[dict(name="old",percent=87)])
            self.assertNotIn("cage",self.app.state["reports"])
            self.assertFalse(self.app.providers["cage"].get("limits"))
        active.finish("运行中的回复")
        await self.drain()
        self.assertGreater(self.app.member(self.review)["usage"]["total"],0)

    async def test_change_after_send_does_not_switch_a_confirmed_recipient(self):
        self.engines["cage"].account_issue=AsyncMock(return_value="Code 未登录")
        with self.assertRaisesRegex(ValueError,"未登录"):
            await self.command("send",target=self.review,text="留在草稿")
        self.engines["cage"].account_issue=AsyncMock(return_value="")
        await self.command("send",target=self.review,text="再试")
        (await self.turn(self.review)).finish("正常回复")
        await self.drain()
        self.assertEqual(len(self.app.state["messages"]),2)
