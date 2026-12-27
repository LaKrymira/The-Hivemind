"""Claude Code through Cage on macOS. Each turn has a private, streamed CLI pipe."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
import hashlib
import json
import math
import os
from pathlib import Path
import re
import shutil
import signal
import stat
import tempfile
import time
import uuid

from common import clean
from . import cage_models
from .file_events import file_event


_PLUGIN = "swarm-bridge"
_ACTIVE: set[tuple[str, str]] = set()
_LIMIT = 4 * 1024 * 1024
_FILE_TOOLS = {"Read": "read", "Write": "write", "Edit": "edit",
               "NotebookEdit": "edit", "MultiEdit": "edit"}


class CageError(RuntimeError):
    """A user-facing error without CLI transcript, account or credential content."""


def _binary() -> str:
    for path in (Path("/Applications/Cage.app/Contents/Resources/cage"), Path.home() / ".local/bin/cage"):
        if path.is_file() and os.access(path, os.X_OK):
            return str(path)
    found = shutil.which("cage")
    if found and Path(found).is_absolute():
        return found
    raise CageError("未找到 Mac 上的 Cage 命令。请在 Cage 中安装终端命令。")


def _workspace(workspace: str) -> Path:
    p = Path(workspace)
    if not p.is_absolute() or not p.is_dir():
        raise CageError("请先选择本机项目文件夹。")
    p = p.resolve(strict=True)
    home = Path.home().resolve()
    if p == home or p in home.parents or p == Path(p.anchor) or any(
            p.is_relative_to(home / name) for name in (".claude-cage", ".ssh", ".gnupg", ".codex", ".claude")):
        raise CageError("请仅选择要共享的项目文件夹，不能使用主目录、账户配置或系统根目录。")
    return p


def _enrolled(root: Path, status: dict) -> bool:
    # A nested project can use an already shared parent, but inference still
    # runs in the exact selected directory. A sibling with the same prefix cannot.
    return any(isinstance(path, str) and os.path.isabs(path) and root.is_relative_to(Path(path))
               for path in status.get("projects") or [])


def _uuid(value) -> bool:
    try:
        return isinstance(value, str) and str(uuid.UUID(value)) == value
    except ValueError:
        return False


def _session_file(root: Path) -> Path:
    home = Path(os.environ.get("SWARM_STUDIO_HOME") or Path.home() / ".local/share/swarm-studio").expanduser()
    return home / "cage-sessions" / (hashlib.sha256(os.fsencode(root)).hexdigest() + ".json")


def _known(root: Path) -> dict:
    # The index only stores IDs created through this application, never chats,
    # credentials, prompts, titles, or arbitrary histories from the guest.
    path = _session_file(root)
    try:
        if path.parent.is_symlink() or path.is_symlink() or path.stat().st_size > 131072:
            return {}
        data = json.loads(path.read_text("utf-8"))
        if isinstance(data, dict):
            return {k: v for k, v in data.items() if _uuid(k) and isinstance(v, dict)
                    and isinstance(v.get("model"), str) and isinstance(v.get("label"), str)}
    except (OSError, ValueError):
        pass
    return {}


def _remember(root: Path, sid: str, model: str) -> None:
    path = _session_file(root)
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    st = path.parent.lstat()
    if not stat.S_ISDIR(st.st_mode) or st.st_uid != os.getuid() or st.st_mode & 0o077:
        raise OSError("unsafe session index")
    known = _known(root)
    known.pop(sid, None)
    known[sid] = {"model": model, "label": time.strftime("Claude · %m/%d %H:%M · ") + sid[:8]}
    with tempfile.NamedTemporaryFile("w", dir=path.parent, encoding="utf-8", delete=False) as out:
        temp = Path(out.name)
        try:
            json.dump(dict(list(known.items())[-200:]), out, ensure_ascii=False)
            out.flush()
            os.replace(temp, path)
        finally:
            temp.unlink(missing_ok=True)


async def _stop(proc) -> None:
    if proc.returncode is not None:
        return
    # Signal only this subprocess. Never stop Cage, its VM or another terminal.
    for sig in (signal.SIGINT, signal.SIGTERM, signal.SIGKILL):
        try:
            proc.send_signal(sig)
        except ProcessLookupError:
            return
        try:
            await asyncio.wait_for(proc.wait(), 2)
            return
        except asyncio.TimeoutError:
            if proc.returncode is not None:
                return
    raise CageError("未能确认这次 Cage 调用已结束，请检查当前任务。")


async def _short(args, *, data=None, cwd=None, timeout=10):
    try:
        proc = await asyncio.create_subprocess_exec(
            _binary(), *args, cwd=cwd or "/", stdin=asyncio.subprocess.PIPE if data else asyncio.subprocess.DEVNULL,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
    except OSError:
        raise CageError("无法启动 Cage 命令，请检查安装和目录权限。") from None
    try:
        output, _ = await asyncio.wait_for(proc.communicate(data), timeout)
        return proc.returncode, output
    except asyncio.TimeoutError:
        raise CageError("Cage 响应超时。请在 Cage 中核对状态，本次操作不会自动重试。") from None
    finally:
        await _stop(proc)


async def _agent(name, payload=None):
    args = ["agent", "call", name]
    if payload is not None:
        args += ["--input", "-", "--wait", "60s"]
    rc, data = await _short(args, data=json.dumps(payload).encode() if payload is not None else None,
                            timeout=70 if payload is not None else 10)
    try:
        envelope = json.loads(data)
    except ValueError:
        envelope = None
    if rc == 3:
        raise CageError("请在 Cage 中解锁或确认访问权限。")
    if rc == 4 or isinstance(envelope, dict) and envelope.get("status") == "accepted":
        raise CageError("Cage 尚未确认操作完成，请在工作台核对。")
    if rc or not isinstance(envelope, dict) or envelope.get("status") != "completed":
        raise CageError("Cage 操作未完成，请检查工作台、共享目录和运行状态。")
    return envelope.get("data") or {}


async def _host_tools():
    rc, output = await _short(["agent", "request", "GET", "/api/host-tools"])
    try:
        envelope = json.loads(output)
        body = envelope["data"]["body"]
        config = Path(envelope["config_path"])
        path = Path(body["directory"])
        if (not rc and envelope["status"] == "completed" and config.is_absolute()
                and path == config.parent / "plugins" and path.is_dir() and not path.is_symlink()):
            return path, body
    except (TypeError, KeyError, ValueError):
        pass
    raise CageError("无法核对 Cage 主机插件目录。")


def _ready(status: dict):
    if not status.get("vm_running") or not status.get("ready"):
        raise CageError("请先在 Mac 打开 Cage 并解锁 Debian。")
    if not status.get("network_open"):
        raise CageError("Cage 外网尚未打开，请在工作台检查网络。")


_WINDOWS = {"five_hour": "5 小时", "seven_day": "7 天"}


def _default_account(roster):
    if not isinstance(roster, dict) or not isinstance(roster.get("accounts"), list):
        return None
    wanted = roster.get("default_account")
    if not isinstance(wanted, str) or not wanted:
        return None
    return next((account for account in roster["accounts"]
                 if isinstance(account, dict) and account.get("id") == wanted
                 and account.get("status") == "ready" and account.get("enabled") is True
                 and not account.get("code_unlinked")), None)


def _window(name, percent, reset, now):
    if type(percent) not in (int, float) or not 0 <= percent <= 100:
        return None
    row = {"name": _WINDOWS[name], "percent": round(percent, 3)}
    if reset is not None and reset != 0:
        # Only unexpired epoch seconds are meaningful. Never show a stale 0%.
        if type(reset) is not int or not now < reset < 100_000_000_000:
            return None
        row["reset"] = reset
    return row


def _account_limits(account):
    if not account or account.get("usage_status") not in (None, "reported", "partial", "cached"):
        return []
    quota = account.get("quota")
    if not isinstance(quota, dict):
        return []
    limits, now = [], int(time.time())
    for name in _WINDOWS:
        meter = quota.get(name)
        if not isinstance(meter, dict):
            continue
        # The roster can contain old windows even when usage_status is "reported".
        seen = meter.get("observed_at", quota.get("observed_at"))
        if type(seen) is not int or not now - 900 < seen <= now + 5:
            continue
        row = _window(name, meter.get("used_percentage"), meter.get("resets_at"), now)
        if row:
            limits.append(row)
    return limits


def _reported_at(account, meters):
    # A cache read cannot extend an older sample's lifetime. Expire the group
    # when the oldest visible window first needs verification.
    names = {meter["name"] for meter in meters}
    quota = account["quota"]
    return min(quota[key].get("observed_at", quota.get("observed_at"))
               for key, label in _WINDOWS.items() if label in names) * 1000


def watch_presence(emit):
    from .cage_presence import watch_presence as create
    return create(emit)


async def refresh_usage(*, force=False):
    """Refresh only the current default account's metering cache when it is stale."""
    status = await _agent("status")
    _ready(status)
    account = _default_account(await _agent("claude-accounts.get"))
    if not account:
        raise CageError("尚未找到可用的 Cage 默认账号。")
    meters = _account_limits(account)
    if force or not meters:
        if (status.get("job") or {}).get("running"):
            raise CageError("Cage 正在执行其他操作，本次未查询额度。")
        # This is the same quota-only action as Cage's own Refresh control.
        # Never change the default account, scheduling, plugin or VM settings.
        data = await _agent("claude-accounts.change", {"action":"refresh","id":account["id"]})
        updated = _default_account(data)
        if not updated or updated["id"] != account["id"]:
            return {}
        account, meters = updated, _account_limits(updated)
    if not meters:
        return {}
    return dict(limits=meters, limitAt=_reported_at(account, meters))


