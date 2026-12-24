"""Private stdio session owned by the local WebKit host, never a web server."""
import asyncio
import fcntl
import json
import os
from pathlib import Path
import signal
import stat
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Store, clean
from studio import Studio


def send(message):
    # One writer, one reader. No stdout logging from the engine.
    packet = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.buffer.write(packet.encode("utf8", "replace") + b"\n")
    sys.stdout.buffer.flush()


async def main():
    os.umask(0o077)
    store = Store()
    lock = (store.directory / "launch.lock").open("a")
    try:
        fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        send(dict(type="fatal", text="另一个 The Hivemind 正在运行，请返回原窗口。"))
        return
    # Do not expose a launch-time credential to unrelated provider subprocesses.
    key = os.environ.pop("DEEPSEEK_API_KEY", "").strip()
    app = Studio(send, store=store, interactive=True)
    if app.needs_setup:
        app.launch_key = key
    elif key and app.can_use_launch_key():
        app.keys["dsh"] = (app.destination("dsh"), key)
        app.sync_extras()
    del key
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=2_000_000)
    transport = None
    if stat.S_ISREG(os.fstat(0).st_mode):
        reader.feed_data(sys.stdin.buffer.read(2_000_000))
        reader.feed_eof()
    else:
        transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
    for sig in (signal.SIGINT, signal.SIGTERM):
        loop.add_signal_handler(sig, reader.feed_eof)
    try:
        await app.update_relay()
        send(dict(type="engine", ready=True))
        while line := await reader.readline():
            incoming = {}
            try:
                incoming = json.loads(line)
                if incoming.get("action") == "shutdown":
                    break
                await app.command(incoming["action"], incoming)
            except Exception as exc:
                if os.environ.get("SWARM_DEBUG"):
                    traceback.print_exc(file=sys.stderr)
                send(dict(type="notice", error=True, request=incoming.get("action"),
                          token=incoming.get("token"), text=clean(exc, 700) or "操作未完成，请重试。"))
    finally:
        if transport:
            transport.close()
        await app.close()
        lock.close()


if __name__ == "__main__":
    try:
        asyncio.run(main())
    except BrokenPipeError:
        pass
    except Exception as exc:
        send(dict(type="fatal", text="蜂群服务无法启动。" + clean(exc, 200)))
        raise SystemExit(1)

