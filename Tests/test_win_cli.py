"""Offline checks for the Windows 10/11 x64 adaptation.

Run from the harness directory:
    python -m unittest discover -s Tests -p 'test_win_cli.py' -v

Most cases are lexical or use temporary fake files, so they also run on
macOS/Linux with ``wincli.IS_WINDOWS`` patched. Cases that need a real
Windows kernel are skipped elsewhere. No network, credentials or real CLI.
"""
from __future__ import annotations

import asyncio
import ctypes
import json
import os
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Engine"))

from adapters import codex, dsh, file_events, wincli, winjob  # noqa: E402

if os.name != "nt":
    from adapters import counter_samples  # Only used by the macOS desktop subscriptions.


WIN = mock.patch.object(wincli, "IS_WINDOWS", True)


def _write(path: Path, text: str = "", executable: bool = False) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    if executable:
        path.chmod(0o755)
    return path


class PathRules(unittest.TestCase):
    def test_local_absolute_windows_forms(self):
        with WIN:
            self.assertTrue(wincli.is_local_absolute("C:\\Users\\me"))
            self.assertTrue(wincli.is_local_absolute("d:/work"))
            for bad in ("C:relative", "\\rooted", "relative\\x", "\\\\server\\share\\x",
                        "\\\\?\\C:\\x", "\\\\.\\pipe\\x", "", "C:\\x\x00"):
                self.assertFalse(wincli.is_local_absolute(bad), bad)

    def test_strip_verbatim(self):
        self.assertEqual(wincli.strip_verbatim("\\\\?\\C:\\p"), "C:\\p")
        self.assertEqual(wincli.strip_verbatim("//?/C:/p"), "C:/p")
        self.assertEqual(wincli.strip_verbatim("\\\\?\\UNC\\s\\p"), "\\\\?\\UNC\\s\\p")

    def test_known_dir_rejects_unexpanded_or_relative(self):
        env = {"APPDATA": '"C:\\Users\\me\\AppData\\Roaming"', "BAD": "%USERPROFILE%\\x",
               "REL": "npm", "UNC": "\\\\srv\\share"}
        with WIN:
            self.assertEqual(wincli.known_dir("APPDATA", env), "C:\\Users\\me\\AppData\\Roaming")
            for name in ("BAD", "REL", "UNC", "MISSING"):
                self.assertIsNone(wincli.known_dir(name, env), name)
            self.assertEqual(wincli.system_root({}), "C:\\Windows")
            self.assertEqual(wincli.system_root({"SystemRoot": "D:\\Win"}), "D:\\Win")

    def test_path_entries_skip_relative_and_variables(self):
        with WIN:
            env = {"PATH": '.;;"C:\\Tools";%LOCALAPPDATA%\\x;bin;C:\\Bin'}
            self.assertEqual(list(wincli._path_entries(env)), ["C:\\Tools", "C:\\Bin"])