def _rate_event(info):
    # The SDK's utilization is a fraction. Cage's roster already gives percentages.
    buckets = info.get("unifiedWindows") or info.get("unified_windows") or {}
    kind = info.get("rateLimitType") or info.get("rate_limit_type")
    meters, now = {}, int(time.time())
    for name in _WINDOWS:
        item = buckets.get(name) if isinstance(buckets, dict) else None
        if not isinstance(item, dict):
            item = info if kind == name else {}
        frac = item.get("utilization")
        if type(frac) in (int, float) and 0 <= frac <= 1:
            row = _window(name, frac * 100, item.get("resetsAt", item.get("resets_at")), now)
            if row:
                meters[name] = row
    return meters


async def check_connection(workspace: str) -> dict:
    """A focus or wake event should never launch a guest process to list models."""
    return await discover(workspace, quick=True)


async def discover(workspace: str, *, quick=False) -> dict:
    info = {"available": False, "detail": "", "sessions": [], "actions": [], **cage_models.catalog()}
    try:
        root = _workspace(workspace)
        status = await _agent("status")
        _ready(status)
        if _enrolled(root, status):
            info["available"] = True
            info["detail"] = "已共享 · Claude Code 流式会话，可续接本应用的任务。模型权限取决于 Cage 账号。"
            info["sessions"] = [
                {"id": sid, **meta, "status": "idle", "mode": "续接已保存的会话"}
                for sid, meta in reversed(_known(root).items()) if (str(root), sid) not in _ACTIVE
            ]
        else:
            info["detail"] = "当前目录还没有共享给 Cage。"
            info["actions"].append({
                "id": "share", "label": "共享给 Cage",
                "warning": "将所选项目登记为 Cage 持久共享目录。Debian 可以访问其中的文件。请确认只包含愿意共享的内容。"
            })
        checks = [_host_tools(), _agent("claude-accounts.get")]
        if info["available"] and not quick:
            checks.append(_short(cage_models.PROBE, data=cage_models.REQUEST, timeout=5))
        host_info, roster, *catalog = await asyncio.gather(*checks, return_exceptions=True)
        if catalog and not isinstance(catalog[0], BaseException):
            rc, output = catalog[0]
            if rc == 0:
                info.update(cage_models.catalog(output))
        # Never put the raw account roster or identity in provider details/events.
        account = _default_account(roster)
        if account:
            if meters := _account_limits(account):
                info.update(limits=meters, limitAt=_reported_at(account, meters))
            info["actions"].append({
                "id": "refresh_limits", "label": "查询默认账号额度",
                "warning": "请 Cage 为默认 Claude Code 账号查一次最新用量。只提交额度查询，不发送任务或项目内容。"
            })
        if not isinstance(host_info, BaseException):
            plugins, host = host_info
            installed = next((p for p in host.get("plugins", []) if p.get("name") == _PLUGIN), {})
            info["bridge"] = ("missing" if not installed else
                              "disabled" if not host.get("enabled") or installed.get("enabled") is False else
                              "loaded" if installed.get("loaded") else "unloaded")
            if not installed and not os.path.lexists(plugins / _PLUGIN):
                info["actions"].append({
                    "id": "install_plugin", "label": "安装 Claude 消息桥",
                    "warning": "向 Cage 主机插件目录添加 The Hivemind。只在本机通过 Unix 套接字收发消息并保存配对，不启用插件、不代为授权。请在 Cage 中自行启用并重新加载。"
                })
            elif info["bridge"] == "loaded":
                info["detail"] += " 已有 Claude 对话可调用 swarm_join。"
            elif info["bridge"] == "unloaded":
                info["detail"] += " 消息桥已启用，Cage 尚未加载。"
            else:
                info["detail"] += " 请在 Cage 启用 The Hivemind 插件并重载。"
        else:
            info["detail"] += " 插件状态未知。"
    except (CageError, OSError) as exc:
        info["detail"] = str(exc) if isinstance(exc, CageError) else "项目目录不可用。"
    return info


