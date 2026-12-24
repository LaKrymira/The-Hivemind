"""Tests for Engine/adapters/dsh.py using an isolated fake dsh executable.

Run from the harness directory:
    python3 -m unittest discover -s Tests -p 'test_dsh.py' -v

No real dsh, network or credentials are used.
"""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Engine"))

from adapters import dsh  # noqa: E402

KEY = "sk-test-fake-0123456789"

# The fake reads the scenario from stdin (the only channel besides argv,
# since the adapter strips the environment) and records what it observed
# next to its own file.
FAKE = r'''
import json, os, stat, subprocess, sys, time

HERE = os.path.dirname(os.path.abspath(__file__))
SID = "sess-fake-1"


def out(obj):
    sys.stdout.write(json.dumps(obj, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def main():
    data = sys.stdin.read()
    args = sys.argv[1:]
    rec = {
        "argv0": sys.argv[0],
        "args": args,
        "env": dict(os.environ),
        "cwd": os.getcwd(),
        "stdin": data,
        "pid": os.getpid(),
        "pgid": os.getpgid(0),
    }
    if "--patch" in args:
        patch = args[args.index("--patch") + 1]
        rec["patch_mode"] = stat.S_IMODE(os.stat(patch).st_mode)
        with open(patch, encoding="utf-8") as fh:
            rec["patch"] = fh.read()
    words = data.split()
    scenario = words[0] if words else ""
    if scenario == "hang":
        child = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(120)"])
        rec["child"] = child.pid
    tmp = os.path.join(HERE, "record.tmp")
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(rec, fh)
    os.replace(tmp, os.path.join(HERE, "record.json"))

    if scenario == "noheader":
        out({"type": "final", "sessionId": SID, "reason": {"kind": "completed"}, "text": "x"})
        return 0
    out({"type": "session", "sessionId": SID, "cwd": os.getcwd()})
    if scenario == "success":
        print("not json noise", flush=True)
        out({"type": "thinking", "text": "SECRET_THOUGHT"})
        out({"type": "text", "text": "PARTIAL_TEXT"})
        out({"type": "tool", "name": "read_file", "input": {"path": "/etc/passwd"}})
        out({"type": "status", "phase": "step_end", "usage": {
            "inputTokens": 100, "outputTokens": 20, "cacheReadTokens": 30,
            "cacheWriteTokens": 5, "totalTokens": 200, "reasoningTokens": 999}})
        out({"type": "status", "phase": "step_start"})
        out({"type": "status", "phase": "step_end", "usage": {
            "inputTokens": 10, "outputTokens": 5, "reasoningTokens": 7}})
        out({"type": "final", "sessionId": SID, "reason": {"kind": "completed"}, "text": "最终答案"})
        return 0
    if scenario == "incomplete":
        out({"type": "final", "sessionId": SID, "reason": {"kind": "max_steps"}, "text": "HALF_ANSWER"})
        return 0
    if scenario == "badexit":
        out({"type": "final", "sessionId": SID, "reason": {"kind": "completed"}, "text": "最终答案"})
        return 3
    if scenario == "mismatch":
        out({"type": "final", "sessionId": "other-session", "reason": {"kind": "completed"}, "text": "WRONG"})
        return 0
    if scenario == "auth":
        out({"type": "error", "message": "401 Unauthorized: invalid api key " + os.environ.get("DEEPSEEK_API_KEY", "")})
        out({"type": "final", "sessionId": SID, "reason": {"kind": "error"}, "text": "RAW_ERROR"})
        return 1
    if scenario == "leak":
        out({"type": "final", "sessionId": SID, "reason": {"kind": "completed"},
             "text": "key=" + os.environ.get("DEEPSEEK_API_KEY", "")})
        return 0
    if scenario == "bigline":
        out({"type": "text", "text": "x" * 5000})
        out({"type": "final", "sessionId": SID, "reason": {"kind": "completed"}, "text": "ok"})
        return 0
    if scenario == "hang":
        time.sleep(120)
        return 0
    return 0


sys.exit(main())
'''


