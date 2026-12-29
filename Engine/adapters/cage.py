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
_CHECKING = {}
_LIMIT = 4 * 1024 * 1024
_FILE_TOOLS = {"Read": "read", "Write": "write", "Edit": "edit",
               "NotebookEdit": "edit", "MultiEdit": "edit"}


class CageError(RuntimeError):
    """A user-facing error without CLI transcript, account or credential content."""


class _Transient(CageError):
    """Only a failed read, before a model process exists, is safe to repeat."""


class _MountTimeout(CageError):
    """Closing the CLI cannot cancel a guest filesystem request awaiting macOS."""


class LoginRequired(CageError):
    login_required = True


_SIGNED_OUT = "Cage 默认账号的 Claude Code 未登录。先点「一键检查并修复」，仍未登录时在 Cage 的「账号管理」中核对默认账号并点「授权 Code」。"
_MOUNT_WAIT = "Cage 已登记项目，读取共享目录超时。"
_FOLDER_CHECK = "先查看 Mac 是否有文件夹访问提示，核对应用和目录后自行选择。"
_FOLDER_SETTINGS = "若此前拒绝过访问，可在「系统设置 → 隐私与安全性 → 文件与文件夹」检查 The Hivemind 的权限。"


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
    paths = status.get("projects") if isinstance(status, dict) else None
    return isinstance(paths, list) and any(
        isinstance(path, str) and os.path.isabs(path) and root.is_relative_to(Path(path)) for path in paths)


def _desktop_project(root: Path, status: dict):
    """Only the active project supplies the host plugin's PROJECT_DIR."""
    paths = status.get("projects")
    active = status.get("workspace")
    if not _enrolled(root, status):
        return {"state":"unshared"}, None, None
    if not isinstance(active, str) or not isinstance(paths, list):
        return {"state":"unknown"}, None, None
    groups = status.get("project_groups")
    bases = ([g.get("workspace") for g in groups if isinstance(g, dict)]
             if isinstance(groups, list) else paths)
    options = [Path(p) for p in bases if isinstance(p, str) and p in paths
               and os.path.isabs(p) and root.is_relative_to(p) and Path(p) != Path(p).parent]
    if not options:
        return {"state":"unknown"}, None, None
    # Do not switch away from a valid project to a deeper one. A transient
    # folder grant or secondary folder of a group isn't a project itself.
    base = Path(active) if active and Path(active) in options else max(options, key=lambda p: len(p.parts))
    relative = "" if root == base else str(root.relative_to(base))
    if (len(relative) > 1024 or relative.startswith("~") or re.match(r"^[A-Za-z]:", relative)
            or "\\" in relative or any(ord(c)<32 for c in relative)):
        return {"state":"unsupported"}, None, None
    if str(base) == active:
        return {"state":"ready","project":relative}, None, None
    # Scope a single explicit switch to this root, this active project and
    # this exact already shared destination. The UI never supplies a path.
    revision = hashlib.sha256(json.dumps([str(root), active, str(base)]).encode()).hexdigest()
    depth = len(root.relative_to(base).parts)
    target = "此工作间" if not depth else f"此工作间上方 {depth} 级的已共享项目"
    option = {"id":"desktop_project_"+revision, "label":"切换 Cage 项目",
              "warning":f"将 Cage 的活动项目切换到{target}。使用项目目录的插件会重新连接。不会新增共享、改变账号或发送消息。"}
    return {"state":"switch"}, option, base


def _verified_bridge(directory, host, entry):
    """Only preconfigure our installed, unmodified default-instance bridge."""
    if (host.get("running") is not True or host.get("available") is not True or host.get("enabled") is not True
            or entry.get("enabled") is not True or entry.get("loaded") is not True
            or not isinstance(entry.get("tools"), list)):
        return False
    names = {t.get("name") for t in entry.get("tools", ()) if isinstance(t, dict) and isinstance(t.get("name"), str)}
    if not {"swarm_join","swarm_roster","swarm_send","swarm_receive","swarm_leave"}.issubset(names):
        return False
    folder = directory / _PLUGIN
    source = Path(__file__).resolve().parents[1] / "CagePlugin"
    try:
        if folder.is_symlink() or folder.resolve(strict=True) != folder:
            return False
        for name in ("plugin.json", "server.py"):
            dest = folder / name
            meta = dest.lstat()
            reference = (source / name).read_bytes()
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.getuid() or meta.st_mode & 0o022
                    or meta.st_size != len(reference) or dest.read_bytes() != reference):
                return False
        return True
    except (OSError, RuntimeError):
        return False


