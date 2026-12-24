"""File-system batches (FSEvents on macOS, the native host's watcher on Windows) arrive via
the native host. No timer-based directory reads; only known paths are checked on events."""
import asyncio
from pathlib import Path, PurePosixPath
import os
import re
import stat
import subprocess
import unicodedata
from common import clean, check, stamp
import winpaths

EXCLUDE = {".git", ".svn", ".hg", "node_modules", ".venv", "__pycache__", ".DS_Store",
           ".next", ".cache", ".build", ".swiftpm", ".idea", ".pytest_cache", ".vscode",
           "DerivedData", "dist", "build", "coverage", ".turbo", "target", ".aws", ".ssh"}
SECRET = re.compile(r"^(?:\.env(?:\.|$)|\.npmrc$|\.pypirc$|\.netrc$|id_(rsa|dsa|ed25519)|"
                    r"credentials(?:\.|$)|secrets?(?:\.|$)|auth\.json$)|\.(?:pem|p12|key|keystore)$", re.I)
# Windows-only additions: NTFS is case-insensitive, Git/PuTTY keep secrets under other names.
EXCLUDE_FOLDED = {name.casefold() for name in EXCLUDE}
WIN_SECRET = re.compile(r"^(?:_netrc|\.git-credentials)$|\.(?:pfx|ppk)$", re.I)
FILE_MANAGER = "资源管理器" if winpaths.WINDOWS else "访达"


def _filename(name):
    # Windows stores the literal UTF-16 spelling. Two canonically equivalent
    # names can address different files on NTFS. Preserve the on-disk name.
    return name if winpaths.WINDOWS else unicodedata.normalize("NFC", name)


def allowed(name, *, windows=None):
    windows = winpaths.WINDOWS if windows is None else windows
    if (not isinstance(name, str) or not name or len(name) > 4096
            or any(ord(c) < 32 or 0xd800 <= ord(c) <= 0xdfff for c in name)):
        return False
    path = PurePosixPath(name)
    if not windows:
        return (not path.is_absolute() and bool(path.parts) and
                all(part not in EXCLUDE and part not in (".", "..") and not SECRET.search(part)
                    for part in path.parts))
    # Backslash entries, drive letters, ADS, device names, trailing dot/space and 8.3 aliases.
    if not winpaths.relative_ok(name):
        return False
    return (not path.is_absolute() and bool(path.parts) and
            all(unicodedata.normalize("NFC", part).casefold() not in EXCLUDE_FOLDED
                and part not in (".", "..") and not SECRET.search(part) and not WIN_SECRET.search(part)
                for part in path.parts))


def _git_command(root, args):
    """(cmd, cwd, env, flags). Windows: trusted git.exe, started outside the project folder."""
    options = ["--no-optional-locks", "-c", "core.fsmonitor=false",
               "-c", "core.hooksPath=/dev/null", "-c", "core.untrackedCache=false",
               "-c", "core.precomposeunicode=true", "--literal-pathspecs"]
    env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}  # nt keys are upper-case
    env.update(GIT_TERMINAL_PROMPT="0", GIT_CEILING_DIRECTORIES=str(Path(root).parent),
               GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL="/dev/null", GIT_ALLOW_PROTOCOL="")
    if not winpaths.WINDOWS:
        return ["/usr/bin/git", *options, *args], root, env, 0
    exe = winpaths.git_executable(root)
    if exe is None:
        return None
    # The system gitconfig sits beside the trusted git.exe and carries core.autocrlf; keep it.
    env.pop("GIT_CONFIG_NOSYSTEM")
    env.update(GCM_INTERACTIVE="never", GIT_ASKPASS="", SSH_ASKPASS="")
    # External diff/textconv stay off via --no-ext-diff/--no-textconv at the diff call sites.
    options += ["-c", "credential.helper=", "-c", "core.askPass=", "-c", "protocol.allow=never"]
    # cwd is the Git folder, so nothing (DLLs, git.exe) is ever loaded from the project.
    return ([exe, "-C", str(root), *options, *args], os.path.dirname(exe), env,
            getattr(subprocess, "CREATE_NO_WINDOW", 0))