class Spawn(unittest.IsolatedAsyncioTestCase):
    @unittest.skipUnless(os.name == "nt" and ctypes.sizeof(ctypes.c_void_p) == 8, "Windows x64 ABI")
    def test_job_limit_struct_matches_x64_abi(self):
        self.assertEqual(ctypes.sizeof(winjob._Limits), 144)
        self.assertEqual(winjob._Limits.flags.offset, 16)
        self.assertEqual(winjob._Limits.ioCounters.offset, 64)

    async def test_windows_launch_suspended_and_hidden_before_assignment(self):
        proc = mock.Mock()
        with (mock.patch.object(winjob, "os", SimpleNamespace(name="nt")),
              mock.patch.object(winjob, "_CREATE_SUSPENDED", 4, create=True),
              mock.patch.object(winjob, "subprocess", SimpleNamespace(CREATE_NO_WINDOW=0x08000000)),
              mock.patch.object(asyncio, "create_subprocess_exec", return_value=proc) as spawn,
              mock.patch.object(winjob, "_attach", create=True) as attach):
            self.assertIs(await winjob.spawn("test.exe", start_new_session=True), proc)
        spawn.assert_awaited_once_with("test.exe", creationflags=0x08000004)
        attach.assert_called_once_with(proc)

    async def test_cancellation_during_launch_reaps_the_suspended_child(self):
        started, release = asyncio.Event(), asyncio.Event()
        proc = mock.Mock()

        async def delayed(*args, **kwargs):
            started.set()
            await release.wait()
            return proc

        with (mock.patch.object(winjob, "os", SimpleNamespace(name="nt")),
              mock.patch.object(winjob, "_CREATE_SUSPENDED", 4, create=True),
              mock.patch.object(winjob, "subprocess", SimpleNamespace(CREATE_NO_WINDOW=0x08000000)),
              mock.patch.object(asyncio, "create_subprocess_exec", side_effect=delayed),
              mock.patch.object(winjob, "_attach", create=True) as attach,
              mock.patch.object(winjob, "stop") as stop):
            task = asyncio.create_task(winjob.spawn("test.exe"))
            await asyncio.wait_for(started.wait(), 3)
            task.cancel()
            release.set()
            with self.assertRaises(asyncio.CancelledError):
                await task
            stop.assert_awaited_once_with(proc)
            attach.assert_not_called()

    async def test_posix_options_unchanged(self):
        with (mock.patch.object(winjob, "os", SimpleNamespace(name="posix")),
              mock.patch.object(asyncio, "create_subprocess_exec") as spawn):
            await winjob.spawn("fake", start_new_session=True)
            spawn.assert_awaited_once_with("fake", start_new_session=True)


class Discovery(unittest.TestCase):
    """Temporary installations only, no real runtime or credential stores."""

    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.base = Path(td.name).resolve()
        self.workspace = self.base / "project"
        self.workspace.mkdir()
        self.env = {"USERPROFILE": str(self.base / "profile"), "APPDATA": str(self.base / "roaming"),
                    "ProgramFiles": str(self.base / "pf"), "LOCALAPPDATA": str(self.base / "local"),
                    "PATH": ""}
        self.node = _write(self.base / "pf" / "nodejs" / "node.exe", executable=True)

    def npm_codex(self, name="@openai/codex"):
        pkg = self.base / "roaming" / "npm" / "node_modules" / "@openai" / "codex"
        _write(pkg / "package.json", json.dumps({"name": name, "version": "1.2.3"}))
        return _write(pkg / "bin" / "codex.js", "// fake")

    def test_standalone_exe_first(self):
        exe = _write(self.base / "profile" / ".local" / "bin" / "codex.exe", executable=True)
        self.npm_codex()
        self.assertEqual(wincli.codex_command(str(self.workspace), self.env), [str(exe)])

    def test_official_npm_package_with_trusted_node(self):
        script = self.npm_codex()
        self.assertEqual(wincli.codex_command(str(self.workspace), self.env),
                         [str(self.node.resolve()), str(script)])

    def test_impostor_package_and_shims_are_ignored(self):
        self.npm_codex(name="codex-impostor")
        tools = self.base / "tools"
        _write(tools / "codex.cmd", "@echo off", executable=True)
        _write(tools / "codex.ps1", "", executable=True)
        self.env["PATH"] = os.pathsep.join([".", str(tools)])
        self.assertIsNone(wincli.codex_command(str(self.workspace), self.env))

    def test_no_program_from_project_or_cwd(self):
        inside = _write(self.workspace / "bin" / "codex.exe", executable=True)
        here = self.base / "here"
        _write(here / "codex.exe", executable=True)
        self.env["PATH"] = os.pathsep.join([str(inside.parent), str(here)])
        old = os.getcwd()
        os.chdir(here)
        try:
            self.assertIsNone(wincli.codex_command(str(self.workspace), self.env))
        finally:
            os.chdir(old)
        self.assertEqual(wincli.codex_command(str(self.workspace), self.env), [str(here / "codex.exe")])

    def test_npm_package_without_node_is_not_used(self):
        self.npm_codex()
        self.node.unlink()
        self.assertIsNone(wincli.codex_command(str(self.workspace), self.env))

    def test_codex_env_excludes_project_and_inherited_preloads(self):
        tools = self.base / "tools"
        env = self.env | dict(PATH=os.pathsep.join([str(self.workspace), str(tools)]),
                              SystemRoot=str(self.base / "system"), NODE_OPTIONS="private",
                              COMSPEC=str(self.workspace / "cmd.exe"), PRIVATE_SENTINEL="private")
        output = wincli.codex_env(str(self.workspace), env)
        self.assertEqual(output["PATH"], str(tools))
        self.assertNotIn("NODE_OPTIONS", output)
        self.assertNotIn("PRIVATE_SENTINEL", output)
        self.assertNotIn(str(self.workspace), output["COMSPEC"])
        for field in ("CODEX_HOME", "TEMP", "TMP", "SystemRoot"):
            with self.assertRaises(OSError):
                wincli.codex_env(str(self.workspace), env | {field: str(self.workspace / "sensitive")})

    def test_official_script_checks_layout_and_name(self):
        pkg = self.base / "roaming" / "npm" / "node_modules" / "@deepseek-ai" / "dsh"
        _write(pkg / "package.json", json.dumps({"name": "@deepseek-ai/dsh", "version": "0.3.0"}))
        script = _write(pkg / "lib" / "bin.js")
        found = wincli.official_script(script, "@deepseek-ai/dsh", ("lib", "bin.js"))
        self.assertEqual(found, (script, "0.3.0"))
        self.assertIsNone(wincli.official_script(script, "@other/dsh", ("lib", "bin.js")))
        self.assertIsNone(wincli.official_script(pkg / "package.json", "@deepseek-ai/dsh", ("lib", "bin.js")))
        self.assertIsNone(wincli.official_script(pkg / "missing.js", "@deepseek-ai/dsh", ("lib", "bin.js")))


