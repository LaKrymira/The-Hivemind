"""Read only the chosen Antigravity conversation on native macOS change events."""
from __future__ import annotations

import asyncio
from contextlib import closing
import hashlib
import json
import os
from pathlib import Path
import re
import select
import stat

from common import clean
from .file_events import file_event
from .gravity_sidecar import Problem, reader, scoped_uris, valid_id
from .gravity_usage import Meter, metadata_file

MAX_TAIL = 2 * 1024 * 1024
RECEIPT_SIZE = 40  # newline + HTML comment enclosing one UUID in hex
_OMITTED = re.compile(r"\n<truncated ([1-9][0-9]{0,5}) bytes>\n")
_EXCERPT = "【Antigravity 仅返回答复节选，请在原会话查看全文。】\n"
FILE_TOOLS = {
    "view_file": "read", "read_file": "read", "view_file_outline": "read", "view_code_item": "read",
    "write_to_file": "write", "write_file": "write", "edit_file": "edit",
    "replace_file_content": "edit", "multi_replace_file_content": "edit",
    "create_file": "create", "delete_file": "delete",
}
LABELS = {"done": "空闲", "running": "执行中", "waiting": "等待处理", "error": "失败", "stopped": "已停止"}


def state(row, *, explicit=False):
    code = str(row.get("status") or "").removeprefix("CASCADE_RUN_STATUS_").lower()
    if explicit and any(row.get(key) not in (None, 0, 1) for key in ("killed", "not_fully_idle")):
        return None
    if row.get("killed") or code in ("cancelled", "canceled", "stopped"):
        return "stopped"
    if code in ("error", "failed"):
        return "error"
    if code in ("waiting", "pending", "paused", "waiting_for_user_input", "waiting_for_approval"):
        return "waiting"
    if code in ("idle", "completed", "done"):
        return "running" if row.get("not_fully_idle") else "done"
    if code in ("running", "active", "in_progress"):
        return "running"
    # Keep the existing fallback in display labels. An unknown summary code
    # cannot establish the remote agent's state on the canvas.
    if explicit:
        return None
    return "running" if row.get("not_fully_idle") else "waiting"


def sessions(paths, root, projects):
    """Never select other projects' titles, previews or transcript content."""
    if not paths.db.is_file():
        return []
    with closing(reader(paths)) as db:
        rows = db.execute("SELECT conversation_id, project_id, workspace_uris, status, killed, "
                          "not_fully_idle FROM conversation_summaries ORDER BY last_modified_time DESC")
        result = []
        for row in rows:
            cid = row["conversation_id"]
            pid = row["project_id"]
            if (not valid_id(cid) or
                    not scoped_uris(row["workspace_uris"], root, allow_empty=pid in projects)):
                continue
            title = db.execute("SELECT title FROM conversation_summaries WHERE conversation_id=?",
                               (cid,)).fetchone()
            if title:
                label = clean(" ".join(str(title[0] or "").split()), 100)
                result.append(dict(id=cid, project=pid, label=label or "会话 " + cid[:8],
                                   status=LABELS[state(dict(row))], model=""))
            if len(result) >= 100:
                break
    return result


def summary(paths, root, projects, cid):
    if not valid_id(cid):
        raise Problem("需要完整的 Antigravity 会话编号。")
    if not paths.db.is_file():
        return None, []
    with closing(reader(paths)) as db:
        row = db.execute("SELECT conversation_id, project_id, workspace_uris, status, killed, "
                         "not_fully_idle, step_count FROM conversation_summaries "
                         "WHERE conversation_id=?", (cid,)).fetchone()
        if not row:
            return None, []
        if not scoped_uris(row["workspace_uris"], root, allow_empty=row["project_id"] in projects):
            raise Problem("此会话不属于所选项目，已停止连接。")
        # Some nested agents omit workspace_uris. Only follow the selected parent's tree.
        records = db.execute("""WITH RECURSIVE tree(id, depth) AS (
                VALUES (?, 0) UNION ALL
                SELECT s.conversation_id, tree.depth + 1 FROM conversation_summaries s
                JOIN tree ON tree.id=s.parent_conversation_id
                WHERE tree.depth < 12 AND s.project_id=? LIMIT 129
            )
            SELECT c.conversation_id, c.parent_conversation_id, c.workspace_uris, c.agent_name,
                   c.status, c.killed, c.not_fully_idle, c.step_count FROM tree
            JOIN conversation_summaries c ON c.conversation_id=tree.id
            WHERE tree.depth > 0 ORDER BY tree.depth""", (cid, row["project_id"]))
        seen = {cid}
        children = []
        for item in records:
            child, parent = item["conversation_id"], item["parent_conversation_id"]
            if (not valid_id(child) or child in seen or parent not in seen
                    or not scoped_uris(item["workspace_uris"], root, allow_empty=True)):
                continue
            seen.add(child)
            progress = state(dict(item))
            name = clean(item["agent_name"], 60) or "子代理 " + child[:6]
            children.append(dict(type="child", id=child, parent="" if parent == cid else parent,
                                 name=name, status=progress, text=f"{int(item['step_count'] or 0)} 步"))
    data = dict(row)
    info = dict(project=row["project_id"], status=state(data), steps=int(row["step_count"] or 0))
    reported = state(data, explicit=True)
    if reported:
        info["remote"] = "idle" if reported in ("done", "stopped") else reported
    return info, children