async def configure(workspace: str, action: str) -> str:
    """The app must confirm each change with the user before calling this."""
    root = _workspace(workspace)
    if action == "refresh_limits":
        if not await refresh_usage(force=True):
            return "已请求查询。Cage 尚未返回有效额度，请在工作台核对。"
        return "Cage 已返回默认账号的最近额度。"
    if action == "share":
        status = await _agent("status")
        _ready(status)
        if not _enrolled(root, status):
            await _agent("project.open", {"workspace": str(root), "add": True, "activate": False})
            if not _enrolled(root, await _agent("status")):
                raise CageError("Cage 尚未确认共享目录，请检查工作台。")
        return "项目已登记给 Cage，保留原来的活动项目。"
    if action == "install_plugin":
        directory, _ = await _host_tools()
        plugin = directory / _PLUGIN
        source = Path(__file__).resolve().parents[1] / "CagePlugin"
        try:
            # Exclusive mkdir makes an existing version or symlink a hard stop.
            plugin.mkdir(mode=0o700)
        except FileExistsError:
            raise CageError("已存在同名插件，未覆盖。请在 Cage 中检查。") from None
        except OSError:
            raise CageError("无法在 Cage 插件目录新建文件夹。") from None
        created = []
        try:
            for name in ("server.py", "plugin.json"):
                target = plugin / name
                data = (source / name).read_bytes()
                with target.open("xb") as f:
                    created.append(target)
                    f.write(data)
                if target.read_bytes() != data:
                    raise OSError("copy failed")
        except OSError:
            for path in created:
                path.unlink(missing_ok=True)
            try:
                plugin.rmdir()
            except OSError:
                pass
            raise CageError("插件安装未完成，请检查本机目录权限。") from None
        return "插件已复制。请在 Cage 插件页启用 The Hivemind 并重载，打开相同项目后调用 swarm_join。"
    raise CageError("不支持这项 Cage 设置。")