class DshWindows(unittest.IsolatedAsyncioTestCase):
    def dirs(self, root):
        return {k: os.path.join(root, k) for k in (
            "home", "appdata", "localappdata", "dsh", "tmp", "config", "cache", "data", "state", "runtime")}

    def test_private_environment(self):
        with mock.patch.dict(os.environ, {"HIVEMIND_LEAK_SENTINEL": "x", "DEEPSEEK_API_KEY": "outer"}):
            env = dsh.Adapter._windows_env(self.dirs("R"), "C:\\Program Files\\nodejs\\node.exe",
                                           "sk-test", "C:\\Windows")
        self.assertEqual(env["PATH"], "C:\\Program Files\\nodejs;C:\\Windows\\System32")
        self.assertEqual((env["SYSTEMROOT"], env["WINDIR"]), ("C:\\Windows", "C:\\Windows"))
        self.assertEqual(env["DEEPSEEK_API_KEY"], "sk-test")
        self.assertEqual(env["USERPROFILE"], env["HOME"])
        self.assertEqual(env["TEMP"], env["TMP"])
        self.assertNotIn("HIVEMIND_LEAK_SENTINEL", env)
        self.assertNotIn("outer", env.values())
        for key in ("APPDATA", "LOCALAPPDATA", "TEMP", "USERPROFILE", "DSH_HOME"):
            self.assertTrue(env[key].startswith("R"), key)

    def test_prepare_without_fchmod(self):
        with tempfile.TemporaryDirectory() as root, WIN:
            saved = getattr(os, "fchmod", None)
            if saved is not None:
                del os.fchmod
            try:
                dirs = dsh.Adapter._prepare(root, "deepseek-flash")
            finally:
                if saved is not None:
                    os.fchmod = saved
            for key in ("appdata", "localappdata", "home", "tmp", "work"):
                self.assertTrue(os.path.isdir(dirs[key]), key)
                self.assertTrue(os.path.realpath(dirs[key]).startswith(os.path.realpath(root)))
            with open(dirs["patch"], "rb") as fh:
                raw = fh.read()
            self.assertNotIn(b"\r\n", raw)
            self.assertEqual(json.loads(raw), dsh.build_patch("deepseek-flash"))

    def test_settings_reject_shims_missing_node_and_project_scripts(self):
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw).resolve()
            project = base / "project"
            project.mkdir()
            node = _write(base / "nodejs/node.exe")
            package = json.dumps(dict(name="@deepseek-ai/dsh", version="0.3.0"))
            script = _write(base / "dsh/lib/bin.js")
            _write(base / "dsh/package.json", package)
            local = _write(project / "dsh/lib/bin.js")
            _write(project / "dsh/package.json", package)

            def settings(path, executable):
                cfg = dict(path=str(path), node=str(executable), apiKey="synthetic")
                return dsh.Adapter(str(project), dict(settings=cfg), lambda e: None)._settings()

            with (WIN, mock.patch.object(wincli, "node_candidates", return_value=[node]),
                  mock.patch.object(wincli, "is_local_absolute", side_effect=os.path.isabs)):
                self.assertEqual(settings(script, node)["node"], str(node))
                for path, exe in ((base / "dsh.cmd", node), (base / "dsh.ps1", node),
                                  (script, ""), (script, base / "untrusted/node.exe"), (local, node)):
                    with self.assertRaises(Exception):
                        settings(path, exe)
                _write(base / "dsh/package.json", json.dumps(dict(name="fake", version="1")))
                with self.assertRaises(Exception):
                    settings(script, node)

    async def test_terminate_uses_common_job_and_releases_clean_exit(self):
        adapter = dsh.Adapter("/fake", {}, lambda e: None)
        proc = mock.Mock(returncode=None)
        with WIN, mock.patch.object(winjob, "stop") as stop, mock.patch.object(winjob, "release") as release:
            await adapter._terminate(proc)
            stop.assert_awaited_once_with(proc)
            proc.returncode = 0
            await adapter._terminate(proc)
            release.assert_called_once_with(proc)

    async def test_project_temp_is_rejected_before_dsh_start(self):
        with (tempfile.TemporaryDirectory() as root, WIN,
              mock.patch.object(tempfile, "gettempdir", return_value=root),
              mock.patch.object(winjob, "spawn") as spawn):
            adapter = dsh.Adapter(root, {}, lambda e: None)
            with self.assertRaisesRegex(dsh._DshError, "临时目录"):
                await adapter._run_turn("test", {})
            spawn.assert_not_awaited()

    async def test_prompt_is_sent_only_to_isolated_child_and_key_stays_out_of_argv(self):
        with tempfile.TemporaryDirectory() as raw:
            base = Path(raw).resolve()
            events = []
            adapter = dsh.Adapter(str(base), {}, events.append)
            config = dict(node=str(base / "node.exe"), path=str(base / "lib/bin.js"),
                          model="deepseek-flash", key="synthetic")
            out = asyncio.StreamReader()
            def reply(_):
                out.feed_data(b'{"type":"session","sessionId":"mock"}\n'
                              b'{"type":"final","sessionId":"mock","text":"ok","reason":{"kind":"completed"}}\n')
                out.feed_eof()

            proc = mock.Mock(returncode=0, stdout=out, wait=mock.AsyncMock(return_value=0))
            proc.stdin.write.side_effect = reply
            proc.stdin.drain = mock.AsyncMock()
            with (WIN, mock.patch.object(adapter, "_settings", return_value=config),
                  mock.patch.object(winjob, "spawn", return_value=proc) as spawn,
                  mock.patch.object(winjob, "release") as release):
                self.assertEqual(await adapter.run("private prompt"), "ok")
                argv, opts = spawn.await_args
                self.assertEqual(argv[:2], (config["node"], config["path"]))
                self.assertNotIn("synthetic", str(argv))
                self.assertNotIn("private prompt", str(argv))
                self.assertNotIn("shell", opts)
                self.assertEqual(opts["env"]["DEEPSEEK_API_KEY"], "synthetic")
                self.assertFalse(Path(opts["cwd"]).is_relative_to(base))
                self.assertTrue(release.called)
                proc.stdin.write.assert_called_once_with(b"private prompt\n")
                self.assertNotIn("synthetic", str(events))


