"""Private stdio session owned by the native desktop host."""
import asyncio
import json
import os
from pathlib import Path
import signal
import stat
import sys
import traceback

sys.path.insert(0, str(Path(__file__).resolve().parent))
from common import Store, clean
from connection import ConnectionIssue
from studio import Studio
from balance import read_official
from updates import read_github


def send(message):
    # One writer, one reader. No stdout logging from the engine.
    packet = json.dumps(message, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.buffer.write(packet.encode("utf8", "replace") + b"\n")
    sys.stdout.buffer.flush()


def lock_instance(file):
    """The handle lives as long as the host. The OS drops the lock on exit."""
    if os.name == "nt":
        import msvcrt
        file.seek(0)
        msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
    else:
        import fcntl
        fcntl.flock(file.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)


async def read_windows_pipe():
    # WinForms creates synchronous anonymous pipes. A blocking read in a worker
    # thread keeps ProactorEventLoop available for model clients. No polling.
    return await asyncio.to_thread(sys.stdin.buffer.readline, 2_000_001)


async def main():
    os.umask(0o077)
    store = Store()
    lock = (store.directory / "launch.lock").open("a+b")
    try:
        lock_instance(lock)
    except (BlockingIOError, PermissionError):
        lock.close()
        send(dict(type="fatal", text="另一个 The Hivemind 正在运行，请返回原窗口。"))
        return
    # Do not expose a launch-time credential to unrelated provider subprocesses.
    key = os.environ.pop("DEEPSEEK_API_KEY", "").strip()
    app = Studio(send, store=store, interactive=True, balance_reader=read_official,
                 update_reader=read_github)
    if app.needs_setup:
        app.launch_key = key
    elif key and app.can_use_launch_key():
        app.keys["dsh"] = (app.destination("dsh"), key)
        app.sync_extras()
    del key
    loop = asyncio.get_running_loop()
    reader = asyncio.StreamReader(limit=2_000_000)
    transport = None
    if os.name == "nt":
        read_line = read_windows_pipe
    else:
        if stat.S_ISREG(os.fstat(0).st_mode):
            reader.feed_data(sys.stdin.buffer.read(2_000_000))
            reader.feed_eof()
        else:
            transport, _ = await loop.connect_read_pipe(lambda: asyncio.StreamReaderProtocol(reader), sys.stdin.buffer)
        for sig in (signal.SIGINT, signal.SIGTERM):
            loop.add_signal_handler(sig, reader.feed_eof)
        read_line = reader.readline
    try:
        await app.update_relay()
        send(dict(type="engine", ready=True))
        while line := await read_line():
            if len(line) > 2_000_000:
                raise ValueError("单条命令超过大小限制。")
            incoming = {}
            try:
                incoming = json.loads(line)
                if incoming.get("action") == "shutdown":
                    break
                await app.command(incoming["action"], incoming)
            except Exception as exc:
                if os.environ.get("SWARM_DEBUG"):
                    traceback.print_exc(file=sys.stderr)
                diagnostic = dict(connection=exc.report, root=app.root) if isinstance(exc, ConnectionIssue) else {}
                send(dict(type="notice", error=True, request=incoming.get("action"), **diagnostic,
                          token=incoming.get("token"), text=clean(exc, 700) or "操作未完成，请重试。"))
            finally:
                # Don't retain the last packet (especially image bytes or a
                # credential) during the next, potentially indefinite read.
                del incoming, line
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