def _git(root, *args, cap=400_000):
    # Limit operations to the selected repository. No network, writes, hook or diff driver.
    command = _git_command(root, args)
    if command is None:
        return None  # No Git installed: the folder still opens as plain files.
    cmd, cwd, env, flags = command
    extra = {"creationflags": flags} if flags else {}
    try:
        result = subprocess.run(cmd, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=6, **extra)
    except (OSError, subprocess.TimeoutExpired):
        return None
    if result.returncode:
        return None
    return result.stdout[:cap].decode("utf8", "replace")


def status(root):
    repository = Path(root) / ".git"
    try:
        if Path(root).resolve(strict=True) != Path(root) or repository.is_symlink() or not repository.exists():
            return None
        if winpaths.WINDOWS and winpaths.is_link_like(repository):
            return None  # A junction or other reparse point named .git.
    except (OSError, RuntimeError):
        return None
    z = _git(root, "status", "--porcelain=v1", "-z", "--untracked-files=normal",
             "--no-renames", "--ignore-submodules=all")
    if z is None:
        return None
    entries = {}
    for row in z.split("\x00")[:-1]:
        name = _filename(row[3:].rstrip("/"))
        if allowed(name):
            entries[name] = row[:2].strip()
            if len(entries) == 320:
                break
    return entries


def _signatures(root, names):
    """Stat known names only. Never enumerate a directory or follow a link."""
    if winpaths.WINDOWS:
        return _signatures_portable(root, names)  # No dir_fd / O_NOFOLLOW / O_DIRECTORY there.
    result = {}
    if not names:
        return result
    flags = os.O_DIRECTORY | os.O_NOFOLLOW | getattr(os, "O_EVTONLY", os.O_RDONLY)
    try:
        if Path(root).resolve(strict=True) != Path(root):
            return result
        base = os.open(root, flags)
    except (OSError, RuntimeError):
        return result
    try:
        for name in names:
            if not allowed(name):
                continue
            parts = PurePosixPath(name).parts
            parent = base
            try:
                for folder in parts[:-1]:
                    child = os.open(folder, flags, dir_fd=parent)
                    if parent != base:
                        os.close(parent)
                    parent = child
                info = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
                if stat.S_ISREG(info.st_mode):
                    result[name] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
            except FileNotFoundError:
                result[name] = ()
            except OSError:
                pass  # A denied, moved or linked parent is not evidence of deletion.
            finally:
                if parent != base:
                    os.close(parent)
    finally:
        os.close(base)
    return result


def _signatures_portable(root, names):
    """Same contract as _signatures without dir_fd: lstat each known component, never a listing.

    A link, junction or other reparse point on the way is skipped like a denied parent.
    """
    result = {}
    if not names:
        return result
    try:
        if Path(root).resolve(strict=True) != Path(root):
            return result
    except (OSError, RuntimeError):
        return result
    for name in names:
        if not allowed(name):
            continue
        parts = PurePosixPath(name).parts
        current = str(root)
        try:
            usable = True
            for folder in parts[:-1]:
                current = os.path.join(current, folder)
                info = os.lstat(current)
                if winpaths.is_reparse(info) or not stat.S_ISDIR(info.st_mode):
                    usable = False
                    break
            if not usable:
                continue
            info = os.lstat(os.path.join(current, parts[-1]))
            if stat.S_ISREG(info.st_mode) and not winpaths.is_reparse(info):
                result[name] = (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns)
        except FileNotFoundError:
            result[name] = ()
        except OSError:
            pass  # A denied, moved or linked parent is not evidence of deletion.
    return result


