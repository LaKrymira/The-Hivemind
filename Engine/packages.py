"""Download one public Hivemind ZIP. No credentials, external URLs, extraction or execution."""
from __future__ import annotations

from collections.abc import Callable
from contextlib import closing, contextmanager
from dataclasses import dataclass
import hashlib
import http.client
from itertools import chain
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import struct
import threading
import time
import zipfile

from https_client import verified_context, github_connection
import winpaths


MAX_SIZE = 200 * 1024 * 1024
_CHUNK = 128 * 1024
_EDITIONS = ("macos-arm64", "win-x64", "win-x64-framework-dependent")
_VERSION = r"(?:0|[1-9][0-9]{0,5})(?:\.(?:0|[1-9][0-9]{0,5})){2}"
_NAME = re.compile(rf"The-Hivemind-({_VERSION})-({'|'.join(_EDITIONS)})\.zip")
_HEX = re.compile("[0-9a-fA-F]{64}")
_CDN = ("release-assets.githubusercontent.com", "objects.githubusercontent.com")
_LOCK = threading.Lock()
_ACTIVE = set()
_ERRORS = {
    "asset": "没有可验证的正式版安装包，请重新检查更新。",
    "directory": "下载目录不可用，请检查目录权限和链接。",
    "existing": "同名文件未通过校验，已保留原文件，请检查下载目录。",
    "busy": "同一安装包正在下载，请稍后重试。",
    "cancelled": "已取消下载。",
    "tls": "无法验证下载服务的证书，请检查系统时间和证书设置。",
    "network": "下载服务暂不可用，请检查网络后重试。",
    "redirect": "下载地址不符合发布站点限制，已停止下载。",
    "integrity": "安装包大小或 SHA-256 校验失败，请重新检查更新。",
    "zip": "安装包的 ZIP 完整性校验失败，请重新检查更新。",
    "save": "未能保存安装包，请检查磁盘空间和下载目录权限。",
}


class PackageError(Exception):
    def __init__(self, kind):
        self.kind = kind if kind in _ERRORS else "save"
        super().__init__(_ERRORS[self.kind])


def _require(ok, kind):
    if not ok:
        raise PackageError(kind)


def _check(cancel):
    if cancel is not None and cancel.is_set():
        raise PackageError("cancelled")


@dataclass(frozen=True)
class _Asset:
    name: str
    version: str
    size: int
    sha256: str


def _asset(value):
    # Settings and UI inputs are untrusted too. Freeze the validated fields before any I/O.
    _require(type(value) is dict and value.keys() == {"name", "size", "sha256"}, "asset")
    name, size, sha = value["name"], value["size"], value["sha256"]
    match = _NAME.fullmatch(name) if type(name) is str else None
    _require(match and type(size) is int and 1 <= size <= MAX_SIZE
             and type(sha) is str and _HEX.fullmatch(sha), "asset")
    return _Asset(name, match[1], size, sha.lower())


def select_asset(release: dict, version: str, edition: str) -> dict | None:
    """Reduce a stable release to one unambiguous upload. Never retain API-provided URLs."""
    if (type(release) is not dict or type(version) is not str or not re.fullmatch(_VERSION, version)
            or edition not in _EDITIONS or release.get("tag_name") != "v" + version
            or release.get("draft") is not False or release.get("prerelease") is not False
            or type(release.get("assets")) is not list):
        return None
    name = f"The-Hivemind-{version}-{edition}.zip"
    matches = [row for row in release["assets"] if type(row) is dict and row.get("name") == name]
    if len(matches) != 1 or matches[0].get("state") != "uploaded":
        return None
    digest = matches[0].get("digest")
    if type(digest) is not str or not digest.startswith("sha256:"):
        return None
    try:
        item = _asset(dict(name=name, size=matches[0].get("size"), sha256=digest[7:]))
    except PackageError:
        return None
    return dict(name=item.name, size=item.size, sha256=item.sha256)


