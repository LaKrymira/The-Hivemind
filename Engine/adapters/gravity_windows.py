"""Windows Antigravity 1.6+ CLI. A fresh embedded server per turn, no desktop access.

https://antigravity.google/docs/cli/headless/
https://antigravity.google/docs/cli/reference/
https://antigravity.google/docs/permissions/?tab=cli
https://antigravity.google/docs/settings/?tab=cli
"""
from __future__ import annotations

import asyncio
from contextlib import asynccontextmanager
import json
import os
from pathlib import Path
import re
import tempfile
import time

from common import clean, workspace as validate_workspace
import winpaths
from . import gravity_quota, winjob
from .file_events import file_event

TURN_LIMIT = 3600
MAX_LINE = 2 * 1024 * 1024
MAX_STREAM = 16 * 1024 * 1024
MAX_PROBE = 256 * 1024
_MODEL = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9._:-]{0,127}")
_ID = re.compile(r"[0-9a-f]{8}-(?:[0-9a-f]{4}-){3}[0-9a-f]{12}", re.I)
_INSTALL = "请将官方 Antigravity CLI 1.6.0 或更新版本安装到 %LOCALAPPDATA%\\agy\\bin，再运行 agy 登录。"
_LOGIN = "请先在终端运行 agy 登录，并检查模型权限和网络。"
_INVALID = "Antigravity CLI 返回的事件与本轮不符，未自动重发。"
_SCOPE = "Windows 仅支持独立的 Antigravity CLI 任务，不能接入原会话或保证临时会话不留存。"
_FILES = {"view_file": "read", "read_file": "read", "view_file_outline": "read",
          "write_to_file": "write", "write_file": "write", "edit_file": "edit",
          "replace_file_content": "edit", "multi_replace_file_content": "edit",
          "create_file": "create", "delete_file": "delete"}

# Fixed command only. The literal executable path arrives via the environment.
# Neither task text nor a project-controlled value becomes PowerShell source.
_VERIFY = """
$ErrorActionPreference = 'Stop'
$s = Microsoft.PowerShell.Security\\Get-AuthenticodeSignature -LiteralPath $env:HIVE_AGY
if ($s.Status -ne 'Valid' -or $s.SignerCertificate.GetNameInfo('SimpleName', $false) -cne 'Google LLC') { exit 1 }
exit 0
"""


class Problem(Exception):
    """Safe to display without stdout, stderr, arguments or local paths."""


def _workspace(value):
    if not isinstance(value, str) or value.startswith(("\\\\", "//")):
        raise Problem("请先选择本机项目文件夹。")
    root = Path(validate_workspace(value))
    if root == root.parent or str(root).startswith(("\\\\", "//")):
        raise Problem("请选择本机的具体项目。")
    return root


def _check_extensions(root):
    # --add-dir participates in CLI customization discovery, even with slash
    # commands and terminal tools disabled. Inspect entries, never their contents.
    def present(path):
        try:
            path.lstat()
            return True
        except FileNotFoundError:
            return False

    folders = [root, *root.parents]
    last = next((i for i, p in enumerate(folders) if present(p / ".git") or present(p / ".jj")), 0)
    blocked = ("hooks.json", "mcp_config.json", "plugins", "plugins.json", "agents", "agents.json",
               "workflows", "workflows.json", "workflow.json", "config.json")
    for folder in folders[:last + 1]:
        for name in (".agents", "_agents", ".agent", "_agent", ".gemini"):
            config = folder / name
            if winpaths.is_link_like(config):
                raise Problem("工作间的 Agent 配置目录指向其他位置，未启动 Antigravity。")
            if present(config) and any(present(config / f) for f in blocked):
                raise Problem("工作间有可能启动程序的 Agent 自定义配置，未启动 Antigravity。请使用不含这类配置的项目。")


def _installation(root):
    # https://antigravity.google/docs/getting-started/?tab=cli
    local = Path(os.environ.get("LOCALAPPDATA", ""))
    system = Path(os.environ.get("SYSTEMROOT", ""))
    binary = local / "agy/bin/agy.exe"
    ps = system / "System32/WindowsPowerShell/v1.0/powershell.exe"
    temp = local / "Temp"
    for path in (binary, ps, temp):
        if (not path.is_absolute() or str(path).startswith(("\\\\", "//"))
                or (root and path.is_relative_to(root)) or path.resolve() != path):
            raise Problem("拒绝从工作间、网络或重定向目录启动 CLI。" + _INSTALL)
    if not binary.is_file():
        raise Problem(_INSTALL)
    if not ps.is_file():
        raise Problem("没有找到 Windows PowerShell，无法验证 Google 数字签名。")
    env = {key: os.environ[key] for key in (
        "SYSTEMROOT", "WINDIR", "LOCALAPPDATA", "APPDATA", "USERPROFILE", "PROGRAMDATA",
        "HOMEDRIVE", "HOMEPATH", "USERNAME", "COMPUTERNAME", "PROGRAMFILES", "PROCESSOR_ARCHITECTURE"
    ) if key in os.environ}
    env.update(PATH=os.pathsep.join(map(str, (system / "System32", ps.parent))),
               TEMP=str(temp), TMP=str(temp), NoDefaultCurrentDirectoryInExePath="1")
    return binary, ps, temp, env