async def desktop_access(workspace, info):
    """Recheck the live Cage grant before a previously authorized plugin request."""
    if (not info.get("shared") or not info.get("bridgeVerified") or info.get("mounted") is False
            or info.get("mountPending") or info.get("desktopAccount") != "ready"):
        return False
    try:
        root = _workspace(workspace)
        # Leave time for the socket response even for a zero-timeout receive.
        async with asyncio.timeout(1.25):
            status, host, roster = await asyncio.gather(
                _agent("status"), _host_tools(), _agent("claude-accounts.get"), return_exceptions=True)
        _ready(status)
        project, _, _ = _desktop_project(root, status)
        if (project["state"] != "ready" or project != info.get("desktopProject")
                or _desktop_account(roster) != "ready" or isinstance(host, BaseException)):
            return False
        directory, tools = host
        entry = next((p for p in tools.get("plugins", [])
                      if isinstance(p, dict) and p.get("name") == _PLUGIN), {})
        return _verified_bridge(directory, tools, entry)
    except (TimeoutError, CageError, OSError, RuntimeError, TypeError, ValueError):
        return False


async def activate_desktop(workspace, action, *, current=lambda: True):
    """Select a previously registered project. Never create, grant or repair a share."""
    root = _workspace(workspace)
    status = await _agent("status")
    _ready(status)
    _, option, base = _desktop_project(root, status)
    if not option or option["id"] != action or _workspace(str(base)) != base or not current():
        raise CageError("Cage 项目或授权范围已变化，请重新测试连接。")
    if isinstance(status.get("job"), dict) and status["job"].get("status") in ("accepted", "running", "pending"):
        raise CageError("Cage 正在执行其他操作，本次未切换项目。")
    await _agent("project.open", {"workspace":str(base), "add":False, "activate":True})
    actual = await _agent("status")
    _ready(actual)
    if (not current() or actual.get("workspace") != str(base)
            or _desktop_project(root, actual)[0]["state"] != "ready"):
        raise CageError("未能确认 Cage 的活动项目，请重新测试连接。")
    return "已切换到现有共享项目，未新增共享。"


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
        raise _Transient("Cage 响应超时。请在 Cage 中核对状态。") from None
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
        raise _Transient("Cage 操作未完成，请检查工作台、共享目录和运行状态。")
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
    if not isinstance(status, dict) or status.get("account_locked"):
        raise CageError("请在 Mac 上打开 Cage，先解锁工作台，再测试连接。")
    if status.get("vm_running") is not True or status.get("ready") is not True:
        raise CageError("请先在 Mac 打开 Cage 并解锁 Debian。")
    if status.get("network_open") is not True:
        raise CageError("Cage 外网尚未打开，请在工作台检查网络。")


_WINDOWS = {"five_hour": "5 小时", "seven_day": "7 天"}


def _selected_account(roster):
    if not isinstance(roster, dict) or not isinstance(roster.get("accounts"), list):
        return None
    wanted = roster.get("default_account")
    if not isinstance(wanted, str) or not wanted:
        return None
    return next((account for account in roster["accounts"]
                 if isinstance(account, dict) and account.get("id") == wanted), None)


def _default_account(roster):
    account = _selected_account(roster)
    if (account and account.get("status") == "ready" and account.get("enabled") is True
            and not account.get("code_unlinked")):
        return account
    return None


def _desktop_account(roster):
    status = (_selected_account(roster) or {}).get("desktop_status")
    if status == "ready":
        return "ready"
    if status in ("signed_out", "logged_out", "expired", "unauthorized"):
        return "signed_out"
    return "unknown"


def _account_issue(roster):
    """An awake Desktop and a shared project say nothing about the Code login."""
    if not isinstance(roster, dict) or not isinstance(roster.get("accounts"), list):
        return "暂时无法核对 Cage 的 Claude Code 账号，请重新检查连接。"
    account = _selected_account(roster)
    if not account:
        return "Cage 未设置可用的 Claude Code 默认账号。请在 Cage 确认账号。"
    if account.get("code_unlinked"):
        return "Cage 的默认账号未关联 Claude Code。请在 Cage 确认关联。"
    if account.get("enabled") is False:
        return "Cage 的 Claude Code 默认账号已停用。"
    if account.get("status") in ("signed_out", "logged_out", "expired", "unauthorized"):
        return _SIGNED_OUT
    if account.get("usage_status") == "identity_changed":
        return "Cage 提示 Claude Code 账号已变更。请在 Cage 确认默认账号。"
    if _default_account(roster) is None:
        return "Cage 的 Claude Code 默认账号尚未就绪。"
    return ""


