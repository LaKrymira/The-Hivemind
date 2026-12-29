"""Async Antigravity adapter for local Swarm groups."""
from __future__ import annotations

import asyncio
from contextlib import closing, suppress
from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import sqlite3
import stat
import uuid

from . import gravity_binding as setup
from .gravity_events import (LABELS, Notices, Snapshot, input_hash, matches_input,
                             sessions, state, transcript)
from .gravity_quota import account_usage
from .gravity_ready import Connection
from .gravity_sidecar import (MAX_FRAME, Paths, Problem, baseline, find_binding, private_directory,
                              key_for, scoped_uris, valid_id, validate, workspace_path)
from .gravity_usage import read_window, metadata_file
from .status_watch import watch as _watch_status
from .counter_samples import LastSample, gravity_sample

TURN_LIMIT = 3600
MODELS = [{"id": "", "label": "Antigravity 默认"}, {"id": "flash_lite", "label": "Flash Lite"},
          {"id": "flash", "label": "Flash"}, {"id": "pro", "label": "Pro"}]
OFFLINE = "Antigravity 侧车离线，请打开桌面端并检查此项目的绑定。"
UNCONFIRMED = "未收到可核对的投递回执，请在 Antigravity 核对本次请求。未自动重发。"


async def _call(binding, request, watch=None):
    encoded = (json.dumps(dict(request, project_id=binding.project_id),
                          ensure_ascii=False) + "\n").encode()
    if len(encoded) > MAX_FRAME:
        raise Problem("本机请求过长，请缩短消息。")
    try:
        private_directory(binding.socket.parent)
        info = binding.socket.lstat()
        if (not stat.S_ISSOCK(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077):
            raise Problem("侧车通道权限异常，已停止连接。")
        reader, writer = await asyncio.wait_for(
            asyncio.open_unix_connection(str(binding.socket), limit=MAX_FRAME), 1.5)
    except OSError:
        raise Problem(OFFLINE) from None
    try:
        async with asyncio.timeout(2 if request["op"] == "ping" else 38):
            if watch:
                watch.track(writer)
            writer.write(encoded)
            await writer.drain()
            raw = await reader.readline()
            if not raw.endswith(b"\n") or len(raw) > MAX_FRAME:
                raise Problem(UNCONFIRMED)
            receipt = json.loads(raw)
            if not isinstance(receipt, dict) or receipt.get("project_id") != binding.project_id or receipt.get("error"):
                raise Problem(UNCONFIRMED)
            return receipt
    except (OSError, ValueError):
        raise Problem(UNCONFIRMED) from None
    finally:
        writer.close()
        with suppress(OSError):
            await writer.wait_closed()


def _bindings(paths, root):
    known = []
    for legacy in (False, True):
        try:
            binding = find_binding(paths, root, legacy)
            if binding:
                known.append(binding)
        except (Problem, OSError, ValueError, TypeError, AttributeError):
            continue
    return known


async def watch_metrics(root, session, emit):
    await watch_status(root, session, emit, counters=True)


async def watch_status(root, session, emit, *, counters=False):
    """Revalidate workspace membership before projecting any optional counters."""
    root, paths = workspace_path(root), Paths()
    if not valid_id(session):
        raise Problem("需要完整的 Antigravity 会话编号。")
    meter = LastSample()
    signals = ()
    if counters:
        try:
            log = transcript(paths, session)
            db_path = metadata_file(paths, session)
            signals = (log, db_path, Path(str(db_path)+"-wal"))
        except (Problem, OSError, ValueError):
            pass

    def probe(db):
        columns = db.columns("conversation_summaries")
        hidden = "".join(" AND COALESCE(" + name + ",0)=0"
                         for name in ("archived", "is_archived", "archived_at", "deleted", "is_deleted")
                         if name in columns)
        extra = ",step_count,last_modified_time " if counters and {"step_count","last_modified_time"} <= columns else ""
        row = db.execute("SELECT project_id, workspace_uris, status, killed, not_fully_idle " + extra +
                         "FROM conversation_summaries WHERE conversation_id=?" + hidden, (session,)).fetchone()
        if not row:
            return None
        if not scoped_uris(row["workspace_uris"], root):
            if not (scoped_uris(row["workspace_uris"], root, allow_empty=True)
                    and any(b.project_id == row["project_id"] for b in _bindings(paths, root))):
                return None
        status = state(dict(row), explicit=True)
        latest = "idle" if status in ("done", "stopped") else status
        if latest and extra:
            key = row["step_count"], row["last_modified_time"], latest
            try:
                path = transcript(paths, session)
            except (Problem, OSError):
                return latest
            return latest, meter.read(key, gravity_sample, paths, session, path, row["last_modified_time"])
        return latest

    await _watch_status((paths.db,), probe, emit, files=signals, invalidate=meter.invalidate)


def watch_connection(workspace, changed):
    paths = Paths()
    root = workspace_path(workspace)
    markers = (paths.directory(root) / "swarm-binding.json",
               paths.state(True) / (key_for(root) + ".binding.json"))
    try:
        sockets = [paths.socket(root, legacy) for legacy, marker in zip((False, True), markers)
                   if marker.is_file() and not marker.is_symlink()]
        return Connection(sockets, changed) if sockets else None
    except (Problem, OSError):
        return None  # Manual discovery remains available.


async def _connected(paths, root, watch=None):
    async def ping(binding):
        try:
            hello = await _call(binding, {"op": "ping"}, watch)
            if hello.get("online") is True:
                return binding, hello
        except Problem:
            pass
        return binding, {}

    return await asyncio.gather(*(ping(b) for b in _bindings(paths, root)))


async def discover(workspace: str, *, watch=None) -> dict:
    paths = Paths()
    root = workspace_path(workspace)
    links = await _connected(paths, root, watch)
    connected = {b.project_id for b, hello in links if hello.get("followup_as_user")}
    can_select = any(hello.get("model_selection") for _, hello in links)
    online = any(hello for _, hello in links)
    has_files = (paths.directory(root) / "swarm-binding.json").is_file()
    installed = paths.agentapi.is_file() and (paths.config / "config.json").is_file()
    if can_select:
        detail = "已连接 Antigravity，可选模型并在绑定会话中追问。"
    elif online:
        detail = "已连接 Antigravity Monitor，现有侧车使用默认模型。"
    elif links and watch:
        detail = "请在 Antigravity 打开此项目。侧车启动后会自动连接。"
    elif has_files or links:
        detail = OFFLINE
    elif installed:
        detail = "可观察当前目录的会话。绑定后可派单和追问。"
    else:
        detail = "请先打开并登录 Antigravity 桌面端。"
    actions = []
    if installed and (not has_files or not can_select):
        actions.append(dict(id="bind", label="绑定 Antigravity" if not has_files else "重新配置侧车",
                            warning="为所选目录添加或更新本机 The Hivemind 侧车，必要时建立单目录项目。"
                                    "保留原插件。派单使用 Antigravity 额度和项目权限，只读要求由提示词传达。"))
    if has_files:
        actions.append(dict(id="unbind", label="解除 The Hivemind 绑定",
                            warning="停用此项目的 The Hivemind 侧车，保留会话、项目和已有 Monitor 侧车。"))
    try:
        rows = await asyncio.to_thread(sessions, paths, root, {b.project_id for b, _ in links})
    except (Problem, OSError, ValueError, sqlite3.Error):
        rows = []
        detail += "会话索引暂时不可读取。"
    for row in rows:
        row["mode"] = "双向" if row.pop("project") in connected else "仅观察"
    return dict(available=online, bound=has_files, monitorBound=any(b.legacy for b, _ in links),
                detail=detail, models=MODELS if can_select else MODELS[:1],
                sessions=rows, actions=actions)


async def probe_readonly(workspace: str) -> dict:
    """Opt-in test only. Desktop pings and usage reports are independent channels."""
    from . import gravity_readonly
    return await gravity_readonly.probe(workspace)


async def configure(workspace: str, action: str) -> str:
    return await asyncio.to_thread(setup.configure, Paths(), workspace, action)


async def refresh_usage() -> dict:
    """Query the CLI account independently of project discovery and session tokens."""
    return await account_usage(Paths().home)


@dataclass
class Turn:
    project: str
    before: int
    digest: bytes
    input_index: int | None = None
    done: bool = False
    tagged: bytes = field(default=b"", repr=False)


class Adapter:
    def __init__(self, workspace: str, bee: dict, emit):
        self.root = workspace_path(workspace)
        self.paths = Paths()
        self.name = " ".join(str(bee.get("name") or "Bee1").split())[:90]
        self.model = bee.get("model") or ""
        self.cid = bee.get("session") or ""
        self.emit = emit
        self._send_lock = asyncio.Lock()
        self._run = self._passive = None
        self._current = None
        self._closed = False
        self._last_answer = -1
        self._children = {}
        self._last_status = None
        self._reported = {}
        self._usage = None
        self._late_window = None

    async def _send(self, text):
        root = workspace_path(self.root)
        if root != self.root or (self.cid and not valid_id(self.cid)):
            raise Problem("工作区或会话编号已变更。")
        request = dict(op="followup" if self.cid else "dispatch", request_id=str(uuid.uuid4()),
                       title="" if self.cid else self.name, prompt=text, model=self.model,
                       conversation_id=self.cid or None)
        validate(request)
        # Long USER_INPUT rows are clipped in the middle by the desktop client.
        # A fresh suffix keeps repeated briefs distinguishable without changing
        # the preview or requiring the user to reinstall a bound sidecar.
        tagged = b""
        if len(text.encode()) > 1900:
            text = text.replace("\r\n", "\n") + "\n<!--" + request["request_id"].replace("-", "") + "-->"
            request["prompt"] = text
            validate(request)
            tagged = text.strip().encode()
        links = await _connected(self.paths, root)
        missing_model = False
        matching = False
        for binding, hello in links:
            before = 0
            if self.cid:
                try:
                    before = await asyncio.to_thread(baseline, self.paths, binding, self.cid)
                except Problem:
                    continue
            matching = True
            if not hello or (self.cid and not hello.get("followup_as_user")):
                continue
            if self.model and not hello.get("model_selection"):
                missing_model = True
                continue
            if binding.legacy:
                request.pop("model", None)
            receipt = await _call(binding, request)
            cid = receipt.get("conversation_id")
            if receipt.get("deduplicated") is True:
                raise Problem("侧车识别到重复任务，未重新派发。请在原会话核对答复。")
            if (not valid_id(cid) or (self.cid and cid != self.cid)
                    or receipt.get("request_id") != request["request_id"] or receipt.get("status") != "accepted"):
                raise Problem(UNCONFIRMED)
            if type(receipt.get("baseline")) is int:
                before = max(before, receipt["baseline"])
            if not self.cid:
                self.cid = cid
                self.emit(dict(type="session", id=cid))
            self.emit(dict(type="activity", text="Antigravity 已收件，等待新一轮答复"))
            return Turn(binding.project_id, before, input_hash(text), tagged=tagged)
        if missing_model:
            raise Problem("此会话的 Monitor 侧车只支持默认模型。要选模型，请绑定 The Hivemind 并新建会话。")
        if self.cid and not matching:
            raise Problem("此会话仅支持观察。追加需使用同一绑定项目下的会话。")
        if not links:
            raise Problem("请先为此目录绑定 Antigravity。")
        raise Problem(OFFLINE)

    def _activity(self, info, children):
        if info.get("usage") and info["usage"] != self._usage:
            self._usage = info["usage"]
            self.emit(self._usage)
        status = info["status"]
        if status == "done" and self._current and info["steps"] <= self._current.before:
            status = "waiting"
        if self._last_status != status:
            self._last_status = status
            self.emit(dict(type="status", text="Antigravity · " + LABELS[status]))
        for child in children:
            if self._children.get(child["id"]) != child:
                self._children[child["id"]] = child
                self.emit(child)

    def _progress(self, events, start):
        for event in events:
            if event["step"] < start or event["kind"] != "tool":
                continue
            file_event = event.get("file") or {}
            key = (event["step"], event["tool"], event["path"],
                   file_event.get("ref"), file_event.get("phase"))
            if key in self._reported:
                continue
            self._reported[key] = None
            if len(self._reported) > 1024:
                self._reported.pop(next(iter(self._reported)))
            if file_event:
                self.emit(file_event)
            if event["path"]:
                self.emit(dict(type="change", path=event["path"], text="请求编辑"))
            else:
                self.emit(dict(type="activity", text="调用 " + event["tool"]))

    def _advance(self, info, events):
        """A late answer to a prior turn cannot satisfy a follow-up."""
        turn = self._current
        if info["project"] != turn.project:
            raise Problem("Antigravity 返回了其他项目的会话，已停止接收。")
        latest = None
        last_input = turn.input_index
        for event in events:
            step = event["step"]
            if step < turn.before or (turn.input_index is not None and step < turn.input_index):
                continue
            if event["kind"] == "input":
                matched = matches_input(event, turn.digest, turn.tagged)
                if turn.input_index is not None and (step != turn.input_index or not matched):
                    raise Problem("会话中已有其他输入，无法确认答复归属，请在 Antigravity 核对。")
                if matched:
                    turn.input_index = step
                last_input, latest = step, None
            elif last_input is not None and step > last_input:
                latest = event
        if info["status"] in ("error", "stopped") and info["steps"] > turn.before:
            raise Problem("Antigravity 已停止本轮任务，请在桌面端检查。")
        if turn.input_index is None:
            if (latest and latest["kind"] in ("reply", "error") and info["status"] == "done"
                    and info["steps"] > latest["step"]):
                raise Problem("Antigravity 已空闲，但输入与本轮回执不符。请在原会话核对，未自动重发。")
            return None
        self._progress(events, turn.input_index)
        if not latest or info["status"] != "done" or info["steps"] <= latest["step"]:
            return None
        if latest["kind"] == "error":
            raise Problem("Antigravity 本轮返回错误，请在桌面端检查。")
        if latest["kind"] == "reply":
            self._last_answer = max(self._last_answer, latest["step"])
            turn.done = True
            if latest.get("model"):
                self.emit(dict(type="activity", text="实际模型 " + latest["model"]))
            return latest["text"]
        return None

    async def _watch(self, *, passive=False):
        projects = {item.project_id for item in _bindings(self.paths, self.root)}
        snapshot = Snapshot(self.paths, self.root, self.cid, projects)
        first = None
        last_remote = None
        with closing(Notices(self.paths.db, Path(str(self.paths.db) + "-wal"),
                             transcript(self.paths, self.cid), snapshot.meter.path,
                             Path(str(snapshot.meter.path) + "-wal"))) as notices:
            while True:
                info, children, events = await asyncio.to_thread(snapshot.read)
                if not info and passive:
                    raise Problem("没有此项目的有效会话，请重新选择。")
                if info:
                    if first is None:
                        first = info["steps"]
                    # Only the selected conversation's passive subscription can
                    # update the remote state. A submission receipt isn't work.
                    status = info.get("remote")
                    if passive and not self._closed and status and status != last_remote:
                        last_remote = status
                        self.emit(dict(type="remote", status=status))
                    self._activity(info, children)
                    if passive:
                        if not self._run:
                            self._progress(events, first)
                            if (events and events[-1]["kind"] == "reply" and info["status"] == "done"
                                    and info["steps"] > events[-1]["step"] >= first
                                    and events[-1]["step"] > self._last_answer):
                                self._last_answer = events[-1]["step"]
                                self.emit(dict(type="incoming", text=events[-1]["text"]))
                        else:
                            first = max(first, info["steps"])
                    else:
                        async with self._send_lock:
                            answer = self._advance(info, events)
                            if answer is not None:
                                # A desktop checkpoint may publish model metadata after the reply.
                                # Never hold up the reply or open another transcript to obtain it.
                                usage = info.get("usage")
                                if (not self._passive and usage and "context" in usage
                                        and "window" not in usage):
                                    self._late_window = asyncio.create_task(
                                        self._window_after_reply(snapshot.meter.path,
                                                                 snapshot.meter.step, usage))
                                return answer
                await notices.wait()

    async def _window_after_reply(self, path, step, usage):
        try:
            async with asyncio.timeout(45):
                with closing(Notices(path, Path(str(path) + "-wal"),
                                     Path(str(path) + "-shm"))) as notices:
                    while self._usage is usage and not self._closed:
                        window = await asyncio.to_thread(read_window, path, step)
                        if window:
                            if self._usage is usage and not self._closed:
                                self._usage = dict(usage, window=window)
                                self.emit(self._usage)
                            return
                        await notices.wait()
        except (OSError, Problem, ValueError):
            return

    async def _stop_window(self):
        if self._late_window:
            self._late_window.cancel()
            await asyncio.gather(self._late_window, return_exceptions=True)
            self._late_window = None

    async def _execute(self, prompt):
        try:
            await self._stop_window()
            async with asyncio.timeout(TURN_LIMIT):
                async with self._send_lock:
                    self._current = await self._send(prompt)
                return await self._watch()
        except TimeoutError:
            raise Problem("等待 Antigravity 答复已超时，任务可能仍在运行。请在原会话核对。") from None
        except (OSError, ValueError, sqlite3.Error):
            raise Problem("无法读取本轮 Antigravity 事件，请核对桌面端状态。") from None
        finally:
            self._current = None

    async def run(self, prompt: str) -> str:
        if self._closed or self._run:
            raise Problem("此 Antigravity 连接已关闭或正忙。")
        self._run = asyncio.create_task(self._execute(prompt))
        try:
            return await self._run
        finally:
            self._run = None

    async def steer(self, text: str) -> bool:
        async with self._send_lock:
            if not self._current or self._current.done or not self._run:
                return False
            try:
                self._current = await self._send(text)
            except Exception:
                self._run.cancel()
                raise
            return True

    async def observe(self) -> None:
        if self._closed or self._passive or not self.cid:
            return
        await self._stop_window()
        self._passive = asyncio.create_task(self._watch(passive=True))
        try:
            await self._passive
        except (OSError, ValueError, sqlite3.Error):
            raise Problem("Antigravity 会话监听不可用，请检查此项目。") from None
        finally:
            self._passive = None

    async def cancel(self) -> None:
        if self._run and not self._run.done():
            task = self._run
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
            raise Problem("已停止 The Hivemind 等待。请在 Antigravity 桌面端停止实际任务。")

    async def close(self) -> None:
        self._closed = True
        await self._stop_window()
        tasks = [task for task in (self._run, self._passive) if task is not None]
        for task in tasks:
            task.cancel()
        if tasks:
            await asyncio.gather(*tasks, return_exceptions=True)
