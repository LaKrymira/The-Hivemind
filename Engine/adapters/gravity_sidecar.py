"""Project-bound private IPC. An identical standalone copy runs under Antigravity."""
from __future__ import annotations

import asyncio
import fcntl
import hashlib
import json
import os
import re
import sqlite3
import stat
import sys
from contextlib import closing, suppress
from dataclasses import dataclass, field
from pathlib import Path
from urllib.parse import unquote, urlsplit

MAX_FRAME = 128 * 1024
MAX_PROMPT = 12000


class Problem(RuntimeError):
    """Only public descriptions are allowed at the IPC boundary."""


def valid_id(value):
    return isinstance(value, str) and re.fullmatch(
        r"[a-f0-9]{8}(?:-[a-f0-9]{4}){3}-[a-f0-9]{12}", value
    ) is not None


def workspace_path(value):
    if not isinstance(value, str) or not os.path.isabs(value):
        raise Problem("请先选定项目文件夹。")
    root = Path(value).resolve()
    if root in (Path.home(), Path("/")) or not root.is_dir():
        raise Problem("请使用有效的单个项目目录，不能选择主目录或系统根目录。")
    return str(root)


def same_folder(uri, workspace):
    if not isinstance(uri, str):
        return False
    try:
        u = urlsplit(uri)
        return (u.scheme == "file" and u.netloc in ("", "localhost") and
                u.path.startswith("/") and str(Path(unquote(u.path)).resolve()) == workspace)
    except (ValueError, RuntimeError, OSError):
        return False


def scoped_uris(raw, workspace, *, allow_empty=False):
    try:
        uris = json.loads(raw or "[]")
    except (TypeError, ValueError):
        return False
    return bool((allow_empty and uris == []) or
                (isinstance(uris, list) and len(uris) == 1 and same_folder(uris[0], workspace)))


def key_for(workspace):
    return hashlib.sha256(workspace.encode()).hexdigest()[:16]


def read_json(path):
    if path.is_symlink():
        raise Problem("未使用链接到其他位置的 Antigravity 配置。")
    value = json.loads(path.read_bytes())
    if not isinstance(value, dict):
        raise Problem("Antigravity 配置格式不兼容。")
    return value


def matches_project(doc, workspace):
    resources = doc.get("projectResources", {}).get("resources", [])
    return (isinstance(resources, list) and len(resources) == 1 and
            isinstance(resources[0], dict) and same_folder(resources[0].get("folderUri"), workspace))


def private_directory(path):
    info = path.lstat()
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
        raise Problem("本机通道目录必须由当前用户独占。")


@dataclass(frozen=True)
class Paths:
    home: Path = field(default_factory=Path.home)

    @property
    def config(self):
        return self.home / ".gemini/config"

    @property
    def app(self):
        return self.home / ".gemini/antigravity"

    @property
    def db(self):
        return self.app / "conversation_summaries.db"

    @property
    def agentapi(self):
        return self.app / "bin/agentapi"

    def state(self, legacy=False):
        return self.home / ".local/share" / ("antigravity-monitor" if legacy else "swarm-gravity")

    def socket(self, root, legacy=False):
        path = self.state(legacy) / (key_for(root) + ".sock")
        if len(os.fsencode(path)) >= 104:
            raise Problem("本机套接字路径太长，无法创建此项目通道。")
        return path

    def directory(self, root):
        return self.config / "sidecars" / ("swarm-gravity-" + key_for(root))


@dataclass(frozen=True)
class Binding:
    workspace: str
    project_id: str
    socket: Path
    legacy: bool


