"""Offline fixtures for the official agy headless protocol. Never invoke a client."""
import asyncio
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import patch

from adapters import gravity_windows as gravity, winjob


CID = "c3b66b04-872b-4fbe-a3a4-058a026ef20a"
MODEL = "gemini-4-neon-high"
USAGE = {"input_tokens": 25, "output_tokens": 4, "total_tokens": 29, "cache_read_tokens": 10,
         "thinking_tokens": 3, "private": "NOT_PUBLIC"}
MODEL_ROWS = b"gemini-4-neon-high   Gemini Neon (High)\r\ngemini-4-neon-high   Duplicate\r\n"
QUOTA = {"command": {"data": {"groups": [{"name": "Gemini Models", "buckets": [
    {"window": "5h", "remaining_fraction": .85}]}]}}, "response": "NOT_PUBLIC"}


def events(cwd, root):
    return [
        dict(event="init", conversation_id=CID, init=dict(cwd=str(cwd), permission_mode="request-review",
             model=MODEL, tools=["NOT_PUBLIC"])),
        dict(event="step_update", step_update=dict(step_type="user_input", conversation_id=CID,
             text_delta="NOT_PUBLIC")),
        dict(event="step_update", step_update=dict(step_type="tool", step_index=1, state="DONE",
             conversation_id=CID, tool_name="view_file", tool_info=dict(
                 parameters=dict(AbsolutePath=str(root / "src" / "file.py")), output="NOT_PUBLIC"))),
        dict(event="step_update", step_update=dict(step_type="agent_response", conversation_id=CID,
             state="ACTIVE", text_delta="公开", usage={"total_tokens": 2000})),
        dict(event="result", result=dict(conversation_id=CID, status="SUCCESS", num_turns=1,
             response="公开答复", usage=USAGE)),
    ]


def encode(messages):
    return b"".join(json.dumps(item).encode() + b"\r\n" for item in messages)


