"""Swarm ⇄ local Codex via app-server stdio and explicitly selected desktop threads.

Owned threads use JSON-RPC notifications. Other clients keep their writer lock.
Their messages use thread/queue/add with a unique clientUserMessageId. A kqueue
subscription wakes a narrow, read-only history projection after SQLite commits.
No directory watches, periodic reads, direct DB writes or automatic resubmission.

Windows only starts or resumes workbench-owned threads. It never enumerates
desktop sessions, subscribes to a desktop, forks, or queues on another writer.
"""
from __future__ import annotations

import asyncio
import contextlib
try:
    import fcntl
except ImportError:  # Windows
    fcntl = None
import json
import math
import os
from pathlib import Path
import re
import select
import sqlite3
import uuid

from . import wincli, winjob
from .file_events import file_event, relative_file
if not wincli.IS_WINDOWS:
    from .status_watch import watch as _watch_status
    from .counter_samples import LastSample, codex_sample

_MAX_ANSWER = 96000
_MAX_LINE = 16 * 1024 * 1024
_WINDOWS_PRIVATE = "Windows 仅允许使用工作台自建的 Codex 专属会话，不能接入原客户端会话。"
_ACTIVITY = {
    "commandExecution": "执行本地命令", "fileChange": "更新项目文件",
    "mcpToolCall": "调用工具", "dynamicToolCall": "调用工具",
    "webSearch": "检索资料", "imageView": "检查图片", "plan": "更新计划",
    "collabAgentToolCall": "协调子代理", "subAgentActivity": "更新子代理",
}
_STATUS = {"inProgress": "running", "running": "running", "pendingInit": "waiting",
           "completed": "done", "failed": "error", "errored": "error",
           "interrupted": "stopped", "shutdown": "stopped", "notFound": "stopped"}
_TURN_STATE = {"inProgress": "running", "completed": "idle", "interrupted": "idle", "failed": "error"}
_SECRET = re.compile(r"(?i)\b(?:sk-[a-z0-9_-]{18,}|gh[pousr]_[a-z0-9_-]{15,}|"
                     r"github_pat_[a-z0-9_-]{15,}|xox[baprs]-[a-z0-9_-]{15,}|"
                     r"bearer\s+[a-z0-9._~+\-/]+=*|(?:password|api[_-]?key|access[_-]?token)"
                     r"[\s:='\"]+[^\s'\",;]{3,})")
_SECRET_START = re.compile(r"(?i)\b(?:sk-|gh[pousr]_|github_pat_|xox[baprs]-|bearer\s|"
                           r"(?:password|api[_-]?key|access[_-]?token)[\s:='\"])")


class CodexError(RuntimeError):
    """User-facing error without raw request data, credentials or diagnostics."""


class _OwnedElsewhere(CodexError):
    pass


def _thread_state(status):
    """Only explicit app-server states. A different client's notLoaded is not idle."""
    if not isinstance(status, dict):
        return None
    kind = status.get("type")
    if kind == "idle":
        return "idle"
    if kind == "systemError":
        return "error"
    flags = status.get("activeFlags")
    if kind == "active" and isinstance(flags, list):
        if any(flag in ("waitingOnApproval", "waitingOnUserInput") for flag in flags):
            return "waiting"
        if not flags:
            return "running"
    return None


