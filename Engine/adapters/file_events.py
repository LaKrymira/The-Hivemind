"""Public filenames from typed tool fields only. Never read a file or expand a shell expression.

Results are always project-relative with "/" separators. On Windows, "\\" is
accepted as a separator after a strict lexical check (local drive paths only).
"""
import os
from pathlib import Path, PureWindowsPath
import re
import stat
import unicodedata

from common import clean
from project import EXCLUDE, allowed


_PRIVATE = {p.casefold() for p in EXCLUDE} | {
    ".codex", ".claude", ".claude-cage", ".gemini", ".gnupg", ".kube", ".docker",
    ".config", ".git-credentials", ".netrc", ".secrets", ".envrc",
}
_CREDENTIAL = re.compile(
    r"^(?:\.?(?:api[_-]?keys?|credentials?|secrets?|tokens?|passwords?|private[_-]?key|"
    r"service[_-]?account)(?:[._-]|$)|id_ecdsa(?:[._-]|$))|\.(?:pfx|jks|kdbx)$", re.I)
_REF = re.compile(r"[A-Za-z0-9._:-]{1,180}")
_WINDOWS = os.name == "nt"
_WIN_DRIVE = re.compile(r"[A-Za-z]:")
_WIN_BAD = re.compile(r'[<>"|*?\x00-\x1f]')
# Device names alias hardware; "~<digit>" can be an 8.3 alias of a private directory.
_WIN_DEVICE = re.compile(r"(?i)^(?:con|prn|aux|nul|com[0-9¹²³]|lpt[0-9¹²³]|conin\$|conout\$)(?:\..*)?$")
_WIN_SHORT = re.compile(r"~\d")
_NAME_SURROGATE = 0x20000000  # symlink/junction reparse tags; cloud placeholders lack this bit


def windows_path(name):
    """Lexically normalize a local Windows path to "/" separators, or None.

    Rejects UNC/device paths, drive-relative forms (C:x, \\x), alternate data
    streams, trailing dots/spaces, reserved device names, ".." and short names.
    """
    if not isinstance(name, str) or not name or len(name) > 4096:
        return None
    text = name.replace("\\", "/")
    if text.startswith("//?/"):
        text = text[4:]
        if not _WIN_DRIVE.fullmatch(text[:2]):
            return None
    if text.startswith("//") or text.endswith("/") or "%" in text:
        return None
    path = PureWindowsPath(text)
    if path.drive:
        if not _WIN_DRIVE.fullmatch(path.drive) or not path.root:
            return None
        parts = path.parts[1:]
    elif path.root:
        return None
    else:
        parts = path.parts
    for part in parts:
        if (part in (".", "..") or ":" in part or part != part.rstrip(". ") or _WIN_BAD.search(part)
                or _WIN_DEVICE.match(part) or _WIN_SHORT.search(part)):
            return None
    return path.as_posix()


def _link(info):
    return bool((getattr(info, "st_reparse_tag", 0) or 0) & _NAME_SURROGATE)


def relative_file(root, name, *, cwd=None):
    """Return only a safe project-relative path, including missing create/delete targets."""
    if _WINDOWS:
        # The project root is already validated by the adapter; only drop a \\?\ prefix.
        root = str(root)
        if root[:4] in ("\\\\?\\", "//?/") and _WIN_DRIVE.fullmatch(root[4:6]):
            root = root[4:]
        name = windows_path(name)
        if cwd is not None:
            cwd = windows_path(cwd)
            if cwd is None:
                return None
        if not name or not root:
            return None
    if (not isinstance(name, str) or not name.strip() or len(name) > 4096 or name.endswith("/")
            or name.startswith(("~", "$", '"')) or "://" in name or "\\" in name
            or any(marker in name for marker in ("*", "?", "$(", "${"))):
        return None
    base, path = Path(root), Path(name)
    if not base.is_absolute():
        return None
    if not path.is_absolute():
        if cwd is not None:
            if not isinstance(cwd, str) or not Path(cwd).is_absolute():
                return None
            path = Path(cwd) / path
        else:
            path = base / path
    try:
        local = path.relative_to(base)
        relative = local.as_posix()
        if (not allowed(relative) or clean(relative) != relative
                or any(unicodedata.category(c) in ("Cc", "Cf", "Cs") for c in relative)
                or any(p.casefold() in _PRIVATE or _CREDENTIAL.search(p) for p in local.parts)):
            return None
        # Don't resolve through links, even when the destination is in the project.
        # A new file or a removed file may have no directory entry at all.
        current = base
        if not stat.S_ISDIR(current.lstat().st_mode):
            return None
        for index, part in enumerate(local.parts):
            current /= part
            try:
                info = current.lstat()
            except FileNotFoundError:
                break
            mode = info.st_mode
            if _link(info) or not (stat.S_ISREG(mode) if index == len(local.parts) - 1
                                   else stat.S_ISDIR(mode)):
                return None
        return relative
    except (OSError, ValueError, RuntimeError):
        return None


def file_event(root, name, op, phase, ref=None, *, cwd=None):
    path = relative_file(root, name, cwd=cwd)
    if not path:
        return None
    event = dict(type="file", path=path, op=op, phase=phase)
    if isinstance(ref, str) and _REF.fullmatch(ref) and clean(ref) == ref:
        event["ref"] = ref
    return event
