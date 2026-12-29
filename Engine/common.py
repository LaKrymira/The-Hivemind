"""Local, user-owned project state. Never place command or inbox files in a workspace."""
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import tempfile
import time
import unicodedata

import winpaths


ROLE = {"king": "Supervisor", "worker": "Worker", "review": "Reviewer", "liaison": "Liaison", "router": "Router"}
NAME_PREFIX = {"king": "Supervisor", "worker": "Bee", "review": "Reviewer", "liaison": "Liaison",
               "router": "Router", "native": "Subagent"}
PROVIDER = {"codex": "Codex", "gravity": "Antigravity", "cage": "Claude Cage", "local": "本地模型",
            "dsh": "DeepSeek Harness", "peer": "实时接入"}
# POSIX: SWARM_STUDIO_HOME or ~/.local/share/swarm-studio. Windows: %LOCALAPPDATA%\The Hivemind.
HOME = winpaths.default_home()


_RATE_MODEL = re.compile(r"[A-Za-z0-9_][A-Za-z0-9._:/@+\-]{0,199}")
_RATE_SECRET = re.compile(
    r"(?:^|[^a-z0-9])(?:sk[-_]|gh[pousr]_|github_pat_|xox[baprs]-|glpat-|hf_|AIza[\w-]{20}|A[KS]IA[a-z0-9]{16}"
    r"|(?:api[-_]?key|access[-_]?token|password|secret|bearer)[:_-])", re.I | re.ASCII)


def safe_model_id(value):
    """Rate configuration and public receipts share one credential exclusion policy."""
    return (type(value) is str and bool(_RATE_MODEL.fullmatch(value))
            and not _RATE_SECRET.search(value) and clean(value, 200) == value)


def stamp():
    return time.time_ns() // 1_000_000


def uid():
    return secrets.token_hex(6)


def check(condition, reason):
    if not condition:
        raise ValueError(reason)


def workspace(value):
    check(isinstance(value, str) and os.path.isabs(value), "请先选择本机项目文件夹。")
    if winpaths.WINDOWS:
        # Only X:\ on a local drive letter. No UNC share, \\?\ or \\.\ device path.
        check(winpaths.local_absolute(value), "请先选择本机磁盘上的项目文件夹。")
    directory = Path(value).resolve(strict=True)
    check(directory.is_dir(), "项目文件夹已移动或无法读取。")
    check(directory not in (Path("/"), Path.home()) and directory not in Path.home().parents,
          "请选取具体项目，不要共享整个磁盘或个人主目录。")
    if winpaths.WINDOWS:
        homes = [Path.home()]
        try:
            homes.append(Path.home().resolve())
        except (OSError, RuntimeError):
            pass
        check(winpaths.project_root_ok(str(directory), *homes),
              "请选取具体项目，不要共享整个磁盘、网络共享或个人主目录。")
    check(not HOME.resolve().is_relative_to(directory) and not directory.is_relative_to(HOME.resolve()),
          "请选择不包含 Swarm 本地数据的项目目录。")
    return str(directory)


def clean(value, maximum=5000):
    """Keep public replies readable, mask a few common secrets before retention."""
    text = str(value or "").replace("\0", "")[:maximum]
    if "data:" in text.lower():
        text = re.sub(r"(?i)data:image/(?:png|jpeg|webp);base64,[a-z0-9+/=]+", "[已隐藏图片数据]", text)
    text = re.sub(r"(?i)(bearer\s+|(?:api[_-]?key|access[_-]?token|password|secret)\s*[=:]\s*[\"']?)[^\s\"'<>]{6,}", r"\1[已隐藏]", text)
    return re.sub(r"\b(?:sk-|ghp_|github_pat_|xox[baprs]-)[a-zA-Z0-9_-]{15,}", "[已隐藏]", text)


def checked(value, limit=12000, hint="消息"):
    check(isinstance(value, str) and value.strip(), f"{hint}不能为空。")
    check(len(value) <= limit and "\0" not in value, f"{hint}最多 {limit} 字。")
    return value.strip()


