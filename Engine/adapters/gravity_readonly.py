"""One macOS Antigravity plan, with an isolated HOME and a read-only project.

Only the headless protocol is shared with Windows. Never dispatch to the desktop,
save a conversation ID, enable a hook or copy credentials. The signed CLI must
confirm its own login inside the sandbox. Host login alone is insufficient.
No guarantee is made about provider-side retention.

https://antigravity.google/docs/cli/headless/
https://antigravity.google/docs/permissions/?tab=cli
https://antigravity.google/docs/install/
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager, suppress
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
_MODEL_ERROR = "Antigravity 只读 CLI 未确认所选模型。请在成员设置里选择默认模型或 agy models 列出的完整 ID。未切换模型。"
_INSTALL = "只读任务需要 Google 签名的 Antigravity CLI 1.6.4 或更新版本。"
_UNAVAILABLE = "无法在 macOS 只读沙箱中启动 Antigravity CLI，未改用桌面端。"
_ISOLATED = "Antigravity 只读环境无法确认登录。请点「测试连接」核对桌面端与只读 CLI。未发送任务。"
_STATUS_ERROR = "Antigravity 隔离环境检查异常，无法确认能否执行。"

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
            while proc.stdout and await proc.stdout.read(65536):
                pass
            await proc.wait()
    except (OSError, TimeoutError):
        raise Problem("未能确认只读 Antigravity CLI 已停止，请检查活动监视器。") from None


async def _invoke(args, cwd, env, *, payload=None, stream=None, discard=False):
    opening = asyncio.create_task(asyncio.create_subprocess_exec(
        *args, cwd=cwd, env=env, start_new_session=True,
        stdin=asyncio.subprocess.PIPE if payload is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.DEVNULL if discard else asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.DEVNULL,
        limit=protocol.MAX_LINE if stream else protocol.MAX_PROBE))
    try:
        proc = await asyncio.shield(opening)
    except asyncio.CancelledError:
        with suppress(OSError):
            await _stop(await opening)
        raise
    try:
        if discard:
            return await proc.wait(), b""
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


@asynccontextmanager
async def _client(root):
    parent = Path(tempfile.gettempdir()).resolve(strict=True)
    if parent.is_relative_to(root):
        raise Problem(_UNAVAILABLE)
    with tempfile.TemporaryDirectory(dir=parent, prefix="hivemind-agy-readonly-") as directory:
        temp = Path(directory)
        cwd, home, scratch = temp / "work", temp / "home", temp / "tmp"
        for path in (cwd, home, scratch):
            path.mkdir(mode=0o700)
        env = dict(HOME=str(home), TMPDIR=str(scratch), LANG="en_US.UTF-8",
                   PATH="/usr/bin:/bin:/usr/sbin:/sbin")
        async with asyncio.timeout(15):
            binary, identity = await _verified(root, cwd, temp, env)
        yield binary, identity, _sandbox(binary, root, temp), cwd, env


async def _login(command, cwd, env):
    # Google's documented, noninteractive exit-status check. Its output can
    # name the account. Do not collect it, even on a failed probe.
    # https://antigravity.google/docs/install/?tab=cli
    code, _ = await _invoke([*command, "login", "--status"], cwd, env, discard=True)
    return code


async def probe(workspace):
    """No prompt, model turn, approval or workspace configuration change."""
    checks = []
    def row(label, status, detail):
        checks.append(dict(label=label, status=status, detail=detail))

    def fail(reason, label, detail, *steps):
        row(label, "fail", detail)
        return dict(available=False, reason=reason, detail=detail, models=[], checks=checks, steps=list(steps))

    try:
        root = Path(validate_workspace(workspace))
        original = _identity(root)[:3]
        protocol._check_extensions(root)
    except (Problem, OSError, RuntimeError, ValueError):
        return fail("workspace", "项目检查", "当前文件夹未通过 Antigravity 只读检查。",
                    "确认项目存在且可读，检查 .agents、.gemini 等目录中是否有插件、钩子或外部配置。",
                    "如需保留这些配置，请改由其他已就绪的成员执行。")
    row("项目检查", "ok", "当前目录可用，未发现会启动外部程序的项目配置。")
    try:
        async with asyncio.timeout(24), _client(root) as (binary, identity, command, cwd, env):
            row("只读 CLI", "ok", "已验证 Google 签名和版本，macOS 只读环境可启动。")
            login = await _login(command, cwd, env)
            if _identity(binary) != identity:
                raise Problem("Antigravity CLI 已变化，请重新测试。")
            # Only status 1 means signed out. A crash, unsupported flag or
            # other failure is not evidence about either account.
            if login not in (0, 1):
                return fail("unknown_login", "隔离环境", _STATUS_ERROR,
                            "运行 agy --version 核对官方 CLI 版本，再点「测试连接」。")
            if login == 1:
                # Compare the account only during a user-requested test. No
                # project, model, input or other command uses the user's HOME.
                host = await _login([binary], cwd, env | {"HOME": str(Path.home())})
                if host == 0:
                    row("本机 CLI", "ok", "本机账号已登录。")
                    return fail("isolated_login", "隔离环境", "本机 CLI 已登录。只读任务使用独立临时环境，无法沿用这次登录。",
                                "不需要单独申请只读授权，也无需重复登录。",
                                "需要隔离执行时，请在分配设置中改选其他已就绪的成员。",
                                "更新 Antigravity CLI 后可再点「测试连接」。")
                if host == 1:
                    return fail("login", "CLI 账号", "本机 CLI 和隔离环境均未登录。桌面登录与 CLI 登录分别检查。",
                                "在终端运行 agy login --status 查看当前登录状态。",
                                "若未登录，运行 agy login 并按浏览器提示登录。",
                                "返回工作间，点击「测试连接」，确认隔离环境能否沿用登录。")
                return fail("unknown_login", "CLI 账号", "暂时无法确认本机 CLI 登录状态。",
                            "请在终端运行 agy login --status，并确认当前 CLI 可用后重新测试。")
            row("隔离环境", "ok", "在与派工一致的临时环境中确认了登录。")
            code, raw = await _invoke([*command, "models"], cwd, env)
            models = protocol._models(raw) if not code else []
            if _identity(binary) != identity or _identity(root)[:3] != original:
                raise Problem("项目或 Antigravity CLI 已变化，请重新测试。")
            protocol._check_extensions(root)
            if len(models) < 2:
                return fail("models", "模型列表", "无法取得只读环境可用的模型列表。",
                            "请检查网络和账号的模型权限，运行 agy models 核对后再测试。")
            row("模型列表", "ok", f"可读取 {len(models)-1} 个模型。未发送推理请求。")
            return dict(available=True, detail="Antigravity 隔离环境和模型列表已确认。",
                        reason="ready", models=models, checks=checks, steps=[])
    except Problem as error:
        return fail("cli", "只读 CLI", str(error), "在终端运行 agy --version 核对版本，更新官方 CLI 后重新测试。")
    except TimeoutError:
        return fail("timeout", "只读 CLI", "检查只读 CLI 超时。", "请检查网络后重试，不必重新派工。")
    except (OSError, RuntimeError, ValueError):
        return fail("unknown", "只读 CLI", "未能完成只读环境检查。", "核对官方 CLI 的版本和安装位置后重新测试。")


class _Stream(protocol._Stream):
    def __init__(self, root, cwd, emit, model):
        super().__init__(root, cwd, emit, managed=True)
        self.expected = model

    def _failure(self, reason):
        # The account can change after the login check. A failed turn has
        # already seen the request, unlike a failed, noninteractive preflight.
        if isinstance(reason, str) and re.search(
                r"sign[ -]?in|log[ -]?in|not logged|unauthenticated|authentication required|expired token",
                reason, re.I):
            return "Antigravity 只读 CLI 未确认本轮登录。请点「测试连接」检查只读环境。未自动重发。"
        state = "未确认启动" if not self.cid else "未确认完成"
        return f"Antigravity 只读 CLI {state}。请点「测试连接」检查只读环境和模型。未自动重发。"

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
            async with _client(self.root) as (binary, identity, command, cwd, env):
                async with asyncio.timeout(30):
                    login = await _login(command, cwd, env)
                    if login not in (0, 1):
                        raise Problem(_STATUS_ERROR + "请点「测试连接」。未发送任务。")
                    if login == 1:
                        raise Problem(_ISOLATED)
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
