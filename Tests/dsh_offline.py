"""Opt-in real Harness protocol smoke test. Pass an official @deepseek-ai/dsh lib/bin.js."""
import asyncio
import json
import sys
import tempfile
from pathlib import Path
from unittest.mock import patch

from adapters import dsh
from preferences import find_runtime
from common import Store
from studio import Studio


def response(text):
    events = [
        dict(type="message_start",message=dict(id="msg_1",type="message",role="assistant",
            content=[],model="deepseek-flash",stop_reason=None,stop_sequence=None,
            usage=dict(input_tokens=123,output_tokens=0))),
        dict(type="content_block_start",index=0,content_block=dict(type="text",text="")),
        dict(type="content_block_delta",index=0,delta=dict(type="text_delta", text=text)),
        dict(type="content_block_stop",index=0),
        dict(type="message_delta",delta=dict(stop_reason="end_turn",stop_sequence=None),
             usage=dict(input_tokens=123,output_tokens=3)),
        dict(type="message_stop")]
    return "".join(f'event: {e["type"]}\ndata: {json.dumps(e)}\n\n' for e in events).encode()


async def main(executable):
    info = find_runtime(Path("/nonexistent"), executable)
    assert info
    seen, events = [], []
    plan = json.dumps(dict(intent="deliver",summary="translate",tasks=[
        dict(id="s1",member="Bee1",task="return short text",deliverable="English text",after=[])]))
    replies = ["HIVE_OK", plan, "WORKER_PROOF_HIVE", "DRAFT_ACCEPTED"]
    async def request(reader, writer):
        try:
            headers = (await reader.readuntil(b"\r\n\r\n")).decode("ascii").lower()
            length = int(headers.split("content-length: ",1)[1].split("\r\n",1)[0])
            data = json.loads(await reader.readexactly(length))
            seen.append(data)
            body = response(replies[len(seen)-1])
            writer.write(b"HTTP/1.1 200 OK\r\nContent-Type: text/event-stream\r\nConnection: close\r\n"
                        + f"Content-Length: {len(body)}\r\n\r\n".encode() + body)
            await writer.drain()
        finally:
            writer.close()
            await writer.wait_closed()
    async with await asyncio.start_server(request, "127.0.0.1", 0) as server:
        url = f"http://127.0.0.1:{server.sockets[0].getsockname()[1]}"
        base = dsh.build_patch
        def offline(model):
            return [*base(model),dict(id="llm-deepseek",config=dict(baseURL=url))]
        settings = info | dict(apiKey="test-private-loopback-only")
        agent = dsh.Adapter("/workspace-must-not-appear",dict(settings=settings),events.append)
        agent.timeout = 30
        with patch.object(dsh,"build_patch",offline):
            try:
                result = await agent.run("Return HIVE_OK")
            finally:
                await agent.close()
            with tempfile.TemporaryDirectory(dir="/tmp") as root:
                workspace = Path(root)/"hidden-workspace"
                workspace.mkdir()
                a = Studio(lambda x:None, Store(Path(root)/"profiles"), interactive=True)
                try:
                    await a.set_sources(["dsh"])
                    await a.command("savePreferences",dict(preferences=a.public_preferences() |
                        dict(dsh=dict(enabled=True,path=executable),privateMode=True)))
                    await a.command("updateCredential",dict(provider="dsh",
                        destination=a.destination("dsh"),value="test-private-loopback-only"))
                    assert a.providers["dsh"]["available"]
                    await a.open(str(workspace))
                    ids = [b["id"] for b in a.bees[:2]]
                    await a.submit("return one short English line", "flow",
                        delegate=dict(leader=ids[0],members=ids,temporary=ids,intent="deliver"))
                    await asyncio.wait_for(asyncio.gather(*list(a.jobs)),90)
                    assert [m["text"] for m in a.state["messages"] if m["to"]=="user"]==["DRAFT_ACCEPTED"]
                    assert "WORKER_PROOF_HIVE" in str(seen[-1]) and str(workspace) not in str(seen)
                    assert all(not r.get("tools") for r in seen)
                    assert a.snapshot()["bees"][0]["usage"]["total"]==252
                    assert a.snapshot()["bees"][1]["usage"]["total"]==126
                    assert not a.temporary and all(not b["session"] for b in a.bees)
                finally:
                    await a.close()
    assert result == "HIVE_OK" and len(seen) == 4, (result,len(seen))
    assert not seen[0].get("tools"), [t["name"] for t in seen[0]["tools"]]
    assert "workspace-must-not-appear" not in str(seen)
    assert "Return HIVE_OK" in str(seen) and "test-private-loopback-only" not in str(events)
    usage = [e for e in events if e["type"] == "usage"]
    assert usage and usage[-1]["output"] == 3, usage
    print("Offline dsh",info["version"],"1 direct and 3 managed requests, 0 tools",result,usage[-1])


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