async def refresh(workspace: str) -> None:
    """Called by the app after a batched filesystem event, never on a timer."""
    root = _workspace(workspace)
    status = await _agent("status")
    if status.get("vm_running") and _enrolled(root, status):
        await _agent("project.refresh")


def _ephemeral(bee: dict, session: str) -> bool:
    if bee.get("ephemeral") is not True:
        return False
    if session or bee.get("session", "") != "" or bee.get("attached", False) is not False:
        raise CageError("临时 Claude 任务不能指定或接入已有会话。")
    return True


def _command(bee: dict, session: str) -> list[str]:
    temporary = _ephemeral(bee, session)
    managed = temporary or (bee.get("managed") is True and bee.get("attached", False) is False)
    model = bee.get("model", "")
    if model != "" and not _model(model):
        raise CageError("请选择 Claude 模型或输入以 claude- 开头的完整模型 ID。")
    write = bee.get("role") == "worker" and bee.get("write") is True
    tools = "Read,Glob,Grep" + ("" if managed else ",Agent") + (",Write,Edit,NotebookEdit" if write else "")
    args = [_binary(), "claude", "-p", "--verbose", "--input-format", "stream-json",
            "--output-format", "stream-json", "--include-partial-messages",
            "--restricted", "--strict-mcp-config", "--permission-mode", "dontAsk",
            "--permission-prompts", "none", "--tools", tools, "--allowedTools", tools]
    if temporary:
        args.append("--no-session-persistence")
    elif not managed:
        args.append("--forward-subagent-text")
    if model:
        args += ["--model", model]
    if session:
        args += ["--resume", session]
    return args