def preview(root, name):
    check(allowed(name), "此文件不支持预览。")
    item = Path(root) / name
    check(item.resolve() == item and not item.is_symlink(), "无法打开指向项目外的路径或链接。")
    if winpaths.WINDOWS:
        # resolve() already exposes junctions; also refuse any other reparse point on the way.
        check(winpaths.link_free(root, name), "无法打开指向项目外的路径或链接。")
    if item.is_dir():
        return {"kind": "文件夹", "text": f"此路径是文件夹，可在{FILE_MANAGER}中查看。"}
    check(not item.exists() or item.is_file(), f"请在{FILE_MANAGER}中查看文件夹。")
    if (Path(root) / ".git").exists():
        options = ("--no-textconv", "--no-ext-diff", "--no-color", "--unified=3", "--ignore-submodules=all")
        diff = _git(root, "diff", *options, "HEAD", "--", name, cap=64_000)
        if diff is None:
            diff = (_git(root, "diff", *options, "--cached", "--", name, cap=64_000) or "") + (
                _git(root, "diff", *options, "--", name, cap=64_000) or "")
        if diff:
            return {"kind": "相对 HEAD", "text": clean(diff, 40_000), "partial": len(diff) > 40_000}
    if not item.exists():
        return {"kind": "已移除", "text": "文件已移除或重命名。"}
    fd = winpaths.open_regular(item)
    with os.fdopen(fd, "rb") as stream:
        data = stream.read(40_001)
    check(b"\0" not in data, f"二进制文件，请在{FILE_MANAGER}中打开。")
    return {"kind": "当前内容", "text": clean(data[:40_000].decode("utf8", "replace"), 40_000),
            "partial": len(data) > 40_000}