class DshTestBase(unittest.IsolatedAsyncioTestCase):
    def setUp(self) -> None:
        self._td = tempfile.TemporaryDirectory(prefix="dsh-test-")
        self.dir = self._td.name
        self.script = os.path.join(self.dir, "fake_dsh.py")
        with open(self.script, "w", encoding="utf-8") as fh:
            fh.write(FAKE)
        self.record_path = os.path.join(self.dir, "record.json")
        self.workspace = os.path.join(self.dir, "workspace-SENTINEL")
        os.mkdir(self.workspace)
        self.events: list[dict] = []

    def tearDown(self) -> None:
        self._td.cleanup()

    def make(self, *, key: str = KEY, model: str = "", bee_model: str = "",
             node: bool = True, path: str | None = None, session: str = "") -> dsh.Adapter:
        settings = {
            "path": path or self.script,
            "node": sys.executable if node else "",
            "apiKey": key,
            "model": model,
        }
        bee = {"id": "b1", "name": "Bee3", "role": "worker", "model": bee_model,
               "session": session, "write": False, "settings": settings}
        return dsh.Adapter(self.workspace, bee, self.events.append)

    def record(self) -> dict:
        with open(self.record_path, encoding="utf-8") as fh:
            return json.load(fh)

    async def wait_record(self, timeout: float = 15.0) -> dict:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            if os.path.exists(self.record_path):
                return self.record()
            await asyncio.sleep(0.05)
        self.fail("fake dsh did not start")

    async def assert_dead(self, pid: int, timeout: float = 10.0) -> None:
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        while loop.time() < end:
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return
            except PermissionError:
                return  # pid reused by an unrelated process
            await asyncio.sleep(0.05)
        self.fail(f"process {pid} still alive")

    def assert_no_leak(self, *texts: str) -> None:
        blob = json.dumps(self.events, ensure_ascii=False)
        for t in texts:
            self.assertNotIn(t, blob)