def find_binding(paths, workspace, legacy=False):
    """Only a matching single-folder managed project may receive a message."""
    key = key_for(workspace)
    name = ("codex-monitor-" if legacy else "swarm-gravity-") + key
    path = (paths.state(True) / (key + ".binding.json") if legacy else
            paths.directory(workspace) / "swarm-binding.json")
    if not path.is_file():
        return None
    marker = read_json(path)
    if marker.get("workspace") != workspace or marker.get("sidecar") != name:
        raise Problem("侧车与所选目录不匹配。")
    settings = read_json(paths.config / "config.json").get("sidecars", {}).get(name, {})
    pid = settings.get("projectId")
    if settings.get("enabled") is not True or not valid_id(pid):
        raise Problem("此目录的 Antigravity 侧车已停用或未完成设置。")
    doc = read_json(paths.config / "projects" / (pid + ".json"))
    # Antigravity can migrate the original folder project to a sidecar-owned copy.
    owner = (doc.get("sidecar") or {}).get("sidecarId")
    if (doc.get("id") != pid or not matches_project(doc, workspace)
            or (owner and owner != name) or (marker.get("project_id") != pid and owner != name)):
        raise Problem("Antigravity 项目或目录已更改，已阻止跨项目投递。")
    return Binding(workspace, pid, paths.socket(workspace, legacy), legacy)


def reader(paths):
    # No WAL when the App is closed. Immutable mode avoids creating WAL/SHM files.
    if not paths.db.is_file() or paths.db.is_symlink():
        raise Problem("Antigravity 会话索引尚不可用。")
    try:
        active_wal = Path(str(paths.db) + "-wal").stat().st_size > 0
    except FileNotFoundError:
        active_wal = False
    mode = "?mode=ro" if active_wal else "?immutable=1&mode=ro"
    conn = sqlite3.connect(paths.db.as_uri() + mode, uri=True, timeout=1.5)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA query_only = ON")
    return conn


def baseline(paths, binding, cid):
    with closing(reader(paths)) as conn:
        row = conn.execute("SELECT project_id, workspace_uris, step_count FROM "
                           "conversation_summaries WHERE conversation_id=?", (cid,)).fetchone()
    if (not row or row["project_id"] != binding.project_id
            or not scoped_uris(row["workspace_uris"], binding.workspace, allow_empty=True)):
        raise Problem("只能跟进已绑定项目中的会话。")
    return int(row["step_count"] or 0)


def validate(req):
    prompt = req.get("prompt")
    title = req.get("title", "")
    model = req.get("model", "")
    if not (req.get("op") in ("dispatch", "followup") and valid_id(req.get("request_id"))):
        raise Problem("无法确认此请求的操作和编号。")
    if (not isinstance(prompt, str) or not prompt.strip() or "\0" in prompt
            or len(prompt) > MAX_PROMPT or not isinstance(title, str) or len(title) > 100
            or any(ord(ch) < 32 for ch in title)):
        raise Problem("任务正文限 1 到 12000 字，标题限 100 字。")
    if not isinstance(model, str) or (model and not re.fullmatch("[A-Za-z0-9][A-Za-z0-9._-]{0,119}", model)):
        raise Problem("Antigravity 模型号格式无效。")
    if req["op"] == "followup" and not valid_id(req.get("conversation_id")):
        raise Problem("追加任务需要有效的会话编号。")


def command(req):
    model = ["--model=" + req["model"]] if req.get("model") else []
    if req["op"] == "dispatch":
        title = ["--title=" + req["title"]] if req.get("title") else []
        return ["new-conversation", *model, *title, "--", req["prompt"]]
    return ["send-message", "--as-user", *model, req["conversation_id"], req["prompt"]]


async def deliver(executable, req):
    """Invoke the App's public agentapi only. Do not return raw stdout or stderr."""
    failure = Problem("Antigravity 未确认投递，请在桌面端核对，切勿重复发送。")
    proc = await asyncio.create_subprocess_exec(
        executable, *command(req), stdout=asyncio.subprocess.PIPE,
        stdin=asyncio.subprocess.DEVNULL, stderr=asyncio.subprocess.DEVNULL,
    )
    try:
        raw, _ = await asyncio.wait_for(proc.communicate(), 30)
        if proc.returncode or len(raw) > MAX_FRAME:
            raise failure
        data = json.loads(raw)
        if data.get("error"):
            raise failure
        result = data["response"]
        if req["op"] == "dispatch":
            cid = result["newConversation"]["conversationId"]
            if valid_id(cid):
                return cid
        else:
            receipt = result["sendMessage"]
            if (receipt["recipientId"] == req["conversation_id"]
                    and receipt.get("asUser", True) is True and receipt["content"] == req["prompt"]):
                return req["conversation_id"]
    except (KeyError, AttributeError, TypeError, ValueError, TimeoutError):
        raise failure from None
    finally:
        if proc.returncode is None:
            with suppress(ProcessLookupError):
                proc.kill()
            await proc.wait()
    raise failure


