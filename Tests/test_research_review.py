"""Synthetic GitHub metadata only. No external services or project files."""
from contextlib import redirect_stdout
import importlib.util
from io import StringIO
from pathlib import Path
import ssl
import unittest
from unittest.mock import Mock, patch
from urllib.parse import parse_qs, urlsplit


spec = importlib.util.spec_from_file_location(
    "research_review", Path(__file__).resolve().parents[1] / "Tools/research_review.py")
review = importlib.util.module_from_spec(spec)
spec.loader.exec_module(review)


def response(status=200, sha="a" * 40, *, body=None, **headers):
    reply = Mock(status=status)
    reply.__enter__ = lambda self: self
    reply.__exit__ = lambda *args: None
    reply.getheader.side_effect = {"Content-Type": "application/json", **headers}.get
    if body is None:
        body = ('[{"sha":"%s","commit":{"message":"REMOTE_TEXT"}}]' % sha).encode()
    reply.read.side_effect = lambda n: body[:n]
    return reply


class ResearchReview(unittest.TestCase):
    def setUp(self):
        self.connect = self.enterContext(patch.object(review.http.client, "HTTPSConnection"))
        self.client = self.connect.return_value
        self.enterContext(patch.object(review, "tls_context",
                                       return_value=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)))

    def invoke(self, args, replies=()):
        self.client.getresponse.side_effect = replies
        out = StringIO()
        with redirect_stdout(out):
            code = review.main(args)
        self.assertNotIn("REMOTE_TEXT", out.getvalue())
        return code, out.getvalue()

    def test_explicit_opt_in_only(self):
        code, text = self.invoke([])
        self.assertEqual(code, 0)
        for word in ("策略", "证据", "能耗", "反例", "待验证", "___"):
            self.assertIn(word, text)
        for args in (["--help"], ["--ch"], ["--check", "other"], ["--check", "--check"]):
            self.invoke(args)
        self.connect.assert_not_called()

    def test_path_history_not_repository_head_and_no_credentials(self):
        count = len(review.SOURCES)
        code, text = self.invoke(["--check"], [response() for _ in range(2 * count)])
        self.assertEqual(code, 0)
        self.assertEqual(text.count("无变化"), count)
        self.assertEqual(self.connect.call_count, count * 2)
        for call in self.connect.call_args_list:
            self.assertEqual(call.args, ("api.github.com",))
            self.assertGreater(call.kwargs["timeout"], 0)
            self.assertTrue(call.kwargs["context"].check_hostname)
        calls = iter(self.client.request.call_args_list)
        for source in review.SOURCES:
            for ref in (source.pin, None):
                call = next(calls)
                method, path = call.args
                self.assertEqual((method, urlsplit(path).path), ("GET", f"/repos/{source.repo}/commits"))
                expected = {"path": [source.path], "per_page": ["1"]}
                if ref:
                    expected["sha"] = [ref]
                self.assertEqual(parse_qs(urlsplit(path).query), expected)
                self.assertLessEqual(set(call.kwargs["headers"]),
                                     {"User-Agent", "Accept", "Connection", "X-GitHub-Api-Version"})

    def test_changed_path_or_deletion_uses_head_at_observed_commit(self):
        replies = []
        for index, _ in enumerate(review.SOURCES):
            replies.extend([response(), response(sha="b" * 40), response(404 if index == 0 else 200)])
        code, text = self.invoke(["--check"], replies)
        self.assertEqual(code, 0)
        self.assertIn("路径缺失", text)
        self.assertEqual(text.count("变动待审"), len(review.SOURCES) - 1)
        self.assertEqual(self.connect.call_count, review.MAX_REQUESTS)
        for i, source in enumerate(review.SOURCES):
            call = self.client.request.call_args_list[i * 3 + 2]
            self.assertEqual(call.args, ("HEAD", f"/repos/{source.repo}/contents/{source.path}?ref={'b' * 40}"))
            replies[i * 3 + 2].read.assert_not_called()

    def test_unknown_invalid_or_truncated_is_not_a_verdict(self):
        for first in (response(302, Location="https://untrusted.invalid/REMOTE_TEXT"),
                      response(404), response(500), TimeoutError("REMOTE_TEXT"),
                      response(body=b"[]"), response(body=b"null"), response(body=b"{}"),
                      response(body=b"broken"), response(sha="../REMOTE_TEXT"),
                      response(body=b" " * (review.MAX_BYTES + 1)),
                      response(**{"Content-Length": "9999999"}),
                      response(**{"Content-Type": "text/html"})):
            with self.subTest(first=first), patch.object(review, "SOURCES", review.SOURCES[:1]):
                self.client.reset_mock()
                code, text = self.invoke(["--check"], [first])
                self.assertNotEqual(code, 0)
                self.assertIn("检查失败", text)
                self.assertNotIn("无变化", text)
                self.assertNotIn("路径缺失", text)
                self.assertEqual(self.client.request.call_count, 1)

    def test_rate_limit_exhaustion_stops_all_following_requests(self):
        for first in (response(403), response(429), response(**{"X-RateLimit-Remaining": "0"})):
            with self.subTest(first=first):
                self.client.reset_mock()
                code, text = self.invoke(["--check"], [first])
                self.assertNotEqual(code, 0)
                self.assertIn("限频", text)
                self.assertEqual(self.client.request.call_count, 1)

    def test_unconfirmed_change_is_neither_a_deletion_nor_a_positive_review(self):
        with patch.object(review, "SOURCES", review.SOURCES[:1]):
            head = response(405)
            code, text = self.invoke(["--check"], [response(), response(sha="f" * 40), head])
        self.assertEqual(code, 1)
        self.assertIn("检查失败", text)
        self.assertNotIn("变动待审", text)
        self.assertNotIn("路径缺失", text)
        head.read.assert_not_called()

    def test_request_limit_and_deadline_stop_before_dispatch(self):
        with patch.object(review, "MAX_REQUESTS", 1):
            code, text = self.invoke(["--check"], [response()])
        self.assertEqual((code, self.connect.call_count), (1, 1))
        self.assertIn("未检查", text)
        self.connect.reset_mock()
        with patch.object(review, "monotonic", side_effect=[0, 100]):
            code, text = self.invoke(["--check"])
        self.assertEqual((code, self.connect.call_count), (1, 0))
        self.assertIn("时间或请求上限", text)


if __name__ == "__main__":
    unittest.main()
