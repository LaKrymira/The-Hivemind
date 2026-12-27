"""Read the public stable release on desktop events or a foreground deadline."""
from __future__ import annotations

import asyncio
from contextlib import closing
import json
import re
import ssl
import stat
import threading

from common import atomic, stamp, check
from downloads import Downloads, edition, saved_asset
from packages import select_asset
from https_client import verified_context, github_connection
from winpaths import is_link_like


HOST = "api.github.com"
ENDPOINT = "/repos/LaKrymira/The-Hivemind/releases/latest"
DAY = 24 * 60 * 60_000
RETRY = 30 * 60_000
MAX_REPLY = 256 * 1024
CACHE_LIMIT = 4096
_VERSION = re.compile(r"v?(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})\.(0|[1-9][0-9]{0,5})")
_ETAG = re.compile(r'(?:W/)?"[A-Za-z0-9._:-]{1,128}"')
_ERRORS = {
    "offline": "无法连接 GitHub，请检查网络后重试。",
    "tls": "无法验证 GitHub 证书，请检查系统时间和证书设置。",
    "limited": "GitHub 暂时限制了请求，请稍后再试。",
    "invalid": "GitHub 没有返回可识别的正式版本。",
    "missing": "GitHub 上暂时找不到正式发布的版本。",
    "service": "GitHub 更新服务暂不可用，请稍后重试。",
    "disabled": "此环境已禁用联网检查。",
    "save": "未能保存更新设置，请检查本机数据目录权限。",
}


class UpdateError(Exception):
    def __init__(self, kind, retry_at=0):
        self.kind = kind
        self.retry_at = retry_at
        super().__init__(_ERRORS[kind])


def normalized(tag):
    match = _VERSION.fullmatch(tag) if isinstance(tag, str) else None
    return ".".join(match.groups()) if match else ""


def compare(current, latest):
    # Compare numeric components, so 1.10.0 is newer than 1.9.9.
    a, b = (tuple(map(int, v.split("."))) for v in (current, latest))
    return "available" if a < b else "ahead" if a > b else "current"


def _etag(value):
    return value if isinstance(value, str) and _ETAG.fullmatch(value) else ""


def _retry_time(response):
    now = stamp()
    delay = response.getheader("Retry-After", "")
    reset = response.getheader("X-RateLimit-Reset", "")
    if re.fullmatch(r"[0-9]{1,8}", delay):
        seconds = int(delay)
    elif re.fullmatch(r"[0-9]{1,12}", reset):
        seconds = int(reset) - now // 1000
    else:
        seconds = 60
    return now + min(DAY, max(60_000, seconds * 1000))


def _download(etag):
    # Deliberately independent of gh, keychains, agent environments,
    # cookies, project paths and any HTML or download URLs in the release.
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "The-Hivemind-Update-Check",
               "X-GitHub-Api-Version": "2026-03-10", "Connection": "close"}
    if _etag(etag):
        headers["If-None-Match"] = etag
    with closing(github_connection(HOST, timeout=8, context=verified_context())) as client:
        client.request("GET", ENDPOINT, headers=headers)
        with client.getresponse() as reply:
            if reply.status == 304 and "If-None-Match" in headers:
                return None, etag
            if reply.status in (403, 429):
                raise UpdateError("limited", _retry_time(reply))
            if reply.status == 404:
                raise UpdateError("missing")
            if reply.status != 200:
                raise UpdateError("service")
            if reply.length is not None and reply.length > MAX_REPLY:
                raise UpdateError("invalid")
            raw = reply.read(MAX_REPLY + 1)
            token = _etag(reply.getheader("ETag"))
    if len(raw) > MAX_REPLY:
        raise UpdateError("invalid")
    try:
        data = json.loads(raw.decode("utf8"))
    except (ValueError, RecursionError):
        raise UpdateError("invalid") from None
    if not isinstance(data, dict) or data.get("draft") is not False or data.get("prerelease") is not False:
        raise UpdateError("invalid")
    latest = normalized(data.get("tag_name"))
    if not latest:
        raise UpdateError("invalid")
    asset = select_asset(data, latest, edition())
    return (latest, token, asset) if asset else (latest, token)


