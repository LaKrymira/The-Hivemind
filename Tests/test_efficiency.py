"""Offline event costs. Count publish requests before the 70 ms coalescing window."""
import asyncio
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch

from common import Store, stamp
import project
from studio import Studio
from usage import merge


class EventCosts(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = base / "workspace"
        self.root.mkdir()
        self.packets = []
        self.modules = {p: SimpleNamespace(refresh=AsyncMock(), discover=AsyncMock(
            return_value=dict(available=True, models=[], actions=[], sessions=[])))
            for p in ("codex", "gravity", "cage")}
        self.app = app = Studio(self.packets.append, Store(base / "studio"), self.modules)
        self.addAsyncCleanup(app.close)
        app.state["path"] = str(self.root)
        app.providers = {p: dict(available=True) for p in self.modules}
        app.checked = dict.fromkeys(self.modules, stamp())
        app.changes = project.Changes(app.root, lambda: app.changed(False), app.refresh_cage)

    async def test_foreground_preserves_stream_and_independent_update_delivery(self):
        app = self.app
        app.updates.reader = AsyncMock(return_value=("2.0.0", ""))
        app.updates.start("1.0.0")
        ident = app.bees[0]["id"]
        app.live(ident).update(status="running", turn="turn")
        app.event(ident, dict(type="delta", text=""))
        self.assertIsNone(app.stream_handle)
        app.event(ident, dict(type="delta", text="hello"))
        await app.command("activated", dict(root=app.root))
        self.assertIsNone(app.snapshot_handle)
        self.assertEqual(app.stream_ids, {ident})
        await app.updates.task
        self.assertEqual([p["appUpdate"]["status"] for p in self.packets if p["type"] == "appUpdate"],
                         ["checking", "available"])
        self.assertFalse(app.background)
        self.assertIsNone(app.save_handle)
        app.checked["codex"] = 0
        await app.command("activated", dict(root=app.root))
        await asyncio.gather(*app.background)
        self.modules["codex"].discover.assert_awaited_once_with(app.root)

    async def test_snapshot_supersedes_stream_timer_without_discarding_the_live_tail(self):
        app = self.app
        ident = app.bees[0]["id"]
        app.live(ident).update(status="running", turn="turn")
        app.event(ident, dict(type="delta", text="one"))
        pending = app.stream_handle
        app.changed(False)
        app.event(ident, dict(type="delta", text="two"))
        self.assertTrue(pending.cancelled())
        self.assertIsNone(app.stream_handle)
        app.flush()
        self.assertEqual([p["type"] for p in self.packets], ["state"])
        self.assertEqual(self.packets[0]["bees"][0]["stream"], "onetwo")

    async def test_replayed_binding_and_usage_schedule_no_write_or_snapshot(self):
        app = self.app
        bee = app.bees[0]
        ident = bee["id"]
        session = dict(type="session", id="bound")
        sample = dict(type="usage", total=21, context=12, sampleAt=8000)
        app.event(ident, session)
        app.event(ident, sample)
        self.assertIsNotNone(app.save_handle)
        app.save()
        app.flush()
        with patch.object(app, "track") as track:
            app.event(ident, session)
            track.assert_called_once_with(bee)
        app.event(ident, sample)
        app.event(ident, sample | dict(total=1, sampleAt=7999))
        app.event(ident, dict(type="usage", total=-1, context=True))
        self.assertIsNone(app.save_handle)
        self.assertIsNone(app.snapshot_handle)
        app.event(ident, sample | dict(window=100))
        self.assertEqual(bee["usage"]["window"], 100)
        self.assertIsNotNone(app.save_handle)
        app.save()
        app.flush()
        app.event(ident, dict(type="usage", sampleAt=1, total=3, limits=[dict(name="5h", percent=30)]))
        self.assertEqual(bee["usage"]["total"], 21)
        self.assertEqual(app.state["reports"]["codex"]["limits"][0]["percent"], 30)
        self.assertIsNotNone(app.save_handle)

    def test_same_timestamp_can_change_context_or_start_another_temporary_turn(self):
        bee = dict(usage=dict(total=12))
        event = dict(total=5, context=4, scope="session")
        self.assertTrue(merge(bee, event, "t1", sampled=8, temporary=True))
        self.assertFalse(merge(bee, event, "t1", sampled=8, temporary=True))
        self.assertTrue(merge(bee, event, "t1", sampled=9, temporary=True))
        self.assertEqual(bee["shortUsage"]["contextAt"], 9)
        self.assertTrue(merge(bee, event, "t2", sampled=9, temporary=True))
        self.assertEqual(bee["shortUsage"]["total"], 10)
        self.assertEqual(bee["usage"], dict(total=12))

    async def test_event_then_unchanged_checks_only_publish_once_and_alert_transitions_survive(self):
        app = self.app
        cage = self.modules["cage"].refresh
        cage.side_effect = [None, OSError(), OSError(), None]
        with patch.object(app, "changed") as changed, patch("project.status", return_value=None) as status, \
                patch.object(app, "source_enabled", return_value=True):
            for count, alert in [(1, False), (2, True), (1, True), (2, False)]:
                changed.reset_mock()
                await app.command("files", dict(root=app.root, items=[dict(path="edited.txt")]))
                await app.changes.task
                self.assertEqual(changed.call_count, count)
                self.assertTrue(all(c.args == (False,) for c in changed.call_args_list))
                self.assertEqual(bool(app.file_alert), alert)
            self.assertEqual((status.call_count, cage.await_count), (4, 4))

    async def test_wake_reconciles_known_paths_and_publishes_git_changes_only(self):
        app = self.app
        file = self.root / "past.txt"
        file.write_text("initial")
        app.changes.restore([dict(id="old", changes=[file.name])])
        states = [None, None, {}, {"b":"M", "a":"A"}, {"a":"A", "b":"M"}, {"a":"A", "b":"M"}]
        with patch.object(app, "changed") as changed, patch.object(app, "refresh_status"), \
                patch("project.status", side_effect=states) as status, \
                patch.object(app.changes, "files", side_effect=AssertionError("materialized rows for stat")):
            for i, count in enumerate([0, 1, 1, 1, 1, 0]):
                if i == 1:
                    file.write_text("different length")
                changed.reset_mock()
                await app.command("activated", dict(root=app.root, wake=True))
                await app.changes.task
                self.assertEqual(changed.call_count, count)
            self.assertEqual(status.call_count, len(states))
        self.assertEqual([r["path"] for r in app.changes.files()], ["past.txt", "a", "b"])
        self.assertEqual(app.changes.files()[0]["kind"], "修改")

    def test_only_visible_paths_are_materialized_in_live_git_history_order(self):
        changes = self.app.changes
        changes.restore([dict(id="old", changes=["last", "past", "git", "live"])])
        changes.git = {"live": "M", "git": "A"}
        changes.note("live", "修改")
        for i in range(317):
            changes.note(f"edit-{i}", "修改")
        rows = changes.files()
        self.assertEqual(len(rows), 320)
        self.assertEqual(rows[0]["path"], "edit-316")
        self.assertEqual([(r["path"], r["git"]) for r in rows[-3:]],
                         [("live", "M"), ("git", "A"), ("past", "")])
        self.assertTrue(rows[-1]["historical"])