async def _read_roster():
    """Retry only the local, side-effect-free read, never a login or quota query."""
    try:
        return await _agent("claude-accounts.get")
    except _Transient:
        await asyncio.sleep(.25)
        return await _agent("claude-accounts.get")


async def account_issue():
    try:
        return _account_issue(await _read_roster())
    except _Transient:
        raise CageError("暂时无法核对 Cage 的 Claude Code 登录状态，未发送任务。") from None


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


async def discover(workspace: str, *, quick=False, verify_code=False) -> dict:
    info = {"available": False, "detail": "", "sessions": [], "actions": [], **cage_models.catalog()}
    try:
        root = _workspace(workspace)
        status = await _agent("status")
        # A paused network blocks Code but says nothing about a local Desktop.
        if isinstance(status, dict) and not status.get("account_locked"):
            if status.get("vm_running") is False:
                info["guestReady"] = False
            elif status.get("vm_running") is True and status.get("ready") is True:
                info["guestReady"] = True
        _ready(status)
        info["shared"] = _enrolled(root, status)
        info["desktopProject"], switch, _ = _desktop_project(root, status)
        if info["shared"]:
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
        host_info, roster = await asyncio.gather(_host_tools(), _read_roster(), return_exceptions=True)
        info["desktopAccount"] = _desktop_account(roster)
        issue = ("暂时无法核对 Cage 的 Claude Code 登录状态。" if isinstance(roster, BaseException)
                 else _account_issue(roster))
        info["codeStatus"] = "signed_out" if issue == _SIGNED_OUT else "unknown" if issue else "ready"
        if verify_code:
            # Keep the reference identity inside this call. No email, profile ID
            # or command output is part of a snapshot, a report, or the log.
            info["codeLogin"] = await _guest_login(_selected_account(roster))
        if issue:
            info.update(available=False, sessions=[], authIssue=issue,
                        detail=issue if info["shared"] else info["detail"]+" "+issue)
        if info["available"] and not quick:
            try:
                rc, output = await _short(cage_models.PROBE, data=cage_models.REQUEST, timeout=5)
                if rc == 0:
                    info.update(cage_models.catalog(output))
            except CageError:
                pass  # Keep the built-in catalog if the optional SDK probe times out.
        # Never put the raw account roster or identity in provider details/events.
        account = _default_account(roster)
        if account and not info.get("authIssue"):
            if meters := _account_limits(account):
                info.update(limits=meters, limitAt=_reported_at(account, meters))
            info["actions"].append({
                "id": "refresh_limits", "label": "查询默认账号额度",
                "warning": "请 Cage 为默认 Claude Code 账号查一次最新用量。只提交额度查询，不发送任务或项目内容。"
            })
        if not isinstance(host_info, BaseException):
            plugins, host = host_info
            plugins_list = host.get("plugins")
            installed = next((p for p in plugins_list if isinstance(p, dict) and p.get("name") == _PLUGIN),
                             {}) if isinstance(plugins_list, list) else {}
            info["bridge"] = ("missing" if not installed else
                              "disabled" if not host.get("enabled") or installed.get("enabled") is False else
                              "loaded" if installed.get("loaded") else "unloaded")
            if not installed and not os.path.lexists(plugins / _PLUGIN):
                info["actions"].append({
                    "id": "install_plugin", "label": "安装 Claude 消息桥",
                    "warning": "向 Cage 主机插件目录添加 The Hivemind。只在本机通过 Unix 套接字收发消息并保存配对，不启用插件、不代为授权。请在 Cage 中自行启用并重新加载。"
                })
            elif info["bridge"] == "loaded":
                info["bridgeVerified"] = _verified_bridge(plugins, host, installed)
                if switch:
                    info["actions"].append(switch)
                    info["detail"] += " Desktop 消息桥需要切换到对应的共享项目。"
                elif info["desktopProject"]["state"] == "ready":
                    info["detail"] += " Desktop 消息桥已加载。"
            elif info["bridge"] == "unloaded":
                info["detail"] += " 消息桥已启用，Cage 尚未加载。"
            else:
                info["detail"] += " 请在 Cage 启用 The Hivemind 插件并重载。"
        else:
            info["detail"] += " 插件状态未知。"
    except (CageError, OSError) as exc:
        info["detail"] = str(exc) if isinstance(exc, CageError) else "项目目录不可用。"
    return info