def _safe_id(value):
    return value if isinstance(value, str) and re.fullmatch(r"[A-Za-z0-9._:-]{1,180}", value) else ""


def _model(value):
    return value if isinstance(value, str) and re.fullmatch(
        r"(?:claude-[A-Za-z0-9._-]{1,90}|opus|sonnet|haiku|fable)(?:\[1m\])?", value) else ""


def _count(n):
    return type(n) is int and 0 <= n < 2 ** 53


def _tokens(usage):
    if not isinstance(usage, dict):
        return {}
    raw = usage.get("input_tokens", usage.get("inputTokens"))
    read = usage.get("cache_read_input_tokens", usage.get("cacheReadInputTokens"))
    written = usage.get("cache_creation_input_tokens", usage.get("cacheCreationInputTokens"))
    output = usage.get("output_tokens", usage.get("outputTokens"))
    row = {}
    if _count(read):
        row["cached"] = read
    if _count(raw) and all(n is None or _count(n) for n in (read, written)):
        row["input"] = raw + (read or 0) + (written or 0)
        if _count(written):
            row["cacheWrite"] = written
    if _count(output):
        row["output"] = output
        if "input" in row:
            row["total"] = row["input"] + output
    return row


def _totals(result):
    # modelUsage already incorporates restored history and child-agent calls.
    # Never add it to result.usage or sum repeated assistant frames.
    table = result.get("modelUsage")
    if isinstance(table, dict) and table:
        rows = [_tokens(row) for row in table.values()]
        if all("total" in row for row in rows):
            session = {key: sum(row[key] for row in rows)
                       for key in ("input", "output", "total", "cached", "cacheWrite")
                       if all(key in row for row in rows)}
            return "session", session
    return "turn", _tokens(result.get("usage"))


def _window_size(model, table):
    if not isinstance(table, dict) or not table:
        return model, None
    entry = table.get(model) if model else None
    if not entry:
        matching = [(name, row) for name, row in table.items() if isinstance(row, dict)
                    and (not model or model == row.get("canonicalModel")
                         or model in ("opus", "sonnet", "haiku", "fable") and name.startswith("claude-" + model + "-"))]
        if len(matching) != 1:
            return model, None
        name, entry = matching[0]
        model = _model(name) or model
    window = entry.get("contextWindow") if isinstance(entry, dict) else None
    return model, window if _count(window) and window else None


