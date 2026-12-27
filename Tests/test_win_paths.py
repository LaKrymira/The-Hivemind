"""Windows path rules, plus cross-platform checks that POSIX behaviour is unchanged.

Windows rules are exercised on every host by patching ``winpaths.WINDOWS``; tests that
need real links skip when the host cannot create them.
"""
from contextlib import nullcontext
import asyncio
import json
import os
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import tracemalloc
from types import SimpleNamespace
import unittest
from unittest.mock import patch

ENGINE = Path(__file__).resolve().parents[1] / "Engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

import common  # noqa: E402
import handbook  # noqa: E402
import project  # noqa: E402
import winpaths  # noqa: E402

NT = os.name == "nt"


def as_windows():
    return patch.object(winpaths, "WINDOWS", True)


def no_getuid(windows=True):
    if not windows:
        return nullcontext()
    return patch.object(os, "getuid", side_effect=AssertionError("getuid on Windows"), create=True)


class Folder(unittest.TestCase):
    def modes(self):
        # POSIX mode calls getuid/O_NOFOLLOW, so it only runs on a POSIX host.
        return (True,) if NT else (False, True)

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name).resolve()

    def link(self, source, target, directory=False):
        try:
            os.symlink(target, source, target_is_directory=directory)
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"symlinks unavailable: {error}")


class TestNames(unittest.TestCase):
    def test_windows_rejects_aliases_streams_devices_and_backslashes(self):
        for name in ("a\\b.py", "..\\x", "src\\..\\.env", "C:/x.py", "C:x.py", "a.txt:Zone.Identifier",
                     "src/.env::$DATA", "CON", "src/nul.txt", "COM1.md", "lpt\u00b9", "aux .log", "conin$",
                     "file.", "dir /a.py", ".ENV", ".Env.local", ".Git/config", "Node_Modules/x.js",
                     "GIT~1/config", "ENV~1", "src/SECRET~2.JSO", "_netrc", ".git-credentials", "id.PFX",
                     "key.ppk", "/abs.py", "a/./b", "a/../b", "x<y", "q?.md"):
            with self.subTest(name=name):
                self.assertFalse(project.allowed(name, windows=True))

    def test_windows_keeps_ordinary_names(self):
        for name in ("src/écran 文 件.py", "docs/readme.md", "console.py", "a.b.c", "com10.txt",
                     "nullable/x.ts", "tilde~name.md", ".gitignore", "README"):
            with self.subTest(name=name):
                self.assertTrue(project.allowed(name, windows=True))

    def test_posix_rules_unchanged(self):
        # macOS stores these literally; behaviour must not change there.
        for name in ("a\\b.py", "a:b.txt", "CON", "file.", ".Git/config"):
            self.assertTrue(project.allowed(name, windows=False), name)
        for name in (".env", ".git/config", "../x", "/abs", "x.pem"):
            self.assertFalse(project.allowed(name, windows=False), name)

    def test_local_absolute_and_project_root(self):
        for value in ("C:\\proj", "d:/work/app", "C:\\Users\\JOHNDO~1\\AppData\\Local"):
            self.assertTrue(winpaths.local_absolute(value), value)
        for value in ("\\\\server\\share\\p", "//server/share", "\\\\?\\C:\\p", "\\\\.\\PhysicalDrive0",
                      "\\\\?\\UNC\\srv\\s", "C:proj", "/proj", "proj", "C:\\a:stream", "C:\\a\\CON",
                      "C:\\a\\nul.txt", "C:\\a\\..\\b", "C:\\a.\\b", None):
            self.assertFalse(winpaths.local_absolute(value), value)
        home = "C:\\Users\\me"
        self.assertTrue(winpaths.project_root_ok("C:\\Users\\me\\proj", home))
        self.assertTrue(winpaths.project_root_ok("D:\\work", home))
        for value in ("C:\\", "D:\\", "c:\\users\\ME", "C:\\Users", "\\\\server\\share\\proj"):
            self.assertFalse(winpaths.project_root_ok(value, home), value)

    def test_reparse_attribute_detected(self):
        folder = SimpleNamespace(st_mode=stat.S_IFDIR, st_file_attributes=stat.FILE_ATTRIBUTE_REPARSE_POINT)
        self.assertTrue(winpaths.is_reparse(folder))
        self.assertFalse(winpaths.is_reparse(SimpleNamespace(st_mode=stat.S_IFREG, st_file_attributes=0x20)))
        self.assertTrue(winpaths.is_reparse(SimpleNamespace(st_mode=stat.S_IFLNK)))


