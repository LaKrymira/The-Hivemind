"""Bounded text proposals. Only publish() may write, after the caller's final review."""
from contextlib import contextmanager
from dataclasses import dataclass
from functools import wraps
import hashlib
import json
import os
from pathlib import Path
import re
import secrets
import stat
from threading import RLock
import unicodedata

from common import clean
import project
import winpaths


MAX_FILES, MAX_EDITS, MAX_EVIDENCE = 16, 64, 18_000
MAX_BYTES = 1 << 20
_BINARY = re.compile(r"[\x00-\x08\x0b\x0e-\x1f\x7f-\x9f]")
DRIFT = "项目文件或目录已变化，请重新提交并终审。"
UNSAFE = "项目路径不能包含链接、目录联接、重解析点或别名。"
DENIED = "无法安全读写候选文件，请检查项目路径和权限。"


class ChangeSetError(ValueError):
    """Messages may be shown to members. Never include project text or OS exception details."""


def _require(condition, reason):
    if not condition:
        raise ChangeSetError(reason)


def _guard(method):
    @wraps(method)
    def guarded(self, *args, **kwargs):
        with self._lock:
            try:
                return method(self, *args, **kwargs)
            except (OSError, RuntimeError, UnicodeError):
                raise ChangeSetError(DENIED) from None
    return guarded


def _json(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def _hash(data):
    return hashlib.sha256(data).hexdigest()


def _key(name):
    # Treat aliases conservatively even on a case-sensitive host. Preserve the literal
    # spelling in the evidence, reads and writes, including decomposed NTFS filenames.
    return unicodedata.normalize("NFC", name).upper().casefold()


def _validate_path(name, files):
    _require(project.allowed(name, windows=True) and project.allowed(_key(name), windows=True)
             and all(name.split("/")) and not any(unicodedata.bidirectional(c) in
             ("RLO", "LRO", "RLE", "LRE", "PDF", "RLI", "LRI", "FSI", "PDI") for c in name),
             "候选文件需要安全的项目相对路径，请排除敏感文件、保留名和模糊路径。")
    parts = name.split("/")
    for other in files:
        if name == other:
            continue
        for left, right in zip(parts, other.split("/")):
            if _key(left) != _key(right):
                break
            _require(left == right, "候选路径存在大小写或 Unicode 别名。")
        else:
            raise ChangeSetError("候选路径不能同时用作文件和目录。")


def _text(value):
    _require(type(value) is str and len(value) <= MAX_EVIDENCE and not _BINARY.search(value),
             "改动必须是长度受限的 UTF-8 文本，不能含空字符或二进制控制码。")
    value.encode("utf8")  # Reject unpaired surrogates even in a non-matching before.
    _require("[已隐藏]" not in value and clean(value, MAX_EVIDENCE) == value,
             "候选改动包含敏感内容或脱敏占位符，无法逐字终审。")
    return value


def _edit(data, before, after):
    result = after.encode("utf8")
    if before is None:
        _require(data is None, "新建文件已存在，不能覆盖。")
    else:
        _require(data is not None, "替换目标不存在，新建文件请将 before 设为 null。")
        _require(before or data == b"", "只有空文件可用空字符串作为待替换原文。")
        original = before.encode("utf8")
        index = data.find(original)
        _require(index >= 0 and data.find(original, index + 1) < 0,
                 "原文必须逐字匹配且只出现一次，请核对换行并提供唯一片段。")
        _require(before != after, "替换前后的内容不能相同。")
        result = data.replace(original, result, 1)
    _require(len(result) <= MAX_BYTES, "候选文件不能超过 1 MiB。")
    return result


def _identity(info):
    # Windows infers execute bits from a path's suffix. A descriptor and a .tmp
    # name for exactly the same file need not report those bits.
    mode = info.st_mode & ~0o111 if os.name == "nt" else info.st_mode
    return info.st_dev, info.st_ino, mode, info.st_uid, info.st_gid


def _folder(info):
    _require(stat.S_ISDIR(info.st_mode) and not winpaths.is_reparse(info), UNSAFE)
    return _identity(info)


def _root_id(root):
    _require(root.is_absolute() and root.parent != root and "\x00" not in str(root), UNSAFE)
    if os.name == "nt":
        _require(winpaths.local_absolute(str(root))
                 and not any(winpaths.is_link_like(p) for p in reversed(root.parents)), UNSAFE)
    _require(root.resolve(strict=True) == root, UNSAFE)
    return _folder(os.lstat(root))


def _writable(path, fd):
    if fd is None:
        _require(os.access(path, os.W_OK), DENIED)
    else:
        _require(os.fstat(fd).st_mode & 0o222 and os.access(".", os.W_OK | os.X_OK, dir_fd=fd),
                 "目标目录不可写，请检查项目权限。")


@dataclass(frozen=True, repr=False)
class _Image:
    stamp: tuple
    data: bytes

    @property
    def mode(self):
        return stat.S_IMODE(self.stamp[2])


@dataclass(frozen=True, repr=False)
class _Candidate:
    author: str
    original: _Image | None
    data: bytes


def _stamp(info):
    _require(stat.S_ISREG(info.st_mode) and not winpaths.is_reparse(info) and info.st_nlink == 1
             and winpaths.owner_ok(info), "只支持当前用户的独立普通文件，不能使用链接或硬链接。")
    _require(info.st_size <= MAX_BYTES, "原文件不能超过 1 MiB。")
    _require(info.st_mode & stat.S_IWUSR and info.st_mode & stat.S_IRUSR
             and not info.st_mode & (stat.S_ISUID | stat.S_ISGID | stat.S_ISVTX),
             "不支持只读、不可读或带特殊权限的文件。")
    return (*_identity(info), info.st_size, info.st_mtime_ns)


@contextmanager
def _target(root, name, folders, *, learn=False, created=None):
    """Pin parent directories on POSIX. On Windows check each component and file ID."""
    _require(_root_id(root) == folders[""], DRIFT)
    fd = None
    current = root
    parts = name.split("/")
    try:
        if not winpaths.WINDOWS:
            flags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            fd = os.open(root, flags)
            _require(_folder(os.fstat(fd)) == folders[""], DRIFT)
        for depth, part in enumerate(parts[:-1], 1):
            current /= part
            key = "/".join(parts[:depth])
            path = current if fd is None else part
            try:
                actual = _folder(os.lstat(path, dir_fd=fd))
            except FileNotFoundError:
                actual = None
            if learn:
                folders.setdefault(key, actual)
            _require(folders.get(key) == actual, DRIFT)
            if actual is None:
                _writable(current.parent, fd)
                if created is None:
                    yield None
                    return
                os.mkdir(path, mode=0o700, dir_fd=fd)
                actual = folders[key] = _folder(os.lstat(path, dir_fd=fd))
                created.append(key)
            if fd is not None:
                child = os.open(part, flags, dir_fd=fd)
                os.close(fd)
                fd = child
                _require(_folder(os.fstat(fd)) == actual, DRIFT)
        _writable(current, fd)
        yield (current / parts[-1] if fd is None else Path(parts[-1]), fd)
    finally:
        if fd is not None:
            os.close(fd)


def _read(target):
    if target is None:
        return None
    path, parent = target
    try:
        stamp = _stamp(os.lstat(path, dir_fd=parent))
    except FileNotFoundError:
        return None
    fd = (winpaths.open_regular(path) if parent is None else
          os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK, dir_fd=parent))
    with os.fdopen(fd, "rb") as stream:
        _require(_stamp(os.fstat(fd)) == stamp, DRIFT)
        data = stream.read(MAX_BYTES + 1)
        _require(len(data) == stamp[-2] and _stamp(os.fstat(fd)) == stamp, DRIFT)
    _require(_stamp(os.lstat(path, dir_fd=parent)) == stamp, DRIFT)
    try:
        _require(not _BINARY.search(data.decode("utf8")), "不支持二进制文件。")
    except UnicodeError:
        raise ChangeSetError("仅支持 UTF-8 文本文件。") from None
    return _Image(stamp, data)