class FileEventsWindows(unittest.TestCase):
    def test_accepts_local_paths_as_forward_slashes(self):
        self.assertEqual(file_events.windows_path("C:\\proj\\src\\a.py"), "C:/proj/src/a.py")
        self.assertEqual(file_events.windows_path("src\\sub/a.py"), "src/sub/a.py")
        self.assertEqual(file_events.windows_path("\\\\?\\C:\\proj\\a.py"), "C:/proj/a.py")

    def test_rejects_ambiguous_or_aliased_names(self):
        for bad in ("\\\\server\\share\\a.py", "\\\\?\\UNC\\srv\\a", "\\\\.\\pipe\\x", "C:a.py",
                    "\\a.py", "a.py:secret", "a.py.", "a.py ", "NUL", "con.txt", "src\\COM1.log",
                    "..\\a.py", "src\\..\\..\\a", "PROGRA~1\\x", "%APPDATA%\\x", "src\\", "a|b",
                    "D:\\x\\.CODEX.\\auth.json", "", None):
            self.assertIsNone(file_events.windows_path(bad), bad)

    def test_posix_still_rejects_backslash(self):
        with tempfile.TemporaryDirectory() as root, mock.patch.object(file_events, "_WINDOWS", False):
            self.assertIsNone(file_events.relative_file(root, "src\\a.py"))

    def test_link_detection_uses_name_surrogate_tags_only(self):
        self.assertTrue(file_events._link(mock.Mock(st_reparse_tag=0xA000000C)))   # symlink
        self.assertTrue(file_events._link(mock.Mock(st_reparse_tag=0xA0000003)))   # junction
        self.assertFalse(file_events._link(mock.Mock(st_reparse_tag=0x9000001A)))  # OneDrive placeholder
        self.assertFalse(file_events._link(os.stat_result((0,) * 10)))


