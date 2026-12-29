"""Offline manual Cage diagnostics. No model, browser, account or project changes."""
import json
import os
import shutil
from pathlib import Path
import unittest
from unittest.mock import patch

from adapters import cage

if __package__:
    from .test_cage import LocalCageFixture
    from .test_cage_recovery import roster
else:
    from test_cage import LocalCageFixture
    from test_cage_recovery import roster


class Connectivity(LocalCageFixture, unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        await super().asyncSetUp()
        self.accounts = roster()
        self.desktop = {"any_running": True}
        self.host = {"enabled": True, "plugins": [{"name": "swarm-bridge", "enabled": True, "loaded": True}]}
        self.auth = (1, b'{"loggedIn":false,"email":"private@example.net"}')
        self.mount = (0, os.fsencode(self.work) + b"\n")
        self.guest = []
        self.reads = []

        async def inspect(name):
            self.reads.append(name)
            return {"status": self.status, "claude-accounts.get": self.accounts}[name]

        async def cli(args, **opts):
            self.assertNotIn("data", opts)
            if args == ["agent", "request", "GET", "/api/claude-desktop"]:
                return 0, json.dumps(dict(status="completed",data=dict(http_status=200,body=self.desktop))).encode()
            self.guest.append(args)
            if args == ["run", "--here", "/bin/pwd", "-P"]:
                self.assertEqual(opts["cwd"], self.work)
                if isinstance(self.mount, BaseException):
                    raise self.mount
                return self.mount
            if args == ["claude", "auth", "status", "--json"]:
                self.assertNotIn("cwd", opts)
                if isinstance(self.auth, BaseException):
                    raise self.auth
                return self.auth
            if args == ["run", "--workdir", "/tmp", "claude", "auth", "status", "--json"]:
                return 1, b'{"loggedIn":false}'
            self.fail("Unexpected command")

        self.enterContext(patch.object(cage, "_agent", side_effect=inspect))
        self.enterContext(patch.object(cage, "_host_tools", return_value=(self.path, self.host)))
        self.enterContext(patch.object(cage, "_short", side_effect=cli))

    async def verify(self, **opts):
        info = await cage.test_connection(str(self.work), **opts)
        self.assertIsInstance(info["steps"], list)
        self.assertTrue(info["checks"])
        for row in info["checks"]:
            self.assertEqual(set(row), {"label", "status", "detail"})
            self.assertIn(row["status"], ("ok", "fail", "unknown", "warn"))
            self.assertTrue(row["label"] and row["detail"])
        for marker in ("private", "do-not-switch", str(self.work), "undisclosed"):
            self.assertNotIn(marker, str(info))
        return info

    async def test_desktop_alone_explains_how_to_enable_code(self):
        self.assertIn("账号管理",cage._SIGNED_OUT)
        self.assertIn("一键检查并修复",cage._SIGNED_OUT)
        info = await self.verify()
        self.assertEqual(info["desktopAccount"], "ready")
        self.assertEqual(info["cageDesktop"], "awake")
        self.assertEqual(info["bridge"], "loaded")
        self.assertEqual(info["codeLogin"], "signed_out")
        self.assertTrue(info["shared"] and info["mounted"])
        self.assertFalse(info["available"])
        self.assertIn("未登录", info["authIssue"])
        self.assertIn("cage login", str(info["steps"]))
        self.assertIn("swarm_join", str(info["checks"]) + str(info["steps"]))
        self.assertEqual(len(self.guest), 2)
        self.assertEqual(self.reads, ["status", "claude-accounts.get"])
        self.assertNotIn("cage login", str(info["checks"]))

    async def test_desktop_project_is_relative_to_active_share_not_just_the_leaf(self):
        parent = self.work
        self.work = parent / "嵌套 空格" / "项目"
        self.work.mkdir(parents=True)
        self.mount = 0, os.fsencode(self.work) + b"\n"
        self.status.update(workspace=str(parent), projects=[str(parent), str(self.work)])
        info = await self.verify()
        self.assertEqual(info["desktopProject"], {"state":"ready","project":"嵌套 空格/项目"})
        self.assertNotIn(str(parent), str(info))
        self.assertFalse(info["available"])
        self.assertEqual(info["desktopAccount"],"ready")
        self.status["workspace"] = str(self.work)
        self.assertEqual((await self.verify())["desktopProject"], {"state":"ready","project":""})

    async def test_wrong_active_share_never_exposes_other_projects_or_switches_on_test(self):
        other = self.path / "undisclosed"
        other.mkdir()
        self.status.update(workspace=str(other), projects=[str(other),str(self.work)])
        info = await self.verify()
        self.assertEqual(info["desktopProject"]["state"],"switch")
        self.assertNotIn(str(other),str(info))
        self.assertTrue(any(action["id"].startswith("desktop_project_") for action in info["actions"]))
        self.assertEqual(self.reads,["status","claude-accounts.get"])
        self.status["projects"] = [str(other)]
        info = await self.verify()
        self.assertFalse(any(action["id"].startswith("desktop_project_") for action in info["actions"]))
        self.assertNotEqual(info["desktopProject"]["state"],"ready")

    def installed_bridge(self):
        self.host.update(running=True, available=True)
        plugin = self.host["plugins"][0]
        plugin["tools"] = [{"name":"swarm_"+op} for op in ("join", "roster", "send", "receive", "leave")]
        folder = self.path / "swarm-bridge"
        folder.mkdir(mode=0o700)
        for filename in ("server.py","plugin.json"):
            shutil.copyfile(Path(cage.__file__).resolve().parents[1] / "CagePlugin" / filename, folder / filename)
        return folder

    async def test_switch_is_bound_to_exact_already_registered_project(self):
        self.installed_bridge()
        other = self.path / "undisclosed"
        other.mkdir()
        self.status.update(workspace=str(other), projects=[str(other),str(self.work)])
        info = await self.verify()
        action = next(x["id"] for x in info["actions"] if x["id"].startswith("desktop_project_"))
        calls=[]
        async def target(name,payload=None):
            if name=="status":
                return self.status.copy()
            self.assertEqual(name,"project.open")
            calls.append(payload)
            self.status["workspace"] = payload["workspace"]
            return {}
        with patch.object(cage,"_agent",side_effect=target):
            self.status["projects"]=[str(other)]
            with self.assertRaises(cage.CageError):
                await cage.configure(str(self.work),action)
            self.status["projects"].append(str(self.work))
            with self.assertRaises(cage.CageError):
                await cage.activate_desktop(str(self.work),action,current=lambda:False)
            self.assertEqual(calls,[])
            await cage.configure(str(self.work),action)
            self.assertEqual(calls,[{"workspace":str(self.work),"add":False,"activate":True}])
        self.assertEqual((await self.verify())["desktopProject"]["state"],"ready")

    async def test_live_desktop_access_requires_current_project_and_matching_tools(self):
        folder = self.installed_bridge()
        self.status.update(workspace=str(self.work))
        info = await self.verify()
        self.assertTrue(info["bridgeVerified"])
        self.assertTrue(await cage.desktop_access(str(self.work),info))
        self.status["workspace"]=str(self.path)
        self.assertFalse(await cage.desktop_access(str(self.work),info))
        self.status["workspace"]=str(self.work)
        self.host["running"]=False
        self.assertFalse(await cage.desktop_access(str(self.work),info))
        self.host["running"]=True
        (folder / "server.py").write_text("not the installed bridge",encoding="utf8")
        self.assertFalse(await cage.desktop_access(str(self.work),info))
        self.assertFalse((await self.verify())["bridgeVerified"])

    async def test_no_desktop_required_for_authorized_code(self):
        self.accounts = roster("ready")
        self.accounts["accounts"][0]["desktop_status"] = "signed_out"
        self.desktop["any_running"] = False
        self.host["enabled"] = False
        self.auth = 0, b'{"loggedIn":true,"token":"undisclosed"}'
        info = await self.verify()
        self.assertEqual(info["desktopAccount"], "signed_out")
        self.assertEqual(info["cageDesktop"], "asleep")
        self.assertEqual(info["codeLogin"], "signed_in")
        self.assertTrue(info["available"])
        self.assertFalse(info["steps"])
        self.assertNotIn("authIssue", info)

    async def test_routed_default_login_wins_over_an_empty_shell_without_changing_projects(self):
        self.accounts = roster("ready")
        self.desktop["any_running"] = False
        self.auth = 0, b'{"loggedIn":true,"email":"PRIVATE@example.net","configDirectory":"/undisclosed"}'
        info = await self.verify()
        self.assertTrue(info["available"])
        self.assertEqual(info["codeLogin"], "signed_in")
        self.assertEqual(info["codeStatus"], "ready")
        self.assertNotIn("authIssue",info)
        self.assertIn(["claude","auth","status","--json"],self.guest)
        self.assertFalse(any("--workdir" in cmd for cmd in self.guest))
        self.assertNotIn("PRIVATE",str(info))

    async def test_another_account_or_unknown_is_not_a_login_failure(self):
        self.accounts = roster("ready")
        self.auth=0,b'{"loggedIn":true,"email":"undisclosed@other.test"}'
        info = await self.verify()
        self.assertFalse(info["available"])
        self.assertEqual(info["codeStatus"],"conflict")
        self.assertIn("不一致",info["authIssue"])
        self.assertNotIn("cage login",str(info))
        self.accounts = roster()
        self.auth=2,b'unreadable'
        info=await self.verify()
        self.assertEqual(info["codeStatus"],"unknown")
        self.assertNotIn("未登录",info["authIssue"])
        self.assertNotIn("cage login",str(info))

    async def test_stale_roster_or_guest_does_not_certify_dispatch(self):
        for host, rc, login in [("ready", 1, False), ("signed_out", 0, True)]:
            self.accounts = roster(host)
            self.auth = rc, json.dumps({"loggedIn": login}).encode()
            with self.subTest(host=host):
                info = await self.verify()
                self.assertFalse(info["available"])
                self.assertIn("默认", info["authIssue"])
                self.assertNotIn("refresh_limits", str(info["actions"]))
                self.assertFalse(info["sessions"])
                self.assertNotIn("limits", info)
                self.assertTrue(info["steps"])

    async def test_invalid_auth_response_is_unknown_not_logged_out(self):
        self.accounts = roster("ready")
        for auth in [(1,b'{"loggedIn":true}'), (0,b'{"loggedIn":"false"}'), (0,b"undisclosed"),
                     (1,b"[]"), cage._Transient("undisclosed")]:
            self.auth = auth
            info = await self.verify()
            self.assertFalse(info["available"])
            self.assertEqual(info["codeLogin"], "unknown")
            self.assertNotIn("未登录", info["authIssue"])

    async def test_unshared_directory_never_launches_here_but_login_can_be_checked(self):
        self.status["projects"] = []
        info = await self.verify()
        self.assertFalse(info["shared"] or info["available"])
        self.assertFalse(any("--here" in command for command in self.guest))
        self.assertIn("共享给 Cage", str(info["steps"]))
        self.assertIn("cage login", str(info["steps"]))

    async def test_unshared_directory_and_different_active_login_give_consistent_guidance(self):
        self.status["projects"] = []
        self.auth = 0, b'{"loggedIn":true}'
        info = await self.verify()
        self.assertNotIn("cage login", str(info))
        self.assertIn("默认账号", str(info["steps"]))
        self.assertIn("共享给 Cage", str(info["steps"]))
        self.assertNotIn("未登录", info["authIssue"])

    async def test_bad_mount_does_not_leak_actual_path(self):
        self.accounts = roster("ready")
        self.auth = 0, b'{"loggedIn":true}'
        self.mount = 0, b"/undisclosed\n"
        info = await self.verify()
        self.assertTrue(info["shared"])
        self.assertFalse(info["mounted"] or info["available"])
        self.assertIn("挂载", str(info["steps"]))
        self.assertNotIn("超时", str(info))
        self.assertNotIn("mountPending", info)
        self.assertIn("不一致", info["detail"])

    async def test_mount_timeout_does_not_mean_wrong_directory_or_bad_login(self):
        self.mount = cage._Transient("undisclosed")
        info = await self.verify()
        self.assertFalse(info["available"] or info["mounted"])
        self.assertTrue(info["mountPending"])
        row = next(r for r in info["checks"] if r["label"] == "项目挂载")
        self.assertEqual(row["status"], "unknown")
        self.assertIn("超时", row["detail"])
        self.assertIn("文件与文件夹", str(info["steps"]))
        self.assertIn("The Hivemind", str(info["steps"]))
        self.assertNotIn("重新共享", str(info["steps"]))
        self.assertIn("cage login", str(info["steps"]))
        self.assertEqual(info["desktopAccount"], "ready")
        self.guest.clear()
        self.accounts = roster("ready")
        self.auth = 0, b'{"loggedIn":true}'
        info = await self.verify(defer_mount=True)
        self.assertFalse(any("--here" in args for args in self.guest))
        self.assertTrue(info["mountPending"])
        self.assertFalse(info["available"])
        self.assertEqual(info["codeLogin"], "signed_in")
        self.assertNotIn("cage login", str(info))
        self.mount = 0, os.fsencode(self.work) + b"\n"
        info = await self.verify()
        self.assertTrue(info["mounted"] and info["available"])
        self.assertNotIn("mountPending", info)
        self.assertFalse(info["steps"])

    async def test_mount_request_timeout_does_not_stack_a_second_guest_access(self):
        self.accounts = roster("ready")
        self.mount = cage._Transient("undisclosed")
        with self.assertRaisesRegex(cage.CageError, "文件夹"):
            await cage._check_guest(self.work)
        self.assertEqual(sum("--here" in cmd for cmd in self.guest), 1)

    async def test_command_failure_cannot_claim_a_path_mismatch_or_timeout(self):
        self.mount = 1, b"undisclosed"
        info = await self.verify()
        self.assertFalse(info["available"] or info["mounted"])
        self.assertNotIn("mountPending", info)
        self.assertNotIn("不一致", info["detail"])
        self.assertNotIn("超时", info["detail"])
        self.assertIn("无法读取", info["detail"])

    async def test_closed_environment_never_starts_guest_processes(self):
        for update, presence in ((dict(vm_running=False), "asleep"), (dict(account_locked=True), "unknown"),
                                 (dict(network_open=False), "awake")):
            with self.subTest(update=update):
                original = self.status
                self.status = original | update
                info = await self.verify()
                self.status = original
                self.assertFalse(info["available"])
                self.assertEqual(info["cageDesktop"], presence)
                self.assertTrue(info["steps"])
                self.assertFalse(self.guest)

    async def test_unknown_roster_does_not_treat_a_guest_login_as_confirmation(self):
        self.accounts = {"accounts": [None]}
        self.auth = 0, b'{"loggedIn":true}'
        info = await self.verify()
        self.assertEqual(info["codeLogin"], "signed_in")
        self.assertEqual(info["desktopAccount"], "unknown")
        self.assertFalse(info["available"])
        self.assertIn("默认账号", info["authIssue"])
        self.assertNotIn("cage login", str(info))

    async def test_focus_checks_do_not_use_manual_probes(self):
        info = await cage.check_connection(str(self.work))
        self.assertEqual(info["desktopAccount"], "ready")
        self.assertIn("未登录", info["authIssue"])
        self.assertFalse(self.guest)
