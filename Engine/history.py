"""Project-local retention. Never edit a provider's own history or relay queue."""
import json

from common import check, clean, digest


def _protected(state, runtime):
    held = {ident for info in runtime.values() for _, _, ident in info.get("mail", ())}
    for peer in state.get("peers", {}).values():
        for item in peer.get("queue", ()):
            held.update((item.get("id"), item.get("replyTo")))
    for msg in state["messages"]:
        if msg.get("pending") or msg.get("delivery") in (
                "等待确认", "已排队", "处理中", "已加入队列", "等待外部回复"):
            held.add(msg["id"])
    refs = {m["id"]: (m.get("replyTo"), m.get("topic")) for m in state["messages"]}
    stack = list(held)
    while stack:
        for parent in refs.get(stack.pop(), ()):
            if parent and parent not in held:
                held.add(parent)
                stack.append(parent)
    return held


def _referenced(messages, ids):
    return any(m.get("replyTo") in ids or m.get("topic") in ids
               for m in messages if m["id"] not in ids)


def _delivered(state, held, only=None):
    """Prune only fully consumed local handoffs. Pending, partial and external mail survive."""
    local = {b["id"] for b in state["bees"] if b["provider"] != "peer"}
    messages = state["messages"]
    index = {m["id"]:m for m in messages}
    remove = set()
    for m in messages:
        if only is not None and m["id"] not in only:
            continue
        if (m.get("delivery") != "已回传" or m.get("run") or m.get("passive")
                or m["from"] not in local or m["to"] not in local or len(m["text"]) > 2500):
            continue
        pair = {m["id"]}
        if m.get("replyTo"):
            question = index.get(m["replyTo"])
            if (not question or question.get("delivery") != "已回复" or question.get("run")
                    or question.get("passive") or question["from"] != m["to"] or question["to"] != m["from"]):
                continue
            pair.add(question["id"])
        if not held.intersection(pair) and not _referenced(messages, pair):
            remove.update(pair)
    return remove


def retire_mail(state, runtime, ids):
    remove = _delivered(state, _protected(state, runtime), ids)
    if remove:
        state["messages"] = [m for m in state["messages"] if m["id"] not in remove]


def _eligible(run, messages, held, children):
    if (run.get("status") != "done" or not run.get("end") or run.get("compacted")
            or run.get("blocker") or run.get("verification") == "unverified"):
        return set()
    if not any(m["to"] == "user" and m.get("stage") == "final" and m["text"].strip() for m in messages):
        return set()
    if any(c.get("status") != "done" for c in children):
        return set()
    if any(s.get("status") != "done" for s in run.get("steps", ())):
        return set()
    members = run.get("participants", {})
    if any(p.get("status") not in ("done", None) for p in members.values()):
        return set()
    remove = set()
    for m in messages:
        if m["id"] in held or m.get("pending") or m.get("passive"):
            return set()
        if "user" in (m["from"], m["to"]):
            continue
        # Do not infer linkage from time, similar text or the current roster.
        if (m["to"] != "flow" or m["from"] not in members or m.get("stage") not in ("work", None)
                or m.get("delivery") or members[m["from"]].get("provider") == "peer"):
            return set()
        remove.add(m["id"])
    return remove


def _summary(row):
    copy = dict(row)
    copy.pop("note", None)
    return copy


def _condensed(run, count):
    out = dict(run, compacted=True, retiredMessages=count, tasks={},
               participants={i:_summary(m) for i,m in run["participants"].items()})
    if "steps" in run:
        out["steps"] = [_summary(s) for s in run["steps"]]
        # Automatic assignments already have per-step task fields.
        for participant in out["participants"].values():
            participant.pop("assignment", None)
    return out