async def read_github(etag):
    # A stalled DNS resolver must not block the event loop or application exit.
    # One bounded daemon worker, launched only when a check is actually due.
    loop = asyncio.get_running_loop()
    result = loop.create_future()

    def deliver(value):
        if result.done():
            return
        if isinstance(value, UpdateError):
            result.set_exception(value)
        else:
            result.set_result(value)

    def fetch():
        try:
            value = _download(etag)
        except UpdateError as exc:
            value = exc
        except ssl.SSLError:
            value = UpdateError("tls")
        except Exception:
            value = UpdateError("offline")
        try:
            loop.call_soon_threadsafe(deliver, value)
        except RuntimeError:
            pass  # The host exited while a request was in transit.

    threading.Thread(target=fetch, name="GitHub release", daemon=True).start()
    try:
        return await asyncio.wait_for(result, timeout=12)
    except asyncio.TimeoutError:
        raise UpdateError("offline") from None


class ReleaseUpdates:
    """Per-installation state with at most one foreground deadline, independent of accounts."""

    def __init__(self, directory, changed, reader=None):
        self.path = directory / "updates.json"
        self.packages = Downloads(directory, lambda: self.changed(self.public))
        self.changed = changed
        self.reader = reader
        self.current = ""
        self.automatic = True
        self.latest = self.etag = self.error = ""
        self.checked_at = self.attempt = self.retry_at = 0
        self.task = None
        self._deadline = None
        self._foreground = True
        self.closed = self.manual = False

    def start(self, version, offline=False):
        if self.closed or self.current or not normalized(version):
            return False
        self.current = normalized(version)
        if offline:
            self.reader = None
        self._restore()
        return True

    def _restore(self):
        try:
            if is_link_like(self.path):
                raise ValueError
            info = self.path.stat()
            if not stat.S_ISREG(info.st_mode) or info.st_size > CACHE_LIMIT:
                raise ValueError
            with self.path.open("rb") as stream:
                data = json.loads(stream.read(CACHE_LIMIT + 1).decode("utf8"))
            if not isinstance(data, dict) or type(data.get("automatic")) is not bool:
                raise ValueError
        except FileNotFoundError:
            return
        except (ValueError, OSError, RecursionError):
            # Preserve privacy on an unreadable setting, never assume consent.
            self.automatic = False
            self.error = "save"
            return
        self.automatic = data["automatic"]
        self.packages.automatic = self.automatic and data.get("autoDownload") is True
        now = stamp()

        def timestamp(key, limit=now):
            raw = data.get(key)
            return raw if type(raw) is int and 0 < raw <= limit else 0

        self.attempt = timestamp("lastAttempt")
        self.retry_at = timestamp("retryAt", now + DAY)
        latest, checked = normalized(data.get("latest")), timestamp("checkedAt")
        if latest and checked:
            self.latest, self.checked_at = latest, checked
            self.etag = _etag(data.get("etag"))
            available = compare(self.current, latest) == "available"
            asset = saved_asset(data.get("asset"), latest) if available else None
            self.packages.select(asset, available)
            if available and data.get("edition") != edition():
                # A cached tag from another host edition lacks the matching ZIP.
                self.etag = ""
        error = data.get("error")
        if isinstance(error, str) and error in _ERRORS and self.attempt:
            self.error = error

    def _save(self):
        try:
            if is_link_like(self.path):
                return False
            atomic(self.path, dict(automatic=self.automatic, latest=self.latest, etag=self.etag,
                                   autoDownload=self.packages.automatic, edition=edition(),
                                   asset=self.packages.asset,
                                   checkedAt=self.checked_at, lastAttempt=self.attempt,
                                   retryAt=self.retry_at, error=self.error))
            return True
        except (ValueError, OSError):
            return False

    @property
    def public(self):
        state = compare(self.current, self.latest) if self.current and self.latest else "idle"
        status = "checking" if self.task else "error" if self.error else state
        return dict(current=self.current, latest=self.latest, checkedAt=self.checked_at,
                    automatic=self.automatic, available=state == "available", status=status,
                    download=self.packages.public,
                    detail=_ERRORS.get(self.error, "") if status == "error" else "")

    def set_automatic(self, enabled):
        if type(enabled) is not bool or not self.current or self.closed:
            raise ValueError("更新设置无效。")
        before, self.automatic = self.automatic, enabled
        auto_download = self.packages.automatic
        if not enabled:
            self.packages.automatic = False
        if self.error == "save":
            self.error = ""
        if not self._save():
            self.automatic = before
            self.packages.automatic = auto_download
            self.error = "save"
        if not self.automatic or self.error == "save":
            self.packages.cancel(automatic_only=True)
            self._cancel_deadline()
            if self.task and not self.manual:
                # Ignore a late callback even if a reader ignores cancellation.
                self.task.cancel()
                self.task = None
        self.changed(self.public)
        return self.automatic and self.error != "save"

    def set_auto_download(self, enabled):
        check(type(enabled) is bool and self.current and not self.closed and
              (not enabled or self.automatic and self.reader), "请先开启自动检查更新。")
        before = self.packages.automatic
        self.packages.automatic = enabled
        if not self._save():
            self.packages.automatic = before
            self.changed(self.public)
            raise ValueError(_ERRORS["save"])
        if not enabled:
            self.packages.cancel(automatic_only=True)
        self.changed(self.public)
        if enabled and self.packages.asset and self._automatic_allowed() and not self.error:
            self.packages.request(automatic=True)

    def download(self, reveal=None):
        check(not self.closed and self.current and self.reader and not self.task and
              self.latest and compare(self.current, self.latest) == "available",
              "当前没有可下载的更新，请先检查版本。")
        self.packages.request(reveal=reveal)

    def set_foreground(self, active):
        self._foreground = active
        if active:
            self.request()
            if (not self.task and self._automatic_allowed() and not self.error
                    and self.packages.status == "ready" and self.packages.automatic):
                self.packages.request(automatic=True)
        else:
            # Let a request already on the wire populate the cache. Its result
            # cannot arm another deadline while the window is in the background.
            self._cancel_deadline()

    def _cancel_deadline(self):
        if self._deadline:
            self._deadline.cancel()
            self._deadline = None

    def _due(self, now, *, unattended=False):
        due = self.retry_at if now < self.retry_at <= now + DAY else 0
        if 0 < self.checked_at <= now:
            due = max(due, self.checked_at + DAY)
        if self.error and 0 < self.attempt <= now:
            # A foreground event can retry after the original cooldown. Never
            # turn an offline window into a half-hourly network poller.
            due = max(due, self.attempt + (DAY if unattended else RETRY))
        return due

    def _automatic_allowed(self):
        return (self._foreground and self.automatic and self.error != "save"
                and self.current and self.reader and not self.closed)

    def _schedule(self, now):
        if self._deadline or self.task or not self._automatic_allowed():
            return
        delay = self._due(now, unattended=True) - now
        if delay > 0:
            self._deadline = asyncio.get_running_loop().call_later(delay / 1000, self._on_due)

    def _on_due(self):
        self._deadline = None
        # A monotonic timer may be early after a wall-clock adjustment.
        now = stamp()
        if self._due(now, unattended=True) > now:
            self._schedule(now)
        else:
            self.request()

    def request(self, *, manual=False):
        if not self.current or self.closed or self.task:
            return
        if not self.reader:
            if manual:
                self.error = "disabled"
                self.changed(self.public)
            return
        now = stamp()
        if manual and now < self.retry_at <= now + DAY:
            self.error = "limited"
            self.changed(self.public)
            return
        if not manual:
            if not self._automatic_allowed():
                return
            if self._due(now) > now:
                self._schedule(now)
                return
        self._cancel_deadline()
        self.manual = manual
        self.task = asyncio.create_task(self._run())
        self.changed(self.public)

    async def _run(self):
        try:
            result = await self.reader(self.etag)
            latest, etag = result[:2]
            asset = saved_asset(result[2], normalized(latest)) if len(result) == 3 else None
            if latest is None and self.latest and self.etag:
                latest, asset = self.latest, self.packages.asset
            if not normalized(latest):
                raise UpdateError("invalid")
            error, retry_at = "", 0
        except UpdateError as exc:
            error, retry_at = exc.kind, exc.retry_at
        except Exception:
            error, retry_at = "offline", 0
        if self.closed or self.task is not asyncio.current_task():
            return
        self.task = None
        self.attempt = stamp()
        self.error, self.retry_at = error, retry_at
        if not error:
            self.latest, self.etag = normalized(latest), _etag(etag)
            self.checked_at = self.attempt
            self.packages.select(asset, compare(self.current, self.latest) == "available")
        # An unavailable cache must never interfere with the workspace.
        self._save()
        self._schedule(self.attempt)
        self.changed(self.public)
        if not error and self.packages.asset and self._automatic_allowed():
            self.packages.request(automatic=True)

    async def close(self):
        self.closed = True
        self._cancel_deadline()
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
        await self.packages.close()
