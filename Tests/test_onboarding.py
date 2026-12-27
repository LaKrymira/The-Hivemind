"""File-metadata fixtures for source selection, independent of installed clients."""
from contextlib import ExitStack
import os
import socket
import stat
import subprocess
from types import SimpleNamespace
import unittest
from unittest.mock import patch

import onboarding
from adapters import wincli


class PathsOnly(dict):
    def get(self, key, default=None):
        if key not in ("PATH", "Path", "HOME", "USERPROFILE", "APPDATA", "LOCALAPPDATA",
                       "ProgramW6432", "ProgramFiles"):
            raise AssertionError(f"Unexpected environment lookup: {key}")
        return super().get(key, default)


class SourceHints(unittest.TestCase):
    def hints(self, files=(), *, windows=False, env=None, denied=(), directories=(), inert=(), links=None):
        self.checked = []
        links = links or {}

        def metadata(path):
            self.checked.append(path)
            if path in denied:
                raise PermissionError("私有错误详情")
            if path in links:
                return SimpleNamespace(st_mode=stat.S_IFLNK)
            if path in directories:
                return SimpleNamespace(st_mode=stat.S_IFDIR)
            if path in files:
                return SimpleNamespace(st_mode=stat.S_IFREG)
            raise FileNotFoundError(path)

        with ExitStack() as stack:
            for target in ("builtins.open", "io.open", "os.open", "os.listdir", "os.scandir"):
                stack.enter_context(patch(target, side_effect=AssertionError(target)))
            for obj, name in ((socket, "socket"), (subprocess, "Popen"), (os, "system"),
                              (wincli, "codex_command")):
                stack.enter_context(patch.object(obj, name, side_effect=AssertionError(name)))
            stack.enter_context(patch.object(wincli, "IS_WINDOWS", windows))
            stack.enter_context(patch.object(onboarding, "_fixed_drive", side_effect=lambda drive: drive != "Z:\\"))
            stack.enter_context(patch.object(onboarding.winpaths, "link_free",
                                             side_effect=lambda root, path: "/Redirect/" not in path))
            stack.enter_context(patch.object(os, "environ", PathsOnly(env or {})))
            stack.enter_context(patch.object(os, "getcwd", return_value=r"C:\Work" if windows else "/work"))
            stack.enter_context(patch.object(os, "stat", side_effect=metadata))
            stack.enter_context(patch.object(os, "lstat", side_effect=metadata))
            stack.enter_context(patch.object(os, "readlink", side_effect=links.__getitem__))
            stack.enter_context(patch.object(os, "access", side_effect=lambda path, mode: path not in inert))
            result = onboarding.source_hints()

        self.assertEqual(set(result), {"codex", "gravity", "cage", "local", "dsh"})
        for item in result.values():
            self.assertEqual(set(item), {"status", "detail"})
            self.assertIn(item["status"], ("detected", "setup", "missing", "unknown"))
            self.assertTrue(item["detail"].strip())
            self.assertNotIn("私有", item["detail"])
            self.assertNotIn("已连接", item["detail"])
        for provider in ("local", "dsh"):
            self.assertEqual(result[provider]["status"], "setup")
            self.assertIn("个性化设置", result[provider]["detail"])
        return result

    def test_mac_bundled_commands_detected_without_reading_config_or_starting_clients(self):
        files = ["/Applications/ChatGPT.app/Contents/Resources/codex-cli/bin/codex",
                 "/Applications/Cage.app/Contents/Resources/cage",
                 "/Users/私有/.gemini/antigravity/bin/agentapi"]
        hints = self.hints(files, env={"HOME": "/Users/私有", "PATH": ""})
        self.assertCountEqual(self.checked, files)
        for provider in ("codex", "gravity", "cage"):
            self.assertEqual(hints[provider]["status"], "detected")
            self.assertIn("选择文件夹后", hints[provider]["detail"])

    def test_mac_ignores_unsafe_path_entries_local_claude_and_quota_only_agy(self):
        env = dict(HOME="/Users/私有", PATH=".:bin::/work:/work/.:/work/../other://host/share:"
                   "/Volumes/backup:/net/host:/Network/Tools:/Tools 甲:/Tools 甲")
        hints = self.hints(["/Tools 甲/codex", "/Tools 甲/claude", "/Users/私有/.local/bin/agy"], env=env)
        self.assertEqual(hints["codex"]["status"], "detected")
        self.assertEqual(hints["cage"]["status"], "missing")
        self.assertEqual(hints["gravity"]["status"], "missing")
        self.assertEqual(self.checked.count("/Tools 甲/cage"), 1)
        for path in self.checked:
            self.assertTrue(path.startswith(("/Applications/", "/Users/私有/", "/usr/local/bin/",
                                             "/opt/homebrew/bin/", "/Tools 甲/")), path)
            self.assertIn(path.rsplit("/", 1)[1], ("codex", "cage", "agentapi"))

    def test_mac_directory_and_nonexecutable_are_not_commands_and_errors_stay_private(self):
        home = "/Users/私有"
        cage = "/Applications/Cage.app/Contents/Resources/cage"
        cli = home + "/.local/bin/codex"
        hints = self.hints([cli], env=dict(HOME=home), inert=[cli], directories=["/usr/local/bin/codex"],
                           denied=[cage])
        self.assertEqual(hints["codex"]["status"], "missing")
        self.assertEqual(hints["cage"]["status"], "unknown")
        hints = self.hints(["/Tools/cage"], env=dict(HOME=home, PATH="/Tools"), denied=[cage])
        self.assertEqual(hints["cage"]["status"], "detected")

    def test_mac_cli_links_cannot_redirect_to_a_network_volume_or_native_claude(self):
        links = {"/Tools/cage": "claude", "/opt/homebrew/bin/codex": "/Volumes/share/codex",
                 "/usr/local/bin/codex": "../lib/npm/bin/codex.js"}
        hints = self.hints(list(links.values()) + ["/usr/local/lib/npm/bin/codex.js", "/Tools/claude"],
                           env=dict(PATH="/Tools"), links=links)
        self.assertEqual(hints["cage"]["status"], "missing")
        self.assertEqual(hints["codex"]["status"], "detected")
        self.assertNotIn("/Tools/claude", self.checked)
        self.assertIn("/opt/homebrew/bin/codex", self.checked)
        self.assertIn("/usr/local/lib/npm/bin/codex.js", self.checked)
        self.assertNotIn("/Volumes/share/codex", self.checked)

    def test_windows_only_uses_local_exes_and_fixed_gravity_path(self):
        env = dict(USERPROFILE=r"C:\Users\私有", LOCALAPPDATA=r"C:\Local",
                   PATH=r'.;;relative;C:dir;C:\WORK;\\srv\share;\\?\UNC\srv\x;C:\x\..\y;%BIN%;"D:\Tools"')
        files = [r"D:\Tools\codex.exe", r"C:\Local\agy\bin\agy.exe"]
        hints = self.hints(files, windows=True, env=env)
        self.assertCountEqual(self.checked, files + [r"C:\Users\私有\.local\bin\codex.exe"])
        self.assertEqual(hints["codex"]["status"], "detected")
        self.assertEqual(hints["gravity"]["status"], "detected")
        self.assertEqual(hints["cage"]["status"], "unknown")
        self.assertIn("macOS", hints["cage"]["detail"])
        hints = self.hints([r"D:\Tools\agy.exe", r"D:\Tools\codex.cmd", r"D:\Tools\claude.exe"],
                           windows=True, env=env)
        self.assertEqual(hints["gravity"]["status"], "missing")
        self.assertEqual(hints["codex"]["status"], "missing")

    def test_windows_npm_entry_requires_node_at_an_installer_location(self):
        env = dict(APPDATA=r"C:\Roaming", ProgramFiles=r"C:\Program Files", PATH=r"D:\Tools")
        script = r"C:\Roaming\npm\node_modules\@openai\codex\bin\codex.js"
        files = [script, r"D:\Tools\node.exe"]
        hints = self.hints(files, windows=True, env=env)
        self.assertEqual(hints["codex"]["status"], "setup")
        self.assertIn("Node.js", hints["codex"]["detail"])
        node = r"C:\Program Files\nodejs\node.exe"
        hints = self.hints(files + [node], windows=True, env=env)
        self.assertEqual(hints["codex"]["status"], "detected")
        self.assertCountEqual(self.checked, [r"D:\Tools\codex.exe", script, node])

    def test_redirected_windows_environment_never_probes_a_share(self):
        env = dict(APPDATA=r"\\server\roaming", LOCALAPPDATA=r"\\server\local", USERPROFILE="profile",
                   PATH=r"%USERPROFILE%\bin;\\other\bin;\\.\pipe\test;.;C:\dir:stream;Z:\bin;C:\Redirect\bin")
        hints = self.hints(windows=True, env=env)
        self.assertFalse(self.checked)
        self.assertEqual(hints["gravity"]["status"], "unknown")