def human_name(value):
    name = unicodedata.normalize("NFC", checked(value, 26, "成员名"))
    check(not any(unicodedata.category(c).startswith("C") for c in name), "成员名不支持控制字符。")
    return name


def bee(name, role, style, provider="codex", **extra):
    return dict(id=uid(), name=name, role=role, style=style, provider=provider, model="", session="",
                parent="", write=False, duty="", enabled=True, attached=False) | extra


def next_name(role, members):
    prefix = NAME_PREFIX[role]
    used = {b["name"].casefold() for b in members}
    return next(f"{prefix}{i}" for i in range(1,len(used)+2) if f"{prefix}{i}".casefold() not in used)


def preset(mixed=False):
    providers = ("codex","codex","cage","gravity") if mixed else ("codex",)*4
    return [bee(NAME_PREFIX[role]+"1", role, style, p, autoName=True)
            for role, style, p in zip(("king", "worker", "review", "liaison"), (2,1,3,4), providers)]


def private_folder(directory):
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    if winpaths.WINDOWS:
        # No getuid/chmod semantics on Windows; refuse links, junctions and other reparse points.
        check(not winpaths.is_link_like(directory) and directory.is_dir(),
              "本机数据目录不能是链接或目录联接。")
        return
    check(not directory.is_symlink() and directory.stat().st_uid == os.getuid(), "本机数据目录所有者异常。")
    if directory.stat().st_mode & 0o077:
        directory.chmod(0o700)


def digest(text):
    return hashlib.sha256(text.encode()).hexdigest()


def atomic(path, data):
    private_folder(path.parent)
    tmp = None
    try:
        # Windows cannot replace or unlink a file that is still open: close first.
        with tempfile.NamedTemporaryFile(dir=path.parent, mode="w", delete=False, encoding="utf8",
                                         newline="") as f:
            tmp = Path(f.name)
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
            f.flush()
        winpaths.replace(tmp, path)
    finally:
        if tmp is not None:
            tmp.unlink(missing_ok=True)


class Store:
    def __init__(self, directory=HOME):
        self.directory = Path(directory)
        private_folder(self.directory)
        self.groups = self.directory / "projects"
        private_folder(self.groups)

    def path(self, root):
        return self.groups / (digest(root) + ".json")

    def load(self, root):
        path = self.path(root)
        state = {"schema": 1, "path": root, "bees": preset(True), "messages": [], "events": [],
                 "runs": [], "peers": {}, "children": [], "reports": {}, "trust": False,
                 "positions": {}, "transfers": []}
        if root and path.exists():
            data = json.loads(path.read_text(encoding="utf8"))
            check(data["schema"] == 1 and data["path"] == root, "工作区版本或路径不匹配，未覆盖记录。")
            state.update(data)
            # Approval and software observers must not silently persist across relaunch.
            state["trust"] = False
            state["reports"] = {p:q for p,q in state["reports"].items()
                                if p in ("codex", "cage", "gravity") and q.get("limitUntil", 0) > stamp()}
            for msg in state["messages"]:
                if msg.get("delivery") in ("等待确认", "已排队", "处理中", "已加入队列", "等待外部回复"):
                    msg["delivery"] = "中断，未重发"
            for flow in state["runs"]:
                if flow["status"] in ("running", "paused", "waiting"):
                    flow.update(status="stopped", end=stamp(), summary="上次运行未完成，未自动重发。")
                    if flow.get("approval"):
                        from governance import guard_activity
                        guard_activity(flow, "上次运行已中断。请核对文件后重新派工，旧审批不会复用。")
                    for seat in flow.get("assistants", ()):
                        if seat["review"] == "pending":
                            seat.update(review="blocked", text="核验已中断")
                        if seat["status"] in ("running", "waiting"):
                            seat.update(status="stopped", end=flow["end"])
                    for step in [*flow.get("participants", {}).values(), *flow.get("steps", ())]:
                        step.pop("helpers", None)
                        if step.get("status") in ("running", "waiting"):
                            step.update(status="stopped", end=flow["end"])
            for child in state["children"]:
                if child["status"] in ("running", "waiting"):
                    child["status"] = "stopped"
        return state

    def save(self, state):
        if state["path"]:
            atomic(self.path(state["path"]), state)