async def _guest_login(account=None):
    # Cage routes this global, non-interactive auth verb to the same profile
    # as "cage claude -p". A generic "cage run ... claude" uses a different
    # Debian profile. Do not supply a project, prompt or credential.
    try:
        rc, output = await _short(["claude", "auth", "status", "--json"], timeout=8)
        data = json.loads(output)
        if isinstance(data, dict):
            if rc == 0 and data.get("loggedIn") is True:
                expected, actual = (account or {}).get("email"), data.get("email")
                if isinstance(expected,str) and expected.strip() and isinstance(actual,str) and actual.strip():
                    if expected.strip().casefold() != actual.strip().casefold():
                        return "conflict"
                return "signed_in"
            if rc in (0, 1) and data.get("loggedIn") is False:
                return "signed_out"
    except (CageError, OSError, ValueError, RecursionError):
        pass
    return "unknown"


async def _mount_matches(root, *, timeout=20):
    try:
        rc, path = await _short(["run", "--here", "/bin/pwd", "-P"], cwd=root, timeout=timeout)
    except _Transient:
        # The kernel can keep the guest chdir blocked even after the CLI
        # times out. Do not pile another --here behind an authorization dialog.
        raise _MountTimeout(_MOUNT_WAIT + _FOLDER_CHECK + "再点「测试连接」。") from None
    if rc:
        raise _Transient("Cage 暂时无法读取共享目录，未启动推理。")
    actual = os.fsdecode(path).rstrip("\r\n")
    if not os.path.isabs(actual):
        raise _Transient("Cage 未返回有效的共享目录，未启动推理。")
    return actual == str(root)


def _login_guidance(login, issue):
    if login == "conflict" or login == "signed_in" and issue == _SIGNED_OUT:
        return ("Code 登录与 Cage 默认账号的记录不一致。",
                "先点「一键检查并修复」。若仍不一致，在 Cage 的账号管理中核对默认账号。")
    if issue and issue != _SIGNED_OUT:
        return issue, issue
    if login == "signed_out":
        return ("Cage 默认账号的 Claude Code 未登录。" if issue else
                "Cage 默认账号显示就绪，但该账号的 Code 入口返回未登录。",
                "在 Cage 的账号管理中打开默认账号，点「授权 Code」并完成登录。也可在 Mac 终端执行 cage login。")
    if login != "signed_in":
        return ("暂时无法核实 Claude Code 的登录状态。",
                "确认 Cage 已就绪，等正在进行的登录结束，再点「一键检查并修复」。")
    return "", ""


