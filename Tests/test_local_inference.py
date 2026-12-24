"""local 适配器离线单测：只使用 asyncio 本机假 HTTP 服务，不连接真实模型。"""
import asyncio
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "Engine"))

from adapters import local  # noqa: E402

KEY = "sk-test-KEY-123"
SECRET = "SERVER-SECRET-TEXT"


def chunk(data: bytes) -> bytes:
    return b"%x\r\n" % len(data) + data + b"\r\n"


def sse(obj) -> bytes:
    text = obj if isinstance(obj, str) else json.dumps(obj, ensure_ascii=False)
    return b"data: " + text.encode() + b"\n\n"


def delta(text=None, **extra):
    d = dict(extra)
    if text is not None:
        d["content"] = text
    return {"choices": [{"index": 0, "delta": d, "finish_reason": None}]}


SSE_HEAD = (b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\n"
            b"Transfer-Encoding: chunked\r\n\r\n")


def raw_reply(status: int, body: bytes, ctype="application/json", extra=b""):
    async def handler(req, reader, writer):
        writer.write(b"HTTP/1.1 %d X\r\nContent-Type: %s\r\nContent-Length: %d\r\n%s\r\n"
                     % (status, ctype.encode(), len(body), extra) + body)
        await writer.drain()
    return handler


def echo_chat():
    """非流式回答：回显最后一条用户消息，附带 reasoning_content（必须被忽略）。"""
    async def handler(req, reader, writer):
        last = req["json"]["messages"][-1]["content"]
        body = json.dumps({
            "choices": [{"message": {"role": "assistant", "content": "答:" + last,
                                     "reasoning_content": "hidden-plan"}}],
            "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
        }, ensure_ascii=False).encode()
        await raw_reply(200, body)(req, reader, writer)
    return handler


class FakeServer:
    def __init__(self, *handlers):
        self.handlers = list(handlers)
        self.requests = []
        self.writers = []
        self.closed = asyncio.Event()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._serve, "127.0.0.1", 0)
        port = self.server.sockets[0].getsockname()[1]
        self.base = f"http://127.0.0.1:{port}/v1"
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        for w in self.writers:
            w.close()
        try:
            await asyncio.wait_for(self.server.wait_closed(), 2)
        except asyncio.TimeoutError:
            pass

    async def _serve(self, reader, writer):
        self.writers.append(writer)
        try:
            head = await reader.readuntil(b"\r\n\r\n")
            lines = head.decode().split("\r\n")
            method, path, _ = lines[0].split(" ")
            headers = {}
            for line in lines[1:]:
                if line:
                    k, _, v = line.partition(":")
                    headers[k.strip().lower()] = v.strip()
            n = int(headers.get("content-length", "0"))
            body = await reader.readexactly(n) if n else b""
            req = {"method": method, "path": path, "headers": headers,
                   "json": json.loads(body) if body else None}
            self.requests.append(req)
            handler = self.handlers.pop(0) if len(self.handlers) > 1 else self.handlers[0]
            await handler(req, reader, writer)
        except (ConnectionError, asyncio.IncompleteReadError):
            pass
        finally:
            writer.close()


async def until_client_gone(reader):
    try:
        await reader.read()  # 客户端关闭/中止连接时返回
    except ConnectionError:
        pass


def make(base, events, _bee=None, **settings):
    s = {"baseURL": base, "model": "m1", "apiKey": KEY}
    s.update(settings)
    bee = {"id": "b1", "name": "Bee", "role": "worker", "model": "", "session": "", "write": False,
           "settings": s}
    bee.update(_bee or {})
    return local.Adapter("/tmp/ws", bee, events.append)


class ValidateBaseTest(unittest.TestCase):
    def test_accepts_loopback(self):
        self.assertEqual(local.validate_base(""), "http://127.0.0.1:11434/v1")
        self.assertEqual(local.validate_base("http://localhost:1234/v1/"), "http://localhost:1234/v1")
        self.assertEqual(local.validate_base("https://[::1]:8080/v1"), "https://[::1]:8080/v1")

    def test_rejects(self):
        for url in ["http://example.com/v1", "ftp://127.0.0.1/v1", "http://u:p@127.0.0.1/v1",
                    "http://127.0.0.1:11434/v1?x=1", "http://127.0.0.2/v1", "http://0.0.0.0/v1",
                    "http://localhost.localdomain/v1", "http://127.0.0.1.nip.io/v1",
                    "http://127.0.0.1:0/v1", "http://127.0.0.1/../v1", "http://[::1%25lo0]/v1",
                    "http://127.0.0.1:11434/v 1", "file:///etc/passwd"]:
            with self.subTest(url=url), self.assertRaises(local.LocalError):
                local.validate_base(url)

    def test_think_filter_split_anywhere(self):
        text = "前<think>秘密</think>后<THINK>x</Think>尾<think>未闭合"
        f = local._ThinkFilter()
        out = "".join(f.feed(c) for c in text) + f.finish()
        self.assertEqual(out, "前后尾")