class SuccessTests(DshTestBase):
    async def test_success_returns_final_and_usage(self) -> None:
        adapter = self.make()
        result = await adapter.run("success")
        self.assertEqual(result, "最终答案")

        types = {e["type"] for e in self.events}
        self.assertTrue(types <= {"status", "usage"}, types)
        usage = [e for e in self.events if e["type"] == "usage"]
        self.assertEqual(len(usage), 2)
        self.assertEqual(usage[0], {"type": "usage", "scope": "turn", "model": "deepseek-flash",
                                    "input": 135, "output": 20, "total": 200, "cached": 30})
        self.assertEqual(usage[1], {"type": "usage", "scope": "turn", "model": "deepseek-flash",
                                    "input": 145, "output": 25, "total": 215, "cached": 30})
        for e in usage:
            self.assertNotIn("context", e)
            self.assertNotIn("window", e)
        self.assert_no_leak("SECRET_THOUGHT", "PARTIAL_TEXT", "/etc/passwd", "read_file",
                            "not json noise", "sess-fake-1", KEY)
        self.assertFalse(await adapter.steer("more"))

    async def test_isolation_and_command(self) -> None:
        adapter = self.make()
        with mock.patch.dict(os.environ, {"HIVEMIND_LEAK_SENTINEL": "leak", "DEEPSEEK_API_KEY": "outer"}):
            self.assertEqual(await adapter.run("success"), "最终答案")
        rec = self.record()

        # Command line: node mode => [node, path, ...]; no task, no key.
        self.assertEqual(rec["argv0"], self.script)
        patch_path = rec["args"][3]
        self.assertEqual(rec["args"], [
            "--profile", "headless", "--patch", patch_path, "--json",
            "--permission-mode", "read-only", "--approval-policy", "never", "-"])
        self.assertTrue(patch_path.endswith("/readonly.yml"))
        self.assertNotIn(KEY, json.dumps(rec["args"]))
        self.assertNotIn("success", rec["args"])
        self.assertEqual(rec["stdin"], "success\n")

        env = rec["env"]
        expected_keys = {"HOME", "DSH_HOME", "TMPDIR", "XDG_CONFIG_HOME", "XDG_CACHE_HOME",
                         "XDG_DATA_HOME", "XDG_STATE_HOME", "XDG_RUNTIME_DIR", "PATH",
                         "DEEPSEEK_API_KEY", "DSH_PERMISSION_MODE", "DSH_TELEMETRY_DISABLED"}
        # The fake interpreter itself may add a few vars (macOS __CF_USER_TEXT_ENCODING,
        # PEP 538 LC_CTYPE coercion); the adapter passes none of them.
        extra = {k for k in set(env) - expected_keys if not k.startswith("__") and k != "LC_CTYPE"}
        self.assertEqual(extra, set())
        self.assertTrue(expected_keys <= set(env))
        self.assertEqual(env["DEEPSEEK_API_KEY"], KEY)
        self.assertEqual(env["DSH_PERMISSION_MODE"], "read-only")
        self.assertEqual(env["DSH_TELEMETRY_DISABLED"], "1")
        node_dir = os.path.dirname(sys.executable)
        expected_path = [node_dir] + [p for p in dsh.SYSTEM_PATH if p != node_dir]
        self.assertEqual(env["PATH"].split(":"), expected_path)

        root = os.path.dirname(patch_path)
        private = [env[k] for k in ("HOME", "DSH_HOME", "TMPDIR", "XDG_CONFIG_HOME",
                                    "XDG_CACHE_HOME", "XDG_DATA_HOME", "XDG_STATE_HOME",
                                    "XDG_RUNTIME_DIR")]
        private.append(rec["cwd"])
        real_root = os.path.realpath(root)
        for p in private:
            self.assertTrue(os.path.realpath(p).startswith(real_root + os.sep), p)
        self.assertEqual(len(set(private)), len(private))
        self.assertNotEqual(os.path.realpath(rec["cwd"]), os.path.realpath(self.workspace))
        self.assertFalse(os.path.exists(root), "private temp dir must be removed")

        blob = json.dumps(rec)
        self.assertNotIn("workspace-SENTINEL", blob)
        self.assertNotIn("HIVEMIND_LEAK_SENTINEL", blob)

        self.assertEqual(rec["patch_mode"], 0o600)
        self.assertEqual(json.loads(rec["patch"]), dsh.build_patch("deepseek-flash"))
        self.assertEqual(rec["pgid"], rec["pid"], "dsh must lead its own process group")

    async def test_exe_mode(self) -> None:
        exe = os.path.join(self.dir, "fake_dsh_exe")
        with open(exe, "w", encoding="utf-8") as fh:
            fh.write(f"#!{sys.executable}\n" + FAKE)
        os.chmod(exe, 0o755)
        adapter = self.make(node=False, path=exe)
        self.assertEqual(await adapter.run("success"), "最终答案")
        rec = self.record()
        self.assertEqual(rec["argv0"], exe)
        self.assertEqual(rec["env"]["PATH"].split(":"), list(dsh.SYSTEM_PATH))

    async def test_model_priority(self) -> None:
        adapter = self.make(bee_model="deepseek-pro_2.1", model="settings-model")
        await adapter.run("success")
        self.assertEqual(json.loads(self.record()["patch"]), dsh.build_patch("deepseek-pro_2.1"))
        usage = [e for e in self.events if e["type"] == "usage"]
        self.assertEqual(usage[-1]["model"], "deepseek-pro_2.1")

        os.remove(self.record_path)
        adapter = self.make(model="settings-model")
        await adapter.run("success")
        self.assertEqual(json.loads(self.record()["patch"]), dsh.build_patch("settings-model"))

    async def test_key_redacted_in_answer(self) -> None:
        result = await self.make().run("leak")
        self.assertNotIn(KEY, result)
        self.assertIn("[已隐去]", result)


