"""Activity receipts through Studio commands, simulated adapters and disposable projects."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest

from common import Store
from studio import Studio, WINDOWS

if __package__:
    from . import test_workflow as fixtures
    from .test_automatic import proposal, step
else:
    import test_workflow as fixtures
    from test_automatic import proposal, step


RATE = dict(provider="codex", model="xyz", currency="CNY", input="2", cached="0.5", output="10")
SAMPLE = dict(model="xyz", input=3, cached=2, output=1, total=4)


class Activity(unittest.IsolatedAsyncioTestCase):
    command = fixtures.TestWorkflow.command
    open = fixtures.TestWorkflow.open
    turn = fixtures.TestWorkflow.turn
    drain = fixtures.TestWorkflow.drain

    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root, self.other = base / "计费工作间", base / "另一个项目"
        self.root.mkdir()
        self.other.mkdir()
        self.store = Store(base / "profile")
        self.turns = asyncio.Queue()
        sources = ("codex",) if WINDOWS else ("codex", "cage")
        self.engines = {name: fixtures.Engine(name, self.turns) for name in sources}
        self.app = Studio(lambda packet: None, self.store, modules=self.engines)
        self.addAsyncCleanup(self.close_app)
        await self.app.command("setSources", dict(sources=list(sources)))
        self.app.preferences["supervisorOnly"] = False
        await self.open(self.root)
        self.king = self.app.snapshot()["bees"][0]["id"]

    async def close_app(self):
        await self.app.close()

    def serial(self, ident):
        start = next(e for e in reversed(self.app.snapshot()["events"])
                     if e["kind"] == "start" and e["bee"] == ident)
        self.assertTrue(start.get("turn"))
        return start["turn"]

    async def direct(self, ident=None):
        ident = ident or self.king
        await self.command("send", target=ident, text="本轮用量测试")
        return await self.turn(ident), self.serial(ident)

    def receipt(self, serial, status="done", *, kinds=(), provider="codex", **expected):
        events = [e for e in self.app.snapshot()["events"] if e.get("turn") == serial]
        self.assertTrue(events)
        self.assertEqual(len({e["bee"] for e in events}), 1)
        self.assertTrue(set(kinds) <= {e["kind"] for e in events})
        meters = [e["meter"] for e in events]
        owners = sum(m.get("owner") is True for m in meters)
        self.assertEqual(owners, 0 if status == "running" else 1)
        for meter in meters:
            for name, value in dict(turn=serial, status=status, provider=provider, **expected).items():
                self.assertEqual(meter.get(name), value, name)
            for name in ("cost", "costMax"):
                if name in meter:
                    self.assertIsInstance(meter[name], str)
        common = [{k: v for k, v in m.items() if k != "owner"} for m in meters]
        self.assertTrue(all(m == common[0] for m in common))
        return common[0]

    def owners(self):
        return [e["meter"] for e in self.app.snapshot()["events"] if e.get("meter", {}).get("owner")]

    async def test_one_receipt_joins_start_status_activity_children_and_done_across_restart(self):
        self.app.preferences["rates"] = [RATE]
        work, serial = await self.direct()
        work.event("status", text="核查入口")
        work.event("usage", scope="turn", model="xyz", input=1, cached=0, output=0, total=1)
        self.receipt(serial, "running", kinds=("start", "status"), total=1, cost="0.000002")
        work.event("child", id="helper", status="running", text="检查中")
        work.event("activity", text="核对结果")
        work.event("usage", scope="turn", **SAMPLE)
        work.event("child", id="helper", status="done", text="核对结束")
        work.finish("完成")
        await self.drain()
        # Three input tokens include two cache hits: (1×2 + 2×0.5 + 1×10) / 1,000,000.
        kinds = ("start", "status", "child", "activity", "done")
        receipt = self.receipt(serial, kinds=kinds, **SAMPLE, cost="0.000013", currency="CNY", basis="custom")
        self.assertEqual(len(self.owners()), 1)
        await self.app.close()
        saved = json.loads(self.store.path(str(self.root)).read_text(encoding="utf8"))
        events = [e for e in saved["events"] if e.get("turn") == serial]
        self.assertEqual(sum(e["kind"] == "child" for e in events), 2)
        self.assertEqual(sum("meter" in e for e in events), 1)

        # The original receipt survives a fresh Studio, even without the old rate.
        self.app = Studio(lambda packet: None, self.store, modules=self.engines)
        await self.open(self.root)
        self.assertEqual(self.receipt(serial, kinds=kinds), receipt)
        self.assertEqual(len(self.owners()), 1)
        self.assertTrue(self.turns.empty())

    async def test_concurrent_members_on_one_model_keep_separate_receipts(self):
        self.app.preferences["rates"] = [RATE]
        worker = await self.app.edit(dict(name="并行核验", role="worker", provider="codex"))
        left, first = await self.direct()
        right, second = await self.direct(worker)
        self.assertNotEqual(first, second)
        left.event("usage", scope="turn", **SAMPLE)
        right.event("usage", scope="turn", model="xyz", input=5, cached=1, output=1, total=6)
        left.event("status", text="检查甲")
        right.event("status", text="检查乙")
        # The old session's sample predates either dispatch.
        left.event("usage", scope="session", sampleAt=1, total=12345)
        self.receipt(first, "running", **SAMPLE, cost="0.000013")
        self.receipt(second, "running", total=6, cost="0.0000185")
        right.finish("乙")
        left.finish("甲")
        await self.drain()
        self.receipt(first, kinds=("status", "done"), **SAMPLE, cost="0.000013")
        self.receipt(second, kinds=("status", "done"), total=6, cost="0.0000185")
        self.assertCountEqual([m["turn"] for m in self.owners()], [first, second])

    async def test_temporary_session_replaces_partial_reports_without_charging_the_supervisor(self):
        self.app.preferences["rates"] = [RATE]
        worker = await self.app.edit(dict(name="独立执行", role="worker", provider="codex"))
        delegate = dict(leader=self.king, members=[self.king, worker], intent="deliver")
        await self.command("send", target="flow", text="交付检查报告", delegate=delegate)
        plan = await self.turn(self.king)
        planning = self.serial(self.king)
        plan.event("usage", scope="turn", model="xyz", input=10, cached=0, output=1, total=11)
        plan.finish(proposal(step("check", worker) | dict(deliverable="核验结果"), intent="deliver"))
        work = await self.turn(worker)
        working = self.serial(worker)
        self.assertTrue(work.bee["ephemeral"])
        work.event("usage", scope="session", model="xyz", input=3, cached=1, output=0, total=3)
        self.receipt(working, "running", total=3, cost="0.0000045")
        work.event("usage", scope="session", **SAMPLE)
        work.finish("核验完成")
        wrap = await self.turn(self.king)
        wrapping = self.serial(self.king)
        self.assertEqual(len({planning, working, wrapping}), 3)
        work.event("usage", scope="session", model="xyz", total=99999)
        wrap.event("usage", scope="turn", model="xyz", input=5, cached=5, output=1, total=6)
        wrap.finish("已汇总")
        await self.drain()
        self.receipt(planning, total=11, cost="0.00003")
        self.receipt(working, **SAMPLE, cost="0.000013")
        self.receipt(wrapping, total=6, cost="0.0000125")
        self.assertCountEqual([m["turn"] for m in self.owners()], [planning, working, wrapping])
        self.assertEqual(sum(m["total"] for m in self.owners()), 21)

    async def test_exact_model_beats_provider_default_and_zero_is_distinct_from_unknown(self):
        default = RATE | dict(model="", currency="EUR", input="3", cached="1", output="4")
        free = RATE | dict(model="free", currency="EUR", input="0", cached="0", output="0")
        self.app.preferences["rates"] = [default, RATE, free]
        for model, currency, cost in (("xyz", "CNY", "0.000013"), ("xyz-2", "EUR", "0.000009"),
                                      ("free", "EUR", "0")):
            with self.subTest(model=model):
                turn, serial = await self.direct()
                turn.event("usage", scope="turn", **(SAMPLE | dict(model=model)))
                turn.finish("完成")
                await self.drain()
                self.receipt(serial, model=model, total=4, currency=currency, cost=cost, basis="custom")
        self.app.preferences["rates"] = []
        turn, serial = await self.direct()
        # A Codex event cannot claim a Cage client's bill.
        turn.event("usage", scope="turn", **SAMPLE, costUSD=0.5, costScope="turn")
        turn.finish("无匹配费率")
        await self.drain()
        self.receipt(serial, **SAMPLE, cost=None, currency=None, basis=None)
        self.assertEqual([m.get("cost") for m in self.owners()], ["0.000013", "0.000009", "0", None])

    async def test_missing_cache_breakdown_is_a_range_and_bad_totals_are_not_priced(self):
        self.app.preferences["rates"] = [RATE]
        turn, serial = await self.direct()
        turn.event("usage", scope="turn", model="xyz", input=6, output=2, total=8)
        turn.finish("未报告缓存命中量")
        await self.drain()
        self.receipt(serial, total=8, cost="0.000023", costMax="0.000032", basis="custom", currency="CNY")
        for fields in (dict(total=8), dict(input=6, output=2, total=99), dict(input=6, output=2, cached=7),
                       dict(input=6, output=2, mixedModels=True), dict(input=6, output=2, incomplete=True)):
            with self.subTest(fields=fields):
                turn, serial = await self.direct()
                turn.event("usage", scope="turn", model="xyz", **fields)
                turn.finish("无法确认本轮单价或明细")
                await self.drain()
                self.receipt(serial, cost=None, costMax=None)

    async def test_builtin_price_is_dated_and_labelled_as_an_estimate(self):
        turn, serial = await self.direct()
        turn.event("usage", scope="turn", model="gpt-5.2", input=1000, cached=500, output=10, total=1010)
        turn.finish("已答复")
        await self.drain()
        meter = self.receipt(serial, total=1010, basis="estimate", currency="USD")
        self.assertRegex(meter["cost"], r"^0\.\d*[1-9]$")
        self.assertRegex(meter["rateDate"], r"^\d{4}-\d{2}-\d{2}$")

    @unittest.skipIf(WINDOWS, "Claude Cage is available on macOS only")
    async def test_cage_reported_dollars_override_custom_prices_and_only_charge_session_deltas(self):
        cage = next(b["id"] for b in self.app.snapshot()["bees"] if b["provider"] == "cage")
        self.app.preferences["rates"] = [RATE | dict(provider="cage")]
        initial, first = await self.direct(cage)
        initial.event("session", id="cage-owned")
        initial.event("usage", scope="session", model="xyz", input=0, output=0, cached=0, total=0,
                      costUSD=0, costScope="session")
        initial.finish("本轮无消耗")
        await self.drain()
        self.receipt(first, provider="cage", total=0, cost="0", currency="USD", basis="reported")

        work, second = await self.direct(cage)
        work.event("usage", scope="session", model="xyz", input=2, output=0, cached=1, total=2,
                   costUSD=0.000003, costScope="session")
        work.event("usage", scope="session", **SAMPLE, costUSD=0.000017, costScope="session")
        work.finish("第一份结果")
        await self.drain()
        self.receipt(second, provider="cage", **SAMPLE, cost="0.000017", currency="USD", basis="reported")

        more, third = await self.direct(cage)
        more.event("usage", scope="session", model="xyz", input=4, output=3, cached=2, total=7,
                   costUSD=0.000028, costScope="session")
        more.finish("第二份结果")
        await self.drain()
        self.receipt(third, provider="cage", total=3, input=1, output=2, cached=0,
                     cost="0.000011", currency="USD", basis="reported")

    async def test_old_session_requires_a_baseline_and_a_reset_never_charges_history(self):
        self.app.preferences["rates"] = [RATE]
        original, serial = await self.direct()
        original.event("session", id="dedicated")
        original.finish("先前会话没有用量报告")
        await self.drain()
        self.receipt(serial, total=None, cost=None)
        await self.open(self.other)
        await self.open(self.root)

        # A first cumulative reading on a restored session includes unknown past work.
        baseline, first = await self.direct()
        baseline.event("usage", scope="session", model="xyz", input=80, cached=10, output=20, total=100)
        baseline.finish("会话累计量")
        await self.drain()
        self.receipt(first, total=None, cost=None)
        work, second = await self.direct()
        work.event("usage", scope="session", model="xyz", input=82, cached=11, output=21, total=103)
        work.event("usage", scope="session", model="xyz", input=87, cached=12, output=23, total=110)
        work.finish("本轮增量")
        await self.drain()
        self.receipt(second, input=7, cached=2, output=3, total=10, cost="0.000041", basis="custom")
        reset, third = await self.direct()
        reset.event("usage", scope="session", **SAMPLE)
        reset.finish("累计量已重置")
        await self.drain()
        self.receipt(third, total=None, cost=None)
        self.assertEqual(sum(m.get("total", 0) for m in self.owners()), 10)

    async def test_switching_projects_drops_late_events_and_keeps_history_separate(self):
        self.app.preferences["rates"] = [RATE]
        prior, original = await self.direct()
        prior.event("usage", scope="turn", **SAMPLE)
        prior.finish("第一个工作间")
        await self.drain()
        await self.open(self.other)
        self.assertFalse(self.owners())
        other = self.app.snapshot()["bees"][0]["id"]
        work, serial = await self.direct(other)
        work.event("usage", scope="turn", model="xyz", input=5, cached=0, output=0, total=5)
        prior.event("usage", scope="turn", model="xyz", total=12345)
        prior.event("status", text="前工作间迟到消息")
        work.finish("第二个工作间")
        await self.drain()
        self.receipt(serial, total=5, cost="0.00001")
        self.assertNotIn("前工作间迟到消息", str(self.app.snapshot()["events"]))
        self.assertEqual([m["turn"] for m in self.owners()], [serial])
        await self.open(self.root)
        self.receipt(original, **SAMPLE, cost="0.000013", currency="CNY")
        self.assertEqual([m["turn"] for m in self.owners()], [original])
        await self.command("clear")
        await self.open(self.other)
        self.assertEqual([m["turn"] for m in self.owners()], [serial])
        await self.open(self.root)
        self.assertFalse(self.app.snapshot()["events"])

    async def test_failed_and_stopped_calls_keep_partial_counters_but_never_reuse_a_previous_bill(self):
        self.app.preferences["rates"] = [RATE]
        failed, first = await self.direct()
        failed.event("status", text="等待响应")
        failed.event("usage", scope="turn", **SAMPLE)
        failed.reject("模拟服务中断")
        await self.drain(error=True)
        self.receipt(first, "error", kinds=("start", "status", "error"), **SAMPLE,
                     cost="0.000013", currency="CNY")

        stopped, second = await self.direct()
        stopped.event("status", text="正在核对")
        stopped.event("usage", scope="turn", model="xyz", total=7)
        self.receipt(second, "running", total=7, cost=None)
        await self.command("stop")
        await self.drain(error=True)
        self.receipt(second, "stopped", kinds=("start", "status"), total=7, cost=None)
        self.assertEqual([m["status"] for m in self.owners()], ["error", "stopped"])

        quiet, last = await self.direct()
        quiet.event("usage", scope="session", context=1100, window=8192, limits=[dict(name="7 天", percent=72)])
        quiet.finish("仅上报了窗口和额度")
        await self.drain()
        self.receipt(last, kinds=("start", "done"), total=None, cost=None)
