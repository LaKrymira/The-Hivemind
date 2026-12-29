"""One opt-in, project-bound entry for the unmodified Cage Desktop plugin."""
from contextlib import suppress
from dataclasses import dataclass
import os
from pathlib import Path
import secrets
import stat

from CagePlugin.server import BridgeError, Peer
from common import check, digest, next_name


_DENIED = "当前项目的 Desktop 自动连接未就绪，请重新测试连接。"
_MARK = "pair.hivemind-v1"


def _private(info, directory=False):
    if directory:
        kind = stat.S_ISDIR(info.st_mode)
    else:
        kind = stat.S_ISREG(info.st_mode) and info.st_nlink == 1
    check(kind and info.st_uid == os.getuid() and not info.st_mode & 0o077, _DENIED)


def _path(app, relative):
    # Resolve the same effective project and default instance as the plugin.
    # Never derive the credential store from the process environment.
    root, store = Path(app.root), app.store.directory
    _private(store.lstat(), directory=True)
    check(store.resolve(strict=True) == store and root.is_absolute(), _DENIED)
    check(isinstance(relative, str) and len(relative) <= 1024, _DENIED)
    base = root
    if relative:
        for _ in relative.split("/"):
            base = base.parent
        check(str(root.relative_to(base)) == relative, _DENIED)
    check(base != base.parent and not base.is_relative_to(store) and not store.is_relative_to(base), _DENIED)
    plugin = Peer(base)
    plugin.root = store
    project, path = plugin.paths(relative)
    check(project == app.root and path.parent.resolve(strict=True) == path.parent, _DENIED)
    return path


def _write(path, data):
    # Unlike an explicit manual re-pair, automatic preparation may never replace
    # a user's credential, even if a second process wins creation by one instant.
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL | os.O_NOFOLLOW, 0o600)
    created = os.fstat(fd)
    try:
        with os.fdopen(fd, "wb") as stream:
            stream.write(data)
            stream.flush()
            return os.fstat(stream.fileno())
    except BaseException:
        with suppress(OSError):
            if os.path.samestat(created, path.lstat()):
                path.unlink()
        raise


def _fingerprint(st):
    _private(st)
    return f"{st.st_dev}:{st.st_ino}:{st.st_ctime_ns}:{st.st_size}"


@dataclass(frozen=True)
class Ticket:
    path: Path
    signature: str
    hashed: str
    marker: str

    @classmethod
    def create(cls, path):
        secret = secrets.token_urlsafe(32)
        signature = _fingerprint(_write(path, secret.encode("ascii")))
        hashed = digest(secret)
        try:
            data = f"desktop-v1:{path.parent.name}:{signature}:{hashed}".encode("ascii")
            marker = _fingerprint(_write(path.with_name(_MARK), data))
        except BaseException:
            if _fingerprint(path.lstat()) == signature:
                path.unlink()
            raise
        return cls(path, signature, hashed, marker)

    @classmethod
    def read(cls, path):
        # Only consider a key we marked ourselves. An orphan, a legacy manual
        # pairing or an altered file fails closed without trying to adopt it.
        check(path.parent.resolve(strict=True) == path.parent, _DENIED)
        for folder in (path.parent, path.parent.parent, path.parent.parent.parent):
            _private(folder.lstat(), directory=True)
        marker = path.with_name(_MARK)
        if not os.path.lexists(path) and not os.path.lexists(marker):
            return None
        signature = _fingerprint(path.lstat())
        fd = os.open(marker, os.O_RDONLY | os.O_NONBLOCK | os.O_NOFOLLOW)
        with os.fdopen(fd, "rb") as handle:
            stamp = _fingerprint(os.fstat(handle.fileno()))
            prefix, _, hashed = handle.read(257).decode("ascii").rpartition(":")
        check(prefix == f"desktop-v1:{path.parent.name}:{signature}" and len(hashed) == 64
              and all(c in "0123456789abcdef" for c in hashed), _DENIED)
        # Only the plugin reads the credential. Its request must prove
        # possession against the digest from this private marker.
        return cls(path, signature, hashed, stamp)

    def remove(self):
        with suppress(OSError, ValueError, BridgeError, RuntimeError):
            if self.read(self.path) == self:
                self.path.unlink()
                self.path.with_name(_MARK).unlink()


def forget(app, hashed):
    with suppress(OSError, ValueError, BridgeError, RuntimeError):
        ticket = Ticket.read(_path(app, ""))
        if ticket and ticket.hashed == hashed:
            ticket.remove()


