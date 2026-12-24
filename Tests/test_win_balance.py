"""Cross-platform balance checks. All credentials, clients and responses are synthetic."""
import asyncio
import http.client
import io
import json
from pathlib import Path
import ssl
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import balance
from common import Store
from studio import Studio


ROW = dict(currency="CNY", total_balance="103.45", granted_balance="3.45", topped_up_balance="100")
FIXTURE = dict(is_available=True, balance_infos=[ROW])
MARKER = "only-an-offline-fixture"


def payload(value=FIXTURE):
    return json.dumps(value).encode()


def response(status=200, body=None, *, chunked=False):
    body = payload() if body is None else body
    if chunked:
        headers = b"Transfer-Encoding: chunked\r\n"
        body = ("%x\r\n" % len(body)).encode() + body + b"\r\n0\r\n\r\n"
    else:
        headers = f"Content-Length: {len(body)}\r\n".encode()
    stream = io.BytesIO(f"HTTP/1.1 {status} Reply\r\n".encode() + headers +
                        b"Location: https://example.invalid/\r\n\r\n" + body)
    r = http.client.HTTPResponse(SimpleNamespace(makefile=lambda *args: stream))
    r.begin()
    return r


class FixedEndpoint(unittest.IsolatedAsyncioTestCase):
    async def test_direct_get_and_trusted_fields_only(self):
        for chunked in (True, False):
            conn = Mock()
            conn.getresponse.return_value = response(body=payload(FIXTURE | dict(internal=MARKER)), chunked=chunked)
            with patch.object(balance.http.client, "HTTPSConnection", return_value=conn) as ctor:
                report = await balance.read_official(MARKER)
            ctor.assert_called_once()
            self.assertEqual(ctor.call_args.args, ("api.deepseek.com",))
            ctx = ctor.call_args.kwargs["context"]
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            conn.request.assert_called_once_with("GET", "/user/balance", headers={
                "Authorization": "Bearer " + MARKER, "Accept": "application/json", "Connection": "close"})
            conn.close.assert_called_once()
            self.assertEqual(report, dict(available=True, items=[dict(
                currency="CNY", total="103.45", granted="3.45", toppedUp="100.00")]))
            self.assertNotIn(MARKER, str(report))

    async def test_no_redirect_no_error_echo(self):
        for code in [301, 307, 401, 402, 403, 429, 503, 200]:
            conn = Mock()
            conn.getresponse.return_value = response(code, payload({"message": MARKER}))
            with patch.object(balance.http.client, "HTTPSConnection", return_value=conn) as ctor:
                with self.assertRaises(balance.BalanceError) as err:
                    await balance.read_official(MARKER)
            self.assertNotIn(MARKER, str(err.exception))
            ctor.assert_called_once()
            conn.request.assert_called_once()
            conn.close.assert_called_once()

    async def test_network_failure_and_invalid_headers_are_not_forwarded(self):
        for exc in [TimeoutError(MARKER), OSError(MARKER), ssl.SSLError(MARKER)]:
            with patch.object(balance.http.client, "HTTPSConnection", side_effect=exc):
                with self.assertRaisesRegex(balance.BalanceError, balance.OFFLINE):
                    await balance.read_official(MARKER)
        with patch.object(balance.http.client, "HTTPSConnection") as ctor:
            for key in ("", "x\r\nInjected: bad", " test ", "x" * 1025):
                with self.assertRaises(balance.BalanceError):
                    await balance.read_official(key)
            ctor.assert_not_called()

    def test_exact_money_separate_currencies_and_availability(self):
        data = payload(dict(is_available=False, balance_infos=[
            ROW | dict(total_balance="-0.000000000001", granted_balance="0", topped_up_balance="-0.000000000001"),
            ROW | dict(currency="USD", total_balance="0", granted_balance="-0.0", topped_up_balance="0.0000")]))
        result = balance.parse_balance(data)
        self.assertFalse(result["available"])
        self.assertEqual([i["total"] for i in result["items"]], ["-0.000000000001", "0.00"])
        self.assertEqual(result["items"][1]["granted"], "0.00")
        self.assertEqual([i["currency"] for i in result["items"]], ["CNY", "USD"])

    def test_malformed_responses_never_fabricate_zero(self):
        invalid = [b"", b"{", b"\xff", b" " * balance.MAX_REPLY + payload(), payload({}),
                   payload(FIXTURE | dict(is_available=1)), payload(FIXTURE | dict(balance_infos=[])),
                   payload(FIXTURE | dict(balance_infos=[ROW, ROW]))]
        for bad in ({"currency": "EUR"}, {"total_balance": 0.1}, {"granted_balance": "NaN"},
                    {"topped_up_balance": "<html>"}, {"total_balance": "1e4"}, {"granted_balance": "0."},
                    {"total_balance": "9" * 13}, {"total_balance": "0." + "0" * 13}):
            invalid.append(payload(FIXTURE | dict(balance_infos=[ROW | bad])))
        for body in invalid:
            with self.assertRaises(balance.BalanceError):
                balance.parse_balance(body)