class TestHome(unittest.TestCase):
    def test_windows_default_and_override(self):
        local = "C:\\Users\\me\\AppData\\Local"
        self.assertEqual(winpaths.home_location({"LOCALAPPDATA": local}), local + "\\The Hivemind")
        self.assertEqual(winpaths.home_location({"LOCALAPPDATA": local, "SWARM_STUDIO_HOME": "D:/hive/data"}),
                         "D:\\hive\\data")
        for unsafe in ("\\\\server\\share\\hive", "\\\\?\\C:\\hive", "relative\\hive"):
            self.assertEqual(winpaths.home_location({"LOCALAPPDATA": local, "SWARM_STUDIO_HOME": unsafe}),
                             local + "\\The Hivemind", unsafe)

    @unittest.skipIf(NT, "POSIX default")
    def test_posix_default_unchanged(self):
        with patch.dict(os.environ, {}, clear=False):
            os.environ.pop("SWARM_STUDIO_HOME", None)
            self.assertEqual(winpaths.default_home(), Path("~/.local/share/swarm-studio").expanduser())
            os.environ["SWARM_STUDIO_HOME"] = "~/custom-hive"
            self.assertEqual(winpaths.default_home(), Path("~/custom-hive").expanduser())


class TestStorage(Folder):
    def test_atomic_closes_before_replace_and_leaves_no_temp(self):
        target = self.root / "state" / "p.json"
        for windows in self.modes():
            with patch.object(winpaths, "WINDOWS", windows), no_getuid(windows):
                common.atomic(target, {"text": "a\r\nb", "n": windows})
            self.assertEqual(json.loads(target.read_text(encoding="utf8")), {"text": "a\r\nb", "n": windows})
            self.assertEqual([p.name for p in target.parent.iterdir()], ["p.json"])

    def test_windows_private_folder_refuses_links_without_getuid(self):
        real = self.root / "real"
        with as_windows(), no_getuid():
            common.private_folder(real)
            self.assertTrue(real.is_dir())
        self.link(self.root / "alias", real, directory=True)
        with as_windows(), no_getuid(), self.assertRaises(ValueError):
            common.private_folder(self.root / "alias")


class TestHandbookFiles(Folder):
    def test_crlf_input_is_stored_once_and_read_back_as_lf(self):
        for windows in self.modes():
            with self.subTest(windows=windows), patch.object(winpaths, "WINDOWS", windows):
                path = self.root / f"book-{windows}.md"
                body = handbook._body("# 标题\r\n\r\n第一行\r\n第二行", 2400)
                self.assertNotIn("\r", body)
                with no_getuid(windows):
                    handbook._replace(path, body + "\n", None)
                    self.assertNotIn(b"\r", path.read_bytes())
                    path.write_bytes(b"\xef\xbb\xbfa\r\nb\r\n")
                    self.assertEqual(handbook._read(path), "a\nb\n")

    def test_failed_replace_keeps_file_and_removes_temp(self):
        for windows in self.modes():
            with self.subTest(windows=windows), patch.object(winpaths, "WINDOWS", windows):
                folder = self.root / f"f{windows}"
                folder.mkdir()
                path = folder / "x.md"
                path.write_text("old\n", encoding="utf8")
                with no_getuid(windows), self.assertRaises(ValueError):
                    handbook._replace(path, "new\n", "not what is on disk")
                self.assertEqual(path.read_text(encoding="utf8"), "old\n")
                self.assertEqual([p.name for p in folder.iterdir()], ["x.md"])

    def test_link_and_hard_link_refused(self):
        target = self.root / "other.md"
        target.write_text("RESTRICTED", encoding="utf8")
        hard = self.root / "hard.md"
        try:
            os.link(target, hard)
        except OSError as error:
            self.skipTest(f"hard links unavailable: {error}")
        for windows in self.modes():
            with patch.object(winpaths, "WINDOWS", windows), self.assertRaises(ValueError):
                handbook._read(hard)
        self.link(self.root / "soft.md", target)
        for windows in self.modes():
            with patch.object(winpaths, "WINDOWS", windows), self.assertRaises(ValueError):
                handbook._read(self.root / "soft.md")
        self.assertEqual(target.read_text(encoding="utf8"), "RESTRICTED")


