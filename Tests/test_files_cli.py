"""One real Codex app-server and a separately bound observer in a disposable project.

The inherited fixture setup checks a fresh CODEX_HOME and a loopback-only provider
before dispatch. No live model, existing thread, project or credentials are used.
"""
import asyncio
import json
from pathlib import Path
import select
import unittest
from unittest.mock import patch

from adapters import codex
if __package__:
    from . import test_codex as fixtures
else:  # unittest discover -s Tests
    import test_codex as fixtures


def _read(tag, path):
    return dict(type="function_call", name="exec_command", id="fc_" + tag, call_id="call_" + tag,
                arguments=json.dumps(dict(cmd="cat " + path)))


def _patch(tag, body):
    return dict(type="custom_tool_call", name="apply_patch", id="ct_" + tag, call_id="call_" + tag,
                input="*** Begin Patch\n" + body + "\n*** End Patch\n")


_STEPS = [
    _read("read", "source.txt"),
    _patch("create", "*** Add File: created.txt\n+offline"),
    _patch("edit", "*** Update File: created.txt\n@@\n-offline\n+revised"),
    _patch("move", "*** Update File: created.txt\n*** Move to: renamed.txt\n@@\n-revised\n+published"),
    _patch("delete", "*** Delete File: renamed.txt"),
    _read("missing", "missing.txt"),
    dict(type="message", role="assistant", id="msg_1", phase="final_answer",
         content=[dict(type="output_text", text="OK")]),
]


async def _respond(server, reader, writer):
    """Fixed local Responses stream. The input is discarded without decoding."""
    server.writers.add(writer)
    try:
        headers = (await reader.readuntil(b"\r\n\r\n")).decode()
        size = next(int(h.split(":", 1)[1]) for h in headers.splitlines()
                    if h.lower().startswith("content-length:"))
        await reader.readexactly(size)
        server.requests.append({name: (server.project / name).read_text().strip()
                                for name in ("created.txt", "renamed.txt")
                                if (server.project / name).is_file()})
        n = len(server.requests)
        server.started.put_nowait(n)
        await server.release.wait()
        item = _STEPS[min(n, len(_STEPS)) - 1]

        def push(kind, **fields):
            writer.write(("data: " + json.dumps(dict(type=kind, **fields)) + "\n\n").encode())

        writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n\r\n")
        push("response.created", response={"id": f"resp_{n}"})
        push("response.output_item.added", item=item)
        push("response.output_item.done", item=item)
        push("response.completed", response={"id": f"resp_{n}", "status": "completed"})
        await writer.drain()
    finally:
        writer.close()
        server.writers.discard(writer)


@unittest.skipUnless(hasattr(select, "kqueue"), "Desktop subscription requires macOS")
class TestFileCLI(unittest.IsolatedAsyncioTestCase):
    # Reuse the guarded, temporary account fixture without inheriting its tests.
    make = fixtures.LocalCLI.make
    launch = fixtures.LocalCLI.launch
    asyncTearDown = fixtures.LocalCLI.asyncTearDown

    async def asyncSetUp(self):
        self.enterContext(patch.object(fixtures.FakeResponses, "handle", _respond))
        await fixtures.LocalCLI.asyncSetUp(self)
        self.server.project = Path(self.root)

    async def test_notifications_and_desktop_projection_follow_real_file_tools(self):
        (self.server.project / "source.txt").write_text("PRIVATE_CONTENT")
        owner = self.make(role="worker", write=True)
        self.server.release.clear()
        run = self.launch(owner.run("local fixture"))
        self.assertEqual(await asyncio.wait_for(self.server.started.get(), 6), 1)
        passive = []
        ready, done = asyncio.Event(), asyncio.Event()

        def observe(event):
            passive.append(event)
            if event["type"] == "status" and "已订阅" in event.get("text", ""):
                ready.set()
            if event["type"] == "incoming":
                done.set()

        listener = codex.Adapter(self.root, {"session": owner.session}, observe)
        self.addAsyncCleanup(listener.close)
        self.launch(listener.observe())
        await asyncio.wait_for(ready.wait(), 6)
        self.server.release.set()
        # Observe progress at each real sandboxed file operation. The OS may
        # spend several seconds starting a sandbox even on this local fixture.
        for number in range(2, len(_STEPS) + 1):
            self.assertEqual(await asyncio.wait_for(self.server.started.get(), 15), number)
        self.assertEqual(await asyncio.wait_for(run, 10), "OK")
        await asyncio.wait_for(done.wait(), 6)
        self.assertEqual(self.server.requests, [
            {}, {}, {"created.txt": "offline"}, {"created.txt": "revised"},
            {"renamed.txt": "published"}, {}, {},
        ])
        expected = [
            ("call_read", "source.txt", "read", "done"),
            ("call_create", "created.txt", "create", "done"),
            ("call_edit", "created.txt", "edit", "done"),
            ("call_move", "renamed.txt", "move", "done"),
            ("call_delete", "renamed.txt", "delete", "done"),
            ("call_missing", "missing.txt", "read", "failed"),
        ]
        for events in (self.events, passive):
            # A WAL commit may already include the terminal state on first sight.
            files = [(e["ref"], e["path"], e["op"], e["phase"]) for e in events if e["type"] == "file"]
            self.assertEqual([row for row in files if row[-1] != "request"], expected)
            if events is self.events:
                self.assertEqual(files, [(*row[:3], phase) for row in expected
                                         for phase in ("request", row[3])])
            for private in ("PRIVATE_CONTENT", "cat source.txt", "Begin Patch", "published"):
                self.assertNotIn(private, str(events))


if __name__ == "__main__":
    unittest.main()
