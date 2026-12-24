"""Simulated Antigravity client receipts. No contact with a running agent."""
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import uuid

from adapters import gravity as g
from adapters.gravity_events import RECEIPT_SIZE, parse_steps


def clipped(text):
    """The desktop caps each side at 2048 UTF-8 bytes without splitting a code point."""
    data = text.encode()
    first = data[:2048].decode(errors="ignore")
    last = data[-2048:].decode(errors="ignore")
    missing = len(data) - len((first + last).encode())
    assert missing > 0
    return first + f"\n<truncated {missing} bytes>\n" + last


def ask(text, *, cut=True, step=0):
    raw = ("<USER_REQUEST>\n" + text + "\n</USER_REQUEST>\n"
           "<ADDITIONAL_METADATA>\nlocal time\n</ADDITIONAL_METADATA>")
    return dict(step_index=step, type="USER_INPUT", status="DONE",
                content=clipped(raw) if cut else raw, truncated_fields=["content"] if cut else [])


def reply(step=54, body="交付完成", cut=False):
    return dict(step_index=step, type="PLANNER_RESPONSE", status="DONE",
                content=clipped(body) if cut else body, truncated_fields=["content"] if cut else [])


class GravityReceipt(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = str(Path(tmp.name).resolve())
        self.items = []
        self.info = dict(project="test", steps=55, status="done")
        self.cid = str(uuid.uuid4())
        self.goal = "私密目标" + "界" * 1000 + "👋" * 26 + "尾" * 1001 + "\n"

    def read(self, *rows):
        data = "\n".join(json.dumps(r) for r in rows).encode()
        return parse_steps(data, self.root, Mock())

    async def begin(self, text, *, existing=False):
        agent = g.Adapter(self.root, {"session": self.cid if existing else ""}, self.items.append)
        link = SimpleNamespace(project_id="test", legacy=False)
        sent = []

        async def submit(_, request):
            sent.append(request)
            return dict(conversation_id=self.cid, request_id=request["request_id"],
                        status="accepted", baseline=3 if existing else 0)

        with patch.object(g, "_connected", return_value=[(link, {"followup_as_user": True})]), \
                patch.object(g, "baseline", return_value=3), patch.object(g, "_call", submit):
            agent._current = await agent._send(text)
        self.assertEqual(len(sent), 1)
        self.assertLessEqual(len(sent[0]["prompt"]), 12000)
        return agent, sent[0]["prompt"]

    async def test_clipped_utf8_wrapped_goal_confirms_exactly_one_accepted_turn(self):
        agent, sent = await self.begin(self.goal)
        self.assertEqual(len(sent), len(self.goal) + RECEIPT_SIZE)
        self.assertTrue(sent.startswith(self.goal))
        call = dict(step_index=3, type="PLANNER_RESPONSE", status="DONE", tool_calls=[
            dict(name="write_file", args={"Path": self.root + "/test.py", "Content": "private"})])
        pending = self.read(ask(sent), call)
        self.assertIsNone(agent._advance(dict(self.info, status="running"), pending))
        self.assertEqual([i["path"] for i in self.items if i["type"] == "change"], ["test.py"])
        answer = self.read(reply())
        self.assertIsNone(agent._advance(dict(self.info, steps=54), pending + answer))
        self.assertEqual(agent._advance(self.info, pending + answer), "交付完成")
        self.assertTrue(agent._current.done)
        for secret in ["私密目标", "private", sent[-32:]]:
            self.assertNotIn(secret, repr((self.items, pending, agent._current)))

    async def test_followup_cannot_match_old_answer_or_another_tag(self):
        first, old = await self.begin(self.goal)
        second, fresh = await self.begin(self.goal, existing=True)
        self.assertNotEqual(old, fresh)
        events = self.read(ask(old), reply(step=1), ask(fresh, step=3), reply())
        self.assertEqual(second._advance(self.info, events), "交付完成")
        self.assertEqual(second._current.input_index, 3)
        with self.assertRaisesRegex(g.Problem, "回执"):
            first._advance(self.info, self.read(ask(fresh), reply()))

    async def test_unverified_terminal_clips_never_deliver_or_wait_for_another_change(self):
        agent, sent = await self.begin(self.goal)
        record = ask(sent)
        cases = [
            dict(record, truncated_fields=[]),
            dict(record, content=record["content"].replace("私密目标", "错误目标")),
            dict(record, content=record["content"].replace("尾", "头")),
            dict(record, content=record["content"].replace("truncated ", "truncated 1")),
            dict(record, content=record["content"].replace("truncated ", "unknown ")),
            dict(record, content=None),
        ]
        for row in cases:
            with self.assertRaisesRegex(g.Problem, "回执"):
                agent._advance(self.info, self.read(row, reply()))
            self.assertFalse(agent._current.done)

    async def test_exact_full_bound_and_unclipped_inputs(self):
        cap = 12000 - RECEIPT_SIZE
        agent, sent = await self.begin("界" * cap)
        self.assertEqual(len(sent), 12000)
        self.assertEqual(agent._advance(self.info, self.read(ask(sent), reply())), "交付完成")
        for task in ("短任务", "引用 <USER_REQUEST>别处</USER_REQUEST>", self.goal):
            agent, sent = await self.begin(task)
            self.assertEqual(agent._advance(self.info, self.read(ask(sent, cut=False), reply())), "交付完成")

    async def test_same_user_input_twice_or_another_project_cannot_be_attributed(self):
        agent, sent = await self.begin(self.goal)
        with self.assertRaisesRegex(g.Problem, "其他项目"):
            agent._advance(dict(self.info, project="other"), self.read(ask(sent), reply()))
        with self.assertRaisesRegex(g.Problem, "其他输入"):
            agent._advance(self.info, self.read(ask(sent), ask(sent, step=2), reply()))
        self.assertFalse(agent._current.done)

    async def test_client_clipped_public_reply_is_labeled_as_excerpt(self):
        agent, sent = await self.begin(self.goal)
        body = "已完成" + "说明" * 1000 + "请核对"
        result = agent._advance(self.info, self.read(ask(sent), reply(body=body, cut=True)))
        self.assertIn("节选", result.splitlines()[0])
        self.assertIn("已完成", result)
        self.assertTrue(result.endswith("请核对"))
        self.assertNotIn(body, result)