class TestOpenRegular(Folder):
    def test_windows_open_checks_identity(self):
        path = self.root / "a.txt"
        path.write_bytes(b"hello")
        fd = winpaths.open_regular(path, windows=True)
        with os.fdopen(fd, "rb") as stream:
            self.assertEqual(stream.read(), b"hello")
        with self.assertRaises(FileNotFoundError):
            winpaths.open_regular(self.root / "missing", windows=True)
        with self.assertRaises(OSError):
            winpaths.open_regular(self.root, windows=True)
        other = self.root / "b.txt"
        other.write_bytes(b"other")
        swapped = os.lstat(other)  # Simulate the entry being swapped between lstat and open.
        with patch.object(winpaths.os, "lstat", return_value=swapped), self.assertRaises(OSError):
            winpaths.open_regular(path, windows=True)

    def test_windows_open_refuses_link(self):
        target = self.root / "t.txt"
        target.write_bytes(b"x")
        self.link(self.root / "l.txt", target)
        with self.assertRaises(OSError):
            winpaths.open_regular(self.root / "l.txt", windows=True)


class TestSignatures(Folder):
    def build(self):
        (self.root / "dir").mkdir()
        (self.root / "a.txt").write_text("a")
        (self.root / "dir" / "b.txt").write_text("b")
        (self.root / "plain").write_text("not a folder")

    def test_portable_signatures_stat_known_names_only(self):
        self.build()
        names = {"a.txt", "dir/b.txt", "missing.txt", "gone/x.txt", "plain/x.txt", "dir", ".env"}
        result = project._signatures_portable(str(self.root), names)
        self.assertEqual(result["a.txt"][2], 1)
        self.assertEqual(result["dir/b.txt"][2], 1)
        self.assertEqual((result["missing.txt"], result["gone/x.txt"]), ((), ()))
        self.assertNotIn("plain/x.txt", result)
        self.assertNotIn("dir", result)
        self.assertNotIn(".env", result)
        self.assertEqual(project._signatures_portable(str(self.root), set()), {})

    def test_portable_signatures_never_follow_links(self):
        self.build()
        self.link(self.root / "ldir", self.root / "dir", directory=True)
        self.link(self.root / "l.txt", self.root / "a.txt")
        result = project._signatures_portable(str(self.root), {"ldir/b.txt", "l.txt", "a.txt"})
        self.assertEqual(set(result), {"a.txt"})

    @unittest.skipIf(NT, "dir_fd implementation is POSIX only")
    def test_portable_matches_posix_implementation(self):
        self.build()
        self.link(self.root / "ldir", self.root / "dir", directory=True)
        names = {"a.txt", "dir/b.txt", "missing.txt", "gone/x", "plain/x", "ldir/b.txt", "dir"}
        self.assertEqual(project._signatures_portable(str(self.root), names),
                         project._signatures(str(self.root), names))

    def test_windows_dispatch_avoids_dir_fd(self):
        self.build()
        with as_windows(), patch.object(project.os, "open", side_effect=AssertionError("os.open")):
            self.assertIn("a.txt", project._signatures(str(self.root), {"a.txt"}))


