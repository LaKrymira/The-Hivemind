"""Offline, end-to-end workflow checks using real Studio APIs, fake engines and temp projects.

Run in Swarm: PYTHONPATH=Engine python3 -B -m unittest Tests.test_workflow
"""

import asyncio
from copy import deepcopy
import json
import os
from pathlib import Path
import stat
import subprocess
import tempfile
import time
import unittest

from common import Store
from studio import Studio


def offer(path, after, *, before=None, summary="按范围生成文本并自检"):
    return json.dumps(dict(summary=summary, changes=[dict(path=path, before=before, after=after)]),
                      ensure_ascii=False)


def vote(run, *, reason="已逐项核对路径与文本", answer=None, decision="approve"):
    result = dict(revision=run["approval"]["revision"], decision=decision, reason=reason)
    if answer is not None:
        result["answer"] = answer
    return json.dumps(result, ensure_ascii=False)


class Turn:
    """Tests drive individual provider completions. Returning a receipt never finishes a turn."""

    def __init__(self, adapter, prompt):
        self.adapter = adapter
        self.bee = adapter.bee
        self.prompt = prompt
        self.completion = asyncio.get_running_loop().create_future()

    def event(self, kind, **fields):
        self.adapter.emit(dict(type=kind, **fields))

    def finish(self, result):
        self.completion.set_result(result)

    def reject(self, why):
        self.completion.set_exception(RuntimeError(why))


class Adapter:
    def __init__(self, engine, root, bee, emit):
        self.engine, self.root, self.bee, self.emit = engine, root, bee, emit
        self.active = None
        self.closed = self.cancelled = False
        self.steering = False
        self.steers = []
        self.observing = asyncio.Event()

    async def run(self, prompt):
        if self.active or self.closed:
            raise AssertionError("A single session ran twice concurrently or after teardown")
        turn = self.active = Turn(self, prompt)
        self.engine.turns.put_nowait(turn)
        try:
            return await turn.completion
        finally:
            self.active = None

    async def steer(self, text):
        self.steers.append(text)
        if isinstance(self.steering, Exception):
            raise self.steering
        return self.steering

    async def observe(self):
        self.observing.set()
        await asyncio.Event().wait()

    async def cancel(self):
        self.cancelled = True
        if self.active:
            self.active.completion.cancel()

    async def close(self):
        self.closed = True
        await self.cancel()


class Engine:
    def __init__(self, name, turns):
        self.name = name
        self.turns = turns
        self.refreshed = []
        self.visits = []
        self.settings = []
        self.fail_refresh = False

    async def discover(self, root):
        self.visits.append(root)
        return dict(available=True, detail="local fixture", models=[dict(id="x", label="X")],
                    sessions=[dict(id=self.name + "-thread", label="local", model="x", status="idle", mode="可对话"),
                              dict(id=self.name + "-passive", label="waiting", model="x", status="idle", mode="仅观察")],
                    actions=[dict(id="test", label="test action", warning="test")])

    def Adapter(self, root, bee, emit):
        if bee["provider"] != self.name:
            raise AssertionError("wrong adapter")
        return Adapter(self, root, bee, emit)

    async def refresh(self, root):
        self.refreshed.append(root)
        if self.fail_refresh:
            raise RuntimeError("sync failed")

    async def configure(self, root, action):
        self.settings.append((root, action))
        return "configured"