def projected(state, runtime, current=None):
    """Copy on write. An explicit preview can be discarded without side effects."""
    held = _protected(state, runtime)
    all_messages = state["messages"]
    remove = _delivered(state, held) if current is None else set()
    finished = {}
    for run in state["runs"]:
        if current is not None and run is not current:
            continue
        rid = run["id"]
        messages = [m for m in all_messages if m.get("run") == rid]
        children = [c for c in state["children"] if c.get("run") == rid]
        ids = _eligible(run, messages, held, children)
        if not ids or _referenced(all_messages, ids):
            continue
        remove.update(ids)
        finished[rid] = _condensed(run, len(ids))
    if not remove:
        return {}, 0, 0
    changes = dict(messages=[m for m in all_messages if m["id"] not in remove])
    if finished:
        changes["runs"] = [finished.get(r["id"], r) for r in state["runs"]]
        changes["children"] = [dict(c, text="", sourceName="") if c.get("run") in finished else c
                               for c in state["children"]]
    if current is None:
        # Legacy clients kept copies of replies and child updates in activity details.
        # Match an approved body exactly using the original 1,400-character bound.
        duplicates = {(m["from"], clean(m["text"], 1400)) for m in all_messages if m["id"] in remove}
        duplicates.update((c["owner"], clean(c.get("text"), 1400))
                          for c in state["children"] if c.get("run") in finished)
        changes["events"] = [
            dict(e, detail="") if e.get("detail") and e["kind"] in ("done", "child", "start", "chat") and (
                e.get("run") in finished or (e.get("bee"), e["detail"]) in duplicates) else e
            for e in state["events"]]
    return changes, len(remove), len(finished)


def _clear_summaries(runtime, run):
    for ident in run["participants"]:
        info = runtime.get(ident, {})
        if info.get("flowId") == run["id"] and info.get("status") == "done":
            info["summary"] = "已交付" if ident == run.get("leader") else "已回复"


def retire_run(state, runtime, run):
    changes, count, _ = projected(state, runtime, run)
    if count:
        # In-flight observers hold this run object. Preserve its identity.
        run.update(next(r for r in changes.pop("runs") if r["id"] == run["id"]))
        state.update(changes)
        _clear_summaries(runtime, run)


def trim_history(app, params, confirm):
    app.no_work()
    check(not app.pending, "请先处理待确认的请求。")
    state = app.state
    changes, count, runs = projected(state, app.runtime)
    packet = dict(type="historyPreview", root=app.root, messages=count, runs=runs, bytes=0)
    if count:
        before = json.dumps({k:state[k] for k in changes}, ensure_ascii=False, separators=(",", ":"))
        after = json.dumps(changes, ensure_ascii=False, separators=(",", ":"))
        packet.update(bytes=max(0, len(before.encode()) - len(after.encode())),
                      revision=digest(app.root + "\n" + before + "\n" + after))
    if not confirm:
        app.send(packet)
        return
    check(count and params.get("revision") == packet["revision"], "工作间记录已变化，请重新预览。")
    app.store.save(state | changes)
    for saved, original in zip(changes.get('runs', ()), state['runs']):
        if saved is not original:
            _clear_summaries(app.runtime, saved)
    state.update(changes)
    app.changed(False)
    app.toast(f"已精简 {count} 条内部记录，项目文件与原客户端会话未变。")


def bound_messages(state, runtime, running=""):
    """Transient internal replies must not evict user goals or mail awaiting recovery."""
    messages = state["messages"]
    size = sum(len(m["text"]) for m in messages)
    if len(messages) <= 160 and size <= 180000:
        return
    keep = _protected(state, runtime)
    # Managed runs are already bounded. Give active outputs a separate budget
    # until completion, so a 16-member handoff cannot erase unrelated history.
    transient = {m["id"] for m in messages if running and m.get("run") == running
                 and m["to"] == "flow" and m["from"] != "user"}
    size -= sum(len(m["text"]) for m in messages if m["id"] in transient)
    count = len(messages) - len(transient)
    if running:
        keep.update(m["id"] for m in messages if m.get("run") == running)
    if count <= 160 and size <= 180000:
        return
    discard = set()
    for m in messages:
        if count <= 160 and size <= 180000:
            break
        if m["id"] in keep:
            continue
        size -= len(m["text"])
        count -= 1
        discard.add(m["id"])
    if discard:
        messages[:] = [m for m in messages if m["id"] not in discard]