class Changes:
    def __init__(self, root, emit, refresh):
        self.root, self.emit, self.refresh = root, emit, refresh
        self.git = None
        self.seen = {}
        self.history = {}
        self.dirty = False
        self.need_refresh = False
        self.alert = ""
        self.signatures = {}
        self.written_ids = {}
        self.pending = set()
        self.moved = {}
        self.reconcile = self.lost = False
        self.task = None

    def restore(self, runs):
        """Recover known filenames without touching project files or replaying events."""
        self.history.clear()
        for run in runs:  # most recent first
            for path in reversed(run.get("changes", ())):
                if not isinstance(path, str) or not allowed(path):
                    continue
                path = _filename(path)
                self.history.setdefault(path, dict(path=path, run=run["id"], historical=True,
                    at=run.get("end") or run.get("start",0), completedAt=run.get("end"),
                    kind="历史变更", git="", source=""))
                if len(self.history) >= 320:
                    return

    def files(self):
        rows = [dict(value, path=key, git=(self.git or {}).get(key, "")) for key, value in self.seen.items()]
        rows.reverse()
        for key, tag in (self.git or {}).items():
            if key not in self.seen:
                rows.append(dict(path=key, git=tag, at=0, kind="已有变更", source=""))
        rows.extend(row for name, row in self.history.items()
                    if name not in self.seen and name not in (self.git or {}))
        return rows[:320]

    def note(self, path, kind, source="", *, inherit=True):
        if winpaths.WINDOWS:
            # Only an absolute path below root is converted; relative "\\" entries stay rejected.
            path = winpaths.strip_root(path, self.root)
        elif path.startswith(self.root + "/"):
            path = path[len(self.root) + 1:]
        path = _filename(path)
        if not allowed(path):
            return
        self.history.pop(path, None)
        before = self.seen.pop(path, None)
        if inherit and not source and before and stamp()-before["at"] < 1800:
            source = before["source"]
        self.seen[path] = dict(at=stamp(), kind=kind[:50], source=source)
        if len(self.seen) > 320:
            del self.seen[next(iter(self.seen))]

    def on_batch(self, batch, force=False, *, lost=False, directories=()):
        updated = force or lost
        self.reconcile |= bool(updated)
        if lost:
            self.lost = self.need_refresh = True
            self.alert = "部分文件事件缺失，正在核对已知路径。"
        for row in directories:
            name = row.get("path", "")
            if allowed(name):
                self.note(name, "目录" + (row.get("kind") or "变动"), inherit=False)
                other = row.get("other")
                if row.get("kind") == "更名" and allowed(other) and len(self.moved) < 320:
                    self.moved[_filename(name)] = _filename(other)
                self.reconcile = self.need_refresh = updated = True
        for row in batch:
            name = row.get("path", "")
            if allowed(name):
                name = _filename(name)
                kind = row.get("kind") or "修改"
                ident = row.get("writtenID")
                prior = self.written_ids.pop(name, None)
                if kind == "新增" and ident:
                    # Repeated create + modify on the same file, even if the
                    # earlier batch is still refreshing the Cage file cache.
                    last = self.signatures.get(name)
                    if (self.seen.get(name, {}).get("kind") != "删除"
                            and (ident == prior or last and str(last[1]) == ident)):
                        kind = "修改"
                    self.written_ids[name] = ident
                self.note(name, kind)
                self.pending.add(name)
                updated = self.need_refresh = True
            elif name in (".git/index", ".git/HEAD"):
                updated = True
        if updated:
            self.pending.intersection_update(self.seen)
            self.written_ids = {k:v for k,v in self.written_ids.items() if k in self.seen}
            self.dirty = True
            self.emit()
            if not self.task or self.task.done():
                self.task = asyncio.create_task(self._drain())

    async def _drain(self):
        # Re-run only if a *new event* arrived while servicing the previous one.
        while self.dirty:
            self.dirty = False
            refresh, self.need_refresh = self.need_refresh, False
            reconcile, self.reconcile = self.reconcile, False
            lost, self.lost = self.lost, False
            pending, self.pending = self.pending, set()
            moved, self.moved = self.moved, {}
            # Bound recovery to the visible list. A non-Git workspace has no
            # index of unobserved names. A drop remains visible to the user.
            visible = {row["path"] for row in self.files()}
            names = visible if reconcile else pending
            # A directory rename need not emit events for any of its files.
            # Check at most one candidate per known file, with no subtree walk.
            targets = {}
            if moved:
                for name in names:
                    if self.signatures.get(name):
                        parent = name.rpartition("/")[0]
                        while parent:
                            if parent in moved:
                                destination = moved[parent] + name[len(parent):]
                                if allowed(destination):
                                    targets[name] = destination
                                break
                            parent = parent.rpartition("/")[0]
            before = {name: self.seen.get(name) for name in names}
            samples = await asyncio.to_thread(_signatures, self.root, names.union(targets.values()))
            self.signatures = {k:v for k,v in self.signatures.items() if k in visible}
            for name in names:
                if name not in samples or before[name] is not self.seen.get(name):
                    continue  # A newer batch already superseded this read.
                sample = samples[name]
                old = self.signatures.get(name)
                self.signatures[name] = sample
                if name in pending and sample and old and old[:2] == sample[:2] and old != sample:
                    # A stale create or rename flag without an extended ID can
                    # also be disambiguated by an actual change to this inode.
                    entry = self.seen.get(name)
                    if entry and entry["kind"] in ("新增", "更名"):
                        entry["kind"] = "修改"
                if old is None and (record := self.history.get(name)):
                    # Older runs have no disk snapshot. Only claim a later write
                    # when its timestamp is strictly after a known completion.
                    end = record.get("completedAt")
                    if not sample:
                        record["kind"] = "已移除"
                    elif type(end) is int and 0 < end < sample[3] // 1_000_000:
                        record.update(kind="任务后更新", at=sample[3] // 1_000_000)
                if name not in pending and old is not None and old != sample:
                    kind = "删除" if not sample else "新增" if not old else "修改"
                    destination = targets.get(name)
                    if (not sample and destination and destination not in self.seen
                            and samples.get(destination, ())[:2] == old[:2]):
                        self.note(destination, "更名", inherit=False)
                        self.signatures[destination] = samples[destination]
                        kind = "更名"
                    self.note(name, kind, inherit=False)
                    refresh = True
            self.git = await asyncio.to_thread(status, self.root)
            if lost and not self.lost:
                checked = "Git 和已知路径" if self.git is not None else "已知路径"
                self.alert = f"部分文件事件缺失，已核对{checked}，仍可能遗漏新路径。"
            self.emit()
            if refresh:
                await self.refresh()
                self.emit()

    async def close(self):
        if self.task:
            self.task.cancel()
            await asyncio.gather(self.task, return_exceptions=True)
