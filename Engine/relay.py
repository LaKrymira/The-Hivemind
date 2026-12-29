"""Local opt-in RPC. No listening TCP port, no file mailbox, no heartbeat."""
import asyncio
from contextlib import suppress
import json
import os
import secrets
import socket
import stat

from common import check, checked, clean, digest, human_name, workspace


MESSAGE_FIELDS = ("id", "from", "name", "text", "replyTo")


class Relay:
    def __init__(self, studio):
        self.app = studio
        self.path = studio.store.directory / "relay.sock"
        self.server = None
        self.connections = set()
        self.signal = {}
        self.pending = {}
        self.receiving = set()
        self.socket_id = None
        self.closing = False
        self._desktop = None

    def prepare_desktop(self, info):
        """Run on local Cage discovery only. Other providers never load Cage."""
        if self._desktop is None:
            if (os.name == "nt" or self.app.preferences.get("cageDesktopAuto") is not True
                    or not self.app.source_enabled("cage") or self.app.private_mode):
                return "off"
            from adapters.desktop_link import DesktopLink
            self._desktop = DesktopLink(self)
        return self._desktop.prepare(info)

    def peer_active(self, ident):
        """Cached eligibility for this workspace. Delivery still checks live access."""
        peer = self.app.state["peers"].get(ident)
        if (not isinstance(peer, dict) or not peer or self.app.private_mode
                or not self.app.source_enabled(peer.get("client", "cli"))):
            return False
        return not peer.get("desktopAuto") or bool(self._desktop and self._desktop.active(ident))

    def desktop_sleep(self):
        if self._desktop and self._desktop.ticket:
            self._desktop.publish(self._desktop.suspend())

    async def start(self):
        check(self.server is None, "接入端点已启动。")
        if self.path.exists() or self.path.is_symlink():
            entry = self.path.lstat()
            check(stat.S_ISSOCK(entry.st_mode) and entry.st_uid == os.getuid(), "无法安全创建接入端点。")
            with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as probe:
                probe.settimeout(.3)
                try:
                    probe.connect(str(self.path))
                except ConnectionRefusedError:
                    self.path.unlink()
                else:
                    raise ValueError("另一个 The Hivemind 正在使用接入端点。")
        self.closing = False
        self.server = await asyncio.start_unix_server(self._client, str(self.path), limit=65536)
        self.path.chmod(0o600)
        self.socket_id = self.path.stat().st_ino

    async def close(self):
        # On Python 3.13+ wait_closed() includes active streams. Stop accepting,
        # wake receivers and close all clients *before* waiting on the server.
        self.closing = True
        server, self.server = self.server, None
        if server:
            server.close()
            if hasattr(server, "abort_clients"):
                server.abort_clients()
        self.reset()
        clients = tuple(self.connections)
        for conn in clients:
            conn.cancel()
        await asyncio.gather(*clients, return_exceptions=True)
        if server:
            await server.wait_closed()
            with suppress(FileNotFoundError):
                entry = self.path.lstat()
                if stat.S_ISSOCK(entry.st_mode) and entry.st_ino == self.socket_id:
                    self.path.unlink()

    def reset(self):
        if self._desktop:
            self._desktop.reset()
            self._desktop = None
        for wait in self.signal.values():
            wait.set()
        self.signal.clear()
        for (ident, message_id), waiter in self.pending.items():
            if not waiter.done():
                waiter.cancel()
            if waiter.cancelled():
                self._withdraw(self.app.state["peers"].get(ident), message_id)
        self.pending.clear()
        self.receiving.clear()

    async def _client(self, reader, writer):
        owner = asyncio.current_task()
        work = disconnect = None
        try:
            if self.closing or len(self.connections) >= 64:
                return
            self.connections.add(owner)
            sock = writer.get_extra_info("socket")
            if hasattr(sock, "getpeereid"):
                check(sock.getpeereid()[0] == os.getuid(), "用户身份不匹配。")
            try:
                raw = await asyncio.wait_for(reader.readline(), timeout=8)
                if not raw:
                    return
                check(raw.endswith(b"\n") and len(raw) <= 65536, "不完整的消息。")
                request = json.loads(raw)
                check(isinstance(request, dict), "无效请求。")
                work = asyncio.create_task(self.handle(request))
                disconnect = asyncio.create_task(reader.read(1))
                done, _ = await asyncio.wait([work, disconnect], return_when=asyncio.FIRST_COMPLETED)
                if work not in done:
                    return
                reply = dict(ok=True, **work.result())
            except (OSError, KeyError, TypeError, json.JSONDecodeError, OverflowError):
                reply = dict(ok=False, error="请求格式或项目路径无效。")
            except (ValueError, RuntimeError) as e:
                reply = dict(ok=False, error=clean(e, 200))
            except Exception:
                reply = dict(ok=False, error="未能处理请求。")
            # One response per connection. Bound the *entire* flush, even
            # below asyncio's normal high-water mark, for a stalled client.
            writer.transport.set_write_buffer_limits(high=0)
            writer.write(json.dumps(reply, ensure_ascii=False, separators=(",", ":")).encode("utf8") + b"\n")
            await asyncio.wait_for(writer.drain(), timeout=5)
        except (OSError, TimeoutError, ValueError):
            pass
        finally:
            if writer.transport.get_write_buffer_size():
                writer.transport.abort()
            else:
                writer.close()
            for t in (work, disconnect):
                if t and not t.done():
                    t.cancel()
            try:
                await asyncio.gather(*(t for t in (work, disconnect) if t), return_exceptions=True)
                with suppress(OSError):
                    await writer.wait_closed()
            finally:
                self.connections.discard(owner)

    def roster(self, ident):
        return dict(id=ident, name=self.app.member(ident)["name"],
                    roleMarkdown=self.app.books.role(self.app.root, self.app.bees, self.app.member(ident)),
                    members=[{k: b[k] for k in ("id", "name", "role")}
                             for b in self.app.bees if b["enabled"] or b["provider"] == "peer"])

    @staticmethod
    def _withdraw(peer, message_id):
        if not peer:
            return
        queue = peer["queue"]
        for msg in queue:
            if msg["id"] == message_id and not msg.get("withdrawn"):
                if msg["read"]:
                    # Keep a cursor for the client that already saw this task.
                    msg.clear()
                    msg.update(id=message_id, read=True, withdrawn=True)
                else:
                    queue.remove(msg)
                break

    def _queue(self, ident):
        peer = self.app.state["peers"].get(ident)
        check(peer is not None, "此成员已离开。")
        queue = peer["queue"]
        # A queued task may outlive an unclean shutdown. A restarted engine
        # must never dispatch work whose awaiting workflow no longer exists.
        for msg in list(queue):
            if msg.get("awaiting", msg.get("from") == "flow" and not msg["read"]):
                future = self.pending.get((ident, msg["id"]))
                if not future or future.cancelled() or self.app.stopping:
                    self._withdraw(peer, msg["id"])
                    self.app.changed()
        return queue

    def notify(self, ident, message):
        if self.app.state["peers"].get(ident, {}).get("desktopAuto"):
            check(self.peer_active(ident), "Desktop 自动连接未就绪，请重新测试。")
        queue = self._queue(ident)
        check(sum(not m["read"] for m in queue) < 60, "接收方未读消息过多，请先联系该成员。")
        msg = {k: message.get(k, "") for k in MESSAGE_FIELDS}
        msg["text"] = clean(msg["text"], 3500)
        if (ident, msg["id"]) in self.pending:
            msg["awaiting"] = True
        if len(queue) >= 120:
            index = next((i for i, m in enumerate(queue) if m["read"] and not m.get("awaiting")), None)
            check(index is not None, "接收方正在处理的任务过多。")
            queue.pop(index)
        queue.append(dict(**msg, read=False))
        self.signal.setdefault(ident, asyncio.Event()).set()
        self.app.changed()

    def revoke(self, ident):
        peer = self.app.state["peers"].pop(ident, None)
        if peer and peer.get("client") == "cage":
            self.app.state["desktopLinkRevoked"] = True
            if self._desktop:
                self._desktop.reset()
                self._desktop.publish("revoked", save=True)
            if peer.get("desktopAuto") and os.name != "nt":
                from adapters.desktop_link import forget
                forget(self.app, peer["hash"])
        self._disconnect(ident)

    def _end_receive(self, ident):
        wait = self.signal.pop(ident, None)
        if wait:
            wait.set()
        self.receiving.discard(ident)

    def _disconnect(self, ident):
        self._end_receive(ident)
        for key, future in list(self.pending.items()):
            if key[0] == ident and not future.done():
                self._withdraw(self.app.state["peers"].get(ident), key[1])
                future.set_exception(ValueError("接入成员已离开。"))

    async def ask(self, ident, prompt, source, reply_to=""):
        check(not self.closing and not self.app.closed and not self.app.stopping, "正在停止派工。")
        peer = self.app.state["peers"].get(ident)
        check(peer, "此成员已离开。")
        msg = self.app.message(source, ident, checked(prompt, 3500, "转交内容"),
                               replyTo=reply_to, delivery="等待外部回复")
        key = (ident, msg["id"])
        future = self.pending[key] = asyncio.get_running_loop().create_future()
        try:
            self.notify(ident, msg)
            answer = await future
            msg["delivery"] = "已回复"
            return answer
        except asyncio.CancelledError:
            if future.cancelled():
                self._withdraw(peer, msg["id"])
                msg["delivery"] = "已停止等待，请核对原客户端"
            else:
                msg["delivery"] = "已停止等待"
            raise
        except Exception:
            msg["delivery"] = "未完成"
            raise
        finally:
            self.pending.pop(key, None)
            self.app.changed()

    async def handle(self, request):
        app, op = self.app, request.get("op")
        check(not self.closing and not app.closed and app.root and not app.switching
              and workspace(request.get("workspace")) == app.root,
              "请先在 The Hivemind 打开同一工作目录。")
        peers = app.state["peers"]
        check(not app.needs_setup and not app.configuring, "请先完成接入设置。")
        if op == "join":
            client = request.get("client")
            check(client in ("cage", "codex", "gravity", "cli"), "未知客户端。")
            name = human_name(request.get("name"))

            def check_join():
                check(app.source_enabled(client) and not app.private_mode, "此客户端未接入或当前为临时协作。")
                if client == "cage":
                    check(not any(p.get("desktopAuto") for p in peers.values()),
                          "此项目已有 Claude Desktop 自动成员。请先在成员设置中移除旧自动成员，再重新配对。")
                check(not any(b["name"] == name for b in app.bees), "成员已存在，请使用其他名称或先在面板移除旧绑定。")
                check(len(peers) < 12, "外部接入已达 12 个。")

            check_join()
            allowed = await app.approve("join", name=name, client=client, timeout=22)
            check(allowed and not self.closing and not app.closed and not app.switching
                  and peers is app.state["peers"], "配对未获批准或已超时。")
            check_join()  # A valid Desktop claim might have completed during approval.
            token = secrets.token_urlsafe(32)
            ident = app.add_peer(name, client)
            peers[ident] = dict(hash=digest(token), client=client, queue=[])
            if client == "cage" and self._desktop:
                self._desktop.reset()
                self._desktop.publish("paired")
            app.changed()
            return dict(key=token, **self.roster(ident))
        key = digest(checked(request.get("key"), 120, "本机配对信息"))
        ident = next((i for i, v in peers.items() if secrets.compare_digest(v["hash"], key)), None)
        auto = self._desktop
        if ident is None and auto and auto.ticket and not auto.ident and op in ("roster", "receive"):
            if op == "receive":
                duration = request.get("timeout", 20)
                check(type(duration) is int and 0 <= duration <= 22 and request.get("after", "") == "",
                      "首次接收参数无效。")
            ident = await auto.authorize(key, op)
        elif ident and peers[ident].get("desktopAuto"):
            check(auto and auto.ident == ident, "Desktop 自动连接未就绪，请重新测试。")
            await auto.authorize(key, op)
        check(ident, "此工作区尚未配对或已撤销，请重新加入。")
        if op != "leave":
            check(self.peer_active(ident), "此客户端未接入或当前为临时协作。")
        if op == "roster":
            return self.roster(ident)
        if op == "leave":
            await app.remove(ident, remote=True)
            return {}
        if op == "send":
            target = checked(request.get("to"), 32, "接收方")
            text = checked(request.get("text"), 3500)
            reply_to = request.get("replyTo") or ""
            if reply_to:
                reply_to = checked(reply_to, 32, "消息编号")
                prev = next((m for m in self._queue(ident) if m["id"] == reply_to), None)
                check(prev and not prev.get("withdrawn") and target == prev["from"],
                      "找不到对应消息、已撤销或回复目标不一致。")
                future = self.pending.get((ident, reply_to))
                if "awaiting" in prev or target == "flow":
                    check(future and not future.done() and not app.stopping, "此任务已回复或停止。")
                    receipt = app.message(ident, target, text, replyTo=reply_to)
                    if target in peers:
                        self.notify(target, receipt)
                    prev.update(awaiting=False, read=True)
                    future.set_result(text)
                    return dict(id=receipt["id"], status="已回复")
            return app.route(ident, target, text, reply_to, external=True)
        check(op == "receive", "未知操作。")
        check(ident not in self.receiving, "此成员正在接收消息。")
        timeout = request.get("timeout", 20)
        check(type(timeout) is int and 0 <= timeout <= 900, "等待时间应为 0 至 900 秒。")
        cursor = request.get("after", "")
        check(isinstance(cursor, str) and len(cursor) <= 32, "无效消息游标。")
        wait = self.signal.setdefault(ident, asyncio.Event())
        self.receiving.add(ident)
        try:
            def unread():
                check(self.signal.get(ident) is wait and peers is app.state["peers"] and ident in peers,
                      "连接已撤销或工作区已切换。")
                queue = self._queue(ident)
                if cursor:
                    pos = next((i for i, m in enumerate(queue) if m["id"] == cursor), None)
                    check(pos is not None, "游标已过期，请不带游标接收。")
                    return [m for m in queue[pos+1:] if not m.get("withdrawn")][:3]
                return [m for m in queue if not m["read"]][:3]
            messages = unread()
            if not messages and timeout:
                wait.clear()
                app.changed(False)
                try:
                    await asyncio.wait_for(wait.wait(), timeout)
                except TimeoutError:
                    return dict(messages=[])
                if peers.get(ident, {}).get("desktopAuto"):
                    check(self.signal.get(ident) is wait, "Desktop 接收已暂停，请在唤醒后重新接收。")
                    await auto.authorize(key, op)
                messages = unread()
            if messages and not cursor:
                for msg in messages:
                    msg["read"] = True
                app.changed()
            return dict(messages=[{k: m[k] for k in MESSAGE_FIELDS} for m in messages])
        finally:
            if self.signal.get(ident) is wait:
                self.receiving.discard(ident)
                app.changed(False)

