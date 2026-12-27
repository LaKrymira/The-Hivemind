"""Installation hints only. Connect and verify accounts after source selection."""
import ntpath
import os
import posixpath
import stat

from adapters import wincli
import winpaths


def _fixed_drive(root):
    # A drive letter in PATH can represent a disconnected network share.
    if os.name != "nt":
        return False
    from ctypes import windll
    return windll.kernel32.GetDriveTypeW(root) == 3  # DRIVE_FIXED


def _mac_command(path):
    # Homebrew and npm often install links. Check the destination before
    # following it, and never count a local Claude alias as the Cage command.
    cage = posixpath.basename(path) == "cage"
    for _ in range(8):
        mode = os.lstat(path).st_mode
        if not stat.S_ISLNK(mode):
            return stat.S_ISREG(mode) and os.access(path, os.X_OK)
        path = posixpath.normpath(posixpath.join(posixpath.dirname(path), os.readlink(path)))
        if not _mac_dir(path) or (cage and posixpath.basename(path) != "cage"):
            return False
    return False


def _present(paths):
    """Only inspect file metadata. A denied lookup is not evidence of absence."""
    found = False
    for path in dict.fromkeys(paths):
        try:
            if not wincli.IS_WINDOWS:
                if _mac_command(path):
                    return True
                continue
            drive, tail = ntpath.splitdrive(path)
            root = drive + "\\"
            if (_fixed_drive(root) and winpaths.link_free(root, tail.replace("\\", "/"))
                    and stat.S_ISREG(os.stat(path).st_mode)):
                return True
        except (FileNotFoundError, NotADirectoryError):
            continue
        except (OSError, ValueError):
            found = None
    return found


def _hint(found, detected, missing, *, absent="missing"):
    if found is None:
        return dict(status="unknown", detail="无法确认本机命令，选择文件夹后可在「连接 Agent」重新检查。")
    return dict(status="detected" if found else absent, detail=detected if found else missing)


def _mac_dir(path):
    # Ignore relative entries and network/automount locations, including //host.
    return (path.startswith("/") and not path.startswith("//") and ".." not in path.split("/")
            and posixpath.normpath(path).split("/")[1] not in ("Volumes", "Network", "net"))


def _mac(cwd):
    home = os.environ.get("HOME", "")
    paths = [d for d in os.environ.get("PATH", "").split(":")
             if _mac_dir(d) and posixpath.normpath(d) != cwd]
    codex = ["/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
             "/Applications/Codex.app/Contents/Resources/codex", "/opt/homebrew/bin/codex", "/usr/local/bin/codex"]
    cage = ["/Applications/Cage.app/Contents/Resources/cage"]
    gravity = []
    if _mac_dir(home):
        codex.append(posixpath.join(home, ".local/bin/codex"))
        cage.append(posixpath.join(home, ".local/bin/cage"))
        # Desktop dispatch uses agentapi. Standalone agy is only used for quota.
        gravity.append(posixpath.join(home, ".gemini/antigravity/bin/agentapi"))
    codex.extend(posixpath.join(d, "codex") for d in paths)
    cage.extend(posixpath.join(d, "cage") for d in paths)
    return dict(
        codex=_hint(_present(codex), "发现 Codex CLI，选择文件夹后验证登录。", "请先安装 Codex CLI 并登录。"),
        gravity=_hint(_present(gravity) if gravity else None, "发现 Antigravity 桌面命令，选择文件夹后检查绑定。",
                      "请安装并打开 Antigravity 桌面端，登录后绑定项目。"),
        cage=_hint(_present(cage), "发现 Cage 命令，选择文件夹后检查 Debian 中的 Claude Code。",
                   "请在 Cage 中安装终端命令，仅接入 Cage 内的 Claude Code。"))


def _windows_codex(cwd):
    profile = wincli.known_dir("USERPROFILE")
    codex = [ntpath.join(profile, ".local", "bin", "codex.exe")] if profile else []
    codex.extend(ntpath.join(d, "codex.exe") for d in wincli._path_entries(os.environ)
                 if ntpath.normcase(ntpath.normpath(d)) != ntpath.normcase(cwd))
    found = _present(codex)
    # Do not use codex_command here. It reads the npm manifest to verify the
    # package. This screen can only report the presence of the two entry points.
    roaming = wincli.known_dir("APPDATA")
    if not found and roaming:
        script = ntpath.join(roaming, "npm", "node_modules", "@openai", "codex", "bin", "codex.js")
        installed = _present([script])
        if installed:
            node = _present(ntpath.normpath(p) for p in wincli.node_candidates())
            return _hint(node, "发现 Codex npm 入口和 Node.js，选择文件夹后验证安装和登录。",
                         "发现 Codex npm 入口，请先安装 Node.js。", absent="setup")
        elif installed is None:
            found = None
    return _hint(found, "发现 Codex CLI，选择文件夹后验证登录。", "请先安装 Codex CLI 并登录。")


def _windows(cwd):
    # Windows supports only the fixed agy.exe installation and no Claude client.
    local = wincli.known_dir("LOCALAPPDATA")
    gravity = _present([ntpath.join(local, "agy", "bin", "agy.exe")]) if local else None
    return dict(codex=_windows_codex(cwd),
                gravity=_hint(gravity, "发现 agy.exe，选择文件夹后验证签名和登录。",
                              "请安装官方 Antigravity CLI，再运行 agy 登录。"),
                cage=dict(status="unknown", detail="Claude Cage 仅支持 macOS。"))


def source_hints():
    """Return public first-run guidance without paths, account data or probes."""
    try:
        cwd = os.getcwd()
    except OSError:
        cwd = ""
    hints = _windows(cwd) if wincli.IS_WINDOWS else _mac(cwd)
    hints["local"] = dict(status="setup", detail="在个性化设置中填写本机服务地址和模型 ID，再测试连接。")
    hints["dsh"] = dict(status="setup", detail="在个性化设置中检查官方 dsh 命令，填写密钥并测试连接。")
    return hints
