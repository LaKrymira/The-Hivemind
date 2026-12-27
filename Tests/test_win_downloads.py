"""Release-to-package lifecycle on a disposable disk, with no network or desktop calls."""
import asyncio
import hashlib
import http.client
import io
import json
from pathlib import Path
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, MagicMock, patch
import zipfile

import downloads
import packages
import updates


VERSION = "1.10.0"
ETAG = 'W/"synthetic"'
EDITIONS = ("macos-arm64", "win-x64", "win-x64-framework-dependent")


def archive(body=b"offline package"):
    output = io.BytesIO()
    with zipfile.ZipFile(output, "w") as z:
        z.writestr("The Hivemind/README.txt", body)
    return output.getvalue()


ZIP = archive()
REPLACED = archive(b"updated package")


def asset(version=VERSION, edition=None, data=ZIP):
    return dict(name=f"The-Hivemind-{version}-{edition or downloads.edition()}.zip",
                size=len(data), sha256=hashlib.sha256(data).hexdigest())


def chunks(item, stop):
    yield ZIP


class DownloadLifecycle(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.events = []
        self.connect = self.enterContext(patch.object(http.client, "HTTPSConnection",
                                                       side_effect=AssertionError("offline only")))
        self.fetch = self.enterContext(patch.object(packages, "_chunks", side_effect=chunks))

    def start(self, *responses, offline=False, version="1.9.9"):
        reader = AsyncMock(side_effect=responses or [(VERSION, ETAG, asset())])
        app = updates.ReleaseUpdates(self.directory, self.events.append, reader)
        self.addAsyncCleanup(app.close)
        self.assertTrue(app.start(version, offline=offline))
        return app

    async def check_release(self, app):
        app.request(manual=True)
        self.assertIsNotNone(app.task)
        await asyncio.wait_for(app.task, 5)

    async def settle(self, app):
        # Superseding an in-flight package may schedule its replacement when
        # the first worker unwinds. No wall-clock polling or live network.
        for _ in range(3):
            task = app.packages.job
            if not task:
                return
            await asyncio.wait_for(asyncio.shield(task), 5)
        self.assertIsNone(app.packages.job)

    def hold_first(self, operation="download"):
        """Hold one worker until released. Deliberately deliver its late result."""
        started, release = asyncio.Event(), threading.Event()
        loop = asyncio.get_running_loop()
        calls = []

        def worker(item, folder, stop=None, progress=None):
            calls.append(item)
            if len(calls) == 1:
                if progress:
                    progress(1)
                loop.call_soon_threadsafe(started.set)
                if not release.wait(5):
                    raise TimeoutError("test worker was not released")
            if progress:
                progress(item["size"])
            return True

        self.enterContext(patch.object(downloads, operation, side_effect=worker))
        self.addCleanup(release.set)
        return started, release, calls

    def test_latest_release_selects_the_installed_edition(self):
        assets = [asset(edition=platform) for platform in EDITIONS]
        rows = [dict(name=a["name"], size=a["size"], digest="sha256:"+a["sha256"],
                     state="uploaded", browser_download_url="private-marker") for a in assets]
        data = dict(tag_name="v"+VERSION, draft=False, prerelease=False, assets=rows[::-1])
        client, reply = MagicMock(), MagicMock()
        self.connect.side_effect = None
        self.connect.return_value = client
        client.getresponse.return_value.__enter__.return_value = reply
        reply.status, reply.length = 200, None
        reply.read.return_value = json.dumps(data).encode()
        reply.getheader.return_value = ETAG
        self.enterContext(patch.object(updates, "verified_context", return_value=None))
        self.enterContext(patch.object(downloads, "__file__", str(self.directory/"Engine/downloads.py")))
        for edition in EDITIONS:
            runtime = self.directory/"coreclr.dll"
            if edition == "win-x64":
                runtime.touch()
            else:
                runtime.unlink(missing_ok=True)
            with self.subTest(edition=edition), patch.object(
                    downloads, "winpaths", SimpleNamespace(WINDOWS=edition.startswith("win-"))):
                self.assertEqual(downloads.edition(), edition)
                self.assertEqual(updates._download(""), (VERSION, ETAG, asset(edition=edition)))

    async def test_manual_download_progress_then_reverify_before_each_reveal(self):
        app = self.start()
        await self.check_release(app)
        self.assertFalse(app.public["download"]["automatic"])
        self.assertEqual(app.public["download"]["status"], "ready")
        self.fetch.assert_not_called()
        revealed = []
        with self.assertRaises(ValueError):
            app.download(revealed.append)
        app.download()
        await self.settle(app)
        self.assertEqual([e["download"]["status"] for e in self.events][-3:],
                         ["downloading", "checking", "verified"])
        self.assertEqual(app.public["download"]["received"], len(ZIP))
        app.download(revealed.append)
        self.assertEqual(app.public["download"]["status"], "checking")
        self.assertFalse(revealed)
        await self.settle(app)
        self.assertEqual(revealed, [asset()["name"]])
        file = self.directory/"downloads"/asset()["name"]
        self.assertEqual(file.read_bytes(), ZIP)
        # Still a valid ZIP with the same name and size. Only the digest differs.
        self.assertEqual(len(REPLACED), len(ZIP))
        file.write_bytes(REPLACED)
        app.download(revealed.append)
        await self.settle(app)
        self.assertEqual(app.public["download"]["status"], "error")
        self.assertEqual(revealed, [file.name])
        self.fetch.assert_called_once()
        self.assertNotIn(str(self.directory), json.dumps(self.events, ensure_ascii=False))
        self.assertNotIn(str(self.directory), app.path.read_text("utf8"))

    async def test_no_digest_no_download_even_with_opt_in(self):
        invalid = [None, False, "", "a"*63, "z"*64]
        responses = [(VERSION, ETAG, asset() | dict(sha256=value)) for value in invalid]
        app = self.start(*responses)
        app.set_auto_download(True)
        for _ in invalid:
            await self.check_release(app)
            self.assertTrue(app.public["available"])
            self.assertEqual(app.public["download"]["status"], "unavailable")
            self.assertFalse(app.public["download"]["name"])
            with self.assertRaises(ValueError):
                app.download()
        self.fetch.assert_not_called()
        self.assertIsNone(app.packages.job)

    async def test_offline_current_and_disabled_checks_cannot_opt_in_or_download_stale_assets(self):
        app = self.start()
        app.set_automatic(False)
        for value in (True, "true", 1):
            with self.assertRaises(ValueError):
                app.set_auto_download(value)
        await self.check_release(app)
        await app.close()
        for args in (dict(offline=True), dict(version=VERSION), dict(version="2.0.0")):
            with self.subTest(args=args):
                other = self.start(**args)
                with self.assertRaises(ValueError):
                    other.download()
                if args.get("offline"):
                    with self.assertRaises(ValueError):
                        other.set_auto_download(True)
                else:
                    self.assertFalse(other.public["available"])
                    self.assertFalse(other.public["download"]["name"])
                await other.close()
        self.fetch.assert_not_called()

    async def test_304_after_restart_reuses_only_the_matching_edition(self):
        first = self.start()
        await self.check_release(first)
        await first.close()
        restored = self.start((None, ETAG))
        await self.check_release(restored)
        restored.reader.assert_awaited_once_with(ETAG)
        self.assertEqual(restored.public["download"]["status"], "ready")
        self.assertEqual(restored.public["download"]["sha256"], asset()["sha256"])
        self.fetch.assert_not_called()
        await restored.close()
        saved = json.loads(restored.path.read_text("utf8"))
        old = next(e for e in EDITIONS if e != downloads.edition())
        saved.update(edition=old, asset=asset(edition=old))
        restored.path.write_text(json.dumps(saved), encoding="utf8")
        changed = self.start()
        self.assertEqual(changed.public["download"]["status"], "unavailable")
        await self.check_release(changed)
        changed.reader.assert_awaited_once_with("")
        self.assertEqual(changed.public["download"]["name"], asset()["name"])

    async def test_legacy_settings_and_invalid_cached_hash_never_authorize_a_transfer(self):
        app = self.start()
        await self.check_release(app)
        await app.close()
        saved = json.loads(app.path.read_text("utf8"))
        del saved["autoDownload"]
        for entry in (saved, saved | dict(autoDownload="true")):
            entry["asset"]["sha256"] = "invalid"
            app.path.write_text(json.dumps(entry), encoding="utf8")
            restored = self.start()
            self.assertTrue(restored.public["available"])
            self.assertFalse(restored.public["download"]["automatic"])
            self.assertEqual(restored.public["download"]["status"], "unavailable")
            with self.assertRaises(ValueError):
                restored.download()
            await restored.close()
        self.fetch.assert_not_called()

    async def test_cancellation_coalesced_requests_and_explicit_retry(self):
        app = self.start((VERSION, ETAG, asset()), (None, ETAG))
        await self.check_release(app)
        started, release, calls = self.hold_first()
        app.set_auto_download(True)
        await asyncio.wait_for(started.wait(), 3)
        self.assertEqual(app.public["download"]["received"], 1)
        for _ in range(8):
            app.download()
            app.packages.request(automatic=True)
        app.packages.cancel()
        release.set()
        await self.settle(app)
        self.assertEqual(app.public["download"]["status"], "cancelled")
        await self.check_release(app)
        await self.settle(app)
        self.assertEqual(len(calls), 1, "a 304 must not undo manual cancellation")
        app.download()
        await self.settle(app)
        self.assertEqual(len(calls), 2)
        self.assertEqual(app.public["download"]["status"], "verified")

    async def test_transfer_failure_is_redacted_and_retry_starts_from_zero(self):
        app = self.start()
        await self.check_release(app)
        self.fetch.side_effect = OSError("private-marker")
        app.download()
        await self.settle(app)
        self.assertEqual(app.public["download"]["status"], "error")
        self.assertNotIn("private-marker", str(self.events))
        self.fetch.side_effect = chunks
        app.download()
        self.assertEqual(app.public["download"]["received"], 0)
        await self.settle(app)
        self.assertEqual(app.public["download"]["status"], "verified")
        self.assertEqual(self.fetch.call_count, 2)

    async def test_disabling_automatic_download_cancels_only_a_background_job(self):
        app = self.start()
        await self.check_release(app)
        started, release, _ = self.hold_first()
        app.set_auto_download(True)
        await asyncio.wait_for(started.wait(), 3)
        app.set_auto_download(False)
        release.set()
        await self.settle(app)
        self.assertTrue(app.public["automatic"])
        self.assertFalse(app.public["download"]["automatic"])
        self.assertEqual(app.public["download"]["status"], "cancelled")
        self.assertFalse(json.loads(app.path.read_text("utf8"))["autoDownload"])

    async def test_disabling_checks_clears_download_opt_in_but_keeps_manual_work(self):
        app = self.start()
        await self.check_release(app)
        started, release, _ = self.hold_first()
        app.download()
        await asyncio.wait_for(started.wait(), 3)
        app.set_auto_download(True)
        app.set_automatic(False)
        release.set()
        await self.settle(app)
        self.assertEqual(app.public["download"]["status"], "verified")
        await app.close()
        other = self.start()
        self.assertFalse(other.public["automatic"])
        self.assertFalse(other.public["download"]["automatic"])
        other.set_foreground(True)
        other.reader.assert_not_called()
        self.assertIsNone(other.packages.job)

    async def test_unwritable_settings_roll_back_and_notify_without_starting(self):
        app = self.start()
        await self.check_release(app)
        before = app.path.read_bytes()
        self.events.clear()
        with patch.object(updates, "atomic", side_effect=OSError("private-marker")):
            with self.assertRaisesRegex(ValueError, "保存") as caught:
                app.set_auto_download(True)
        self.assertNotIn("private-marker", str(caught.exception))
        self.assertEqual(app.path.read_bytes(), before)
        self.assertIsNone(app.packages.job)
        self.assertFalse(app.public["download"]["automatic"])
        self.assertTrue(self.events, "settings failure needs a host state acknowledgement")
        self.assertFalse(self.events[-1]["download"]["automatic"])
        self.assertNotIn("private-marker", str(self.events))

    async def test_opted_in_fresh_release_resumes_in_foreground_without_rechecking(self):
        app = self.start()
        app.set_foreground(False)
        app.set_auto_download(True)
        await self.check_release(app)
        self.assertIsNone(app.packages.job)
        await app.close()
        self.fetch.assert_not_called()
        other = self.start()
        self.assertTrue(other.public["download"]["automatic"])
        other.set_foreground(True)
        other.set_foreground(True)
        await self.settle(other)
        other.reader.assert_not_called()
        self.fetch.assert_called_once()
        self.assertEqual(other.public["download"]["status"], "verified")

    async def replacement(self, version):
        old = asset()
        replacement = asset(version=version, data=REPLACED if version == VERSION else archive(b"new"))
        app = self.start((VERSION, ETAG, old), (version, '"new"', replacement))
        started, release, calls = self.hold_first()
        app.set_auto_download(True)
        await self.check_release(app)
        await asyncio.wait_for(started.wait(), 3)
        first = app.packages.job
        await self.check_release(app)
        self.assertEqual(app.public["download"]["sha256"], replacement["sha256"])
        self.events.clear()
        release.set()
        await asyncio.wait_for(asyncio.shield(first), 5)
        await self.settle(app)
        self.assertEqual(calls, [old, replacement], "newly selected package was silently skipped")
        for event in [*self.events, app.public]:
            latest = event["download"]
            self.assertEqual(latest["sha256"], replacement["sha256"])
            if version != VERSION:
                self.assertNotEqual(latest["received"], old["size"])
            self.assertNotEqual(latest["status"], "cancelled")
        self.assertEqual(app.public["download"]["status"], "verified")
        self.assertEqual(app.public["download"]["received"], replacement["size"])

    async def test_same_package_name_with_a_new_digest_supersedes_old_progress(self):
        await self.replacement(VERSION)

    async def test_a_newer_release_supersedes_an_older_download(self):
        await self.replacement("1.11.0")

    async def queued(self, *, automatic=True, last=None):
        app = self.start((VERSION, ETAG, asset()), ("1.11.0", '"next"', asset("1.11.0")),
                         last or ("1.12.0", '"last"', asset("1.12.0")))
        started, release, calls = self.hold_first()
        if automatic:
            app.set_auto_download(True)
        await self.check_release(app)
        if not automatic:
            app.download()
        await asyncio.wait_for(started.wait(), 3)
        await self.check_release(app)
        if not automatic:
            app.download()
        self.assertEqual(app.public["download"]["name"], asset("1.11.0")["name"])
        self.assertEqual(calls, [asset()])
        return app, release, calls

    async def test_replacing_a_queued_release_never_publishes_a_mixed_snapshot(self):
        app, release, calls = await self.queued()
        await self.check_release(app)
        release.set()
        await self.settle(app)
        self.assertEqual(calls, [asset(), asset("1.12.0")])
        for event in self.events:
            package = event["download"]
            if package["name"]:
                self.assertEqual(package["name"], asset(event["latest"])["name"])
        self.assertEqual(app.public["download"]["status"], "verified")

    async def test_immediate_manual_retry_after_cancelling_a_queued_release(self):
        app, release, calls = await self.queued()
        app.packages.cancel()
        self.assertEqual(app.public["download"]["status"], "cancelled")
        app.download()
        app.download()
        release.set()
        await self.settle(app)
        self.assertEqual(calls, [asset(), asset("1.11.0")])
        self.assertEqual(app.public["download"]["status"], "verified")

    async def test_revoking_automatic_checks_drops_the_waiting_download(self):
        app, release, calls = await self.queued()
        app.set_automatic(False)
        release.set()
        await self.settle(app)
        self.assertEqual(calls, [asset()])
        self.assertFalse(app.public["download"]["automatic"])
        self.assertEqual(app.public["download"]["status"], "cancelled")

    async def test_manual_queue_survives_disabling_checks(self):
        app, release, calls = await self.queued(automatic=False)
        app.set_automatic(False)
        release.set()
        await self.settle(app)
        self.assertEqual(calls, [asset(), asset("1.11.0")])
        self.assertEqual(app.public["download"]["status"], "verified")

    async def test_removed_release_cannot_start_a_previously_queued_download(self):
        app, release, calls = await self.queued(last=("1.9.9", '"withdrawn"'))
        await self.check_release(app)
        release.set()
        await self.settle(app)
        self.assertEqual(calls, [asset()])
        self.assertFalse(app.public["available"])
        self.assertFalse(app.public["download"]["name"])
        with self.assertRaises(ValueError):
            app.download()

    async def test_shutdown_discards_the_queued_release_without_callbacks(self):
        app, release, calls = await self.queued()
        count = len(self.events)
        asyncio.get_running_loop().call_soon(release.set)
        await app.close()
        self.assertIsNone(app.packages.job)
        self.assertEqual(calls, [asset()])
        self.assertEqual(len(self.events), count)

    async def test_stale_success_cannot_reveal_a_superseded_zip(self):
        newer = asset(version="1.11.0")
        app = self.start((VERSION, ETAG, asset()), ("1.11.0", '"new"', newer))
        await self.check_release(app)
        app.download()
        await self.settle(app)
        started, release, _ = self.hold_first("verified")
        shown = []
        app.download(shown.append)
        await asyncio.wait_for(started.wait(), 3)
        first = app.packages.job
        await self.check_release(app)
        release.set()
        await asyncio.wait_for(asyncio.shield(first), 5)
        await self.settle(app)
        self.assertFalse(shown)
        self.assertEqual(app.public["download"]["name"], newer["name"])
        self.assertEqual(app.public["download"]["status"], "ready")

    async def test_shutdown_suppresses_late_progress(self):
        app = self.start()
        started, release, _ = self.hold_first()
        await self.check_release(app)
        app.download()
        await asyncio.wait_for(started.wait(), 3)
        count = len(self.events)
        asyncio.get_running_loop().call_soon(release.set)
        await app.close()
        self.assertIsNone(app.packages.job)
        self.assertEqual(len(self.events), count)