class TestGit(Folder):
    def output(self, source):
        cmd = [sys.executable, "-I", "-S", "-B", "-c", source]
        env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
        with patch.object(project, "_git_command", return_value=(cmd, str(self.root), env, 0)):
            return project._git(str(self.root), "diff", cap=64000)

    def test_large_git_output_is_bounded_and_failed_commands_never_return_a_prefix(self):
        script = "import sys; sys.stdout.buffer.write(b'x' * (8 * 1024 * 1024))"
        measuring = not tracemalloc.is_tracing()
        if measuring:
            tracemalloc.start()
        try:
            self.assertEqual(self.output(script), "x" * 64000)
            if measuring:
                # Generous headroom for the OS pipe and Python runtime. A full
                # capture would need at least the entire eight MiB in Python.
                self.assertLess(tracemalloc.get_traced_memory()[1], 4 * 1024 * 1024)
        finally:
            if measuring:
                tracemalloc.stop()
        self.assertIsNone(self.output(script + "; sys.exit(2)"))

    def test_git_deadline_covers_read_and_exit_after_closed_pipe(self):
        with patch.object(project, "GIT_TIMEOUT", .2):
            for prefix in ("", "import os; os.close(1); "):
                with self.subTest(prefix=prefix):
                    self.assertIsNone(self.output(prefix + "import time; time.sleep(5)"))

    def test_status_keeps_only_complete_visible_rows(self):
        (self.root / ".git").mkdir()
        output = " M .env\x00MM doc.txt\x00?? folder/\x00 M cut"
        with patch("project._git", return_value=output):
            self.assertEqual(project.status(str(self.root)), {"doc.txt": "MM", "folder": "??"})
        output = " M .env\x00" + "".join(f" M f{i}.py\x00" for i in range(500))
        with patch("project._git", return_value=output):
            self.assertEqual(list(project.status(str(self.root))), [f"f{i}.py" for i in range(320)])

    @unittest.skipIf(NT, "Native Windows capture is already exercised above")
    def test_async_pipe_path_on_posix(self):
        def capture(source):
            cmd = [sys.executable, "-I", "-S", "-B", "-c", source]
            return asyncio.run(project._capture_windows(cmd, 4, cwd=self.root, stdin=subprocess.DEVNULL,
                                                        stdout=subprocess.PIPE, stderr=subprocess.DEVNULL))
        script = "import sys; sys.stdout.buffer.write(b'abcdef' * 50000)"
        self.assertEqual(capture(script), b"abcd")
        self.assertIsNone(capture(script + "; sys.exit(2)"))
        with patch.object(project, "GIT_TIMEOUT", .2), self.assertRaises(TimeoutError):
            capture("import time; time.sleep(5)")

    def test_trusted_git_locations_only(self):
        env = {"ProgramW6432": "C:\\Program Files", "ProgramFiles(x86)": "C:\\Program Files (x86)",
               "LOCALAPPDATA": "C:\\Users\\me\\AppData\\Local", "PATH": "C:\\proj"}
        present = {"C:\\Program Files (x86)\\Git\\cmd\\git.exe"}
        self.assertEqual(winpaths.git_executable("C:\\proj", env, present.__contains__),
                         "C:\\Program Files (x86)\\Git\\cmd\\git.exe")
        user = "C:\\Users\\me\\AppData\\Local\\Programs\\Git\\bin\\git.exe"
        self.assertEqual(winpaths.git_executable("C:\\proj", env, {user}.__contains__), user)
        self.assertIsNone(winpaths.git_executable("C:\\proj", env, lambda p: False))
        # A project folder that happens to contain a Git install is never used.
        self.assertIsNone(winpaths.git_executable("C:\\Users\\me\\AppData\\Local\\Programs", env,
                                                  {user}.__contains__))
        self.assertIsNone(winpaths.git_executable(None, {"ProgramFiles": "\\\\srv\\share"},
                                                  lambda p: p.startswith("\\\\")))

    def run_git(self, windows, exe="C:\\Program Files\\Git\\cmd\\git.exe"):
        calls = []

        def fake(cmd, **kw):
            calls.append((cmd, kw))
            return b""
        with patch.object(winpaths, "WINDOWS", windows), \
                patch.object(winpaths, "git_executable", return_value=exe), \
                patch.object(project, "_capture_git", fake), \
                patch.dict(os.environ, {"GIT_DIR": "/elsewhere", "GIT_EXTERNAL_DIFF": "evil"}):
            self.assertEqual(project._git(str(self.root), "status"), "")
        return calls[0]

    def test_windows_git_command(self):
        exe = "C:\\Program Files\\Git\\cmd\\git.exe"
        cmd, kw = self.run_git(True, exe)
        self.assertEqual(cmd[:3], [exe, "-C", str(self.root)])
        self.assertEqual(kw["cwd"], os.path.dirname(exe))
        self.assertNotEqual(kw["cwd"], str(self.root))
        env = kw["env"]
        self.assertNotIn("GIT_DIR", env)
        self.assertNotIn("GIT_EXTERNAL_DIFF", env)
        self.assertEqual((env["GIT_TERMINAL_PROMPT"], env["GCM_INTERACTIVE"]), ("0", "never"))
        self.assertEqual(env["GIT_CONFIG_GLOBAL"], "/dev/null")
        for option in ("core.fsmonitor=false", "credential.helper=", "protocol.allow=never"):
            self.assertIn(option, cmd)
        self.assertIs(kw["stdin"], subprocess.DEVNULL)

    @unittest.skipIf(NT, "POSIX command")
    def test_posix_git_command_unchanged(self):
        cmd, kw = self.run_git(False)
        self.assertEqual(cmd[0], "/usr/bin/git")
        self.assertEqual(kw["cwd"], str(self.root))
        self.assertEqual(kw["env"]["GIT_CONFIG_NOSYSTEM"], "1")
        self.assertNotIn("creationflags", kw)
        self.assertNotIn("-C", cmd)

    def test_without_git_plain_folder_still_previews(self):
        (self.root / ".git").mkdir()
        (self.root / "notes.md").write_text("plain text", encoding="utf8")
        with as_windows(), no_getuid(), patch.object(winpaths, "git_executable", return_value=None), \
                patch.object(project, "_capture_git", side_effect=AssertionError("ran git")):
            self.assertIsNone(project.status(str(self.root)))
            shown = project.preview(str(self.root), "notes.md")
        self.assertEqual((shown["kind"], shown["text"]), ("当前内容", "plain text"))

    def test_windows_preview_refuses_linked_parent(self):
        (self.root / "real").mkdir()
        (self.root / "real" / "x.md").write_text("x")
        self.link(self.root / "alias", self.root / "real", directory=True)
        with as_windows(), patch.object(winpaths, "git_executable", return_value=None), \
                self.assertRaises(ValueError):
            project.preview(str(self.root), "alias/x.md")


class TestEvents(unittest.TestCase):
    def test_windows_absolute_event_paths_become_relative(self):
        changes = project.Changes("C:\\Proj", lambda: None, None)
        with as_windows():
            changes.note("c:\\proj\\src\\a.py", "修改")
            changes.note("C:/Proj/docs/b.md", "修改")
            for bad in ("C:\\Proj\\..\\other.py", "src\\c.py", "C:\\Projector\\d.py", "C:\\Proj\\.env"):
                changes.note(bad, "修改")
        self.assertEqual(set(changes.seen), {"src/a.py", "docs/b.md"})

    def test_strip_root_leaves_foreign_paths(self):
        self.assertEqual(winpaths.strip_root("D:\\x\\y", "C:\\Proj"), "D:\\x\\y")
        self.assertEqual(winpaths.strip_root("C:\\Proj", "C:\\Proj"), "C:\\Proj")
        self.assertEqual(winpaths.strip_root("C:\\PROJ\\A\\B.txt", "C:\\Proj\\"), "A/B.txt")


if __name__ == "__main__":
    unittest.main()
