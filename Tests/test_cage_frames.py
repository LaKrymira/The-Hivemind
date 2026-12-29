"""Offline Claude Code stream boundaries. All frames are synthetic fixtures."""
from pathlib import Path
import unittest

from adapters import cage


SESSION = "3b77c60f-b681-487e-8320-802f3d36ef81"
OTHER = "ec798ac1-0126-48a2-934d-729c83aece19"


def reply(text, **fields):
    message = dict(role="assistant", id="msg_1", stop_reason="end_turn",
                   content=[dict(type="text", text=text)])
    return dict(type="assistant", session_id=SESSION, message=message) | fields


def receipt(text=""):
    return dict(type="result", session_id=SESSION, subtype="success", result=text,
                is_error=False, terminal_reason="completed", stop_reason="end_turn")


class Frames(unittest.TestCase):
    def start(self):
        self.events = []
        stream = cage._Stream(Path("/tmp"), self.events.append)
        stream.feed(dict(type="system", subtype="init", session_id=SESSION))
        return stream

    def test_unreadable_progress_cannot_abort_or_certify_an_answer(self):
        broken = [dict(type="stream_event", event="incomplete"),
                  dict(type="stream_event", event=dict(type="content_block_delta", delta=42)),
                  dict(type="assistant", message=dict(role="assistant",content=5))]
        for frame in broken:
            with self.subTest(kind=frame["type"]):
                stream = self.start()
                stream.feed(reply("prior"))
                stream.feed(frame)
                stream.feed(receipt("verified"))
                self.assertEqual(stream.answer(0), "verified")
                stream = self.start()
                stream.feed(reply("prior"))
                stream.feed(frame)
                stream.feed(receipt())
                with self.assertRaises(cage.CageError):
                    stream.answer(0)

    def test_foreign_frames_cannot_publish_text_change_login_or_charge_the_main_turn(self):
        for scope in (dict(isSidechain=True), dict(parent_tool_use_id="child"),
                      dict(session_id=OTHER), dict(parent_tool_use_id=["malformed"])):
            with self.subTest(scope=scope):
                stream = self.start()
                hidden = reply("private") | scope
                hidden["message"]["usage"] = dict(input_tokens=90)
                stream.feed(hidden)
                stream.feed(hidden | dict(error="authentication_failed"))
                stream.feed(dict(type="stream_event", session_id=SESSION, event=dict(
                    type="content_block_delta", delta=dict(type="text_delta", text="private"))) | scope)
                stream.feed(dict(type="rate_limit_event", session_id=SESSION,
                                 rate_limit_info=dict(status="rejected")) | scope)
                stream.feed(receipt("public") | dict(usage=dict(input_tokens=3, output_tokens=2)))
                self.assertEqual(stream.answer(0), "public")
                self.assertNotIn("private", str(self.events))
                self.assertEqual([e for e in self.events if e["type"] == "usage"],
                                 [dict(type="usage", scope="turn", input=3, output=2, total=5)])

    def test_replayed_history_cannot_complete_a_resumed_turn(self):
        for marker in ("isReplay", "is_replay"):
            with self.subTest(marker=marker):
                stream = self.start()
                stream.feed(reply("old") | {marker: True})
                stream.feed(receipt("old") | {marker: True, "total_cost_usd": 4.0})
                stream.feed(receipt())
                with self.assertRaises(cage.CageError):
                    stream.answer(0)
                self.assertFalse(any(e["type"] in ("usage", "delta") for e in self.events))

    def test_synthetic_diagnostics_are_not_answers_or_public_deltas(self):
        for flag, nested in ((dict(isApiErrorMessage=True), {}), (dict(is_error=True), {}),
                             ({}, dict(is_error=True)), ({}, dict(model="<synthetic>")),
                             ({}, dict(error="authentication_failed"))):
            with self.subTest(flag=flag, nested=nested):
                stream = self.start()
                frame = reply("private diagnostic", **flag)
                frame["message"].update(nested)
                stream.feed(frame)
                stream.feed(receipt())
                expected = cage.LoginRequired if nested.get("error") else cage.CageError
                with self.assertRaises(expected) as raised:
                    stream.answer(0)
                self.assertNotIn("private", str(raised.exception))
                self.assertNotIn("private", str(self.events))

    def test_closing_markers_preserve_one_complete_reply_without_replaying_tokens(self):
        stream = self.start()
        stream.feed(dict(type="stream_event", session_id=SESSION, event=dict(
            type="content_block_delta", delta=dict(type="text_delta", text="answer"))))
        stream.feed(reply("answer"))
        for event in (dict(type="content_block_stop", index=0),
                      dict(type="message_delta", delta=dict(stop_reason="end_turn", stop_sequence=None),
                           usage=dict(output_tokens=1)), dict(type="message_stop")):
            stream.feed(dict(type="stream_event", session_id=SESSION, event=event))
        stream.feed(receipt())
        self.assertEqual(stream.answer(0), "answer")
        self.assertEqual([e["text"] for e in self.events if e["type"] == "delta"], ["answer"])

    def test_new_tool_or_content_and_conflicting_stops_invalidate_an_earlier_reply(self):
        tool = reply("prelude")
        tool["message"]["content"].append(dict(type="tool_use", name="Grep", id="search"))
        wrong_role = reply("private user text")
        wrong_role["message"]["role"] = "user"
        for frame in (tool, wrong_role,
                      dict(type="stream_event", event=dict(type="message_stop", delta=dict(text="late"))),
                      dict(type="stream_event", event=dict(type="content_block_start")),
                      *(dict(type="stream_event", event=dict(type="message_delta", delta=dict(stop_reason=reason)))
                        for reason in ("tool_use", "max_tokens", "refusal"))):
            with self.subTest(frame=frame):
                stream = self.start()
                stream.feed(reply("previous"))
                stream.feed(frame)
                stream.feed(receipt())
                with self.assertRaises(cage.CageError):
                    stream.answer(0)
                self.assertNotIn("private user text", str(self.events))

    def test_wrong_session_receipt_is_rejected_before_publication_or_metering(self):
        stream = self.start()
        stream.feed(reply("previous"))
        with self.assertRaises(cage.CageError):
            stream.feed(receipt("foreign") | dict(session_id=OTHER, total_cost_usd=2))
        with self.assertRaises(cage.CageError):
            stream.answer(0)
        self.assertFalse(any(e["type"] == "usage" for e in self.events))
