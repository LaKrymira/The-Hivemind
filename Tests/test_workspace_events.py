"""Local workspace events. All fixtures, including the Swift process, live in /tmp."""
import asyncio
import os
import sys
from pathlib import Path
import subprocess
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, Mock, patch

import project
from common import Store
from studio import Studio


class Recovery(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))
        self.base = Path(tmp).resolve()
        self.root = self.base / "项目"
        self.root.mkdir()
        self.refresh = AsyncMock()
        self.changes = project.Changes(str(self.root), Mock(), self.refresh)
        self.addAsyncCleanup(self.changes.close)

    async def event(self, *rows, **flags):
        self.changes.on_batch(rows, **flags)
        if self.changes.task:
            await asyncio.wait_for(self.changes.task, 3)
        return {row["path"]: row for row in self.changes.files()}

    async def test_create_append_atomic_replace_delete_and_recreate(self):
        file = self.root / "test.md"
        def created():
            return dict(path=file.name, kind="新增", writtenID=str(file.stat().st_ino))
        file.write_text("a")
        self.assertEqual((await self.event(created()))[file.name]["kind"], "新增")
        file.write_text("ab")
        rows = await self.event(created())
        self.assertEqual(rows[file.name]["kind"], "修改")
        self.assertNotIn("writtenID", rows[file.name])
        other = self.root / "replace.tmp"
        other.write_text("replacement")
        other.replace(file)
        await self.event(dict(path=file.name, kind="修改"))
        file.write_text("updated again")
        self.assertEqual((await self.event(dict(path=file.name, kind="更名")))[file.name]["kind"], "修改")
        file.unlink()
        self.assertEqual((await self.event(dict(path=file.name, kind="删除")))[file.name]["kind"], "删除")
        file.write_text("new file")
        self.assertEqual((await self.event(created()))[file.name]["kind"], "新增")

    async def test_combined_events_before_first_stat_and_without_extended_id(self):
        file = self.root / "café.txt"
        file.write_text("first")
        row = dict(path="cafe\u0301.txt", kind="新增", writtenID=str(file.stat().st_ino))
        self.changes.on_batch([row])
        self.changes.on_batch([row])
        self.assertEqual(self.changes.files()[0]["kind"], "修改")
        await self.changes.task
        file.write_text("second")
        rows = await self.event(dict(path=file.name,kind="新增"))
        self.assertEqual(rows[file.name]["kind"], "修改")
        await self.event(*(dict(path=f"path-{i}",kind="新增",writtenID=str(i)) for i in range(500)))
        self.assertLessEqual(len(self.changes.written_ids),320)

    async def test_permission_gap_rechecks_only_known_files_without_replaying_history(self):
        old = self.root / "旧记录.md"
        old.write_text("first")
        self.changes.restore([dict(id="history", changes=[old.name, "future.txt", ".env"])])
        with patch("os.scandir", side_effect=AssertionError("unexpected scan")), \
                patch("os.listdir", side_effect=AssertionError("unexpected listing")), \
                patch("project._git", side_effect=AssertionError("not a repository")):
            rows = await self.event(force=True)
            self.assertTrue(all(row.get("historical") for row in rows.values()))
            self.refresh.assert_not_called()
            old.write_text("second version")
            (self.root / "future.txt").write_text("new")
            rows = await self.event(force=True)
            self.assertEqual({name: row["kind"] for name, row in rows.items()},
                             {old.name: "修改", "future.txt": "新增"})
            self.assertFalse(any(row.get("source") for row in rows.values()))
            await self.event(force=True)
            self.refresh.assert_awaited_once()
            self.assertFalse(self.changes.alert)

    async def test_studio_reopen_classifies_history_and_reconnects_same_root(self):
        root = str(self.root)
        store = Store(self.base / "state")
        data = store.load(root)
        end = 1_700_000_000_000
        data["runs"] = [dict(id="old-run", start=end - 1000, end=end, status="done",
                             changes=["past.md", "later.md", "absent.md"])]
        store.save(data)
        for name, modified in [("past.md", end - 500), ("later.md", end + 500)]:
            path = self.root / name
            path.write_text(name)
            os.utime(path, ns=(modified * 1_000_000, modified * 1_000_000))
        adapters = {key: SimpleNamespace(discover=AsyncMock(return_value=dict(
            available=True, sessions=[], models=[], actions=[])), refresh=AsyncMock())
            for key in ("codex", "gravity", "cage")}
        packets = []
        app = Studio(packets.append, store, adapters)
        app.preferences["supervisorOnly"] = False  # exercise opt-in direct member conversations
        self.addAsyncCleanup(app.close)
        await app.open(root)
        await asyncio.wait_for(asyncio.gather(app.changes.task, *app.background), 3)
        rows = app.snapshot()["files"]
        self.assertEqual({row["path"]: row["kind"] for row in rows},
                         {"past.md": "历史变更", "later.md": "任务后更新", "absent.md": "已移除"})
        self.assertTrue(all(row["historical"] and not row["source"] for row in rows))
        self.assertFalse(app.snapshot()["transfers"])
        adapters["cage"].refresh.assert_not_called()
        await app.command("watching", dict(root=root, ok=False))
        packets.clear()
        await app.open(root)
        self.assertIn(dict(type="watch", path=root), packets)
        await asyncio.wait_for(asyncio.gather(app.changes.task, *app.background), 3)
        (self.root / "past.md").write_text("changed during prompt")
        await app.command("watching", dict(root=root, ok=True))
        await asyncio.wait_for(app.changes.task, 3)
        self.assertTrue(app.snapshot()["fs"])
        row = next(r for r in app.snapshot()["files"] if r["path"] == "past.md")
        self.assertEqual(row["kind"], "修改")
        self.assertFalse(row.get("historical"))
        await app.command("files", dict(root=root, items=[], lost=True,
                                         directories=[dict(path="dir", kind="更名")]))
        await asyncio.wait_for(app.changes.task, 3)
        self.assertIn("可能遗漏", app.snapshot()["fileAlert"])
        self.assertIn("目录更名", [row["kind"] for row in app.snapshot()["files"]])
        self.assertFalse(app.snapshot()["transfers"])

    async def test_loss_is_honest_without_git_and_never_follows_links(self):
        file = self.root / "remove.txt"
        file.write_text("temporary")
        private = self.base / "other"
        private.mkdir()
        (private / "test.txt").write_text("elsewhere")
        (self.root / "alias").symlink_to(private, target_is_directory=True)
        self.changes.restore([dict(id="old", changes=["alias/test.txt", "../other/test.txt", ".env"])])
        await self.event(dict(path=file.name), force=True)
        self.assertNotIn("alias/test.txt", self.changes.signatures)
        file.unlink()
        (self.root / "not-reported.txt").write_text("new")
        rows = await self.event(lost=True)
        self.assertEqual(rows[file.name]["kind"], "删除")
        self.assertNotIn("not-reported.txt", rows)
        self.assertIn("可能遗漏", self.changes.alert)
        self.assertNotIn("Git", self.changes.alert)
        self.assertEqual(self.refresh.await_count, 2)

    async def test_directory_rename_recovers_only_the_known_matching_inode(self):
        (self.root / "old/sub").mkdir(parents=True)
        (self.root / "old/sub/current.txt").write_text("value")
        (self.root / "old/sub/unknown.txt").write_text("new")
        await self.event(dict(path="old/sub/current.txt"))
        (self.root / "old").rename(self.root / "new")
        rows = await self.event(directories=[
            dict(path="old", kind="更名", other="new"), dict(path="new", kind="更名", other="old"),
            dict(path=".ssh", kind="删除"), dict(path="node_modules", kind="新增")])
        self.assertEqual(set(rows), {"old", "new", "old/sub/current.txt", "new/sub/current.txt"})
        self.assertEqual(rows["new"]["kind"], "目录更名")
        self.assertEqual(rows["new/sub/current.txt"]["kind"], "更名")
        self.assertEqual(project.preview(self.root, "new")["kind"], "文件夹")
        self.assertEqual(self.refresh.await_count, 2)

    async def test_loss_during_cage_refresh_is_drained_once_and_then_idle(self):
        arrived = asyncio.Event()
        resume = asyncio.Event()

        async def slow():
            arrived.set()
            await resume.wait()

        self.refresh.side_effect = slow
        with patch("project.status", side_effect=[{}, {"unreported.md": "M"}]) as check:
            self.changes.on_batch([dict(path="a.md")])
            await asyncio.wait_for(arrived.wait(), 3)
            self.changes.on_batch([], lost=True)
            self.changes.on_batch([], force=True)
            resume.set()
            await asyncio.wait_for(self.changes.task, 3)
            self.assertIn("Git", self.changes.alert)
            self.assertIn("unreported.md", {row["path"] for row in self.changes.files()})
            self.assertEqual(check.call_count, 2)
            self.assertEqual(self.refresh.await_count, 2)


@unittest.skipUnless(sys.platform == "darwin", "macOS FSEvents")
class NativeStream(unittest.TestCase):
    def test_authorization_gap_reconnect_rename_and_loss(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory(dir="/tmp") as tmp:
            stage = Path(tmp).resolve()
            workspace = stage / "测试 项目"
            (workspace / "原目录").mkdir(parents=True)
            # The extension calls the same private batch projection on synthetic
            # drop/overflow flags. Live deliveries come from the real kernel.
            source = (here.parent / "Sources/WorkspaceEvents.swift").read_text()
            (stage / "main.swift").write_text(source + "\n" + (here / "WorkspaceEventsCheck.swift").read_text())
            subprocess.run(["xcrun", "--sdk", "macosx", "swiftc", "-swift-version", "5",
                            "-framework", "CoreServices", "main.swift", "-o", "events"],
                           cwd=stage, check=True, timeout=60)
            subprocess.run(["./events", str(workspace)], cwd=stage, check=True, timeout=15)
