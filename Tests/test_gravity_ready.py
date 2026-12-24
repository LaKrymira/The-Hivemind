"""Real macOS notifications with isolated project markers and ping-only servers."""
import asyncio
import json
from pathlib import Path
import select
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from adapters import gravity, gravity_sidecar as sc
from common import Store
from studio import Studio


def save(path, data):
    path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    path.write_text(json.dumps(data))


@unittest.skipUnless(hasattr(select, "kqueue"), "macOS vnode notifications")
class GravityReady(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))).resolve()
        self.paths = sc.Paths(base)
        self.root = str(base / "project")
        Path(self.root).mkdir()
        self.project = str(uuid.uuid4())
        self.path = self.paths.socket(self.root)
        self.marker = self.paths.directory(self.root) / "swarm-binding.json"
        self.paths.agentapi.parent.mkdir(parents=True)
        self.paths.agentapi.touch()
        save(self.paths.config / "projects" / (self.project + ".json"),
             dict(id=self.project, projectResources=dict(resources=[dict(folderUri=Path(self.root).as_uri())])))
        self.bind_fixture()
        self.enterContext(patch.object(gravity, "Paths", return_value=self.paths))
        self.quota = self.enterContext(patch.object(gravity, "refresh_usage", return_value={}))
        self.probe = gravity.discover
        self.discover = self.enterContext(patch.object(gravity, "discover", wraps=self.probe))
        files = self.enterContext(patch("studio.Changes")).return_value
        files.files.return_value = []
        files.alert = ""
        files.close = AsyncMock()
        other = SimpleNamespace(discover=AsyncMock(return_value=dict(available=False)))
        self.states = asyncio.Queue()
        self.calls = []
        self.app = Studio(self.receive, Store(base / "studio"), dict(gravity=gravity, codex=other, cage=other))
        self.app.preferences["supervisorOnly"] = False  # exercise opt-in direct member conversations
        self.addAsyncCleanup(self.close)

    def bind_fixture(self, legacy=False):
        key = sc.key_for(self.root)
        name = ("codex-monitor-" if legacy else "swarm-gravity-") + key
        marker = self.paths.state(True) / (key + ".binding.json") if legacy else self.marker
        save(marker, dict(workspace=self.root, project_id=self.project, sidecar=name))
        save(self.paths.config / "config.json", dict(sidecars={name: dict(enabled=True, projectId=self.project)}))

    def receive(self, data):
        if data["type"] == "state":
            self.states.put_nowait((data["root"], data["providers"].get("gravity", {}).copy()))

    async def state(self, available):
        async with asyncio.timeout(3):
            while True:
                root, data = await self.states.get()
                if root == self.app.root and not data.get("loading") and data.get("available") is available:
                    return data

    async def close(self):
        if not self.app.closed:
            await self.app.close()

    async def server(self, legacy=False, project=None):
        path = self.paths.socket(self.root, legacy)
        path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)

        async def handle(reader, writer):
            self.calls.append(json.loads(await reader.readline()))
            writer.write(json.dumps(dict(online=True, project_id=project or self.project, followup_as_user=True,
                                         model_selection=not legacy)).encode() + b"\n")
            await writer.drain()
            writer.close()
            await writer.wait_closed()

        server = await asyncio.start_unix_server(handle, path=str(path))
        path.chmod(0o600)

        async def stop():
            server.close()
            await server.wait_closed()
            path.unlink(missing_ok=True)
        self.addAsyncCleanup(stop)
        return stop

    async def test_missing_directory_unrelated_events_start_and_stop(self):
        await self.app.open(self.root)
        offline = await self.state(False)
        self.assertTrue(offline["bound"])
        self.assertFalse(self.path.parent.exists())
        self.path.parent.mkdir(mode=0o700, parents=True)
        (self.path.parent / "other-project.sock").touch()
        await asyncio.sleep(.18)
        self.assertEqual(self.discover.await_count, 1)
        stop = await self.server()
        online = await self.state(True)
        self.assertGreater(len(online["models"]), 1)
        self.assertEqual([item["id"] for item in online["actions"]], ["unbind"])
        (self.path.parent / "receipts.sqlite3").touch()
        await asyncio.sleep(.18)
        self.assertEqual(self.calls, [dict(op="ping", project_id=self.project)])
        await stop()
        await self.state(False)
        self.assertEqual(self.discover.await_count, 3)
        self.assertEqual(self.quota.await_count, 1)

    async def test_workspace_switch_and_close_drop_watches(self):
        await self.app.open(self.root)
        await self.state(False)
        old = self.app.gravity_watch
        other = self.paths.home / "other"
        other.mkdir()
        await self.app.open(str(other))
        self.assertFalse((await self.state(False))["bound"])
        self.assertTrue(old.queue.closed)
        self.assertFalse(old.handles)
        self.assertIsNone(self.app.gravity_watch)
        stop = await self.server()
        await asyncio.sleep(.15)
        self.assertEqual(self.discover.await_count, 2)
        await self.app.open(self.root)
        await self.state(True)
        current = self.app.gravity_watch
        await self.app.close()
        self.assertTrue(current.queue.closed)
        self.assertFalse(current.handles)
        await stop()
        await asyncio.sleep(.15)
        self.assertEqual(self.discover.await_count, 3)

    async def test_event_during_discovery_is_not_lost(self):
        started, resume = asyncio.Event(), asyncio.Event()

        async def hold(*args, **kwargs):
            result = await self.probe(*args, **kwargs)
            started.set()
            await resume.wait()
            return result

        self.discover.side_effect = hold
        await self.app.open(self.root)
        await asyncio.wait_for(started.wait(), 2)
        await self.server()
        await asyncio.sleep(.18)
        resume.set()
        await self.state(True)
        self.assertEqual(self.discover.await_count, 2)
        self.assertEqual(self.quota.await_count, 1)

    async def test_configure_starts_and_releases_watch(self):
        self.marker.unlink()
        await self.app.open(self.root)
        self.assertFalse((await self.state(False))["bound"])
        self.assertIsNone(self.app.gravity_watch)

        async def configure(root, action):
            self.assertEqual(root, self.root)
            if action == "bind":
                self.bind_fixture()
            else:
                self.marker.unlink()
            return action

        with patch.object(gravity, "configure", configure):
            await self.app.configure("gravity", "bind")
            self.assertTrue(self.app.providers["gravity"]["bound"])
            await self.server()
            await self.state(True)
            watch = self.app.gravity_watch
            await self.app.configure("gravity", "unbind")
            self.assertTrue(watch.queue.closed)
            self.assertIsNone(self.app.gravity_watch)
            self.assertFalse(self.app.providers["gravity"]["available"])

    async def test_socket_replacement_checks_the_project_again(self):
        self.enterContext(patch.object(gravity, "sessions", side_effect=lambda *_: [dict(project=self.project)]))
        await self.server()
        await self.app.open(self.root)
        self.assertEqual((await self.state(True))["sessions"][0]["mode"], "双向")
        self.path.unlink()
        await self.server(project=str(uuid.uuid4()))
        self.assertEqual((await self.state(False))["sessions"][0]["mode"], "仅观察")
        self.path.unlink()
        await self.server()
        self.assertEqual((await self.state(True))["sessions"][0]["mode"], "双向")
        self.assertEqual(self.quota.await_count, 1)

    async def test_monitor_socket_only(self):
        self.marker.unlink()
        self.bind_fixture(legacy=True)
        await self.app.open(self.root)
        info = await self.state(False)
        self.assertTrue(info["monitorBound"])
        self.assertFalse(info["bound"])
        stop = await self.server(legacy=True)
        self.assertEqual(len((await self.state(True))["models"]), 1)
        await stop()
        await self.state(False)
        self.assertEqual(self.quota.await_count, 1)

    async def test_process_exit_with_abandoned_socket(self):
        await self.app.open(self.root)
        await self.state(False)
        self.path.parent.mkdir(mode=0o700, parents=True)
        script = """
import json, os, socket, sys
server = socket.socket(socket.AF_UNIX)
server.bind(sys.argv[1])
os.chmod(sys.argv[1], 0o600)
server.listen()
conn, _ = server.accept()
assert json.loads(conn.recv(4096)) == dict(op='ping', project_id=sys.argv[2])
conn.sendall(json.dumps(dict(online=True, project_id=sys.argv[2])).encode() + b'\\n')
conn.close()
sys.stdin.read(1)
"""
        child = await asyncio.create_subprocess_exec(sys.executable, "-I", "-B", "-c", script,
                                                     str(self.path), self.project, stdin=asyncio.subprocess.PIPE)
        try:
            await self.state(True)
            child.stdin.close()
            self.assertEqual(await asyncio.wait_for(child.wait(), 2), 0)
            self.assertTrue(self.path.is_socket())
            await self.state(False)
        finally:
            if child.returncode is None:
                child.kill()
                await child.wait()
