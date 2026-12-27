"""Offline receipt boundary checks, including the original dsh NDJSON stream."""
import asyncio
from copy import deepcopy
from datetime import datetime, timezone
from decimal import Decimal
import json
from types import SimpleNamespace
import unittest

from adapters import dsh
from metering import TurnMeter, project


# Monday, 08:00 in Beijing. UTC instants keep these tests independent of host time.
MONDAY = int(datetime(2026, 12, 28, tzinfo=timezone.utc).timestamp() * 1000)
HOUR = 3_600_000
FLASH = "deepseek-flash"
SONNET = "claude-sonnet-5-6"
LOCAL = dict(provider="local", model="org/Test:7b", currency="EUR", input="2", cached="0.5", output="10")
TOKENS = dict(input=3, cached=2, output=1, total=4)


def meter(provider="local", model=LOCAL["model"], *, rates=(), start=MONDAY, **member):
    return TurnMeter(dict(provider=provider, model=model, **member), "call", start, rates)


def sample(target, *, session="", prior=None, temporary=False, **fields):
    target.sample(dict(type="usage", **fields), temporary=temporary, session=session, prior_cost=prior)


class Metering(unittest.TestCase):
    def assert_quote(self, row, currency, basis, minimum, maximum=None):
        self.assertEqual((row.get("currency"), row.get("basis"), row.get("cost"), row.get("costMax")),
                         (currency, basis, minimum, maximum), row)

    def assert_unpriced(self, row):
        self.assertFalse({"cost", "costMax", "basis", "currency"} & row.keys(), row)

    def test_client_amount_outranks_local_and_builtin_prices_and_cannot_cross_sources(self):
        rate = LOCAL | dict(provider="cage", model=SONNET)
        options = dict(scope="turn", costUSD=0.00000021, costScope="session", **TOKENS)
        cage = meter("cage", SONNET, rates=[rate])
        sample(cage, **options)
        self.assert_quote(cage.receipt("done", MONDAY), "USD", "reported", "0.00000021")
        for source, rows, expected in (
            ("cage", [rate], ("EUR", "custom", "0.000013")),
            ("gravity", [rate], ("USD", "estimate", "0.0000122")),
        ):
            # Antigravity can use the same model, but cannot report a Cage bill.
            other = meter(source, SONNET, rates=rows)
            sample(other, **(options if source == "gravity" else TOKENS))
            self.assert_quote(other.receipt("done", MONDAY), *expected)

    def test_amount_requires_a_known_scope_and_finite_nonnegative_numeric_value(self):
        for value in (True, -1, "0.001", float("nan"), float("inf"), float("-inf"), 10**30):
            with self.subTest(value=value):
                receipt = meter("cage", "")
                sample(receipt, costUSD=value, costScope="turn")
                self.assert_unpriced(receipt.receipt("done", MONDAY))
        for scope in ({}, {"costScope": "unknown"}):
            with self.subTest(scope=scope):
                receipt = meter("cage", "", session="old")
                sample(receipt, session="old", costUSD=1.2, **scope)
                self.assert_unpriced(receipt.receipt("done", MONDAY))

    def test_zero_is_not_evidence_of_free_work_after_positive_or_interrupted_usage(self):
        for status, tokens in (("done", TOKENS), ("done", {}), ("error", dict(total=0)),
                               ("stopped", dict(total=0))):
            with self.subTest(status=status, tokens=tokens):
                receipt = meter("cage", "")
                sample(receipt, costUSD=0, costScope="session", **tokens)
                self.assert_unpriced(receipt.receipt(status, MONDAY))
        complete = meter("cage", "")
        sample(complete, costUSD=0, costScope="session", total=0)
        self.assert_quote(complete.receipt("done", MONDAY), "USD", "reported", "0")

    def test_replayed_cumulative_costs_use_one_baseline_even_with_per_turn_tokens(self):
        receipt = meter("cage", "", session="owned")
        prior = ("owned", Decimal("4.01"))
        for cost in (4.02, 4.020001, 4.020001):
            sample(receipt, session="owned", prior=prior, scope="turn",
                   costScope="session", costUSD=cost, **TOKENS)
        row = receipt.receipt("done", MONDAY)
        self.assert_quote(row, "USD", "reported", "0.010001")
        self.assertEqual(row["total"], 4)
        for session, base, attached in (("owned", None, False), ("changed", prior, False),
                                        ("owned", prior, True), ("owned", ("other", Decimal("1")), False),
                                        ("owned", ("owned", Decimal("5")), False)):
            with self.subTest(session=session, base=base, attached=attached):
                receipt = meter("cage", "", session="owned", attached=attached)
                sample(receipt, session=session, prior=base, scope="turn", **TOKENS,
                       costScope="session", costUSD=4.02)
                row = receipt.receipt("done", MONDAY)
                self.assert_unpriced(row)
                self.assertEqual(row["total"], 4)

    def test_unknown_session_buckets_stay_unknown_and_resets_discard_the_entire_delta(self):
        usage = dict(scope="session", input=12, output=3, total=15)
        receipt = meter(session="same", usage=usage, rates=[LOCAL])
        sample(receipt, session="same", scope="session", input=15, output=4, total=19, cached=9)
        row = receipt.receipt("done", MONDAY)
        self.assertNotIn("cached", row)
        self.assertEqual(row["total"], 4)
        self.assert_quote(row, "EUR", "custom", "0.0000115", "0.000016")
        # The total still goes up, but a single counter has gone backwards.
        sample(receipt, session="same", scope="session", input=20, output=2, total=22)
        reset = receipt.receipt("done", MONDAY)
        self.assert_unpriced(reset)
        self.assertFalse(TOKENS.keys() & reset.keys())

    def test_counts_are_integers_only_and_quota_or_context_frames_are_not_token_receipts(self):
        for value in (True, False, -1, 0.3, "17", float("nan"), float("inf"), 10**20, None):
            with self.subTest(value=value):
                receipt = meter(rates=[LOCAL])
                sample(receipt, scope="turn", **{name: value for name in TOKENS})
                sample(receipt, context=800, window=4096, limits=[dict(name="test", percent=80)])
                row = receipt.receipt("done", MONDAY)
                self.assert_unpriced(row)
                self.assertFalse(TOKENS.keys() & row.keys())
                json.dumps(row, allow_nan=False)

    def test_price_ranges_handle_cache_writes_and_reversed_or_equal_cache_rates(self):
        receipt = meter("cage", SONNET)
        sample(receipt, scope="turn", input=10, cached=3, cacheWrite=2, output=1)
        # Five normal tokens, three cache reads, two writes at 1.25x–2x, one output.
        self.assert_quote(receipt.receipt("done", MONDAY), "USD", "estimate", "0.0000253", "0.0000283")
        for cached, maximum in (("5", "0.00002"), ("", None), ("2", None)):
            with self.subTest(cached=cached):
                receipt = meter(rates=[LOCAL | dict(cached=cached)])
                sample(receipt, input=2, output=1)
                self.assert_quote(receipt.receipt("done", MONDAY), "EUR", "custom", "0.000014", maximum)
        receipt = meter("cage", SONNET)
        sample(receipt, input=10, cached=9, cacheWrite=2, output=1)
        self.assert_unpriced(receipt.receipt("done", MONDAY))

    def test_beijing_peak_windows_crossings_and_clock_uncertainty(self):
        # Monday local time. An interval covering any possible peak includes both prices.
        for left, right, peak in (
            (0, HOUR - 1, False), (HOUR - 1, HOUR, True), (HOUR, 4 * HOUR, True),
            (4 * HOUR, 6 * HOUR - 1, False), (6 * HOUR, 6 * HOUR, True),
            (10 * HOUR, 11 * HOUR, False), (25 * HOUR, 26 * HOUR, True),
            (-23 * HOUR, -22 * HOUR, False), (0, 24 * HOUR, True), (HOUR, 0, True),
        ):
            with self.subTest(left=left, right=right):
                receipt = meter("dsh", FLASH, start=MONDAY + left)
                sample(receipt, input=100, cached=50, output=1)
                self.assert_quote(receipt.receipt("done", MONDAY + right), "CNY", "estimate",
                                  "0.000055", "0.00011" if peak else None)
        for start, end in ((None, None), (0, 0), (MONDAY, None)):
            with self.subTest(start=start, end=end):
                receipt = meter("dsh", FLASH, start=start)
                sample(receipt, input=100, cached=50, output=1)
                self.assert_quote(receipt.receipt("done", end), "CNY", "estimate", "0.000055", "0.00011")

    def test_peak_and_missing_cache_are_combined_but_never_applied_to_a_custom_rate(self):
        for rates, expected in (
            ([], ("CNY", "estimate", "0.000006", "0.000208")),
            ([LOCAL | dict(provider="dsh", model=FLASH)], ("EUR", "custom", "0.00006", "0.00021")),
        ):
            receipt = meter("dsh", FLASH, rates=rates)
            sample(receipt, input=100, output=1)
            self.assert_quote(receipt.receipt("done", MONDAY + HOUR), *expected)

    def test_projection_keeps_amounts_separate_for_matching_dispatch_ids_and_different_members(self):
        events = []
        expected = {"a": ("EUR", "0.000000000001"), "b": ("CNY", "0.000001"), "c": ("USD", "0.02")}
        for ident, receipt in (
            ("a", meter(rates=[LOCAL | dict(input="0.000001")])),
            ("b", meter("dsh", FLASH)), ("c", meter("cage", "")),
        ):
            sample(receipt, scope="turn", input=1, cached=0, output=0, costUSD=0.02, costScope="session")
            events.extend([dict(bee=ident, kind="start", turn="call"),
                           dict(bee=ident, kind="done", turn="call", meter=receipt.receipt("done", MONDAY))])
        events.extend([dict(bee="a", kind="legacy"), dict(bee="b", kind="status", turn="unrelated")])
        original = deepcopy(events)
        rows = project(events, {}, MONDAY)
        owners = [row["meter"] for row in rows if row.get("meter", {}).get("owner")]
        self.assertEqual(len(owners), 3)
        for row in rows[:6]:
            self.assertEqual((row["meter"]["currency"], row["meter"]["cost"]), expected[row["bee"]])
        self.assertEqual(rows[6:], original[6:])
        self.assertEqual(events, original)

    def test_model_switch_blocks_single_rate_and_metadata_does_not_leak_into_a_receipt(self):
        receipt = meter(rates=[LOCAL | dict(model="")])
        sample(receipt, model="model-a", **TOKENS)
        sample(receipt, model="model-b", **TOKENS)
        self.assert_unpriced(receipt.receipt("done", MONDAY))
        for model in ("org/hf_syntheticeventfortests", "sk-fake", "sk-" + "z" * 22,
                      "raw dialogue\nprivate", "/private/路径", "API_KEY:syntheticsecret"):
            with self.subTest(model=model):
                receipt = meter(model=model, settings={"apiKey": "secret-test-only"})
                sample(receipt, model=model, text="secret-test-only", prompt="secret-test-only",
                       note="secret-test-only", context=552, **TOKENS)
                row = receipt.receipt("done", MONDAY)
                self.assertNotIn("model", row)
                self.assertNotIn("secret-test-only", json.dumps(row))
                self.assertEqual(row["total"], 4)


