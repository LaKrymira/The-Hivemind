"""Offline stdio smoke test for the source tree and a Windows portable bundle.

Run with a normal unittest interpreter. HIVE_TEST_PYTHON and HIVE_TEST_ENTRY
may point to the extracted Python executable and Engine/main.py respectively.
Only a disposable project and a synthetic IPv4 loopback endpoint are used.
"""
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest


ENTRY = Path(__file__).resolve().parents[1] / "Engine" / "main.py"
MODEL = "offline-fixture"
QUESTION = "请回复一条测试消息"
ANSWER = "已收到离线测试消息。"


class LocalReply(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass

    def reply(self, payload):
        body = json.dumps(payload, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path != "/v1/models":
            return self.send_error(404)
        self.reply({"data": [{"id": MODEL}]})

    def do_POST(self):
        if self.path != "/v1/chat/completions" or self.headers.get("Authorization"):
            return self.send_error(400)
        data = self.rfile.read(int(self.headers["Content-Length"]))
        self.server.calls.append(json.loads(data.decode("utf-8")))
        self.reply({"choices": [{"message": {"role": "assistant", "content": ANSWER}}],
                    "usage": {"prompt_tokens": 12, "completion_tokens": 5, "total_tokens": 17}})


class Engine:
    def __init__(self, proc):
        self.proc = proc
        self.lines = queue.Queue(maxsize=256)
        self.reader = threading.Thread(target=self.read, daemon=True)
        self.reader.start()

    def read(self):
        for line in self.proc.stdout:
            self.lines.put(line, timeout=5)
        self.lines.put(b"", timeout=5)

    def send(self, action, **fields):
        raw = json.dumps(dict(action=action, **fields), ensure_ascii=False)
        self.proc.stdin.write(raw.encode("utf-8") + b"\n")
        self.proc.stdin.flush()

    def wait(self, kind, predicate=lambda msg: True):
        deadline = time.monotonic() + 15
        while True:
            remaining = deadline - time.monotonic()
            try:
                if remaining <= 0:
                    raise queue.Empty
                line = self.lines.get(timeout=remaining)
            except queue.Empty:
                raise AssertionError(f"Timed out waiting for {kind}") from None
            if not line:
                raise AssertionError(f"Engine stopped before returning {kind}")
            msg = json.loads(line.decode("utf-8"))
            if msg["type"] == kind and predicate(msg):
                return msg
            if msg["type"] == "fatal" or msg["type"] == "notice" and msg.get("error"):
                raise AssertionError(msg.get("text", "Engine error"))


@contextmanager
def engine(home):
    # Deliberately exclude parent credentials, proxies, client paths and profiles.
    profile = home.parent / "profile"
    profile.mkdir(exist_ok=True)
    env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
    env.update({k: str(profile) for k in ("HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                                           "TEMP", "TMP", "TMPDIR")})
    env["SWARM_STUDIO_HOME"] = str(home)
    # Resolve bundle-relative paths before moving the child into its empty profile.
    executable = os.environ.get("HIVE_TEST_PYTHON", sys.executable)
    if os.path.dirname(executable):
        executable = os.path.abspath(executable)
    entry = os.path.abspath(os.environ.get("HIVE_TEST_ENTRY", str(ENTRY)))
    args = [executable, "-I", "-B", "-u", "-X", "utf8", entry]
    with tempfile.TemporaryFile() as errors, subprocess.Popen(
            args, cwd=profile, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=errors) as proc:
        client = Engine(proc)
        try:
            client.wait("engine", lambda p: p["ready"])
            yield client
            client.send("shutdown")
            if proc.wait(timeout=10) != 0:
                raise AssertionError("Engine shutdown failed")
            client.reader.join(timeout=3)
            if client.reader.is_alive():
                raise AssertionError("Engine stdout did not close")
            errors.seek(0)
            if errors.read(1):
                raise AssertionError("Engine emitted diagnostics on stderr")
        finally:
            if proc.poll() is None:
                proc.kill()
                proc.wait(timeout=5)
            client.reader.join(timeout=3)


class PortableEngineTest(unittest.TestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.home = self.base / "应用 数据"

    @unittest.skipUnless(os.name == "nt", "Windows-only provider policy")
    def test_windows_rejects_cage(self):
        with engine(self.home) as cli:
            cli.send("setSources", sources=["cage"])
            rejection = cli.wait("sourcesResult")
            self.assertFalse(rejection["ok"])
            self.assertIn("Windows", rejection["detail"])
            cli.send("ready")
            state = cli.wait("state")
            self.assertTrue(state["preferences"]["needsSetup"])
            self.assertFalse(state["relay"] or state["providers"] or state["bees"])

    def test_offline_workspace_lifecycle(self):
        server = self.enterContext(ThreadingHTTPServer(("127.0.0.1", 0), LocalReply))
        server.calls = []
        thread = threading.Thread(target=server.serve_forever, args=(.05,), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 3)
        self.addCleanup(server.shutdown)
        settings = dict(enabled=True, baseURL=f"http://127.0.0.1:{server.server_port}/v1",
                        model=MODEL, context=8192)
        first, other = self.base / "工作间 一", self.base / "工作间 二"
        first.mkdir()
        other.mkdir()
        with engine(self.home) as cli:
            cli.send("ready")
            initial = cli.wait("state")
            self.assertTrue(initial["preferences"]["needsSetup"])
            self.assertFalse(initial["root"] or initial["providers"] or initial["bees"] or initial["relay"])
            cli.send("open", path=str(first))
            self.assertFalse(cli.wait("state")["root"])
            cli.send("setSources", sources=["local"])
            root = cli.wait("watch")["path"]
            self.assertEqual(Path(root), first)
            self.assertTrue(cli.wait("sourcesResult")["ok"])
            cli.send("testPreferences", provider="local", settings=settings)
            probe = cli.wait("preferencesResult")
            self.assertTrue(probe["ok"], probe.get("detail"))
            self.assertEqual(probe["models"], [MODEL])
            self.assertFalse(server.calls)
            cli.send("savePreferences", preferences=dict(local=settings, accent="mint"))
            saved = cli.wait("preferencesResult")
            self.assertTrue(saved["ok"], saved.get("detail"))
            self.assertEqual(saved["preferences"]["sources"], ["local"])
            cli.send("watching", root=root, ok=True)
            state = cli.wait("state", lambda s: s["fs"])
            self.assertFalse(state["relay"])
            self.assertEqual(set(state["providers"]), {"local"})
            self.assertTrue(state["providers"]["local"]["available"])
            self.assertTrue(all(b["provider"] == "local" and not b["write"] for b in state["bees"]))
            boss = next(b["id"] for b in state["bees"] if b["role"] == "king")
            file = first / "示例 文本.txt"
            file.write_text("仅限预览的合成内容", encoding="utf-8")
            cli.send("files", root=root, items=[dict(path=file.name, kind="新增"),
                                              dict(path=".env", kind="修改")], force=True)
            files = cli.wait("state", lambda s: s["files"])["files"]
            self.assertEqual([row["path"] for row in files], [file.name])
            cli.send("preview", root=root, path=file.name)
            self.assertEqual(cli.wait("preview")["text"], file.read_text(encoding="utf-8"))
            cli.send("send", root=root, target=boss, text=QUESTION, token="round-1")
            self.assertEqual(cli.wait("submitted")["token"], "round-1")
            done = cli.wait("state", lambda s: not s["busy"] and s["messages"])
            self.assertTrue(any(m["from"] == boss and m["to"] == "user" and m["text"] == ANSWER
                                for m in done["messages"]))
            self.assertEqual(len(server.calls), 1)
            self.assertEqual(server.calls[0]["model"], MODEL)
            payload = json.dumps(server.calls[0], ensure_ascii=False)
            self.assertIn(QUESTION, payload)
            self.assertNotIn(file.read_text(encoding="utf-8"), payload)
            cli.send("open", path=str(other))
            fresh = cli.wait("state", lambda s: s["root"] == str(other))
            self.assertFalse(fresh["messages"] or fresh["files"])
        self.assertTrue((self.home / "preferences.json").is_file())
        self.assertEqual(list(first.iterdir()), [file])
        self.assertFalse(list(other.iterdir()))
        with engine(self.base / "隔离 数据") as cli:
            cli.send("ready")
            self.assertTrue(cli.wait("state")["preferences"]["needsSetup"])
        with engine(self.home) as cli:
            cli.send("ready")
            prefs = cli.wait("state")["preferences"]
            self.assertFalse(prefs["needsSetup"])
            self.assertEqual(prefs["accent"], "mint")
            self.assertEqual(prefs["local"], settings)
            cli.send("open", path=str(first))
            restored = cli.wait("state", lambda s: s["root"] == root)
            self.assertTrue(any(m["text"] == ANSWER for m in restored["messages"]))
        self.assertEqual(len(server.calls), 1)


if __name__ == "__main__":
    unittest.main()