class TestWorkflow(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        scratch = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(scratch.cleanup)
        self.tmp = Path(scratch.name).resolve()
        self.root = self.tmp / "蜂群工作间"
        self.other = self.tmp / "另一个项目"
        self.root.mkdir()
        self.other.mkdir()
        self.turns, self.decisions, self.states = asyncio.Queue(), asyncio.Queue(), asyncio.Queue()
        self.sent = []
        self.engines = {name: Engine(name, self.turns) for name in ("codex", "gravity", "cage")}
        self.store = Store(self.tmp / "local-state")
        self.app = Studio(self.receive, store=self.store, modules=self.engines)
        self.app.preferences["supervisorOnly"] = False  # exercise opt-in direct member conversations
        self.app.preferences["trimInternal"] = False  # exercise full-transcript opt-in and legacy messages
        self.addAsyncCleanup(self.app.close)
        await self.open(self.root)
        await self.command("preset", mixed=True)
        self.king, self.worker, self.review, self.liaison = [b["id"] for b in self.app.bees]

    def receive(self, obj):
        self.sent.append(deepcopy(obj))
        if obj["type"] == "inbox" and self.app.pending:
            self.decisions.put_nowait(deepcopy(self.app.snapshot()["approvals"][-1]))
        if obj["type"] == "state":
            self.states.put_nowait(deepcopy(obj))

    async def open(self, folder):
        await self.app.command("open", {"path": str(folder)})
        tasks = list(self.app.background - set(self.app.observers.values()))
        if self.app.changes.task:
            tasks.append(self.app.changes.task)
        await asyncio.wait_for(asyncio.gather(*tasks), 3)
        self.assertEqual(self.app.root, str(folder))
        self.assertTrue(all(self.app.providers[key]["available"] for key in self.engines))

    async def command(self, op, **params):
        await self.app.command(op, {"root": self.app.root, **params})

    async def edit(self, ident=None, **changes):
        before = self.app.member(ident) if ident else {}
        return await self.app.edit(before | changes)

    async def turn(self, expected=None):
        item = await asyncio.wait_for(self.turns.get(), 3)
        if expected:
            self.assertEqual(item.bee["id"], expected)
        self.assertEqual(item.adapter.root, self.app.root)
        return item

    async def decide(self, kind, allow=True):
        row = await asyncio.wait_for(self.decisions.get(), 3)
        self.assertEqual(row["type"], kind)
        await self.command("approve", id=row["id"], allow=allow)
        return row

    async def peer(self, name="桌面成员"):
        task = asyncio.create_task(self.app.relay.handle(
            {"op": "join", "workspace": self.app.root, "client": "cage", "name": name}))
        await self.decide("join")
        peer = await asyncio.wait_for(task, 3)
        return peer["id"], {"workspace": self.app.root, "key": peer["key"]}

    async def drain(self, *, error=False):
        # asyncio.wait also gives pending completion callbacks an event-loop turn
        # when all jobs finished synchronously, e.g. after stopping queued work.
        async with asyncio.timeout(4):
            while self.app.jobs:
                done, _ = await asyncio.wait(list(self.app.jobs))
                if not error:
                    for item in done:
                        item.result()
        self.assertFalse(self.app.live_tasks)
        self.assertFalse(self.app.snapshot()["busy"])

    def occupied(self):
        owner = self.app.member(self.king)
        owner.update(session="codex-thread", model="x", attached=False, usage={"total":470})
        thread = self.app.providers["codex"]["sessions"][0]
        thread.update(queueable=True, status="已打开", mode="原会话队列 · 沿用权限")
        return owner, thread

    async def test_dedicated_conflict_forks_without_queue_permission(self):
        owner, original = self.occupied()
        self.assertTrue(self.app.snapshot()["bees"][0]["codexInUse"])
        await self.command("send", target=self.king, text="independent test")
        turn = await self.turn(self.king)
        self.assertIs(turn.bee["forkOnConflict"], True)
        self.assertIs(turn.bee["attached"], False)
        turn.event("session", id="private-fork", forkedFrom=original["id"])
        turn.finish("branch response")
        await self.drain()
        self.assertEqual(owner["session"], "private-fork")
        self.assertEqual(owner["model"], "x")
        self.assertFalse(owner["attached"])
        self.assertFalse(self.app.snapshot()["bees"][0].get("codexInUse"))
        self.assertEqual(len([e for e in self.app.state["events"] if "专属分支" in e["text"]]), 1)
        self.assertEqual(len(self.app.state["messages"]), 2)
        self.assertTrue(self.turns.empty())
        await self.open(self.other)
        await self.open(self.root)
        self.assertEqual(self.app.member(self.king)["session"], "private-fork")
        self.assertFalse(self.app.member(self.king)["attached"])
        self.assertTrue(self.turns.empty())

    async def test_same_codex_session_requires_explicit_queue_choice(self):
        owner, original = self.occupied()
        checks = []
        async def inspect(root, sid):
            checks.append((root,sid))
            return original.copy()
        self.engines["codex"].inspect_session = inspect
        await self.edit(self.king, attached=True, duty="unrelated edit")
        self.assertFalse(self.app.member(self.king)["attached"])
        self.assertEqual(checks, [])
        await self.edit(self.king, joinOriginal=original["id"])
        result = self.app.member(self.king)
        self.assertEqual(checks, [(self.app.root, original["id"])])
        self.assertTrue(result["attached"])
        self.assertNotIn("joinOriginal",result)
        self.assertEqual(result["model"], "")
        self.assertEqual(result["session"], original["id"])
        self.assertEqual(result["usage"], {"total":470})
        self.assertFalse(self.app.snapshot()["bees"][0].get("codexInUse"))
        self.assertTrue(self.turns.empty())
        self.assertNotIn("forkOnConflict", self.app.adapter(result).bee)
        await self.command("send", target=self.king, text="explicit test")
        queued = await self.turn(self.king)
        self.assertTrue(queued.bee["attached"])
        queued.finish("same thread")
        await self.drain()
        self.assertTrue(self.turns.empty())

    async def test_codex_stale_or_wrong_session_keeps_original(self):
        owner, original = self.occupied()
        adapter = self.app.adapter(owner)
        adapter.owns_session = True
        self.assertFalse(self.app.snapshot()["bees"][0].get("codexInUse"))
        with self.assertRaisesRegex(ValueError, "直接发送"):
            await self.edit(self.king, joinOriginal=original["id"])
        adapter.owns_session = False
        for changed in (dict(id="not-this-one"), dict(queueable=False), dict(status="可接续")):
            async def inspect(root, sid):
                return original | changed
            self.engines["codex"].inspect_session = inspect
            with self.assertRaises(ValueError):
                await self.edit(self.king, joinOriginal=original["id"])
            self.assertFalse(self.app.configuring)
            self.assertFalse(self.app.member(self.king)["attached"])
        with self.assertRaisesRegex(ValueError,"来源"):
            self.app.event(self.king,dict(type="session",id="wrong",forkedFrom="stale"))
        self.assertEqual(owner["session"],original["id"])
        self.assertTrue(self.turns.empty())

    async def test_member_edit_hierarchy_and_actions(self):
        self.assertEqual({r["provider"] for r in self.app.bees}, set(self.engines))
        await self.command("edit", bee={"name": "构建", "provider": "gravity", "role": "worker",
                                       "write": True, "model": "x", "duty": "只负责组件"})
        added = next(item["id"] for item in self.sent if item["type"] == "saved")
        sub = await self.edit(name="测试", provider="cage", role="review", parent=added, write=True)
        self.assertTrue(self.app.member(added)["write"])
        self.assertFalse(self.app.member(sub)["write"])
        self.assertEqual(self.app.member(added)["model"], "x")
        self.assertEqual(self.app.member(added)["duty"], "只负责组件")
        for invalid in ({"parent": sub}, {"parent": "unknown"}, {"name": "测试"}, {"model": "--switch"},
                        {"session": "unknown-thread"}, {"provider": "peer"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                await self.edit(added, **invalid)
        self.assertEqual(self.app.member(added)["parent"], "")
        with self.assertRaises(ValueError):
            await self.command("remove", id=self.king)
        await self.edit(added, role="king")
        self.assertEqual([b["id"] for b in self.app.bees if b["role"] == "king"], [added])
        self.assertFalse(self.app.member(added)["write"])
        self.assertEqual(self.app.member(self.king)["role"], "worker")
        await self.edit(self.king, role="king")
        await self.command("remove", id=added)
        self.assertEqual(self.app.member(sub)["parent"], "")
        with self.assertRaises(ValueError):
            await self.command("configure", provider="cage", option="not-a-real-action")
        await self.command("configure", provider="cage", option="test")
        self.assertEqual(self.engines["cage"].settings, [(str(self.root), "test")])

    async def test_old_task_paths_reopen_as_history_without_replaying_changes(self):
        await self.command("send", target="flow", text="文档复核")
        turn = await self.turn(self.king)
        await self.command("files", items=[dict(path="任务.md", kind="新增"),
            dict(path="约定.md",kind="修改"),dict(path=".env",kind="新增")])
        turn.finish("规划完成")
        for member in (self.worker, self.review, self.liaison):
            (await self.turn(member)).finish("完成")
        await self.drain()
        original = deepcopy(self.app.state["transfers"])
        await self.open(self.other)
        self.assertFalse(self.app.snapshot()["files"])
        (self.root/"任务.md").write_text("当前内容", encoding="utf8")
        await self.open(self.root)
        files = self.app.snapshot()["files"]
        self.assertEqual([f["path"] for f in files], ["约定.md","任务.md"])
        self.assertTrue(all(f["historical"] and not f["source"] for f in files))
        self.assertEqual(original, self.app.state["transfers"])
        await self.command("preview", path="任务.md")
        self.assertTrue(self.sent[-1]["historical"])
        self.assertEqual(self.sent[-1]["text"], "当前内容")
        await self.command("preview", path="约定.md")
        self.assertEqual(self.sent[-1]["kind"], "已移除")
        await self.command("files", items=[dict(path="任务.md", kind="更新")])
        files = self.app.snapshot()["files"]
        self.assertEqual(len(files), 2)
        self.assertFalse(files[0].get("historical"))
        await self.command("clear")
        self.assertNotIn("约定.md", {f["path"] for f in self.app.snapshot()["files"]})

    async def test_final_reviewer_delivers_once_without_liaison(self):
        await self.command("remove", id=self.liaison)
        for member in (self.worker, self.review):
            await self.edit(member, parent=self.king)
        await self.command("send", target="flow", text="只读复核")
        for member, answer in [(self.king, "安排核对"), (self.worker, "待核对"), (self.review, "**核对完成**")]:
            (await self.turn(member)).finish(answer)
        await self.drain()
        run = self.app.state["runs"][0]
        items = [m for m in self.app.state["messages"] if m.get("run") == run["id"]]
        self.assertEqual([m["from"] for m in items], ["user", self.king, self.worker, self.review])
        self.assertEqual(items[-1]["to"], "user")
        self.assertEqual(items[-1]["replyTo"], items[0]["id"])
        self.assertEqual(items[-1]["stage"], "final")
        self.assertEqual(items[-1]["text"], run["summary"])

    async def test_three_providers_assign_order_tree_and_user_delivery(self):
        await self.edit(self.worker, write=True)
        child = await self.edit(name="比对实现", role="worker", provider="gravity", parent=self.worker)
        leaf = await self.edit(name="边界数据", role="worker", provider="cage", parent=child)
        await self.command("send", target="flow", text="重构输入框")
        first = await self.turn(self.king)
        self.assertTrue(self.app.snapshot()["swarming"])
        self.assertTrue(self.turns.empty())
        self.assertIn("重构输入框", first.prompt)
        with self.assertRaises(ValueError):
            await self.edit(self.review, name="忙时重命名")
        with self.assertRaises(ValueError):
            await self.open(self.other)
        first.finish(f"[[assign:{self.worker}]] 只改输入框\n[[assign:{leaf}]] 测试超长字符")
        leaf_turn = await self.turn(leaf)
        self.assertEqual(leaf_turn.bee["provider"], "cage")
        self.assertIn("测试超长字符", leaf_turn.prompt)
        leaf_turn.finish("边界样本A")
        nested = await self.turn(child)
        self.assertIn("边界样本A", nested.prompt)
        nested.finish("对比数据B")
        work = await self.turn(self.worker)
        self.assertIn("对比数据B", work.prompt)
        self.assertIn("只改输入框", work.prompt)
        self.assertFalse(work.bee["write"])
        self.assertIn("只读", work.prompt)
        # Native delegation is tested separately as a hard failure in isolated runs.
        work.event("activity", text="构建中")
        work.event("delta", text="当前进度")
        # The proposal channel never leaks draft bytes into UI or native child records.
        self.assertEqual(self.app.live(self.worker)["stream"], "")
        run = self.app.pipeline
        work.finish(offer("entry.txt", "产物C"))
        review = await self.turn(self.review)
        self.assertEqual(review.bee["provider"], "cage")
        self.assertIn("产物C", review.prompt)
        review.finish(vote(run, reason="通过，证据D"))
        liaison = await self.turn(self.liaison)
        self.assertEqual(liaison.bee["provider"], "gravity")
        self.assertIn("通过，证据D", liaison.prompt)
        self.assertNotIn("产物C", liaison.prompt)
        liaison.finish("交付草稿")
        final = await self.turn(self.king)
        self.assertIn("产物C", final.prompt)
        self.assertFalse((self.root / "entry.txt").exists())
        final.finish(vote(run, answer="最终回复E"))
        await self.drain()
        snap = self.app.snapshot()
        run = snap["runs"][0]
        self.assertEqual((run["status"], run["done"], run["total"]), ("done", 7, 7))
        self.assertIn("只改输入框", run["tasks"][self.worker])
        self.assertIn("测试超长字符", run["tasks"][leaf])
        self.assertTrue(run["summary"].startswith("最终回复E"))
        self.assertEqual((self.root / "entry.txt").read_text(), "产物C")
        self.assertEqual(snap["children"], [])
        replies = [m for m in snap["messages"] if m["to"] == "user"]
        self.assertEqual([(m["from"], m["text"]) for m in replies], [(self.king, run["summary"])])
        self.assertTrue(any(x["type"] == "inbox" for x in self.sent))
        self.assertFalse(snap["swarming"])

    async def test_king_plans_before_its_own_subordinate(self):
        sub = await self.edit(name="直属执行者", role="worker", parent=self.king, provider="gravity")
        await self.command("send", target="flow", text="建立索引")
        king = await self.turn(self.king)
        self.assertTrue(self.turns.empty())
        king.finish(f"[[assign:{sub}]] 确认索引范围")
        work = []
        for _ in range(2):
            current = await self.turn()
            work.append(current)
            current.finish("证据" + current.bee["name"])
        self.assertEqual({a.bee["id"] for a in work}, {sub, self.worker})
        self.assertIn("确认索引范围", next(a for a in work if a.bee["id"] == sub).prompt)
        check = await self.turn(self.review)
        self.assertIn("证据直属执行者", check.prompt)
        check.finish("通过")
        (await self.turn(self.liaison)).finish("完成")
        await self.drain()
        self.assertEqual(self.app.state["runs"][0]["done"], 5)

    async def test_forward_approval_response_mail_and_no_code_fence_routing(self):
        await self.command("send", target=self.worker, text="核实")
        start = await self.turn(self.worker)
        fence = chr(96) * 3
        start.finish(f"{fence}\n[[to:{self.king}]] 不得执行\n{fence}\n[[to:{self.review}]] 需要复核")
        item = await self.decide("forward", False)
        self.assertEqual(item["text"], "需要复核")
        await self.drain()
        self.assertTrue(self.turns.empty())
        self.assertTrue(any(m.get("delivery") == "未转发" for m in self.app.state["messages"]))
        with self.assertRaises(ValueError):
            await self.command("approve", id=item["id"], allow=True)
        await self.command("send", target=self.worker, text="重发")
        (await self.turn(self.worker)).finish(f"[[to:{self.review}]] 核实数字")
        await self.decide("forward")
        review = await self.turn(self.review)
        self.assertIn("核实数字", review.prompt)
        review.finish("核实通过")
        await self.drain()
        self.assertTrue(self.turns.empty())
        request = next(m for m in self.app.state["messages"] if m["text"] == "核实数字")
        reply = next(m for m in self.app.state["messages"] if m["replyTo"] == request["id"])
        self.assertEqual((reply["to"], reply["text"]), (self.worker, "核实通过"))
        await self.command("send", target=self.worker, text="首次收取")
        interrupted = await self.turn(self.worker)
        self.assertIn("核实通过", interrupted.prompt)
        interrupted.reject("暂时未能连上本机会话")
        await self.drain(error=True)
        await self.command("send", target=self.worker, text="收到了吗")
        follow = await self.turn(self.worker)
        self.assertIn("核实通过", follow.prompt)
        follow.finish("收到")
        await self.drain()
        await self.command("send", target=self.worker, text="新的消息")
        fresh = await self.turn(self.worker)
        self.assertNotIn("核实通过", fresh.prompt)
        fresh.finish("新的答复")
        await self.drain()

    async def test_peer_pairing_always_requires_dispatch_approval_and_replies(self):
        ident, auth = await self.peer()
        self.assertNotIn(auth["key"], json.dumps(self.app.snapshot()))
        self.assertNotIn(auth["key"], json.dumps(self.app.state))
        await self.command("trust", on=True)
        await self.command("send", target=ident, text="用户发给外部成员")
        got = await self.app.relay.handle(dict(auth, op="receive", timeout=0))
        self.assertEqual(got["messages"][0]["text"], "用户发给外部成员")
        sent = await self.app.relay.handle(dict(auth, op="send", to=self.worker, text="协作请求"))
        self.assertTrue(self.turns.empty())
        self.assertEqual(self.app.auto_budget, 6)
        await self.decide("forward", True)
        reply = await self.turn(self.worker)
        self.assertIn("协作请求", reply.prompt)
        reply.finish("这是结果")
        await self.drain()
        inbox = (await self.app.relay.handle(dict(auth, op="receive", timeout=0)))["messages"]
        self.assertEqual([(m["text"], m["replyTo"]) for m in inbox], [("这是结果", sent["id"])])
        self.assertEqual(self.app.auto_budget, 6)
        await self.app.relay.handle(dict(auth, op="leave"))
        with self.assertRaises(ValueError):
            await self.app.relay.handle(dict(auth, op="roster"))

    async def test_peer_stage_completes_on_matching_reply_only(self):
        ident, auth = await self.peer("协作窗口")
        await self.edit(ident, enabled=True, role="worker")
        for bee in (self.worker, self.review, self.liaison):
            await self.edit(bee, enabled=False)
        await self.command("send", target="flow", text="整理")
        (await self.turn(self.king)).finish(f"[[assign:{ident}]] 整理数据")
        receipt = (await self.app.relay.handle(dict(auth, op="receive", timeout=2)))["messages"][0]
        self.assertIn("整理数据", receipt["text"])
        self.assertEqual(self.app.pipeline["done"], 1)
        self.assertTrue(self.app.snapshot()["busy"])
        with self.assertRaises(ValueError):
            await self.app.relay.handle(dict(auth, op="send", to="user", replyTo=receipt["id"], text="错误目标"))
        self.assertEqual(self.app.pipeline["done"], 1)
        await self.app.relay.handle(dict(auth, op="send", to=receipt["from"], replyTo=receipt["id"], text="已完成整理"))
        await self.drain()
        self.assertEqual(self.app.state["runs"][0]["done"], 2)
        self.assertEqual(self.app.state["messages"][-1]["to"], "user")
        self.assertEqual(self.app.state["messages"][-1]["text"], "已完成整理")

    async def test_direct_steer_versus_serial_queue(self):
        await self.command("send", target=self.worker, text="第一次")
        active = await self.turn(self.worker)
        active.adapter.steering = True
        await self.command("send", target=self.worker, text="补充条件", interrupt=True)
        self.assertEqual(active.adapter.steers, ["补充条件"])
        active.adapter.steering = RuntimeError("状态未知")
        with self.assertRaisesRegex(RuntimeError, "未知"):
            await self.command("send", target=self.worker, text="不重复提交", interrupt=True)
        active.adapter.steering = False
        await self.command("send", target=self.worker, text="正常排队", interrupt=True)
        self.assertTrue(self.turns.empty())
        active.finish("完成第一次")
        second = await self.turn(self.worker)
        self.assertIn("正常排队", second.prompt)
        self.assertNotIn("不重复提交", second.prompt)
        second.finish("第二轮")
        await self.drain()
        self.assertTrue(self.turns.empty())
        self.assertEqual(self.app.live(self.worker)["queued"], 0)

    async def test_pause_resume_failure_no_duplicate_submissions(self):
        await self.command("send", target="flow", text="排查异常")
        king = await self.turn(self.king)
        await self.command("pause")
        king.finish("交给下游")
        async with asyncio.timeout(3):
            while True:
                snap = await self.states.get()
                if snap["paused"] and snap["runs"] and snap["runs"][0]["done"] == 1:
                    break
        self.assertTrue(self.turns.empty())
        await self.command("pause")
        worker = await self.turn(self.worker)
        worker.reject("不可达")
        await self.drain(error=True)
        snap = self.app.snapshot()
        self.assertEqual(snap["runs"][0]["status"], "error")
        self.assertIn("不可达", snap["runs"][0]["summary"])
        self.assertTrue(self.turns.empty())
        self.assertFalse(snap["paused"])
        self.assertFalse(snap["swarming"])

    async def test_stop_during_startup(self):
        await self.command("send", target="flow", text="马上停止")
        await self.command("stop")
        await self.drain(error=True)
        self.assertFalse(self.app.snapshot()["swarming"])
        self.assertEqual(self.app.state["runs"][0]["status"], "stopped")
        self.assertTrue(self.turns.empty())
        self.assertTrue(all(b["status"] != "waiting" for b in self.app.snapshot()["bees"]))

    async def test_stop_inflight_queued_approval(self):
        await self.command("send", target=self.worker, text="请开始")
        active = await self.turn(self.worker)
        await self.command("send", target=self.worker, text="排队")
        self.app.route(self.worker, self.review, "等待确认")
        await asyncio.wait_for(self.decisions.get(), 2)
        await self.command("stop")
        await self.drain(error=True)
        self.assertTrue(active.adapter.cancelled)
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.pending)
        self.assertEqual(self.app.live(self.worker)["queued"], 0)
        self.assertEqual(self.app.live(self.worker)["status"], "stopped")
        self.assertFalse(any(r.get("delivery") in ("等待确认", "已排队", "处理中")
                             for r in self.app.state["messages"]))

    async def test_parallel_reads_and_single_project_writer(self):
        await self.edit(self.worker, write=True)
        writer2 = await self.edit(name="执行 2", role="worker", provider="gravity", write=True)
        reader = await self.edit(name="并行读", role="worker", provider="cage", write=False)
        await self.command("send", target="flow", text="并发验证")
        (await self.turn(self.king)).finish(f"[[assign:{self.worker}]] 文件 A\n[[assign:{writer2}]] 文件 B")
        run = self.app.pipeline
        turns = [await self.turn(), await self.turn()]
        self.assertFalse(any(t.bee["write"] for t in turns))
        self.assertTrue(self.turns.empty())
        readonly = next(t for t in turns if t.bee["id"] == reader)
        first = next(t for t in turns if t is not readonly)
        first.finish(offer("a.txt", "完成文件 A"))
        second = await self.turn()
        self.assertEqual({first.bee["id"], second.bee["id"]}, {self.worker, writer2})
        self.assertFalse(second.bee["write"])
        second.finish(offer("b.txt", "完成文件 B"))
        readonly.finish("只读验证 C")
        check = await self.turn(self.review)
        for outcome in ("完成文件 A", "完成文件 B"):
            self.assertIn(outcome, check.prompt)
        self.assertNotIn("只读验证 C", check.prompt)
        check.finish(vote(run))
        (await self.turn(self.liaison)).finish("交付草稿")
        final = await self.turn(self.king)
        self.assertEqual(list(self.root.iterdir()), [])
        final.finish(vote(run, answer="并行验证完成"))
        await self.drain()
        self.assertEqual({p.name for p in self.root.iterdir()}, {"a.txt", "b.txt"})

    async def test_usage_change_to_total_only_invalidates_old_context(self):
        await self.command("send", target=self.liaison, text="用量")
        turn = await self.turn(self.liaison)
        turn.event("usage", scope="session", input=61, output=9, cached=3, total=70,
                   context=40, window=1024, model="y")
        turn.event("usage", scope="session", total=100)
        turn.finish("完成")
        await self.drain()
        usage = self.app.member(self.liaison)["usage"]
        self.assertEqual(usage["total"], 100)
        self.assertFalse({"context", "window", "input", "output", "cached"} & usage.keys())

    async def test_usage_snapshots_roll_up_only_in_active_project(self):
        reset = int(time.time()) + 3600
        for number in (1, 2):
            await self.command("send", target=self.worker, text=f"第{number}轮")
            work = await self.turn(self.worker)
            work.event("usage", scope="turn", input=100, output=1, cached=20, total=101)
            work.event("usage", scope="turn", input=100, output=25, cached=20, total=125,
                       context=90 + number, window=500, model="work-x")
            work.finish("完成本轮")
            await self.drain()
        await self.command("send", target=self.review, text="校对")
        review = await self.turn(self.review)
        review.event("session", id="cage-thread")
        review.event("usage", scope="session", input=60, output=10, total=70)
        review.event("usage", scope="session", input=66, output=12, cached=6, total=78,
                     context=40, window=1000, model="review-y", limits=[
                         {"name": "短周期", "percent": 38.5, "reset": reset},
                         {"name": "过期", "percent": 18, "reset": reset - 7200},
                         {"name": "非法值", "percent": -1},
                     ])
        review.finish("通过")
        await self.drain()
        snap = self.app.snapshot()
        usage = {b["id"]: b["usage"] for b in snap["bees"] if b.get("usage")}
        self.assertEqual(set(usage), {self.worker, self.review})
        self.assertEqual(sum(item["total"] for item in usage.values()), 328)
        self.assertEqual(sum(item["cached"] for item in usage.values()), 46)
        self.assertEqual((usage[self.worker]["input"], usage[self.worker]["output"]), (200, 50))
        self.assertEqual((usage[self.worker]["context"], usage[self.worker]["window"]), (92, 500))
        self.assertEqual((usage[self.review]["model"], usage[self.review]["context"]), ("review-y", 40))
        self.assertEqual(snap["providers"]["cage"]["limits"],
                         [{"name": "短周期", "percent": 38.5, "reset": reset}])
        await self.command("trust", on=True)
        await self.open(self.other)
        self.assertFalse(any(b.get("usage") for b in self.app.bees))
        self.assertFalse(self.app.state["messages"])
        self.assertFalse(self.app.state["trust"])
        self.assertFalse(self.app.auto_budget)
        self.assertFalse(self.app.providers["cage"].get("limits"))
        await self.open(self.root)
        self.assertFalse(self.app.state["trust"])
        self.assertEqual(sum(b.get("usage", {}).get("total", 0) for b in self.app.bees), 328)
        self.assertEqual(self.app.member(self.review)["session"], "cage-thread")
        self.assertEqual(self.app.state["messages"][-1]["text"], "通过")
        await self.edit(self.review, session="")
        self.assertNotIn("usage", self.app.member(self.review))
        await self.command("clear")
        self.assertFalse(any(b.get("usage") for b in self.app.bees))
        self.assertFalse(any(self.app.state[k] for k in ("messages", "runs", "children", "events")))

    async def test_reopen_tracks_only_status_and_switches_cleanly_between_subscriptions(self):
        seen = asyncio.Queue()
        async def watch(root, session, emit):
            stopped = asyncio.Event()
            emit(dict(type="remote",status="running"))
            seen.put_nowait((root,session,emit,stopped))
            try:
                await asyncio.Event().wait()
            finally:
                stopped.set()

        self.engines["codex"].watch_status = watch
        person = self.app.member(self.worker)
        person.update(session="codex-thread",attached=True)
        await self.open(self.other)
        await self.open(self.root)
        root,sid,send,stop = await asyncio.wait_for(seen.get(),2)
        self.assertEqual((root,sid),(str(self.root),"codex-thread"))
        info = self.app.live(self.worker)
        self.assertTrue(info["tracking"])
        self.assertFalse(info["observing"] or info.get("requests"))
        self.assertEqual(info["remoteStatus"],"running")
        send(dict(type="incoming",text="有意发送的越界正文"))
        send(dict(type="session",id="other-session"))
        send(dict(type="remote",status="waiting"))
        self.assertEqual(info["remoteStatus"],"waiting")
        self.assertFalse(self.app.state["messages"] or self.app.jobs)
        self.assertEqual(self.app.member(self.worker)["session"],sid)
        self.assertNotIn(self.worker,self.app.adapters)
        await self.command("observe",id=self.worker,on=True)
        await asyncio.wait_for(stop.wait(),2)
        listener=self.app.adapter(self.app.member(self.worker))
        await asyncio.wait_for(listener.observing.wait(),2)
        self.assertNotIn(self.worker,self.app.trackers)
        listener.emit(dict(type="remote",status="idle"))
        send(dict(type="remote",status="running"))
        self.assertEqual(info["remoteStatus"],"idle")
        await self.command("observe",id=self.worker,on=False)
        _,_,new_send,new_stop = await asyncio.wait_for(seen.get(),2)
        new_send(dict(type="remote",status="idle"))
        self.assertTrue(info["tracking"] and not info["observing"])
        self.assertEqual(info["remoteStatus"],"idle")
        await self.open(self.other)
        self.assertTrue(new_stop.is_set())
        new_send(dict(type="remote",status="running"))
        self.assertFalse(self.app.trackers)
        self.assertNotIn(self.worker,self.app.runtime)
        self.assertFalse(self.app.state["messages"])

    async def test_multiple_old_private_bindings_only_reuse_the_final_chat(self):
        await self.command("preset",mixed=False)
        for index,b in enumerate(self.app.bees):
            b.update(session=f"private-{index}")
        before = deepcopy(self.app.bees)
        plan = self.app.snapshot()["room"]
        stale = plan | {"temporary":[]}
        with self.assertRaisesRegex(ValueError,"会话状态"):
            await self.command("send",target="flow",text="预览已过期",flow=stale)
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.state["runs"])
        await self.command("send",target="flow",text="所有角色一起交付",flow=plan)
        for i,b in enumerate(before):
            turn = await self.turn(b["id"])
            self.assertEqual(bool(turn.bee.get("ephemeral")),i!=3)
            self.assertEqual(turn.bee["session"],"" if i!=3 else "private-3")
            self.assertTrue(turn.bee["noFork"])
            turn.finish(f"交付 {i}")
        await self.drain()
        self.assertEqual(self.app.bees,before)
        self.assertEqual(self.app.state["runs"][0]["summary"],"交付 3")
        self.assertFalse(self.app.temporary)

    async def test_observed_session_is_read_only_and_isolated_across_reopens(self):
        await self.edit(self.worker, session="codex-passive")
        listener = self.app.adapter(self.app.member(self.worker))
        await asyncio.wait_for(listener.observing.wait(), 3)
        self.assertTrue(self.app.live(self.worker)["observing"])
        with self.assertRaises(ValueError):
            await self.edit(self.king, session="codex-passive")
        with self.assertRaises(ValueError):
            await self.command("send", target=self.worker, text="不应派送")
        with self.assertRaises(ValueError):
            await self.command("send", target="flow", text="不应派送")
        listener.emit(dict(type="incoming", text="已收到，只观察"))
        msg = self.app.state["messages"][-1]
        self.assertEqual((msg["from"], msg["to"], msg["text"]), (self.worker, "user", "已收到，只观察"))
        self.assertTrue(msg["passive"])
        await self.open(self.other)
        self.assertTrue(listener.closed)
        listener.emit(dict(type="incoming", text="旧回调"))
        self.assertFalse(self.app.state["messages"])
        with self.assertRaises(ValueError):
            await self.app.command("files", {"root": str(self.root), "items": [{"path": "旧内容"}]})
        self.assertFalse(self.app.snapshot()["files"])
        await self.open(self.root)
        self.assertFalse(self.app.observers)
        listener.emit(dict(type="incoming", text="旧回调重放"))
        self.assertEqual([m["text"] for m in self.app.state["messages"]], ["已收到，只观察"])
        await self.command("observe", id=self.worker, on=True)
        replacement = self.app.adapter(self.app.member(self.worker))
        self.assertIsNot(replacement, listener)
        await asyncio.wait_for(replacement.observing.wait(), 3)
        await self.command("observe", id=self.worker, on=False)
        self.assertTrue(replacement.closed)
        self.assertFalse(self.app.live(self.worker)["observing"])
        self.assertTrue(self.turns.empty())

    async def test_crash_recovery_stops_incomplete_work_without_replay(self):
        await self.command("trust", on=True)
        await self.command("send", target="flow", text="只运行一次")
        active = await self.turn(self.king)
        active.event("child", id="native-child", name="原生子代理", status="running", text="工作中")
        self.app.save()
        path = self.store.path(self.app.root)
        self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
        self.assertEqual(stat.S_IMODE(path.parent.stat().st_mode), 0o700)
        self.assertNotIn(self.root, path.parents)
        restarted = self.store.load(self.app.root)
        self.assertFalse(restarted["trust"])
        self.assertEqual(restarted["children"][0]["status"], "stopped")
        self.assertEqual(restarted["runs"][0]["status"], "stopped")
        self.assertGreaterEqual(restarted["runs"][0]["end"], restarted["runs"][0]["start"])
        self.assertEqual([m["text"] for m in restarted["messages"]], ["只运行一次"])
        await self.command("stop")
        await self.drain(error=True)
        self.assertTrue(self.turns.empty())
        self.assertEqual(self.app.snapshot()["runs"][0]["status"], "stopped")

    async def test_trusted_forward_budget_and_automatic_reply_limit(self):
        await self.command("trust", on=True)
        for count in range(6):
            result = self.app.route(self.worker, self.review, f"问题{count + 1}")
            self.assertFalse(self.app.pending)
            self.assertEqual(self.app.snapshot()["remaining"], 5 - count)
            review = await self.turn(self.review)
            review.finish(f"回答{count + 1}")
            await self.drain()
            self.assertTrue(any(m["replyTo"] == result["id"] and m["to"] == self.worker
                                for m in self.app.state["messages"]))
        self.app.route(self.worker, self.review, "越过预算")
        await self.decide("forward", False)
        await self.drain()
        self.assertTrue(self.turns.empty())
        self.assertFalse(self.app.pending)
        self.assertEqual(self.app.snapshot()["remaining"], 0)
        self.assertEqual(len(self.app.live(self.worker)["mail"]), 6)

    async def file_batch(self, *paths, force=False):
        await self.command("files", items=[{"path": name, "kind": "修改"} for name in paths], force=force)
        if self.app.changes.task:
            await asyncio.wait_for(self.app.changes.task, 3)

    async def preview(self, name):
        pos = len(self.sent)
        await self.command("preview", path=name)
        return next(entry for entry in self.sent[pos:] if entry["type"] == "preview")

    async def test_watch_report_matches_tool_path_and_links_stay_filtered(self):
        src = self.root / "组件.js"
        src.write_text("export default 1", encoding="utf8")
        private = self.root / ".ssh"
        private.mkdir()
        (private / "dummy.txt").write_text("simulated private note", encoding="utf8")
        shortcut = self.root / "shortcut"
        shortcut.symlink_to(private, target_is_directory=True)
        await self.command("send", target=self.worker, text="确认工具报告")
        turn = await self.turn(self.worker)
        turn.event("change", path=str(src))
        await self.file_batch(src.name, "shortcut/dummy.txt")
        matched = [r for r in self.app.snapshot()["files"] if r["path"] == src.name]
        self.assertEqual([r["source"] for r in matched], [self.worker])
        self.assertEqual((await self.preview(src.name))["text"], "export default 1")
        with self.assertRaises(ValueError):
            await self.preview("shortcut/dummy.txt")
        turn.finish("已确认")
        await self.drain()

    async def test_file_events_trigger_one_cage_refresh_and_local_safe_preview(self):
        cage = self.engines["cage"]
        self.assertFalse(cage.refreshed)
        await self.command("watching", ok=True)
        self.assertTrue(self.app.snapshot()["fs"])
        current = self.root / "前端 1.txt"
        current.write_text("可见改动\npassword=samplefixture\n", encoding="utf8")
        binary = self.root / "binary.txt"
        binary.write_bytes(b"data\0goes here")
        external = self.other / "private.txt"
        external.write_text("项目外", encoding="utf8")
        symlink = self.root / "link.txt"
        symlink.symlink_to(external)
        excluded = [".env", ".env.local", "credentials.json", "src/name.key", "node_modules/test.js",
                    ".git/config", "../outside", str(external)]
        await self.file_batch(*excluded)
        self.assertFalse(cage.refreshed)
        self.assertFalse(self.app.snapshot()["files"])
        await self.file_batch(current.name, current.name, binary.name, symlink.name, "gone.txt")
        rows = self.app.snapshot()["files"]
        self.assertEqual(len(rows), 4)
        self.assertEqual({r["path"] for r in rows}, {current.name, binary.name, symlink.name, "gone.txt"})
        self.assertEqual(cage.refreshed, [str(self.root)])
        for invalid in (symlink.name, binary.name, "unlisted.txt", *excluded):
            with self.subTest(path=invalid), self.assertRaises(ValueError):
                await self.preview(invalid)
        result = await self.preview(current.name)
        self.assertIn("可见改动", result["text"])
        self.assertNotIn("samplefixture", result["text"])
        self.assertFalse(result["partial"])
        self.assertEqual((await self.preview("gone.txt"))["kind"], "已移除")
        await self.file_batch(".git/index", ".git/HEAD")
        self.assertEqual(cage.refreshed, [str(self.root)])
        current.write_bytes(b"a" * 42_000)
        cage.fail_refresh = True
        await self.file_batch(current.name)
        self.assertIn("Cage", self.app.snapshot()["fileAlert"])
        self.assertTrue((await self.preview(current.name))["partial"])
        cage.fail_refresh = False
        await self.file_batch(current.name)
        self.assertFalse(self.app.snapshot()["fileAlert"])
        self.assertEqual(cage.refreshed, [str(self.root)] * 3)
        await self.open(self.other)
        self.assertFalse(self.app.snapshot()["files"])
        with self.assertRaises(ValueError):
            await self.preview(current.name)

    @unittest.skipUnless(os.access("/usr/bin/git", os.X_OK), "Local Git is unavailable")
    async def test_git_diff_staged_unstaged_and_preexisting_changes(self):
        def git(*args):
            return subprocess.run(
                ["/usr/bin/git", "-c", "core.hooksPath=/dev/null", "-c", "user.name=Fixture",
                 "-c", "user.email=local@example.invalid", "-c", "commit.gpgSign=false", *args],
                env={"PATH": "/usr/bin:/bin", "HOME": str(self.tmp), "GIT_CONFIG_NOSYSTEM": "1",
                     "GIT_CONFIG_GLOBAL": "/dev/null", "GIT_TERMINAL_PROMPT": "0", "GIT_ALLOW_PROTOCOL": ""},
                cwd=self.root, capture_output=True, check=True, stdin=subprocess.DEVNULL, timeout=5)

        await asyncio.to_thread(git, "init", "-q")
        tracked = self.root / "本地 file.txt"
        tracked.write_text("base\n", encoding="utf8")
        await asyncio.to_thread(git, "add", "--", tracked.name)
        await asyncio.to_thread(git, "commit", "-qm", "fixture")
        tracked.write_text("staged\n", encoding="utf8")
        await asyncio.to_thread(git, "add", "--", tracked.name)
        tracked.write_text("staged\nworking\n", encoding="utf8")
        (self.root / ".env").write_text("ignored", encoding="utf8")
        await self.file_batch(force=True)
        state = self.app.snapshot()
        self.assertTrue(state["git"])
        self.assertEqual([(row["path"], row["git"]) for row in state["files"]], [(tracked.name, "MM")])
        diff = await self.preview(tracked.name)
        self.assertEqual(diff["kind"], "相对 HEAD")
        self.assertIn("-base", diff["text"])
        self.assertIn("+staged", diff["text"])
        self.assertIn("+working", diff["text"])
        self.assertFalse(self.engines["cage"].refreshed)
        tracked.unlink()
        await self.file_batch(tracked.name)
        deleted = await self.preview(tracked.name)
        self.assertIn("-base", deleted["text"])
        self.assertNotIn("+working", deleted["text"])

    async def test_clear_pending_team_replies_before_next_direct_message(self):
        await self.command("trust", on=True)
        self.app.route(self.worker, self.review, "待核对")
        (await self.turn(self.review)).finish("上次工作的复核结果")
        await self.drain()
        await self.command("clear")
        await self.command("send", target=self.worker, text="全新目标")
        task = await self.turn(self.worker)
        self.assertNotIn("上次工作的复核结果", task.prompt)
        task.finish("收到")
        await self.drain()

    async def test_peer_answer_respects_forward_approval_with_group_trust(self):
        ident, auth = await self.peer("配对窗口")
        await self.edit(ident, enabled=True)
        for bee in (self.worker, self.review, self.liaison):
            await self.edit(bee, enabled=False)
        await self.command("trust", on=True)
        await self.command("send", target="flow", text="异步分工")
        (flow_job,) = self.app.jobs
        (await self.turn(self.king)).finish("窗口核对")
        request = (await self.app.relay.handle(dict(auth, op="receive", timeout=2)))["messages"][0]
        await self.app.relay.handle(dict(auth, op="send", to=request["from"], replyTo=request["id"],
                                         text=f"[[to:{self.king}]] 额外复查"))
        await asyncio.wait_for(flow_job, 3)
        self.assertEqual(self.app.snapshot()["remaining"], 6)
        if "forward" in self.app.jobs.values():
            await self.decide("forward", False)
        await self.drain()
        self.assertTrue(self.turns.empty())

    async def test_stop_marks_active_native_children_without_touching_observers(self):
        await self.edit(self.liaison, session="gravity-thread")
        observer = self.app.adapter(self.app.member(self.liaison))
        await asyncio.wait_for(observer.observing.wait(), 3)
        observer.emit(dict(type="child", id="independent", status="running", name="观察中的子任务"))
        await self.command("send", target=self.worker, text="开始后中止")
        active = await self.turn(self.worker)
        for status in ("running", "waiting", "done"):
            active.event("child", id=status, name=status, status=status)
        await self.command("stop")
        await self.drain(error=True)
        children = {c["id"]: c["status"] for c in self.app.snapshot()["children"]}
        self.assertEqual(children, {"independent": "running", "running": "stopped",
                                    "waiting": "stopped", "done": "done"})
        self.assertTrue(self.app.live(self.liaison)["observing"])

    async def test_numbered_names_stay_unique_on_promote_and_edit(self):
        self.assertEqual([b["name"] for b in self.app.bees],
                         ["Supervisor1", "Bee1", "Reviewer1", "Liaison1"])
        leaf = await self.edit(parent=self.worker)
        self.assertEqual(self.app.member(leaf)["name"], "Bee2")
        await self.edit(leaf, role="review")
        self.assertEqual(self.app.member(leaf)["name"], "Reviewer2")
        await self.edit(self.worker, role="king")
        self.assertEqual(self.app.member(self.worker)["name"], "Supervisor1")
        self.assertEqual(self.app.member(self.king)["name"], "Bee1")
        await self.edit(leaf, name="QA9")
        await self.edit(leaf, role="liaison")
        self.assertEqual(self.app.member(leaf)["name"], "QA9")
        self.app.event(leaf, {"type":"child","id":"new","name":"engine-created"})
        self.assertEqual(self.app.state["children"][0]["name"],"Subagent1")

    async def test_named_routing_with_opt_in_bounded_round_trip(self):
        await self.command("trust", on=True, roundTrips=True)
        await self.command("send", target=self.worker, text="核实")
        (await self.turn(self.worker)).finish("[[to:Reviewer1]] 帮我核对")
        audit = await self.turn(self.review)
        self.assertIn("帮我核对",audit.prompt)
        audit.finish("原始答复")
        back = await self.turn(self.worker)
        self.assertIn("原始答复",back.prompt)
        back.finish("已核实\n[[to:Reviewer1]] 不应循环")
        await self.drain()
        self.assertTrue(self.turns.empty())
        self.assertEqual(self.app.auto_budget,4)
        self.assertFalse(self.app.live(self.worker)["mail"])
        self.assertEqual(self.app.state["messages"][-1]["to"],"user")
        self.assertTrue(any(m.get("delivery")=="已回传" for m in self.app.state["messages"]))

    async def test_incoming_proposals_must_be_armed_and_approved(self):
        await self.edit(self.liaison,session="gravity-thread")
        agent = self.app.adapter(self.app.member(self.liaison))
        await asyncio.wait_for(agent.observing.wait(),3)
        await self.command("trust", on=True, roundTrips=True)
        agent.emit(dict(type="incoming",text="[[to:Bee1]] 未主动接收"))
        self.assertFalse(self.app.jobs)
        await self.command("observe", id=self.liaison,on=True,requests=True)
        agent.emit(dict(type="incoming",text="[[to:Bee1]] 请核对"))
        await self.decide("forward")
        (await self.turn(self.worker)).finish("有回执")
        await self.drain()
        self.assertEqual(self.app.auto_budget,6)
        self.assertFalse(self.app.jobs)
        self.assertNotIn("mail",self.app.snapshot()["bees"][-1])
        await self.open(self.other)
        await self.open(self.root)
        self.assertEqual(self.app.snapshot()["bees"][-1]["replies"],1)
        self.assertFalse(self.app.live(self.liaison).get("requests"))
        await self.command("resumeMail",id=self.liaison)
        back = await self.turn(self.liaison)
        self.assertIn("有回执",back.prompt)
        back.finish("收到")
        await self.drain()
        self.assertEqual(self.app.snapshot()["bees"][-1]["replies"],0)
        with self.assertRaises(ValueError):
            await self.command("resumeMail",id=self.liaison)

    async def test_stream_tail_event_is_bounded_and_scoped(self):
        await self.command("send", target=self.worker,text="仅测试")
        turn = await self.turn(self.worker)
        self.app.flush()
        start = len(self.sent)
        for _ in range(15):
            turn.event("delta",text="字"*120)
        self.app._flush_streams()
        chunk = self.sent[start]
        self.assertEqual((chunk["type"],chunk["root"]),("stream",self.app.root))
        self.assertEqual(len(chunk["pieces"][0]["text"]),1400)
        self.assertNotIn("messages",chunk)
        turn.finish("reply")
        await self.drain()
        self.assertIn(self.worker,self.app.idle_closers)
        await self.open(self.other)
        self.assertFalse(self.app.idle_closers)

    async def test_actual_quota_is_scoped_fresh_and_cleared(self):
        expiry=int(time.time())+3600
        self.app.event(self.review,dict(type="usage",limits=[dict(name="7 天",percent=32,reset=expiry)]))
        await self.open(self.other)
        self.assertNotIn("limits",self.app.providers["cage"])
        await self.open(self.root)
        self.assertTrue(self.app.providers["cage"]["fromCall"])
        self.assertEqual(self.app.providers["cage"]["limits"][0]["percent"],32)
        await self.command("clear")
        self.assertFalse(self.app.state["reports"])
        self.assertNotIn("limits",self.app.providers["cage"])


    async def test_use_same_team_in_new_folder_without_carrying_rights_or_messages(self):
        peer_id,_ = await self.peer("Other1")
        await self.edit(self.worker,write=True,model="x")
        await self.edit(parent=self.worker,role="review",provider="cage",duty="验证接口")
        await self.command("trust",on=True,roundTrips=True)
        self.app.message("user","flow","原项目消息")
        self.app.event(self.worker,dict(type="session",id="saved-thread"))
        self.app.event(self.worker,dict(type="usage",total=203))
        ids = {m["id"] for m in self.app.bees}
        self.assertIn(peer_id,ids)
        await self.command("open",path=str(self.other),copyFrom=str(self.root))
        self.assertEqual(self.app.root,str(self.other))
        self.assertEqual(len(self.app.bees),5)
        self.assertFalse(any(b["id"] in ids or b["session"] or b["write"] or b.get("usage") for b in self.app.bees))
        self.assertFalse(any(self.app.state[k] for k in ("peers","messages","trust")))
        worker=next(b for b in self.app.bees if b["name"]=="Bee1")
        self.assertEqual(worker["model"],"x")
        self.assertEqual(self.app.bees[-1]["parent"],worker["id"])
        self.assertEqual(self.app.bees[-1]["duty"],"验证接口")
        with self.assertRaises(ValueError):
            await self.command("open",path=str(self.root),copyFrom=str(self.other))
        self.assertEqual(self.app.root,str(self.other))
        await self.open(self.root)
        self.assertTrue(self.app.member(self.worker)["write"])
        self.assertEqual(self.app.state["messages"][-1]["text"], "原项目消息")
        self.assertIn(peer_id,self.app.state["peers"])