def _public(value, limit=_MAX_ANSWER):
    text = str(value or "")[:limit]
    return _SECRET.sub("••••", re.sub(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]", "", text))


def _limits(data):
    """Keep only the displayed rolling windows, never IDs for accounts or plans."""
    groups = dict(data.get("rateLimitsByLimitId") or {})
    main = data.get("rateLimits")
    if main:
        groups.setdefault(main.get("limitId") or "codex", main)
    rows = []
    for key, bucket in sorted(groups.items(), key=lambda x: x[0] != "codex"):
        if not isinstance(bucket, dict):
            continue
        prefix = "" if key == "codex" else _public(bucket.get("limitName") or key, 40) + " · "
        for tag, label in (("primary", "主要额度"), ("secondary", "次要额度")):
            window = bucket.get(tag) or {}
            used = window.get("usedPercent")
            if type(used) not in (int, float) or not 0 <= used <= 100 or not math.isfinite(used):
                continue
            mins = window.get("windowDurationMins")
            if type(mins) is int and mins > 0:
                if mins % 1440 == 0:
                    label = f"{mins // 1440} 天"
                elif mins % 60 == 0:
                    label = f"{mins // 60} 小时"
                else:
                    label = f"{mins} 分钟"
            row = {"name": prefix + label, "percent": used}
            reset = window.get("resetsAt")
            if type(reset) is int and reset > 0:
                row["reset"] = reset
            rows.append(row)
    return rows[:16]


def _tokens(data):
    """The latest request's token count describes context, not the running sum."""
    total, last = data.get("total") or {}, data.get("last") or {}
    fields = {"input": total.get("inputTokens"), "output": total.get("outputTokens"),
              "cached": total.get("cachedInputTokens"), "total": total.get("totalTokens"),
              "context": last.get("totalTokens"), "window": data.get("modelContextWindow")}
    return {k: n for k, n in fields.items() if type(n) is int and n >= (1 if k == "window" else 0)}


async def _quota_snapshot(rpc):
    # A single, optional read when the user discovers/refreshes a provider.
    # A missing quota endpoint does not invalidate a usable local model.
    try:
        return _limits(await rpc.call("account/rateLimits/read", {"excludeResetCreditDetails": True}, 6))
    except CodexError:
        return []


def _id(value):
    try:
        return str(uuid.UUID(str(value)))
    except (ValueError, TypeError):
        raise CodexError("无效的 Codex 会话编号") from None


def _workspace(path):
    if wincli.IS_WINDOWS:
        from common import workspace
        try:
            return workspace(path)
        except (ValueError, OSError, RuntimeError):
            raise CodexError("请选择可访问的本机项目目录") from None
    p = Path(path)
    if not p.is_absolute() or not p.is_dir():
        raise CodexError("请选择可访问的本机项目目录")
    return str(p.resolve())


def _binary(workspace):
    # Never execute a program supplied by the selected project.
    candidates = [Path.home() / ".local/bin/codex",
                  Path("/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex"),
                  Path("/Applications/Codex.app/Contents/Resources/codex"),
                  Path("/opt/homebrew/bin/codex"), Path("/usr/local/bin/codex")]
    candidates += [Path(d) / "codex" for d in os.get_exec_path() if Path(d).is_absolute()]
    for path in candidates:
        if path.is_file() and os.access(path, os.X_OK) and not path.resolve().is_relative_to(workspace):
            return str(path)
    raise CodexError("未找到本机 Codex CLI，请先安装并登录")


def _command(workspace):
    """Program argv prefix. Windows: codex.exe or official node.exe + bin/codex.js, no shims."""
    if wincli.IS_WINDOWS:
        command = wincli.codex_command(workspace)
        if not command:
            raise CodexError("未找到本机 Codex CLI（codex.exe 或官方 npm @openai/codex 与 Node.js），请先安装并登录")
        return command
    return [_binary(workspace)]


def _same_dir(value, workspace, *, resolve=True):
    """POSIX keeps the original comparison. Windows ignores case and the \\\\?\\ prefix."""
    if wincli.IS_WINDOWS:
        return wincli.same_path(value, workspace)
    if resolve:
        return isinstance(value, str) and bool(value) and os.path.realpath(value) == workspace
    return value == workspace


def _rpc_error(method, error, tid=None):
    text = str(error.get("message", "")).lower()
    # Only this app-server refusal for the exact target authorizes recovery.
    if (method == "thread/resume" and tid and error.get("code") == -32600 and
            text == f"thread {tid} already has an active writer"):
        return _OwnedElsewhere("该线程仍由另一 Codex 客户端管理")
    if "login" in text or "unauthorized" in text or "authentication" in text:
        return CodexError("请先登录本机 Codex")
    if "model" in text:
        return CodexError("Codex 无法使用所选模型，请核对本机账号和模型列表")
    if "not found" in text:
        return CodexError("Codex 未找到指定会话或操作")
    if "sandbox" in text or "permission" in text:
        return CodexError("Codex 的权限策略不允许本次请求")
    return CodexError(f"Codex 未接受 {method} 请求，请核对会话和 CLI 版本")


class _RPC:
    """One private app-server process. No daemon changes or raw log forwarding."""

    def __init__(self, workspace, notify=None, disconnected=None):
        self.workspace, self.notify, self.disconnected = workspace, notify, disconnected
        self.process = self.reader = None
        self.closed = False
        self.pending = {}
        self.sequence = 0

    async def start(self):
        if self.closed:
            raise CodexError("Codex 连接已断开，请重新连接")
        if self.process:
            return
        try:
            windows = wincli.IS_WINDOWS
            command = _command(self.workspace)
            options = {"env": wincli.codex_env(self.workspace)} if windows else {}
            self.process = await winjob.spawn(
                *command, "app-server", "--stdio",
                "--disable", "apps", "--disable", "plugins",
                cwd=wincli.neutral_cwd() if windows else "/",
                stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.DEVNULL, limit=_MAX_LINE, **options)
            self.reader = asyncio.create_task(self._read())
            info = await self.call("initialize", {
                "clientInfo": {"name": "swarm_studio", "version": "1.0.0"},
                "capabilities": {"experimentalApi": True, "requestAttestation": False},
            })
            self.home = Path(info["codexHome"]).resolve()
            await self._send({"method": "initialized", "params": {}})
        except BaseException as exc:
            await self.close()
            if isinstance(exc, (asyncio.CancelledError, CodexError)):
                raise
            raise CodexError("Codex 本机服务启动失败，请检查 CLI 版本和登录状态") from None

    async def _send(self, packet):
        if self.closed or not self.process or self.process.returncode is not None:
            raise CodexError("Codex 连接已断开，请核对原会话后再操作")
        self.process.stdin.write((json.dumps(packet, ensure_ascii=False) + "\n").encode())
        await self.process.stdin.drain()

    async def call(self, method, params, timeout=20):
        self.sequence += 1
        seq = self.sequence
        result = self.pending[seq] = asyncio.get_running_loop().create_future()
        try:
            async with asyncio.timeout(timeout):
                await self._send({"id": seq, "method": method, "params": params})
                obj = await result
            if "error" in obj:
                raise _rpc_error(method, obj["error"], params.get("threadId"))
            return obj.get("result") or {}
        except (TimeoutError, OSError):
            raise CodexError(f"无法确认 Codex {method} 结果，请核对原会话，未自动重发") from None
        finally:
            self.pending.pop(seq, None)

    async def _read(self):
        try:
            while line := await self.process.stdout.readline():
                msg = json.loads(line)
                method, seq = msg.get("method"), msg.get("id")
                if method and seq is not None:
                    # No server request is automatically approved.
                    result = {
                        "item/commandExecution/requestApproval": {"decision": "decline"},
                        "item/fileChange/requestApproval": {"decision": "decline"},
                        "item/permissions/requestApproval": {"permissions": {}, "scope": "turn"},
                        "mcpServer/elicitation/request": {"action": "decline", "content": None},
                        "item/tool/requestUserInput": {"answers": {}},
                    }.get(method)
                    await self._send({"id": seq, "result": result} if result is not None else
                                     {"id": seq, "error": {"code": -32601, "message": "Not supported"}})
                    if self.notify:
                        self.notify("swarm/declined", msg.get("params", {}))
                elif method and self.notify:
                    self.notify(method, msg.get("params") or {})
                elif seq in self.pending and not self.pending[seq].done():
                    self.pending[seq].set_result(msg)
        except (OSError, ValueError, TypeError, KeyError):
            pass
        finally:
            self.closed = True
            for req in self.pending.values():
                if not req.done():
                    req.set_exception(CodexError("Codex 已断线，未自动重发"))
            if self.disconnected:
                self.disconnected()

    async def close(self):
        self.closed = True
        if not self.process:
            return
        try:
            self.process.stdin.close()
            try:
                await asyncio.wait_for(self.process.wait(), 1.5 if wincli.IS_WINDOWS else 2)
            except TimeoutError:
                if wincli.IS_WINDOWS:
                    await winjob.stop(self.process)
                else:
                    with contextlib.suppress(ProcessLookupError):
                        self.process.terminate()
                    try:
                        await asyncio.wait_for(self.process.wait(), 2)
                    except TimeoutError:
                        with contextlib.suppress(ProcessLookupError):
                            self.process.kill()
                        await self.process.wait()
        finally:
            winjob.release(self.process)
        if self.reader:
            await asyncio.gather(self.reader, return_exceptions=True)
        self.process = self.reader = None


def _writer_busy(home, tid):
    """True for a held lock, False for free, None when the probe is inconclusive.

    Windows: always None. A probing byte-range lock could itself make the
    owner's lock attempt fail, so thread/resume arbitrates instead.
    """
    if wincli.IS_WINDOWS or fcntl is None:
        return None
    try:
        fd = os.open(home / "thread-writer-locks" / (_id(tid) + ".lock"),
                     os.O_RDONLY | os.O_NOFOLLOW)
    except FileNotFoundError:
        return False
    except OSError:
        return None
    try:
        fcntl.flock(fd, fcntl.LOCK_SH | fcntl.LOCK_NB)
        fcntl.flock(fd, fcntl.LOCK_UN)
        return False
    except BlockingIOError:
        return True
    except OSError:
        return None
    finally:
        os.close(fd)


async def _threads(rpc, tid=None):
    if wincli.IS_WINDOWS and not tid:
        return []
    params = {"cwd": rpc.workspace, "useStateDbOnly": True, "currentAccountOnly": True,
              "sortKey": "updated_at", "limit": 80, "archived": False,
              "sourceKinds": ["appServer", "vscode", "cli", "exec"]}
    if tid:
        params["includedThreadIds"] = [_id(tid)]
    if wincli.IS_WINDOWS:
        # Only a previously verified Studio binding can reach this query.
        params.update(sourceKinds=["appServer"], limit=1)
    rows = (await rpc.call("thread/list", params)).get("data")
    if not isinstance(rows, list) or any(not isinstance(r, dict) for r in rows):
        raise CodexError("Codex 未返回有效的项目会话列表。")
    matching = [r for r in rows if r.get("id") and (not tid or r["id"] == tid) and
                r.get("cwd") and not r.get("archived") and
                _same_dir(r["cwd"], rpc.workspace) and
                not r.get("parentThreadId") and (not wincli.IS_WINDOWS or
                (not r.get("attachedToThreadId") and not r.get("forkedFromId")
                 and r.get("source", "appServer") == "appServer"))]
    if tid and not matching:
        raise CodexError("会话不属于当前账号和共享文件夹，或已归档")
    return matching


def _session_row(rpc, row):
    if wincli.IS_WINDOWS:
        raise CodexError(_WINDOWS_PRIVATE)
    if any(row.get(k) is not None and not isinstance(row[k], str) for k in ("name", "model")):
        raise CodexError("Codex 未返回有效的会话信息。")
    tid = _id(row["id"])
    busy = _writer_busy(rpc.home, tid)
    watchable = row.get("historyMode") == "paginated" and hasattr(select, "kqueue")
    if busy is None:
        status, mode = "状态未知", "无法确认写入状态，请检查 Codex 权限"
    elif busy:
        status = "已打开"
        mode = "原会话队列 · 沿用权限" if watchable else "旧版会话 · 需先关闭原窗口"
    else:
        status, mode = "可接续", "可接续 · 受限模式"
    return {"id": tid, "label": _public(row.get("name") or f"Codex · {tid[-8:]}", 100),
            "model": row.get("model") or "", "status": status, "mode": mode,
            "queueable": busy is True and watchable}


async def inspect_session(workspace: str, tid: str) -> dict:
    """Check one account-scoped project thread without acquiring a writer."""
    if wincli.IS_WINDOWS:
        raise CodexError(_WINDOWS_PRIVATE)
    tid = _id(tid)
    rpc = _RPC(_workspace(workspace))
    try:
        await rpc.start()
        return _session_row(rpc, (await _threads(rpc, tid))[0])
    finally:
        await rpc.close()


async def watch_metrics(root, session, emit):
    await watch_status(root, session, emit, counters=True)


async def watch_status(root, session, emit, *, counters=False):
    """Follow the last turn of a bound paginated thread without starting a CLI."""
    if wincli.IS_WINDOWS:
        raise CodexError(_WINDOWS_PRIVATE)
    root, tid = _workspace(root), _id(session)
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    if not home.is_absolute():
        raise CodexError("无法确认 Codex 数据目录。")
    home = home.resolve()
    meter = LastSample()

    def probe(state, history):
        columns = state.columns("threads")
        mode = " AND history_mode='paginated'" if "history_mode" in columns else ""
        fields = [k for k in ("tokens_used", "updated_at_ms", "rollout_path") if counters and k in columns]
        thread = state.execute("SELECT " + (",".join(fields) or "1") +
                               " FROM threads WHERE id=? AND cwd=? AND archived=0" + mode,
                               (tid, root)).fetchone()
        if not thread:
            return None
        row = history.execute("SELECT status FROM thread_turns WHERE thread_id=? "
                              "ORDER BY rollout_ordinal DESC LIMIT 1", (tid,)).fetchone()
        status = _TURN_STATE.get(row[0]) if row else None
        if status and "tokens_used" in fields:
            return status, meter.read((tuple(thread), status), codex_sample, home, tid, dict(thread))
        return status

    await _watch_status((home / "state_5.sqlite", home / "thread_history_1.sqlite"), probe, emit)


async def _model_info(rpc):
    catalog = await rpc.call("model/list", {"limit": 100, "includeHidden": False})
    visible = [m for m in catalog.get("data", []) if isinstance(m.get("model"), str) and m["model"].strip()
               and not m.get("hidden") and isinstance(m.get("displayName") or "", str)]
    return {"models": [{"id": m["model"], "label": m.get("displayName") or m["model"]} for m in visible],
            "defaultModel": next((m["model"] for m in visible if m.get("isDefault")), "")}


async def discover(workspace: str) -> dict:
    output = dict(available=False, detail="", models=[], sessions=[], actions=[])
    rpc = None
    try:
        rpc = _RPC(_workspace(workspace))
        await rpc.start()
        catalog, threads, limits = await asyncio.gather(_model_info(rpc), _threads(rpc), _quota_snapshot(rpc))
        if limits:
            output["limits"] = limits
        output.update(catalog)
        output["sessions"] = [_session_row(rpc, row) for row in threads]
        output.update(available=True, detail=(
            "Windows 使用工作台自建的 Codex 专属会话，支持即时追加和中止，不读取或接管其他客户端的会话。"
            if wincli.IS_WINDOWS else
            "新会话支持即时追加。已打开的线程由原客户端按队列接收，沿用其模型和权限。"))
    except CodexError as exc:
        output["detail"] = str(exc)
    finally:
        if rpc:
            await rpc.close()
    return output


# A diagnostic must not surface payloads from malformed replies or transport errors.
_PROBE_ERRORS = (CodexError, OSError, AttributeError, TypeError, ValueError, KeyError)


async def _account_status(rpc):
    # Discard the response here. It can also contain email, plan, user and workspace identifiers.
    try:
        async with asyncio.timeout(8):
            reply = await rpc.call("account/read", {"refreshToken": False})
    except _PROBE_ERRORS:
        return "unknown"
    if not isinstance(reply, dict) or type(reply.get("requiresOpenaiAuth")) is not bool:
        return "unknown"
    account = reply.get("account")
    if account is None:
        return "missing" if reply["requiresOpenaiAuth"] else "optional"
    kind = account.get("type") if isinstance(account, dict) else None
    if kind == "chatgpt":
        return "signed_in"
    if kind in ("apiKey", "amazonBedrock", "gcp"):
        return "configured"
    return "unknown"


async def test_connection(workspace: str) -> dict:
    """Read local configuration and scoped metadata only. Never start a thread or a turn."""
    info = dict(available=False, detail="", models=[], sessions=[], actions=[], checks=[], steps=[])

    def row(label, status, detail):
        info["checks"].append(dict(label=label, status=status, detail=detail))

    def issue(label, detail, step, status="fail"):
        row(label, status, detail)
        info.update(detail=detail, steps=[step, "回到 The Hivemind，点「测试连接」复查。"])
        return info

    try:
        root = _workspace(workspace)
    except (RuntimeError, OSError, ValueError, TypeError):
        return issue("工作目录", "当前项目目录不可访问。", "重新选择本机项目目录，并检查读取权限。")
    rpc = _RPC(root)
    try:
        try:
            async with asyncio.timeout(6):
                await rpc.start()
        except _PROBE_ERRORS:
            return issue("Codex CLI", "无法启动 Codex CLI 或连接其本机服务。",
                         "在终端运行 codex --version。若命令不可用或版本较旧，请安装或更新 Codex CLI。")
        row("Codex CLI", "ok", "本机服务已响应。")
        auth = await _account_status(rpc)
        if auth in ("missing", "unknown"):
            info["clearAccount"] = True
            if auth == "missing":
                return issue("登录状态", "本机 Codex 尚未登录。", "在终端运行 codex login，按提示完成登录。")
            return issue("登录状态", "无法确认本机 Codex 的登录状态。",
                         "在终端运行 codex login status 核对登录状态，并检查 Codex CLI 版本。", "unknown")
        row("登录状态", "ok", {
            "signed_in": "本机 Codex 显示已登录。",
            "configured": "Codex 已配置服务凭证，未验证远端权限。",
            "optional": "当前模型服务无需登录 OpenAI。",
        }[auth])
        try:
            # app-server can wait five seconds for the remote catalog before
            # serving its local cache. Keep that legitimate fallback in budget.
            async with asyncio.timeout(12):
                catalog = await _model_info(rpc)
        except TimeoutError:
            return issue("模型列表", "Codex 已连接，读取可用模型超时。",
                         "请检查网络，稍后重新测试。无需重新登录。", "unknown")
        except _PROBE_ERRORS:
            return issue("模型列表", "未能读取 Codex 模型列表。", "请检查 Codex CLI 版本和当前服务的模型配置。")
        if not catalog["models"]:
            return issue("模型列表", "Codex 未列出可选模型。", "请在 Codex 中核对当前服务和账号可用的模型。")
        info.update(catalog)
        row("模型列表", "ok", f"已读取 {len(info['models'])} 个模型。")
        if wincli.IS_WINDOWS:
            row("会话范围", "ok", "Windows 只使用工作台专属会话，不读取其他窗口。")
        else:
            try:
                async with asyncio.timeout(4):
                    info["sessions"] = [_session_row(rpc, r) for r in await _threads(rpc)]
            except _PROBE_ERRORS:
                return issue("项目会话", "未能读取当前项目的 Codex 会话列表。",
                             "请在 Codex 中核对项目目录，并检查本机的读取权限。")
            row("项目会话", "ok", f"本次在当前项目中读到 {len(info['sessions'])} 个会话。")
        info.update(available=True, detail="Codex 本机连接正常。未创建会话或调用模型。")
        return info
    finally:
        await rpc.close()


class _FileEvents:
    """The same public projection for live app-server and selected desktop items."""

    def __init__(self, workspace, emit):
        self.workspace, self.emit = workspace, emit
        self.turn = None
        self.reported = {}

    def _report(self, ref, path, op, status, *, cwd=None, legacy=False):
        phase = ("done" if status == "completed" else
                 "failed" if status in ("failed", "declined") else "request")
        event = file_event(self.workspace, path, op, phase, ref, cwd=cwd)
        if not event:
            return
        # patchUpdated and item/started can describe the exact same operation.
        if event.get("ref"):
            key = (self.turn, event["ref"], event["path"], op)
            previous = self.reported.get(key)
            if previous == phase or previous in ("done", "failed"):
                return
            self.reported[key] = phase
            if len(self.reported) > 2048:
                self.reported.pop(next(iter(self.reported)))
        self.emit(event)
        if op != "read" and (phase == "done" or (legacy and phase == "request")):
            label = {"create": "新增文件", "delete": "删除文件", "move": "移动文件"}.get(op, "修改文件")
            self.emit(dict(type="change", path=event["path"], text=label if phase == "done" else "请求编辑"))

    def change(self, ref, path, kind, destination, status, *, legacy=False):
        if not isinstance(kind, str):
            return
        op = {"add": "create", "delete": "delete", "update": "edit"}.get(kind)
        if not op:
            return
        if kind == "update" and destination is not None:
            # Both ends must be in scope. The destination is the post-move filename.
            if not relative_file(self.workspace, path):
                return
            op, path = "move", destination
        self._report(ref, path, op, status, legacy=legacy)

    def command_read(self, ref, path, cwd, status, exit_code, count):
        # Only Codex's structured read actions are eligible. Never inspect shell
        # text. A compound command has no individual success code for each file.
        if not isinstance(path, str) or (not Path(path).is_absolute() and not cwd):
            return
        if count != 1 or (status == "completed" and (type(exit_code) is not int or exit_code != 0)):
            status = None
        self._report(ref, path, "read", status, cwd=cwd)

    def item(self, item, *, started=False):
        kind, ref = item.get("type"), item.get("id")
        if kind not in ("fileChange", "imageView", "commandExecution") or not _visible(item):
            return
        status = None if started else item.get("status")
        if kind == "imageView":
            # imageView has a path but no success field in current app-server.
            self._report(ref, item.get("path"), "read", status)
        elif kind == "commandExecution":
            actions = item.get("commandActions")
            if isinstance(actions, list):
                for action in actions[:100]:
                    if isinstance(action, dict) and action.get("type") == "read":
                        self.command_read(ref, action.get("path"), item.get("cwd"), status,
                                          item.get("exitCode"), len(actions))
        elif isinstance(item.get("changes"), list):
            for entry in item["changes"][:100]:
                if isinstance(entry, dict) and isinstance(entry.get("kind"), dict):
                    change = entry["kind"]
                    self.change(ref, entry.get("path"), change.get("type"),
                                change.get("move_path", change.get("movePath")), status)


def _child(tid, parent, name, status, model=None):
    return {"type": "child", "id": tid, "parent": parent, "name": _public(name or tid[-8:], 80),
            "status": status, "text": _public(model, 80)}


def _readonly(path):
    if path.is_symlink() or not path.is_file():
        raise CodexError("没有可读取的 Codex 分页记录，请先打开目标会话")
    db = sqlite3.connect(path.as_uri() + "?mode=ro", uri=True, isolation_level=None, timeout=.15)
    db.execute("PRAGMA query_only=ON")
    db.execute("PRAGMA trusted_schema=OFF")
    return db


class _Watch:
    """Non-polling observer of one selected thread and its current spawn tree.

    kqueue reports file changes, not transactions. Coalesce bursts once and
    use committed ordinals as cursors. No command bodies, reasoning or user
    prompt contents are selected. An older answer never satisfies a new run.
    """

    def __init__(self, rpc, tid, receive, lost):
        if not hasattr(select, "kqueue"):
            raise CodexError("已有桌面线程的事件监听需要 macOS kqueue")
        self.loop = asyncio.get_running_loop()
        self.workspace, self.tid = rpc.workspace, tid
        self.receive, self.lost = receive, lost
        self.file_events = _FileEvents(self.workspace, lambda event: self.receive(event["type"], event))
        self.db = self.state = self.kq = self.timer = None
        self.files = []
        self.children = {}
        self.last_usage = None
        self.home = rpc.home
        self.closed = self.replaced = False
        history = rpc.home / "thread_history_1.sqlite"
        try:
            self.db = _readonly(history)
            self.state = _readonly(rpc.home / "state_5.sqlite")
            self.meter_columns = {item[1] for item in self.state.execute("PRAGMA table_info(threads)")}
            self.kq = select.kqueue()
            self._subscribe(Path(str(history) + "-wal"))
            # A token count can arrive after the corresponding turn commit.
            # Only a subscription to the metadata WAL is needed, never a log tail.
            state_wal = rpc.home / "state_5.sqlite-wal"
            if state_wal.is_file():
                self._subscribe(state_wal)
            self.history_dirty = False
            self.loop.add_reader(self.kq.fileno(), self._ready)
            last = self.db.execute(
                "SELECT rollout_ordinal, status, root_turn_id, turn_id FROM thread_turns "
                "WHERE thread_id=? ORDER BY rollout_ordinal DESC LIMIT 1", (tid,)).fetchone()
            self.remote_state = _TURN_STATE.get(last[1]) if last else None
            self.turn_after = last[0] + int(last[1] != "inProgress") if last else 0
            self.item_after = self.db.execute(
                "SELECT COALESCE(MAX(updated_at_ordinal),-1) FROM thread_items WHERE thread_id=?",
                (tid,)).fetchone()[0]
            self.root = (last[2] or last[3]) if last else None
            self._usage()
            self._tree()
        except (sqlite3.Error, OSError, CodexError):
            self.close()
            raise CodexError("无法订阅 Codex 桌面记录，请检查 CLI 版本和分页记录是否可用") from None

    def _subscribe(self, path):
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW)
        self.files.append(fd)
        self.kq.control([select.kevent(fd, filter=select.KQ_FILTER_VNODE,
                        flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                        fflags=select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND |
                        select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME | select.KQ_NOTE_REVOKE)], 0, 0)

    def _ready(self):
        if self.closed:
            return
        try:
            for event in self.kq.control(None, len(self.files), 0):
                if event.ident == self.files[0]:
                    self.history_dirty = True
                if event.fflags & (select.KQ_NOTE_DELETE | select.KQ_NOTE_RENAME | select.KQ_NOTE_REVOKE):
                    self.replaced = True
            if not self.timer:
                self.timer = self.loop.call_later(.085, self._read)
        except OSError:
            self._fail()

    def _fail(self):
        self.close()
        self.lost("Codex 桌面记录已关闭或更新，请重新连接并核对原会话")

    def close(self):
        if self.closed:
            return
        self.closed = True
        if self.timer:
            self.timer.cancel()
        if self.kq:
            self.loop.remove_reader(self.kq.fileno())
            self.kq.close()
        for fd in self.files:
            os.close(fd)
        for db in (self.db, self.state):
            if db:
                db.close()

    def _tree(self):
        if not self.root:
            return
        rows = self.state.execute("""
            WITH RECURSIVE tree(id,parent,depth) AS (
              SELECT ?, '', 0 UNION ALL
              SELECT e.child_thread_id, e.parent_thread_id, t.depth+1
              FROM tree t JOIN thread_spawn_edges e ON e.parent_thread_id=t.id
              JOIN threads c ON c.id=e.child_thread_id
              WHERE t.depth<12 AND c.cwd=? AND c.archived=0 LIMIT 256)
            SELECT t.id, t.parent, c.agent_nickname, c.agent_path, c.model
            FROM tree t JOIN threads c ON t.id=c.id WHERE t.depth>0 ORDER BY t.depth
        """, (self.tid, self.workspace)).fetchall()
        for tid, parent, nick, path, model in rows:
            turn = self.db.execute(
                "SELECT root_turn_id,status FROM thread_turns WHERE thread_id=? "
                "ORDER BY rollout_ordinal DESC LIMIT 1", (tid,)).fetchone()
            if not turn or turn[0] != self.root:
                continue
            child = _child(tid, "" if parent == self.tid else parent,
                           nick or (path or "").split("/")[-1], _STATUS.get(turn[1], "waiting"), model)
            if self.children.get(tid) != child:
                self.children[tid] = child
                self.receive("child", child)

    def _usage(self):
        extra = ",rollout_path,updated_at_ms" if {"rollout_path", "updated_at_ms"} <= self.meter_columns else ""
        row = self.state.execute(
            "SELECT tokens_used,model" + extra + " FROM threads WHERE id=? AND cwd=? AND archived=0",
            (self.tid, self.workspace)).fetchone()
        if not row:
            raise CodexError("Codex 会话已不在这个共享目录中")
        if row != self.last_usage:
            self.last_usage = row
            total, model, *metadata = row
            # A newly created record has DEFAULT 0 even if no usage was reported.
            if type(total) is int and total > 0:
                data = {"type": "usage", "scope": "session", "total": total}
                if metadata:
                    sample = codex_sample(self.home, self.tid, dict(tokens_used=total,
                                          rollout_path=metadata[0], updated_at_ms=metadata[1]))
                    if sample:
                        data.update({k:v for k,v in sample.items() if k!="type"})
                if model:
                    data["model"] = _public(model, 100)
                self.receive("usage", data)

    def _answer(self, turn, item):
        # Moderated/hidden messages must not be recovered through a side channel.
        row = self.db.execute("""
            SELECT substr(json_extract(item_json,'$.text'),1,?) FROM thread_items
            WHERE thread_id=? AND turn_id=? AND item_id=? AND item_type='agentMessage'
              AND COALESCE(json_extract(item_json,'$.phase'),'final_answer') IN ('final_answer','finalAnswer')
              AND COALESCE(json_extract(item_json,'$.moderation.moderated'),0)=0
              AND COALESCE(json_extract(item_json,'$.moderation.display.mode'),'show')='show'
        """, (_MAX_ANSWER, self.tid, turn, item)).fetchone()
        return _public(row[0]) if row else ""

    def _file_item(self, turn, item, kind):
        # Restrict the SQLite projection to the selected, visible item and
        # the same metadata fields as live notifications. No diff or command.
        params = (self.tid, turn, item, kind)
        self.file_events.turn = turn
        visible = """
            WHERE i.thread_id=? AND i.turn_id=? AND i.item_id=? AND i.item_type=?
              AND COALESCE(json_extract(i.item_json,'$.moderation.moderated'),0)=0
              AND COALESCE(json_extract(i.item_json,'$.moderation.display.mode'),'show')='show'
        """
        if kind == "fileChange":
            rows = self.db.execute("""
                SELECT json_extract(c.value,'$.path'), json_extract(c.value,'$.kind.type'),
                       coalesce(json_extract(c.value,'$.kind.move_path'),json_extract(c.value,'$.kind.movePath')),
                       json_extract(i.item_json,'$.status')
                FROM thread_items i, json_each(i.item_json,'$.changes') c
            """ + visible + """
                AND c.type='object' AND json_type(c.value,'$.path')='text'
                AND coalesce(json_type(c.value,'$.kind.move_path'),'null') IN ('text','null')
                AND coalesce(json_type(c.value,'$.kind.movePath'),'null') IN ('text','null')
                LIMIT 100
            """, params)
            for path, change, destination, status in rows:
                self.file_events.change(item, path, change, destination, status, legacy=status is None)
        elif kind == "commandExecution":
            rows = self.db.execute("""
                SELECT json_extract(c.value,'$.path'), json_extract(i.item_json,'$.cwd'),
                       json_extract(i.item_json,'$.status'), json_extract(i.item_json,'$.exitCode'),
                       json_array_length(i.item_json,'$.commandActions')
                FROM thread_items i, json_each(i.item_json,'$.commandActions') c
            """ + visible + """
                AND c.type='object' AND json_type(c.value,'$.path')='text'
                AND json_extract(c.value,'$.type')='read' LIMIT 100
            """, params)
            for path, cwd, status, code, count in rows:
                self.file_events.command_read(item, path, cwd, status, code, count)
        elif kind == "imageView":
            row = self.db.execute("""
                SELECT json_extract(i.item_json,'$.path'),json_extract(i.item_json,'$.status')
                FROM thread_items i
            """ + visible + " AND json_type(i.item_json,'$.path')='text'", params).fetchone()
            if row:
                self.file_events.item(dict(type=kind, id=item, path=row[0], status=row[1]))

    def _read(self):
        self.timer = None
        if self.replaced:
            self._fail()
            return
        try:
            self._usage()
            if not self.history_dirty:
                return
            self.history_dirty = False
            self.db.execute("BEGIN")
            turns = self.db.execute("""
                SELECT turn_id,rollout_ordinal,status,final_agent_item_id,root_turn_id
                FROM thread_turns WHERE thread_id=? AND rollout_ordinal>=?
                ORDER BY rollout_ordinal LIMIT 128
            """, (self.tid, self.turn_after)).fetchall()
            items = self.db.execute("""
                SELECT turn_id,item_id,item_type,updated_at_ordinal,
                CASE WHEN item_type='userMessage' THEN json_extract(item_json,'$.clientId') END,
                CASE WHEN item_type='agentMessage' AND json_extract(item_json,'$.phase')='commentary'
                     AND COALESCE(json_extract(item_json,'$.moderation.moderated'),0)=0
                     AND COALESCE(json_extract(item_json,'$.moderation.display.mode'),'show')='show'
                     THEN substr(json_extract(item_json,'$.text'),1,350) END
                FROM thread_items WHERE thread_id=? AND updated_at_ordinal>?
                ORDER BY updated_at_ordinal LIMIT 1024
            """, (self.tid, self.item_after)).fetchall()
            if len(turns) >= 128 or len(items) >= 1024:
                raise CodexError("Codex 记录量超限")
            for turn, item, kind, ordinal, client, note in items:
                self.item_after = max(self.item_after, ordinal)
                if client:
                    self.receive("client", (turn, client))
                if note or kind in _ACTIVITY:
                    self.receive("activity", {"type": "activity", "text": _public(note or _ACTIVITY[kind])})
                if kind in ("fileChange", "commandExecution", "imageView"):
                    self._file_item(turn, item, kind)
            for turn, ordinal, status, final, root in turns:
                self.root = root or turn
                self.turn_after = ordinal + int(status != "inProgress")
                if status != "inProgress":
                    answer = self._answer(turn, final) if status == "completed" and final else ""
                    self.receive("end", (turn, status, answer))
            if turns or items:
                self._tree()
            self.db.execute("COMMIT")
            # A single WAL notification can contain several turns. Publish
            # only the current state, without animating old work on replay.
            if turns:
                status = _TURN_STATE.get(turns[-1][2])
                if status and status != self.remote_state:
                    self.remote_state = status
                    self.receive("remote", dict(type="remote", status=status))
        except (sqlite3.Error, CodexError, OSError, ValueError):
            self._fail()


