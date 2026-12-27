"""One macOS Antigravity plan, with an isolated HOME and a read-only project.

Only the headless protocol is shared with Windows. Never dispatch to the desktop,
save a conversation ID, enable a hook or copy credentials. The signed CLI can
use its normal OS keychain. No guarantee is made about provider-side retention.

https://antigravity.google/docs/cli/headless/
https://antigravity.google/docs/permissions/?tab=cli
https://antigravity.google/docs/install/
"""
from __future__ import annotations

import asyncio
from contextlib import suppress
import json
import os
from pathlib import Path
import re
import signal
import tempfile

from common import clean, workspace as validate_workspace
from . import gravity_quota, gravity_windows as protocol
from .gravity_windows import Problem


TURN_LIMIT = 3600
_SANDBOX = "/usr/bin/sandbox-exec"
_SCOPE = "Antigravity 只读任务必须使用独立的临时会话，不能写入或接入原会话。"
_MODEL_ERROR = "Antigravity CLI 未确认所选模型，请使用 agy models 列出的完整模型 ID。未切换模型。"
_INSTALL = "只读任务需要 Google 签名的 Antigravity CLI 1.6.4 或更新版本。"
_UNAVAILABLE = "无法在 macOS 只读沙箱中启动 Antigravity CLI，未改用桌面端。"

# --sandbox controls the CLI's terminal only. Apply a separate OS policy to
# the CLI itself, including startup, built-in file tools and inherited code.
# Pass paths via -D, never interpolate a workspace name into sandbox code.
_PROFILE = """
(version 1)
(allow default)
(deny file-read* file-write* process-exec process-fork)
(import "system.sb")
(system-network)
(allow process-exec (literal (param "APP")))
(allow file-read* (literal (param "APP")) (subpath (param "ROOT")))
(allow file-read* file-write* (subpath (param "TEMP")))
(allow file-read-metadata (path-ancestors (param "ROOT"))
                          (path-ancestors (param "TEMP"))
                          (path-ancestors (param "APP")))
(deny file-write* (subpath (param "ROOT")))
"""


def _sandbox(binary, root, temp):
    return [_SANDBOX, "-D", f"APP={binary}", "-D", f"ROOT={root}", "-D", f"TEMP={temp}",
            "-p", _PROFILE, binary]


def _identity(path):
    info = path.stat()
    return path.resolve(strict=True), info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


async def _stop(proc):
    # A cancelled reader can leave a paused pipe. Drain it after terminating
    # this turn's process group, including when cancellation raced with spawn.
    if proc.stdin:
        proc.stdin.close()
    try:
        os.killpg(proc.pid, signal.SIGKILL)
    except (ProcessLookupError, PermissionError):
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
    try:
        async with asyncio.timeout(3):
            while await proc.stdout.read(65536):
                pass
            await proc.wait()
    except (OSError, TimeoutError):
        raise Problem("未能确认只读 Antigravity CLI 已停止，请检查活动监视器。") from None


async def _invoke(args, cwd, env, *, payload=None, stream=None):
    opening = asyncio.create_task(asyncio.create_subprocess_exec(
        *args, cwd=cwd, env=env, start_new_session=True,
        stdin=asyncio.subprocess.PIPE if payload is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        limit=protocol.MAX_LINE if stream else protocol.MAX_PROBE))
    try:
        proc = await asyncio.shield(opening)
    except asyncio.CancelledError:
        with suppress(OSError):
            await _stop(await opening)
        raise
    try:
        if payload is not None:
            proc.stdin.write(payload)
            await proc.stdin.drain()
            proc.stdin.close()
        output = bytearray()
        count = 0
        while line := await proc.stdout.readline():
            count += len(line)
            if count > (protocol.MAX_STREAM if stream else protocol.MAX_PROBE):
                raise Problem("Antigravity CLI 输出超出限制，已停止本轮。")
            if stream:
                stream(json.loads(line.decode("utf-8")))
            else:
                output.extend(line)
        return await proc.wait(), bytes(output)
    except BaseException:
        await _stop(proc)
        raise


async def _verified(root, cwd, temp, env):
    if not os.access(_SANDBOX, os.X_OK):
        raise Problem(_UNAVAILABLE)
    for path in gravity_quota._candidates(Path.home()):
        if not path.is_file() or not os.access(path, os.X_OK):
            continue
        binary = path.resolve(strict=True)
        if binary.is_relative_to(root) or binary.is_relative_to(temp):
            continue
        original = _identity(binary)
        code, _ = await _invoke(
            ["/usr/bin/codesign", "--verify", "--strict", "-R", gravity_quota.SIGNING, binary], cwd, env)
        if code or _identity(binary) != original:
            continue
        code, raw = await _invoke([*_sandbox(binary, root, temp), "--version"], cwd, env)
        if code:
            raise Problem(_UNAVAILABLE)
        version = re.fullmatch(rb"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", raw.strip())
        if version and tuple(map(int, version.groups())) >= (1, 6, 4) and _identity(binary) == original:
            return binary, original
    raise Problem(_INSTALL)


