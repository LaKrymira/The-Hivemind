"""Release checks must work in isolation on both desktop platforms. No real network."""
import asyncio
import http.client
import io
import json
from pathlib import Path
import plistlib
import re
import ssl
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import https_client
import updates
from common import Store
from studio import Studio


ROOT = Path(__file__).resolve().parents[1]
VERSION = plistlib.loads((ROOT / "Info.plist").read_bytes())["CFBundleShortVersionString"]
ETAG = 'W/"f12ab3111"'
T0 = 1_800_000_000_000
STABLE = {"tag_name": "v1.10.0", "draft": False, "prerelease": False}
MARKER = "internal-only-fake-value"


def response(status=200, value=STABLE, headers=None, chunked=False):
    body = value if isinstance(value, bytes) else json.dumps(value).encode()
    lines = dict(headers or {})
    if chunked:
        lines["Transfer-Encoding"] = "chunked"
        body = ("%x\r\n" % len(body)).encode() + body + b"\r\n0\r\n\r\n"
    else:
        lines["Content-Length"] = len(body)
    raw = ("HTTP/1.1 %d Result\r\n" % status + "".join(f"{k}: {v}\r\n" for k,v in lines.items())
           + "\r\n").encode() + body
    reply = http.client.HTTPResponse(SimpleNamespace(makefile=lambda *a: io.BytesIO(raw)))
    reply.begin()
    return reply


class Versions(unittest.TestCase):
    def test_both_native_versions_match(self):
        self.assertEqual(updates.normalized(VERSION), VERSION)
        project = (ROOT / "Windows/TheHivemind.csproj").read_text(encoding="utf8")
        self.assertEqual(re.search(r"<Version>([0-9.]+)", project)[1], VERSION)
        for script in ("Windows/build.ps1", "Tests/Windows/verify.ps1"):
            self.assertIn(VERSION, (ROOT / script).read_text(encoding="utf8"))
        for f in ("Sources/main.swift", "Windows/MainWindow.cs"):
            text = (ROOT / f).read_text(encoding="utf8")
            self.assertIn("https://github.com/LaKrymira/The-Hivemind/releases/latest", text)

    def test_numeric_order_and_reject_untrusted_labels(self):
        self.assertEqual(updates.normalized("v1.10.0"), "1.10.0")
        self.assertEqual(updates.normalized("0.0.1"), "0.0.1")
        self.assertEqual(updates.compare("1.9.88", "1.10.0"), "available")
        self.assertEqual(updates.compare("2.0.0", "1.99.23"), "ahead")
        self.assertEqual(updates.compare("1.10.8", "1.10.8"), "current")
        for value in (None, 1, {}, [], "1.0", "1.01.2", "-1.0.0", "1.2.3\n", "v1.2.3-rc.1",
                      "1.2.3/../../x", "v1.0.3?x", "0.0." + "4"*200, "１.０.２", "v1.2.3<script>"):
            with self.subTest(value=value):
                self.assertFalse(updates.normalized(value))

    def test_macos_empty_ca_store_uses_system_certificates(self):
        ctx = Mock()
        with patch.object(https_client.sys, "platform", "darwin"), \
                patch.object(https_client.os.path, "isfile", return_value=True), \
                patch.object(https_client.ssl, "SSLContext", return_value=ctx) as ctor:
            ctx.cert_store_stats.return_value = {"x509_ca": 0}
            self.assertIs(https_client.verified_context(), ctx)
            ctor.assert_called_once_with(ssl.PROTOCOL_TLS_CLIENT)
            ctx.load_default_certs.assert_called_once_with()
            ctx.load_verify_locations.assert_called_once_with(cafile="/etc/ssl/cert.pem")
            ctx.cert_store_stats.return_value["x509_ca"] = 10
            https_client.verified_context()
            self.assertEqual(ctx.load_verify_locations.call_count, 1)


