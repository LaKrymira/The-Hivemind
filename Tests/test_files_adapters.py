"""Isolated typed file activity, no provider credentials, conversations or inference."""
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import Mock

from adapters import cage, codex, gravity, gravity_events
from adapters.file_events import file_event, relative_file


class TestFileActivity(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.root = self.base / "项目"
        self.root.mkdir()
        (self.root / "src").mkdir()
        (self.root / "src" / "文 件.py").write_text("PRIVATE_FILE_CONTENT")
        self.events = []

    def files(self):
        return [event for event in self.events if event["type"] == "file"]

    def summary(self):
        return [(e["path"], e["op"], e["phase"]) for e in self.files()]

    def changed(self):
        return [e["path"] for e in self.events if e["type"] == "change"]

    def tearDown(self):
        self.assertNotIn("PRIVATE", str(self.events))
        self.assertNotIn(str(self.base), str(self.events))
        for event in self.files():
            self.assertFalse(set(event) - {"type", "path", "phase", "op", "ref"})

    def test_shared_path_filter_rejects_private_links_directories_and_nonfiles(self):
        (self.root / "outside").symlink_to(self.base)
        (self.root / "inside").symlink_to(self.root / "src")
        (self.root / "link").symlink_to("src/文 件.py")
        for name in (None, {}, "", ".", "../other", "src/../other", str(self.base / "项目二/foo"),
                     "outside/other", "inside/文 件.py", "link", "src", "src/", "x\nfile",
                     ".git/index", ".GIT/config", ".Codex/history", "src/.env.local", "src/id_rsa",
                     "src/key.pem", "secrets.json", ".aws/config", "credentials.json", "token.json",
                     "file:///private/path", "~/.ssh/config", "$HOME/foo", "C:\\temp\\x", "x\0file",
                     "a\u202efile", "src/*.py", "sk-" + "s" * 20):
            with self.subTest(name=name):
                self.assertIsNone(relative_file(self.root, name))
        self.assertIsNone(relative_file(self.root, "x", cwd=str(self.base)))
        self.assertEqual(relative_file(self.root, "文 件.py", cwd=str(self.root / "src")), "src/文 件.py")
        self.assertEqual(relative_file(self.root, "not-yet/created.py"), "not-yet/created.py")
        self.assertNotIn("ref", file_event(self.root, "src/a", "read", "request", "sk-" + "a" * 21))
        self.root.rename(self.base / "moved")
        self.root.symlink_to(self.base / "moved")
        self.assertIsNone(relative_file(self.root, "src/文 件.py"))

    def cage_stream(self):
        stream = cage._Stream(self.root, self.events.append)

        def tool(ref, name, parent="", **args):
            stream.feed(dict(type="assistant", parent_tool_use_id=parent, message=dict(content=[
                dict(type="tool_use", id=ref, name=name, input=dict(args, content="PRIVATE_ARGS"))])))

        def result(ref, parent="", **args):
            stream.feed(dict(type="user", parent_tool_use_id=parent, message=dict(content=[
                dict(type="tool_result", tool_use_id=ref, content="PRIVATE_RESULT", **args)])))

        return tool, result

    def test_cage_matches_typed_requests_to_parent_and_result(self):
        tool, result = self.cage_stream()
        tool("r", "Read", file_path=str(self.root / "src/文 件.py"))
        tool("w", "Write", file_path="out.md")
        tool("x", "Edit", "sub", file_path="src/fail.py")
        tool("n", "NotebookEdit", notebook_path="a.ipynb")
        self.assertFalse(self.changed())
        self.assertTrue(all(e["phase"] == "request" for e in self.files()))
        result("x")  # Parent result does not match a subagent request.
        result("r", is_error=False)
        result("w")
        result("x", "sub", is_error=True)
        result("n")
        result("n")  # No duplicate completion.
        self.assertEqual(self.summary(), [
            ("src/文 件.py", "read", "request"), ("out.md", "write", "request"),
            ("src/fail.py", "edit", "request"), ("a.ipynb", "edit", "request"),
            ("src/文 件.py", "read", "done"), ("out.md", "write", "done"),
            ("src/fail.py", "edit", "failed"), ("a.ipynb", "edit", "done")])
        self.assertEqual(self.changed(), ["out.md", "a.ipynb"])
        self.assertEqual([e["ref"] for e in self.files()], ["r", "w", "x", "n"] * 2)

    def test_cage_no_guesses_no_link_swaps_or_unsolicited_results(self):
        tool, result = self.cage_stream()
        tool("cmd", "Bash", command="PRIVATE_COMMAND", file_path="bogus.py")
        tool("dir", "Grep", path="src")
        tool("outside", "Read", file_path="../unrelated")
        tool("secret", "Write", file_path=".env")
        result("unknown")
        self.assertFalse(self.files())
        self.assertTrue(any(e["type"] == "activity" for e in self.events))
        tool("edit", "MultiEdit", file_path="future/file.py")
        (self.root / "future").symlink_to(self.base)
        result("edit")
        tool("repeat", "Read", file_path="a.py")
        tool("repeat", "Read", file_path="../outside")
        result("repeat")
        self.assertEqual(self.summary(), [("future/file.py", "edit", "request"),
                                          ("a.py", "read", "request")])
        self.assertFalse(self.changed())

    def test_gravity_planner_done_only_means_request_and_keeps_distinct_reads(self):
        calls = [
            dict(name="view_file", args=dict(AbsolutePath=json.dumps(str(self.root / "src/文 件.py")))),
            dict(name="view_file", args=dict(AbsolutePath=str(self.root / "b.md"))),
            dict(name="write_to_file", args=dict(TargetFile="out.txt", CodeContent="PRIVATE_CONTENT")),
            dict(name="multi_replace_file_content", args=dict(TargetFile="c.py", Changes="PRIVATE_DIFF")),
            dict(name="view_file", args=dict(AbsolutePath=str(self.base / "other"))),
            dict(name="run_command", args=dict(CommandLine="PRIVATE_COMMAND", TargetFile="bogus.py")),
            dict(name="edit_file", args=dict(TargetFile=".env.local")),
        ]
        data = json.dumps(dict(step_index=12, type="PLANNER_RESPONSE", status="DONE",
                               thinking="PRIVATE_THOUGHT", tool_calls=calls))
        events = gravity_events.parse_steps(data.encode(), str(self.root), Mock())
        self.assertNotIn("PRIVATE", str(events))
        bridge = gravity.Adapter(str(self.root), {}, self.events.append)
        bridge._progress(events, 13)
        self.assertFalse(self.events)
        bridge._progress(events, 12)
        bridge._progress(events, 12)
        self.assertEqual(self.summary(), [
            ("src/文 件.py", "read", "request"), ("b.md", "read", "request"),
            ("out.txt", "write", "request"), ("c.py", "edit", "request")])
        self.assertEqual(len({e["ref"] for e in self.files()}), 4)
        self.assertEqual(self.changed(), ["out.txt", "c.py"])
        self.assertTrue(all(e["text"] == "请求编辑" for e in self.events if e["type"] == "change"))

    def codex_session(self):
        adapter = codex.Adapter(str(self.root), {}, self.events.append)
        self.addAsyncCleanup(adapter.close)
        adapter._owned = True
        adapter.session = "mine"
        adapter._event("turn/started", dict(threadId="mine", turn=dict(id="turn")))

        def push(method, item=None, **fields):
            adapter._event(method, dict(threadId="mine", turnId="turn", item=item or {}) | fields)

        return push

    def test_codex_patch_requests_deduplicate_and_do_not_prejudge_changes(self):
        push = self.codex_session()
        changes = [
            dict(path="new.py", kind=dict(type="add"), diff="PRIVATE_DIFF"),
            dict(path="gone.py", kind=dict(type="delete")),
            dict(path="src/a.py", kind=dict(type="update", move_path=None)),
            dict(path="old.py", kind=dict(type="update", move_path="moved.py")),
            dict(path="../other", kind=dict(type="update", move_path="inbound.py")),
            dict(path="unsent.py", kind=dict(type="update", move_path="../outbound.py")),
            dict(path=".env", kind=dict(type="add")),
        ]
        item = dict(type="fileChange", changes=changes, id="patch")
        push("item/started", item, threadId="other")
        push("item/started", item, turnId="previous")
        push("item/started", dict(item, moderation={"moderated": True}))
        self.assertFalse(self.files())
        push("item/started", item)
        push("item/fileChange/patchUpdated", itemId="patch", changes=changes)
        self.assertFalse(self.changed())
        push("item/completed", dict(item, status="completed"))
        push("item/completed", dict(item, status="completed"))
        operations = [("new.py", "create"), ("gone.py", "delete"), ("src/a.py", "edit"),
                      ("moved.py", "move")]
        self.assertEqual(self.summary(), [(p, op, phase) for phase in ("request", "done")
                                          for p, op in operations])
        self.assertEqual(self.changed(), [p for p, _ in operations])
        push("item/completed", dict(item, id="decline", status="declined", changes=changes[:1]))
        self.assertEqual(self.summary()[-1], ("new.py", "create", "failed"))
        self.assertEqual(len(self.changed()), 4)
        push("turn/started", turnId="next", turn=dict(id="next"))
        push("item/started", dict(item, changes=changes[:1]), turnId="next")
        self.assertEqual(self.summary()[-1], ("new.py", "create", "request"))

    def test_codex_only_structured_file_reads_are_projected(self):
        push = self.codex_session()
        action = dict(type="read", path="文 件.py", command="PRIVATE_COMMAND")
        item = dict(id="read", type="commandExecution", cwd=str(self.root / "src"),
                    command="PRIVATE_COMMAND", aggregatedOutput="PRIVATE_CONTENT", commandActions=[action])
        push("item/started", item)
        push("item/completed", dict(item, status="completed", exitCode=0))
        push("item/completed", dict(item, id="fail", status="failed", exitCode=1))
        push("item/completed", dict(item, id="multi", status="completed", exitCode=0,
                                    commandActions=[action, dict(type="unknown")]))
        push("item/completed", dict(item, id="shell", commandActions=[]))
        push("item/completed", dict(item, id="unknown", commandActions=[dict(type="search", path="x")]))
        push("item/completed", dict(item, id="other", cwd=str(self.base)))
        push("item/completed", dict(type="imageView", id="image", path="sample.png"))
        self.assertEqual(self.summary(), [
            ("src/文 件.py", "read", "request"), ("src/文 件.py", "read", "done"),
            ("src/文 件.py", "read", "failed"), ("src/文 件.py", "read", "request"),
            ("sample.png", "read", "request")])
        self.assertFalse(self.changed())

    def test_codex_selected_thread_projection_no_unrelated_data(self):
        db = sqlite3.connect(":memory:")
        self.addCleanup(db.close)
        db.execute("CREATE TABLE thread_items (thread_id, turn_id, item_id, item_type, item_json)")
        watch = object.__new__(codex._Watch)
        watch.tid, watch.db = "mine", db
        watch.file_events = codex._FileEvents(str(self.root), self.events.append)

        def insert(ident, kind, thread="mine", **metadata):
            db.execute("INSERT INTO thread_items VALUES (?, 'turn', ?, ?, ?)",
                       (thread, ident, kind, json.dumps(metadata)))
            watch._file_item("turn", ident, kind)

        insert("a", "fileChange", status="failed", changes=[dict(path="a.py", kind=dict(type="add"))])
        insert("b", "fileChange", changes=[dict(path="b.py", kind=dict(type="update"), diff="PRIVATE_DIFF")])
        insert("c", "imageView", path="img.png")
        insert("d", "imageView", thread="other", path="PRIVATE_PATH")
        insert("e", "imageView", moderation={"display": {"mode": "hide"}}, path="PRIVATE_HIDDEN")
        insert("f", "commandExecution", command="PRIVATE_COMMAND", aggregatedOutput="PRIVATE_CONTENT",
               cwd=str(self.root), status="completed", exitCode=0, commandActions=[
                   dict(type="read", command="PRIVATE_COMMAND", path="source.py")])
        insert("g", "imageView", path={"bad": "PRIVATE_PATH"})
        insert("h", "fileChange", changes=[dict(path="x", kind=dict(type="update", move_path=["PRIVATE"]))])
        self.assertEqual(self.summary(), [
            ("a.py", "create", "failed"), ("b.py", "edit", "request"),
            ("img.png", "read", "request"), ("source.py", "read", "done")])
        self.assertEqual(self.changed(), ["b.py"])
        self.assertEqual(next(e for e in self.events if e["type"] == "change")["text"], "请求编辑")


if __name__ == "__main__":
    unittest.main()