class LocalAdapterTest(unittest.IsolatedAsyncioTestCase):
    async def test_list_models(self):
        body = json.dumps({"data": [{"id": "llama3.1:8b"}, {"id": "bad id"}, {"id": "org/m-GGUF"}]}).encode()
        async with FakeServer(raw_reply(200, body)) as srv:
            ids = await local.list_models({"baseURL": srv.base, "apiKey": KEY})
        self.assertEqual(ids, ["llama3.1:8b", "org/m-GGUF"])
        req = srv.requests[0]
        self.assertEqual((req["method"], req["path"]), ("GET", "/v1/models"))
        self.assertEqual(req["headers"]["authorization"], "Bearer " + KEY)

    async def test_stream_filters_think_and_reports_usage(self):
        async def handler(req, reader, writer):
            writer.write(SSE_HEAD)
            first = sse(delta(role="assistant"))
            for piece in (first[:7], first[7:],  # 一个 SSE 行被拆在两个 HTTP 块里
                          sse(delta(reasoning_content="hidden-plan")),
                          sse(delta("<thi")), sse(delta("nk>秘密")), sse(delta("</th")),
                          sse(delta("ink>\n你好")), sse(delta("世界")),
                          sse({"choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}]}),
                          sse({"choices": [], "usage": {"prompt_tokens": 12, "completion_tokens": 5,
                                                        "total_tokens": 17,
                                                        "prompt_tokens_details": {"cached_tokens": 4}}}),
                          sse("[DONE]")):
                writer.write(chunk(piece))
                await writer.drain()
                await asyncio.sleep(0.005)
            await until_client_gone(reader)  # 不主动断开：客户端必须在 [DONE] 后自行结束
            srv.closed.set()

        events = []
        async with FakeServer(handler) as srv:
            ad = make(srv.base, events, context=8192)
            answer = await asyncio.wait_for(ad.run("hi"), 5)
            await asyncio.wait_for(srv.closed.wait(), 2)
            await ad.close()
        self.assertEqual(answer, "你好世界")
        text = "".join(e["text"] for e in events if e["type"] == "delta")
        self.assertEqual(text, "你好世界")
        dump = json.dumps(events, ensure_ascii=False)
        for leaked in ("秘密", "hidden-plan", "think", KEY):
            self.assertNotIn(leaked, dump)
        usage = [e for e in events if e["type"] == "usage"]
        self.assertEqual(usage[-1], {"type": "usage", "scope": "turn", "model": "m1", "input": 12,
                                     "output": 5, "total": 17, "cached": 4, "context": 17,
                                     "window": 8192})
        payload = srv.requests[0]["json"]
        self.assertTrue(payload["stream"])
        self.assertNotIn("tools", payload)
        self.assertEqual(srv.requests[0]["path"], "/v1/chat/completions")

    async def test_direct_history_bounded_and_cleared(self):
        events = []
        async with FakeServer(echo_chat()) as srv:
            ad = make(srv.base, events, stream=False)
            first = await ad.run("一")
            self.assertEqual(first, "答:一")
            await ad.run("二")
            msgs = srv.requests[1]["json"]["messages"]
            self.assertEqual([m["content"] for m in msgs], ["一", "答:一", "二"])
            for i in range(6):
                await ad.run(f"q{i}")
            self.assertEqual(len(srv.requests[-1]["json"]["messages"]), 13)  # 6 轮 + 当前
            await ad.run("x" * 30000)  # 单轮超过 24000 字符：不保留
            await ad.run("after")
            self.assertEqual(len(srv.requests[-1]["json"]["messages"]), 1)
            await ad.close()
            with self.assertRaises(local.LocalError):
                await ad.run("closed")
        self.assertEqual(ad._history, [])
        self.assertNotIn("hidden-plan", json.dumps(events, ensure_ascii=False))

    async def test_managed_and_ephemeral_do_not_accumulate(self):
        for flag in ({"mode": "managed"}, {"ephemeral": True}):
            async with FakeServer(echo_chat()) as srv:
                ad = make(srv.base, [], stream=False, _bee=flag)
                await ad.run("一")
                await ad.run("二")
                self.assertEqual(len(srv.requests[1]["json"]["messages"]), 1)
                await ad.close()

    async def test_errors_are_chinese_and_redacted(self):
        events = []
        async with FakeServer(echo_chat(), raw_reply(500, SECRET.encode(), "text/plain"),
                              echo_chat()) as srv:
            ad = make(srv.base, events, stream=False)
            await ad.run("一")
            with self.assertRaises(local.LocalError) as cm:
                await ad.run("失败")
            msg = str(cm.exception)
            self.assertIn("500", msg)
            self.assertNotIn(SECRET, msg)
            self.assertNotIn(KEY, msg)
            await ad.run("三")
            self.assertEqual([m["content"] for m in srv.requests[2]["json"]["messages"]],
                             ["一", "答:一", "三"])  # 错误轮不进历史
            await ad.close()
        self.assertNotIn(KEY, json.dumps(events))
        self.assertNotIn(KEY, repr(ad._cfg))

    async def test_redirect_and_oversize_rejected(self):
        async with FakeServer(raw_reply(302, b"", extra=b"Location: http://example.com/\r\n")) as srv:
            with self.assertRaises(local.LocalError) as cm:
                await make(srv.base, [], stream=False).run("hi")
            self.assertIn("重定向", str(cm.exception))
            self.assertEqual(len(srv.requests), 1)

        async def huge(req, reader, writer):
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: application/json\r\n"
                         b"Content-Length: 999999999999\r\n\r\n{")
            await writer.drain()
        async with FakeServer(huge) as srv:
            with self.assertRaises(local.LocalError) as cm:
                await asyncio.wait_for(make(srv.base, [], stream=False).run("hi"), 5)
            self.assertIn("过大", str(cm.exception))

    async def test_rejects_remote_url_and_bad_model_without_connecting(self):
        ad = local.Adapter("/tmp/ws", {"model": "", "settings": {"baseURL": "http://10.0.0.1/v1",
                                                                 "model": "m", "apiKey": KEY}}, [].append)
        with self.assertRaises(local.LocalError) as cm:
            await ad.run("hi")
        self.assertNotIn(KEY, str(cm.exception))
        ad = local.Adapter("/tmp/ws", {"model": "bad model!", "settings": {}}, [].append)
        with self.assertRaises(local.LocalError):
            await ad.run("hi")

    async def test_cancel_closes_connection_and_keeps_history_clean(self):
        async def hang(req, reader, writer):
            writer.write(SSE_HEAD + chunk(sse(delta("部分"))))
            await writer.drain()
            await until_client_gone(reader)
            srv.closed.set()

        events, got = [], asyncio.Event()

        def emit(e):
            events.append(e)
            if e["type"] == "delta":
                got.set()

        async with FakeServer(hang) as srv:
            ad = local.Adapter("/tmp/ws", {"model": "m1", "settings": {"baseURL": srv.base}}, emit)
            task = asyncio.create_task(ad.run("hi"))
            await asyncio.wait_for(got.wait(), 5)
            await asyncio.wait_for(ad.cancel(), 2)
            with self.assertRaises(local.LocalError) as cm:
                await task
            self.assertIn("取消", str(cm.exception))
            await asyncio.wait_for(srv.closed.wait(), 2)
            self.assertEqual(ad._history, [])

            # 调用方自身被取消时传播 CancelledError，同样关闭连接
            srv.closed.clear()
            got.clear()
            task = asyncio.create_task(ad.run("again"))
            await asyncio.wait_for(got.wait(), 5)
            task.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await task
            await asyncio.wait_for(srv.closed.wait(), 2)
            self.assertEqual(ad._history, [])
            await ad.close()

    async def test_steer_unsupported(self):
        ad = local.Adapter("/tmp/ws", {"model": "m1", "settings": {}}, [].append)
        self.assertFalse(await ad.steer("x"))
        await ad.close()


if __name__ == "__main__":
    unittest.main()