async def test_connection(workspace: str, *, defer_mount=False) -> dict:
    """Check the two Cage paths independently. No inference, setup or quota change."""
    from .cage_presence import desktop_presence

    info = await discover(workspace, quick=True, verify_code=True)
    checks, steps = [], []
    info.update(checks=checks, steps=steps, cageDesktop="unknown")
    login = info.setdefault("codeLogin","unknown")
    info.setdefault("codeStatus","unknown")

    def row(label, status, detail):
        checks.append(dict(label=label, status=status, detail=detail))

    if "shared" not in info:
        row("Cage 环境", "fail", info["detail"])
        steps.append(info["detail"])
        if info.get("guestReady") is False:
            info["cageDesktop"] = "asleep"
        elif info.get("guestReady"):
            info["cageDesktop"] = await desktop_presence()
            if info["cageDesktop"] == "awake":
                row("Claude Desktop", "ok", "已唤醒。仍需启用 Cage 外网才能派工。")
        return info
    row("Cage 环境", "ok", "Debian 已就绪，Cage 网络已开启。")
    root = _workspace(workspace)
    jobs = [desktop_presence()]
    if info["shared"] and not defer_mount:
        jobs.append(_mount_matches(root, timeout=8))
    desktop, *mounted = await asyncio.gather(*jobs, return_exceptions=True)
    info["cageDesktop"] = desktop if isinstance(desktop, str) else "unknown"

    if not info["shared"]:
        row("项目挂载", "fail", "此项目尚未共享给 Cage。")
        steps.append("在「连接 Agent」点「共享给 Cage」，核对当前目录后确认。")
    elif not mounted or isinstance(mounted[0], _MountTimeout):
        info.update(mounted=False, mountPending=True, available=False, sessions=[])
        row("项目挂载", "unknown", _MOUNT_WAIT if mounted else "上次读取目录超时，等待重新测试。")
        steps.extend((_FOLDER_CHECK, _FOLDER_SETTINGS, "若权限正常，请在 Cage 检查该项目的挂载状态。"))
    elif mounted[0] is True:
        info["mounted"] = True
        row("项目挂载", "ok", "已在 Debian 核对相同的工作目录。")
    else:
        info.update(mounted=False, available=False, sessions=[])
        if mounted[0] is False:
            row("项目挂载", "fail", "Debian 的挂载路径与当前项目不一致。")
            steps.append("在 Cage 的项目列表中核对挂载路径，选择与本工作间相同的目录。")
        else:
            row("项目挂载", "unknown", "Cage 已登记项目，但暂时无法读取 Debian 的挂载路径。")
            steps.extend((_FOLDER_SETTINGS, "在 Cage 的项目列表中检查挂载状态。"))

    previous_issue = info.get("authIssue", "")
    issue, guidance = _login_guidance(login, previous_issue)
    info["codeStatus"] = ("ready" if not issue else "conflict" if login == "conflict" or
                          login == "signed_in" and previous_issue == _SIGNED_OUT else
                          "signed_out" if login == "signed_out" and previous_issue in ("", _SIGNED_OUT) else "unknown")
    if issue:
        steps.append(guidance)
        info.update(authIssue=issue, available=False, sessions=[])
        info.pop("limits", None)
        info.pop("limitAt", None)
        info["actions"] = [item for item in info["actions"] if item["id"] != "refresh_limits"]
        row("Claude Code", "unknown" if login == "unknown" else "fail", issue)
    else:
        row("Claude Code", "ok", "Cage 默认账号已登录，已核对实际派工入口。")
    if not info["available"]:
        info["detail"] = " ".join(r["detail"] for r in checks if r["status"] != "ok")

    presence = {"awake":"已唤醒", "asleep":"未唤醒"}.get(info["cageDesktop"], "运行状态未知")
    profile = info.get("desktopAccount")
    account = {"ready":"默认桌面账号就绪", "signed_out":"默认桌面账号未登录"}.get(profile, "桌面账号状态未知")
    row("Claude Desktop", "ok" if desktop == "awake" and profile == "ready" else "warn",
        f"{presence}，{account}。与 Code 分开登录。")
    if info.get("bridge") == "loaded":
        row("Desktop 消息桥", "ok", "插件已加载。仅手动配对时需要调用 swarm_join。")
    else:
        row("Desktop 消息桥", "warn", "仅已有桌面对话需要。请在 Cage 中检查 The Hivemind 插件。")
    if issue and login == "signed_out" and info.get("mounted") and profile == "ready":
        info["detail"] = "Claude Desktop 已登录。无人值守派工需要单独登录 Claude Code。"
    if steps:
        steps.append("回到 The Hivemind，点「测试连接」复查。")
    return info


