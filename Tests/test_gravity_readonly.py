"""Offline macOS policy checks. No agy, credentials, network or real project."""
import asyncio
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from adapters import gravity_readonly as gravity


MODEL = "gemini-4-neon-high"
CID = "9ec58bfd-4d67-4f5e-83a5-9d907e9c6b1f"
SPEC = dict(write=False, ephemeral=True, session="", model=MODEL)


@unittest.skipUnless(sys.platform == "darwin", "Seatbelt policy is macOS-only")
class KernelPolicy(unittest.TestCase):
    def test_can_read_project_but_writes_stay_in_scratch(self):
        with tempfile.TemporaryDirectory() as folder:
            base = Path(folder).resolve()
            root, temp = base / '项目 "a" (test)', base / "scratch"
            root.mkdir()
            temp.mkdir()
            (root / "file").write_text("original\n")
            (base / "private").write_text("outside\n")
            (root / "link").symlink_to(base / "private")
            script = """
                read text < "$1/file" || exit 1
                [[ "$text" == original ]] || exit 2
                if echo changed > "$1/file"; then exit 3; fi
                if echo new > "$1/new"; then exit 4; fi
                if read text < "$1/../private"; then exit 5; fi
                if read text < "$1/link"; then exit 6; fi
                echo ok > "$2/new" || exit 7
                exit 0
            """
            command = gravity._sandbox("/bin/bash", root, temp)

            def run(source):
                return subprocess.run([*command, "--norc", "--noprofile", "-c", source, "probe", root, temp],
                                      cwd=temp, env=dict(HOME=str(temp), TMPDIR=str(temp)),
                                      stdin=subprocess.DEVNULL, capture_output=True, timeout=5)

            self.assertEqual(run(script).returncode, 0)
            self.assertNotEqual(run("exec /bin/echo unexpected").returncode, 0)
            self.assertEqual((root / "file").read_text(), "original\n")
            self.assertFalse((root / "new").exists())
            self.assertEqual((temp / "new").read_text(), "ok\n")