class DesktopLink:
    def __init__(self, relay):
        self.relay = relay
        self.app = relay.app
        self.ticket = self.ident = None

    def _enabled(self):
        app = self.app
        return (app.preferences.get("cageDesktopAuto") is True and not app.private_mode
                and not app.needs_setup and app.source_enabled("cage"))

    def _live(self):
        return (self.relay.server is not None and not self.relay.closing and not self.app.closed
                and not self.app.switching and not self.app.configuring and self.app.root and self._enabled())

    @staticmethod
    def _ready(info):
        project = info.get("desktopProject")
        return (isinstance(project, dict) and project.get("state") == "ready"
                and info.get("shared") is True and (info.get("mounted") is None or info["mounted"] is True)
                and not info.get("mountPending") and info.get("guestReady") is True
                and info.get("desktopAccount") == "ready" and info.get("bridge") == "loaded"
                and info.get("bridgeVerified") is True)

    def publish(self, status, *, save=False):
        if provider := self.app.providers.get("cage"):
            provider["desktopLink"] = status
        self.app.changed(save)

    def reset(self, status=None):
        if self.ident:
            self.relay._disconnect(self.ident)
        elif self.ticket:
            self.ticket.remove()
        self.ticket = self.ident = None
        return status

    def _asleep(self, info):
        return getattr(self.app, "desktop", None) == "asleep" or info.get("cageDesktop") == "asleep"

    def suspend(self):
        # A sleeping client has not left. End the long receive and invalidate
        # in-flight verifications, keeping a claimed pairing and its mailbox.
        if not self.ident:
            return self.reset("unavailable")
        self.relay._end_receive(self.ident)
        self.ticket = self.ident = None
        return "unavailable"

    def prepare(self, info):
        if not self._enabled():
            return self.reset("off")
        if self._asleep(info):
            return self.suspend()
        if not self._live() or not self._ready(info):
            return self.reset("unavailable")
        app, peers = self.app, self.app.state["peers"]
        existing = [(i, p) for i, p in peers.items() if p.get("client") == "cage"]
        if any(p.get("desktopAuto") is not True for _, p in existing):
            return self.reset("paired")  # Manual ownership always wins.
        if app.state.get("desktopLinkRevoked"):
            return self.reset("revoked")
        if len(existing) > 1 or (not existing and len(peers) >= 12):
            return self.reset("conflict")
        try:
            relative = info["desktopProject"].get("project")
            path = _path(app, relative)
            if self.ticket and self.peers is peers and self.root == app.root and self.relative == relative:
                check(Ticket.read(path) == self.ticket, _DENIED)
                check(not self.ident or peers.get(self.ident, {}).get("hash") == self.ticket.hashed, _DENIED)
                self.info = info
                return "paired" if self.ident else "ready"
            self.reset()
            observed = Ticket.read(path)
            self.peers, self.root, self.info, self.relative = peers, app.root, info, relative
            if existing:
                ident, peer = existing[0]
                check(observed and peer.get("hash") == observed.hashed, _DENIED)
                self.ticket, self.ident = observed, ident
                return "paired"
            if observed:
                observed.remove()  # An unclaimed credential from an interrupted run.
            self.ticket = Ticket.create(path)
            return "ready"
        except (OSError, ValueError, BridgeError, RuntimeError):
            return self.reset("conflict")

    def active(self, ident):
        return (self.ticket and self.ident == ident and self._live() and self.root == self.app.root
                and self.peers is self.app.state["peers"] and not self.app.state.get("desktopLinkRevoked")
                and (not ident or self.peers.get(ident, {}).get("hash") == self.ticket.hashed)
                and self._ready(self.info) and not self._asleep(self.info)
                and self.info["desktopProject"].get("project") == self.relative)

    async def authorize(self, key, op):
        """Only a real plugin request may claim a reserved, message-only seat."""
        ticket = self.ticket
        check(ticket and secrets.compare_digest(ticket.hashed, key), _DENIED)
        check(self.ident or op in ("roster", "receive"), _DENIED)
        app = self.app
        valid = False
        if self.active(self.ident):
            try:
                verify = app.module("cage").desktop_access
                valid = await verify(self.root, self.info) is True and Ticket.read(ticket.path) == ticket
            except Exception:
                valid = False
        check(self.ticket is ticket, _DENIED)
        if self._asleep(self.info):
            self.publish(self.suspend())
            raise ValueError("Desktop 未唤醒，请在唤醒后重新接收。")
        if not valid or not self.active(self.ident):
            self.reset()
            self.publish("unavailable")
            raise ValueError(_DENIED)
        if self.ident is None:
            check(len(self.peers) < 12, "外部接入已达 12 个。")
            self.ident = app.add_peer(next_name("worker", app.bees), "cage")
            self.peers[self.ident] = dict(hash=key, client="cage", desktopAuto=True, queue=[])
            self.publish("paired", save=True)
        return self.ident
