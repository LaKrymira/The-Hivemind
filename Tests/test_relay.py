"""Exercise the local relay with an isolated Studio, real UNIX streams and no models."""
import asyncio
from contextlib import suppress
import json
from pathlib import Path
import socket
import tempfile
import unittest

from common import Store, digest
from studio import Studio


class TestRelay(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name).resolve()
        project = root / "project"
        project.mkdir()
        self.outputs = []
        self.app = Studio(self.outputs.append, store=Store(root / "store"))
        self.app.preferences["supervisorOnly"] = False  # exercise opt-in direct member conversations
        self.addAsyncCleanup(self.app.close)
        self.app.state = self.app.store.load(str(project))
        self.relay = self.app.relay
        self.ident = self.add_peer("测试接收者", "fixture")
        self.listening = asyncio.Event()
        self.disconnected = asyncio.Event()
        self.requested = asyncio.Event()
        self.approval = asyncio.Event()
        changed = self.app.changed

        def observe(save=True):
            changed(save)
            if self.ident in self.relay.receiving:
                self.listening.set()
            elif self.listening.is_set():
                self.disconnected.set()
            if self.relay.pending:
                self.requested.set()
            if self.app.pending:
                self.approval.set()

        self.app.changed = observe
        await self.relay.start()

    def add_peer(self, name, key):
        ident = self.app.add_peer(name, "cli")
        self.app.state["peers"][ident] = dict(hash=digest(key), queue=[], client="cli")
        return ident

    def request(self, op, **extra):
        return dict(op=op, workspace=self.app.root, key="fixture") | extra

    async def connect(self, op=None, **extra):
        reader, writer = await asyncio.open_unix_connection(str(self.relay.path))

        async def release():
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()

        self.addAsyncCleanup(release)
        if op:
            writer.write((json.dumps(self.request(op, **extra)) + "\n").encode())
            await writer.drain()
        return reader, writer

    async def receive(self, after=""):
        return (await self.relay.handle(self.request("receive", timeout=0, after=after)))["messages"]

    def send_note(self, text):
        return self.app.route("user", self.ident, text)["id"]

    async def ask(self, source="flow"):
        self.requested.clear()
        task = asyncio.create_task(self.relay.ask(self.ident, "待处理", source))
        await asyncio.wait_for(self.requested.wait(), 1)
        return task, next(iter(self.relay.pending))[1]

    async def test_close_interrupts_receive_approval_and_unfinished_request(self):
        idle, _ = await self.connect()
        stream, _ = await self.connect("receive", timeout=900)
        await asyncio.wait_for(self.listening.wait(), 1)
        join, _ = await self.connect("join", client="cli", name="临时申请")
        await asyncio.wait_for(self.approval.wait(), 1)
        await asyncio.wait_for(self.relay.close(), 1)
        for reader in (idle, stream, join):
            self.assertEqual(await asyncio.wait_for(reader.read(), 1), b"")
        self.assertFalse(self.app.pending)
        self.assertFalse(self.relay.connections)
        self.assertFalse(self.relay.receiving)
        self.assertFalse(self.relay.path.exists())
        self.assertFalse(self.app.snapshot()["relay"])
        await self.relay.close()  # Idempotent close followed by a real rebind.
        await self.relay.start()
        stream, _ = await self.connect("roster")
        self.assertEqual(json.loads(await asyncio.wait_for(stream.readline(), 1))["id"], self.ident)

    async def test_receive_pushes_listening_and_releases_slot_on_disconnect(self):
        _, writer = await self.connect("receive", timeout=900)
        await asyncio.wait_for(self.listening.wait(), 1)
        self.assertTrue(self.app.snapshot()["bees"][-1]["listening"])
        with self.assertRaisesRegex(ValueError, "正在接收"):
            await self.receive()
        writer.close()
        await asyncio.wait_for(self.disconnected.wait(), 1)
        self.assertFalse(self.app.snapshot()["bees"][-1]["listening"])
        self.listening.clear()
        reader, _ = await self.connect("receive", timeout=900)
        await asyncio.wait_for(self.listening.wait(), 1)
        self.send_note("新消息")
        response = json.loads(await asyncio.wait_for(reader.readline(), 1))
        self.assertEqual(response["messages"][0]["text"], "新消息")
        self.assertEqual(await self.receive(), [])

    async def test_close_while_client_stops_reading(self):
        await self.relay.close()
        client_handler = self.relay._client
        blocked = asyncio.Event()

        async def small_buffer(reader, writer):
            sock = writer.get_extra_info("socket")
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_SNDBUF, 1024)
            write = writer.write

            def observe(data):
                write(data)
                if writer.transport.get_write_buffer_size() > 0:
                    blocked.set()

            writer.write = observe
            await client_handler(reader, writer)

        self.relay._client = small_buffer
        await self.relay.start()
        for _ in range(3):
            self.send_note("🐝" * 3500)
        # No StreamReader on the client side. Leave the entire reply unread.
        loop = asyncio.get_running_loop()
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as client:
            client.setsockopt(socket.SOL_SOCKET, socket.SO_RCVBUF, 1024)
            client.setblocking(False)
            await loop.sock_connect(client, str(self.relay.path))
            payload = json.dumps(self.request("receive", timeout=900)) + "\n"
            await loop.sock_sendall(client, payload.encode())
            await asyncio.wait_for(blocked.wait(), 1)
            await asyncio.wait_for(self.relay.close(), 1)
            self.assertFalse(self.relay.connections)

    async def test_cancel_unread_withdraws_only_owned_task(self):
        first = self.send_note("保留")
        task, ident = await self.ask()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.assertFalse(self.relay.pending)
        self.assertEqual([m["id"] for m in await self.receive()], [first])
        self.assertEqual(await self.receive(after=first), [])
        with self.assertRaises(ValueError):
            await self.relay.handle(self.request("send", to="flow", text="迟到", replyTo=ident))
        self.assertFalse(self.app.jobs)

    async def test_stop_cancels_live_peer_stage_and_next_run_starts_clean(self):
        king = self.app.member(self.ident)
        king.update(role="king", enabled=True)
        self.app.state["bees"] = [king]
        self.app.validate(self.app.bees)
        await self.app.submit("取消此任务", "flow")
        await asyncio.wait_for(self.requested.wait(), 1)
        old = next(iter(self.relay.pending))[1]
        await asyncio.wait_for(self.app.stop(), 1)
        self.assertEqual(self.app.state["runs"][0]["status"], "stopped")
        self.assertFalse(self.relay.pending)
        self.assertEqual(await self.receive(), [])
        self.requested.clear()
        await self.app.submit("新的任务", "flow")
        await asyncio.wait_for(self.requested.wait(), 1)
        task, = await self.receive()
        self.assertNotEqual(task["id"], old)
        with self.assertRaises(ValueError):
            await self.relay.handle(self.request("send", to="flow", text="旧回复", replyTo=old))
        await self.relay.handle(self.request("send", to="flow", text="新回复", replyTo=task["id"]))
        await asyncio.wait_for(asyncio.gather(*self.app.jobs), 1)
        self.assertEqual(self.app.state["runs"][0]["status"], "done")
        self.assertEqual(self.app.state["runs"][0]["summary"], "新回复")

    async def test_cancel_read_keeps_cursor_and_rejects_late_peer_reply(self):
        source = self.add_peer("上游", "other")
        first = self.send_note("之前")
        task, ident = await self.ask(source)
        self.assertEqual([m["id"] for m in await self.receive()], [first, ident])
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        last = self.send_note("之后")
        self.assertEqual([m["id"] for m in await self.receive(after=first)], [last])
        self.assertEqual([m["id"] for m in await self.receive(after=ident)], [last])
        with self.assertRaisesRegex(ValueError, "已撤销"):
            await self.relay.handle(self.request("send", to=source, text="迟到", replyTo=ident))
        self.assertFalse(self.app.state["peers"][source]["queue"])

    async def test_reply_is_exactly_once_even_after_queue_compaction(self):
        task, ident = await self.ask()
        request, = await self.receive()
        self.assertEqual(set(request), {"id", "from", "name", "text", "replyTo"})
        for index in range(121):
            self.send_note(str(index))
            await self.receive()
        response = self.request("send", to="flow", text="完成", replyTo=ident)
        self.assertEqual((await self.relay.handle(response))["status"], "已回复")
        with self.assertRaisesRegex(ValueError, "已回复"):
            await self.relay.handle(response)
        self.assertEqual(await asyncio.wait_for(task, 1), "完成")
        with self.assertRaisesRegex(ValueError, "已回复"):
            await self.relay.handle(response)
        self.assertEqual(sum(m["replyTo"] == ident for m in self.app.state["messages"]), 1)
        self.assertFalse(self.relay.pending)

    async def test_reset_retracts_before_save_and_invalidates_old_waiters(self):
        task, _ = await self.ask()
        self.relay.reset()
        self.assertFalse(self.app.state["peers"][self.ident]["queue"])
        with self.assertRaises(asyncio.CancelledError):
            await task
        prior = asyncio.create_task(self.relay.handle(self.request("receive", timeout=900)))
        await asyncio.wait_for(self.listening.wait(), 1)
        self.relay.reset()
        self.listening.clear()
        current = asyncio.create_task(self.relay.handle(self.request("receive", timeout=900)))
        await asyncio.wait_for(self.listening.wait(), 1)
        with self.assertRaisesRegex(ValueError, "已切换"):
            await asyncio.wait_for(prior, 1)
        self.assertIn(self.ident, self.relay.receiving)
        ident = self.send_note("只给新连接")
        self.assertEqual((await asyncio.wait_for(current, 1))["messages"][0]["id"], ident)

    async def test_abandoned_task_not_delivered_after_restart(self):
        task, _ = await self.ask()
        normal = self.send_note("普通消息")
        self.app.save()  # Snapshot with an in-flight task, simulating process loss.
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        self.app.state = self.app.store.load(self.app.root)
        self.assertEqual([m["id"] for m in await self.receive()], [normal])
        self.assertEqual(self.app.snapshot()["bees"][-1]["unread"], 0)

    async def test_revoking_peer_wakes_receive_and_fails_work(self):
        waiting = asyncio.create_task(self.relay.handle(self.request("receive", timeout=900)))
        await asyncio.wait_for(self.listening.wait(), 1)
        self.relay.revoke(self.ident)
        with self.assertRaisesRegex(ValueError, "撤销"):
            await asyncio.wait_for(waiting, 1)
        self.assertNotIn(self.ident, self.relay.signal)
        self.assertFalse(self.relay.receiving)
        self.ident = self.add_peer("第二位", "fixture")
        task, _ = await self.ask()
        self.relay.revoke(self.ident)
        with self.assertRaisesRegex(ValueError, "离开"):
            await asyncio.wait_for(task, 1)
        self.assertFalse(self.relay.pending)

    async def test_pairing_capacity_rechecked_after_approval(self):
        for index in range(10):
            self.add_peer(str(index), "fixture-" + str(index))
        pending = asyncio.create_task(self.relay.handle(self.request("join", client="cli", name="候选")))
        await asyncio.wait_for(self.approval.wait(), 1)
        self.add_peer("最后席位", "last")
        self.app.resolve(next(iter(self.app.pending)), True)
        with self.assertRaisesRegex(ValueError, "已达 12"):
            await asyncio.wait_for(pending, 1)
        self.assertEqual(len(self.app.state["peers"]), 12)


if __name__ == "__main__":
    unittest.main()