class _Stream(protocol._Stream):
    def __init__(self, root, cwd, emit, model):
        super().__init__(root, cwd, emit, managed=True)
        self.expected = model

    def __call__(self, event):
        if isinstance(event, dict):
            init = event.get("init")
            if isinstance(init, dict):
                if self.expected and init.get("model") != self.expected:
                    raise Problem(_MODEL_ERROR)
        super().__call__(event)


class Adapter:
    steer_supported = False

    def __init__(self, workspace: str, bee: dict, emit):
        if (bee.get("write") is not False or bee.get("ephemeral") is not True
                or bee.get("session") != "" or bee.get("attached", False) is not False
                or bee.get("joinOriginal") or bee.get("windowsOwnedSession")):
            raise Problem(_SCOPE)
        self.root = Path(validate_workspace(workspace))
        self.identity = _identity(self.root)[:3]
        self.model = bee.get("model", "")
        if not isinstance(self.model, str) or (self.model and (
                not protocol._MODEL.fullmatch(self.model) or clean(self.model) != self.model)):
            raise Problem(_MODEL_ERROR)
        self.emit = emit
        self._closed = False
        self._task = None

    async def _execute(self, prompt):
        try:
            self.emit(dict(type="status", text="Antigravity CLI · 验证只读环境"))
            protocol._check_extensions(self.root)
            parent = Path(tempfile.gettempdir()).resolve(strict=True)
            if parent.is_relative_to(self.root):
                raise Problem(_UNAVAILABLE)
            with tempfile.TemporaryDirectory(dir=parent, prefix="hivemind-agy-readonly-") as directory:
                temp = Path(directory)
                cwd, home, scratch = temp / "work", temp / "home", temp / "tmp"
                for path in (cwd, home, scratch):
                    path.mkdir(mode=0o700)
                env = dict(HOME=str(home), TMPDIR=str(scratch), LANG="en_US.UTF-8",
                           PATH="/usr/bin:/bin:/usr/sbin:/sbin")
                async with asyncio.timeout(30):
                    binary, identity = await _verified(self.root, cwd, temp, env)
                    command = _sandbox(binary, self.root, temp)
                    if self.model:
                        code, raw = await _invoke([*command, "models"], cwd, env)
                        if code or self.model not in {m["id"] for m in protocol._models(raw)}:
                            raise Problem(_MODEL_ERROR)
                if _identity(self.root)[:3] != self.identity or _identity(binary) != identity:
                    raise Problem("项目或 Antigravity CLI 已改变，请重新检查连接。")
                protocol._check_extensions(self.root)
                stream = _Stream(self.root, cwd, self.emit, self.model)
                args = [*command, *protocol._arguments(self.root, self.model, False), "--log-file", os.devnull]
                note = "只读检查 --add-dir 指定的唯一项目。仅使用项目内文件读取工具，禁止转派或新建子代理，直接返回文本。"
                payload = json.dumps(dict(event="user", message=dict(content=note + "\n\n" + prompt)),
                                     ensure_ascii=False).encode("utf-8") + b"\n"
                code, _ = await _invoke(args, cwd, env, payload=payload, stream=stream)
                if code:
                    raise Problem("只读 Antigravity CLI 未完成，请检查本机登录、权限和网络。未自动重发。")
                return stream.finish()
        except TimeoutError:
            raise Problem("只读 Antigravity CLI 超时，本轮已停止，未自动重发。") from None
        except (OSError, RuntimeError, ValueError):
            raise Problem("无法运行或读取只读 Antigravity CLI，未改用桌面端。") from None

    async def run(self, prompt: str) -> str:
        if self._closed or self._task is not None:
            raise Problem("此 Antigravity CLI 连接已关闭或正忙。")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 32000 or "\0" in prompt:
            raise Problem("Antigravity CLI 任务为空或过长。")
        self._task = asyncio.create_task(self._execute(prompt))
        try:
            return await asyncio.wait_for(self._task, TURN_LIMIT)
        except TimeoutError:
            raise Problem("只读 Antigravity CLI 超时，本轮已停止，未自动重发。") from None
        finally:
            self._task = None

    async def steer(self, text: str) -> bool:
        return False

    async def interrupt(self):
        task = self._task
        if task and not task.done():
            if not task.cancelling():
                task.cancel()
            result, = await asyncio.gather(task, return_exceptions=True)
            if isinstance(result, Problem):
                raise result

    cancel = interrupt

    async def close(self):
        self._closed = True
        await self.interrupt()
