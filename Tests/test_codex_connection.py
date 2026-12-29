"""Read-only Codex diagnostics with an isolated, allowlisted app-server double."""
import asyncio
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import AsyncMock, patch
import uuid

from adapters import codex


class CodexConnection(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root = str(base / "project")
        Path(self.root).mkdir()
        self.tid = str(uuid.uuid4())
        self.answers = {
            "account/read": dict(requiresOpenaiAuth=True, userId="private-user",
                                 workspaceRouting=dict(chatgptAccountId="private-account",
                                                       backendOrigin="https://private-host.invalid",
                                                       accountRoutingOverride="NO_CONSTRAINT"),
                                 account=dict(type="chatgpt", email="private-mail@example.invalid",
                                              workspaceName="private-workspace", planType="enterprise")),
            "model/list": {"data": [
                dict(model="current", displayName="Model", isDefault=True),
                dict(model="private-hidden", hidden=True)]},
            "thread/list": {"data": [
                dict(id=self.tid, cwd=self.root, name="会话", model="current",
                     historyMode="paginated", preview="private-preview"),
                dict(id=str(uuid.uuid4()), cwd=str(base), name="private-other-dir"),
                dict(id=str(uuid.uuid4()), cwd=self.root, archived=True, name="private-old"),
                dict(id=str(uuid.uuid4()), cwd=self.root, parentThreadId=self.tid, name="private-child")]},
        }
        self.calls = []
        self.rpc = SimpleNamespace(workspace=self.root, home=base, start=AsyncMock(), close=AsyncMock(),
                                   call=self.respond)
        self.server = self.enterContext(patch.object(codex, "_RPC", return_value=self.rpc))

    async def respond(self, method, params, *args, **kwargs):
        self.calls.append((method, params))
        self.assertIn(method, self.answers)
        answer = self.answers[method]
        if isinstance(answer, BaseException):
            raise answer
        return answer

    async def probe(self):
        self.calls.clear()
        self.rpc.close.reset_mock()
        result = await codex.test_connection(self.root)
        self.assertNotIn("private-", json.dumps(result))
        self.assertNotIn("enterprise", str(result))
        self.assertEqual(result["actions"], [])
        self.assertTrue(result["detail"])
        self.assertTrue(result["checks"])
        for row in result["checks"]:
            self.assertEqual(set(row), {"label", "status", "detail"})
            self.assertIn(row["status"], {"ok", "warn", "fail", "unknown"})
            self.assertTrue(row["label"] and row["detail"])
        self.rpc.close.assert_awaited_once()
        return result

    async def test_account_scope_and_catalog_without_turns_or_token_refresh(self):
        result = await self.probe()
        self.assertTrue(result["available"])
        self.assertEqual(result["models"], [{"id": "current", "label": "Model"}])
        self.assertEqual(result["defaultModel"], "current")
        self.assertTrue(all(r["status"] == "ok" for r in result["checks"]))
        self.assertEqual(result["steps"], [])
        self.assertEqual(self.calls[0], ("account/read", {"refreshToken": False}))
        self.assertEqual(dict(self.calls)["model/list"], {"limit": 100, "includeHidden": False})
        if codex.wincli.IS_WINDOWS:
            self.assertEqual(len(self.calls), 2)
            self.assertEqual(result["sessions"], [])
        else:
            self.assertEqual(len(self.calls), 3)
            scope = dict(self.calls)["thread/list"]
            self.assertEqual(scope["cwd"], self.root)
            self.assertIs(scope["archived"], False)
            self.assertIs(scope["currentAccountOnly"], True)
            self.assertIs(scope["useStateDbOnly"], True)
            self.assertEqual(result["sessions"], [
                dict(id=self.tid, label="会话", model="current", status="可接续",
                     mode="可接续 · 受限模式", queueable=False)])

    async def test_missing_login_or_unverified_status_omits_sessions_and_invalidates_quota(self):
        for account, expected in (
                (dict(requiresOpenaiAuth=True, account=None), "fail"),
                (dict(requiresOpenaiAuth=True), "fail"),
                (dict(requiresOpenaiAuth=True, account={"type": "private-future"}), "unknown"),
                (dict(requiresOpenaiAuth=1, account={"type": "chatgpt"}), "unknown"),
                (dict(account={"type": "chatgpt"}), "unknown"),
                (["private-malformed"], "unknown"),
                (ValueError("private-payload"), "unknown"),
                (codex.CodexError("private-auth"), "unknown")):
            with self.subTest(account=account):
                self.answers["account/read"] = account
                result = await self.probe()
                self.assertFalse(result["available"])
                self.assertIs(result["clearAccount"], True)
                self.assertEqual(result["checks"][-1]["status"], expected)
                self.assertIn("codex login", " ".join(result["steps"]))
                self.assertFalse(result["models"] or result["sessions"])
                self.assertEqual(self.calls, [("account/read", {"refreshToken": False})])

    async def test_external_auth_and_custom_providers_do_not_require_chatgpt(self):
        for kind in (None, "apiKey", "amazonBedrock", "gcp"):
            with self.subTest(kind=kind):
                self.answers["account/read"] = dict(requiresOpenaiAuth=kind == "apiKey",
                                                     account={"type": kind} if kind else None)
                result = await self.probe()
                self.assertTrue(result["available"])
                self.assertFalse(result.get("clearAccount"))
                self.assertFalse(result["steps"])
                self.assertNotIn("未登录", str(result["checks"]))

    async def test_invalid_workspace_does_not_start_a_cli(self):
        result = await codex.test_connection("private-relative-project")
        self.assertFalse(result["available"])
        self.assertNotIn("private-", str(result))
        self.assertIn("目录", " ".join(result["steps"]))
        self.server.assert_not_called()

    async def test_start_failure_suggests_cli_check_without_showing_diagnostics(self):
        self.rpc.start.side_effect = codex.CodexError("private-startup")
        result = await self.probe()
        self.assertFalse(result["available"])
        self.assertEqual(result["checks"][-1]["status"], "fail")
        self.assertIn("codex --version", " ".join(result["steps"]))
        self.assertFalse(self.calls)

    async def test_slow_catalog_is_distinct_from_account_failure(self):
        self.answers["model/list"] = TimeoutError()
        result = await self.probe()
        self.assertEqual(result["checks"][-1]["status"], "unknown")
        self.assertIn("超时", result["detail"])
        self.assertFalse(result.get("clearAccount"))
        self.assertNotIn("thread/list", dict(self.calls))

    async def test_unusable_catalog_never_claims_success_or_returns_raw_values(self):
        for reply in (codex.CodexError("private-model"), {}, {"data": [{"model": "private-hidden", "hidden": True}]},
                      {"data": [{"model": {"secret": "private-object"}}]}, {"data": None}):
            with self.subTest(reply=reply):
                self.answers["model/list"] = reply
                result = await self.probe()
                self.assertFalse(result["available"])
                self.assertFalse(result["models"] or result["sessions"])
                self.assertEqual(result["checks"][-1]["status"], "fail")
                self.assertIn("模型", " ".join(result["steps"]))

    @unittest.skipIf(codex.wincli.IS_WINDOWS, "Windows never lists external sessions")
    async def test_project_session_error_is_distinct_from_no_history(self):
        self.answers["thread/list"] = {"data": []}
        result = await self.probe()
        self.assertTrue(result["available"])
        self.assertFalse(result["sessions"])
        for reply in (codex.CodexError("private-thread"), {"error": "private-message"},
                      {"data": [dict(id=self.tid, cwd=self.root, model={"value": "private-object"})]}):
            with self.subTest(reply=reply):
                self.answers["thread/list"] = reply
                result = await self.probe()
                self.assertFalse(result["available"])
                self.assertFalse(result["sessions"])
                self.assertIn("会话", result["detail"])
                self.assertTrue(result["steps"])

    async def test_cancellation_closes_the_probe(self):
        self.answers["account/read"] = asyncio.CancelledError()
        with self.assertRaises(asyncio.CancelledError):
            await codex.test_connection(self.root)
        self.rpc.close.assert_awaited_once()
        self.assertEqual(self.calls, [("account/read", {"refreshToken": False})])

    async def test_regular_discovery_keeps_its_quota_read_without_login_probe(self):
        self.answers["account/rateLimits/read"] = dict(rateLimits={"primary": {"usedPercent": 23}})
        info = await codex.discover(self.root)
        self.assertTrue(info["available"])
        self.assertEqual(info["limits"], [{"name": "主要额度", "percent": 23}])
        self.assertNotIn("account/read", dict(self.calls))
        self.assertNotIn("checks", info)
        self.assertEqual(info["defaultModel"], "current")
        self.rpc.close.assert_awaited_once()

    async def test_windows_probe_never_reads_desktop_sessions(self):
        with patch.object(codex.wincli, "IS_WINDOWS", True), \
                patch.object(codex.wincli, "is_local_absolute", side_effect=lambda p: Path(p).is_absolute()):
            result = await self.probe()
        self.assertTrue(result["available"])
        self.assertFalse(result["sessions"])
        self.assertIn("专属会话", str(result["checks"]))
        self.assertEqual([m for m, _ in self.calls], ["account/read", "model/list"])