class FailureTests(DshTestBase):
    async def assert_fails(self, adapter: dsh.Adapter, prompt: str, *must: str) -> str:
        with self.assertRaises(Exception) as cm:
            await adapter.run(prompt)
        msg = str(cm.exception)
        for m in must:
            self.assertIn(m, msg)
        for bad in (KEY, "HALF_ANSWER", "RAW_ERROR", "Unauthorized", "WRONG", "最终答案"):
            self.assertNotIn(bad, msg)
        self.assertIsNone(cm.exception.__cause__)
        return msg

    async def test_missing_key(self) -> None:
        await self.assert_fails(self.make(key=""), "success", "个性化设置", "密钥")
        self.assertFalse(os.path.exists(self.record_path), "must not spawn without key")

    async def test_invalid_model(self) -> None:
        await self.assert_fails(self.make(bee_model="bad model;rm"), "success", "模型")
        self.assertFalse(os.path.exists(self.record_path))

    async def test_relative_path_rejected(self) -> None:
        await self.assert_fails(self.make(path="fake_dsh.py"), "success", "路径")
        self.assertFalse(os.path.exists(self.record_path))

    async def test_existing_session_rejected(self) -> None:
        await self.assert_fails(self.make(session="abc"), "success", "会话")
        self.assertFalse(os.path.exists(self.record_path))

    async def test_incomplete(self) -> None:
        await self.assert_fails(self.make(), "incomplete", "未完成", "max_steps")

    async def test_nonzero_exit_not_delivered(self) -> None:
        await self.assert_fails(self.make(), "badexit", "退出码 3")

    async def test_mismatched_session(self) -> None:
        await self.assert_fails(self.make(), "mismatch", "最终答复")

    async def test_missing_session_header(self) -> None:
        await self.assert_fails(self.make(), "noheader", "格式")

    async def test_auth_error(self) -> None:
        await self.assert_fails(self.make(), "auth", "凭据", "个性化设置")
        self.assert_no_leak(KEY, "Unauthorized", "RAW_ERROR")

    async def test_line_limit(self) -> None:
        adapter = self.make()
        adapter.max_line = 1024
        await self.assert_fails(adapter, "bigline", "超出")

    async def test_total_limit(self) -> None:
        adapter = self.make()
        adapter.max_total = 512
        await self.assert_fails(adapter, "success", "超出")

    async def test_spawn_failure(self) -> None:
        missing = os.path.join(self.dir, "does-not-exist")
        await self.assert_fails(self.make(node=False, path=missing), "success", "无法启动")


class CancelTests(DshTestBase):
    async def test_cancel_kills_process_group(self) -> None:
        adapter = self.make()
        task = asyncio.create_task(adapter.run("hang"))
        rec = await self.wait_record()
        await adapter.cancel()
        with self.assertRaises(Exception) as cm:
            await asyncio.wait_for(task, 15)
        self.assertIn("取消", str(cm.exception))
        await self.assert_dead(rec["pid"])
        await self.assert_dead(rec["child"])
        root = os.path.dirname(rec["args"][3])
        self.assertFalse(os.path.exists(root))

    async def test_asyncio_cancellation_reaps(self) -> None:
        adapter = self.make()
        task = asyncio.create_task(adapter.run("hang"))
        rec = await self.wait_record()
        task.cancel()
        with self.assertRaises(asyncio.CancelledError):
            await task
        await self.assert_dead(rec["pid"])
        await self.assert_dead(rec["child"])
        self.assertFalse(os.path.exists(os.path.dirname(rec["args"][3])))

    async def test_timeout_no_retry(self) -> None:
        adapter = self.make()
        adapter.timeout = 1.5
        with self.assertRaises(Exception) as cm:
            await adapter.run("hang")
        self.assertIn("未自动重试", str(cm.exception))
        rec = self.record()
        await self.assert_dead(rec["pid"])
        await self.assert_dead(rec["child"])

    async def test_close_then_run_fails(self) -> None:
        adapter = self.make()
        await adapter.close()
        with self.assertRaises(Exception):
            await adapter.run("success")


class DiscoverTests(unittest.IsolatedAsyncioTestCase):
    async def test_discover_shape(self) -> None:
        info = await dsh.discover("/nonexistent/workspace")
        self.assertEqual(set(info), {"available", "detail", "models", "sessions", "actions"})
        self.assertEqual(info["sessions"], [])
        self.assertEqual(info["models"][0]["id"], "")


if __name__ == "__main__":
    unittest.main()
