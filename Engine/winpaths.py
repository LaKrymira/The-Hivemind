"""Windows 10/11 path rules. Self-contained helpers; POSIX callers keep their original code paths.

Every helper that differs by platform reads ``WINDOWS`` at call time, so tests can exercise
the Windows rules on any host by patching this one attribute.
"""
import errno
import ntpath
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import time

WINDOWS = os.name == "nt"
APP_FOLDER = "The Hivemind"
POSIX_HOME = "~/.local/share/swarm-studio"
REPARSE = stat.FILE_ATTRIBUTE_REPARSE_POINT

# Characters Windows cannot store in a name. ":" also covers drive letters and ADS streams.
_INVALID = re.compile(r'[<>:"|?*\\/\x00-\x1f]')
# Device names stay reserved with any extension ("nul.txt") and trailing spaces ("CON ").
_RESERVED = re.compile(r"(?:con|prn|aux|nul|clock\$|conin\$|conout\$|(?:com|lpt)[0-9\u00b9\u00b2\u00b3])",
                       re.I)
# 8.3 aliases such as GIT~1 or ENV~1 can reach ".git" or ".env" under another spelling.
_SHORT = re.compile(r"[^.]{1,7}~[1-9][0-9]{0,5}(?:\.[^.]{1,3})?")
_DRIVE = re.compile(r"[A-Za-z]:[\\/]")


def _on(windows):
    return WINDOWS if windows is None else windows


def reserved(part):
    return bool(_RESERVED.fullmatch(part.split(".", 1)[0].rstrip(" ")))


def name_ok(part, *, short_names=False):
    """One component that Windows stores and reopens under exactly this name."""
    return (isinstance(part, str) and 0 < len(part) <= 255 and part not in (".", "..")
            and not _INVALID.search(part) and part[-1] not in ". " and not reserved(part)
            and (short_names or not _SHORT.fullmatch(part)))


def relative_ok(name):
    """A relative entry below a project: "/" only, no drive, stream, device or alias."""
    if not isinstance(name, str) or not name or "\\" in name or ":" in name or name.startswith("/"):
        return False
    return all(name_ok(part) for part in name.split("/") if part)


def local_absolute(value):
    """``X:\\...`` on a local drive letter. Rejects UNC shares, ``\\\\?\\`` and ``\\\\.\\`` devices."""
    if not isinstance(value, str) or not _DRIVE.match(value):
        return False
    # Long names given by the system (e.g. %LOCALAPPDATA%) may legitimately use 8.3 spelling.
    return all(name_ok(part, short_names=True) for part in re.split(r"[\\/]", value[3:]) if part)


def project_root_ok(resolved, *homes):
    """A resolved project folder that is not a drive root, a home folder or one of its parents."""
    if not local_absolute(resolved):
        return False
    path = PureWindowsPath(resolved)
    if path.parent == path:
        return False
    for home in homes:
        if home:
            home = PureWindowsPath(str(home))
            if path == home or path in home.parents:
                return False
    return True


def home_location(environ=None):
    """Windows data folder: SWARM_STUDIO_HOME when it is a local absolute path, else %LOCALAPPDATA%."""
    env = os.environ if environ is None else environ
    custom = env.get("SWARM_STUDIO_HOME")
    if custom:
        custom = ntpath.expanduser(custom)
        if local_absolute(custom):
            return ntpath.normpath(custom)
    base = env.get("LOCALAPPDATA", "")
    if not local_absolute(base):
        base = ntpath.join(ntpath.expanduser("~"), "AppData", "Local")
    return ntpath.join(ntpath.normpath(base), APP_FOLDER)


def default_home():
    if not WINDOWS:
        return Path(os.environ.get("SWARM_STUDIO_HOME", POSIX_HOME)).expanduser()
    return Path(home_location())


def is_reparse(info):
    return stat.S_ISLNK(info.st_mode) or bool(getattr(info, "st_file_attributes", 0) & REPARSE)


def is_link_like(path):
    """Symlink, junction or any other reparse point, without following it."""
    try:
        return is_reparse(os.lstat(path))
    except FileNotFoundError:
        return False


def link_free(root, name):
    """No existing component of ``name`` below ``root`` is a link or reparse point."""
    current = os.fspath(root)
    for part in name.split("/"):
        if not part:
            continue
        current = os.path.join(current, part)
        try:
            info = os.lstat(current)
        except (FileNotFoundError, NotADirectoryError):
            return True
        if is_reparse(info):
            return False
    return True


def open_regular(path, *, windows=None):
    """Open a regular file read-only without following a final link.

    POSIX keeps O_NOFOLLOW. Windows has neither O_NOFOLLOW nor dir_fd: check the entry with
    lstat, open it, then require the opened handle to be the same file (volume + file ID).
    """
    if not _on(windows):
        return os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    before = os.lstat(path)
    if is_reparse(before) or not stat.S_ISREG(before.st_mode):
        raise OSError(errno.ELOOP, "不是普通文件或为链接", str(path))
    fd = os.open(path, os.O_RDONLY | getattr(os, "O_BINARY", 0) | getattr(os, "O_NOINHERIT", 0))
    try:
        after = os.fstat(fd)
        if not stat.S_ISREG(after.st_mode) or (after.st_dev, after.st_ino) != (before.st_dev, before.st_ino):
            raise OSError(errno.ELOOP, "文件在打开时被替换", str(path))
    except BaseException:
        os.close(fd)
        raise
    return fd


def owner_ok(info, *, windows=None):
    """POSIX compares st_uid. Windows has no getuid; per-user ACLs on %LOCALAPPDATA% apply."""
    return True if _on(windows) else info.st_uid == os.getuid()


def replace(source, target, *, attempts=5):
    """os.replace; on Windows retry briefly while a scanner or indexer holds the target."""
    tries = attempts if WINDOWS else 1
    for attempt in range(tries):
        try:
            os.replace(source, target)
            return
        except PermissionError:
            if attempt == tries - 1:
                raise
            time.sleep(0.05 * (attempt + 1))


def strip_root(path, root):
    """Turn an absolute event path below ``root`` into a relative "/" name; leave others alone."""
    if not isinstance(path, str) or not isinstance(root, str):
        return path
    prefix = root.replace("/", "\\").rstrip("\\") + "\\"
    candidate = path.replace("/", "\\")
    if len(candidate) > len(prefix) and ntpath.normcase(candidate[:len(prefix)]) == ntpath.normcase(prefix):
        return candidate[len(prefix):].replace("\\", "/")
    return path


def git_executable(root=None, environ=None, isfile=os.path.isfile):
    """Git for Windows from its install folders only. Never PATH, never the project folder."""
    env = {str(k).upper(): v for k, v in (os.environ if environ is None else environ).items()}
    bases = [env.get(k, "") for k in ("PROGRAMW6432", "PROGRAMFILES", "PROGRAMFILES(X86)")]
    bases.append("C:\\Program Files")
    if env.get("LOCALAPPDATA"):
        bases.append(ntpath.join(env["LOCALAPPDATA"], "Programs"))
    project = PureWindowsPath(root) if isinstance(root, str) and local_absolute(root) else None
    seen = set()
    for base in bases:
        if not local_absolute(base):
            continue
        for folder in ("cmd", "bin"):
            candidate = ntpath.join(ntpath.normpath(base), "Git", folder, "git.exe")
            key = ntpath.normcase(candidate)
            if key in seen:
                continue
            seen.add(key)
            where = PureWindowsPath(candidate)
            if project is not None and (where == project or project in where.parents):
                continue
            if isfile(candidate):
                return candidate
    return None
