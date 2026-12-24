"""Explicit, reversible installation of Swarm's optional Antigravity sidecar."""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import sys
import tempfile
import uuid

from .gravity_sidecar import (Paths, Problem, matches_project,
                              private_directory, read_json, valid_id, workspace_path)

SOURCE = Path(__file__).with_name("gravity_sidecar.py")
FILES = ("gravity_sidecar.py", "sidecar.json", "swarm-binding.json")


def _atomic(path, data, *, previous=None):
    if not isinstance(data, bytes):
        data = (json.dumps(data, ensure_ascii=False, indent=2) + "\n").encode()
    fd, tmp = tempfile.mkstemp(dir=path.parent)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if path.is_symlink() or (previous is not None and path.read_bytes() != previous):
            raise Problem("Antigravity 配置刚有变化，未覆盖新内容。")
        os.replace(tmp, path)
    finally:
        Path(tmp).unlink(missing_ok=True)


def _project(paths, root):
    matches = []
    folder = paths.config / "projects"
    folder.mkdir(mode=0o700, exist_ok=True)
    if folder.is_symlink():
        raise Problem("请先确认 Antigravity 项目目录。")
    for path in folder.glob("*.json"):
        if path.is_symlink() or not valid_id(path.stem):
            continue
        project = read_json(path)
        if (not project.get("sidecar") and project.get("id") == path.stem
                and matches_project(project, root)):
            matches.append(path.stem)
    if len(matches) > 1:
        raise Problem("同一目录有多个普通 Antigravity 项目，请先在桌面端确认项目。")
    if matches:
        return matches[0], None
    pid = str(uuid.uuid4())
    path = folder / (pid + ".json")
    _atomic(path, dict(id=pid, name=Path(root).name, settings={}, isWorkspaceOnly=False,
                       projectResources={"resources": [{"folderUri": Path(root).as_uri()}]}))
    return pid, path


def _our_files(directory, root):
    marker = read_json(directory / "swarm-binding.json")
    if (marker.get("workspace") != root or marker.get("sidecar") != directory.name
            or marker.get("owner") != "swarm-gravity" or not valid_id(marker.get("project_id"))):
        raise Problem("发现同名的其他侧车，不会覆盖。")
    return marker


def _remove_owned(directory):
    for filename in FILES:
        (directory / filename).unlink(missing_ok=True)
    if not any(directory.iterdir()):
        directory.rmdir()


def _configure(paths: Paths, root, action):
    config_path = paths.config / "config.json"
    if not config_path.is_file() or config_path.is_symlink() or paths.config.is_symlink():
        raise Problem("请先打开并登录 Antigravity，确认本机配置可用。")
    raw = config_path.read_bytes()
    config = json.loads(raw)
    directory = paths.directory(root)
    name = directory.name
    if directory.is_symlink() or directory.parent.is_symlink():
        raise Problem("不向链接指向的目录安装侧车。")
    entries = config.setdefault("sidecars", {})
    if action == "unbind":
        _our_files(directory, root)
        entries.pop(name, None)
        _atomic(config_path, config, previous=raw)
        _remove_owned(directory)
        return "已解除 The Hivemind 绑定，保留原有 Antigravity 项目、会话和其他侧车。"
    if not paths.agentapi.is_file() or not os.access(paths.agentapi, os.X_OK):
        raise Problem("未找到可用的 Antigravity agentapi，请打开或更新桌面端。")
    paths.socket(root)
    directory.parent.mkdir(mode=0o700, exist_ok=True)
    fresh = not directory.exists()
    new_project = None
    if fresh:
        if name in entries:
            raise Problem("发现同名侧车配置，未覆盖。")
        pid, new_project = _project(paths, root)
        directory.mkdir(mode=0o700)
    else:
        marker = _our_files(directory, root)
        pid = entries.get(name, {}).get("projectId", marker["project_id"])
        if not valid_id(pid):
            raise Problem("侧车项目编号无效。")
        project = read_json(paths.config / "projects" / (pid + ".json"))
        owner = (project.get("sidecar") or {}).get("sidecarId")
        if (not matches_project(project, root) or project.get("id") != pid
                or (owner and owner != name) or (pid != marker["project_id"] and owner != name)):
            raise Problem("原绑定项目已更改，请先解除绑定。")
    try:
        _atomic(directory / "swarm-binding.json", dict(workspace=root, project_id=pid,
                                                       sidecar=name, owner="swarm-gravity"))
        _atomic(directory / "gravity_sidecar.py", SOURCE.read_bytes())
        _atomic(directory / "sidecar.json", {
            "command": sys.executable, "args": ["-I", "-B", "gravity_sidecar.py", root],
            "restart_policy": "on-failure", "display_name": "The Hivemind · " + Path(root).name,
            "description": "接收 The Hivemind 对此目录的明确派单和会话追加请求。",
        })
        entries.setdefault(name, {}).update(projectId=pid, enabled=True)
        _atomic(config_path, config, previous=raw)
    except Exception:
        if fresh:
            _remove_owned(directory)
        if new_project:
            new_project.unlink(missing_ok=True)
        raise
    return "已绑定此目录。请在 Antigravity 打开项目，侧车就绪后将自动连接。"


def configure(paths: Paths, workspace, action):
    if action not in ("bind", "unbind"):
        raise Problem("不支持此 Antigravity 设置。")
    root = workspace_path(workspace)
    try:
        paths.state().mkdir(mode=0o700, parents=True, exist_ok=True)
        private_directory(paths.state())
        with (paths.state() / "configure.lock").open("a") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX)
            return _configure(paths, root, action)
    except Problem:
        raise
    except Exception:
        raise Problem("无法更新本机 Antigravity 绑定，请确认文件权限和配置格式。") from None
