"""Offline Studio integration tests for account refresh events and workspace ownership."""
import asyncio
from copy import deepcopy
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from common import Store
from studio import Studio


class NoFiles:
    """No filesystem scan, subprocess, watcher or relay is needed for these tests."""
    git = None

    def __init__(self, *args):
        self.close = AsyncMock()
        self.history = {}

    def restore(self, runs):
        self.history.clear()

    def on_batch(self, *args, **kwargs):
        pass

    def files(self):
        return []


class Engine:
    def __init__(self):
        self.visits = []
        self.holds = {}
        self.answers = asyncio.Queue()

    def hold_discovery(self, root):
        loop = asyncio.get_running_loop()
        self.holds[root] = loop.create_future(), loop.create_future()
        return self.holds[root]

    async def discover(self, root):
        self.visits.append(root)
        if root in self.holds:
            started, resume = self.holds.pop(root)
            started.set_result(True)
            await resume
        return dict(available=True, detail="fixture", models=[], actions=[],
                    sessions=[dict(id="thread", label=Path(root).name, mode="双向")])

    def Adapter(self, root, bee, emit):
        async def run(prompt):
            result = asyncio.get_running_loop().create_future()
            self.answers.put_nowait(result)
            return await result
        return SimpleNamespace(run=run, emit=emit, close=AsyncMock(), cancel=AsyncMock())