@contextmanager
def _temporary(target, data, expected):
    path, parent = target
    tmp = path.with_name(".hive-" + secrets.token_hex(12) + ".tmp")
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_BINARY", 0)
    fd = os.open(tmp, flags, 0o600, dir_fd=parent)
    identity = os.fstat(fd)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            if os.name != "nt":
                if expected and expected.stamp[4] != identity.st_gid:
                    os.fchown(fd, -1, expected.stamp[4])
                os.fchmod(fd, expected.mode if expected else 0o600)
            os.fsync(fd)
        # Windows cannot rename an open file.
        info = os.lstat(tmp, dir_fd=parent)
        _require(os.path.samestat(info, identity) and info.st_size == len(data), DRIFT)
        yield tmp, _Image(_stamp(info), data)
    finally:
        try:
            if os.path.samestat(os.lstat(tmp, dir_fd=parent), identity):
                os.unlink(tmp, dir_fd=parent)
        except FileNotFoundError:
            pass  # An atomic rename consumed the temporary name.


class ChangeSet:
    def __init__(self, root):
        self._lock = RLock()
        try:
            self._root = Path(root)
            self._folders = {"": _root_id(self._root)}
        except (OSError, RuntimeError, TypeError, UnicodeError):
            raise ChangeSetError("项目目录不可用，请重新选择项目。") from None
        self._files = {}
        self._edits = []
        self._published_digest = None

    @property
    def paths(self) -> list[str]:
        return list(dict.fromkeys(e["path"] for e in self._edits))

    @_guard
    def add(self, author: str, changes: list[dict]) -> list[str]:
        _require(not self._published_digest, "这批改动已写入。")
        _require(_text(author).strip() and author.isprintable(), "提交人无效。")
        _require(type(changes) is list and len(changes) + len(self._edits) <= MAX_EDITS,
                 "请提供改动列表，每批最多 64 项。")
        # Immutable images and fresh containers keep a rejected submission all-or-nothing.
        files, folders, edits = self._files.copy(), self._folders.copy(), self._edits.copy()
        touched = {}
        for row in changes:
            _require(type(row) is dict and row.keys() == {"path", "before", "after"},
                     "每项改动必须且只能包含 path、before、after。")
            name = _text(row["path"])
            _validate_path(name, files)
            before = None if row["before"] is None else _text(row["before"])
            after = _text(row["after"])
            edits.append(dict(author=author, path=name, before=before, after=after))
            _require(len(_json(edits)) <= MAX_EVIDENCE, "完整审阅证据不能超过 18000 字符。")
            if name in files:
                item = files[name]
                _require(item.author == author, "不同提交人不能修改同一文件，请先协调分工。")
                original, data = item.original, item.data
            else:
                _require(len(files) < MAX_FILES, "每批最多修改 16 个文件。")
                with _target(self._root, name, folders, learn=True) as target:
                    original = _read(target)
                if original:
                    _require(all(not f.original or f.original.stamp[:2] != original.stamp[:2]
                                 for f in files.values()), UNSAFE)
                data = original.data if original else None
            files[name] = _Candidate(author, original, _edit(data, before, after))
            touched[name] = None
        self._files, self._folders, self._edits = files, folders, edits
        return list(touched)

    @_guard
    def evidence(self, authors: set[str] | None = None) -> str:
        return _json([e for e in self._edits if authors is None or e["author"] in authors])

    @_guard
    def digest(self) -> str:
        if self._published_digest:
            return self._published_digest
        images = [(path, item.author,
                   (item.original.stamp, _hash(item.original.data)) if item.original else None,
                   _hash(item.data)) for path, item in self._files.items()]
        bound = [str(self._root), self._folders, self._edits, images]
        return _hash(_json(bound).encode("utf8"))

    def _check(self, name, folders, expected):
        with _target(self._root, name, folders) as target:
            _require(_read(target) == expected, DRIFT)

    def _write(self, name, folders, created, expected, data, installed):
        with _target(self._root, name, folders, created=created) as target:
            _require(target is not None, DRIFT)
            path, parent = target
            with _temporary(target, data, expected) as (tmp, image):
                _require(_read((tmp, parent)) == image, DRIFT)
                self._check(name, folders, expected)
                if expected is None:
                    # Exclusive creation. A competing creator always wins.
                    if os.name == "nt":
                        os.rename(tmp, path)
                    else:
                        os.link(tmp, path, src_dir_fd=parent, dst_dir_fd=parent, follow_symlinks=False)
                elif parent is None:
                    winpaths.replace(tmp, path, attempts=1)
                else:
                    os.replace(tmp, path, src_dir_fd=parent, dst_dir_fd=parent)
                installed[name] = image
        self._check(name, folders, image)

    def _rollback(self, installed, folders, created):
        complete = True
        for name, image in reversed(installed.items()):
            try:
                self._check(name, folders, image)
                original = self._files[name].original
                if original:
                    self._write(name, folders, None, image, original.data, {})
                else:
                    with _target(self._root, name, folders) as target:
                        _require(_read(target) == image, DRIFT)
                        os.unlink(target[0], dir_fd=target[1])
            except (ChangeSetError, OSError, RuntimeError):
                complete = False  # Never overwrite a newer version to force rollback.
        for name in reversed(created):
            try:
                with _target(self._root, name, folders) as target:
                    _require(target is not None and
                             _folder(os.lstat(target[0], dir_fd=target[1])) == folders[name], DRIFT)
                    os.rmdir(target[0], dir_fd=target[1])  # Only if still ours and empty.
            except (ChangeSetError, OSError, RuntimeError):
                complete = False
        return complete

    @_guard
    def publish(self, expected_digest: str) -> list[str]:
        _require(not self._published_digest, "这批改动已写入。")
        _require(type(expected_digest) is str and self.digest() == expected_digest,
                 "终审摘要与候选改动不一致，未写入项目。")
        folders, created, installed = self._folders.copy(), [], {}
        for name, item in self._files.items():
            self._check(name, folders, item.original)
        try:
            for name, item in self._files.items():
                self._write(name, folders, created, item.original, item.data, installed)
            for name, image in installed.items():
                self._check(name, folders, image)
        except BaseException:
            if not self._rollback(installed, folders, created):
                raise ChangeSetError("写入失败，检测到并发修改或权限变化，未完全回滚，请核对项目。") from None
            raise
        # End the lifetime of full baseline/candidate buffers as soon as recovery
        # is no longer needed. Keep only the bounded evidence and reviewed digest.
        self._published_digest = expected_digest
        self._files.clear()
        self._folders.clear()
        return list(installed)