@unittest.skipIf(os.name == "nt", "POSIX process group checks")
class ReadOnlyCli(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        folder = self.enterContext(tempfile.TemporaryDirectory())
        self.base = Path(folder).resolve()
        self.root = self.base / "项目 & work"
        self.root.mkdir()
        self.binary = self.base / "agy"
        self.binary.touch(mode=0o700)
        self.enterContext(patch.object(gravity.gravity_quota, "_candidates", return_value=[self.binary]))
        self.enterContext(patch.object(gravity, "_SANDBOX", "/bin/echo"))
        self.enterContext(patch.dict(os.environ, {"GEMINI_API_KEY": "NOT_PUBLIC"}))
        self.ready = asyncio.Event()
        self.release = asyncio.Event()
        self.calls, self.events, self.temps, self.processes = [], [], [], []
        self.version = b"1.6.4\n"
        self.host_login = self.sandbox_login = 0
        self.signature = self.exit = 0
        self.mode = "success"
        create = asyncio.create_subprocess_exec

        async def fake(*args, **kwargs):
            self.calls.append(args)
            self.assertTrue(kwargs["start_new_session"])
            self.assertEqual(kwargs["stderr"], asyncio.subprocess.DEVNULL)
            env, cwd = kwargs["env"], kwargs["cwd"]
            temp = cwd.parent
            self.temps.append(temp)
            self.assertTrue(cwd.is_dir())
            self.assertFalse(temp.is_relative_to(self.root))
            self.assertEqual(set(env), {"HOME", "TMPDIR", "LANG", "PATH"})
            host = args[0] == self.binary
            for key in ("HOME", "TMPDIR"):
                if host and key == "HOME":
                    self.assertEqual(Path(env[key]), Path.home())
                else:
                    self.assertEqual(Path(env[key]).parent, temp)
                self.assertNotEqual(Path(env[key]), cwd)
            self.assertNotIn("NOT_PUBLIC", str(env) + str(args))
            self.assertNotIn("END", str(args))
            status = 0
            source = "import sys,json,time\n"
            if args[-2:] == ("login", "--status"):
                prefix = [self.binary] if host else gravity._sandbox(self.binary, self.root, temp)
                self.assertEqual(args[:-2], tuple(prefix))
                self.assertEqual(kwargs["stdin"], asyncio.subprocess.DEVNULL)
                self.assertEqual(kwargs["stdout"], asyncio.subprocess.DEVNULL)
                status = self.host_login if host else self.sandbox_login
                data = b"NOT_PUBLIC@example.invalid\n"
            elif args[0] == "/usr/bin/codesign":
                self.assertEqual(args[1:], ("--verify", "--strict", "-R",
                                            gravity.gravity_quota.SIGNING, self.binary))
                data, status = b"", self.signature
            else:
                prefix = gravity._sandbox(self.binary, self.root, temp)
                self.assertEqual(args[:len(prefix)], tuple(prefix))
                flags = args[len(prefix):]
                if flags == ("--version",):
                    data = self.version
                elif flags == ("models",):
                    data = (MODEL + "  Gemini Neon (High)\n").encode()
                    if self.mode == "no-models":
                        data = b""
                    if self.mode == "changed":
                        self.binary.write_text("changed")
                else:
                    self.assertIn("--no-server", flags)
                    self.assertIn("--sandbox", flags)
                    self.assertIn("--disable-slash-commands", flags)
                    for option, expected in (("--mode", "plan"), ("--add-dir", str(self.root)),
                                             ("--input-format", "stream-json"), ("--output-format", "stream-json"),
                                             ("--log-file", os.devnull)):
                        self.assertEqual(flags[flags.index(option) + 1], expected)
                        self.assertEqual(flags.count(option), 1)
                    self.assertFalse({"--continue", "--resume", "--conversation", "--project", "--new-project",
                                      "--dangerously-skip-permissions", "--server"}.intersection(flags))
                    settings = json.loads(flags[flags.index("--settings") + 1])
                    self.assertIs(settings["allowNonWorkspaceAccess"], False)
                    self.assertEqual(settings["toolPermission"], "request-review")
                    self.assertEqual(set(settings["permissions"]), {"deny"})
                    self.assertEqual(set(settings["permissions"]["deny"]),
                                     {"command(*)", "mcp(*)", "write_file(*)", "read_url(*)", "execute_url(*)"})
                    if "--model" in flags:
                        self.assertEqual(flags[flags.index("--model") + 1], MODEL)
                    source += ("msg = json.loads(sys.stdin.buffer.read())\n"
                               "assert msg['event'] == 'user' and msg['message']['content'].endswith('END')\n"
                               "print('NOT_PUBLIC', file=sys.stderr)\n")
                    status = self.exit
                    data = self._events(cwd)
            source += f"sys.stdout.buffer.write({data!r})\nsys.stdout.flush()\n"
            if self.mode == "spawn" or (self.mode == "waiting" and "--no-server" in args):
                source += "time.sleep(30)\n"
            source += f"sys.exit({status})"
            proc = await create(sys.executable, "-I", "-B", "-S", "-c", source, **kwargs)
            self.processes.append(proc)
            if self.mode == "spawn":
                self.ready.set()
                await self.release.wait()
            return proc

        self.enterContext(patch.object(asyncio, "create_subprocess_exec", side_effect=fake))

    def tearDown(self):
        self.assertTrue(all(not t.exists() for t in self.temps))
        self.assertTrue(all(p.returncode is not None for p in self.processes))
        self.assertNotIn("NOT_PUBLIC", str(self.events))
        self.assertNotIn(CID, str(self.events))
        self.assertFalse(any(e["type"] == "session" for e in self.events))

    def _events(self, cwd):
        init = dict(cwd=str(cwd), permission_mode="request-review", model=MODEL)
        tool = dict(step_type="tool", step_index=1, conversation_id=CID, state="DONE",
                    tool_name="view_file", tool_info=dict(output="NOT_PUBLIC",
                    parameters=dict(AbsolutePath=str(self.root / "main.py"))))
        result = dict(conversation_id=CID, status="SUCCESS", num_turns=1, response="公开结果",
                      usage=dict(input_tokens=2, output_tokens=3, total_tokens=5, extra="NOT_PUBLIC"))
        rows = [dict(event="init", conversation_id=CID, init=init),
                dict(event="step_update", step_update=tool),
                dict(event="step_update", step_update=dict(step_type="thinking", conversation_id=CID,
                                                           text_delta="NOT_PUBLIC")),
                dict(event="result", result=result)]
        if self.mode == "waiting":
            rows = rows[:1]
        elif self.mode == "cache":
            result["usage"].update(cache_read_tokens=90, thinking_tokens=1)
        elif self.mode == "wrong-model":
            init["model"] = "other"
        elif self.mode == "unsafe":
            init["permission_mode"] = "always-proceed"
        elif self.mode == "unsandboxed":
            init["sandbox"] = False
        elif self.mode == "auto":
            init["agent_mode"] = "auto"
        elif self.mode == "foreign":
            result["conversation_id"] = "foreign"
        elif self.mode == "write":
            tool["tool_name"] = "write_to_file"
        elif self.mode == "external":
            tool["tool_info"]["parameters"]["AbsolutePath"] = str(self.root.parent / "NOT_PUBLIC")
        elif self.mode == "subagent":
            tool["subagent_info"] = {"subagents": ["NOT_PUBLIC"]}
        elif self.mode == "empty-children":
            tool["subagent_info"] = {"subagents": [], "total_tokens": 5}
            rows[2]["step_update"]["subagent_info"] = {"count": 3}
        elif self.mode == "invoke":
            tool["tool_info"].update(name="invoke_subagent", parameters=dict(Subagents=["NOT_PUBLIC"]))
        elif self.mode == "error":
            result.update(status="ERROR", error="NOT_PUBLIC")
        elif self.mode == "missing":
            rows.pop()
        elif self.mode == "malformed":
            return b"NOT_PUBLIC\n"
        return b"".join(json.dumps(row).encode() + b"\n" for row in rows)

    def adapter(self, **kwargs):
        def emit(event):
            self.events.append(event)
            if event.get("text", "").endswith("执行中"):
                self.ready.set()
        return gravity.Adapter(str(self.root), SPEC | kwargs, emit)

    async def probe(self):
        from adapters.gravity import probe_readonly
        report = await probe_readonly(str(self.root))
        self.assertNotIn("NOT_PUBLIC", str(report))
        self.assertNotIn(str(self.base), str(report))
        self.assertTrue(all(c["status"] in ("ok","warn","fail","unknown") and
                            c["label"] and c["detail"] for c in report["checks"]))
        self.assertFalse(any("--no-server" in args for args in self.calls))
        return report

    async def test_status_only_inspects_the_same_isolated_account_and_model_catalog(self):
        report = await self.probe()
        self.assertTrue(report["available"])
        self.assertIn(MODEL, [m["id"] for m in report["models"]])
        self.assertFalse(any(args[0] == self.binary for args in self.calls))
        self.assertEqual(sum(args[-2:] == ("login", "--status") for args in self.calls), 1)

    async def test_host_login_is_not_proof_of_a_protected_turn(self):
        self.sandbox_login = 1
        report = await self.probe()
        self.assertFalse(report["available"])
        self.assertEqual(report["reason"], "isolated_login")
        self.assertIn("已登录", report["detail"])
        self.assertIn("不需要单独申请只读授权", " ".join(report["steps"]))
        self.assertNotIn("agy login", " ".join(report["steps"]))
        self.assertFalse(report["models"])
        self.assertEqual(sum(args[-2:] == ("login", "--status") for args in self.calls), 2)
        self.calls.clear()
        with self.assertRaisesRegex(gravity.Problem, "只读.*登录"):
            await self.adapter(model="").run("NATIVE END")
        self.assertFalse(any(args[0] == self.binary or "--no-server" in args for args in self.calls))

    async def test_abnormal_exit_does_not_imply_missing_isolated_login(self):
        for code in (2, 65, 137):
            with self.subTest(code=code):
                self.calls.clear()
                self.sandbox_login = code
                report = await self.probe()
                self.assertFalse(report["available"])
                self.assertEqual(report["reason"], "unknown_login")
                self.assertNotIn("agy login", " ".join(report["steps"]))
                self.assertFalse(any(args[0] == self.binary or args[-1] == "models" for args in self.calls))
        self.calls.clear()
        with self.assertRaisesRegex(gravity.Problem, "检查") as error:
            await self.adapter(model="").run("NATIVE END")
        self.assertNotIn("登录", str(error.exception))
        self.assertFalse(any(args[0] == self.binary or "--no-server" in args for args in self.calls))

    async def test_abnormal_host_exit_does_not_imply_signed_out(self):
        self.sandbox_login, self.host_login = 1, 2
        report = await self.probe()
        self.assertFalse(report["available"])
        self.assertEqual(report["reason"], "unknown_login")
        self.assertNotIn("未登录", str(report))
        self.assertNotIn("运行 agy login 并", str(report["steps"]))
        self.assertTrue(any(args[0] == self.binary for args in self.calls))

    async def test_offline_login_has_noninteractive_checks_and_explicit_guidance(self):
        self.sandbox_login = self.host_login = 1
        report = await self.probe()
        self.assertFalse(report["available"])
        self.assertEqual(report["reason"], "login")
        self.assertIn("agy login --status", " ".join(report["steps"]))
        self.assertFalse(any(args[-1] == "login" for args in self.calls))

    def test_early_error_uses_isolated_guidance_and_never_echoes_diagnostics(self):
        for reason, expected in (("please sign in", "登录"), ("model handshake", "启动"),
                                 ("quota reached", "额度"), ("permission denied", "权限")):
            stream = gravity._Stream(self.root, self.base, self.events.append, "")
            with self.subTest(reason=reason), self.assertRaisesRegex(gravity.Problem, expected) as error:
                stream(dict(event="result", result=dict(status="ERROR", error=reason + " NOT_PUBLIC")))
            self.assertNotIn("NOT_PUBLIC", str(error.exception))
            self.assertNotIn("运行 agy 登录", str(error.exception))

    async def test_unsafe_workspace_no_unsigned_cli_or_missing_catalog_means_no_success(self):
        self.mode = "no-models"
        self.assertFalse((await self.probe())["available"])
        self.calls.clear()
        self.signature = 1
        self.assertFalse((await self.probe())["available"])
        self.assertTrue(all(a[0] == "/usr/bin/codesign" for a in self.calls))
        self.calls.clear()
        (self.root/".agents").mkdir()
        (self.root/".agents/hooks.json").touch()
        self.assertEqual((await self.probe())["reason"], "workspace")
        self.assertFalse(self.calls)

    async def test_fresh_isolated_turns_preserve_model_and_emit_public_fields(self):
        adapter = self.adapter()
        for _ in range(2):
            self.assertEqual(await adapter.run("NOT_PUBLIC\nEND"), "公开结果")
        self.assertEqual(len(set(self.temps)), 2)
        self.assertTrue(any(e.get("op") == "read" and e["path"] == "main.py" for e in self.events))
        self.assertIn(dict(type="usage", scope="turn", input=2, output=3, total=5, model=MODEL), self.events)
        self.assertTrue(all("--model" in args for args in self.calls if "--no-server" in args))
        await adapter.close()
        with self.assertRaises(gravity.Problem):
            await adapter.run("END")

    async def test_default_and_unrecognized_models_never_substitute(self):
        self.assertEqual(await self.adapter(model="").run("END"), "公开结果")
        self.assertNotIn("--model", self.calls[-1])
        self.assertFalse(any(args[-1] == "models" for args in self.calls))
        self.calls.clear()
        with self.assertRaisesRegex(gravity.Problem, "模型"):
            await self.adapter(model="flash_lite").run("END")
        self.assertFalse(any("--no-server" in args for args in self.calls))

    async def test_mac_uses_same_single_turn_cache_accounting(self):
        self.mode = "cache"
        await self.adapter().run("END")
        self.assertEqual([e for e in self.events if e["type"] == "usage"],
                         [dict(type="usage", scope="turn", input=92, cached=90,
                               output=3, total=95, model=MODEL)])

    async def test_managed_stream_allows_empty_child_statistics_and_blocks_dispatch(self):
        self.mode = "empty-children"
        self.assertEqual(await self.adapter().run("END"), "公开结果")
        self.assertFalse(any(e["type"] == "child" for e in self.events))
        self.assertEqual([e for e in self.events if e["type"] == "usage"],
                         [dict(type="usage", scope="turn", input=2, output=3, total=5, model=MODEL)])
        for self.mode in ("subagent", "invoke"):
            self.events.clear()
            with self.assertRaisesRegex(gravity.Problem, "原生子代理"):
                await self.adapter().run("END")
            self.assertEqual([e["type"] for e in self.events], ["status", "status", "child"])

    async def test_incompatible_spec_injection_or_executable_configuration(self):
        for overrides in (dict(write=True), dict(write=0), dict(ephemeral=False), dict(session=CID),
                          dict(attached=True), dict(model="--dangerously-skip-permissions"),
                          dict(joinOriginal=CID), dict(windowsOwnedSession=True)):
            with self.assertRaises(gravity.Problem):
                self.adapter(**overrides)
        (self.root / ".agents").mkdir()
        (self.root / ".agents/hooks.json").touch()
        with self.assertRaises(gravity.Problem):
            await self.adapter().run("END")
        self.assertFalse(self.calls)

    async def test_refuse_untrusted_old_changed_or_uncontained_cli(self):
        for self.signature, self.version, self.mode in (
                (1, b"1.6.4", "success"), (0, b"1.5.22", "success"), (0, b"1.6.4", "changed")):
            with self.assertRaises(gravity.Problem):
                await self.adapter().run("END")
        with patch.object(gravity, "_SANDBOX", str(self.base / "unavailable")):
            with self.assertRaises(gravity.Problem):
                await self.adapter().run("END")
        self.assertFalse(any("--no-server" in args for args in self.calls))

    async def test_invalid_or_incomplete_turn_is_not_retried(self):
        for self.mode in ("wrong-model", "unsafe", "unsandboxed", "auto", "foreign", "write", "external", "subagent", "error",
                          "missing", "malformed", "nonzero"):
            with self.subTest(mode=self.mode):
                self.calls.clear()
                self.exit = int(self.mode == "nonzero")
                with self.assertRaises(gravity.Problem) as error:
                    await self.adapter().run("END")
                self.assertNotIn("NOT_PUBLIC", str(error.exception))
                self.assertEqual(sum("--no-server" in a for a in self.calls), 1)
        self.assertFalse(any(e["type"] == "usage" for e in self.events))

    async def test_timeout_reaps_process_and_does_not_retry(self):
        self.mode = "waiting"
        with patch.object(gravity, "TURN_LIMIT", 1), self.assertRaisesRegex(gravity.Problem, "超时"):
            await self.adapter(model="").run("END")
        self.assertEqual(sum("--no-server" in a for a in self.calls), 1)

    async def test_cancellation_during_spawn_reaps_even_before_handle_is_returned(self):
        self.mode = "spawn"
        adapter = self.adapter()
        turn = asyncio.create_task(adapter.run("END"))
        await asyncio.wait_for(self.ready.wait(), 5)
        cancel = asyncio.create_task(adapter.cancel())
        await asyncio.sleep(0)
        self.release.set()
        await asyncio.wait_for(cancel, 5)
        with self.assertRaises(asyncio.CancelledError):
            await turn
        self.assertEqual(len(self.processes), 1)

    async def test_interrupt_close_and_caller_cancellation_reap_child(self):
        self.mode = "waiting"
        for op in ("interrupt", "close", "caller"):
            with self.subTest(op=op):
                self.ready.clear()
                adapter = self.adapter()
                turn = asyncio.create_task(adapter.run("END"))
                await asyncio.wait_for(self.ready.wait(), 5)
                with self.assertRaises(gravity.Problem):
                    await adapter.run("END")
                if op == "caller":
                    turn.cancel()
                else:
                    await getattr(adapter, op)()
                with self.assertRaises(asyncio.CancelledError):
                    await turn
                await adapter.close()
                self.assertIsNotNone(self.processes[-1].returncode)
                self.assertFalse(self.temps[-1].exists())


if __name__ == "__main__":
    unittest.main()
