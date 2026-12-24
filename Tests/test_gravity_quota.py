"""Offline quota fixtures. Never use an installed CLI, account or current workspace."""
import asyncio
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import call, patch

from adapters import gravity, gravity_quota as quota, gravity_sidecar


NOW_MS = 1_780_000_000_000
GOOD = {"name": "Gemini Models", "buckets": [
    {"window": "weekly", "remaining_fraction": .94763165, "reset_time": "2030-01-01T00:00:00Z"},
    {"window": "5h", "remaining_fraction": .98998666, "reset_time": "2030-01-01T08:01:00.000+08:00"},
]}
OTHER = {"name": "Claude and GPT models", "buckets": [
    {"window": "weekly", "remaining_fraction": .3273, "reset_time": "2030-01-01T00:02:00.123456789Z"},
    {"window": "5h", "remaining_fraction": 1},
]}
RAW = json.dumps({"command": {"data": {"groups": [GOOD, OTHER]}},
                  "response": "PRIVATE", "conversation_id": "PRIVATE", "usage": {"total_tokens": 999}}).encode()


class Parse(unittest.TestCase):
    def test_observed_grouped_format_and_missing_reset(self):
        report = quota._parse(RAW, NOW_MS)
        self.assertEqual(report["quotaAt"], NOW_MS)
        self.assertEqual(report["quotaSource"], quota.SOURCE)
        self.assertIn("未提供重置时间", report["quotaDetail"])
        self.assertNotIn("PRIVATE", str(report))
        self.assertNotIn("999", str(report))
        self.assertEqual(report["limits"], [
            dict(name="Gemini · 每周", percent=5.24, reset=1893456000),
            dict(name="Gemini · 5 小时", percent=1, reset=1893456060),
            dict(name="Claude / GPT · 每周", percent=67.27, reset=1893456120),
            dict(name="Claude / GPT · 5 小时", percent=0),
        ])

    def test_stale_invalid_count_only_and_non_numeric(self):
        bad = [dict(window="weekly", remaining_fraction=x)
               for x in [-.01, 1.01, True, None, "0", float("nan"), float("inf")]]
        bad.extend(dict(window="weekly", remaining_fraction=.2, reset_time=t)
                   for t in ["1990-01-01T00:00:00Z", "2030-01-01T00:00:00", "unset", 5])
        bad.extend([{}, None, dict(window="5h", remaining_count=8), dict(window=[], remaining_fraction=.2)])
        group = dict(name="Gemini Models", buckets=bad)
        hidden = dict(name="private@example.invalid", buckets=GOOD["buckets"])
        report = quota._parse(json.dumps({"groups": [None, {}, group, hidden]}), NOW_MS)
        self.assertNotIn("limits", report)
        self.assertNotIn("quotaAt", report)
        self.assertIn(quota.NATIVE, report["quotaDetail"])
        self.assertNotIn("private@", str(report))
        group["buckets"].append(dict(window="daily", remaining_fraction=0))
        self.assertEqual(quota._parse(json.dumps({"groups": [group]}), NOW_MS)["limits"],
                         [dict(name="Gemini · 每日", percent=100)])


class Query(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve()
        self.cli = self.home / "fake CLI"
        self.cli.touch(mode=0o700)
        self.enterContext(patch.object(quota, "_candidates", return_value=[self.cli]))
        self.enterContext(patch.object(gravity, "Paths", return_value=gravity_sidecar.Paths(self.home)))

    async def test_one_command_for_concurrent_requests_and_no_polling(self):
        with patch.object(quota, "_run", side_effect=[(0, b""), (0, b"1.5.31\n"), (0, RAW)]) as run:
            a, b = await asyncio.gather(gravity.refresh_usage(), gravity.refresh_usage())
            self.assertEqual(a, b)
            self.assertEqual(len(a["limits"]), 4)
            self.assertIsNot(a["limits"], b["limits"])
            self.assertFalse(quota._active)
            self.assertEqual(run.await_args_list, [
                call(self.home, "/usr/bin/codesign", "--verify", "--strict", "-R", quota.SIGNING, self.cli),
                call(self.home, self.cli, "--version"),
                call(self.home, self.cli, "usage", "--json"),
            ])

    async def test_untrusted_missing_and_old_binaries_do_not_query(self):
        for responses, detail in [([(1, b"PRIVATE")], "签名"),
                                  ([(0, b""), (0, b"1.5.21")], "1.5.22"),
                                  ([(0, b""), (0, b"unexpected")], "1.5.22")]:
            with patch.object(quota, "_run", side_effect=responses) as run:
                report = await gravity.refresh_usage()
                self.assertIn(detail, report["quotaDetail"])
                self.assertNotIn("limits", report)
                self.assertEqual(run.await_count, len(responses))
        self.cli.unlink()
        with patch.object(quota, "_run") as run:
            self.assertIn("未找到", (await gravity.refresh_usage())["quotaDetail"])
            run.assert_not_awaited()

    async def test_source_errors_are_redacted_and_never_timestamped(self):
        for result in [(2, b"PRIVATE"), (0, b"PRIVATE"), (0, b'{"status":"error","response":"PRIVATE"}'),
                       (0, b'{"usage":{"input_tokens":123}}'), OSError("PRIVATE")]:
            with patch.object(quota, "_run", side_effect=[(0, b""), (0, b"v1.5.22"), result]):
                report = await gravity.refresh_usage()
                self.assertEqual(set(report), {"quotaSource", "quotaDetail"})
                self.assertIn(quota.NATIVE, report["quotaDetail"])
                self.assertNotIn("PRIVATE", str(report))

    async def test_cancellation_isolated_and_last_reader_cancels(self):
        started = asyncio.Event()
        release = asyncio.Event()
        ended = asyncio.Event()

        async def delayed(home):
            started.set()
            try:
                await release.wait()
                return {"quotaAt": NOW_MS}
            finally:
                ended.set()

        with patch.object(quota, "_query", side_effect=delayed) as query:
            first = asyncio.create_task(gravity.refresh_usage())
            second = asyncio.create_task(gravity.refresh_usage())
            await asyncio.wait_for(started.wait(), 1)
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            self.assertFalse(ended.is_set())
            release.set()
            self.assertEqual(await second, {"quotaAt": NOW_MS})
            self.assertEqual(query.await_count, 1)
            started.clear()
            ended.clear()
            release.clear()
            last = asyncio.create_task(gravity.refresh_usage())
            await asyncio.wait_for(started.wait(), 1)
            last.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await last
            self.assertTrue(ended.is_set())
            self.assertFalse(quota._active)

    async def test_timeout_reaps_child_and_oversize_rejected(self):
        run = quota._run
        spawn = asyncio.create_subprocess_exec
        procs = []

        async def track(*args, **kwargs):
            self.assertEqual(set(kwargs["env"]), {"HOME", "LANG", "PATH"})
            self.assertTrue(kwargs["start_new_session"])
            proc = await spawn(*args, **kwargs)
            procs.append(proc)
            return proc

        async def fake_signer(home, *args):
            return await run(home, "/bin/sleep", "30")

        with (patch.object(quota, "TIMEOUT", .2), patch.object(quota, "_run", side_effect=fake_signer),
              patch.object(asyncio, "create_subprocess_exec", side_effect=track)):
            self.assertIn("超时", (await gravity.refresh_usage())["quotaDetail"])
            self.assertEqual(len(procs), 1)
            self.assertIsNotNone(procs[0].returncode)
            self.assertFalse(quota._active)
        with patch.object(quota, "MAX_BYTES", 4):
            with self.assertRaises(ValueError):
                await run(self.home, "/bin/echo", "12345")