async def configure(workspace: str, action: str) -> str:
    """The app must confirm each change with the user before calling this."""
    root = _workspace(workspace)
    if isinstance(action, str) and action.startswith("desktop_project_"):
        return await activate_desktop(workspace, action)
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
        self.completed_text = ""
        self.initialized = False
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
            self.initialized = True
            self.completed_text = ""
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

    def _remember_answer(self, frame, message):
        # The SDK can leave result.result empty even though it already emitted
        # the completed main message. Never assemble a reply from partial tokens,
        # an earlier narration, a tool's output or another agent.
        if (not self.initialized or self.result or frame.get("session_id") != self.session
                or message.get("role") != "assistant" or message.get("stop_reason") != "end_turn"):
            return
        content = message.get("content")
        if not isinstance(content, list) or not content or not all(
                isinstance(block, dict) and block.get("type") == "text" and isinstance(block.get("text"), str)
                for block in content):
            return
        text = "\n".join(block["text"] for block in content).strip()
        if 0 < len(text) <= 120000:
            self.completed_text = text

    @staticmethod
    def _closing_event(event):
        # Partial streaming can append bookkeeping after the full message.
        # Allow only empty closing markers and an unambiguous end_turn.
        if not isinstance(event, dict):
            return False
        if event.get("type") in ("content_block_stop", "message_stop"):
            return event.keys() <= {"type", "index"}
        delta = event.get("delta")
        return (event.get("type") == "message_delta" and event.keys() <= {"type", "delta", "usage"}
                and isinstance(delta, dict) and delta.keys() <= {"stop_reason", "stop_sequence"}
                and delta.get("stop_reason") == "end_turn" and delta.get("stop_sequence") is None)

    def feed(self, frame):
        if not isinstance(frame, dict) or frame.get("isReplay") or frame.get("is_replay"):
            return
        kind = frame.get("type")
        parent = _safe_id(frame.get("parent_tool_use_id"))
        # A child can report its own tools and lifecycle, never a main reply,
        # login error or quota. A malformed parent is not evidence of a root.
        if parent:
            if kind not in ("assistant", "user", "system"):
                return
        elif (frame.get("parent_tool_use_id") not in (None, "") or frame.get("isSidechain")
              or frame.get("is_sidechain")):
            return
        if self.completed_text and not parent and kind in ("assistant", "user", "stream_event"):
            if kind != "stream_event" or frame.get("error") or not self._closing_event(frame.get("event")):
                self.completed_text = ""
        # Older clients omit session_id on intermediate frames. An explicit
        # mismatch must never reach the display, model check or usage meter.
        if kind == "result":
            if self.result is not None:
                raise CageError("收到多个 Claude 终态，未自动处理。")
            if self.session and frame.get("session_id") != self.session:
                raise CageError("Claude 终态与会话不匹配。")
        elif (not parent and self.session and "session_id" in frame and frame["session_id"] != self.session
              and not (kind == "system" and frame.get("subtype") == "init")):
            return
        if kind in ("assistant", "user"):
            message = frame.get("message", {})
            if not isinstance(message, dict) or message.get("role", kind) != kind:
                return
        error = frame.get("error")
        if kind == "assistant":
            error = (error or message.get("error") or frame.get("is_error")
                     or message.get("is_error") or message.get("model") == "<synthetic>")
        if kind in ("assistant", "result") and (error or frame.get("isApiErrorMessage")):
            if parent:
                return
            # Only map typed identifiers. A synthetic assistant message may
            # contain private diagnostics even when its content is plain text.
            issue = {"authentication_failed": _SIGNED_OUT,
                     "billing_error": "Claude 账号计费受限，请在 Cage 核对可用额度。",
                     "rate_limit": "Claude 账号额度受限，请等额度恢复。",
                     "invalid_request": "Claude 未接受这次请求，请检查输入大小和所选模型。",
                     "server_error": "Claude 服务暂时不可用，本次未自动重发。",
                     "max_output_tokens": "Claude 回复达到输出限制，未作为完整成果。"}
            if not self.problem or error == "authentication_failed":
                self.problem = issue.get(error if isinstance(error, str) else "", "Claude 报告执行错误，本次未自动重发。")
            if kind == "assistant":
                return
        if kind == "system":
            self._system(frame, parent)
        elif kind == "stream_event":
            event = frame.get("event")
            if not isinstance(event, dict):
                return
            delta = event.get("delta")
            if event.get("type") == "message_start" and isinstance(event.get("message"), dict):
                self._assistant_usage(event["message"])
            if (event.get("type") == "content_block_delta" and isinstance(delta, dict)
                    and delta.get("type") == "text_delta"):
                if isinstance(delta.get("text"), str) and delta["text"]:
                    self.partial = True
                    self.emit({"type": "delta", "text": clean(delta["text"], 32000)})
        elif kind in ("assistant", "user"):
            if kind == "assistant" and not parent:
                self._assistant_usage(message)
                self._remember_answer(frame, message)
            content = message.get("content")
            for block in content if isinstance(content, list) else ():
                if not isinstance(block, dict):
                    continue
                if kind == "assistant" and block.get("type") == "tool_use":
                    self._tool(block, parent)
                elif (kind == "assistant" and block.get("type") == "text" and not self.partial
                      and not parent and isinstance(block.get("text"), str)):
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
            if kind == "assistant" and not parent:
                self.partial = False
        elif kind == "result":
            self.result = frame
            if _uuid(frame.get("session_id")):
                self.session = frame["session_id"]
            self._usage(frame)
        elif kind == "rate_limit_event" and isinstance(frame.get("rate_limit_info"), dict):
            info = frame["rate_limit_info"]
            if meters := _rate_event(info):
                self.limits.update(meters)
                self._usage()
            if info.get("status") == "rejected" and self.problem != _SIGNED_OUT:
                self.problem = "Claude 账号额度受限，本次未自动重试。"

    def answer(self, rc):
        out = self.result or {}
        text = out.get("result")
        if out.get("permission_denials"):
            raise CageError("Claude 所需操作超出当前权限，未自动授权。请核对已有改动。")
        if self.problem == _SIGNED_OUT:
            raise LoginRequired(self.problem)
        if self.problem:
            raise CageError(self.problem)
        if out.get("stop_reason") == "refusal":
            raise CageError("Claude 拒绝了本次请求，未当作已完成。")
        if out.get("stop_reason") == "max_tokens" or out.get("subtype") == "error_max_turns":
            raise CageError("Claude 达到输出或回合上限，未收到完整成果。")
        if rc != 0:
            raise CageError(f"Cage 内的 Claude Code 异常退出（{rc}），未确认完成。")
        if not out or not self.session:
            raise CageError("Claude 连接结束，未收到可核对的主会话终态。")
        if (out.get("subtype") != "success" or out.get("is_error") is not False
                or out.get("terminal_reason") not in (None, "completed")
                or out.get("stop_reason") not in (None, "end_turn", "stop_sequence") or out.get("errors")):
            raise CageError("Claude 未正常结束本轮执行，已保留其他步骤的成果。")
        if text is None or isinstance(text, str) and not text.strip():
            if (self.completed_text and out.get("terminal_reason") == "completed"
                    and out.get("stop_reason") == "end_turn"):
                self.emit({"type":"status", "text":"已从同轮完整答复恢复结果，未重复调用 Claude。"})
                return clean(self.completed_text, 120000).strip()
            raise CageError("Claude 结束回执中没有正文，也没有可核对的完整答复。")
        if not isinstance(text, str):
            raise CageError("Claude 返回的结果格式异常，未当作已完成。")
        return clean(text, 120000).strip()