async def _invoke(args, cwd, env, *, payload=None, stream=None):
    """Bound all stdout before decoding. Never mix diagnostics into the public stream."""
    proc = await winjob.spawn(
        *args, cwd=cwd, env=env, limit=MAX_LINE if stream else MAX_PROBE,
        stdin=asyncio.subprocess.PIPE if payload is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    try:
        if payload is not None:
            proc.stdin.write(payload)
            await proc.stdin.drain()
            proc.stdin.close()
        output = bytearray()
        count = 0
        while line := await proc.stdout.readline():
            count += len(line)
            if count > (MAX_STREAM if stream else MAX_PROBE):
                raise Problem("Antigravity CLI 输出过长，已停止接收。")
            if stream:
                stream(json.loads(line.decode("utf-8")))
            else:
                output.extend(line)
        return await proc.wait(), bytes(output)
    except BaseException:
        try:
            await winjob.stop(proc)
        except OSError:
            raise Problem("未能确认 Antigravity CLI 已停止，请在任务管理器核对。") from None
        raise
    finally:
        winjob.release(proc)


@asynccontextmanager
async def _client(root=None):
    binary, ps, temp, env = _installation(root)
    def identity():
        stat = binary.stat()
        return binary.resolve(strict=True), stat.st_dev, stat.st_ino, stat.st_size, stat.st_mtime_ns

    with tempfile.TemporaryDirectory(prefix="hivemind-agy-", dir=temp) as directory:
        cwd = Path(directory)
        _check_extensions(cwd)
        original = identity()
        async with asyncio.timeout(12):
            code, _ = await _invoke(
                [ps, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command", _VERIFY],
                cwd, env | {"HIVE_AGY": str(binary), "PSModulePath": str(ps.parent / "Modules")})
            if code or identity() != original or original[0] != binary:
                raise Problem("无法验证 Antigravity CLI 的 Google 签名，未启动。")
            code, raw = await _invoke([binary, "--version"], cwd, env)
            version = re.fullmatch(rb"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", raw.strip())
            if code or not version or tuple(map(int, version.groups())) < (1, 6, 0):
                raise Problem(_INSTALL)
            if identity() != original:
                raise Problem("Antigravity CLI 已变更，请重新检查连接。")
        yield binary, cwd, env


def _models(raw):
    # The CLI's models command prints two columns (slug and display name).
    rows = {"": "Antigravity CLI 默认"}
    for line in raw.decode("utf-8-sig").splitlines():
        match = re.fullmatch(r"(\S+)([ \t]+)([\w .()+/-]{1,100})", line.strip())
        if not match:
            continue
        slug, gap, label = match.groups()
        if (_MODEL.fullmatch(slug) and slug.lower() not in ("model", "id", "slug")
                and ("-" in slug or gap != " ") and clean(slug) == slug and clean(label) == label):
            rows.setdefault(slug, label)
        if len(rows) >= 100:
            break
    return [dict(id=k, label=v) for k, v in rows.items()]


async def discover(workspace: str) -> dict:
    result = dict(available=False, bound=False, monitorBound=False, models=[], sessions=[], actions=[])
    try:
        root = _workspace(workspace)
        _check_extensions(root)
        async with asyncio.timeout(20), _client(root) as (binary, cwd, env):
            code, raw = await _invoke([binary, "models"], cwd, env)
            if code or not raw.strip():
                raise Problem(_LOGIN)
            models = _models(raw)
        detail = ("Antigravity CLI 每轮独立运行，不连接桌面会话。只读使用计划模式并禁止写入，"
                  "仅授权的 Worker 可编辑。所有角色禁用命令和 MCP，CLI 可能保留任务记录。")
        result.update(available=True, detail=detail, models=models)
        if len(models) == 1:
            result.update(modelNote="未识别模型列表，仅显示 CLI 默认模型。")
    except Problem as error:
        result.update(detail=str(error))
    except TimeoutError:
        result.update(detail="检查 Antigravity CLI 超时。" + _LOGIN)
    except (OSError, ValueError, RuntimeError):
        result.update(detail="无法检查工作间或 Antigravity CLI。" + _INSTALL)
    return result


async def refresh_usage(workspace=None) -> dict:
    """Account quota comes only from the signed CLI, never from a desktop database."""
    try:
        root = _workspace(workspace) if workspace is not None else None
        async with asyncio.timeout(30), _client(root) as (binary, cwd, env):
            code, raw = await _invoke([binary, "usage", "--json"], cwd, env)
            if code:
                raise Problem(_LOGIN)
            return gravity_quota._parse(raw, int(time.time() * 1000))
    except Problem as error:
        detail = str(error)
    except TimeoutError:
        detail = "查询 Antigravity CLI 额度超时。"
    except (OSError, ValueError, RuntimeError):
        detail = "无法读取 Antigravity CLI 的额度。"
    return dict(quotaSource=gravity_quota.SOURCE, quotaDetail=detail)


def _arguments(root, model, write):
    deny = ["command(*)", "mcp(*)", "read_url(*)", "execute_url(*)"]
    if not write:
        deny.append("write_file(*)")
    settings = dict(toolPermission="request-review", allowNonWorkspaceAccess=False,
                    permissions=dict(deny=deny))
    args = ["--no-server", "--input-format", "stream-json", "--output-format", "stream-json",
            "--print-timeout", f"{TURN_LIMIT}s", "--disable-slash-commands", "--sandbox",
            "--mode", "accept-edits" if write else "plan",
            "--settings", json.dumps(settings, separators=(",", ":")), "--add-dir", str(root)]
    if model:
        args += ["--model", model]
    return args


class _Stream:
    def __init__(self, root, cwd, emit):
        self.root, self.cwd, self.emit = root, cwd, emit
        self.cid = self.result = None
        self.last_tool = None
        self.model = ""

    def __call__(self, event):
        if self.result is not None or not isinstance(event, dict):
            raise Problem(_INVALID)
        kind = event.get("event")
        data = event.get(kind) if isinstance(kind, str) else None
        if not isinstance(data, dict):
            raise Problem(_INVALID)
        if kind == "init":
            cid = event.get("conversation_id")
            if (self.cid or not isinstance(cid, str) or not _ID.fullmatch(cid)
                    or not isinstance(data.get("cwd"), str) or Path(data["cwd"]) != self.cwd):
                raise Problem(_INVALID)
            if data.get("permission_mode") not in ("request-review", "strict"):
                raise Problem("Antigravity CLI 未确认本轮的权限限制，已停止。")
            self.cid = cid
            model = data.get("model")
            if isinstance(model, str) and _MODEL.fullmatch(model) and clean(model) == model:
                self.model = model
            self.emit(dict(type="status", text="Antigravity CLI · 执行中"))
            return
        if kind == "result" and data.get("status") != "SUCCESS":
            if data.get("status") in ("CANCELED", "INTERRUPTED"):
                raise Problem("Antigravity CLI 已中断本轮任务。")
            if data.get("status") == "WAITING":
                raise Problem("Antigravity CLI 需要交互确认，本轮未完成。")
            # Never surface the CLI's original error, which can include account
            # details, prompt fragments, complete paths or tool arguments.
            reason = data.get("error")
            if isinstance(reason, str):
                if re.search(r"invalid model|unknown model|unrecognized model", reason, re.I):
                    raise Problem("Antigravity CLI 未识别所选模型，请重新检查连接并选择可用的模型。")
                if re.search(r"permission|trust(ed)? workspace|access denied", reason, re.I):
                    raise Problem("Antigravity CLI 拒绝本次操作，请检查项目权限。")
                if re.search(r"quota|rate limit", reason, re.I):
                    raise Problem("Antigravity CLI 暂无可用额度或已达到调用频率限制。")
            raise Problem("Antigravity CLI 本轮未完成。" + _LOGIN)
        if not self.cid or data.get("conversation_id") != self.cid:
            raise Problem(_INVALID)
        if kind == "result":
            if (type(data.get("num_turns")) is not int or data["num_turns"] != 1 or data.get("error")
                    or not isinstance(data.get("response"), str) or not data["response"].strip()):
                raise Problem(_INVALID)
            self.result = data
        elif kind == "step_update":
            if data.get("step_type") == "agent_response":
                delta = data.get("text_delta")
                if isinstance(delta, str) and delta:
                    self.emit(dict(type="delta", text=delta))
            elif data.get("step_type") == "tool":
                self._tool(data)
        else:
            raise Problem(_INVALID)

    def _tool(self, step):
        info = step.get("tool_info")
        info = info if isinstance(info, dict) else {}
        name, params = step.get("tool_name"), info.get("parameters")
        index = step.get("step_index")
        if type(index) is not int or index < 0:
            return
        failed = info.get("error") is not None
        if failed:
            self.emit(dict(type="activity", text="Antigravity 工具调用失败，请核对权限和任务结果。"))
        elif self.last_tool != index:
            self.emit(dict(type="activity", text="Antigravity 正在使用项目工具"))
        self.last_tool = index
        if not isinstance(name, str) or name not in _FILES or not isinstance(params, dict):
            return
        target = next((params[k] for k in ("TargetFile", "AbsolutePath", "FilePath", "Path", "file_path")
                       if isinstance(params.get(k), str)), "")
        path = Path(target)
        if not path.is_absolute() or not path.is_relative_to(self.root):
            return
        relative = path.relative_to(self.root).as_posix()
        try:
            if not winpaths.relative_ok(relative) or not winpaths.link_free(self.root, relative):
                return
        except OSError:
            return
        phase = "failed" if failed else (
            "done" if step.get("state") == "DONE" and isinstance(info.get("output"), str) else "request")
        event = file_event(self.root, relative, _FILES[name], phase, f"agy-{index}")
        if event:
            self.emit(event)

    def finish(self):
        if self.result is None:
            raise Problem("Antigravity CLI 没有返回本轮完成回执，未自动重发。")
        usage = self.result.get("usage")
        if isinstance(usage, dict):
            fields = {k: usage[v] for k, v in (("input", "input_tokens"), ("output", "output_tokens"),
                                               ("cached", "cache_read_tokens"), ("total", "total_tokens"))
                      if type(usage.get(v)) is int and 0 <= usage[v] < 10**14}
            if fields:
                if self.model:
                    fields["model"] = self.model
                self.emit(dict(type="usage", scope="turn", **fields))
        self.emit(dict(type="status", text="Antigravity CLI · 已回复"))
        return self.result["response"]


class Adapter:
    steer_supported = False

    def __init__(self, workspace: str, bee: dict, emit):
        if bee.get("session") or bee.get("attached") or bee.get("ephemeral"):
            raise Problem(_SCOPE)
        self.root = _workspace(workspace)
        self.model = bee.get("model") or ""
        if self.model and (not isinstance(self.model, str) or not _MODEL.fullmatch(self.model)):
            raise Problem("请选择 agy models 列出的模型 ID。")
        self.write = bee.get("role") == "worker" and bee.get("write") is True
        self.emit = emit
        self._closed = False
        self._task = None

    async def _execute(self, prompt):
        try:
            _check_extensions(self.root)
            self.emit(dict(type="status", text="Antigravity CLI · 正在验证程序"))
            async with asyncio.timeout(TURN_LIMIT), _client(self.root) as (binary, cwd, env):
                if _workspace(str(self.root)) != self.root:
                    raise Problem("工作间路径已改变，请重新选择。")
                _check_extensions(self.root)
                stream = _Stream(self.root, cwd, self.emit)
                args = [binary, *_arguments(self.root, self.model, self.write)]
                note = "项目是通过 --add-dir 添加的唯一目录，当前目录仅为临时启动目录。请只处理项目内的文件。"
                payload = json.dumps(dict(event="user", message=dict(content=note + "\n\n" + prompt)),
                                     ensure_ascii=False).encode("utf-8") + b"\n"
                code, _ = await _invoke(args, cwd, env, payload=payload, stream=stream)
                if code:
                    raise Problem("Antigravity CLI 异常退出，本轮未确认完成。" + _LOGIN)
                return stream.finish()
        except TimeoutError:
            raise Problem("等待 Antigravity CLI 超时，已停止本轮，未自动重发。") from None
        except (OSError, RuntimeError, ValueError):
            raise Problem("无法执行或读取 Antigravity CLI，本轮未自动重发。" + _LOGIN) from None

    async def run(self, prompt: str) -> str:
        if self._closed or self._task is not None:
            raise Problem("此 Antigravity CLI 连接已关闭或正忙。")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt) > 32000 or "\0" in prompt:
            raise Problem("Antigravity CLI 任务为空或过长。")
        self._task = asyncio.create_task(self._execute(prompt))
        try:
            return await self._task
        finally:
            self._task = None

    async def steer(self, text: str) -> bool:
        return False

    async def observe(self):
        raise Problem(_SCOPE)

    async def cancel(self):
        task = self._task
        if task and not task.done():
            if not task.cancelling():
                task.cancel()
            result, = await asyncio.gather(task, return_exceptions=True)
            if isinstance(result, Problem):
                raise result

    async def close(self):
        self._closed = True
        await self.cancel()
