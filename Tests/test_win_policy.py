"""Windows enrollment and ownership checks, isolated from installed clients."""
from contextlib import ExitStack
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import common
import preferences
import project
import sources
import studio
import winpaths
from adapters import wincli
from roster import starter


class WindowsPolicy(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        stack = ExitStack()
        self.addCleanup(stack.close)
        for owner, name in ((studio, "WINDOWS"), (sources, "WINDOWS"), (wincli, "IS_WINDOWS")):
            stack.enter_context(patch.object(owner, name, True))
        tmp = Path(stack.enter_context(tempfile.TemporaryDirectory())).resolve()
        self.root = tmp / "示例 项目"
        self.root.mkdir()
        self.app = studio.Studio(lambda _packet: None, common.Store(tmp / "state"), interactive=True)
        self.addAsyncCleanup(self.app.close)
        self.app.state.update(path=str(self.root), bees=starter(["codex"]))
        self.app.preferences["sources"] = ["codex"]

    async def test_ownership_stays_local_and_never_follows_a_copy(self):
        member = self.app.bees[0]
        self.app.event(member["id"], dict(type="session", id="dedicated"))
        self.assertEqual(member["windowsOwnedSession"], "dedicated")
        self.assertFalse(self.app.policy_issue(member))
        self.assertNotIn("windowsOwnedSession", self.app.snapshot()["bees"][0])
        self.app.save()
        self.assertEqual(self.app.store.load(str(self.root))["bees"][0]["windowsOwnedSession"], "dedicated")
        copied = self.app.roster_copy()
        self.assertFalse(any(b["session"] or b.get("windowsOwnedSession") for b in copied))
        await self.app.edit(member | dict(session=""))
        self.assertNotIn("windowsOwnedSession", self.app.bees[0])
        self.assertEqual(list(self.root.iterdir()), [])

    async def test_no_foreign_session_or_desktop_relay(self):
        member = self.app.bees[0]
        self.app.providers["codex"] = {"sessions": [{"id": "other", "status": "已打开"}]}
        for extra in (dict(session="other"), dict(session="other", windowsOwnedSession="other"),
                      dict(joinOriginal="other")):
            with self.assertRaises(ValueError):
                await self.app.edit(member | extra)
        for action in ("observe", "configure"):
            with self.assertRaises(ValueError):
                await self.app.command(action, dict(root=str(self.root), id=member["id"]))
        self.assertTrue(self.app.policy_issue(member | dict(session="other")))
        self.assertTrue(self.app.policy_issue(member | dict(attached=True)))
        self.assertFalse(self.app.selected_member(dict(provider="peer", client="codex")))
        await self.app.update_relay()
        self.assertIsNone(self.app.relay.server)
        self.assertEqual(self.app.module("gravity").__name__, "adapters.gravity_windows")
        with self.assertRaises(ValueError):
            self.app.module("cage")

    def test_cli_entry_must_be_an_explicit_local_script(self):
        for name in (r"C:\app\bin.js", r"C:\app\lib\..\lib\bin.js", r"C:\app\dsh.cmd",
                     r"\\server\app\lib\bin.js", r"C:\app\lib\bin.js:stream"):
            with self.assertRaises(ValueError):
                preferences.settings_for("dsh", {"path": name})
        good = r"D:\示例 路径\lib\bin.js"
        self.assertEqual(preferences.settings_for("dsh", {"path": good})["path"], good)

    def test_distinct_ntfs_names_are_preserved(self):
        with patch.object(winpaths, "WINDOWS", True):
            changes = project.Changes(str(self.root), lambda: None, lambda: None)
            names = ["e\u0301.txt", "é.txt"]
            for name in names:
                changes.note(name, "新增")
            self.assertEqual([f["path"] for f in changes.files()], names[::-1])