class _Stream:
    """Parse only public, typed frames. Never relay stderr, tool arguments or reasoning."""

    def __init__(self, root: Path, emit, session="", requested=""):
        self.root, self.emit, self.session = root, emit, session
        self.requested = requested
        self.result = None
        self.partial = False
        self.children = {}
        self.child_alias = {}
        self.file_requests = {}
        self.problem = ""
        self.model = ""
        self.context = None
        self.limits = {}

    def _main_model(self, value):
        model = _model(value)
        if model and cage_models.mismatch(self.requested, model):
            raise CageError(f"指定了 {self.requested}，Cage 返回 {model}。已停止本轮，请核对账号权限和已有改动。")
        return model

    def _usage(self, result=None):
        event = {"type": "usage"}
        model = self.model
        if result is not None:
            scope, counts = _totals(result)
            if counts:
                event.update(scope=scope, **counts)
            # The CLI estimate includes restored history and child agents even
            # when only the current main-loop token counts are available.
            # https://code.claude.com/docs/en/agent-sdk/cost-tracking
            cost = result.get("total_cost_usd")
            if _count(cost) or (type(cost) is float and math.isfinite(cost) and cost >= 0):
                event.update(costUSD=cost, costScope="session")
            table = result.get("modelUsage")
            if isinstance(table, dict) and len(table) > 1 and (counts or "costUSD" in event):
                event["mixedModels"] = True
            model, window = _window_size(model, table)
            if window:
                event["window"] = window
        if self.context is not None:
            event["context"] = self.context
        if self.limits:
            event["limits"] = [self.limits[k] for k in _WINDOWS if k in self.limits]
        if len(event) > 1:
            if model:
                event["model"] = model
            self.emit(event)

    def _assistant_usage(self, message):
        # The last main-agent API input is the live context. The assistant's
        # output_tokens is a streaming placeholder, not a token total.
        model = self._main_model(message.get("model")) or self.model
        count = _tokens(message.get("usage")).get("input")
        changed = model != self.model or count is not None and count != self.context
        if count is not None or model != self.model:
            self.context = count
        self.model = model
        if changed and self.context is not None:
            self._usage()

    def _child(self, child, state, text, parent="", name="Claude 子代理"):
        if not child:
            return
        previous = self.children.get(child) or {}
        row = {"type": "child", "id": child, "parent": parent or previous.get("parent", ""),
               "name": previous.get("name", name), "status": state, "text": text}
        if previous != row:
            self.children[child] = row
            self.emit(row)

    def finish(self, state):
        for cid, child in self.children.copy().items():
            if child["status"] in ("waiting", "running"):
                self._child(cid, state, "子任务已停止" if state == "stopped" else "父任务已结束，未确认子任务结果")

    def _tool(self, block, parent):
        tool = block.get("name")
        ref = _safe_id(block.get("id"))
        details = block.get("input")
        details = details if isinstance(details, dict) else {}
        if tool in ("Agent", "Task"):
            kind = details.get("subagent_type")
            display = {"Explore": "代码探索", "Plan": "方案规划", "general-purpose": "通用子代理"}.get(kind)
            self._child(ref, "running", "正在执行委派", parent, display or "Claude 子代理")
        elif isinstance(tool, str) and tool in _FILE_TOOLS:
            name = details.get("file_path") or details.get("notebook_path")
            request = file_event(self.root, name, _FILE_TOOLS[tool], "request", ref)
            # A subagent and its parent must not satisfy each other's tool calls.
            key = (parent, ref)
            if ref and key in self.file_requests:
                if self.file_requests[key] != request:
                    self.file_requests[key] = None  # Ambiguous ID. Don't claim an outcome.
            elif request:
                if ref:
                    self.file_requests[key] = request
                    if len(self.file_requests) > 2048:
                        self.file_requests.pop(next(iter(self.file_requests)))
                self.emit(request)
            self.emit({"type": "activity", "text": "正在阅读文件" if tool == "Read" else "正在修改文件"})
        else:
            label = {"Glob": "正在定位文件", "Grep": "正在检索代码"}.get(tool) if isinstance(tool, str) else ""
            self.emit({"type": "activity", "text": label or "正在调用 Claude 工具"})

    def _file_result(self, parent, ref, is_error):
        request = self.file_requests.pop((parent, ref), None)
        if not request or type(is_error) is not bool:
            return
        # Recheck the path: a tool may have replaced an ancestor with a link.
        result = file_event(self.root, request["path"], request["op"],
                            "failed" if is_error else "done", ref)
        if result:
            self.emit(result)
            if result["op"] != "read" and not is_error:
                self.emit({"type": "change", "path": result["path"], "text": "Claude 已修改"})

    def _system(self, frame, parent):
        subtype = frame.get("subtype")
        if subtype == "init" and not parent:
            sid = frame.get("session_id")
            if not _uuid(sid) or self.session and self.session != sid:
                raise CageError("Claude 会话身份发生变化，已停止本轮。")
            if frame.get("cwd") and Path(frame["cwd"]) != self.root:
                raise CageError("Claude 返回的工作目录与所选目录不一致，已停止。")
            self.session = sid
            self.model = self._main_model(frame.get("model"))
            self.emit({"type": "activity", "text": "Claude Code 已连接"})
        elif subtype in ("task_started", "task_progress", "task_notification"):
            task_id = _safe_id(frame.get("task_id"))
            tool_id = _safe_id(frame.get("tool_use_id"))
            cid = tool_id or self.child_alias.get(task_id) or task_id
            if not cid or (cid not in self.children and frame.get("task_type") not in
                           ("local_agent", "remote_agent", "agent", "subagent")):
                return
            if task_id:
                self.child_alias[task_id] = cid
            if subtype == "task_notification":
                status = {"completed": "done", "failed": "error", "stopped": "stopped",
                          "cancelled": "stopped"}.get(frame.get("status"), "waiting")
                self._child(cid, status, {"done": "已提交结果", "error": "子任务失败",
                                          "stopped": "已停止", "waiting": "等待确认"}[status], parent)
            else:
                self._child(cid, "running", "正在执行委派", parent)

    def feed(self, frame):
        if not isinstance(frame, dict):
            return
        kind = frame.get("type")
        parent = _safe_id(frame.get("parent_tool_use_id"))
        if kind == "system":
            self._system(frame, parent)
        elif kind == "stream_event" and not frame.get("parent_tool_use_id"):
            event = frame.get("event") or {}
            delta = event.get("delta") or {}
            if event.get("type") == "message_start" and isinstance(event.get("message"), dict):
                self._assistant_usage(event["message"])
            if event.get("type") == "content_block_delta" and delta.get("type") == "text_delta":
                if isinstance(delta.get("text"), str) and delta["text"]:
                    self.partial = True
                    self.emit({"type": "delta", "text": clean(delta["text"], 32000)})
        elif kind in ("assistant", "user"):
            message = frame.get("message") or {}
            if kind == "assistant" and not frame.get("parent_tool_use_id") and not frame.get("error"):
                self._assistant_usage(message)
            for block in message.get("content") or []:
                if not isinstance(block, dict):
                    continue
                if kind == "assistant" and block.get("type") == "tool_use" and not frame.get("error"):
                    self._tool(block, parent)
                elif (kind == "assistant" and block.get("type") == "text" and not self.partial
                      and not frame.get("parent_tool_use_id") and isinstance(block.get("text"), str)
                      and not frame.get("error")):
                    self.emit({"type": "delta", "text": clean(block["text"], 32000)})
                elif kind == "user" and block.get("type") == "tool_result":
                    ref = _safe_id(block.get("tool_use_id"))
                    failed = block.get("is_error") is True
                    self._file_result(parent, ref, block.get("is_error", False))
                    if ref in self.children:
                        detail = frame.get("tool_use_result")
                        if isinstance(detail, dict) and detail.get("status") == "async_launched":
                            continue
                        self._child(ref, "error" if failed else "done", "子任务失败" if failed else "已提交结果")
            if kind == "assistant" and not frame.get("parent_tool_use_id"):
                self.partial = False
        elif kind == "result":
            if self.result is not None:
                raise CageError("收到多个 Claude 终态，未自动处理。")
            self.result = frame
            if self.session and frame.get("session_id") != self.session:
                raise CageError("Claude 终态与会话不匹配。")
            if _uuid(frame.get("session_id")):
                self.session = frame["session_id"]
            self._usage(frame)
        elif kind == "rate_limit_event" and isinstance(frame.get("rate_limit_info"), dict):
            info = frame["rate_limit_info"]
            if meters := _rate_event(info):
                self.limits.update(meters)
                self._usage()
            if info.get("status") == "rejected":
                self.problem = "Claude 账号额度受限，本次未自动重试。"

    def answer(self, rc):
        out = self.result or {}
        text = out.get("result")
        if out.get("permission_denials"):
            raise CageError("Claude 所需操作超出当前权限，未自动授权。请核对已有改动。")
        if (rc != 0 or not self.session or out.get("subtype") != "success" or out.get("is_error") is not False
                or out.get("terminal_reason") not in (None, "completed") or not isinstance(text, str)
                or not text.strip() or out.get("stop_reason") in ("max_tokens", "refusal")):
            raise CageError(self.problem or "Claude 未返回有效完成结果，请核对模型、会话、工作区及账号状态。")
        return clean(text, 120000).strip()


