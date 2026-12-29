"""Model discovery and exact Cage CLI pins, with no live account calls."""

import json
import os
from pathlib import Path
import sys
import tempfile
import textwrap
import unittest
from unittest.mock import patch

from adapters import cage, cage_models


SID = "70d93a27-c9cb-4bc3-a9ef-73683fc07fbd"


def envelope(rows, request_id=None):
    return json.dumps({"type": "control_response", "response": {
        "subtype": "success", "request_id": request_id or json.loads(cage_models.REQUEST)["request_id"],
        "response": {"account": {"email": "private@example.test"}, "models": rows}}}).encode()


class CageModels(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        self.workspace = self.root / "guest workspace"
        self.workspace.mkdir()
        self.enterContext(patch.dict(os.environ, {"SWARM_STUDIO_HOME": str(self.root / "state")}))
        self.status = dict(ready=True, vm_running=True, network_open=True, projects=[str(self.workspace)])
        roster = dict(default_account="test", accounts=[dict(id="test", enabled=True, status="ready")])
        self.enterContext(patch.object(cage, "_agent", side_effect=lambda name:
                                      self.status if name == "status" else roster))
        self.enterContext(patch.object(cage, "_host_tools", return_value=(self.root, {})))
        self.command = self.enterContext(patch.object(cage, "_short"))
        self.cli = self.root / "fake-cage"
        self.enterContext(patch.object(cage, "_binary", return_value=str(self.cli)))

    async def test_guest_catalog_uses_only_initialize_and_safe_resolved_models(self):
        payload = envelope([
            {"value": "default", "resolvedModel": "claude-opus-5-5", "description": "private"},
            {"value": "opus", "resolvedModel": "claude-opus-5-5", "displayName": "private"},
            {"value": "sonnet", "resolvedModel": "claude-sonnet-5-6"},
            {"value": "claude-sonnet-4-6"}, {"value": "claude-sonnet-4-6"},
            {"value": "haiku", "resolvedModel": "claude-haiku-private"},
            {"value": "fable", "resolvedModel": "claude-fable-5-2\nprivate"}, None,
        ])
        stray = envelope([{"value": "claude-haiku-3-5"}], request_id="other")
        self.command.return_value = (0, b"diagnostic\n" + stray + b"\n" + payload)
        info = await cage.discover(str(self.workspace))
        self.assertTrue(info["available"])
        self.command.assert_awaited_once()
        args = self.command.await_args.args[0]
        self.assertEqual(args[:4], ["run", "--workdir", "/tmp", "claude"])
        for option in ("--no-session-persistence", "--safe-mode", "--restricted", "--strict-mcp-config"):
            self.assertIn(option, args)
        self.assertNotIn("--resume", args)
        self.assertEqual(args[args.index("--tools")+1], "")
        request = json.loads(self.command.await_args.kwargs["data"])
        self.assertEqual(request["type"], "control_request")
        self.assertEqual(request["request"], {"subtype": "initialize"})
        models = {m["id"]: m for m in info["models"]}
        self.assertEqual(len(models), len(info["models"]))
        self.assertNotIn("private", str(info))
        self.assertNotIn("claude-haiku-3-5", models)
        self.assertEqual(models[""]["resolved"], "claude-opus-5-5")
        self.assertEqual(models["opus"]["resolved"], "claude-opus-5-5")
        self.assertEqual(models["opus"]["source"], "alias")
        self.assertEqual(models["claude-opus-5-5"]["source"], "cage")
        self.assertEqual(models["claude-opus-5-6"]["source"], "official")
        self.assertEqual(models["claude-sonnet-5-6"]["source"], "cage")
        self.assertEqual(models["claude-sonnet-4-6"]["label"], "Claude Sonnet 4.6")
        self.assertNotIn("resolved", models["haiku"])
        self.assertIn("账号", info["modelNote"])

    async def test_catalog_failure_keeps_official_versions_and_no_unshared_probe(self):
        self.command.side_effect = [cage.CageError("timeout"), (1, b"private"), (0, b"invalid")]
        for _ in range(3):
            info = await cage.discover(str(self.workspace))
            self.assertTrue(info["available"])
            choices = {m["id"]: m for m in info["models"]}
            for model in ("claude-opus-5-5", "claude-opus-5-6", "claude-sonnet-5-5", "claude-sonnet-5-6"):
                self.assertEqual(choices[model]["source"], "official")
            self.assertTrue({"", "opus", "sonnet", "fable", "haiku"} <= choices.keys())
            self.assertNotIn("private", str(info))
        self.command.reset_mock()
        self.status.update(projects=[])
        self.assertFalse((await cage.discover(str(self.workspace)))["available"])
        self.command.assert_not_awaited()

    def test_explicit_versions_custom_and_auto(self):
        for model in (*cage_models.OFFICIAL, *cage_models.ALIASES, "claude-sonnet-4-6[1m]", "claude-custom-id"):
            args = cage._command({"model": model}, SID)
            self.assertEqual(args[args.index("--model") + 1], model)
            self.assertEqual(args[args.index("--resume") + 1], SID)
            self.assertNotIn("--fallback-model", args)
        self.assertNotIn("--model", cage._command({"model": ""}, SID))
        for model in ("--model", "claude-opus-5-6 --resume", "5.6", "gpt-5.6", "claude-opus-5-5\n", []):
            with self.assertRaises(cage.CageError):
                cage._command({"model": model}, "")

    async def test_new_resume_and_change_pin_with_real_stdio(self):
        self.command.return_value = (0, os.fsencode(self.workspace) + b"\n")
        self.cli.write_text("#!" + sys.executable + "\n" + textwrap.dedent("""
            import json, sys
            args = sys.argv[1:]
            request = json.loads(sys.stdin.readline())
            pin = args[args.index("--model") + 1]
            sid = "70d93a27-c9cb-4bc3-a9ef-73683fc07fbd"
            assert pin == request["message"]["content"]
            if request["session_id"]:
                assert args[args.index("--resume") + 1] == request["session_id"] == sid
            else:
                assert "--resume" not in args
            print(json.dumps(dict(type="system", subtype="init", model=pin, session_id=sid)))
            print(json.dumps(dict(type="result", subtype="success", result=pin, session_id=sid, is_error=False)))
        """))
        self.cli.chmod(0o700)
        adapter = cage.Adapter(str(self.workspace), {"model": "claude-opus-5-6"}, lambda _: None)
        for _ in range(2):
            self.assertEqual(await adapter.run("claude-opus-5-6"), "claude-opus-5-6")
            self.assertEqual(cage._known(self.workspace)[SID]["model"], "claude-opus-5-6")
        resumed = cage.Adapter(str(self.workspace), {"model": "claude-opus-5-5", "session": SID}, lambda _: None)
        self.assertEqual(await resumed.run("claude-opus-5-5"), "claude-opus-5-5")
        self.assertEqual(cage._known(self.workspace)[SID]["model"], "claude-opus-5-5")

    def test_reject_different_main_release_but_allow_children_and_aliases(self):
        stream = cage._Stream(self.workspace, lambda _: None, requested="claude-opus-5-6")
        stream.feed({"type": "system", "subtype": "init", "model": "claude-opus-5-6", "session_id": SID})
        frame = {"type": "assistant", "message": {"model": "claude-opus-5-5"}}
        stream.feed(dict(frame, parent_tool_use_id="child"))
        with self.assertRaisesRegex(cage.CageError, "claude-opus-5-6.*claude-opus-5-5"):
            stream.feed(frame)
        stream = cage._Stream(self.workspace, lambda _: None, requested="opus")
        stream.feed(frame)
        self.assertEqual(stream.model, "claude-opus-5-5")
        self.assertFalse(cage_models.mismatch("claude-sonnet-4-6[1m]", "claude-sonnet-4-6"))
        self.assertFalse(cage_models.mismatch("claude-opus-4-1", "claude-opus-4-1-20250805"))