def _input(text):
    return [{"type": "text", "text": text, "text_elements": []}]


def _visible(item):
    mod = item.get("moderation") or {}
    return not mod.get("moderated") and (mod.get("display") or {}).get("mode", "show") == "show"


class Adapter:
    def __init__(self, workspace: str, bee: dict, emit):
        self.workspace = _workspace(workspace)
        self.emit = emit
        self.file_events = _FileEvents(self.workspace, emit)
        self.ephemeral = bee.get("ephemeral") is True
        if self.ephemeral and (bee.get("session", "") != "" or bee.get("attached", False) is not False):
            raise CodexError("临时 Codex 任务不能指定或接入已有会话。")
        self.session = _id(bee["session"]) if bee.get("session") else ""
        if wincli.IS_WINDOWS and (
                bee.get("attached", False) is not False or
                (self.session and (bee.get("attached") is not False or
                                   bee.get("windowsOwnedSession") != self.session))):
            raise CodexError(_WINDOWS_PRIVATE)
        # Legacy direct adapters accepted a selected session without an
        # attached field. Never infer this grant from a recovery policy.
        self._no_fork = wincli.IS_WINDOWS or self.ephemeral or bee.get("noFork") is True
        legacy = not self._no_fork and "forkOnConflict" not in bee
        self._allow_external = bool(self.session and bee.get("attached", legacy) is True)
        self._fork_on_conflict = (not self._no_fork and bee.get("attached") is False
                                  and bee.get("forkOnConflict") is True)
        self.model = bee.get("model") or ""
        self.write = bee.get("role") == "worker" and bee.get("write") is True
        self.rpc = _RPC(self.workspace, self._event, self._disconnected)
        self._lock = asyncio.Lock()
        self._stop = asyncio.Event()
        self._closed = self._owned = self._observing = False
        self._answer = self._watch = self._client = self._queue_id = self._turn = None
        self._saw = {}
        self._tails = {}
        self._children = {}
        self._final = ""
        self._watch_error = None
        self._last_remote = None
        self._active_model = ""
        self._limits = {}

    @property
    def owns_session(self) -> bool:
        process = self.rpc.process
        return self._owned and process is not None and process.returncode is None

    def _status(self, text):
        self.emit({"type": "status", "text": text})

    def _remote(self, status):
        if self._observing and not self._closed and status and status != self._last_remote:
            self._last_remote = status
            self.emit(dict(type="remote", status=status))

    def _fail(self, reason):
        if self._answer and not self._answer.done():
            self._answer.set_exception(CodexError(reason))

    def _disconnected(self):
        if not self._closed:
            self._fail("本机 Codex 已断线，未自动重发。请核对原会话")
            self._stop.set()

    def _lost(self, detail):
        self._watch_error = detail
        if not self._owned:
            self._fail(detail)
        self._stop.set()

    def _finish(self, status, text):
        if not self._answer or self._answer.done():
            return
        if status == "completed" and text.strip():
            self._answer.set_result(text)
        elif status == "completed":
            self._fail("Codex 已结束，但没有可展示的最终答复")
        elif status == "interrupted":
            self._fail("Codex 回合已中止")
        else:
            self._fail("Codex 回合未成功，请核对原会话、可用额度和模型")

    def _passive(self, kind, data):
        if self._owned:
            return
        if kind == "remote":
            self._remote(data["status"])
        elif kind == "client":
            turn, client = data
            if client == self._client:
                self._turn = turn
                self._status("原 Codex 客户端已开始处理这条消息")
        elif kind == "end":
            turn, status, answer = data
            if self._turn == turn and self._client:
                self._finish(status, answer)
            elif self._observing and answer:
                self.emit({"type": "incoming", "text": answer})
        elif self._observing or self._answer:
            self.emit(data)

    def _subscribe(self, rpc, row):
        if wincli.IS_WINDOWS:
            raise CodexError(_WINDOWS_PRIVATE)
        if row.get("historyMode") != "paginated":
            raise CodexError("旧版 Codex 线程不支持实时订阅。请先关闭原线程，再从这里接续")
        if not self._watch or self._watch.closed:
            self._watch = _Watch(rpc, self.session, self._passive, self._lost)
        if self._watch_error:
            raise CodexError(self._watch_error)
        self._remote(self._watch.remote_state)

    async def observe(self):
        if wincli.IS_WINDOWS:
            raise CodexError(_WINDOWS_PRIVATE)
        if self.ephemeral or not self.session:
            return
        try:
            async with self._lock:
                if self._closed:
                    return
                self._observing = True
                if not self._owned:
                    # A passive bee should not hold another idle CLI process.
                    check = _RPC(self.workspace)
                    try:
                        await check.start()
                        row = (await _threads(check, self.session))[0]
                        self._subscribe(check, row)
                    finally:
                        await check.close()
                self._status("已订阅 Codex 公开回复与子代理进度")
            await self._stop.wait()
            if self._watch_error and not self._closed:
                raise CodexError(self._watch_error)
        finally:
            self._observing = False
            self._last_remote = None
            if not self._answer:
                self._unwatch()

    def _unwatch(self):
        if self._watch:
            self._watch.close()
            self._watch = None

    def _child_event(self, tid, parent, name, status, model=None):
        if not tid or tid == self.session or not (parent == self.session or parent in self._children):
            return
        previous = self._children.get(tid, {})
        child = _child(tid, "" if parent == self.session else parent, name or previous.get("name"),
                       status, model or previous.get("text"))
        if previous != child:
            self._children[tid] = child
            self.emit(child)

    def _event(self, method, p):
        if not self._owned or self._closed:
            return
        tid, item, turn = p.get("threadId"), p.get("item", {}), p.get("turn", {})
        if method == "account/rateLimits/updated":
            windows = _limits(p)
            for window in windows:
                key = window["name"]
                self._limits[key] = self._limits.get(key, {}) | window
            if windows:
                self.emit({"type": "usage", "scope": "session", "limits": list(self._limits.values())[:16]})
            return
        if method == "thread/tokenUsage/updated" and tid == self.session:
            fields = _tokens(p.get("tokenUsage") or {})
            if fields:
                if self._active_model:
                    fields["model"] = self._active_model
                self.emit({"type": "usage", "scope": "session", **fields})
            return
        if method == "thread/started":
            th = p.get("thread") or {}
            if _same_dir(th.get("cwd"), self.workspace, resolve=False):
                self._child_event(th.get("id"), th.get("parentThreadId"), th.get("agentNickname"),
                                  "running", th.get("model"))
            return
        if method in ("item/started", "item/completed"):
            if item.get("type") == "subAgentActivity":
                status = {"started": "running", "interacted": "running", "interrupted": "stopped",
                          "completed": "done"}.get(item.get("kind"), "waiting")
                name = (item.get("agentPath") or "").split("/")[-1]
                self._child_event(item.get("agentThreadId"), tid, name, status, item.get("model"))
            if item.get("type") == "collabAgentToolCall":
                for child in item.get("receiverThreadIds", []):
                    state = (item.get("agentsStates") or {}).get(child) or {}
                    if child in self._children or item.get("tool") == "spawnAgent":
                        parent = self._children.get(child, {}).get("parent", tid) or self.session
                        self._child_event(child, parent, None,
                                          _STATUS.get(state.get("status"), "running"), item.get("model"))
        if tid in self._children and method in ("turn/started", "turn/completed"):
            self._child_event(tid, self._children[tid]["parent"] or self.session, None,
                              _STATUS.get(turn.get("status"), "running"))
        if tid != self.session:
            return
        if method == "thread/status/changed":
            self._remote(_thread_state(p.get("status")))
            return
        if method == "turn/started":
            self._turn = turn.get("id")
            self._saw.clear()
            self._tails.clear()
            self._final = ""
        if not self._turn or (p.get("turnId") or turn.get("id")) not in (None, self._turn):
            return
        if method in ("turn/started", "turn/completed"):
            self._remote(_TURN_STATE.get(turn.get("status")))
        if method in ("item/started", "item/completed"):
            self.file_events.turn = self._turn
            self.file_events.item(item, started=method == "item/started")
        elif method == "item/fileChange/patchUpdated":
            self.file_events.turn = self._turn
            self.file_events.item(dict(type="fileChange", id=p.get("itemId"),
                                       changes=p.get("changes")), started=True)
        if method == "turn/completed":
            if self._answer and not self._answer.done():
                self._finish(turn.get("status"), self._final)
            elif self._observing and self._final:
                self.emit({"type": "incoming", "text": self._final})
            self._turn = None
        elif method == "item/started":
            kind = item.get("type")
            if kind in _ACTIVITY:
                self.emit({"type": "activity", "text": _ACTIVITY[kind]})
            if kind == "agentMessage" and _visible(item):
                self._saw[item.get("id")] = item.get("phase") or "unknown"
        elif method == "item/agentMessage/delta":
            key = p.get("itemId")
            if self._saw.get(key) in ("final_answer", "finalAnswer", "unknown"):
                # A credential marker can span any number of small deltas.
                # Stop partial delivery and rely on the scrubbed final answer.
                text = str(p.get("delta") or "")
                fragment = self._tails.get(key, "") + text
                if _SECRET_START.search(fragment):
                    self._saw.pop(key, None)
                else:
                    self._tails[key] = fragment[-32:]
                    self.emit({"type": "delta", "text": _public(text, 8192)})
        elif method == "item/completed":
            if item.get("type") == "agentMessage" and _visible(item):
                if item.get("phase") in ("commentary", "partial_answer"):
                    self.emit({"type": "activity", "text": _public(item.get("text"), 350)})
                elif item.get("phase") in ("final_answer", "finalAnswer", None):
                    self._final = _public(item.get("text"))
        elif method == "turn/plan/updated":
            steps = p.get("plan") or []
            done = sum(s.get("status") == "completed" for s in steps)
            self.emit({"type": "activity", "text": f"计划进度 {done}/{len(steps)}"})
        elif method == "turn/diff/updated":
            self.emit({"type": "activity", "text": "Codex 已更新项目改动"})
        elif method == "model/rerouted":
            self._active_model = _public(p.get("toModel"), 100)
            self._status("原服务切换模型至 " + self._active_model)
        elif method == "swarm/declined":
            self._status("已拒绝本机额外授权请求，请在原客户端处理")

    def _private_config(self):
        config = {}
        if self.write:
            config["sandbox_workspace_write"] = {
                "writable_roots": [self.workspace], "network_access": False,
                "exclude_tmpdir_env_var": True, "exclude_slash_tmp": True,
            }
        if self.ephemeral:
            # A managed task can only depend on the supervisor's assignments.
            # Keep this hard restriction scoped to temporary sessions: the
            # current CLI retains tool removals across normal resumptions.
            config["agents"] = {"enabled": False}
        return config

    def _validate_private(self, result):
        thread = result["thread"]
        tid = _id(thread["id"])
        roots = result.get("runtimeWorkspaceRoots")
        dedicated = wincli.IS_WINDOWS and not self.ephemeral
        wrong_id = (self.session and tid != self.session) if dedicated else tid == self.session
        if (thread["id"] != tid or wrong_id or
                thread.get("parentThreadId") or thread.get("attachedToThreadId") or
                thread.get("status", {}).get("type") != "idle" or
                thread.get("canAcceptDirectInput") is not True or
                not _same_dir(thread.get("cwd"), self.workspace, resolve=False) or
                not _same_dir(result.get("cwd"), self.workspace, resolve=False) or
                not isinstance(roots, list) or len(roots) != 1 or
                not _same_dir(roots[0], self.workspace, resolve=False)):
            raise CodexError("会话来源、项目目录或写入权与请求不符")
        if self.ephemeral:
            if thread.get("ephemeral") is not True or thread.get("path") is not None or thread.get("forkedFromId"):
                raise CodexError("Codex 未确认临时会话")
        elif dedicated:
            if thread.get("ephemeral") or thread.get("forkedFromId") or thread.get("source", "appServer") != "appServer":
                raise CodexError(_WINDOWS_PRIVATE)
        elif thread.get("ephemeral") or thread.get("forkedFromId") != self.session:
            raise CodexError("分支来源与请求不符")
        if self.model and (result.get("model") != self.model or thread.get("model") != self.model):
            raise CodexError("会话未采用指定模型")
        sandbox = result["sandbox"]
        writable = sandbox.get("writableRoots")
        writable_ok = writable == [] or (isinstance(writable, list) and len(writable) == 1 and
                                         _same_dir(writable[0], self.workspace, resolve=False))
        if (result.get("approvalPolicy") != "never" or sandbox.get("networkAccess") is not False or
                sandbox.get("type") != ("workspaceWrite" if self.write else "readOnly") or
                (self.write and (not writable_ok or
                                 sandbox.get("excludeTmpdirEnvVar") is not True or
                                 sandbox.get("excludeSlashTmp") is not True))):
            raise CodexError("会话沙箱或联网权限与请求不符")
        return tid

    async def _fork(self, params):
        # Never copy conversation text or submit the pending prompt to the
        # original client. Codex snapshots its own history into a new thread.
        if self._no_fork:
            raise CodexError("本次不允许创建 Codex 分支。")
        req = dict(params, threadId=self.session, excludeTurns=True)
        if config := self._private_config():
            req["config"] = config
        try:
            result = await self.rpc.call("thread/fork", req)
            tid = self._validate_private(result)
            # Require the new ID to be visible to the same account and project.
            await _threads(self.rpc, tid)
            # The studio can reject a stale binding. Do not change this
            # adapter's target or issue turn/start until it accepts the ID.
            self.emit({"type": "session", "id": tid, "forkedFrom": self.session})
            return result
        except (CodexError, KeyError, TypeError, AttributeError) as exc:
            detail = str(exc) if isinstance(exc, CodexError) else "分支回执不完整"
            raise CodexError(f"原会话仍由其他客户端管理，无法确认独立分支。{detail}。"
                             "已保留原绑定，未发送消息。可在原客户端释放会话后重试") from None

    async def _connect(self):
        await self.rpc.start()
        if self._owned:
            return
        params = {"cwd": self.workspace, "approvalPolicy": "never",
                  "sandbox": "workspace-write" if self.write else "read-only",
                  "runtimeWorkspaceRoots": [self.workspace]}
        if self.model:
            params["model"] = self.model
        if wincli.IS_WINDOWS and self.write:
            params["config"] = self._private_config()
        forked = False
        if self.ephemeral:
            # The ID exists only in this CLI process. Never resume it, return
            # it as a binding, or fall back to a persistent thread.
            if self.session:
                raise CodexError("临时 Codex 任务不能续接已有会话。")
            result = await self.rpc.call("thread/start", {
                **params, "historyMode": "paginated", "ephemeral": True,
                "config": self._private_config(),
            })
            try:
                self._validate_private(result)
            except (CodexError, KeyError, TypeError, AttributeError) as exc:
                detail = str(exc) if isinstance(exc, CodexError) else "临时会话回执不完整"
                raise CodexError(f"{detail}。未发送消息，未切换为持久会话。") from None
        elif self.session:
            row = (await _threads(self.rpc, self.session))[0]
            busy = _writer_busy(self.rpc.home, self.session)
            # Windows has no non-intrusive probe: thread/resume is the arbiter,
            # and its exact "active writer" refusal is handled below.
            if busy is None and not wincli.IS_WINDOWS:
                raise CodexError("无法确认 Codex 写入状态，请检查本机权限。未发送消息")
            try:
                # A busy probe alone is not proof. Let resume arbitrate the
                # managed thread, including when the old owner just exited.
                if busy and not self._fork_on_conflict:
                    raise _OwnedElsewhere()
                result = await self.rpc.call("thread/resume", {
                    **params, "threadId": self.session, "excludeTurns": True,
                })
            except _OwnedElsewhere:
                if wincli.IS_WINDOWS:
                    raise CodexError("此专属会话正在其他 Codex 窗口使用，未创建分支或提交消息。"
                                     "请先关闭占用该会话的窗口，或在工作台新建会话。") from None
                if self._fork_on_conflict:
                    try:
                        result = await self._fork(params)
                    except BaseException:
                        # A failed validation or cancelled RPC may have left
                        # a new writer in this process. Release only our own.
                        self.rpc.disconnected = None
                        await self.rpc.close()
                        self.rpc = _RPC(self.workspace, self._event, self._disconnected)
                        raise
                    forked = True
                elif not self._allow_external:
                    if self._no_fork:
                        raise CodexError("Codex 原会话仍在其他窗口打开，本次未创建分支。"
                                         "请先接入原会话或在原窗口释放会话。") from None
                    raise CodexError("该会话已由其他客户端接管。请明确选择已打开的原会话后再加入") from None
                else:
                    if self.model and row.get("model") and self.model != row["model"]:
                        raise CodexError("已打开的 Codex 线程沿用原模型。请选择原模型或创建新会话") from None
                    self._subscribe(self.rpc, row)
                    return
        else:
            result = await self.rpc.call("thread/start", {**params, "historyMode": "paginated"})
        if wincli.IS_WINDOWS and not self.ephemeral:
            try:
                self._validate_private(result)
            except (KeyError, TypeError, AttributeError):
                raise CodexError("Codex 未确认专属会话的项目或权限，未发送消息。") from None
        thread = result.get("thread") or {}
        tid = _id(thread.get("id"))
        if (self.session and not forked and tid != self.session) or thread.get("canAcceptDirectInput") is False:
            raise CodexError("Codex 未允许加入所选会话")
        if not _same_dir(thread.get("cwd") or "/", self.workspace):
            raise CodexError("Codex 未使用指定的共享目录")
        if result.get("sandbox", {}).get("type") != ("workspaceWrite" if self.write else "readOnly"):
            raise CodexError("Codex 未采用要求的沙箱，已停止发送")
        if wincli.IS_WINDOWS and not self.ephemeral:
            # Studio must accept the binding before a later run can reuse it.
            # A rejected writer must not stay live after this failed turn.
            try:
                self.emit({"type": "session", "id": tid})
            except BaseException:
                self.rpc.disconnected = None
                await self.rpc.close()
                self.rpc = _RPC(self.workspace, self._event, self._disconnected)
                raise
        self.session, self._owned = tid, True
        self._active_model = _public(result.get("model") or thread.get("model"), 100)
        self._unwatch()
        if not wincli.IS_WINDOWS and not forked and not self.ephemeral:
            self.emit({"type": "session", "id": tid})

    async def _submit(self, prompt, context=None, *, images=()):
        if not self._owned and (context is not None or images):
            raise CodexError("当前会话由原客户端管理，本次未发送。")
        self._client = str(uuid.uuid4())
        params = {"threadId": self.session, "input": _input(prompt) if prompt.strip() else [],
                  "clientUserMessageId": self._client}
        if context is not None:
            params["additionalContext"] = context
        if self._owned:
            # Inline only in this turn's user input, never in reusable context or the desktop queue.
            for image in images:
                params["input"].append({"type": "image", "url": f"data:{image['mime']};base64,{image['data']}"})
            policy = {"type": "readOnly", "networkAccess": False}
            if self.write:
                policy = {"type": "workspaceWrite", "networkAccess": False,
                          "writableRoots": [self.workspace], "excludeTmpdirEnvVar": True,
                          "excludeSlashTmp": True}
            params.update(sandboxPolicy=policy, approvalPolicy="never")
            if self.model:
                params["model"] = self.model
            response = await self.rpc.call("turn/start", params)
            if not self._answer.done():
                self._turn = response.get("turn", {}).get("id")
                if not self._turn:
                    raise CodexError("Codex 未返回回合编号，请检查原会话")
        else:
            if wincli.IS_WINDOWS:
                raise CodexError(_WINDOWS_PRIVATE)
            response = await self.rpc.call("thread/queue/add", params)
            submission = response.get("queuedSubmission") or {}
            if submission.get("clientUserMessageId") != self._client or not submission.get("id"):
                raise CodexError("无法确认 Codex 原会话的排队回执，请先核对，未重发")
            self._queue_id = submission["id"]
            if not self._turn:
                self._status("已送入原 Codex 队列，等待原客户端接收。当前回合不会被打断")

    async def run_hive(self, goal: str, rules: str, notes: str, *, images=()) -> str:
        """Only the actual user input becomes the thread preview and visible question."""
        if self._allow_external:
            raise CodexError("不能替换原客户端的会话资料。")
        # Client context values are byte-limited. Even four-byte code points
        # fit in 32 kB per piece. Never elevate Markdown or peer output.
        context = {"hive_rules": {"kind": "application", "value": rules}}
        for i in range(0, len(notes), 8000):
            key = f"hive_notes_{i // 8000:03d}"
            context[key] = {"kind": "untrusted", "name": key, "value": notes[i:i + 8000]}
        return await self.run(goal, context=context, images=images)

    async def run(self, prompt: str, *, context=None, images=()) -> str:
        if images and self._allow_external:
            raise CodexError("不能向接入的 Codex 原会话发送图片，请选择工作台专属会话。")
        if not images and not prompt.strip():
            raise CodexError("消息为空")
        if self._answer:
            raise CodexError("此 Codex 会话正在处理另一回合")
        self._answer = asyncio.get_running_loop().create_future()
        try:
            async with self._lock:
                if self._closed:
                    raise CodexError("Codex 会话已断开")
                await self._connect()
                await self._submit(prompt, context, images=images)
            # Cancellation must leave the receipt live for cancel() to interrupt
            # the owning turn. Consume the receipt only here or in finally.
            await asyncio.wait((self._answer,))
            return self._answer.result()
        except asyncio.CancelledError:
            with contextlib.suppress(CodexError):
                await self.cancel()
            raise
        finally:
            if self._answer.done() and not self._answer.cancelled():
                self._answer.exception()
            self._answer = self._client = self._queue_id = self._turn = None
            if not self._observing:
                self._unwatch()

    async def steer(self, text: str) -> bool:
        async with self._lock:
            if not self._owned or not self._answer or self._answer.done() or not self._turn:
                return False
            await self.rpc.call("turn/steer", {"threadId": self.session, "expectedTurnId": self._turn,
                                             "input": _input(text), "clientUserMessageId": str(uuid.uuid4())})
            return True

    async def cancel(self):
        async with self._lock:
            if not self._answer or self._answer.done():
                return
            if self._owned and self._turn:
                await self.rpc.call("turn/interrupt", {"threadId": self.session, "turnId": self._turn})
            elif not self._owned and self._queue_id:
                result = await self.rpc.call("thread/queue/delete", {
                    "threadId": self.session, "queuedSubmissionId": self._queue_id,
                })
                if not result.get("deleted"):
                    raise CodexError("原客户端已取走消息或队列已变化，请在原 Codex 会话中停止")
            elif self._client:
                raise CodexError("未收到 Codex 回执，请核对原客户端，未重复提交")
            self._fail("Codex 任务已取消")

    async def close(self):
        if self._closed:
            return
        self._closed = True
        self._stop.set()
        self._unwatch()
        try:
            await self.cancel()
        finally:
            self._fail("已断开 Codex 连接")
            await self.rpc.close()