class Adapter:
    def __init__(self, workspace: str, bee: dict, emit: Callable[[dict], None]):
        self.root = _workspace(workspace)
        self.bee = dict(bee)
        self.emit = emit
        self.session = bee.get("session") or ""
        self.ephemeral = _ephemeral(self.bee, self.session)
        self._owned = False
        self._turn = None
        self._closed = False

    async def steer(self, text: str) -> bool:
        # One turn owns one CLI pipe. A second user frame could start another
        # billable turn, so the engine queues it until the current result.
        return False

    async def cancel(self) -> None:
        turn = self._turn
        if turn and not turn.done():
            turn.cancel()
            result, = await asyncio.gather(turn, return_exceptions=True)
            if isinstance(result, CageError):
                raise result

    async def close(self) -> None:
        self._closed = True
        await self.cancel()

    async def run(self, prompt: str) -> str:
        if self._closed or self._turn:
            raise CageError("该 Claude 会话已关闭或正在执行。")
        if not isinstance(prompt, str) or not prompt.strip() or len(prompt.encode()) > 512000:
            raise CageError("Claude 消息为空或过长。")
        if self.session and (not _uuid(self.session) or not self._owned and self.session not in _known(self.root)):
            raise CageError("只能续接本项目在 The Hivemind 中创建的 Claude 会话。")
        key = (str(self.root), self.session)
        if self.session and key in _ACTIVE:
            raise CageError("所选 Claude 会话正在执行另一个任务。")
        if self.session:
            _ACTIVE.add(key)
        self._turn = asyncio.create_task(self._execute(prompt))
        try:
            return await self._turn
        finally:
            _ACTIVE.discard(key)
            self._turn = None

    async def _execute(self, prompt):
        status = await _agent("status")
        _ready(status)
        if not _enrolled(self.root, status):
            raise CageError("该目录尚未与 Cage 共享。请先在设置中确认共享。")
        # Non-interactive --here fails instead of falling back, repairing a
        # mount or restarting the VM. Check the actual guest path before -p.
        rc, guest_path = await _short(["run", "--here", "/bin/pwd", "-P"], cwd=self.root, timeout=20)
        if rc or os.fsdecode(guest_path).rstrip("\r\n") != str(self.root):
            raise CageError("无法确认 Debian 的共享路径。请在 Cage 工作台检查挂载，未启动推理。")

        try:
            proc = await asyncio.create_subprocess_exec(
                *_command(self.bee, self.session), cwd=self.root, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=_LIMIT)
        except OSError:
            raise CageError("无法启动专属 Claude Code 会话。") from None
        stream = _Stream(self.root, self.emit, self.session, self.bee.get("model") or "")
        try:
            request = {"type": "user", "session_id": self.session, "parent_tool_use_id": None,
                       "message": {"role": "user", "content": prompt}}
            proc.stdin.write((json.dumps(request, ensure_ascii=False) + "\n").encode())
            await proc.stdin.drain()
            proc.stdin.close()
            async for line in proc.stdout:
                try:
                    obj = json.loads(line)
                except ValueError:
                    continue  # Non-JSON Cage notices must never appear as agent replies.
                stream.feed(obj)
            answer = stream.answer(await proc.wait())
            # Even --no-session-persistence emits a transient UUID. Use it
            # only to validate this stream, never to bind or resume a member.
            if not self.ephemeral:
                self.session = stream.session
                self._owned = True
                try:
                    _remember(self.root, self.session, self.bee.get("model") or "")
                except OSError:
                    self.emit({"type": "status", "text": "本轮已完成，会话仅在当前窗口保留。"})
                self.emit({"type": "session", "id": self.session})
            stream.finish("waiting")
            return answer
        except asyncio.CancelledError:
            stream.finish("stopped")
            raise
        except (OSError, ValueError, RecursionError, TypeError, AttributeError):
            stream.finish("error")
            raise CageError("Claude 返回了无效数据或连接中断，请在 Cage 核对结果。") from None
        except CageError:
            stream.finish("error")
            raise
        finally:
            await _stop(proc)