class AccountEvents(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        base = Path(tmp).resolve()
        self.a, self.b = str(base / "first"), str(base / "second")
        for path in self.a, self.b:
            Path(path).mkdir()
        self.now = 2_000_000_000_000
        self.enterContext(patch("studio.Changes", NoFiles))
        self.enterContext(patch("studio.stamp", lambda: self.now))
        self.enterContext(patch("common.stamp", lambda: self.now))
        self.enterContext(patch("usage.time", SimpleNamespace(time=lambda: self.now / 1000)))
        self.engines = {p: Engine() for p in ("gravity", "codex", "cage")}
        self.gravity = self.engines["gravity"]
        self.requests = asyncio.Queue()
        self.gravity.refresh_usage = AsyncMock(side_effect=self.query)
        self.packets = []
        self.app = Studio(lambda row: self.packets.append(deepcopy(row)), Store(base / "state"), self.engines)
        self.app.preferences["supervisorOnly"] = False  # exercise opt-in direct member conversations
        self.addAsyncCleanup(self.close_app)

    async def close_app(self):
        if not self.app.closed:
            await self.app.close()

    async def query(self):
        response = asyncio.get_running_loop().create_future()
        self.requests.put_nowait(response)
        return await response

    async def pending(self):
        return await asyncio.wait_for(self.requests.get(), 2)

    @property
    def provider(self):
        return self.app.snapshot()["providers"]["gravity"]

    def agent(self, provider="gravity"):
        return next(b for b in self.app.bees if b["provider"] == provider)

    def account(self, used=12, reset=3600):
        return dict(quotaAt=self.now, quotaSource="fixture CLI", quotaDetail="model group",
                    limits=[dict(name="Gemini", percent=used, reset=self.now // 1000 + reset)])

    def session_usage(self):
        self.app.event(self.agent()["id"], dict(type="usage", total=123,
                                                limits=[dict(name="session", percent=51)]))

    async def wait(self, tasks):
        await asyncio.wait_for(asyncio.gather(*tasks), 2)

    async def command(self, name, **params):
        """Wait only for work directly launched by this command, not nested queries."""
        before = self.app.background.copy()
        await self.app.command(name, dict(root=self.app.root, **params))
        await self.wait(self.app.background - before)

    async def open_with_account(self):
        await self.command("open", path=self.a)
        (await self.pending()).set_result(self.account())
        await self.wait(self.app.background)

    async def test_low_power_reuses_only_live_samples_and_never_blocks_a_manual_query(self):
        await self.open_with_account()
        await self.command("updateForeground", active=True, lowPower=True)
        at = self.provider["quotaAt"]
        self.now += 200_000
        for _ in range(8):
            self.app.refresh_quota(automatic=True)
            self.app.refresh_status("gravity")
        self.assertFalse(self.app.background)
        self.assertEqual(self.provider["quotaAt"], at)
        self.assertEqual(self.gravity.refresh_usage.await_count, 1)
        self.app.refresh_quota()
        (await self.pending()).set_result(self.account(40, reset=10))
        await self.wait(self.app.background)
        self.assertEqual(self.provider["limits"][0]["percent"], 40)
        self.now += 10_000
        self.app.refresh_quota(automatic=True)
        (await self.pending()).set_result(self.account(42))
        await self.wait(self.app.background)
        self.assertEqual(self.gravity.refresh_usage.await_count, 3)
        await self.command("updateForeground", active=True, lowPower=False)
        self.app.refresh_quota(automatic=True)
        (await self.pending()).set_result(self.account(43))
        await self.wait(self.app.background)
        self.assertEqual(self.gravity.refresh_usage.await_count, 4)

    async def test_explicit_source_removal_invalidates_the_account_report(self):
        await self.open_with_account()
        self.assertIn("gravity", self.app.state["reports"])
        await self.command("setSources", sources=["codex"])
        self.assertNotIn("gravity", self.app.providers)
        self.assertNotIn("gravity", self.app.state["reports"])
        await self.command("setSources", sources=["codex", "gravity"])
        self.assertNotIn("limits", self.provider)
        (await self.pending()).set_result(self.account(17))
        await self.wait(self.app.background)
        self.assertEqual(self.provider["limits"][0]["percent"], 17)

    async def test_slow_query_is_independent_and_manual_refresh_is_targeted(self):
        self.app.refresh_quota()
        self.assertFalse(self.app.background)
        await self.command("open", path=self.a)
        request = await self.pending()
        self.assertTrue(self.provider["available"])
        self.assertFalse(self.provider["loading"])
        self.assertTrue(self.provider["quotaLoading"])
        self.app.ready_member(self.agent())
        self.app.refresh_quota()
        await self.command("discover", provider="gravity")
        self.assertEqual(self.gravity.refresh_usage.await_count, 1)
        request.set_result(self.account())
        await self.wait(self.app.background)
        self.assertFalse(self.provider.get("quotaLoading"))
        self.assertEqual(self.provider["limitUntil"], self.now + 900_000)
        await self.command("discover", provider="codex")
        self.assertEqual(self.gravity.refresh_usage.await_count, 1)
        self.now += 1000
        await self.command("discover", provider="gravity")
        self.assertTrue(self.provider["quotaLoading"])
        self.assertEqual(self.provider["limits"][0]["percent"], 12)
        (await self.pending()).set_result(self.account(37))
        await self.wait(self.app.background)
        self.assertEqual(self.provider["quotaAt"], self.now)
        self.assertEqual(self.provider["limits"][0]["percent"], 37)
        self.assertEqual(self.gravity.refresh_usage.await_count, 2)
        self.assertEqual(self.engines["cage"].visits, [self.a])

    async def test_quota_finishes_before_discovery_and_survives_connection_failure(self):
        await self.open_with_account()
        for failure in (False, True):
            self.now += 1000
            started, resume = self.gravity.hold_discovery(self.a)
            discover = asyncio.create_task(self.app.discover("gravity"))
            await asyncio.wait_for(started, 2)
            (await self.pending()).set_result(self.account(63))
            await self.wait(self.app.background)
            self.assertTrue(self.provider["loading"])
            self.assertEqual(self.provider["quotaAt"], self.now)
            if failure:
                resume.set_exception(RuntimeError("sidecar unavailable"))
            else:
                resume.set_result(None)
            await self.wait([discover])
            self.assertEqual(self.provider["available"], not failure)
            self.assertFalse(self.provider.get("quotaLoading"))
            self.assertEqual(self.provider["limits"][0]["percent"], 63)
            self.assertEqual(self.provider["quotaSource"], "fixture CLI")

    async def test_late_result_cannot_cross_workspaces_or_change_new_loading_state(self):
        await self.command("open", path=self.a)
        original = await self.pending()
        previous = self.app.adapter(self.agent())
        old = self.app.background.copy()
        await self.command("open", path=self.b)
        current = await self.pending()
        if not original.cancelled():
            original.set_result(self.account(89))
        await self.wait([task for task in old if not task.cancelled()])
        self.assertEqual(self.app.root, self.b)
        self.assertTrue(self.provider["quotaLoading"])
        previous.emit(dict(type="incoming", text="previous workspace"))
        self.assertFalse(self.app.state["messages"])
        self.assertNotIn("limits", self.provider)
        self.assertNotIn("gravity", self.app.state["reports"])
        current.set_result(self.account(15))
        await self.wait(self.app.background)
        self.assertEqual(self.provider["limits"][0]["percent"], 15)
        self.assertNotIn("gravity", self.app.store.load(self.a)["reports"])

    async def test_second_explicit_refresh_wins_while_one_discovery_is_still_running(self):
        await self.open_with_account()
        started, resume = self.gravity.hold_discovery(self.a)
        discover = asyncio.create_task(self.app.discover("gravity"))
        await asyncio.wait_for(started, 2)
        self.now += 1000
        (await self.pending()).set_result(self.account(44))
        await self.wait(self.app.background)
        await self.command("discover", provider="gravity")
        self.assertTrue(self.provider["quotaLoading"])
        self.assertEqual(self.provider["limits"][0]["percent"], 44)
        self.now += 1000
        (await self.pending()).set_result(self.account(55))
        await self.wait(self.app.background)
        resume.set_result(None)
        await self.wait([discover])
        self.assertEqual(self.provider["quotaAt"], self.now)
        self.assertEqual(self.provider["limits"][0]["percent"], 55)
        self.assertEqual(self.gravity.visits, [self.a, self.a])

    async def test_discover_queued_before_switch_cannot_republish_previous_sessions(self):
        await self.open_with_account()
        started, resume = self.gravity.hold_discovery(self.a)
        before = self.app.background.copy()
        await self.app.command("discover", dict(root=self.a, provider="gravity"))
        queued, = self.app.background - before

        async def close_old():
            # Let the queued command run during teardown, after generation changed
            # and before the new workspace has replaced the old one.
            await asyncio.wait_for(asyncio.wait({queued, started}, return_when=asyncio.FIRST_COMPLETED), 2)

        self.app.changes.close.side_effect = close_old
        await self.command("open", path=self.b)
        if not resume.done():
            resume.set_result(None)
        await self.wait([queued])
        self.assertEqual(self.provider["sessions"][0]["label"], Path(self.b).name)
        self.assertEqual(self.app.root, self.b)

    async def test_failure_preserves_valid_sample_time_and_origin_without_leaking_exception(self):
        await self.open_with_account()
        original = deepcopy(self.app.state["reports"]["gravity"])
        self.now += 20_000
        await self.command("discover", provider="gravity")
        (await self.pending()).set_exception(RuntimeError("PRIVATE_CLI_ERROR"))
        await self.wait(self.app.background)
        self.assertFalse(self.provider.get("quotaLoading"))
        self.assertTrue(self.provider["quotaDetail"])
        self.assertNotIn("PRIVATE_CLI_ERROR", str(self.provider))
        self.assertEqual(self.app.state["reports"]["gravity"], original)
        for key in ("quotaSource", "quotaAt", "limitAt", "limitUntil", "limits"):
            self.assertEqual(self.provider.get(key), original[key], key)

    async def test_snapshot_and_store_do_not_extend_expired_limits_when_query_fails(self):
        await self.open_with_account()
        self.app.save()
        self.assertIn("gravity", self.app.store.load(self.a)["reports"])
        self.now += 900_000
        self.assertNotIn("gravity", self.app.store.load(self.a)["reports"])
        await self.command("discover", provider="gravity")
        (await self.pending()).set_result(dict(quotaDetail="未登录", quotaSource="fixture CLI"))
        await self.wait(self.app.background)
        self.assertFalse(self.provider.get("limits"))
        self.assertFalse(self.provider.get("quotaAt"))
        self.assertEqual(self.provider["quotaDetail"], "未登录")

    async def test_session_counters_never_replace_fresh_account_but_take_over_after_ttl(self):
        await self.open_with_account()
        self.session_usage()
        self.assertEqual(self.agent()["usage"]["total"], 123)
        self.assertEqual(self.provider["limits"][0]["percent"], 12)
        self.now += 900_000
        self.session_usage()
        self.assertTrue(self.provider["fromCall"])
        self.assertEqual(self.provider["limits"][0]["percent"], 51)
        self.assertEqual(self.provider["limitAt"], self.now)
        self.assertFalse(self.provider.get("quotaAt"))
        self.assertNotEqual(self.provider.get("quotaSource"), "fixture CLI")
        self.assertNotEqual(self.provider.get("quotaDetail"), "model group")

    async def test_model_reset_allows_session_fallback_even_before_snapshot_ttl(self):
        await self.command("open", path=self.a)
        (await self.pending()).set_result(self.account(reset=2))
        await self.wait(self.app.background)
        self.now += 2000
        self.session_usage()
        self.assertTrue(self.provider.get("fromCall"))
        self.assertEqual(self.provider["limits"][0]["name"], "session")

    async def test_partial_model_reset_keeps_valid_account_groups_and_no_reset_window(self):
        await self.command("open", path=self.a)
        report = self.account(reset=2)
        report["limits"].extend([dict(name="weekly", percent=39, reset=self.now // 1000 + 1000),
                                 dict(name="5h", percent=0),
                                 dict(name="expired", percent=5, reset=self.now // 1000 - 1),
                                 dict(name="invalid", percent=110)])
        (await self.pending()).set_result(report)
        await self.wait(self.app.background)
        self.assertEqual([row["name"] for row in self.provider["limits"]], ["Gemini", "weekly", "5h"])
        self.assertFalse(self.provider["limits"][-1].get("reset"))
        self.now += 2000
        self.session_usage()
        self.assertFalse(self.provider.get("fromCall"))
        self.assertEqual(self.provider["quotaSource"], "fixture CLI")
        self.assertEqual(self.agent()["usage"]["total"], 123)

    async def test_no_optional_interface_keeps_discovery_and_answers_working(self):
        del self.gravity.refresh_usage
        await self.command("open", path=self.a)
        self.assertTrue(self.provider["available"])
        self.assertFalse(self.provider.get("quotaLoading"))
        await self.command("send", text="fixture", target=self.agent()["id"])
        (await asyncio.wait_for(self.gravity.answers.get(), 2)).set_result("OK")
        await self.wait(self.app.jobs)
        self.assertEqual(self.app.state["messages"][-1]["text"], "OK")
        self.assertTrue(self.requests.empty())

    async def test_optional_module_import_failure_does_not_disable_other_providers(self):
        del self.engines["gravity"]
        with patch("studio.importlib.import_module", side_effect=ImportError("unavailable")):
            await self.command("open", path=self.a)
        self.assertTrue(self.app.providers["codex"]["available"])
        self.assertTrue(self.app.providers["cage"]["available"])
        self.assertFalse(self.provider["available"])

    async def test_only_gravity_turn_end_and_new_passive_answer_trigger_refresh(self):
        await self.open_with_account()
        for name in ("codex", "gravity"):
            b = self.agent(name)
            await self.command("send", text="fixture", target=b["id"])
            turn = await asyncio.wait_for(self.engines[name].answers.get(), 2)
            adapter = self.app.adapter(b)
            adapter.emit(dict(type="activity", text="working"))
            adapter.emit(dict(type="usage", total=22))
            self.assertEqual(self.gravity.refresh_usage.await_count, 1)
            turn.set_result("reply")
            await self.wait(self.app.jobs)
            self.assertEqual(self.app.state["messages"][-1]["text"], "reply")
            if name == "codex":
                adapter.emit(dict(type="incoming", text="other client"))
                self.assertFalse(self.app.background)
                continue
            self.assertFalse(self.app.snapshot()["busy"])
            (await self.pending()).set_result(self.account(22))
            await self.wait(self.app.background)
            adapter.emit(dict(type="incoming", text=""))
            self.assertFalse(self.app.background)
            adapter.emit(dict(type="incoming", text="observed"))
            self.assertTrue(self.app.state["messages"][-1]["passive"])
            (await self.pending()).set_result(self.account(33))
            await self.wait(self.app.background)
        self.assertEqual(self.provider["limits"][0]["percent"], 33)
        self.assertEqual(self.gravity.refresh_usage.await_count, 3)

    async def test_failed_or_interrupted_started_turn_refreshes_without_replaying(self):
        await self.open_with_account()
        ident = self.agent()["id"]
        for expected in ("error", "stopped"):
            await self.command("send", text="fixture", target=ident)
            turn = await asyncio.wait_for(self.gravity.answers.get(), 2)
            if expected == "error":
                turn.set_exception(RuntimeError("fixture rejection"))
            else:
                turn.cancel()
            await asyncio.wait_for(asyncio.gather(*self.app.jobs, return_exceptions=True), 2)
            self.assertEqual(self.app.live(ident)["status"], expected)
            self.assertTrue(self.gravity.answers.empty())
            (await self.pending()).set_result(self.account(29))
            await self.wait(self.app.background)
        self.assertEqual(self.gravity.refresh_usage.await_count, 3)

    async def test_close_cancels_inflight_lookup_and_suppresses_future_refresh(self):
        await self.command("open", path=self.a)
        request = await self.pending()
        await asyncio.wait_for(self.app.close(), 2)
        self.assertTrue(request.cancelled())
        self.app.refresh_quota()
        await self.app.discover()
        self.assertFalse(self.app.background)
        self.assertNotIn("gravity", self.app.store.load(self.a)["reports"])
        self.assertEqual(self.gravity.refresh_usage.await_count, 1)