def _redirect(location):
    _require(type(location) is str and 0 < len(location) <= 8192
             and all("!" <= c <= "~" for c in location) and "\\" not in location
             and "#" not in location and location.startswith("https://"), "redirect")
    # Keep the signed query opaque and out of URL parsers' process-wide caches.
    host, slash, path = location.removeprefix("https://").partition("/")
    # Exact authority also excludes userinfo, ports, lookalike subdomains and trailing dots.
    _require(host in _CDN and slash and path and not path.startswith(("/", "?"))
             and not {".", ".."}.intersection(path.partition("?")[0].split("/")), "redirect")
    return host, slash + path


def _chunks(item, cancel):
    """Retry stalls within this transfer only. Never keep or trust partial files on restart."""
    deadline = time.monotonic() + min(7200, 900 + item.size // 8192)
    offset = stalled = 0
    try:
        context = verified_context()
    except (OSError, ValueError):
        raise PackageError("tls") from None
    # Allow a small number of reconnects for a constrained link. Every
    # resumed response must cover exactly the missing suffix. One SHA-256
    # and ZIP check still cover the entire byte sequence before publication.
    for _ in range(min(32, 8 + item.size // (4 * 1024 * 1024))):
        _check(cancel)
        _require(time.monotonic() < deadline, "network")
        before = offset
        try:
            with closing(_response(item, cancel, context, deadline, offset)) as stream:
                for chunk in stream:
                    offset += len(chunk)
                    yield chunk
            return
        except PackageError:
            raise
        except ssl.SSLError:
            raise PackageError("tls") from None
        except (TimeoutError, ConnectionError, http.client.IncompleteRead):
            _check(cancel)
            stalled = stalled + 1 if before == offset else 0
            if stalled > 1 or offset >= item.size:
                break
        except Exception:
            _check(cancel)
            break
    raise PackageError("network") from None


def _response(item, cancel, context, deadline, offset):
    host = "github.com"
    path = f"/LaKrymira/The-Hivemind/releases/download/v{item.version}/{item.name}"
    headers = {"Accept": "application/octet-stream", "Accept-Encoding": "identity",
               "User-Agent": "The-Hivemind-Download", "Connection": "close"}
    expected_range = None
    if offset:
        headers["Range"] = f"bytes={offset}-"
        expected_range = f"bytes {offset}-{item.size-1}/{item.size}"
    for hop in range(2):
        _check(cancel)
        # stdlib TLS to the release host. No credentials, cookies or referer.
        with closing(github_connection(host, timeout=10, context=context)) as client:
            client.request("GET", path, headers=headers)
            with client.getresponse() as reply:
                _check(cancel)
                if reply.status in (301, 302, 303, 307, 308):
                    _require(hop == 0, "redirect")
                    host, path = _redirect(reply.getheader("Location"))
                    continue
                _require(reply.status == (206 if offset else 200), "network")
                length = reply.getheader("Content-Length")
                transfer = reply.getheader("Transfer-Encoding", "").lower()
                _require(reply.getheader("Content-Encoding", "identity").lower() == "identity"
                         and reply.getheader("Content-Range") == expected_range
                         and transfer in ("", "chunked")
                         and (length is None or (not transfer and length == str(item.size-offset))), "integrity")
                while True:
                    _check(cancel)
                    _require(time.monotonic() < deadline, "network")
                    chunk = reply.read1(_CHUNK)
                    _check(cancel)
                    if not chunk:
                        if length is not None and offset < item.size:
                            raise ConnectionResetError
                        return
                    offset += len(chunk)
                    yield chunk


def _zip(stream, size, cancel):
    """Bound the central directory before ZipFile allocates entries. Check CRC without extraction."""
    try:
        stream.seek(0)
        _require(stream.read(4) == b"PK\x03\x04", "zip")
        stream.seek(max(0, size - 65557))
        tail = stream.read(65557)
        end = tail.rfind(b"PK\x05\x06")
        _require(end >= 0 and len(tail) - end >= 22, "zip")
        disk, base, count, total, length, offset, comment = struct.unpack_from("<4H2IH", tail, end + 4)
        _require(disk == base == 0 and 0 < count == total <= 8192 and length <= 8 * 1024 * 1024
                 and len(tail) - end == 22 + comment and offset + length == size - 22 - comment, "zip")
        with zipfile.ZipFile(stream) as archive:
            entries = archive.infolist()
            _require(len(entries) == count and 0 < sum(i.file_size for i in entries) <= 1024**3, "zip")
            for member in entries:
                _check(cancel)
                name = member.filename.removesuffix("/")
                _require(member.orig_filename == member.filename and winpaths.relative_ok(name)
                         and all(name.split("/")) and not member.flag_bits & 1
                         and member.compress_type in (zipfile.ZIP_DEFLATED, zipfile.ZIP_STORED)
                         and stat.S_IFMT(member.external_attr >> 16) in (0, stat.S_IFREG, stat.S_IFDIR), "zip")
                with archive.open(member) as source:
                    while source.read(_CHUNK):
                        _check(cancel)
    except PackageError:
        raise
    except Exception:
        raise PackageError("zip") from None


def _stamp(info, size):
    _require(stat.S_ISREG(info.st_mode) and not winpaths.is_reparse(info) and info.st_nlink == 1
             and winpaths.owner_ok(info) and info.st_size == size
             and (winpaths.WINDOWS or not info.st_mode & 0o7022), "existing")
    return info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns


def _verify(stream, item, cancel):
    stamp = _stamp(os.fstat(stream.fileno()), item.size)
    stream.seek(0)
    digest = hashlib.sha256()
    count = 0
    while chunk := stream.read(_CHUNK):
        _check(cancel)
        count += len(chunk)
        _require(count <= item.size, "integrity")
        digest.update(chunk)
    _require(count == item.size and digest.hexdigest() == item.sha256, "integrity")
    _zip(stream, item.size, cancel)
    _check(cancel)
    _require(_stamp(os.fstat(stream.fileno()), item.size) == stamp, "integrity")
    return stamp


@dataclass(frozen=True)
class _Folder:
    path: Path
    identity: os.stat_result
    fd: int | None

    def entry(self, name):
        return self.path / name if self.fd is None else name

    def stat(self, name):
        return os.lstat(self.entry(name), dir_fd=self.fd)

    def check(self):
        _require(not any(winpaths.is_link_like(p) for p in reversed(self.path.parents)), "directory")
        info = os.lstat(self.path)
        _require(os.path.samestat(self.identity, info) and not winpaths.is_reparse(info)
                 and winpaths.owner_ok(info) and (winpaths.WINDOWS or not info.st_mode & 0o022),
                 "directory")


@contextmanager
def _folder(directory, create):
    path = Path(directory)
    _require(path.is_absolute() and path != path.parent and ".." not in path.parts
             and (os.name != "nt" or winpaths.local_absolute(str(path))), "directory")
    for parent in reversed(path.parents):
        _require(not winpaths.is_link_like(parent), "directory")
    if create and not winpaths.is_link_like(path):
        path.mkdir(mode=0o700, exist_ok=True)
    info = os.lstat(path)
    _require(stat.S_ISDIR(info.st_mode) and not winpaths.is_reparse(info), "directory")
    fd = None
    try:
        if not winpaths.WINDOWS:
            fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW)
            _require(os.path.samestat(info, os.fstat(fd)), "directory")
        folder = _Folder(path, info, fd)
        folder.check()
        yield folder
    finally:
        if fd is not None:
            os.close(fd)


def _verify_file(folder, name, info, item, cancel):
    stamp = _stamp(info, item.size)
    path = folder.entry(name)
    fd = (winpaths.open_regular(path) if folder.fd is None else
          os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=folder.fd))
    with os.fdopen(fd, "rb") as stream:
        _require(_stamp(os.fstat(fd), item.size) == stamp
                 and _verify(stream, item, cancel) == stamp, "integrity")
    folder.check()
    _require(_stamp(folder.stat(name), item.size) == stamp, "integrity")
    return stamp


def _existing(folder, item, cancel):
    try:
        info = folder.stat(item.name)
    except FileNotFoundError:
        return None
    try:
        return _verify_file(folder, item.name, info, item, cancel)
    except Exception:
        _check(cancel)
        raise PackageError("existing") from None


def verified(asset: dict, directory: Path) -> bool:
    """Read-only revalidation for revealing a previously downloaded, unmodified package."""
    try:
        item = _asset(asset)
        with _folder(directory, False) as folder:
            return _existing(folder, item, None) is not None
    except Exception:
        return False


def _receive(stream, chunks, item, cancel, progress):
    digest = hashlib.sha256()
    count = reported = 0
    last = time.monotonic()
    for data in chunks:
        count += len(data)
        _require(count <= item.size, "integrity")
        stream.write(data)
        digest.update(data)
        now = time.monotonic()
        if count - reported >= _CHUNK or count == item.size or now - last >= 1:
            progress(count)
            reported, last = count, now
        _check(cancel)
    _require(count == item.size and digest.hexdigest() == item.sha256, "integrity")
    stream.flush()
    os.fsync(stream.fileno())


def _save(folder, chunks, item, cancel, progress):
    tmp = ".hive-" + secrets.token_hex(12) + ".part"
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    fd = os.open(folder.entry(tmp), flags, 0o600, dir_fd=folder.fd)
    identity = None
    try:
        with os.fdopen(fd, "wb") as stream:
            identity = os.fstat(fd)
            _receive(stream, chunks, item, cancel, progress)
        # On Windows the last-write time can settle only after closing the writer.
        folder.check()
        info = folder.stat(tmp)
        _require(os.path.samestat(info, identity), "integrity")
        stamp = _verify_file(folder, tmp, info, item, cancel)
        _check(cancel)
        try:
            # Both operations fail if another process has already claimed the name.
            if os.name == "nt":
                os.rename(folder.entry(tmp), folder.entry(item.name))
            else:
                os.link(folder.entry(tmp), folder.entry(item.name), src_dir_fd=folder.fd,
                        dst_dir_fd=folder.fd, follow_symlinks=False)
        except FileExistsError:
            _require(_existing(folder, item, cancel), "existing")
            return
    finally:
        try:
            if identity is not None and os.path.samestat(folder.stat(tmp), identity):
                os.unlink(folder.entry(tmp), dir_fd=folder.fd)
        except FileNotFoundError:
            pass
    folder.check()
    _require(_stamp(folder.stat(item.name), item.size) == stamp, "integrity")


def _fetch(folder, item, cancel, progress):
    cached = _existing(folder, item, cancel)
    if cached is not None:
        progress(item.size)
        _check(cancel)
        folder.check()
        _require(_stamp(folder.stat(item.name), item.size) == cached, "existing")
        return
    # DNS and the first read can block even if the foreground session has been
    # cancelled. There is nothing on disk to clean up during this phase.
    with closing(_chunks(item, cancel)) as chunks:
        first = next(chunks, None)
        _check(cancel)
        _require(first and len(first) <= item.size, "integrity")
        folder.check()
        _save(folder, chain((first,), chunks), item, cancel, progress)


def download(asset: dict, directory: Path, cancel: threading.Event,
             progress: Callable[[int], None]) -> Path:
    """Synchronous worker entry. Report cumulative bytes and only return a verified ZIP path."""
    try:
        item = _asset(asset)
        _check(cancel)
        with _folder(directory, True) as folder:
            key = (folder.identity.st_dev, folder.identity.st_ino, item.name)
            with _LOCK:
                _require(key not in _ACTIVE, "busy")
                _ACTIVE.add(key)
            try:
                _fetch(folder, item, cancel, progress)
                return folder.path / item.name
            finally:
                with _LOCK:
                    _ACTIVE.discard(key)
    except PackageError:
        raise
    except Exception:
        raise PackageError("save") from None