class DesktopForwarder(unittest.TestCase):
    def test_tunnel_uses_only_credential_free_loopback_from_system_settings(self):
        self.enterContext(patch.dict("os.environ", {}, clear=True))
        bypass = self.enterContext(patch("urllib.request.proxy_bypass", return_value=False))
        proxies = self.enterContext(patch("urllib.request.getproxies"))
        self.enterContext(patch.object(https_client.sys, "platform", "darwin"))
        ctor = self.enterContext(patch.object(http.client, "HTTPSConnection"))
        ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        host = "release-assets.githubusercontent.com"
        proxies.return_value = {"https": "http://127.0.0.1:8765"}
        client = https_client.github_connection(host, timeout=9, context=ctx)
        ctor.assert_called_once_with("127.0.0.1", 8765, timeout=9, context=ctx)
        client.set_tunnel.assert_called_once_with(host, 443)
        bypass.return_value = True
        self.assertIsNone(https_client._system_forwarder(host))
        bypass.return_value = False
        for url in ("http://user:pass@localhost:80", "http://localhost:65536", "http://localhost:8765/path",
                    "https://localhost:443", "http://localhost.bad.example:1234", "http://example.org:9876",
                    "http://127.0.0.1:9900?access=example", "http://localhost:20\\n"):
            proxies.return_value = {"https": url}
            self.assertIsNone(https_client._system_forwarder(host))
        with patch.dict("os.environ", {"HTTPS_PROXY": "http://127.0.0.1:1234"}):
            self.assertIsNone(https_client._system_forwarder(host))
        with self.assertRaises(ValueError):
            https_client.github_connection("github.com.example.org", timeout=9, context=ctx)


