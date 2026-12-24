"""Read the public stable release on desktop lifecycle events, never from agent prompts."""
from __future__ import annotations

import asyncio
from contextlib import closing
import http.client
import json
import re
import ssl
import stat
import threading

from common import atomic, stamp
from https_client import verified_context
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
    # Deliberately independent of gh, keychains, agent environments, proxies,
    # cookies, project paths and the release's HTML, assets or download URLs.
    headers = {"Accept": "application/vnd.github+json", "User-Agent": "The-Hivemind-Update-Check",
               "X-GitHub-Api-Version": "2026-03-10", "Connection": "close"}
    if _etag(etag):
        headers["If-None-Match"] = etag
    with closing(http.client.HTTPSConnection(HOST, timeout=7, context=verified_context())) as client:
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
    return latest, token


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
    """Account-independent, per-installation state. No periodic timers or file watches."""

    def __init__(self, directory, changed, reader=None):
        self.path = directory / "updates.json"
        self.changed = changed
        self.reader = reader
        self.current = ""
        self.automatic = True
        self.latest = self.etag = self.error = ""
        self.checked_at = self.attempt = self.retry_at = 0
        self.task = None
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
        error = data.get("error")
        if isinstance(error, str) and error in _ERRORS and self.attempt:
            self.error = error

    def _save(self):
        try:
            if is_link_like(self.path):
                return False
            atomic(self.path, dict(automatic=self.automatic, latest=self.latest, etag=self.etag,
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
                    detail=_ERRORS.get(self.error, "") if status == "error" else "")

    def set_automatic(self, enabled):
        if type(enabled) is not bool or not self.current or self.closed:
            raise ValueError("更新设置无效。")
        before, self.automatic = self.automatic, enabled
        if self.error == "save":
            self.error = ""
        if not self._save():
            self.automatic = before
            self.error = "save"
        if (not self.automatic or self.error == "save") and self.task and not self.manual:
            # Ignore a late callback even if a reader ignores cancellation.
            self.task.cancel()
            self.task = None
        self.changed(self.public)
        return self.automatic and self.error != "save"

    def request(self, *, manual=False):
        if not self.current or self.closed or self.task:
            return
        if not self.reader:
            if manual:
                self.error = "disabled"
                self.changed(self.public)
            return
        now = stamp()
        if now < self.retry_at <= now + DAY:
            if manual:
                self.error = "limited"
                self.changed(self.public)
            return
        if not manual:
            if not self.automatic or self.error == "save":
                return
            base, delay = (self.attempt, RETRY) if self.error else (self.checked_at, DAY)
            if base and 0 <= now - base < delay:
                return
        self.manual = manual
        self.task = asyncio.create_task(self._run())
        self.changed(self.public)

    async def _run(self):
        try:
            latest, etag = await self.reader(self.etag)
            if latest is None and self.latest and self.etag:
                latest = self.latest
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
        # An unavailable cache must never interfere with the workspace.
        self._save()
        self.changed(self.public)

    async def close(self):
        self.closed = True
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
            self.task = None