def step(turn, index, usage):
    return dict(type="status", phase="step_end", turn=turn, step=index, usage=usage)


class HarnessStream(unittest.IsolatedAsyncioTestCase):
    async def parse(self, *frames):
        # Feed the process reader bytes only. No command, executable, key or file is needed.
        sid = "private-session-test"
        records = [dict(type="session", sessionId=sid), *frames,
                   dict(type="final", sessionId=sid, reason=dict(kind="completed"), text="private-answer")]
        stdout = asyncio.StreamReader()
        stdout.feed_data(b"\n".join(json.dumps(record).encode() for record in records))
        stdout.feed_eof()
        reports = []
        adapter = dsh.Adapter("", {}, reports.append)
        await adapter._read(SimpleNamespace(stdout=stdout), dsh._Turn(), FLASH)
        self.assertNotIn("private-", json.dumps(reports))
        receipt = meter("dsh", FLASH)
        for event in reports:
            self.assertEqual((event["type"], event["scope"]), ("usage", "turn"))
            receipt.sample(event, temporary=True, session="", prior_cost=None)
        return reports, receipt.receipt("done", MONDAY)

    async def test_replayed_steps_and_retry_frames_do_not_add_to_a_turn_twice(self):
        first = step(1, 1, dict(inputTokens=2, outputTokens=1, cacheReadTokens=3, cacheWriteTokens=1,
                                reasoningTokens=57, totalTokens=7, metadata="private-data"))
        second = step(1, 2, dict(inputTokens=4, outputTokens=2, cacheReadTokens=1))
        reports, row = await self.parse(
            dict(type="thinking", text="private-reasoning"),
            dict(type="tool", input="private-tool-args"),
            dict(type="status", phase="retry", usage=first["usage"]),
            first, first, second, first, second,
            # Same step and counts as the first frame, but in a new harness turn.
            first | dict(turn=2))
        self.assertEqual([event["total"] for event in reports], [7, 14, 21])
        self.assertEqual((row["input"], row["cached"], row["output"], row["total"]), (17, 7, 4, 21))
        self.assertEqual((row["currency"], row["cost"]), ("CNY", "0.00002614"))

    async def test_missing_cache_in_one_step_remains_unknown_after_a_later_cache_report(self):
        reports, row = await self.parse(
            step(1, 1, dict(inputTokens=5, outputTokens=1)),
            step(1, 2, dict(inputTokens=2, outputTokens=1, cacheReadTokens=3)))
        self.assertNotIn("cached", reports[-1])
        self.assertNotIn("cached", row)
        self.assertEqual((row["input"], row["output"], row["total"]), (10, 2, 12))
        self.assertEqual((row["cost"], row["costMax"]), ("0.0000082", "0.000018"))

    async def test_incomplete_steps_preserve_known_counts_without_claiming_a_full_price(self):
        valid = dict(inputTokens=3, outputTokens=1, cacheReadTokens=0)
        for unknown in (None, {}, dict(inputTokens=2), dict(inputTokens=0, outputTokens=True)):
            with self.subTest(unknown=unknown):
                _, row = await self.parse(step(1, 1, valid), step(1, 2, unknown), step(1, 3, valid))
                self.assertTrue(row["partial"])
                self.assertEqual(row["total"], 8)
                self.assertNotIn("cost", row)
        reports, row = await self.parse(dict(type="text", text="private-not-billable"))
        self.assertFalse(reports)
        self.assertFalse({"input", "output", "total", "cost"} & row.keys())
