"""Desktop opt-in stays local to source enrollment. No live clients or accounts."""
import asyncio
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from common import Store
from preferences import validated
import sources
from studio import Studio


class DesktopConsent(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.outbox = []
        self.app = Studio(self.outbox.append, Store(self.base / "data"),
                          {"cage": SimpleNamespace(discover=AsyncMock())}, interactive=True)
        self.addAsyncCleanup(self.app.close)

    async def select(self, *choices, **kwargs):
        await self.app.set_sources(list(choices), **kwargs)
        packet = self.outbox[-1]
        self.assertEqual(packet["type"], "sourcesResult")
        return packet["ok"]

    async def save(self, **fields):
        prefs = self.app.public_preferences()
        prefs.pop("cageDesktopAuto", None)
        await self.app.command("savePreferences", dict(preferences=prefs | fields))
        self.assertTrue(self.outbox[-1]["ok"], self.outbox[-1])

    def test_fail_closed_for_legacy_windows_and_missing_source(self):
        copied = dict(sources=["codex", "cage"], cageDesktopAuto=True)
        self.assertFalse(validated({})["cageDesktopAuto"])
        self.assertFalse(validated(dict(sources=["cage"]))["cageDesktopAuto"])
        self.assertFalse(validated(copied | dict(sources=["codex"]))["cageDesktopAuto"])
        with patch.object(sources, "WINDOWS", True):
            self.assertFalse(validated(copied)["cageDesktopAuto"])
        with self.assertRaises(ValueError):
            validated(copied | dict(cageDesktopAuto="true"))

    async def test_rejects_invalid_opt_in_without_writing(self):
        self.assertFalse(await self.select("codex", cage_auto=True))
        self.assertFalse(await self.select("cage", cage_auto=1))
        with patch.object(sources, "WINDOWS", True):
            self.assertFalse(await self.select("cage", cage_auto=True))
        self.assertFalse(self.app.preference_file.exists())

    @unittest.skipUnless(sys.platform == "darwin", "Cage Desktop runs on macOS")
    async def test_enrollment_is_the_only_way_to_grant_and_removal_revokes(self):
        app = self.app
        self.assertTrue(await self.select("codex", "cage"))
        await self.save(cageDesktopAuto=True, accent="mint")
        self.assertFalse(app.public_preferences()["cageDesktopAuto"])
        self.assertTrue(await self.select("codex", "cage", cage_auto=True))
        await self.save(compact=True)
        await self.save(cageDesktopAuto=False)
        self.assertTrue(await self.select("cage", "codex"))
        stored = validated(json.loads(app.preference_file.read_text("utf8")))
        self.assertTrue(stored["cageDesktopAuto"] and stored["compact"])
        self.assertEqual(stored["accent"], "mint")
        self.assertTrue(await self.select("codex"))
        self.assertFalse(app.public_preferences()["cageDesktopAuto"])
        self.assertTrue(await self.select("codex", "cage"))
        self.assertFalse(app.public_preferences()["cageDesktopAuto"])

    @unittest.skipUnless(sys.platform == "darwin", "Cage Desktop runs on macOS")
    async def test_switch_off_during_discovery_rejects_late_desktop_result(self):
        app = self.app
        self.assertTrue(await self.select("cage"))
        app.state["path"] = str(self.base)
        engine = app.modules["cage"]
        began, finish = asyncio.Event(), asyncio.Event()

        async def probe(root):
            if not began.is_set():
                began.set()
                await finish.wait()
                return dict(available=True, shared=True, desktopAccount="ready", bridgeVerified=True,
                            desktopProject=dict(state="switch"), actions=[dict(id="desktop_project_old")])
            return dict(available=False, desktopAccount="unknown", sessions=[], models=[], actions=[])

        engine.discover.side_effect = probe
        engine.activate_desktop = AsyncMock()
        await app.command("setSources", dict(sources=["cage"], cageDesktopAuto=True))
        self.assertTrue(self.outbox[-1]["ok"])
        await asyncio.wait_for(began.wait(), 2)
        old = set(app.background)
        await app.command("setSources", dict(sources=["cage"], cageDesktopAuto=False))
        self.assertTrue(self.outbox[-1]["ok"])
        await asyncio.gather(*(app.background - old))
        finish.set()
        await asyncio.gather(*old)
        self.assertEqual(engine.discover.await_count, 2)
        engine.activate_desktop.assert_not_called()
        self.assertFalse(app.providers["cage"]["available"])
        self.assertEqual(app.providers["cage"]["desktopLink"], "off")
        self.assertEqual(app.providers["cage"]["desktopAccount"], "unknown")

    @unittest.skipUnless(sys.platform == "darwin", "Cage Desktop runs on macOS")
    async def test_reconnect_once_on_toggle_and_private_mode_only(self):
        app = self.app
        self.assertTrue(await self.select("cage"))
        app.state["path"] = str(self.base)
        app.discover = AsyncMock()
        app.providers["cage"] = dict(loading=True, refreshing=True, codeLogin="signed_out",
                                      mounted=False, desktopLink="ready")
        app.state["trust"] = True
        first_server = app.relay.server
        pending = asyncio.get_running_loop().create_future()
        app.pending["join"] = ({"type": "join"}, pending)
        epoch = app.provider_epoch["cage"]

        async def checked_reconnect():
            await asyncio.gather(*list(app.background))
            app.discover.assert_awaited_once_with("cage", desktop_connect=True)
            app.discover.reset_mock()

        self.assertTrue(await self.select("cage", cage_auto=True))
        await checked_reconnect()
        self.assertTrue(pending.done() and not pending.result())
        self.assertTrue(app.state["trust"])
        self.assertTrue(app.relay.server and app.relay.server is not first_server)
        self.assertGreater(app.provider_epoch["cage"], epoch)
        current = app.providers["cage"]
        self.assertFalse(current["loading"] or current["refreshing"] or current["mounted"])
        self.assertEqual(current["desktopLink"], "off")
        self.assertEqual(current["codeLogin"], "signed_out")
        server = app.relay.server
        self.assertTrue(await self.select("cage", cage_auto=True))
        await self.save(accent="iris")
        await asyncio.gather(*list(app.background))
        self.assertIs(app.relay.server, server)
        app.discover.assert_not_called()
        await self.save(privateMode=True)
        await checked_reconnect()
        self.assertIsNone(app.relay.server)
        self.assertTrue(app.public_preferences()["cageDesktopAuto"])
        await self.save(privateMode=False)
        await checked_reconnect()
        self.assertIsNotNone(app.relay.server)
        self.assertTrue(await self.select("cage", cage_auto=False))
        await checked_reconnect()
        self.assertFalse(app.public_preferences()["cageDesktopAuto"])
