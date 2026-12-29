"""Single-loop workspace and command authority. Only public events enter visible state."""
import asyncio
import importlib
from contextlib import asynccontextmanager, suppress
from pathlib import Path
import re

from common import (PROVIDER, ROLE, Store, bee, check, checked, clean, human_name, next_name, preset,
                    stamp, uid, workspace)
from progress import project_progress
from connection import start as start_connection_test
from attachments import validate_images
from fairness import FairSlots
from project import Changes, preview, allowed
from relay import Relay
from workflow import Workflow
from usage import merge, limits, combined
from metering import project as project_events
from canvas import Canvas, point
from handbook import Books
from preferences import Preferences, EXTRA, settings_for
from roster import starter
from sources import DESKTOP, WINDOWS
from balance import AccountBalance
from updates import ReleaseUpdates
from supervisor import BRIEFING
from onboarding import source_hints
from history import bound_messages, trim_history


class Studio(Preferences, Workflow, Canvas):
    def __init__(self, send, store=None, modules=None, *, interactive=False, balance_reader=None,
                 update_reader=None):
        self.interactive = interactive
        self._source_hints = source_hints() if interactive else {}
        self.send = send
        self.store = store or Store()
        self.load_preferences()
        self.workload = None
        self.books = Books(self.store.directory)
        self.briefs = {}
        self.modules = modules or {}
        self.state = self.store.load("")
        if self.interactive:
            # The onboarding canvas must not imply a team or a connection before consent.
            self.state["bees"] = [] if self.needs_setup else starter(
                list(self.selected_sources), private=self.private_mode)
        self.pipeline = self.admission = None
        self.reset_canvas()
        self.runtime = {}
        self.providers = {}
        self.connection_test = self.connection_job = None
        self.provider_reads = {}
        self.balance = AccountBalance(lambda: self.changed(False), balance_reader)
        self.updates = ReleaseUpdates(self.store.directory, self._update_changed, update_reader)
        self._update_active = False
        self.sync_extras()
        self.gravity_watch = None
        self.gravity_pending = False
        self.adapters = {}
        self.adapter_modes = {}
        self.temporary = {}
        self.idle_closers = {}
        self.changes = None
        self.relay = Relay(self)
        self.observers = {}
        self.trackers = {}
        self.pending = {}
        self.background = set()
        self.jobs = {}
        self.live_tasks = {}
        self.turn_meters = {}
        # Runtime-only seats never enter the saved roster or handbook directory.
        self.helpers = {}
        # Accumulated CLI cost is meaningful only for one running client session.
        self.meter_costs = {}
        self.locks = {}
        self.gate = asyncio.Event()
        self.gate.set()
        self.write_lock = asyncio.Lock()
        self.limit = FairSlots(3)
        self.low_power = False
        self.stopping = self.switching = self.closed = False
        self.generation = 0
        self.configuring = False
        self.snapshot_handle = self.save_handle = None
        self.stream_handle = None
        self.stream_ids = set()
        self.auto_budget = 0
        self.round_trips = False
        self.file_alert = ""
        self.fs_ok = False
        self.fs_at = 0
        self.desktop = "unknown"
        self.desktop_watch = None
        self.checked = {}
        self.cage_meter = None
        self.cage_attempt = 0
        self.cage_account_epoch = 0
        self.cage_probe_pending = False

    def _update_changed(self, update):
        # No transcript, project refresh or model discovery for a version change.
        if not self.closed:
            self.send(dict(type="appUpdate", appUpdate=update))

    def _update_foreground(self, active):
        # Native focus and onboarding are independent of workspace selection.
        self._update_active = active is True
        self.updates.set_foreground(self._update_active and not self.needs_setup)

    @property
    def root(self):
        return self.state["path"]

    @property
    def bees(self):
        return self.state["bees"]

    def module(self, name):
        check(name in PROVIDER and name != "peer", "请选择支持的引擎。")
        if name not in self.modules:
            check(not WINDOWS or name != "cage", "Claude Cage 暂不支持 Windows。")
            module = "gravity_windows" if WINDOWS and name == "gravity" else name
            self.modules[name] = importlib.import_module("adapters." + module)
        return self.modules[name]

    def member(self, ident):
        b = next((b for b in self.bees if b["id"] == ident), None)
        if b is None and isinstance(ident, str):
            b = self.helpers.get(ident)
        check(b, "此成员已不在当前蜂群。")
        return b

    def live(self, ident):
        if ident not in self.runtime:
            self.runtime[ident] = dict(status="idle", stream="", summary="", queued=0,
                                       start=0, end=0, observing=False)
        return self.runtime[ident]

    def launch(self, coro):
        task = asyncio.create_task(coro)
        self.background.add(task)
        def done(t):
            self.background.discard(t)
            if not t.cancelled() and t.exception() and not self.closed:
                self.toast(clean(t.exception(), 220), True)
        task.add_done_callback(done)
        return task

    def changed(self, save=True):
        if self.closed:
            return
        loop = asyncio.get_running_loop()
        # Event-triggered coalescing. No timers are scheduled when idle.
        if not self.snapshot_handle:
            if self.stream_handle:
                # The snapshot already carries each live tail. Its pending
                # stream callback would only wake the loop to discard it.
                self._reset_streams()
            self.snapshot_handle = loop.call_later(.07, self.flush)
        if save and self.root and not self.save_handle:
            self.save_handle = loop.call_later(.25, self.save)

    def save(self):
        if self.save_handle:
            self.save_handle.cancel()
            self.save_handle = None
        try:
            self.store.save(self.state)
        except Exception as exc:
            self.toast("本地记录保存失败。" + clean(exc, 120), True)

    def snapshot(self):
        bees = []
        participants = {b["id"]: b for b in self.bees if b["enabled"]}
        room = self.room_sessions(participants)
        for b in self.bees:
            row = b | self.live(b["id"])
            row.pop("windowsOwnedSession", None)
            row["replies"] = len(row.pop("mail", ()))
            if self.codex_held(b):
                row["codexInUse"] = True
            saved, transient = row.get("usage", {}), row.pop("shortUsage", {})
            if saved or transient:
                # A bound client can emit a later sample while this bee is
                # executing a separate temporary task. Keep their contexts apart.
                local = row["status"] == "running"
                active = local or row.get("remoteStatus") == "running"
                start = row.get("start" if local else "remoteStart") or 0
                usage = transient if local and b["id"] in self.temporary else saved
                when = usage.get("contextAt", usage.get("at", 0))
                matches = not local or (row.get("turn") and usage.get("_contextTurn") == row["turn"])
                current = active and start and when >= start and "context" in usage and matches
                row["contextLive"] = bool(current)
                if transient:
                    row["usage"] = combined(saved, transient, current=usage if current else None)
            row["sourceDisabled"] = not self.selected_member(b)
            row["autoIssue"] = self.auto_issue(b)
            if b["provider"] in ("codex", "cage", *EXTRA) and not b["attached"]:
                row["temporaryLead"] = not self.room_sessions({b["id"]:b}, b)["primary"]
            if b["provider"] == "peer":
                peer = self.state["peers"].get(b["id"], {})
                row["desktopAuto"] = peer.get("desktopAuto") is True
                row["listening"] = b["id"] in self.relay.receiving
                row["unread"] = sum(not m["read"] for m in peer.get("queue", []))
            bees.append(row)
        # Account money is native UI state only. It never enters the persisted
        # project, provider settings, member prompts or peer messages.
        providers = self.providers.copy()
        if "dsh" in providers and self.source_enabled("dsh"):
            providers["dsh"] = providers["dsh"] | dict(balance=self.balance.public)
        state = dict(type="state", root=self.root, bees=bees, providers=providers, room=room,
                    appUpdate=self.updates.public if self.updates.current else None,
                    sourceHints=self._source_hints if not self.root or self.needs_setup else {},
                    preferences=self.public_preferences(),
                    approvals=[p[0] for p in self.pending.values()], busy=bool(self.jobs) or self.stopping,
                    configuring=self.configuring, paused=not self.gate.is_set(), swarming=bool(self.pipeline),
                    stopping=self.stopping, fs=self.fs_ok, fsAt=self.fs_at, cageDesktop=self.desktop,
                    fileAlert=" ".join(filter(None, (self.file_alert, getattr(self.changes, "alert", "")))),
                    files=self.changes.files() if self.changes else [],
                    git=self.changes is not None and self.changes.git is not None,
                    relay=self.relay.server is not None, remaining=self.auto_budget,
                    events=project_events(self.state["events"], self.turn_meters, stamp()),
                    children=self.state["children"] + (self.pipeline or {}).get("assistants", []),
                    **{k: self.state[k] for k in ("messages", "runs", "trust",
                                                 "positions", "transfers")})
        state["projectProgress"] = project_progress(state)
        return state

    def flush(self):
        if self.snapshot_handle:
            self.snapshot_handle.cancel()
            self.snapshot_handle = None
        self._reset_streams()
        self.send(self.snapshot())

    def _reset_streams(self):
        if self.stream_handle:
            self.stream_handle.cancel()
            self.stream_handle = None
        self.stream_ids.clear()

    def _flush_streams(self):
        self.stream_handle = None
        if not self.closed and not self.snapshot_handle:
            pieces = [{"id": ident, "turn": info.get("turn"), "text": info["stream"][-1400:]}
                      for ident in self.stream_ids if (info := self.runtime.get(ident))
                      and info["status"] == "running"]
            if pieces:
                self.send(dict(type="stream", root=self.root, pieces=pieces))
        self.stream_ids.clear()

    def toast(self, text, error=False):
        self.send(dict(type="notice", text=clean(text, 1000), error=error))

    def record(self, kind, text, ident="", detail="", **extra):
        meter = self.turn_meters.get(ident)
        if ident in self.helpers:
            extra.update(actorName=self.helpers[ident]["name"], owner=self.helpers[ident]["parent"])
        if meter and kind not in ("link", "member"):
            extra["turn"] = meter.turn
        if (kind == "child" and ident in self.live_tasks and self.live(ident).get("flowId")):
            extra["run"] = self.live(ident)["flowId"]
        if self.preferences["trimInternal"] and kind in ("start", "done", "plan", "child", "chat"):
            # The transcript, pending queue or child already owns this text.
            detail = ""
        row = dict(at=stamp(), id=uid(), bee=ident, kind=kind, text=clean(text, 220), detail=clean(detail, 1400), **extra)
        items = self.state["events"]
        items.append(row)
        del items[:-260]
        self.changed()
        return row

    def settle_activity(self, ident, info):
        meter = self.turn_meters.pop(ident, None)
        if not meter:
            return
        if meter.provider == "cage" and not meter.temporary:
            self.meter_costs.pop(ident, None)
            session = self.member(ident).get("session")
            if session and meter.last_cost is not None and info["status"] == "done":
                self.meter_costs[ident] = (session, meter.last_cost)
        anchor = next((e for e in reversed(self.state["events"])
                       if e["bee"] == ident and e.get("turn") == meter.turn), None)
        if anchor is None:
            # A long turn can outlive the bounded activity list.
            anchor = self.record("status", "本轮用量", ident, turn=meter.turn)
        anchor["meter"] = meter.receipt(info["status"], info["end"] or stamp())

    def message(self, source, target, text, **extra):
        name = {"user": "你", "flow": "流水线", "system": "系统"}.get(source)
        if name is None:
            sender = self.member(source)
            name = sender["name"]
            if self.supervisor_only and target == "user" and sender["role"] != "king":
                target = next((b["id"] for b in self.bees if b["role"] == "king"), "flow")
                extra["internal"] = True
        # Use explicit handoffs. A simultaneous private chat or a passive
        # external event does not belong to a task just because it is running.
        if extra.get("replyTo") and not extra.get("run"):
            parent = next((m for m in reversed(self.state["messages"]) if m["id"] == extra["replyTo"]), {})
            extra.update({k:parent[k] for k in ("run", "step", "topic") if parent.get(k)})
        if source == "flow" and target != "user" and self.pipeline:
            extra.update(run=self.pipeline["id"], step=self.live(target).get("step",""))
        msg = {"at": stamp(), "id": uid(), "from": source, "name": name, "to": target,
               "text": clean(text, 30000), "replyTo": ""} | extra
        items = self.state["messages"]
        items.append(msg)
        bound_messages(self.state, self.runtime, self.pipeline["id"] if self.pipeline else "")
        if target == "user" and source != "user":
            self.send({"type": "inbox", "from": name})
        self.changed()
        return msg

    def no_work(self):
        check(not self.jobs and not self.stopping and not self.configuring, "先结束当前任务或配置，再调整蜂群。")

    def validate(self, rows):
        check(1 <= len(rows) <= 32, "每个工作区可配置 1 至 32 只蜜蜂。")
        check(len({b["name"].casefold() for b in rows}) == len(rows), "请使用不重复的成员名。")
        check(sum(b["role"] == "king" for b in rows) == 1, "请先把 Supervisor 交给另一位成员。")
        check(sum(b["role"] == "router" for b in rows) <= 1, "每个团队只需一位 Router，请先更换原有 Router 的岗位。")
        sessions = [(b["provider"], b["session"]) for b in rows if b["session"]]
        check(len(sessions) == len(set(sessions)), "该会话已加入，不能重复绑定。")
        by_id = {b["id"]: b for b in rows}
        for b in rows:
            check(b["role"] in ROLE and b["provider"] in PROVIDER, "角色或模型来源无效。")
            check(b["role"] != "king" or (not b["parent"] and b["enabled"]), "Supervisor 必须是启用的主成员。")
            if b["role"] == "router":
                check(not b["parent"] and not b["write"] and not b.get("attached") and b["provider"] != "peer",
                      "Router 独立规划，不绑定原会话、写入文件或担任下级。")
            check(by_id.get(b["parent"], {}).get("role") != "router", "Router 负责分工，不能作为审批上级。")
            visited = {b["id"]}
            parent = b["parent"]
            while parent:
                check(parent in by_id and parent not in visited, "父子关系不能形成循环。")
                visited.add(parent)
                check(len(visited) <= 5, "最多嵌套四层 Subagent。")
                parent = by_id[parent]["parent"]

    async def edit(self, values):
        self.no_work()
        check(self.root, "先选取项目文件夹，再配置成员。")
        before = self.member(values["id"]) if values.get("id") else None
        role = values.get("role", "worker")
        check(role in ROLE, "角色无效。")
        online = bool(before and before["provider"] == "peer")
        p = "peer" if online else values.get("provider", "codex")
        check(online or p in ("cage", "codex", "gravity", *EXTRA), "使用接入插件才能创建外部成员。")
        check(online or self.source_enabled(p) or (before and before["provider"] == p),
              "请在接入清单中选择这个 Agent。")
        if role == "king" and (not before or before["role"]!="king" or before["provider"]!=p):
            check(self.source_enabled(p), "请先接入这个 Agent，再任命主管。")
        rows = [b.copy() for b in self.bees]
        base = before or bee("", role, (len(rows)+1) % 6)
        ident = base["id"]
        model = "" if online else str(values.get("model", "")).strip()
        session = "" if online else str(values.get("session", "")).strip()
        check(len(model) <= 160 and not model.startswith("-") and not re.search(r"[\x00-\x1f]", model), "模型名无效。")
        check(not online or role != "king", "实时接入成员无法主动拆分与收口，请选择可执行任务的主管。")
        if p in EXTRA:
            check(not session and not values.get("write"), "文字模型不支持文件写入和绑定原会话。")
            check(self.preferences[p]["enabled"] or (before and before["provider"] == p),
                  "请在个性化设置中启用该模型来源。")
            if model:
                settings_for(p, self.preferences[p] | {"model":model})
        if WINDOWS:
            owned = (before and not before["attached"] and p == before["provider"] == "codex"
                     and before["session"] == session == before.get("windowsOwnedSession"))
            check(values.get("joinOriginal") is None and (not session or owned),
                  "Windows 只支持工作台创建的专属会话，请清除原绑定。")
        if session and (not before or before["session"] != session or before["provider"] != p):
            check(any(s["id"] == session for s in self.providers.get(p, {}).get("sessions", [])),
                  "请选择已发现的当前目录会话。")
        shared = bool(session and (not before or before["provider"] != p or
                                   before["session"] != session or before["attached"]))
        # Reselecting the same ID used to leave attached=False forever. Only an
        # explicit switch, verified against this account and project, can grant
        # access to the desktop queue. Saving a name, role or model cannot.
        join = values.get("joinOriginal")
        if join is not None:
            check(p == "codex" and before and before["provider"] == p and not before["attached"]
                  and session and join == session == before["session"], "会话已变化，请重新打开成员设置。")
            check(not getattr(self.adapters.get(ident), "owns_session", False),
                  "当前由工作台管理，可以直接发送。")
            self.configuring = True
            self.changed(False)
            try:
                session_info = await self.module("codex").inspect_session(self.root, session)
                check(session_info.get("id") == session, "Codex 返回的会话不匹配，未更改绑定。")
                source = self.providers.setdefault("codex", {})
                source["sessions"] = [session_info] + [
                    s for s in source.get("sessions", []) if s["id"] != session]
                check(session_info.get("status") == "已打开",
                      "原客户端已释放会话，直接发送即可。")
                check(session_info.get("queueable") is True, "原客户端暂时不支持此会话的消息队列。")
                check(not self.jobs and not self.closed and self.member(ident) is before,
                      "工作间已变化，未更改绑定。")
                shared, model = True, ""
            finally:
                self.configuring = False
                self.changed(False)
        requested = values.get("name", "")
        auto = not requested or (values.get("autoName") is True and
            (not before or before["name"] == requested or values.get("suggestedName") is True))
        other = [r for r in rows if r["id"] != ident]
        if role == "king":
            for b in other:
                if b["role"] == "king":
                    b.update(role="worker", write=False)
                    if b.get("autoName"):
                        reserved = [] if auto else [{"name":human_name(requested)}]
                        b["name"] = next_name("worker", other + reserved)
        if auto:
            requested = (base["name"] if before and before["role"] == role and before.get("autoName")
                         else next_name(role, other))
        values = base | dict(name=human_name(requested), autoName=auto, role=role, provider=p,
                             duty=checked(values["duty"], 1000, "分工") if str(values.get("duty", "")).strip() else "",
                             parent="" if role == "king" else str(values.get("parent", "")),
                             enabled=role == "king" or bool(values.get("enabled", True)),
                             write=not online and role == "worker" and bool(values.get("write")),
                             model=model, session=session, attached=shared,
                             style=int(values.get("style", base["style"])) % 6)
        if before and (p, session) != (before["provider"], before["session"]):
            values.pop("usage", None)
            values.pop("shortUsage", None)
            values.pop("windowsOwnedSession", None)
        if before:
            rows[self.bees.index(before)] = values
        else:
            rows.append(values)
        self.validate(rows)
        changed_ids = {b["id"] for b in rows if b not in self.bees}
        for changed_id in changed_ids:
            old = self.live(changed_id)
            if old.get("mail") and before and changed_id == ident and (p,session) != (before["provider"],before["session"]):
                self._delivered(changed_id, old["mail"], "已更换会话，未回传")
            await self.release(changed_id)
            self.runtime.pop(changed_id, None)
            self.meter_costs.pop(changed_id, None)
            if old.get("mail"):
                self.live(changed_id)["mail"] = old["mail"]
        self.sync_books(rows, self.bees)
        self.state["bees"] = rows
        if p == "local" or (before and before["provider"] == "local"):
            self.sync_extras()
        if not before or (before["provider"], before["session"]) != (p, session):
            self.state["children"] = [c for c in self.state["children"] if c["owner"] != ident]
            self.prune_points()
        action = "已接入 Codex 原会话" if join is not None else "更新" if before else "添加"
        self.record("member", action + " · " + values["name"], ident)
        for b in rows:
            if b["id"] in changed_ids:
                if b["attached"]:
                    self.observe(b)
                elif b.get("session"):
                    self.track(b)
        return ident

    async def remove(self, ident, remote=False):
        if not remote:
            self.no_work()
        b = self.member(ident)
        if remote and (b["role"] == "king" or self.jobs):
            # A disconnected peer cannot silently retain authority.
            self.relay.revoke(ident)
            b["enabled"] = False
            self.record("error", "外部成员已离开，请在配置中移除或更换 Supervisor。", ident)
            return
        check(b["role"] != "king", "先指定新的 Supervisor，再移除该成员。")
        self.relay.revoke(ident)
        self._delivered(ident, self.live(ident).get("mail", []), "已移除，未回传")
        await self.release(ident)
        self.bees.remove(b)
        if b["provider"] == "local":
            self.sync_extras()
        for child in self.bees:
            if child["parent"] == ident:
                child["parent"] = ""
        self.sync_books(self.bees)
        self.runtime.pop(ident, None)
        self.meter_costs.pop(ident, None)
        self.state["children"] = [c for c in self.state["children"] if c["owner"] != ident]
        self.prune_points()
        self.record("member", b["name"] + " 已离开蜂群")

    def add_peer(self, name, client):
        b = bee(name, "worker", len(self.bees) % 6, "peer", enabled=False, client=client)
        self.validate([*self.bees, b])
        self.bees.append(b)
        self.sync_books([*self.bees])
        self.record("member", name + " 已接入 · 仅收发消息", b["id"])
        return b["id"]

    def sync_books(self, rows, old=()):
        try:
            self.books.sync(self.root, rows, old)
        except (OSError, ValueError) as exc:
            self.toast("岗位文件需检查。"+clean(exc, 190), True)

    def book_action(self, action, params):
        ident = params.get("id", "")
        b = None if ident == "models" else self.member(ident)
        if action == "saveBook":
            self.books.save(self.root, self.bees, b, params.get("text"), params.get("revision"))
        row = self.books.read(self.root, self.bees, b)
        if action == "revealBook":
            self.send(dict(type="showBook", path=row["path"], root=self.root))
            return
        row.pop("path")
        self.send(dict(type="handbook", id=ident, root=self.root, saved=action=="saveBook", **row))

    def active_adapter(self, ident):
        return self.temporary.get(ident) or self.adapters.get(ident)

    @asynccontextmanager
    async def turn_adapter(self, b, phase):
        ident = b["id"]
        issue = self.policy_issue(b)
        check(not issue, issue)
        spec = self.with_settings(dict(b))
        # A roster write grant authorizes a proposal, never a writable client.
        spec["write"] = False
        protected = bool(phase and self.pipeline and self.pipeline.get("protected"))
        if protected:
            check(not b.get("attached") and b["provider"] != "peer",
                  "原会话无法隔离，只能选择受控成员。")
        if protected and b["provider"] == "gravity" and WINDOWS:
            # Each Windows call is a fresh, plan-only CLI process.
            spec.update(session="", managed=True)
            spec.pop("ephemeral", None)
            async with self._temporary_adapter(spec, self.module("gravity")) as instance:
                yield instance
            return
        can_hide = b["provider"] in ("codex", "cage", *EXTRA) and not b.get("attached")
        temp_plan = self.supervisor_only and phase == "plan" and can_hide
        if (protected or self.private_mode or temp_plan or phase == "contact"
                or (phase and self.pipeline and ident in self.pipeline["temporary"])):
            check(can_hide or (protected and b["provider"] == "gravity"),
                  "临时分工不能替代已接入的原会话。")
            spec.update(ephemeral=True, session="", noFork=True, managed=True)
            spec.pop("windowsOwnedSession", None)
            module = self.module(b["provider"])
            if protected and b["provider"] == "gravity" and getattr(module, "__name__", "") == "adapters.gravity":
                module = importlib.import_module("adapters.gravity_readonly")
            async with self._temporary_adapter(spec, module) as instance:
                yield instance
            return
        # A read-only planning turn must not inherit a Worker's writable
        # sandbox. Changing the mode reopens the same dedicated session ID.
        private = not b.get("attached") and b["provider"] in ("codex", "cage")
        no_fork = bool(phase and private and b["provider"] == "codex")
        spec["managed"] = bool(phase and private)
        mode = (spec["write"], no_fork, spec["managed"])
        reset_mode = private or b["provider"] == "cage" or (WINDOWS and b["provider"] == "gravity")
        if reset_mode and self.adapter_modes.get(ident, mode) != mode:
            check(ident not in self.observers, "请先取消此成员的专属会话观察，再切换派工模式。")
            await self.release(ident)
        yield self.adapter(spec, no_fork=no_fork)

    @asynccontextmanager
    async def _temporary_adapter(self, spec, module):
        ident, generation = spec["id"], self.generation
        def push(e):
            if self.generation != generation or self.temporary.get(ident) is not instance:
                return
            if e.get("type") == "session":
                raise ValueError("临时分工返回了持久会话，未改变任何原有绑定。")
            self.event(ident, e, temporary=True)
        instance = module.Adapter(self.root, spec, push)
        self.temporary[ident] = instance
        if ident in self.turn_meters:
            self.turn_meters[ident].temporary = True
        try:
            yield instance
        finally:
            self.temporary.pop(ident, None)
            with suppress(Exception):
                await asyncio.wait_for(instance.close(), 5)

    def adapter(self, b, *, no_fork=False):
        b = dict(b, write=False)
        ident = b["id"]
        if ident in self.idle_closers:
            self.idle_closers.pop(ident).cancel()
        if ident not in self.adapters:
            generation = self.generation
            def push(e):
                if (self.generation == generation and not self.switching
                        and self.adapters.get(ident) is instance):
                    self.event(ident, e)
                elif e.get("type") == "session" and e.get("forkedFrom"):
                    raise ValueError("会话已切换，未向之前的工作间提交任务。")
            spec = self.with_settings(dict(b))
            if b["provider"] == "codex" and b.get("attached") is False:
                spec["forkOnConflict"] = not (WINDOWS or no_fork)
                if WINDOWS or no_fork:
                    spec["noFork"] = True
            instance = self.module(b["provider"]).Adapter(self.root, spec, push)
            self.adapters[ident] = instance
            self.adapter_modes[ident] = (b["write"], no_fork, bool(b.get("managed")))
        return self.adapters[ident]

    def release_when_idle(self, ident):
        # Release the dedicated app-server once after its last turn. A later
        # message resumes the same session. Subscribed clients stay connected.
        if self.closed or ident in self.observers or ident not in self.adapters:
            return
        if self.member(ident)["provider"] not in ("codex", *EXTRA):
            return
        if ident in self.idle_closers:
            self.idle_closers.pop(ident).cancel()
        def expire():
            self.idle_closers.pop(ident, None)
            if (self.closed or self.switching or ident in self.live_tasks
                    or ident in self.observers or ident not in self.adapters):
                return
            adapter = self.adapters.pop(ident)
            self.adapter_modes.pop(ident, None)
            self.launch(adapter.close())
        self.idle_closers[ident] = asyncio.get_running_loop().call_later(45, expire)

    def untrack(self, ident):
        pair = self.trackers.pop(ident, None)
        if pair:
            pair[1].cancel()
            info = self.live(ident)
            for key in ("tracking", "remoteStatus", "remoteStart"):
                info.pop(key, None)
            return pair[1]

    def track(self, b):
        """Watch public state and counters for a validated binding, never replies."""
        ident, sid, provider = b["id"], b.get("session"), b["provider"]
        if (WINDOWS or not self.selected_member(b) or not sid or self.closed or self.switching or ident in self.observers or
                provider not in ("codex","gravity") or self.trackers.get(ident, (None,))[0] == sid):
            return
        module = self.module(provider)
        metrics = getattr(module, "watch_metrics", None)
        watch = metrics or getattr(module, "watch_status", None)
        if not watch:
            return
        self.untrack(ident)
        generation, root = self.generation, self.root
        info = self.live(ident)
        info["tracking"] = True

        def current():
            return (self.generation == generation and not self.closed and not self.switching and
                    self.trackers.get(ident) == (sid, watcher) and ident not in self.observers)

        def push(event):
            if not current():
                return
            if event.get("type") == "remote":
                self.event(ident, dict(type="remote", status=event.get("status")))
            elif metrics and event.get("type") == "counters":
                self.counters(ident, event)

        async def follow():
            try:
                await watch(root, sid, push)
            except Exception:
                pass  # A status outage must never interrupt a user's turn.
            finally:
                if current():
                    self.trackers.pop(ident, None)
                    info.pop("tracking", None)
                    info.pop("remoteStart", None)
                    info["remoteStatus"] = "unknown"
                    self.changed(False)

        watcher = self.launch(follow())
        self.trackers[ident] = (sid, watcher)
        self.changed(False)

    def observe(self, b):
        ident = b["id"]
        if (WINDOWS or not self.selected_member(b) or self.private_mode or ident in self.observers
                or not b.get("session") or b["provider"] in ("peer", "cage", *EXTRA)):
            return
        self.untrack(ident)
        async def listen():
            info = self.live(ident)
            try:
                a = self.adapter(b)
                if not hasattr(a, "observe"):
                    return
                info["observing"] = True
                self.record("link", "已订阅会话的公开动态", ident)
                await a.observe()
            except Exception as e:
                self.record("error", "会话订阅失败", ident, e)
                self.toast(clean(e, 220), True)
            finally:
                info["observing"] = False
                info.pop("remoteStatus", None)
                info.pop("remoteStart", None)
                if self.observers.get(ident) is asyncio.current_task():
                    self.observers.pop(ident)
                    info["requests"] = False
                    self.track(b)
                self.changed(False)
        self.observers[ident] = self.launch(listen())

    async def release(self, ident):
        tracker = self.untrack(ident)
        if tracker:
            await asyncio.gather(tracker, return_exceptions=True)
        self.adapter_modes.pop(ident, None)
        if ident in self.idle_closers:
            self.idle_closers.pop(ident).cancel()
        task = self.observers.pop(ident, None)
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)
        adapter = self.adapters.pop(ident, None)
        if adapter:
            with suppress(Exception):
                await asyncio.wait_for(adapter.close(), 5)

    async def release_all(self):
        ids = set(self.adapters) | set(self.observers) | set(self.idle_closers) | set(self.trackers)
        await asyncio.gather(*(self.release(i) for i in ids))

    def counters(self, ident, event):
        """Project numeric metering only. Never add a bound session to a temporary turn."""
        if ident in self.live_tasks and ident not in self.temporary:
            return  # live adapters receive the authoritative sample for this turn
        member = self.member(ident)
        previous = member.get("usage", {})
        fields = {key:event[key] for key in ("input", "output", "cached", "total", "context", "window")
                  if type(event.get(key)) is int and (key != "window" or event[key] > 0)
                  and 0 <= event[key] < 10**14}
        when = event.get("sampleAt")
        if not fields or all(previous.get(k) == v for k, v in fields.items()):
            return
        if type(when) is not int or when <= 0 or when > stamp()+5000:
            return
        if when < previous.get("at", 0):
            # Metadata may arrive after a later accounting-only update.
            # Enrich only the exact same sample without re-dating it.
            if ("window" in fields and "window" not in previous and "context" in fields
                    and when == previous.get("contextAt")
                    and all(previous.get(k) == v for k, v in fields.items() if k != "window")):
                previous["window"] = fields["window"]
                self.changed()
            return
        merge(member, fields | {"scope":"session"}, "passive", sampled=when)
        self.changed()

    def event(self, ident, e, *, temporary=False):
        kind = e.get("type")
        info = self.live(ident)
        protected = (temporary and self.pipeline and self.pipeline.get("protected")
                     and info.get("flowId") == self.pipeline["id"])
        if protected and kind == "child":
            self.pipeline["guardError"] = "隔离任务出现未经工作台安排的原生子代理，已中止审批。"
            raise ValueError(self.pipeline["guardError"])
        if protected and (kind == "change" or (kind == "file" and e.get("op") != "read")):
            # Latch the failure even if a transport catches our callback exception.
            reason = "只读阶段出现了写入请求，已阻止审批。"
            self.pipeline["guardError"] = reason
            raise ValueError(reason)
        if temporary and info.get("phase") in ("proposal", "approval", "inspection", "helper", "helper_plan", "helper_check"):
            # Raw proposals and ballots never enter stream tails, activity or child records.
            if kind not in ("usage", "file"):
                return
            if kind == "file" and e.get("op") != "read":
                raise ValueError("只读阶段出现了写入请求，已阻止审批。")
        text = clean(e.get("text"), 16000)
        if kind == "usage":
            b = self.member(ident)
            updated = False
            # A passive session can keep reporting while a private turn runs.
            # Only the dispatch's own transport may contribute to its receipt.
            meter = self.turn_meters.get(ident)
            at = e.get("sampleAt")
            if (meter and temporary == (ident in self.temporary)
                    and (at is None or type(at) is int and meter.start <= at <= stamp() + 5000)):
                meter.sample(e, temporary=temporary, session=b.get("session", ""),
                             prior_cost=self.meter_costs.get(ident))
                updated = True
            if temporary:
                updated |= merge(b, e, info["turn"], temporary=True)
            elif type(e.get("sampleAt")) is int:
                if 0 < e["sampleAt"] <= stamp()+5000 and e["sampleAt"] >= b.get("usage", {}).get("at", 0):
                    updated |= merge(b, e, info.get("turn", "passive"), sampled=e["sampleAt"])
            else:
                updated |= merge(b, e, info.get("turn", "passive"))
            rows = limits(e.get("limits"))
            current = self.providers.get(b["provider"], {})
            if b["provider"] == "cage" and (current.get("authIssue") or
                    getattr(meter, "account_epoch", self.cage_account_epoch) != self.cage_account_epoch):
                # The turn still incurred its own cost. Its old subscription
                # window cannot be attributed to a newly logged-in account.
                rows = []
            if rows and not (b["provider"] == "gravity" and current.get("quotaAt")
                             and current.get("limitUntil", 0) > stamp() and limits(current.get("limits"))):
                at = stamp()
                report = dict(limits=rows, limitAt=at, limitUntil=at+900_000, fromCall=True)
                self.state["reports"][b["provider"]] = report
                for key in ("quotaAt", "quotaSource", "quotaDetail"):
                    current.pop(key, None)
                self.providers.setdefault(b["provider"], {}).update(report)
                updated = True
            if updated:
                self.changed()
        elif kind == "remote" and (info.get("observing") or info.get("tracking")):
            status = e.get("status")
            if status in ("running", "idle", "waiting", "error", "unknown") and status!=info.get("remoteStatus"):
                previous = info.get("remoteStatus")
                info["remoteStatus"] = status
                info["remoteStart"] = stamp() if status=="running" else 0
                if (status in ("idle","error") and previous in ("running","waiting")
                        and ident not in self.live_tasks):
                    self.refresh_status(self.member(ident)["provider"], completed=True)
                self.changed(False)
        elif kind == "delta":
            if not text or info.get("phase") == "plan":
                return
            # Full answers arrive separately. Transport only the visible tail of a
            # live turn so typing never competes with re-sending project history.
            info["stream"] = (info["stream"] + text)[-1400:]
            if not self.snapshot_handle and not self.closed:
                self.stream_ids.add(ident)
                if not self.stream_handle:
                    self.stream_handle = asyncio.get_running_loop().call_later(.07, self._flush_streams)
        elif kind == "session":
            s = e["id"]
            member = self.member(ident)
            origin = e.get("forkedFrom")
            if WINDOWS:
                check(not origin and member["provider"] == "codex" and not member["attached"]
                      and isinstance(s, str) and s and (not member["session"] or
                      member["session"] == s == member.get("windowsOwnedSession")),
                      "专属会话不匹配，未更改原会话。")
                check(not any(b["id"] != ident and b["session"] == s for b in self.bees),
                      "会话已绑定其他成员。")
                member["windowsOwnedSession"] = s
            if origin:
                check(member["provider"] == "codex" and member["attached"] is False
                      and origin == member["session"] and s and s != origin,
                      "Codex 分支来源与当前成员不符，未继续发送。")
                check(not any(b["provider"] == "codex" and b["session"] == s for b in self.bees),
                      "Codex 分支已绑定其他成员，未继续发送。")
                # Observation and forwarding consent are scoped to the old ID.
                observer = self.observers.pop(ident, None)
                if observer:
                    observer.cancel()
                info.update(observing=False, requests=False)
                info.pop("remoteStatus", None)
                info.pop("remoteStart", None)
                member["session"] = s
                self.state["children"] = [c for c in self.state["children"] if c["owner"] != ident]
                self.prune_points()
                self.record("link", "原会话在其他窗口打开，已从现有进度创建专属分支", ident,
                            "后续消息只发送到独立分支。原窗口的后续回复不会同步到分支。")
                self.toast(member["name"] + " 已从原进度继续，原 Codex 窗口不受影响。")
            elif member["session"] != s and not any(
                    b["id"] != ident and b["provider"] == member["provider"] and b["session"] == s
                    for b in self.bees):
                member["session"] = s
                self.changed()
            if member["session"] == s:
                self.track(member)
        elif kind == "child":
            key = str(e.get("id") or "")[:240]
            if not key:
                return
            children = self.state["children"]
            child = next((c for c in children if c["owner"] == ident and c["id"] == key), None)
            if child is None:
                child = {"id": key, "owner": ident, "slot": "node-" + uid(), "start": stamp(), "status": "", "text": "",
                         "name":next_name("native", self.bees+children)}
                children.append(child)
                del children[:-100]
                self.prune_points()
            name = child["name"]
            child["sourceName"] = clean(e.get("name") or child.get("sourceName"), 80)
            status = e.get("status") or "running"
            if status != child["status"]:
                self.record("child", name + " · " + {"running":"执行中","done":"完成","error":"异常","stopped":"停止","waiting":"等待"}.get(status, "更新"), ident, text)
            child.update(name=name, parent=str(e.get("parent") or child.get("parent") or "")[:240],
                         status=status, at=stamp(), text=text[:1500] or child["text"])
            if ident in self.live_tasks and info.get("flowId"):
                child.update(run=info["flowId"], step=info.get("step", ""))
            self.changed()
        elif kind == "file":
            self.file_activity(ident, e)
        elif kind == "change":
            change = self.file_activity(ident, e, fallback=True)
            if change:
                path = change["path"]
                if text!="请求编辑" and change["phase"]!="failed":
                    self.changes.note(path, "工具报告", ident)
                self.record("change", clean(path, 140), ident, text)
        elif kind == "incoming" and text:
            if self.private_mode:
                return
            if self.member(ident)["provider"] == "gravity":
                self.refresh_quota(automatic=True)
            receipt = self.message(ident, "user", text, passive=True)
            self.transfer("reply", ident, receipt["to"])
            self.record("chat", "原会话发来新消息", ident)
            if info.get("observing") and info.get("requests") and not self.stopping:
                self._outbound(self.member(ident), text, passive=True)
        elif kind in ("activity", "status") and text:
            info["summary"] = text[:160]
            self.record(kind, text[:140], ident, text if len(text) > 140 else "")

    async def approve(self, kind, timeout=None, **body):
        check(len(self.pending) < 24, "待处理请求过多。")
        future = asyncio.get_running_loop().create_future()
        ident = uid()
        self.pending[ident] = (dict(id=ident, type=kind, at=stamp(), **body), future)
        self.changed(False)
        self.send({"type":"inbox", "from":"待确认"})
        try:
            return await asyncio.wait_for(future, timeout)
        except TimeoutError:
            return False
        finally:
            self.pending.pop(ident, None)
            self.changed(False)

    def resolve(self, ident, allow):
        check(ident in self.pending, "此请求已过期或已处理。")
        _, future = self.pending[ident]
        if not future.done():
            future.set_result(bool(allow))

    def deny_all(self):
        for _, future in self.pending.values():
            if not future.done():
                future.set_result(False)
        self.pending.clear()


    def refresh_quota(self, *, automatic=False):
        """Account queries run off the critical path. Never poll an idle client."""
        if self.closed or self.switching or not self.root or not self.source_enabled("gravity"):
            return
        epoch = self.provider_epoch["gravity"]
        data = self.providers.setdefault("gravity", {})
        # Task receipts still flow. On battery or under thermal pressure,
        # reuse a valid, explicitly dated account sample until its own reset.
        if (automatic and self.low_power and data.get("limitUntil", 0) > stamp()
                and limits(data.get("limits")) and data.get("quotaAt")):
            return
        try:
            read = getattr(self.module("gravity"), "refresh_usage", None)
        except Exception:
            data.update(quotaDetail="无法加载 Antigravity 额度查询组件。")
            self.changed(False)
            return
        if not read or data.get("quotaLoading"):
            return
        gen = self.generation
        data.update(quotaLoading=True)
        self.changed(False)

        async def query():
            try:
                result = await asyncio.wait_for(read(self.root) if WINDOWS else read(), 35)
                rows = limits(result.get("limits"))
            except Exception:
                result = dict(quotaDetail="额度查询未完成，可重试或在 Antigravity 的 Models & Usage 中查看。")
                rows = []
            if self.closed or gen != self.generation or self.provider_epoch["gravity"] != epoch:
                return
            current = self.providers.setdefault("gravity", {})
            current.update(quotaLoading=False, quotaDetail=clean(result.get("quotaDetail"), 300))
            if rows:
                at = result.get("quotaAt") or stamp()
                report = dict(limits=rows, limitAt=at, limitUntil=at+900_000,
                              quotaAt=at, quotaSource=clean(result.get("quotaSource"), 100), fromCall=False)
                current.update(report)
                self.state["reports"]["gravity"] = report
            self.changed(bool(rows))
        self.launch(query())

    def _stop_gravity_watch(self):
        if self.gravity_watch:
            self.gravity_watch.close()
            self.gravity_watch = None
        self.gravity_pending = False

    def desktop_status(self):
        if not self.source_enabled("cage"):
            return
        if self.desktop_watch:
            self.desktop_watch.refresh()
            return
        create = getattr(self.module("cage"), "watch_presence", None)
        if not create:
            return
        def push(state):
            if (self.closed or state == self.desktop or not self.source_enabled("cage")
                    or state not in ("awake", "asleep", "unknown")):
                return
            self.desktop = state
            if state == "asleep":
                self.relay.desktop_sleep()
            self.changed(False)
            if self.root and not self.switching:
                self.refresh_status("cage", wake=True)
        self.desktop_watch = create(push)
        if hasattr(self.desktop_watch, "on_account_change"):
            self.desktop_watch.on_account_change = lambda: self.refresh_status("cage", wake=True)

    def cage_unavailable(self, reason):
        """Invalidate this Code account's sessions and quota, not Desktop or any saved binding."""
        data = self.providers.setdefault("cage", {})
        if not data.get("authIssue"):
            self.cage_account_epoch += 1
        self.cage_attempt = 0
        data.update(available=False, authIssue=reason, detail=reason, sessions=[],
                    codeLogin="unknown",codeStatus="signed_out" if "未登录" in reason else "unknown",
                    actions=[a for a in data.get("actions", ()) if a.get("id")!="refresh_limits"])
        for key in ("limits", "limitAt", "limitUntil", "fromCall", "quotaSource", "quotaDetail"):
            data.pop(key, None)
        self.state["reports"].pop("cage", None)
        self.changed()

    async def check_cage_login(self, target, delegate):
        """Recheck a selected Code account before accepting a draft or paying for a plan."""
        if not self.source_enabled("cage"):
            return
        members = delegate.get("members", []) if isinstance(delegate, dict) else None
        if not any(b["provider"]=="cage" and (b["id"]==target or target=="flow" and b["enabled"] and
                   (isinstance(members,list) and b["id"] in members or members is None and b["role"]!="router"))
                   for b in self.bees):
            return
        probe = getattr(self.module("cage"), "account_issue", None)
        if probe is None:
            return
        root, generation = self.root, self.generation
        issue = await probe()
        check(self.generation == generation and self.root == root and not self.switching and not self.closed,
              "工作间已变更，请核对收件人。")
        if issue:
            previous = self.providers.get("cage", {})
            if ((previous.get("codeLogin") == "signed_in" or previous.get("codeStatus")=="conflict")
                    and previous.get("authIssue")
                    and getattr(self.module("cage"), "test_connection", None)):
                # A cached roster alone cannot resolve a disagreement with
                # the actual Code profile. Preserve the block until rechecked.
                await self.discover("cage", automatic=True, diagnostic=True)
            else:
                self.cage_unavailable(issue)
        elif issue == "" and (self.providers.get("cage", {}).get("authIssue")
                              or self.providers.get("cage", {}).get("mounted") is False):
            # An explicit send may recheck access after the user handled a
            # macOS prompt. A focus or wake event must never queue another chdir.
            await self.discover("cage", automatic=True,
                                diagnostic=bool(self.providers["cage"].get("mountPending")))

    def refresh_cage_quota(self):
        if not self.source_enabled("cage"):
            return
        """A stale cache can be renewed once per foreground or connection event."""
        data = self.providers.get("cage", {})
        now = stamp()
        if (self.closed or self.switching or self.configuring or self.jobs or not self.root
                or not data.get("available") or data.get("loading")
                or not any(b["provider"] == "cage" and b["enabled"] for b in self.bees)
                or not any(a.get("id") == "refresh_limits" for a in data.get("actions", ()))
                or (data.get("limitUntil", 0) > now and limits(data.get("limits")))
                or self.cage_meter and not self.cage_meter.done()
                or 0 <= now - self.cage_attempt < 90_000):
            return
        read = getattr(self.module("cage"), "refresh_usage", None)
        if not read:
            return
        self.cage_attempt = now
        account_epoch = self.cage_account_epoch
        gen = self.generation
        data["quotaLoading"] = True
        self.changed(False)

        async def query():
            try:
                result = await asyncio.wait_for(read(), 80)
                rows = limits(result.get("limits"))
                observed = result.get("limitAt", 0)
            except Exception:
                rows, observed = [], 0
            if gen != self.generation or self.closed or self.switching:
                return
            current = self.providers.get("cage", {})
            current.pop("quotaLoading", None)
            if current.get("authIssue") or self.cage_account_epoch != account_epoch:
                self.changed(False)
                return
            if rows and stamp()-900_000 < observed <= stamp()+5000:
                if current.get("limitAt", 0) <= observed:
                    report = dict(limits=rows,limitAt=observed,limitUntil=observed+900_000,
                                  quotaSource="Cage 默认账号",fromCall=False)
                    current.update(report)
                    current.pop("quotaDetail", None)
                    self.state["reports"]["cage"] = report
            elif not limits(current.get("limits")) or current.get("limitUntil", 0) <= stamp():
                current["quotaDetail"] = "Cage 暂未返回有效额度，可在此处手动查询。"
            self.changed(bool(rows))
        self.cage_meter = self.launch(query())

    def refresh_status(self, provider=None, *, completed=False, wake=False):
        """Only real client activity, foregrounding and wake trigger rechecks."""
        if self.closed or self.switching or not self.root:
            return
        if not provider:
            self.desktop_status()
            self.balance.request()
        now = stamp()
        for name in ((provider,) if provider else DESKTOP):
            if name not in DESKTOP or not self.source_enabled(name):
                continue
            current = self.providers.get(name) or {}
            account_wake = name == "cage" and wake
            if account_wake and (current.get("loading") or current.get("refreshing")):
                self.cage_probe_pending = True
                continue
            if (name == "peer" or current.get("loading") or current.get("refreshing")
                    or current.get("quotaLoading") and not account_wake or self.configuring):
                continue
            if self.jobs and current.get("available") and not account_wake:
                # The live turn already owns a stream of usage / status events.
                # Never replace its session list halfway through a handoff.
                continue
            elapsed = now - self.checked.get(name, 0)
            recent = current.get("limitUntil", 0) > now and limits(current.get("limits"))
            debounce = 2_000 if name=="cage" and current.get("authIssue") and not completed else (
                10_000 if completed else 30_000)
            if not wake and 0 <= elapsed < debounce:
                continue
            if (self.low_power and not wake and not completed and current.get("available")
                    and recent and 0 <= elapsed < 300_000):
                continue
            if wake or not current.get("available") or (not completed and elapsed >= 180_000):
                self.checked[name] = now
                self.launch(self.discover(name, automatic=True))
            elif completed or not recent:
                self.checked[name] = now
                if name == "gravity":
                    self.refresh_quota(automatic=not wake)
                elif name == "cage":
                    self.refresh_cage_quota()
                else:
                    self.launch(self.discover(name, automatic=True))

    async def discover(self, provider=None, *, connection_gen=None, automatic=False, diagnostic=False,
                       desktop_connect=False):
        if (not self.root or self.closed or self.switching
                or connection_gen is not None and connection_gen != self.generation):
            return
        gen, root = self.generation, self.root
        if provider in (None, "dsh"):
            self.balance.request()
        if provider in EXTRA:
            self.sync_extras()
            self.changed(False)
            return
        if not WINDOWS and provider in (None, "cage") and not automatic and not diagnostic:
            self.desktop_status()
        if provider in (None, "gravity") and connection_gen is None and not diagnostic:
            self.refresh_quota(automatic=automatic)
        async def read(name):
            if gen != self.generation or not self.source_enabled(name):
                return
            epoch = self.provider_epoch[name]
            previous = self.providers.get(name, {})
            if previous.get("loading") or previous.get("refreshing"):
                if connection_gen is not None:
                    self.gravity_pending = True
                return
            began = stamp()
            self.checked[name] = began
            background = automatic and bool(previous.get("available"))
            defer_mount = name=="cage" and automatic and not diagnostic and previous.get("mountPending")
            def may_switch():
                return (name == "cage" and not WINDOWS and desktop_connect and not diagnostic
                        and not automatic and not self.private_mode and self.source_enabled("cage")
                        and not self.state.get("desktopLinkRevoked")
                        and self.preferences.get("cageDesktopAuto") is True and self.relay.server is not None
                        and self.generation == gen and self.root == root and self.provider_epoch[name] == epoch
                        and not (self.closed or self.switching or self.configuring or self.jobs or self.stopping))
            tried_switch = False
            self.providers[name] = previous | dict(loading=not background, refreshing=background)
            self.changed(False)
            while True:
                if name == "cage":
                    self.cage_probe_pending = False
                    account_epoch = self.cage_account_epoch
                if name == "gravity":
                    self._stop_gravity_watch()
                try:
                    module = self.module(name)
                    quick = automatic and name == "cage" and getattr(module, "check_connection", None)
                    # A host roster alone cannot prove recovery of a failed
                    # guest account or mount check. Repeat the deeper read.
                    guest_failed = name=="cage" and (previous.get("codeLogin") in ("signed_out", "unknown")
                                                    or bool(previous.get("authIssue")) or previous.get("mounted") is False)
                    manual = (diagnostic or guest_failed or may_switch()) and getattr(module, "test_connection", None)
                    probe = manual or quick or module.discover
                    options = {"defer_mount": True} if manual and defer_mount else {}
                    if not manual and not quick and name == "gravity" and (watch := getattr(module, "watch_connection", None)):
                        self.gravity_watch = watch(root, lambda: self.launch(
                            self.discover("gravity", connection_gen=gen)))
                        options["watch"] = self.gravity_watch
                    readonly = diagnostic and name == "gravity" and not WINDOWS and getattr(module, "probe_readonly", None)
                    if readonly:
                        # Start each adapter inside its task. A superseding test can
                        # cancel gather before either child has had a chance to run.
                        async def timed(method, seconds, **kwargs):
                            async with asyncio.timeout(seconds):
                                return await method(root, **kwargs)
                        result, cli = await asyncio.gather(timed(probe, 22, **options),
                                                          timed(readonly, 32), return_exceptions=True)
                        if isinstance(result, BaseException):
                            result = dict(available=False, detail="Antigravity 桌面连接未响应。", sessions=[], actions=[], models=[])
                        if isinstance(cli, BaseException):
                            cli = dict(available=False, detail="受控 CLI 检查未完成，请核对 agy 登录状态。")
                        result["readonly"] = cli | dict(at=stamp())
                    else:
                        result = await asyncio.wait_for(probe(root, **options), 32 if manual else 22)
                    # Only a workspace open or explicit settings save may change
                    # Cage's active project. Focus and test buttons never do so.
                    if (not tried_switch and may_switch() and result.get("bridgeVerified")
                            and result.get("desktopAccount") == "ready" and result.get("shared")
                            and not result.get("mountPending") and result.get("mounted") is not False
                            and result.get("desktopProject", {}).get("state") == "switch"):
                        switch = next((a["id"] for a in result.get("actions", ())
                                       if a.get("id","").startswith("desktop_project_")), None)
                        if switch and hasattr(module,"activate_desktop"):
                            tried_switch = True
                            try:
                                await module.activate_desktop(root, switch, current=may_switch)
                            except (OSError, RuntimeError, ValueError):
                                # A switched or busy host must never trigger a
                                # second mutation. Read the effective grant once.
                                pass
                            if may_switch():
                                if manual:
                                    result = await asyncio.wait_for(manual(root), 32)
                                else:
                                    result = await asyncio.wait_for(module.check_connection(root), 22)
                    if quick and result.get("available") and previous.get("models"):
                        result.update({k:previous[k] for k in ("models","modelNote") if k in previous})
                except Exception as e:
                    reason = "" if diagnostic else clean(e, 240)
                    result = dict(available=False, detail=reason or "连接检查未完成，请检查本机客户端。", sessions=[], actions=[], models=[])
                if (gen != self.generation or root != self.root or self.switching or self.closed
                        or self.provider_epoch[name] != epoch):
                    return
                if name == "cage":
                    if self.cage_probe_pending:
                        if result.get("mountPending"):
                            defer_mount = True
                        continue  # Coalesce a burst of account changes into one fresh read.
                    if account_epoch != self.cage_account_epoch:
                        self.providers[name].update(loading=False, refreshing=False)
                        self.changed(False)
                        return
                    if result.get("cageDesktop") in ("awake","asleep","unknown"):
                        self.desktop = result["cageDesktop"]
                        if self.desktop == "asleep":
                            self.relay.desktop_sleep()
                    if ("codeLogin" not in result and not result.get("available")
                            and previous.get("codeLogin") in ("signed_out","unknown")):
                        result["codeLogin"] = "unknown"
                if background and (self.jobs or self.configuring) and connection_gen is None:
                    self.providers[name].pop("refreshing", None)
                    if name == "cage" and result.get("authIssue"):
                        self.cage_unavailable(result["authIssue"])
                    self.changed(False)
                    return
                # A socket transition during a ping or index read invalidates that result.
                if name != "gravity" or not self.gravity_pending:
                    break
            if "limits" in result:
                observed = result.get("limitAt") or stamp()
                result.update(limits=limits(result["limits"]), limitAt=observed, limitUntil=observed+900_000)
            # A session's account may differ from the desktop's default. Keep
            # its explicitly timestamped report when discovery has no live data.
            if name == "cage" and result.get("authIssue"):
                if not previous.get("authIssue"):
                    self.cage_account_epoch += 1
                self.cage_attempt = 0
                self.state["reports"].pop(name, None)
                self.changed()
            if result.get("clearAccount"):
                self.state["reports"].pop(name, None)
                self.changed()
            fresh = self.state["reports"].get(name)
            if (fresh and fresh["limitUntil"] > stamp() and limits(fresh.get("limits"))
                    and (fresh["limitAt"] >= began or name == "cage" and fresh["limitAt"] >= result.get("limitAt",0)
                         or fresh.get("quotaAt") or not result.get("limits"))):
                result.update(fresh)
            if name == "gravity":
                live = self.providers.get(name, {})
                if not diagnostic and live.get("readonly"):
                    result["readonly"] = live["readonly"]
                result.update({k:live[k] for k in ("quotaLoading","quotaDetail","quotaSource")
                               if live.get(k)})
            old = self.providers.get(name, {})
            if (not result.get("authIssue") and not result.get("clearAccount") and not result.get("limits") and old.get("limitUntil", 0) > stamp()
                    and limits(old.get("limits"))):
                result.update({k:old[k] for k in ("limits","limitAt","limitUntil","fromCall","quotaAt","quotaSource")
                               if k in old})
            if name == "cage" and not WINDOWS:
                result["desktopLink"] = self.relay.prepare_desktop(result)
            self.providers[name] = result | dict(loading=False)
            if name == "cage":
                if self.cage_meter and not self.cage_meter.done():
                    self.providers[name]["quotaLoading"] = True
                elif not diagnostic:
                    self.refresh_cage_quota()
            if name in ("codex","gravity"):
                visible = {s["id"] for s in result.get("sessions", ())}
                for b in self.bees:
                    if b["provider"] == name and b["session"] and b["id"] not in self.observers:
                        if result.get("available") and b["session"] in visible:
                            self.track(b)
                        elif b["id"] not in self.live_tasks:
                            self.untrack(b["id"])
                            self.live(b["id"])["remoteStatus"] = "unknown"
            self.changed(False)
            return result
        async def one(name):
            # Join any ongoing discovery before a user-requested deep check.
            # WebKit stays responsive and no client is probed twice in parallel.
            if not self.source_enabled(name):
                return
            key = (gen,name,self.provider_epoch[name])
            active = self.provider_reads.get(key)
            if active and (diagnostic or name=="cage" and desktop_connect):
                await active.wait()
                if gen != self.generation or self.provider_epoch[name] != key[-1]:
                    return
            if key in self.provider_reads:
                if connection_gen is not None:
                    self.gravity_pending = True
                return
            event = self.provider_reads[key] = asyncio.Event()
            try:
                return await read(name)
            finally:
                if self.provider_reads.get(key) is event:
                    self.provider_reads.pop(key)
                event.set()
                if diagnostic and self.generation==gen and self.provider_epoch[name]==key[-1]:
                    current = self.providers.get(name,{})
                    if current.get("loading"):
                        current["loading"] = current["refreshing"] = False
                        self.changed(False)
        if provider:
            check(provider in PROVIDER and provider != "peer", "来源无效。")
            return await one(provider)
        await asyncio.gather(*(one(p) for p in ([provider] if provider else ("codex", "cage", "gravity"))))

    async def configure(self, name, action):
        self.no_work()
        check(name in DESKTOP and self.source_enabled(name), "请先在接入清单中选择这个 Agent。")
        if action == "refresh_limits":
            check(not self.cage_meter or self.cage_meter.done(), "正在查询 Cage 额度，请稍候。")
            self.cage_attempt = stamp()
        option = next((a for a in self.providers.get(name, {}).get("actions", []) if a["id"] == action), None)
        check(self.root and option, "请重新检查连接。")
        self.configuring = True
        self.changed(False)
        try:
            result = await self.module(name).configure(self.root, action)
            if action == "refresh_limits":
                self.state["reports"].pop(name, None)
            self.toast(result)
            self.record("link", option["label"], detail=result)
        finally:
            self.configuring = False
            self.changed(False)
            if name == "gravity" and any(self.providers.get(name, {}).get(k) for k in ("loading","refreshing")):
                self.gravity_pending = True
            await self.discover(name)

    async def refresh_cage(self):
        info = self.providers.get("cage", {})
        if (self.closed or self.switching or not self.root or not self.source_enabled("cage")
                or info.get("shared") is False or info.get("mounted") is False or info.get("mountPending")):
            return
        # Code availability controls inference. An enabled Desktop peer can
        # independently use this project's existing share for cache refresh.
        if not (info.get("available") and any(b["provider"] == "cage" for b in self.bees)):
            if self.private_mode or info.get("shared") is not True or info.get("bridge") != "loaded":
                return
            def paired_desktop(b):
                pair = self.state["peers"].get(b["id"])
                return (b["provider"] == "peer" and b.get("client") == "cage" and b.get("enabled") is True
                        and isinstance(pair, dict) and pair.get("client") == "cage"
                        and (not pair.get("desktopAuto") or self.relay.peer_active(b["id"]))
                        and isinstance(pair.get("hash"), str) and re.fullmatch(r"[0-9a-f]{64}", pair["hash"]))

            if not any(paired_desktop(b) for b in self.bees):
                return
        try:
            await self.module("cage").refresh(self.root)
            alert = ""
        except Exception:
            alert = "Cage 文件缓存刷新失败，请在重新连接后核对。"
        if self.file_alert != alert:
            self.file_alert = alert
            self.changed(False)

    def roster_copy(self):
        # A new folder gets new identities and no existing conversation, trust,
        # workspace-write capability, queued mail, usage or plugin credentials.
        agents = [b for b in self.bees if b["provider"] != "peer" and self.selected_member(b)]
        check(any(b["role"]=="king" for b in agents), "请先将 Supervisor 设为可在新目录独立启动的成员。")
        keys = {b["id"]:uid() for b in agents}
        result = []
        for b in agents:
            result.append(bee(b["name"],b["role"],b["style"],b["provider"],id=keys[b["id"]],
                              model=b["model"], duty=b["duty"], enabled=b["enabled"],
                              autoName=b.get("autoName",False), parent=keys.get(b["parent"],"")))
        self.validate(result)
        return result

    async def open(self, value, copy_from=None):
        self.no_work()
        if self.needs_setup:
            self.pending_workspace = (value, copy_from)
            self.flush()
            return
        check(not self.switching, "正在切换项目。")
        root = workspace(value)
        if copy_from is not None:
            check(self.root and self.root == copy_from, "原工作间已切换，请重新选择。")
            check(root != self.root and not self.store.path(root).exists(),
                  "此工作间已有单独配置，未覆盖。请直接打开它，或选择新目录。")
        if root == self.root:
            if not self.fs_ok:
                self.send(dict(type="watch", path=root))
            self.changes.on_batch([], force=True, announce=False)
            self.launch(self.discover(desktop_connect=True))
            self.flush()
            return
        data = self.store.load(root)
        if not self.store.path(root).exists() and self.preferences.get("sources"):
            data["bees"] = starter(list(self.selected_sources), private=self.private_mode)
        if copy_from is not None:
            data["bees"] = self.roster_copy()
        self.switching = True
        try:
            self.generation += 1
            self._stop_gravity_watch()
            if self.cage_meter and not self.cage_meter.done():
                self.cage_meter.cancel()
                await asyncio.gather(self.cage_meter, return_exceptions=True)
            self.cage_meter = None
            self.deny_all()
            self.relay.reset()
            if self.changes:
                await self.changes.close()
            await self.release_all()
            self.save()
            self.state = data
            for name in tuple(self.state["reports"]):
                if not self.source_enabled(name):
                    self.state["reports"].pop(name, None)
            self.briefs = {}
            self.sync_books(self.bees)
            self.reset_canvas()
            self.runtime, self.providers, self.locks = {}, {}, {}
            self.meter_costs.clear()
            self.sync_extras()
            self.checked.clear()
            for msg in self.state["messages"]:
                if msg.get("pending") and any(m["id"] == msg["to"] for m in self.bees):
                    self._keep_reply(msg["to"], msg)
            self.file_alert = ""
            self.auto_budget = 0
            self.round_trips = False
            self.fs_ok = False
            self.fs_at = 0
            self.changes = Changes(root, lambda: self.changed(False), self.refresh_cage)
            self.changes.restore(self.state["runs"])
            self.send(dict(type="watch", path=root))
            self.flush()
            self.changes.on_batch([], force=True, announce=False)
            self.launch(self.discover(desktop_connect=True))
        finally:
            self.switching = False

    async def close(self):
        self.closed = True
        if self.snapshot_handle:
            self.snapshot_handle.cancel()
            self.snapshot_handle = None
        self._reset_streams()
        await self.updates.close()
        await self.balance.close()
        if self.desktop_watch:
            await self.desktop_watch.aclose()
            self.desktop_watch = None
        self._stop_gravity_watch()
        self.generation += 1
        self.deny_all()
        await self.stop()
        if self.changes:
            await self.changes.close()
        await self.relay.close()
        await self.release_all()
        for t in list(self.background):
            t.cancel()
        await asyncio.gather(*self.background, return_exceptions=True)
        self.save()

    async def command(self, action, params):
        if action in ("ready", "updateForeground") and type(params.get("lowPower")) is bool:
            self.low_power = params["lowPower"]
        if action == "updateForeground":
            self._update_foreground(params.get("active"))
            return
        if action == "supervisorSkill":
            self.send(dict(type="supervisorSkill", body=BRIEFING))
            return
        if action == "setSources":
            initial = self.needs_setup
            await self.set_sources(params.get("sources"), cage_auto=params.get("cageDesktopAuto"))
            if initial and not self.needs_setup:
                self.updates.set_foreground(self._update_active)
            return
        if action == "setAutoDownload":
            self.updates.set_auto_download(params.get("enabled"))
            return
        if action == "downloadUpdate":
            self.updates.download()
            return
        if action == "cancelDownload":
            self.updates.packages.cancel()
            return
        if action == "revealDownload":
            self.updates.download(lambda name: self.send(dict(type="showDownload", name=name)))
            return
        if action == "checkUpdate":
            self.updates.request(manual=True)
            return
        if action == "setAutoUpdate":
            enabled = self.updates.set_automatic(params.get("enabled"))
            if enabled and not self.needs_setup:
                self.updates.request()
            return
        if action == "activated" and not self.root:
            if not self.needs_setup:
                self.updates.request()
            return
        if self.needs_setup:
            check(action in ("open","ready"), "请先选择接入的 Agent。")
        if action == "testPreferences":
            self.launch(self.preference_command(action, params))
            return
        if action in ("savePreferences", "updateCredential"):
            await self.preference_command(action, params)
            return
        if action == "ready":
            first = self.updates.start(params.get("appVersion"), params.get("updatesOffline") is True)
            if self.preference_error:
                self.toast(self.preference_error, True)
            self.flush()
            if first or "updateForeground" in params:
                self._update_foreground(params.get("updateForeground", True))
            return
        if action == "open":
            await self.open(params["path"],params.get("copyFrom"))
            return
        if (action == "discover" and params.get("provider") in (None, "dsh")
                and params.get("root", "") == self.root and not self.closed and not self.switching):
            # Account refresh is independent of opening a workspace or probing
            # other desktop providers. A manual general refresh includes it.
            self.balance.request(manual=True)
            if not self.root or params.get("provider") == "dsh":
                self.sync_extras()
                self.changed(False)
                return
        check(not self.switching, "正在切换项目。")
        check(self.root and params.get("root") == self.root, "请选择当前项目文件夹。")
        if action == "files":
            self.fs_at = stamp()
            self.changes.on_batch(params["items"], params.get("force", False),
                                  lost=params.get("lost", False), directories=params.get("directories", ()))
            self.disk_activity(params["items"])
            if self.pipeline:
                recent = self.pipeline["changes"]
                for item in params["items"]:
                    name = item.get("path", "")
                    if allowed(name) and name not in recent:
                        recent.append(name)
                del recent[:-80]
        elif action == "watching":
            self.fs_ok = bool(params.get("ok"))
            if self.fs_ok:
                self.changes.on_batch([], force=True, announce=False)
            self.changed(False)
        elif action == "activated":
            # Each check publishes its own changes. A throttled foreground
            # event must not resend the transcript or interrupt a live delta.
            self.updates.request()
            if params.get("wake"):
                self.changes.on_batch([], force=True, announce=False)
            self.refresh_status(wake=bool(params.get("wake")))
        elif action == "testConnections":
            start_connection_test(self, params)
        elif action == "discover":
            self.launch(self.discover(params.get("provider")))
        elif action == "configure":
            check(not WINDOWS, "Windows 版不绑定桌面客户端。")
            await self.configure(params["provider"], params["option"])
        elif action == "preview":
            path, root = params["path"], self.root
            previous = next((r for r in self.changes.files() if r["path"] == path), None)
            check(previous is not None, "文件不在本项目的变更列表中。")
            result = await asyncio.to_thread(preview, root, path)
            if root == self.root:
                self.send(dict(type="preview", path=path, historical=bool(previous.get("historical")), **result))
        elif action in ("historyPreview", "trimHistory"):
            trim_history(self, params, action == "trimHistory")
        elif action == "layout":
            self.layout(params)
        elif action in ("handbook","saveBook","revealBook"):
            self.book_action(action, params)
        elif action == "promote":
            self.no_work()
            current = next((b for b in self.bees if b["role"] == "king"), None)
            check(current and current["id"] == params.get("previous"), "主管刚刚变更，请重新选择。")
            b = self.member(params.get("id"))
            check(b["provider"] != "peer" and b["enabled"] and b is not current,
                  "请选择已启用且能主动执行任务的成员。")
            issue = self.auto_issue(b)
            check(not issue, issue)
            await self.edit(b | dict(role="king", parent="", enabled=True, write=False))
            self.flush()
            self.send(dict(type="promoted", id=b["id"]))
        elif action == "edit":
            location = point(params["point"]) if params.get("point") is not None else None
            ident = await self.edit(params["bee"])
            if location is not None:
                self.state["positions"][ident] = location
            # Publishing an edit first closes the gap in which an old card
            # addressed the new provider. A new node has no prior recipient:
            # let saved set the canvas focus before its first snapshot.
            if params["bee"].get("id"):
                self.flush()
            self.send(dict(type="saved", id=ident))
        elif action == "remove":
            await self.remove(params["id"])
        elif action == "observe":
            check(not WINDOWS, "Windows 版不观察桌面会话。")
            b = self.member(params["id"])
            check(b["id"] not in self.live_tasks, "请先结束该成员的工作。")
            if params.get("on"):
                if params.get("requests"):
                    self.ready_member(b)
                    check(b["session"] and b["provider"] in ("codex","gravity"), "请先选择一个双向会话。")
                self.live(b["id"])["requests"] = bool(params.get("requests"))
                self.observe(b)
            else:
                self.live(b["id"])["requests"] = False
                await self.release(b["id"])
                self.track(b)
        elif action == "preset":
            self.no_work()
            check(not self.state["peers"], "请先移除外部配对成员。")
            await self.release_all()
            for b in self.bees:
                self._delivered(b["id"], self.live(b["id"]).get("mail", []), "模板已更换，未回传")
            selected = list(self.selected_sources)
            group = (starter(selected, private=self.private_mode) if params.get("mixed") else
                     starter(["codex"] if "codex" in selected else [selected[0]]))
            self.state.update(bees=group, children=[], positions={})
            self.sync_extras()
            self.sync_books(self.bees)
            self.reset_canvas()
            self.runtime, self.locks = {}, {}
            self.meter_costs.clear()
            self.state["trust"] = self.round_trips = False
            self.auto_budget = 0
            self.record("member", "已应用新的蜂群模板")
        elif action == "trust":
            self.state["trust"] = bool(params.get("on"))
            self.round_trips = self.state["trust"] and bool(params.get("roundTrips"))
            self.auto_budget = 6 if self.state["trust"] else 0
            self.record("link", "允许本组自主转发 6 次" if self.auto_budget else "新转发需要确认")
        elif action == "approve":
            self.resolve(params["id"], params.get("allow"))
        elif action == "resumeMail":
            self.resume_mail(params["id"])
        elif action == "send":
            self.check_project_dispatch(params)
            images = validate_images(params.get("images", []))
            await self.submit(checked(params["text"]), params["target"], bool(params.get("interrupt")),
                              delegate=params.get("delegate"), flow=params.get("flow"), images=images,
                              recipient=params.get("imageRecipient"))
            self.send(dict(type="submitted", token=params.get("token")))
        elif action == "pause":
            check(self.pipeline and not self.stopping, "没有运行中的流水线。")
            if self.gate.is_set():
                self.gate.clear()
                self.record("status", "已暂停后续派工，当前轮继续")
            else:
                self.gate.set()
                self.record("status", "继续派工")
            self.pipeline["status"] = "running" if self.gate.is_set() else "paused"
        elif action == "returnBatch":
            await self.return_batch(params)
        elif action == "stop":
            await self.stop()
        elif action == "clear":
            self.no_work()
            self.changes.history.clear()
            self.meter_costs.clear()
            self.state.update(messages=[], events=[], runs=[], children=[], reports={}, transfers=[])
            self.reset_canvas()
            for data in self.providers.values():
                if data.get("fromCall"):
                    for k in ("fromCall","limits","limitAt","limitUntil"):
                        data.pop(k, None)
            for b in self.bees:
                b.pop("usage", None)
                b.pop("shortUsage", None)
            self.runtime = {k: dict(v, status="idle", stream="", summary="") for k,v in self.runtime.items()}
            for info in self.runtime.values():
                info.pop("mail", None)
            self.changed()
        else:
            raise ValueError("未知操作。")