async def perform(paths, root, project_id, req):
    binding = find_binding(paths, root)
    if (not binding or project_id != binding.project_id or req.get("project_id") != project_id
            or workspace_path(root) != root):
        raise Problem("拒绝跨项目投递。")
    if req.get("op") == "ping":
        return dict(project_id=project_id, online=True, followup_as_user=True, model_selection=True)
    validate(req)
    cid = req.get("conversation_id") if req["op"] == "followup" else None
    before = baseline(paths, binding, cid) if cid else 0
    rid = req["request_id"]
    # Never run a repeated request. Persist no prompt, transcript or model credentials.
    ledger = paths.state() / "receipts.sqlite3"
    if ledger.is_symlink():
        raise Problem("本机投递记录路径无效。")
    with closing(sqlite3.connect(ledger, timeout=2)) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS sent
                   (id TEXT PRIMARY KEY, project TEXT, session TEXT, status TEXT, ts TEXT)""")
        try:
            with db:
                db.execute("INSERT INTO sent VALUES(?,?,?,'unconfirmed',datetime('now'))",
                           (rid, project_id, cid))
        except sqlite3.IntegrityError:
            raise Problem("该请求号已使用，未重复发送。") from None
        cid = await deliver(paths.agentapi, req)
        with db:
            db.execute("UPDATE sent SET session=?, status='accepted' WHERE id=?", (cid, rid))
    return dict(project_id=project_id, request_id=rid, status="accepted",
                conversation_id=cid, baseline=before)


async def serve(paths, root, project_id):
    """Block on Unix socket activity, with no timer to scan for requests."""
    os.umask(0o077)
    private_directory(paths.state())
    path = paths.socket(root)
    slots = asyncio.Semaphore(4)

    async def handle(stream, writer):
        try:
            try:
                raw = await asyncio.wait_for(stream.readline(), 5)
                if not raw.endswith(b"\n") or len(raw) > MAX_FRAME:
                    raise Problem("本机请求格式不正确。")
                req = json.loads(raw)
                if not isinstance(req, dict):
                    raise Problem("请使用有效的本机请求。")
                async with slots:
                    result = await perform(paths, root, project_id, req)
            except Problem as exc:
                result = dict(error=str(exc))
            except Exception:
                result = dict(error="本机侧车无法完成投递，请在 Antigravity 检查会话。")
            writer.write((json.dumps(result) + "\n").encode())
            await writer.drain()
        except OSError:
            pass
        finally:
            writer.close()
            with suppress(OSError):
                await writer.wait_closed()

    with path.with_suffix(".lock").open("a") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if path.exists() and not path.is_socket():
            raise Problem("本机侧车通道位置已被占用。")
        path.unlink(missing_ok=True)
        server = await asyncio.start_unix_server(handle, path=str(path), limit=MAX_FRAME)
        path.chmod(0o600)
        try:
            async with server:
                await server.serve_forever()
        finally:
            path.unlink(missing_ok=True)


if __name__ == "__main__":
    if (len(sys.argv) != 2 or not os.environ.get("ANTIGRAVITY_LS_ADDRESS")
            or not valid_id(os.environ.get("ANTIGRAVITY_PROJECT_ID"))):
        sys.exit("请由 Antigravity 在绑定项目中启动侧车。")
    try:
        asyncio.run(serve(Paths(), workspace_path(sys.argv[1]), os.environ["ANTIGRAVITY_PROJECT_ID"]))
    except (KeyboardInterrupt, asyncio.CancelledError):
        pass
    except Exception:
        sys.exit("Antigravity 侧车启动失败，请复核当前项目的绑定。")
