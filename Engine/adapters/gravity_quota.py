"""One-shot, read-only account quota from Google's signed Antigravity CLI."""
from __future__ import annotations

import asyncio
from contextlib import suppress
from copy import deepcopy
from dataclasses import dataclass
from datetime import datetime
import json
import os
from pathlib import Path
import re
import signal
import time


SOURCE = "Antigravity CLI · agy usage --json"
NATIVE = "可在 Antigravity → Settings → Models & Usage 查看。"
TIMEOUT = 30
MAX_BYTES = 256 * 1024
SIGNING = ('=anchor apple generic and certificate leaf[subject.OU] = "EQHXZ8M8AV" '
           'and (identifier "cli" or identifier "agy")')
PERIODS = {"5h": "5 小时", "weekly": "每周", "daily": "每日", "monthly": "每月"}


def _unavailable(reason):
    # Preserve an earlier, timestamped snapshot in the engine on transient errors.
    return dict(quotaSource=SOURCE, quotaDetail=reason + NATIVE)


def _parse(raw, now_ms):
    """Only project model-group names, explicit fractions and applicable resets."""
    obj = json.loads(raw)
    if not isinstance(obj, dict):
        raise ValueError
    if obj.get("status") == "error":
        return _unavailable("查询失败，请检查 Antigravity CLI 的登录和网络。")
    command = obj.get("command")
    data = command.get("data") if isinstance(command, dict) else obj
    groups = data.get("groups") if isinstance(data, dict) else None
    if not isinstance(groups, list):
        raise ValueError
    rows = []
    for group in groups:
        if not isinstance(group, dict) or not isinstance(group.get("buckets"), list):
            continue
        name = group.get("name")
        if not isinstance(name, str) or not re.fullmatch(r"[\w .()&+/-]{1,48}", name):
            continue
        title = re.sub(r" models$", "", name.strip(), flags=re.I).replace(" and ", " / ")
        if not title:
            continue
        for bucket in group["buckets"]:
            if not isinstance(bucket, dict):
                continue
            period = bucket.get("window")
            fraction = bucket.get("remaining_fraction")
            if not isinstance(period, str) or period not in PERIODS:
                continue
            if type(fraction) not in (float, int) or not 0 <= fraction <= 1:
                continue  # A remaining count alone cannot be converted to a percentage.
            row = dict(name=title + " · " + PERIODS[period], percent=round(100 * (1 - fraction), 2))
            reset = bucket.get("reset_time")
            if reset is not None:
                if not isinstance(reset, str):
                    continue
                try:
                    when = datetime.fromisoformat(reset)
                    if when.tzinfo is None or when.timestamp() * 1000 <= now_ms:
                        continue
                    row["reset"] = int(when.timestamp())
                except (ValueError, OSError, OverflowError):
                    continue
            rows.append(row)
    if not rows:
        return _unavailable("当前账号未返回有效的模型额度百分比。")
    detail = "当前 Antigravity CLI 账号的模型额度。"
    if any("reset" not in row for row in rows):
        detail += "部分额度未提供重置时间。"
    return dict(quotaSource=SOURCE, quotaDetail=detail, quotaAt=now_ms, limits=rows)


def _candidates(home):
    # Finder launches have no user shell PATH. Never resolve agy from a project.
    for base in (Path("/Applications"), home / "Applications"):
        for app in ("Gemini.app", "Antigravity.app"):
            yield base / app / "Contents/Helpers/agy"
    yield home / ".local/bin/agy"
    yield Path("/opt/homebrew/bin/agy")
    yield Path("/usr/local/bin/agy")


async def _run(home, *args):
    proc = await asyncio.create_subprocess_exec(
        *args, cwd=home, start_new_session=True, stdin=asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL,
        env={"HOME": str(home), "LANG": "en_US.UTF-8", "PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})
    try:
        try:
            await proc.stdout.readexactly(MAX_BYTES + 1)
        except asyncio.IncompleteReadError as eof:
            return await proc.wait(), eof.partial
        raise ValueError("oversize CLI result")
    except BaseException:
        # Cancellation, timeout and excessive output must not leave a CLI running.
        try:
            os.killpg(proc.pid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError):
            # Darwin can return EPERM while the last group member is exiting.
            with suppress(ProcessLookupError, PermissionError):
                proc.kill()
        await proc.communicate()
        raise


async def _query(home):
    issue = "未找到 Antigravity CLI 1.5.22 或更新版本。"
    try:
        async with asyncio.timeout(TIMEOUT):
            for path in _candidates(home):
                if not path.is_file() or not os.access(path, os.X_OK):
                    continue
                binary = path.resolve(strict=True)
                code, _ = await _run(home, "/usr/bin/codesign", "--verify", "--strict", "-R", SIGNING, binary)
                if code:
                    issue = "无法验证 Antigravity CLI 的 Google 签名。"
                    continue
                # Older CLIs do not define 'usage' as a noninteractive command.
                code, version = await _run(home, binary, "--version")
                match = re.fullmatch(rb"v?(\d{1,4})\.(\d{1,4})\.(\d{1,4})", version.strip())
                if code or not match or tuple(map(int, match.groups())) < (1, 5, 22):
                    issue = "需要 Antigravity CLI 1.5.22 或更新版本。"
                    continue
                code, raw = await _run(home, binary, "usage", "--json")
                if code:
                    return _unavailable("查询失败，请检查 Antigravity CLI 的登录和网络。")
                return _parse(raw, int(time.time() * 1000))
    except TimeoutError:
        issue = "查询 Antigravity 额度超时。"
    except OSError:
        issue = "无法运行本机 Antigravity CLI。"
    except (ValueError, RecursionError):
        issue = "无法识别 Antigravity CLI 返回的额度。"
    return _unavailable(issue)


@dataclass
class _Pending:
    task: asyncio.Task
    readers: int = 0


_active = {}


async def account_usage(home: Path) -> dict:
    """Concurrent refresh events share one request. No timers or background retries."""
    key = asyncio.get_running_loop(), home
    pending = _active.get(key)
    if not pending or pending.task.done():
        pending = _active[key] = _Pending(asyncio.create_task(_query(home)))
    pending.readers += 1
    try:
        return deepcopy(await asyncio.shield(pending.task))
    finally:
        pending.readers -= 1
        if not pending.readers:
            if _active.get(key) is pending:
                del _active[key]
            if not pending.task.done():
                pending.task.cancel()
                await asyncio.gather(pending.task, return_exceptions=True)