def transcript(paths, cid):
    if not valid_id(cid):
        raise Problem("无效的会话编号。")
    path = paths.app / "brain" / cid / ".system_generated/logs/transcript.jsonl"
    if path.resolve() != path:
        raise Problem("不读取转向其他位置的会话记录。")
    return path


def input_hash(text):
    if not isinstance(text, str) or not text.strip():
        return None
    return hashlib.sha256(text.strip().replace("\r\n", "\n").encode()).digest()


def _input_event(idx, content, truncated):
    """Retain fingerprints only, even for a clipped user request."""
    text = content.strip() if isinstance(content, str) else ""
    # Strip just the client's outer envelope, never a tag quoted inside the task.
    if text.startswith("<USER_REQUEST>") and "</USER_REQUEST>" in text:
        text = text[len("<USER_REQUEST>"):text.rindex("</USER_REQUEST>")].strip()
    event = dict(kind="input", step=idx, digest=input_hash(text))
    if truncated:
        parts = _OMITTED.split(text)
        if len(parts) == 3:
            left, missing, right = parts
            head, tail = left.encode(), right.encode()
            event["cut"] = (len(head), int(missing), len(tail), hashlib.sha256(head + tail).digest())
    return event


def matches_input(event, digest, tagged):
    if digest and event["digest"] == digest:
        return True
    if not tagged or not event.get("cut"):
        return False
    # A common brief can bracket two very different goals. Require the entire
    # per-dispatch tag, both surviving fragments and the exact omitted byte count.
    head, missing, tail, visible = event["cut"]
    if not head or tail < RECEIPT_SIZE or head + missing + tail != len(tagged):
        return False
    return hashlib.sha256(tagged[:head] + tagged[-tail:]).digest() == visible


def _file_request(root, tool, args, ref):
    # PLANNER_RESPONSE.status describes planning, not the outcome of a tool.
    # Do not turn a successful planner step into a successful file operation.
    if tool not in FILE_TOOLS or not isinstance(args, dict):
        return None
    target = (args.get("TargetFile") or args.get("AbsolutePath") or args.get("FilePath")
              or args.get("Path") or args.get("file_path"))
    if not target and tool == "view_code_item":
        target = args.get("File")
    if not isinstance(target, str):
        return None
    if target.startswith('"'):
        try:
            target = json.loads(target)
        except ValueError:
            return None
    return file_event(root, target, FILE_TOOLS[tool], "request", ref)


def parse_steps(data, root, meter):
    """Reduce selected public records to a small event list. Never expose tool arguments."""
    events = []
    for line in data.splitlines():
        try:
            step = json.loads(line)
        except (ValueError, RecursionError):
            continue
        if not isinstance(step, dict) or type(step.get("step_index")) is not int:
            continue
        meter.record(step)
        idx, kind, status = step["step_index"], step.get("type"), step.get("status")
        fields = step.get("truncated_fields")
        clipped = isinstance(fields, list) and "content" in fields
        if kind == "USER_INPUT":
            events.append(_input_event(idx, step.get("content"), clipped))
        elif kind == "ERROR_MESSAGE" or (kind == "PLANNER_RESPONSE" and status in ("ERROR", "CANCELED")):
            events.append(dict(kind="error", step=idx))
        elif kind == "PLANNER_RESPONSE":
            calls = step.get("tool_calls")
            if isinstance(calls, list) and calls:
                for ordinal, call in enumerate(calls[:30]):
                    if not isinstance(call, dict):
                        continue
                    name = str(call.get("name") or "")
                    tool = name if re.fullmatch("[a-zA-Z0-9_.:-]{1,90}", name) and clean(name) == name else "工具"
                    event = dict(kind="tool", step=idx, tool=tool, path=None)
                    request = _file_request(root, tool, call.get("args"), f"gravity:{idx}:{ordinal}")
                    if request:
                        event["file"] = request
                        if request["op"] != "read":
                            event["path"] = request["path"]
                    events.append(event)
            elif status == "DONE" and isinstance(step.get("content"), str) and step["content"].strip():
                model = str(step.get("model") or "")
                public = (_EXCERPT if clipped else "") + step["content"].strip()
                events.append(dict(kind="reply", step=idx, text=clean(public, 32000),
                                   model=model if re.fullmatch("[a-zA-Z0-9._-]{1,120}", model) else ""))
    return events