@unittest.skipIf(os.name == "nt", "desktop counters are macOS only")
class CountersWindows(unittest.TestCase):
    def test_read_without_pread(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root, "x.jsonl")
            path.write_bytes(b"0123456789")
            fd = os.open(path, os.O_RDONLY)
            try:
                with mock.patch.object(os, "pread", None, create=True):
                    self.assertEqual(counter_samples._read_at(fd, 4, 3), b"3456")
            finally:
                os.close(fd)

    def test_owner_check_skipped_only_on_windows(self):
        info = mock.Mock(st_uid=12345678)
        with mock.patch.object(counter_samples, "_WINDOWS", True):
            self.assertTrue(counter_samples._owned(info))
        if hasattr(os, "getuid") and not counter_samples._WINDOWS:
            self.assertFalse(counter_samples._owned(info))


class CodexWindows(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        td = tempfile.TemporaryDirectory()
        self.addCleanup(td.cleanup)
        self.root = str(Path(td.name).resolve())

    def test_missing_cli_message(self):
        with WIN, mock.patch.object(wincli, "codex_command", return_value=None):
            with self.assertRaisesRegex(codex.CodexError, "npm"):
                codex._command(self.root)
        with WIN, mock.patch.object(wincli, "codex_command", return_value=["C:\\n\\node.exe", "C:\\c.js"]):
            self.assertEqual(codex._command(self.root), ["C:\\n\\node.exe", "C:\\c.js"])

    tid = "0b6f3a51-5f73-4c4e-9a0c-2f7b6f2b3d11"

    def test_no_lock_probe_or_desktop_session_projection(self):
        with WIN, mock.patch("os.open", side_effect=AssertionError("probe")):
            self.assertIsNone(codex._writer_busy(Path(self.root), self.tid))
            with self.assertRaisesRegex(codex.CodexError, "Windows"):
                codex._session_row(None, {"id": self.tid})

    async def test_discover_never_lists_any_sessions_or_touches_desktop(self):
        async def respond(method, params, *args):
            if method == "model/list":
                return {"data": [{"model": "test-model", "isDefault": True}]}
            if method == "account/rateLimits/read":
                return {"rateLimits": {"primary": {"usedPercent": 17}}}
            self.fail(method)

        rpc = mock.Mock(workspace=self.root, start=mock.AsyncMock(), close=mock.AsyncMock(),
                        call=mock.AsyncMock(side_effect=respond))
        with WIN, mock.patch.object(codex, "_RPC", return_value=rpc):
            report = await codex.discover(self.root)
            self.assertTrue(report["available"], report)
            self.assertEqual(report["defaultModel"], "test-model")
            self.assertEqual(report["limits"][0]["percent"], 17)
            self.assertEqual(report["sessions"], [])
            with self.assertRaisesRegex(codex.CodexError, "Windows"):
                await codex.inspect_session(self.root, self.tid)
            with self.assertRaisesRegex(codex.CodexError, "Windows"):
                await codex.watch_status(self.root, self.tid, lambda e: None)
            rpc.start.assert_awaited_once()
            rpc.close.assert_awaited_once()

    def test_external_or_unattributed_session_rejected_before_start(self):
        with WIN, mock.patch.object(codex, "_RPC") as rpc:
            for fields in ({}, {"attached": False}, {"attached": True, "windowsOwnedSession": self.tid},
                           {"attached": False, "windowsOwnedSession": "wrong-id"}):
                with self.assertRaisesRegex(codex.CodexError, "Windows"):
                    codex.Adapter(self.root, {"session": self.tid, **fields}, lambda e: None)
            rpc.assert_not_called()

    async def test_owned_thread_roundtrip_resume_and_writer_conflict_are_scoped(self):
        # Simulate only the app-server's typed public responses, never a real client.
        with WIN, mock.patch.object(wincli, "is_local_absolute", side_effect=os.path.isabs):
            for case in ("start", "resume", "busy", "foreign", "wrong-root", "bad-sandbox", "reject"):
                with self.subTest(case=case):
                    calls, out = [], []
                    spec = {"attached": False, "forkOnConflict": True}
                    if case not in ("start", "reject"):
                        spec.update(session=self.tid, windowsOwnedSession=self.tid)
                    a = codex.Adapter(self.root, spec, out.append)
                    if case == "reject":
                        a.emit = mock.Mock(side_effect=ValueError("rejected"))
                        a.rpc.close = close = mock.AsyncMock()
                    a.rpc.home = Path(self.root)
                    a.rpc.start = mock.AsyncMock()

                    async def call(method, params):
                        calls.append(method)
                        if method == "thread/list":
                            self.assertTrue(params["currentAccountOnly"] and params["useStateDbOnly"])
                            self.assertEqual(params["cwd"], self.root)
                            self.assertEqual(params["includedThreadIds"], [self.tid])
                            self.assertEqual(params["sourceKinds"], ["appServer"])
                            self.assertEqual(params["limit"], 1)
                            return {"data": [dict(id=self.tid, cwd=self.root,
                                              source="cli" if case == "foreign" else "appServer")]}
                        if method in ("thread/resume", "thread/start"):
                            if method == "thread/resume":
                                self.assertEqual(params["threadId"], self.tid)
                                self.assertTrue(params["excludeTurns"])
                            if case == "busy":
                                raise codex._OwnedElsewhere()
                            return dict(thread=dict(id=self.tid, cwd=self.root, status={"type": "idle"},
                                                   canAcceptDirectInput=True, source="appServer"),
                                        cwd=self.root, runtimeWorkspaceRoots=[] if case == "wrong-root" else [self.root],
                                        approvalPolicy="never", sandbox=dict(type="readOnly",
                                                                            networkAccess=case == "bad-sandbox"))
                        if method == "turn/start":
                            self.assertEqual(params["threadId"], self.tid)
                            self.assertEqual(params["approvalPolicy"], "never")
                            self.assertEqual(params["sandboxPolicy"], dict(type="readOnly", networkAccess=False))
                            a._event("turn/started", dict(threadId=self.tid, turn=dict(id="t")))
                            a._event("item/completed", dict(threadId=self.tid, turnId="t",
                                     item=dict(type="agentMessage", phase="final_answer", text="ok")))
                            a._event("turn/completed", dict(threadId=self.tid, turn=dict(id="t", status="completed")))
                            return dict(turn=dict(id="t"))
                        self.fail(method)

                    a.rpc.call = call
                    try:
                        if case in ("start", "resume"):
                            self.assertEqual(await asyncio.wait_for(a.run_hive("test", "policy", ""), 1), "ok")
                            self.assertIn(dict(type="session", id=self.tid), out)
                            self.assertEqual(calls[-1], "turn/start")
                            self.assertEqual("thread/list" in calls, case == "resume")
                        elif case == "reject":
                            with self.assertRaisesRegex(ValueError, "rejected"):
                                await a.run("never send")
                            close.assert_awaited_once()
                            self.assertFalse(a._owned or a.session)
                            self.assertEqual(calls, ["thread/start"])
                        else:
                            with self.assertRaises(codex.CodexError):
                                await asyncio.wait_for(a.run("never send"), 1)
                            self.assertNotIn("turn/start", calls)
                            self.assertFalse(any(e["type"] == "session" for e in out))
                        with self.assertRaisesRegex(codex.CodexError, "Windows"):
                            await a.observe()
                        self.assertNotIn("thread/queue/add", calls)
                        self.assertNotIn("thread/fork", calls)
                    finally:
                        await a.close()

    async def test_rpc_uses_hidden_job_and_forces_shutdown_on_timeout(self):
        for hang in (False, True):
            proc = mock.Mock()
            proc.wait = mock.AsyncMock(side_effect=TimeoutError if hang else None, return_value=0)
            rpc = codex._RPC(self.root)
            rpc._read = mock.AsyncMock()
            rpc._send = mock.AsyncMock()
            rpc.call = mock.AsyncMock(return_value={"codexHome": self.root})
            with (WIN, mock.patch.object(codex, "_command", return_value=["node.exe", "codex.js"]),
                  mock.patch.object(wincli, "codex_env", return_value={"PATH": ""}),
                  mock.patch.object(winjob, "spawn", return_value=proc) as spawn,
                  mock.patch.object(winjob, "stop") as stop,
                  mock.patch.object(winjob, "release") as release):
                await rpc.start()
                argv, options = spawn.await_args
                self.assertEqual(argv[:4], ("node.exe", "codex.js", "app-server", "--stdio"))
                self.assertNotIn("shell", options)
                self.assertNotEqual(options["cwd"], self.root)
                await rpc.close()
                self.assertEqual(stop.await_count, int(hang))
                release.assert_called_once_with(proc)
                proc.stdin.close.assert_called_once()

    def test_posix_directory_comparison_unchanged(self):
        with mock.patch.object(wincli, "IS_WINDOWS", False):
            self.assertTrue(codex._same_dir(self.root, self.root, resolve=False))
            self.assertFalse(codex._same_dir(self.root + "/", self.root, resolve=False))
            self.assertTrue(codex._same_dir(self.root + "/.", self.root))
            self.assertFalse(codex._same_dir(None, self.root))


if __name__ == "__main__":
    unittest.main()
