"""Public filenames from typed tool fields only. Never read a file or expand a shell expression."""
from pathlib import Path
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


def relative_file(root, name, *, cwd=None):
    """Return only a safe project-relative path, including missing create/delete targets."""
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
                mode = current.lstat().st_mode
            except FileNotFoundError:
                break
            if not (stat.S_ISREG(mode) if index == len(local.parts) - 1 else stat.S_ISDIR(mode)):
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