class Snapshot:
    def __init__(self, paths, root, cid, projects):
        self.paths, self.root, self.cid, self.projects = paths, root, cid, projects
        self.stamp = None
        self.events = []
        self.anchor = b""
        self.meter = Meter(metadata_file(paths, cid))

    def _read_changes(self, path, meta):
        """Parse only the append on a stable transcript. Reset on rewrite or rotation."""
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as stream:
            append = False
            if self.anchor and self.stamp and meta.st_ino == self.stamp[0]:
                old_size = self.stamp[1]
                if 0 < meta.st_size - old_size <= MAX_TAIL:
                    stream.seek(old_size - len(self.anchor))
                    append = stream.read(len(self.anchor)) == self.anchor
            offset = old_size if append else max(0, meta.st_size - MAX_TAIL)
            stream.seek(offset)
            data = stream.read(meta.st_size - offset)
        self.anchor = data[-96:] if data.endswith(b"\n") else b""
        if offset and not append:
            data = data.partition(b"\n")[2]
        result = self.events if append else []
        if not append:
            self.meter.reset(bool(offset))
        return (result + parse_steps(data, self.root, self.meter))[-512:]

    def read(self):
        info, children = summary(self.paths, self.root, self.projects, self.cid)
        if not info:
            return None, [], []
        path = transcript(self.paths, self.cid)
        try:
            meta = path.stat()
            if not stat.S_ISREG(meta.st_mode):
                raise Problem("会话日志格式无效。")
            key = (meta.st_ino, meta.st_size, meta.st_mtime_ns)
            if key != self.stamp:
                self.events = self._read_changes(path, meta)
                self.stamp = key
        except FileNotFoundError:
            self.stamp, self.events, self.anchor = None, [], b""
            self.meter.reset(False)
        info["usage"] = self.meter.snapshot()
        return info, children, self.events


class Notices:
    """A macOS vnode queue embedded in asyncio. No periodic timer, stat or scans."""

    def __init__(self, *targets):
        if not hasattr(select, "kqueue"):
            raise Problem("Antigravity 实时监听需要 macOS 的 kqueue。")
        self.targets = targets
        self.loop = asyncio.get_running_loop()
        self.ready = asyncio.Event()
        self.queue = select.kqueue()
        self.handles = {}
        self.batch = None
        try:
            self.loop.add_reader(self.queue.fileno(), self._notify)
            self.arm()
        except Exception:
            self.close()
            raise

    def _notify(self):
        if self.queue.control(None, 32, 0):
            self._schedule()

    def _schedule(self):
        if self.batch is None:
            # Coalesce writes from one App/SQLite commit. Never wake an idle queue.
            self.batch = self.loop.call_later(.045, self._flush)

    def _flush(self):
        self.batch = None
        self.ready.set()

    def _targets(self):
        needed = set()
        for target in self.targets:
            # While the WAL or transcript is absent, subscribe to creation on its nearest ancestor.
            path = target
            while not path.exists():
                if path == path.parent:
                    raise Problem("会话文件所在的磁盘不可用。")
                path = path.parent
            if path.resolve() != path:
                raise Problem("会话事件路径已更改。")
            needed.add(path)
        return needed

    def arm(self):
        needed = self._targets()
        for path, fd in tuple(self.handles.items()):
            try:
                keep = path in needed and os.path.samestat(os.fstat(fd), path.stat())
            except FileNotFoundError:
                keep = False
            if not keep:
                os.close(self.handles.pop(path))
        for path in needed - self.handles.keys():
            try:
                fd = os.open(path, os.O_EVTONLY | os.O_NOFOLLOW)
            except FileNotFoundError:
                self.ready.set()  # Re-arm immediately if the writer rotated the file mid-subscribe.
                continue
            self.handles[path] = fd
            self.queue.control([select.kevent(
                fd, filter=select.KQ_FILTER_VNODE, flags=select.KQ_EV_ADD | select.KQ_EV_CLEAR,
                fflags=(select.KQ_NOTE_WRITE | select.KQ_NOTE_EXTEND | select.KQ_NOTE_RENAME
                        | select.KQ_NOTE_DELETE | select.KQ_NOTE_REVOKE))], 0)
        # Creation can race the initial subscription on the containing directory.
        if self._targets() != needed:
            self.ready.set()

    async def wait(self):
        await self.ready.wait()
        self.ready.clear()
        self.arm()

    def close(self):
        if self.batch:
            self.batch.cancel()
        self.loop.remove_reader(self.queue.fileno())
        self.queue.close()
        for fd in self.handles.values():
            os.close(fd)
        self.handles.clear()