class Transport(unittest.IsolatedAsyncioTestCase):
    async def test_no_credentials_or_external_urls(self):
        for chunked in (True, False):
            c = Mock()
            c.getresponse.return_value = response(value=STABLE | {
                "html_url": "https://example.invalid", "assets": [{"name": MARKER}], "body": MARKER
            }, headers={"ETag": ETAG}, chunked=chunked)
            with patch.object(https_client, "_system_forwarder", return_value=None), \
                    patch.dict("os.environ", {"GH_TOKEN": MARKER, "DEEPSEEK_API_KEY": MARKER}), \
                    patch.object(http.client, "HTTPSConnection", return_value=c) as ctor:
                result = await updates.read_github("")
            self.assertEqual(result, ("1.10.0", ETAG))
            self.assertEqual(ctor.call_args.args, ("api.github.com",))
            self.assertLessEqual(ctor.call_args.kwargs["timeout"], 10)
            ctx = ctor.call_args.kwargs["context"]
            self.assertEqual(ctx.verify_mode, ssl.CERT_REQUIRED)
            self.assertTrue(ctx.check_hostname)
            self.assertEqual(c.request.call_args.args, ("GET", "/repos/LaKrymira/The-Hivemind/releases/latest"))
            self.assertEqual(set(c.request.call_args.kwargs), {"headers"})
            headers = c.request.call_args.kwargs["headers"]
            self.assertEqual(set(headers), {"Accept","User-Agent","X-GitHub-Api-Version","Connection"})
            self.assertNotIn(MARKER, repr(c.request.call_args))
            c.close.assert_called_once_with()

    async def test_conditional_get_never_forwards_malformed_etags(self):
        c = Mock()
        c.getresponse.side_effect = [response(304, b""), response(headers={"ETag": "opaque, untrusted"})]
        with patch.object(http.client, "HTTPSConnection", return_value=c):
            self.assertEqual(await updates.read_github(ETAG), (None, ETAG))
            self.assertEqual(c.request.call_args.kwargs["headers"]["If-None-Match"], ETAG)
            self.assertEqual(await updates.read_github(ETAG + "\r\nX-Other: " + MARKER), ("1.10.0", ""))
            self.assertNotIn("If-None-Match", c.request.call_args.kwargs["headers"])

    async def test_reject_drafts_previews_bad_replies_and_redirects(self):
        bad = [response(value=v) for v in (
            None, [], {}, b"oops", b"\xff", STABLE | {"draft": True}, STABLE | {"prerelease": True},
            STABLE | {"draft": 0}, STABLE | {"tag_name": "v5.0.0-beta"}, {"tag_name":"v9.0.0"},
            b"x" * (updates.MAX_REPLY + 1))]
        bad += [response(200, b"x" * (updates.MAX_REPLY + 1), chunked=True),
                response(302, headers={"Location":"https://example.invalid/"}), response(304,b""),
                response(404),response(503)]
        for reply in bad:
            c = Mock()
            c.getresponse.return_value = reply
            with patch.object(http.client, "HTTPSConnection", return_value=c) as ctor, \
                    self.assertRaises(updates.UpdateError):
                await updates.read_github("")
            self.assertEqual(ctor.call_count, 1)
            self.assertEqual(c.request.call_count, 1)
            c.close.assert_called_once_with()

    async def test_transient_error_redaction_and_rate_limits(self):
        for reason in (ssl.SSLError(MARKER), TimeoutError(MARKER), OSError(MARKER)):
            with patch.object(http.client, "HTTPSConnection", side_effect=reason), \
                    self.assertRaises(updates.UpdateError) as err:
                await updates.read_github("")
            self.assertNotIn(MARKER, str(err.exception))
        for status,headers,wait in [(429,{"Retry-After":"70"},70),(403,{"X-RateLimit-Reset":str(T0//1000+180)},180)]:
            c = Mock()
            c.getresponse.return_value = response(status,{},headers)
            with patch.object(http.client, "HTTPSConnection", return_value=c), \
                    patch.object(updates, "stamp", return_value=T0), \
                    self.assertRaises(updates.UpdateError) as e:
                await updates.read_github("")
            self.assertEqual(e.exception.kind, "limited")
            self.assertEqual(e.exception.retry_at, T0+wait*1000)


class Lifecycle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name).resolve() / "state"
        self.store = Store(self.home)
        self.messages = []
        self.now = T0
        clock = patch.object(updates, "stamp", side_effect=lambda: self.now)
        clock.start()
        self.addCleanup(clock.stop)

    def make(self, reader=None, version="1.8.0"):
        obj = updates.ReleaseUpdates(self.home, self.messages.append, reader)
        self.addAsyncCleanup(obj.close)
        self.assertTrue(obj.start(version))
        return obj

    def deadlines(self):
        """Capture real scheduling requests without waiting a day or advancing other tasks."""
        timers = []
        def arm(delay, callback):
            timer = SimpleNamespace(delay=delay, fire=callback, cancel=Mock())
            timers.append(timer)
            return timer
        self.enterContext(patch.object(asyncio.get_running_loop(), "call_later", side_effect=arm))
        return timers

    async def test_one_foreground_deadline_rechecks_clock_and_renews_on_304(self):
        timers = self.deadlines()
        reader = AsyncMock(side_effect=[("1.8.0", ETAG), (None, ETAG), ("1.9.1", ETAG)])
        updater = self.make(reader)
        updater.set_foreground(True)
        await updater.task
        for _ in range(40):
            updater.set_foreground(True)
        self.assertEqual([t.delay for t in timers], [86_400])
        self.assertEqual(len(self.messages), 2)
        # A timer may run early after a clock change. Re-arm the remainder.
        self.now += updates.DAY - 2_500
        timers[-1].fire()
        self.assertIsNone(updater.task)
        self.assertEqual([t.delay for t in timers], [86_400, 2.5])
        self.now += 2_500
        timers[-1].fire()
        updater.request()  # A simultaneous wake must share the in-flight request.
        await updater.task
        reader.assert_awaited_with(ETAG)
        self.assertEqual(reader.await_count, 2)
        self.assertEqual(updater.public["checkedAt"], self.now)
        self.assertEqual([t.delay for t in timers], [86_400, 2.5, 86_400])
        self.now += 3_600_000
        updater.request(manual=True)
        timers[-1].cancel.assert_called_once_with()
        await updater.task
        self.assertTrue(updater.public["available"])
        self.assertEqual(timers[-1].delay, 86_400)
        await updater.close()
        timers[-1].cancel.assert_called_once_with()
        self.assertIsNone(updater._deadline)

    async def test_failure_has_daily_deadline_but_foreground_retry_obeys_server(self):
        timers = self.deadlines()
        reader = AsyncMock(side_effect=[OSError(), updates.UpdateError("limited", T0 + 3 * updates.DAY // 2),
                                        ("1.8.1", ETAG)])
        updater = self.make(reader)
        updater.set_foreground(True)
        await updater.task
        self.assertEqual([t.delay for t in timers], [86_400])
        self.now += updates.DAY
        timers[-1].fire()
        await updater.task
        self.assertEqual([t.delay for t in timers], [86_400, 86_400])
        updater.set_foreground(False)
        timers[-1].cancel.assert_called_once_with()
        self.now += updates.RETRY
        updater.set_foreground(True)
        self.assertIsNone(updater.task)
        self.assertEqual(timers[-1].delay, (updates.DAY - updates.RETRY) / 1000)
        updater.set_foreground(False)
        self.now = T0 + 3 * updates.DAY // 2
        updater.set_foreground(True)
        await updater.task
        self.assertEqual(reader.await_count, 3)
        self.assertEqual(updater.public["status"], "available")

    async def test_background_during_inflight_request_caches_without_rearming(self):
        begun = asyncio.Event()
        done = asyncio.Event()
        async def read(_etag):
            begun.set()
            await done.wait()
            return "1.9.0", ETAG
        updater = self.make(read)
        updater.set_foreground(True)
        await begun.wait()
        updater.set_foreground(False)
        done.set()
        await updater.task
        self.assertTrue(updater.public["available"])
        self.assertIsNone(updater._deadline)
        self.now += 3_600_000
        timers = self.deadlines()
        updater.set_foreground(True)
        self.assertEqual([t.delay for t in timers], [82_800])
        updater.set_automatic(False)
        timers[-1].cancel.assert_called_once_with()
        self.assertIsNone(updater._deadline)

    async def test_native_focus_gates_onboarding_background_wake_and_resume(self):
        reader = AsyncMock(return_value=("1.9.0", ETAG))
        app = Studio(self.messages.append, self.store, interactive=True, update_reader=reader)
        self.addAsyncCleanup(app.close)
        await app.command("ready", dict(appVersion=VERSION, updateForeground=True))
        self.assertTrue(app.needs_setup)
        self.assertIsNone(app.updates._deadline)
        await app.command("updateForeground", dict(active=False))
        await app.command("setSources", dict(sources=["local"]))
        await app.command("activated", dict(root="", wake=True))
        reader.assert_not_called()
        await app.command("updateForeground", dict(active=True))
        await app.updates.task
        pending = app.updates._deadline
        self.assertIsNotNone(pending)
        await app.command("updateForeground", dict(active=False))
        self.assertTrue(pending.cancelled())
        self.now += updates.DAY
        await app.command("activated", dict(root="", wake=True))
        await app.command("setAutoUpdate", dict(enabled=True))
        reader.assert_awaited_once_with("")
        self.assertIsNone(app.updates._deadline)
        await app.command("updateForeground", dict(active=True))
        await app.updates.task
        self.assertEqual(reader.await_count, 2)
        await app.command("setAutoUpdate", dict(enabled=False))
        self.assertIsNone(app.updates._deadline)
        await app.command("checkUpdate", {})
        await app.updates.task
        self.assertEqual(reader.await_count, 3)
        self.assertIsNone(app.updates._deadline)
        await app.command("setAutoUpdate", dict(enabled=True))
        self.assertIsNotNone(app.updates._deadline)
        self.assertEqual(reader.await_count, 3)

    async def test_automatic_daily_throttle_survives_restart_and_304(self):
        reader = AsyncMock(side_effect=[("1.10.0",ETAG),(None,ETAG),("1.11.0",ETAG)])
        first = self.make(reader)
        first.request()
        for i in range(20):
            first.request(manual=i%2==1)
        await first.task
        self.assertEqual([s["status"] for s in self.messages], ["checking","available"])
        self.assertEqual(first.public["latest"], "1.10.0")
        self.assertEqual(first.public["checkedAt"], T0)
        self.assertTrue(first.public["available"])
        await first.close()
        second = self.make(reader, version="1.10.0")
        self.assertEqual(second.public["status"], "current")
        self.now += updates.DAY-1
        second.request()
        self.assertIsNone(second.task)
        reader.assert_awaited_once_with("")
        self.now += 1
        second.request()
        await second.task
        self.assertEqual(second.public["checkedAt"], self.now)
        self.assertFalse(second.public["available"])
        self.assertEqual(reader.await_count, 2)
        reader.assert_awaited_with(ETAG)
        second.request(manual=True)
        await second.task
        self.assertEqual(second.public["latest"], "1.11.0")
        self.assertTrue(second.public["available"])
        self.assertEqual(self.make(reader, version="2.0.0").public["status"], "ahead")
        self.assertNotIn("etag",second.public)

    async def test_errors_retain_results_with_backoff_and_manual_retry(self):
        reader = AsyncMock(side_effect=[("1.10.0",ETAG),OSError(MARKER),
                                        updates.UpdateError("invalid"),(None,ETAG)])
        updater = self.make(reader)
        updater.request()
        await updater.task
        self.now += updates.DAY
        updater.request()
        await updater.task
        self.assertEqual(updater.public["status"],"error")
        self.assertEqual(updater.public["checkedAt"],T0)
        self.assertTrue(updater.public["available"])
        self.assertNotIn(MARKER,repr(updater.public))
        self.assertNotIn(MARKER,updater.path.read_text())
        restarted = self.make(reader)
        self.assertEqual(restarted.public["status"],"error")
        self.now += updates.RETRY-1
        restarted.request()
        self.assertIsNone(restarted.task)
        self.now += 1
        restarted.request()
        await restarted.task
        self.assertEqual(restarted.public["status"],"error")
        self.assertEqual(restarted.public["latest"],"1.10.0")
        restarted.request(manual=True)
        await restarted.task
        self.assertEqual(restarted.public["status"],"available")
        self.assertEqual(restarted.public["checkedAt"],self.now)

    async def test_rate_limit_survives_restart_and_respects_explicit_retry(self):
        reader = AsyncMock(side_effect=[updates.UpdateError("limited", T0+120_000),("1.8.0","")])
        updater = self.make(reader)
        updater.request()
        await updater.task
        after = self.make(reader)
        self.now += 119_999
        after.request(manual=True)
        self.assertIsNone(after.task)
        self.assertEqual(after.public["status"],"error")
        self.now += 1
        after.request(manual=True)
        await after.task
        self.assertEqual(after.public["status"],"current")

    async def test_off_means_off_across_restart_manual_still_works(self):
        reader = AsyncMock(return_value=("1.8.1",ETAG))
        updater = self.make(reader)
        updater.set_automatic(False)
        self.assertFalse(updater.public["automatic"])
        other = self.make(reader)
        self.now += 10 * updates.DAY
        other.request()
        self.assertIsNone(other.task)
        reader.assert_not_called()
        other.request(manual=True)
        await other.task
        self.assertTrue(other.public["available"])
        self.assertFalse(other.public["automatic"])
        other.set_automatic(True)
        other.request()
        self.assertIsNone(other.task)
        self.assertTrue(self.make(reader).automatic)

    async def test_cancel_and_shutdown_drop_late_async_replies(self):
        begun = asyncio.Event()
        async def late(_etag):
            begun.set()
            try:
                await asyncio.Future()
            except asyncio.CancelledError:
                return "9.0.0", ETAG
        u = self.make(late)
        u.request()
        await begun.wait()
        active = u.task
        u.set_automatic(False)
        await active
        self.assertIsNone(u.task)
        self.assertFalse(u.public["available"])
        self.assertEqual(u.public["checkedAt"],0)
        u.set_automatic(True)
        begun.clear()
        u.request()
        await begun.wait()
        await u.close()
        self.assertEqual(u.public["checkedAt"],0)
        self.assertIsNone(u.task)
        self.assertFalse(self.make(late).latest)

    async def test_untrusted_or_unwritable_cache_never_leaks(self):
        reader = AsyncMock(return_value=("1.9.1",ETAG))
        file = self.home/"updates.json"
        file.write_text('{"automatic":', encoding="utf8")
        u = self.make(reader)
        self.assertFalse(u.public["automatic"])
        self.assertEqual(u.public["status"],"error")
        u.request()
        reader.assert_not_called()
        u.set_automatic(True)
        self.assertTrue(self.make(reader).public["automatic"])
        file.write_text(json.dumps(dict(automatic=True, latest="<html>", checkedAt=T0+1000,
                                        etag=MARKER, retryAt=T0+100*updates.DAY,
                                        lastAttempt=T0+1000, error=["unexpected"])))
        clean = self.make(reader)
        self.assertFalse(clean.public["available"])
        self.assertEqual(clean.public["latest"],"")
        clean.request()
        await clean.task
        reader.assert_awaited_once_with("")
        self.assertNotIn(MARKER,file.read_text())
        with patch.object(updates, "atomic", side_effect=PermissionError(MARKER)):
            self.assertFalse(clean.set_automatic(False))
            self.assertTrue(clean.public["automatic"])
            self.assertEqual(clean.public["status"],"error")
            self.assertNotIn(MARKER,repr(clean.public))
            self.now += updates.DAY
            clean.request()
            self.assertIsNone(clean.task)

    async def test_delegated_reader_no_stale_url_or_version(self):
        reader = AsyncMock(side_effect=[(None, ETAG),("v2.0.0-rc.3",""),("1.7.0", "bad\x00")])
        u = self.make(reader)
        self.assertFalse(u.start("9.9.9"))
        self.assertEqual(u.public["current"],"1.8.0")
        for expected in ("error","error","ahead"):
            u.request(manual=True)
            await u.task
            self.assertEqual(u.public["status"],expected)
            self.assertFalse(u.public["available"])
        self.assertEqual(u.etag,"")

    async def test_real_command_path_no_setup_no_project_and_no_agent_data(self):
        reader = AsyncMock(side_effect=[("1.9.0", ETAG), ("1.11.1", ETAG), (None, ETAG)])
        app = Studio(self.messages.append, self.store, interactive=True, update_reader=reader)
        self.addAsyncCleanup(app.close)
        await app.command("ready",dict(appVersion="1.8.0"))
        await app.command("activated",dict(root="",wake=True))
        self.assertTrue(app.needs_setup)
        self.assertEqual(self.messages[-1]["appUpdate"]["status"],"idle")
        reader.assert_not_called()
        await app.command("setSources",dict(sources=["local"]))
        self.assertFalse(app.needs_setup)
        self.assertFalse(app.root)
        await app.updates.task
        reader.assert_awaited_once_with("")
        self.assertTrue(app.snapshot()["appUpdate"]["available"])
        self.assertNotIn("appUpdate",app.public_preferences())
        self.assertNotIn("appUpdate",app.state)
        self.assertNotIn("1.9.0",repr(app.providers))
        self.assertNotIn(ETAG,repr(app.snapshot()))
        self.assertEqual(set(self.messages[-1]),{"type","appUpdate"})
        self.assertEqual(self.messages[-1]["type"],"appUpdate")
        saved = app.preference_file.read_bytes()
        self.now += updates.DAY
        await app.command("activated",dict(root="",wake=True))
        await app.updates.task
        self.assertEqual(app.snapshot()["appUpdate"]["latest"],"1.11.1")
        await app.command("setAutoUpdate",dict(enabled=False))
        self.now += updates.DAY
        await app.command("activated",dict(root=""))
        self.assertIsNone(app.updates.task)
        await app.command("checkUpdate",dict(root="/ignored",url="https://example.invalid/"))
        await app.updates.task
        reader.assert_awaited_with(ETAG)
        self.assertEqual(reader.await_count,3)
        self.assertEqual(app.preference_file.read_bytes(),saved)
        self.assertFalse(app.snapshot()["appUpdate"]["automatic"])
        self.assertEqual(app.state["events"],[])
        self.assertEqual(list(self.store.groups.iterdir()),[])
        with self.assertRaises(ValueError):
            await app.command("setAutoUpdate",dict(enabled="false"))

    async def test_offline_harness_and_legacy_hosts_never_make_requests(self):
        reader = AsyncMock()
        app = Studio(self.messages.append, self.store, interactive=True, update_reader=reader)
        self.addAsyncCleanup(app.close)
        await app.command("ready",{})
        await app.command("setSources",dict(sources=["local"]))
        self.assertIsNone(app.snapshot()["appUpdate"])
        await app.command("ready",dict(appVersion=VERSION,updatesOffline=True))
        await app.command("checkUpdate",{})
        self.assertEqual(app.snapshot()["appUpdate"]["status"],"error")
        self.assertIn("禁用联网检查",self.messages[-1]["appUpdate"]["detail"])
        await app.command("ready",dict(appVersion="0.0.1",updatesOffline=False))
        self.assertEqual(app.updates.current,VERSION)
        reader.assert_not_called()


if __name__ == "__main__":
    unittest.main()
