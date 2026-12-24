"""Windows 10/11 x64 helpers for local CLI adapters (Python 3.12 standard library).

Programs are started by absolute path only: never through a shell, a
.cmd/.bat/.ps1 shim, the current directory or the selected project. Process lifetime
and hidden Windows Job Objects are managed by adapters.winjob.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import re
import winpaths

IS_WINDOWS = os.name == "nt"
_DRIVE = re.compile(r"[A-Za-z]:")
_MAX_META = 256 * 1024


# ----------------------------------------------------------------- paths

def strip_verbatim(path):
    """``\\\\?\\C:\\x`` -> ``C:\\x``. UNC and device namespaces stay untouched (and non-local)."""
    if isinstance(path, str) and path[:4] in ("\\\\?\\", "//?/") and _DRIVE.fullmatch(path[4:6]):
        return path[4:]
    return path


def is_local_absolute(path) -> bool:
    """Windows: drive letter plus root (``C:\\``), no UNC, device or drive-relative form."""
    if not isinstance(path, str) or not path or "\x00" in path:
        return False
    if not IS_WINDOWS:
        return os.path.isabs(path)
    return winpaths.local_absolute(path)


def same_path(a, b) -> bool:
    """Case-insensitive, verbatim-prefix tolerant comparison of two local directories."""
    if not (isinstance(a, str) and isinstance(b, str)):
        return False
    a, b = strip_verbatim(a), strip_verbatim(b)
    if not (is_local_absolute(a) and is_local_absolute(b)):
        return False
    try:
        return os.path.normcase(os.path.realpath(a)) == os.path.normcase(os.path.realpath(b))
    except (OSError, ValueError):
        return False


def known_dir(name, env=None):
    """A well-known per-user/system directory from the environment, or None."""
    env = os.environ if env is None else env
    value = env.get(name)
    if not isinstance(value, str):
        return None
    value = strip_verbatim(value.strip().strip('"'))
    return value if "%" not in value and is_local_absolute(value) else None


def program_files(env=None):
    return known_dir("ProgramW6432", env) or known_dir("ProgramFiles", env)


def system_root(env=None):
    return known_dir("SystemRoot", env) or known_dir("windir", env) or "C:\\Windows"


def neutral_cwd(env=None):
    """A directory that is neither the project nor user-writable."""
    return system_root(env)


def _casefold(parts):
    return tuple(p.casefold() for p in parts) if IS_WINDOWS else tuple(parts)


def _cwd():
    try:
        return Path.cwd().resolve()
    except (OSError, RuntimeError):
        return None


def _allowed(path: Path, workspace=None) -> bool:
    """Never a program from the selected project or from the current directory itself."""
    if not is_local_absolute(str(path)):
        return False
    if workspace is not None:
        try:
            root = Path(workspace).resolve()
            if path == root or path.is_relative_to(root):
                return False
        except (OSError, RuntimeError, ValueError):
            return False
    cwd = _cwd()
    return cwd is None or path.parent != cwd


def _executable(candidate, name, workspace=None):
    try:
        path = Path(candidate).resolve(strict=True)
        if path.name.casefold() != name or not path.is_file() or not _allowed(path, workspace):
            return None
        if not IS_WINDOWS and not os.access(path, os.X_OK):
            return None
        return str(path)
    except (OSError, RuntimeError, ValueError):
        return None


def official_script(candidate, package, tail, workspace=None):
    """Resolve an npm entry point (e.g. ``lib/bin.js``) and verify its package name.

    Returns ``(Path, version)`` or None. Only ``package.json`` is read.
    """
    try:
        script = Path(candidate).resolve(strict=True)
        if (len(script.parts) <= len(tail) + 1 or
                not _allowed(script, workspace) or
                _casefold(script.parts[-len(tail):]) != _casefold(tail) or not script.is_file()):
            return None
        meta_path = script.parents[len(tail) - 1] / "package.json"
        if (not meta_path.is_file() or meta_path.resolve(strict=True) != meta_path
                or meta_path.stat().st_size > _MAX_META):
            return None
        meta = json.loads(meta_path.read_text("utf-8"))
        if (not isinstance(meta, dict) or meta.get("name") != package or
                not isinstance(meta.get("version"), str)):
            return None
        return script, meta["version"]
    except (OSError, ValueError, RuntimeError, RecursionError):
        return None


def node_candidates(env=None):
    out = []
    pf = program_files(env)
    if pf:
        out.append(Path(pf, "nodejs", "node.exe"))
    local = known_dir("LOCALAPPDATA", env)
    if local:
        out.append(Path(local, "Programs", "nodejs", "node.exe"))
    return out


def trusted_node(env=None, workspace=None):
    """Official Node.js installer locations only (an nvm-windows link resolves to node.exe)."""
    for candidate in node_candidates(env):
        exe = _executable(candidate, "node.exe", workspace)
        if exe:
            return exe
    return None


def _path_entries(env):
    raw = env.get("PATH") or env.get("Path") or ""
    for entry in raw.split(";" if IS_WINDOWS else os.pathsep):
        entry = strip_verbatim(entry.strip().strip('"'))
        # No relative entry (would mean the current directory) and no unexpanded variable.
        if entry and "%" not in entry and is_local_absolute(entry):
            yield entry


def codex_command(workspace, env=None):
    """argv prefix for Codex on Windows, or None.

    Order: a standalone ``codex.exe`` in ``%USERPROFILE%\\.local\\bin``, the official
    npm package ``@openai/codex`` (trusted ``node.exe`` + ``bin/codex.js``), then a
    ``codex.exe`` in an absolute PATH entry. ``.cmd``/``.ps1`` shims are never used.
    """
    env = os.environ if env is None else env
    profile = known_dir("USERPROFILE", env)
    if profile:
        exe = _executable(Path(profile, ".local", "bin", "codex.exe"), "codex.exe", workspace)
        if exe:
            return [exe]
    appdata = known_dir("APPDATA", env)
    if appdata:
        found = official_script(Path(appdata, "npm", "node_modules", "@openai", "codex", "bin", "codex.js"),
                                "@openai/codex", ("bin", "codex.js"), workspace)
        if found:
            node = trusted_node(env, workspace)
            if node:
                return [node, str(found[0])]
    for entry in _path_entries(env):
        exe = _executable(Path(entry, "codex.exe"), "codex.exe", workspace)
        if exe:
            return [exe]
    return None


def dsh_command(workspace, path, node, env=None):
    """Recheck both paths before passing a per-turn credential to node.exe."""
    if not is_local_absolute(path) or not is_local_absolute(node):
        return None
    trusted = trusted_node(env, workspace)
    if not trusted or Path(node) != Path(trusted):
        return None
    script = official_script(path, "@deepseek-ai/dsh", ("lib", "bin.js"), workspace)
    if script and script[0] == Path(path):
        return trusted, str(script[0])
    return None


def codex_env(workspace, env=None):
    """Keep Windows login locations without inheriting node preloads or shell hooks."""
    source = os.environ if env is None else env
    result = {key: source[key] for key in (
        "SYSTEMROOT", "WINDIR", "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA",
        "HOMEDRIVE", "HOMEPATH", "USERNAME", "COMPUTERNAME", "PROGRAMFILES", "PROGRAMW6432",
        "PROGRAMFILES(X86)", "PROCESSOR_ARCHITECTURE", "TEMP", "TMP", "PATHEXT"
    ) if key in source}
    root = Path(workspace).resolve()
    home = known_dir("CODEX_HOME", source)
    if "CODEX_HOME" in source and not home:
        raise OSError("无法确认 Codex 数据目录。")
    if home:
        result["CODEX_HOME"] = home
    elif profile := known_dir("USERPROFILE", source):
        home = str(Path(profile, ".codex"))
    if not home or Path(home).resolve().is_relative_to(root) or root.is_relative_to(Path(home).resolve()):
        raise OSError("无法从工作间加载 Codex 配置。")
    system = Path(neutral_cwd(source)).resolve()
    if system.is_relative_to(root) or any(
            value and Path(value).resolve().is_relative_to(root) for value in (source.get("TEMP"), source.get("TMP"))):
        raise OSError("不能使用项目内的系统或临时目录运行 Codex。")
    result["COMSPEC"] = str(system / "System32" / "cmd.exe")
    search = []
    for entry in _path_entries(source):
        try:
            path = Path(entry).resolve()
            if is_local_absolute(str(path)) and not path.is_relative_to(root) and path != _cwd():
                search.append(str(path))
        except (OSError, ValueError, RuntimeError):
            continue
    result.update(PATH=";".join(search), NoDefaultCurrentDirectoryInExePath="1")
    return result