class AccountLifecycle(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(tmp).resolve()
        self.folder = self.base / "空 工作间"
        self.folder.mkdir()
        self.reader = AsyncMock(return_value=balance.parse_balance(payload()))
        self.sent, self.prompts = [], []
        prompts = self.prompts

        class FakeAdapter:
            def __init__(self, workspace, member, emit):
                pass

            async def run(self, prompt):
                prompts.append(prompt)
                return "offline reply"

            async def close(self):
                pass

        self.app = Studio(self.sent.append, Store(self.base / "data"),
                          {"dsh": SimpleNamespace(Adapter=FakeAdapter)},
                          interactive=True, balance_reader=self.reader)
        self.addAsyncCleanup(self.app.close)
        self.entry = str(self.base / "fixture" / "lib" / "bin.js")
        self.enterContext(patch("preferences.find_runtime", return_value=dict(
            version="fixture", path=self.entry, node="node")))
        await self.app.set_sources(["dsh"])
        self.assertTrue(self.sent[-1]["ok"])
        self.assertEqual(self.view()["status"], "missing")
        self.reader.assert_not_called()

    def view(self):
        return self.app.snapshot()["providers"]["dsh"]["balance"]

    async def set_key(self, value=MARKER):
        await self.app.command("updateCredential", dict(provider="dsh", destination=self.entry, value=value))
        self.assertTrue(self.sent[-1]["ok"])

    async def finish(self):
        pending = self.app.balance._query
        if pending:
            await asyncio.wait_for(asyncio.shield(pending), 2)

    async def test_manual_refresh_without_workspace_burst_coalescing_and_no_polling(self):
        await self.set_key()
        self.assertEqual(self.view()["status"], "loading")
        await self.finish()
        data = self.view()
        self.assertEqual(data["status"], "ready")
        self.assertEqual(data["expiresAt"] - data["sampledAt"], balance.FRESH_MS)
        self.app.balance._attempt = time.monotonic() - 2
        for _ in range(8):
            await self.app.command("discover", dict(root="", provider="dsh"))
        await self.finish()
        self.assertEqual(self.reader.await_count, 2)
        self.assertIsNone(self.app.balance._settle)
        await self.app.open(str(self.folder))
        self.app.refresh_status()
        await asyncio.sleep(.01)
        self.assertEqual(self.reader.await_count, 2)
        self.app.balance._attempt = time.monotonic() - balance.FOREGROUND_INTERVAL - 1
        self.app.refresh_status()
        await self.finish()
        self.assertEqual(self.reader.await_count, 3)
        self.assertEqual(self.view()["status"], "ready")

    async def test_transient_error_preserves_timestamp_but_not_after_key_change(self):
        await self.set_key()
        await self.finish()
        before = self.view()
        self.reader.side_effect = OSError(MARKER)
        self.app.balance._attempt = time.monotonic() - 2
        await self.app.command("discover", dict(root="", provider="dsh"))
        await self.finish()
        self.assertEqual(self.view()["items"], before["items"])
        self.assertEqual(self.view()["sampledAt"], before["sampledAt"])
        self.assertEqual(self.view()["status"], "error")
        self.assertNotIn(MARKER, str(self.view()))
        await self.set_key("alternate-fixture")
        self.assertEqual(self.view()["items"], [])
        await self.finish()
        self.assertEqual(self.view()["sampledAt"], 0)
        await self.set_key("")
        self.assertFalse(self.view()["items"])
        self.assertEqual(self.view()["status"], "missing")
        self.assertFalse(self.app.public_preferences()["credentials"]["dsh"])

    async def test_revoked_query_cannot_overwrite_a_new_account(self):
        started = asyncio.Event()

        async def read(key):
            if key == MARKER:
                started.set()
                try:
                    await asyncio.Future()
                except asyncio.CancelledError:
                    return balance.parse_balance(payload())
            return balance.parse_balance(payload(FIXTURE | dict(balance_infos=[ROW | dict(currency="USD")])))

        self.reader.side_effect = read
        await self.set_key()
        await asyncio.wait_for(started.wait(), 2)
        previous = self.app.balance._query
        await self.set_key("different-fixture")
        await self.finish()
        await asyncio.gather(previous, return_exceptions=True)
        self.assertEqual([i["currency"] for i in self.view()["items"]], ["USD"])
        await self.app.set_sources(["local"])
        self.assertNotIn("dsh", self.app.snapshot()["providers"])
        self.assertFalse(self.app.balance.public["items"])
        await self.app.set_sources(["dsh"])
        self.assertEqual(self.view()["status"], "missing")

    async def test_single_trailing_read_after_concurrent_turns_and_no_disk_cache(self):
        await self.set_key()
        await self.finish()
        await self.app.open(str(self.folder))
        self.enterContext(patch.object(balance, "SETTLE_SECONDS", .02))
        boss = next(b["id"] for b in self.app.bees if b["role"] == "king")
        await self.app.command("send", dict(root=str(self.folder), target=boss, text="offline task"))
        await asyncio.wait_for(asyncio.gather(*self.app.jobs), 3)
        self.assertEqual(len(self.prompts), 1)
        self.assertTrue(self.app.balance._settle)
        for _ in range(6):
            self.app.balance.after_turn()
        await asyncio.sleep(.08)
        await self.finish()
        self.assertEqual(self.reader.await_count, 2)
        self.assertIsNone(self.app.balance._settle)
        self.assertNotIn(MARKER, str(self.sent) + str(self.app.snapshot()))
        await self.app.close()
        self.assertEqual(self.app.balance.public["items"], [])
        disk = "".join(p.read_text(encoding="utf-8") for p in self.base.rglob("*") if p.is_file())
        for value in (MARKER, "103.45", "toppedUp"):
            self.assertNotIn(value, disk + str(self.prompts))

    async def test_inflight_query_gets_one_trailing_sample_and_shutdown_cancels_it(self):
        began, finish = asyncio.Event(), asyncio.Event()
        self.enterContext(patch.object(balance, "SETTLE_SECONDS", .02))

        async def held(_):
            began.set()
            await finish.wait()
            return balance.parse_balance(payload())

        self.reader.side_effect = held
        await self.set_key()
        await asyncio.wait_for(began.wait(), 2)
        self.app.balance.after_turn()
        self.app.balance.after_turn()
        finish.set()
        await self.finish()
        await asyncio.sleep(.08)
        self.assertEqual(self.reader.await_count, 2)
        self.app.balance.after_turn()
        await self.app.close()
        self.assertIsNone(self.app.balance._settle)
        self.assertFalse(self.app.balance.public["items"])