class Protocol(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        self.cwd = self.root / "empty"
        self.cwd.mkdir()
        self.out = []

    def test_one_success_and_typed_public_data_only(self):
        stream = gravity._Stream(self.root, self.cwd, self.out.append)
        for item in events(self.cwd, self.root):
            stream(item)
        self.assertEqual(stream.finish(), "公开答复")
        self.assertIn(dict(type="file", path="src/file.py", op="read", phase="done", ref="agy-1"), self.out)
        self.assertIn(dict(type="delta", text="公开"), self.out)
        self.assertIn(dict(type="usage", scope="turn", input=25, output=4, total=29,
                           cached=10, model=MODEL), self.out)
        self.assertNotIn("NOT_PUBLIC", str(self.out))
        self.assertNotIn(CID, str(self.out))
        self.assertNotIn("session", [e["type"] for e in self.out])

    def test_cache_accounting_accepts_separate_and_inclusive_input(self):
        # The first row is the cache-heavy step in Google's headless docs.
        for raw, cached, out, total, expected in (
                (278, 30214, 4, 282, (30492, 30496)),
                (278, 30214, 4, None, (30492, 30496)),
                (25, 10, 4, 39, (35, 39)),
                (25, 10, 4, 29, (25, 29)),
                (0, 0, 4, 4, (0, 4))):
            with self.subTest(raw=raw, total=total):
                self.out.clear()
                stream = gravity._Stream(self.root, self.cwd, self.out.append)
                rows = events(self.cwd, self.root)
                rows[-1]["result"]["usage"] = dict(input_tokens=raw, output_tokens=out,
                    cache_read_tokens=cached, total_tokens=total, thinking_tokens=3,
                    total_cost_usd=9, private="NOT_PUBLIC")
                for row in rows:
                    stream(row)
                stream.finish()
                self.assertEqual([e for e in self.out if e["type"] == "usage"], [
                    dict(type="usage", scope="turn", input=expected[0], cached=cached,
                         output=out, total=expected[1], model=MODEL)])

    def test_step_evidence_never_adds_repeated_or_partial_updates_to_final_usage(self):
        for complete in (False, True):
            self.out.clear()
            stream = gravity._Stream(self.root, self.cwd, self.out.append)
            rows = events(self.cwd, self.root)
            stream(rows[0])
            for index, raw, cached, output in [(1, 1000, 0, 60), (2, 32, 700, 4), (2, 32, 700, 4)]:
                if not complete and index == 1:
                    continue
                stream(dict(event="step_update", step_update=dict(conversation_id=CID,
                            step_type="agent_response", step_index=index, state="DONE", usage=dict(
                                input_tokens=raw, cache_read_tokens=cached, output_tokens=output))))
            rows[-1]["result"]["usage"] = dict(input_tokens=1032, cache_read_tokens=700,
                                               output_tokens=64, total_tokens=1096)
            stream(rows[-1])
            stream.finish()
            self.assertEqual([e for e in self.out if e["type"] == "usage"], [
                dict(type="usage", scope="turn", input=1732 if complete else 1032,
                     cached=700, output=64, total=1796 if complete else 1096, model=MODEL)])

    def test_malformed_or_cross_turn_events_are_never_delivered(self):
        for case in ("unconfirmed", "duplicate", "foreign", "missing", "permission", "wrong-root",
                     "error", "empty", "wrong-count", "no-init", "non-object"):
            with self.subTest(case=case):
                rows = events(self.cwd, self.root)
                if case == "unconfirmed":
                    rows.pop()
                elif case == "duplicate":
                    rows.append(rows[-1])
                elif case == "foreign":
                    rows[-2]["step_update"].update(conversation_id="wrong", text_delta="NOT_PUBLIC")
                elif case == "missing":
                    del rows[-1]["result"]["conversation_id"]
                elif case == "permission":
                    rows[0]["init"]["permission_mode"] = "always-proceed"
                elif case == "wrong-root":
                    rows[0]["init"]["cwd"] = str(self.root.parent)
                elif case == "error":
                    rows[-1]["result"].update(status="ERROR", error="NOT_PUBLIC")
                elif case == "empty":
                    rows[-1]["result"]["response"] = " "
                elif case == "wrong-count":
                    rows[-1]["result"]["num_turns"] = True
                elif case == "no-init":
                    rows.pop(0)
                else:
                    rows.insert(1, [])
                self.out.clear()
                stream = gravity._Stream(self.root, self.cwd, self.out.append)
                with self.assertRaises(gravity.Problem) as error:
                    for row in rows:
                        stream(row)
                    stream.finish()
                self.assertNotIn("NOT_PUBLIC", str(error.exception) + str(self.out))
                self.assertNotIn("usage", [e["type"] for e in self.out])

    def test_managed_native_dispatch_latches_before_forwarding_a_response(self):
        child = dict(conversation_id="115bf9fa-8807-44bd-bf68-345fe33c94db",
                     role="NOT_PUBLIC", type_name="research", log_uri="NOT_PUBLIC",
                     workspace_uris=["NOT_PUBLIC"])
        for extra in (dict(subagent_info=dict(subagents=[child])),
                      dict(subagent_info=dict(subagents=["NOT_PUBLIC"])),
                      dict(subagent_info=dict(conversation_id=child["conversation_id"])),
                      dict(subagents=[child]), dict(tool_name="invoke_subagent"),
                      dict(tool_info=dict(name="invoke_subagent", parameters={"Subagents": [child]})),
                      dict(step_type="invoke_subagent")):
            with self.subTest(fields=list(extra)):
                self.out.clear()
                def guard(event):
                    self.out.append(event)
                    if event["type"] == "child":
                        raise ValueError("NOT_PUBLIC")

                stream = gravity._Stream(self.root, self.cwd, guard, managed=True)
                rows = events(self.cwd, self.root)
                stream(rows[0])
                rows[-2]["step_update"].update(extra, text_delta="NOT_PUBLIC")
                for action in (lambda: stream(rows[-2]), lambda: stream(rows[-1]), stream.finish):
                    with self.assertRaisesRegex(gravity.Problem, "原生子代理") as failure:
                        action()
                    self.assertNotIn("NOT_PUBLIC", str(failure.exception))
                self.assertEqual([e["type"] for e in self.out], ["status", "child"])
                self.assertNotIn(child["conversation_id"], str(self.out))
                self.assertNotIn("NOT_PUBLIC", str(self.out))

    def test_empty_subagent_fields_and_usage_only_do_not_change_receipt(self):
        for details in (None, {}, [], {"subagents": []}, {"subagents": [], "count": 1},
                        {"total_tokens": 15}, {"subagents": [{"input_tokens": 4}]},
                        {"subagent_count": 3, "usage": {"total_tokens": 5}}):
            with self.subTest(details=details):
                self.out.clear()
                stream = gravity._Stream(self.root, self.cwd, self.out.append, managed=True)
                rows = events(self.cwd, self.root)
                rows[0]["init"]["tools"].append("invoke_subagent")
                rows[2]["step_update"]["subagent_info"] = details
                rows.insert(2, dict(event="step_update", step_update=dict(
                    step_type="tool", step_index=0, conversation_id=CID, subagent_info=details)))
                rows[-2]["step_update"].update(text_delta="invoke_subagent", subagent_info=details)
                rows[-1]["result"].update(subagent_info=details,
                                          usage=USAGE | {"subagents": [{"id": "NOT_PUBLIC"}]})
                for row in rows:
                    stream(row)
                self.assertEqual(stream.finish(), "公开答复")
                self.assertFalse(any(e["type"] == "child" for e in self.out))
                self.assertEqual([e for e in self.out if e["type"] == "usage"],
                                 [dict(type="usage", scope="turn", input=25, output=4, total=29,
                                       cached=10, model=MODEL)])

    def test_native_dispatch_in_receipt_is_rejected_only_for_managed_tasks(self):
        for managed in (False, True):
            self.out.clear()
            stream = gravity._Stream(self.root, self.cwd, self.out.append, managed=managed)
            rows = events(self.cwd, self.root)
            stream(rows[0])
            rows[-1]["result"]["subagent_info"] = dict(subagents=[dict(role="NOT_PUBLIC")])
            if managed:
                with self.assertRaisesRegex(gravity.Problem, "原生子代理"):
                    stream(rows[-1])
            else:
                stream(rows[-1])
                self.assertEqual(stream.finish(), "公开答复")
            self.assertNotIn("NOT_PUBLIC", str(self.out))

    def test_managed_rejects_permission_changes_and_non_read_tools(self):
        for key, value in (("agent_mode", "auto"), ("sandbox", False)):
            rows = events(self.cwd, self.root)
            rows[0]["init"][key] = value
            with self.assertRaisesRegex(gravity.Problem, "只读"):
                gravity._Stream(self.root, self.cwd, self.out.append, managed=True)(rows[0])
        for name in ("write_to_file", "run_command", "mcp", "send_message"):
            rows = events(self.cwd, self.root)
            rows[2]["step_update"]["tool_name"] = name
            stream = gravity._Stream(self.root, self.cwd, self.out.append, managed=True)
            stream(rows[0])
            with self.assertRaisesRegex(gravity.Problem, "只读"):
                stream(rows[2])

    def test_denied_tool_and_sensitive_paths_never_become_success(self):
        rows = events(self.cwd, self.root)
        stream = gravity._Stream(self.root, self.cwd, self.out.append)
        stream(rows[0])
        tool = rows[2]["step_update"]["tool_info"]
        tool["error"] = dict(message="NOT_PUBLIC")
        for target in [self.root / ".env", self.root.parent / "NOT_PUBLIC", Path("NOT_PUBLIC")]:
            tool["parameters"]["AbsolutePath"] = str(target)
            stream(rows[2])
        self.assertFalse(any(e["type"] == "file" for e in self.out))
        self.assertTrue(any("权限" in e.get("text", "") for e in self.out))
        self.assertNotIn("NOT_PUBLIC", str(self.out))

    def test_error_categories_hide_raw_reasons_and_model_scan_ignores_diagnostics(self):
        stream = gravity._Stream(self.root, self.cwd, self.out.append)
        for reason, hint in (("invalid model selection", "模型"), ("permission denied", "权限"),
                             ("quota reached", "额度"), ("authentication required", "登录")):
            with self.assertRaisesRegex(gravity.Problem, hint) as failure:
                stream(dict(event="result", result=dict(status="ERROR", error=reason + " NOT_PUBLIC")))
            self.assertNotIn("NOT_PUBLIC", str(failure.exception))
        rows = gravity._models(b"ID     Label\nwarning: NOT_PUBLIC\ncustom\tExample\n" + MODEL_ROWS)
        self.assertEqual([row["id"] for row in rows], ["", "custom", MODEL])


class Cli(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        base = Path(temp.name).resolve()
        self.root, local, system = base / "项目 & work", base / "Local AppData", base / "System"
        self.root.mkdir()
        (local / "Temp").mkdir(parents=True)
        self.binary = local / "agy/bin/agy.exe"
        self.ps = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
        for path in (self.binary, self.ps, self.root / "agy.exe"):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.touch()
        self.env = {"LOCALAPPDATA": str(local), "SYSTEMROOT": str(system), "PATH": str(self.root),
                    "HIVE_TEST_PRIVATE": "NOT_PUBLIC", "GEMINI_API_KEY": "NOT_PUBLIC"}
        self.enterContext(patch.object(gravity, "os", SimpleNamespace(environ=self.env, pathsep=os.pathsep)))
        self.calls, self.out, self.processes = [], [], []
        self.version = b"1.6.4\r\n"
        self.signature, self.result_code, self.waiting = 0, 0, False
        self.raw = None
        self.started = asyncio.Event()
        real_spawn = winjob.spawn

        async def fake(*args, **kwargs):
            self.calls.append(args)
            cwd = kwargs["cwd"]
            self.assertTrue(cwd.is_dir())
            self.assertFalse(cwd.is_relative_to(self.root))
            self.assertFalse(kwargs.get("shell"))
            self.assertNotIn("NOT_PUBLIC", str(kwargs["env"]))
            self.assertNotIn(str(self.root), kwargs["env"]["PATH"])
            self.assertEqual(kwargs["stderr"], asyncio.subprocess.DEVNULL)
            # The only executable in this suite is this interpreter in isolated mode.
            # Keep the synthetic Windows environment away from the real child.
            kwargs["env"] = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
            source = "import sys,time,json\n"
            status = 0
            if args[0] == self.ps:
                self.assertIn("-NoProfile", args)
                self.assertIn("Get-AuthenticodeSignature", args[-1])
                self.assertIn("Google LLC", args[-1])
                self.assertNotIn(str(self.binary), args[-1])
                data, status = b"", self.signature
            else:
                self.assertEqual(args[0], self.binary)
                if args[1:] == ("--version",):
                    data = self.version
                elif args[1:] == ("login", "--status"):
                    self.assertEqual(kwargs["stdout"], asyncio.subprocess.DEVNULL)
                    data, status = b"PRIVATE_LOGIN", self.result_code
                elif args[1:] == ("models",):
                    data = MODEL_ROWS
                elif args[1:] == ("usage", "--json"):
                    data = json.dumps(QUOTA).encode()
                else:
                    self.assertIn("--no-server", args)
                    self.assertEqual(args[args.index("--add-dir")+1], str(self.root))
                    source += ("req=json.loads(sys.stdin.buffer.read())\n"
                               "assert req['event']=='user' and req['message']['content'].endswith('END')\n")
                    rows = events(cwd, self.root)
                    data = encode(rows[:1] if self.waiting else rows) if self.raw is None else self.raw
                    status = self.result_code
                    if self.waiting:
                        source += f"sys.stdout.buffer.write({data!r});sys.stdout.flush();time.sleep(20)\n"
                        data = b""
            source += f"sys.stdout.buffer.write({data!r});sys.exit({status})"
            proc = await real_spawn(sys.executable, "-I", "-S", "-B", "-c", source, **kwargs)
            self.processes.append(proc)
            return proc

        self.enterContext(patch.object(winjob, "spawn", side_effect=fake))

    def adapter(self, **options):
        def emit(event):
            self.out.append(event)
            if event.get("text", "").endswith("执行中"):
                self.started.set()
        return gravity.Adapter(str(self.root), options, emit)

    async def test_manual_login_probe_discards_identity_and_never_dispatches(self):
        report = await gravity.test_connection(str(self.root))
        self.assertTrue(report["available"])
        self.assertEqual([r["status"] for r in report["checks"]], ["ok", "ok", "ok"])
        self.assertNotIn("PRIVATE_LOGIN", str(report))
        self.assertEqual(self.calls[-2:], [(self.binary,"login","--status"), (self.binary, "models")])
        self.result_code = 1
        report = await gravity.test_connection(str(self.root))
        self.assertFalse(report["available"])
        self.assertIn("agy login", str(report["steps"]))
        self.assertNotIn("PRIVATE_LOGIN", str(report))
        self.assertEqual(self.calls[-1], (self.binary,"login","--status"))

    async def test_discovery_and_quota_only_use_signed_cli_in_neutral_directory(self):
        report = await gravity.discover(str(self.root))
        self.assertTrue(report["available"], report)
        self.assertFalse(report["bound"] or report["monitorBound"] or report["sessions"] or report["actions"])
        self.assertEqual([r["id"] for r in report["models"]], ["", MODEL])
        quota = await gravity.refresh_usage(str(self.root))
        self.assertEqual(quota["limits"], [dict(name="Gemini · 5 小时", percent=15)])
        self.assertNotIn("NOT_PUBLIC", str(quota))
        self.assertEqual([a[1:] for a in self.calls if a[0] == self.binary],
                         [("--version",), ("models",), ("--version",), ("usage", "--json")])

    async def test_reject_unverified_old_missing_and_project_binaries(self):
        self.signature = 1
        report = await gravity.discover(str(self.root))
        self.assertFalse(report["available"])
        self.assertIn("签名", report["detail"])
        self.assertEqual(len(self.calls), 1)
        self.signature, self.version = 0, b"1.5.31"
        self.assertNotIn("limits", await gravity.refresh_usage())
        self.assertEqual(self.calls[-1], (self.binary, "--version"))
        self.calls.clear()
        self.assertFalse((await gravity.discover(self.env["LOCALAPPDATA"]))["available"])
        self.assertNotIn("limits", await gravity.refresh_usage(self.env["LOCALAPPDATA"]))
        self.binary.unlink()
        self.assertFalse((await gravity.discover(str(self.root)))["available"])
        self.assertFalse(self.calls)

    async def test_project_hooks_or_external_sessions_blocked_before_any_process(self):
        for options in (dict(session=CID), dict(attached=True), dict(ephemeral=True),
                        dict(model="--continue"), dict(model="name & command")):
            with self.assertRaises(gravity.Problem):
                self.adapter(**options)
        (self.root / ".agents").mkdir()
        (self.root / ".agents/hooks.json").touch()
        with self.assertRaisesRegex(gravity.Problem, "配置"):
            await self.adapter().run("END")
        self.assertFalse((await gravity.discover(str(self.root)))["available"])
        self.assertFalse(self.calls)

    async def test_ancestor_hooks_are_checked_inside_the_project_repository(self):
        child = self.root / "child"
        child.mkdir()
        (self.root / ".git").mkdir()
        (self.root / "_agent").mkdir()
        (self.root / "_agent/mcp_config.json").touch()
        report = await gravity.discover(str(child))
        self.assertFalse(report["available"])
        self.assertIn("配置", report["detail"])
        self.assertFalse(self.calls)

    async def test_termination_failure_remains_visible_to_studio(self):
        self.waiting = True
        adapter = self.adapter()
        run = asyncio.create_task(adapter.run("END"))
        real_stop = winjob.stop

        async def interrupted(proc):
            await real_stop(proc)
            raise TimeoutError("NOT_PUBLIC")

        try:
            await asyncio.wait_for(self.started.wait(), 10)
            with patch.object(winjob, "stop", side_effect=interrupted):
                with self.assertRaisesRegex(gravity.Problem, "任务管理器"):
                    await adapter.cancel()
            with self.assertRaisesRegex(gravity.Problem, "任务管理器"):
                await run
        finally:
            await adapter.close()
            await asyncio.gather(run, return_exceptions=True)

    async def test_scope_for_all_roles_and_no_implicit_approval(self):
        for role, write, allow in (("worker", True, True), ("worker", False, False),
                                    ("worker", "yes", False), ("review", True, False),
                                    ("king", True, False), ("liaison", True, False)):
            adapter = self.adapter(role=role, write=write)
            args = gravity._arguments(self.root, "", adapter.write)
            settings = json.loads(args[args.index("--settings")+1])
            self.assertFalse(settings["allowNonWorkspaceAccess"])
            self.assertEqual(settings["toolPermission"], "request-review")
            self.assertEqual("write_file(*)" in settings["permissions"]["deny"], not allow)
            self.assertIn("command(*)", settings["permissions"]["deny"])
            self.assertIn("mcp(*)", settings["permissions"]["deny"])
            self.assertEqual(args[args.index("--mode")+1], "accept-edits" if allow else "plan")
            self.assertNotIn("--dangerously-skip-permissions", args)
            self.assertIn("--disable-slash-commands", args)

    async def test_managed_cli_aborts_and_reaps_on_real_child_metadata(self):
        scenario = events

        def with_child(cwd, root):
            rows = scenario(cwd, root)
            rows[2]["step_update"]["subagent_info"] = dict(subagents=[dict(
                conversation_id="115bf9fa-8807-44bd-bf68-345fe33c94db", role="NOT_PUBLIC")])
            return rows

        adapter = self.adapter(role="worker", write=True, managed=True)
        with patch(__name__ + ".events", side_effect=with_child), \
             patch.object(winjob, "stop", wraps=winjob.stop) as stop:
            with self.assertRaisesRegex(gravity.Problem, "原生子代理"):
                await adapter.run("END")
            stop.assert_awaited_once()
        await adapter.close()
        turn, = [a for a in self.calls if "--input-format" in a]
        self.assertEqual(turn[turn.index("--mode") + 1], "plan")
        self.assertIn("write_file(*)", json.loads(turn[turn.index("--settings") + 1])["permissions"]["deny"])
        self.assertTrue(all(p.returncode is not None for p in self.processes))
        self.assertNotIn("NOT_PUBLIC", str(self.out))
        self.assertFalse(any(e["type"] in ("delta", "usage", "file") for e in self.out))

    async def test_prompt_over_stdin_only_and_no_session_reuse(self):
        adapter = self.adapter(role="worker", write=True, model=MODEL)
        prompt = '/task "消息" & echo NOT_PUBLIC\n{"event":"user"}\nEND'
        for _ in range(2):
            self.assertEqual(await adapter.run(prompt), "公开答复")
        turns = [a for a in self.calls if "--input-format" in a]
        self.assertEqual(len(turns), 2)
        for a in turns:
            self.assertEqual(a[a.index("--model")+1], MODEL)
            self.assertEqual(a[a.index("--input-format")+1], "stream-json")
            self.assertEqual(a[a.index("--output-format")+1], "stream-json")
            self.assertNotIn("--conversation", a)
            self.assertNotIn("--continue", a)
        self.assertNotIn("NOT_PUBLIC", str(self.calls) + str(self.out))
        self.assertFalse(await adapter.steer("more"))
        with self.assertRaises(gravity.Problem):
            await adapter.observe()
        await adapter.close()
        with self.assertRaises(gravity.Problem):
            await adapter.run("END")

    async def test_failed_exit_bad_framing_and_oversize_do_not_retry(self):
        for raw, code in [(None, 1), (b"NOT_PUBLIC\n", 0), (b"", 0), (b"x" * 2000, 0)]:
            self.calls.clear()
            self.out.clear()
            self.raw, self.result_code = raw, code
            with patch.object(gravity, "MAX_STREAM", 1500):
                with self.assertRaises(gravity.Problem) as error:
                    await self.adapter().run("END")
            self.assertNotIn("NOT_PUBLIC", str(error.exception) + str(self.out))
            self.assertNotIn("usage", [e["type"] for e in self.out])
            self.assertEqual(sum("--input-format" in a for a in self.calls), 1)
            self.assertTrue(all(p.returncode is not None for p in self.processes))

    async def test_cancel_close_and_outer_cancellation_reap_the_current_process(self):
        self.waiting = True
        for action in ("cancel", "close", "outer"):
            self.started.clear()
            adapter = self.adapter()
            run = asyncio.create_task(adapter.run("END"))
            try:
                await asyncio.wait_for(self.started.wait(), 10)
                with self.assertRaises(gravity.Problem):
                    await adapter.run("busy END")
                if action == "outer":
                    run.cancel()
                else:
                    await getattr(adapter, action)()
                with self.assertRaises(asyncio.CancelledError):
                    await run
                self.assertIsNotNone(self.processes[-1].returncode)
            finally:
                await adapter.close()
                await asyncio.gather(run, return_exceptions=True)

    async def test_timeout_reaps_process(self):
        self.waiting = True
        with patch.object(gravity, "TURN_LIMIT", 1):
            with self.assertRaisesRegex(gravity.Problem, "超时"):
                await self.adapter().run("END")
        self.assertTrue(self.processes)
        self.assertTrue(all(p.returncode is not None for p in self.processes))


@unittest.skipUnless(os.name == "nt", "real Windows Job Object test")
class WindowsJob(unittest.IsolatedAsyncioTestCase):
    async def test_no_window_and_kill_child_and_grandchild(self):
        source = ("import ctypes,sys,subprocess,time\n"
                  "assert not ctypes.windll.kernel32.GetConsoleWindow()\n"
                  "subprocess.Popen([sys.executable,'-I','-S','-c',"
                  "\"import time; print('ready',flush=True); time.sleep(20)\"])\n"
                  "time.sleep(20)")
        proc = await winjob.spawn(sys.executable, "-I", "-S", "-c", source,
                                  stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE,
                                  stderr=asyncio.subprocess.DEVNULL, start_new_session=True)
        try:
            self.assertEqual((await asyncio.wait_for(proc.stdout.readline(), 10)).strip(), b"ready")
        finally:
            await winjob.stop(proc)
        self.assertIsNotNone(proc.returncode)
        self.assertTrue(proc.stdout.at_eof())  # The grandchild held the same pipe.
        winjob.release(proc)

    async def test_failed_assignment_never_starts_user_code(self):
        with tempfile.TemporaryDirectory() as temp, patch.object(winjob, "_resume_primary",
                                                                  side_effect=OSError("no thread")):
            marker = Path(temp) / "started"
            with self.assertRaises(OSError):
                await winjob.spawn(sys.executable, "-I", "-S", "-c",
                                   "import sys,pathlib;pathlib.Path(sys.argv[1]).touch()", str(marker))
            self.assertFalse(marker.exists())