async def _check_guest(root):
    for attempt in range(2):
        try:
            status = await _agent("status")
            _ready(status)
            if not _enrolled(root, status):
                raise CageError("该目录尚未与 Cage 共享。请先在设置中确认共享。")
            if issue := _account_issue(await _agent("claude-accounts.get")):
                raise LoginRequired(issue)
            if not await _mount_matches(root):
                raise CageError("无法确认 Debian 的共享路径。请在 Cage 工作台检查挂载，未启动推理。")
            return attempt > 0
        except _Transient:
            if attempt:
                raise
            await asyncio.sleep(.25)


async def _preflight(root):
    # Only share an *in-flight* read of the exact same mount. Never cache a
    # successful login or path, and never group any of the actual model calls.
    key = asyncio.get_running_loop(), root
    pending = _CHECKING.get(key)
    if not pending or pending[0].done():
        pending = _CHECKING[key] = [asyncio.create_task(_check_guest(root)), 0]
    pending[1] += 1
    try:
        return await asyncio.shield(pending[0])
    finally:
        pending[1] -= 1
        if not pending[1]:
            if _CHECKING.get(key) is pending:
                del _CHECKING[key]
            if not pending[0].done():
                pending[0].cancel()
                await asyncio.gather(pending[0], return_exceptions=True)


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

    async def run(self, prompt: str, *, images=()) -> str:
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
        self._turn = asyncio.create_task(self._execute(prompt, images))
        try:
            return await self._turn
        finally:
            _ACTIVE.discard(key)
            self._turn = None

    async def _execute(self, prompt, images=()):
        if await _preflight(self.root):
            self.emit({"type":"status", "text":"Cage 连接检查已自动恢复，未重复发送任务。"})

        try:
            proc = await asyncio.create_subprocess_exec(
                *_command(self.bee, self.session), cwd=self.root, stdin=asyncio.subprocess.PIPE,
                stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL, limit=_LIMIT)
        except OSError:
            raise CageError("无法启动专属 Claude Code 会话。") from None
        stream = _Stream(self.root, self.emit, self.session, self.bee.get("model") or "")
        try:
            content = prompt
            if images:
                content = [{"type":"image", "source":{"type":"base64", "media_type":item["mime"],
                                                       "data":item["data"]}} for item in images]
                content.append({"type":"text", "text":prompt})
            request = {"type": "user", "session_id": self.session, "parent_tool_use_id": None,
                       "message": {"role": "user", "content": content}}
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
