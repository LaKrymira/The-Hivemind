"""Exercise real worker pipes with an isolated Python emitter, never an installed Git."""
import asyncio
from contextlib import contextmanager
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

from adapters import winjob
import project


class GitWorker(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = self.base / "项目 & 计划"
        (self.root / ".git").mkdir(parents=True)
        self.name = "阶段 1/需求 & 评审.md"
        self.file = self.root / self.name
        self.file.parent.mkdir()
        self.file.write_text("plain fallback", encoding="utf8")

    @contextmanager
    def emitter(self, source):
        build = project._git_command

        def command(root, args):
            # Exercise the real argv, working directory and creation flags.
            # Substitute only the executable and the environment it receives.
            argv, cwd, _, flags = build(root, args)
            cmd = [sys.executable, "-I", "-S", "-B", "-X", "utf8", "-c", source, *argv[1:]]
            env = {k: os.environ[k] for k in ("SYSTEMROOT", "WINDIR") if k in os.environ}
            return cmd, cwd, env, flags

        with patch.object(project.winpaths, "git_executable", return_value=str(self.base / "unused.exe")), \
                patch.object(project, "_git_command", new=command):
            yield

    async def test_unicode_status_and_12_mib_diff_through_worker(self):
        source = """import os, pathlib, sys
if os.name == 'nt':
    root = pathlib.Path(sys.argv[2])
    assert sys.argv[1] == '-C' and root != pathlib.Path.cwd()
else:
    root = pathlib.Path.cwd()
assert root.name == '项目 & 计划'
name = '阶段 1/需求 & 评审.md'
out = sys.stdout.buffer
if 'status' in sys.argv:
    out.write((' M ' + name + chr(0)).encode())
else:
    assert 'diff' in sys.argv and sys.argv[-3:] == ['HEAD', '--', name]
    block = ('文' * 2048).encode()
    for _ in range(2048):
        out.write(block)
"""
        with self.emitter(source):
            self.assertEqual(await asyncio.to_thread(project.status, str(self.root)), {self.name: "M"})
            result = await asyncio.to_thread(project.preview, str(self.root), self.name)
        self.assertEqual(result, dict(kind="相对 HEAD", text="文" * (64_000 // 3), partial=True))

    async def test_exact_byte_limit_and_staged_fallback(self):
        exact = "import sys; sys.stdout.buffer.write(('文' * 21333 + '!').encode())"
        with self.emitter(exact):
            result = await asyncio.to_thread(project.preview, str(self.root), self.name)
        self.assertEqual(result, dict(kind="相对 HEAD", text="文" * 21333 + "!", partial=False))
        fallback = """import sys
if 'HEAD' in sys.argv:
    sys.exit(1)
sys.stdout.buffer.write(('文' * 22000 if '--cached' in sys.argv else '补充').encode())
"""
        with self.emitter(fallback):
            result = await asyncio.to_thread(project.preview, str(self.root), self.name)
        self.assertEqual(result, dict(kind="相对 HEAD", text="文" * 21333 + "补充", partial=True))

    def test_plain_file_drops_only_a_truncated_utf8_tail(self):
        (self.root / ".git").rmdir()
        self.file.write_bytes(("文" * 15000).encode())
        self.assertEqual(project.preview(str(self.root), self.name),
                         dict(kind="当前内容", text="文" * (40_000 // 3), partial=True))
        self.file.write_bytes(b"text\xe6")
        self.assertEqual(project.preview(str(self.root), self.name),
                         dict(kind="当前内容", text="text\ufffd", partial=False))

    @unittest.skipUnless(os.name == "nt", "Requires a native Windows Job Object")
    async def test_normal_and_failed_jobs_release_handles_before_garbage_collection(self):
        original, processes = winjob.spawn, []

        async def tracked(*cmd, **options):
            proc = await original(*cmd, **options)
            processes.append(proc)
            return proc

        with patch.object(winjob, "spawn", new=tracked):
            for code in (0, 3):
                with self.emitter(f"import sys; sys.stdout.buffer.write(b'abc'); sys.exit({code})"):
                    output = await asyncio.to_thread(project._git, str(self.root), "status")
                    self.assertEqual(output, "abc" if code == 0 else None)
        self.assertEqual([p.returncode for p in processes], [0, 3])
        self.assertTrue(all(p.stdout.at_eof() and not p._hive_job.alive for p in processes))

    @unittest.skipUnless(os.name == "nt", "Requires a native Windows Job Object")
    async def test_timed_out_job_closes_the_grandchild_pipe_and_releases_its_handle(self):
        source = """import ctypes, subprocess, sys, time
assert not ctypes.windll.kernel32.GetConsoleWindow()
child = "import time, sys; print('ready', flush=True); sys.stdout.buffer.write(b'x' * 262144); time.sleep(15)"
subprocess.Popen([sys.executable, '-I', '-S', '-B', '-c', child],
                 stdin=subprocess.DEVNULL, stdout=sys.stdout, stderr=subprocess.DEVNULL,
                 creationflags=subprocess.CREATE_NO_WINDOW)
time.sleep(15)
"""
        original = winjob.spawn
        processes, ready = [], []

        async def started(*cmd, **options):
            proc = await original(*cmd, **options)
            processes.append(proc)
            try:
                self.assertTrue(proc._hive_job.alive)
                # Start the short test deadline only after the grandchild owns
                # its copy of stdout, even on a slow Windows CI machine.
                ready.append((await asyncio.wait_for(proc.stdout.readline(), 8)).strip())
            except BaseException:
                await winjob.stop(proc)
                raise
            return proc

        with self.emitter(source), patch.object(winjob, "spawn", new=started), \
                patch.object(project, "GIT_TIMEOUT", .2):
            self.assertIsNone(await asyncio.to_thread(project._git, str(self.root), "diff", cap=64_000))
        self.assertEqual(ready, [b"ready"])
        proc, = processes
        self.assertIsNotNone(proc.returncode)
        self.assertTrue(proc.stdout.at_eof())  # Both processes had to close their copy.
        self.assertFalse(proc._hive_job.alive)
