"""Small, read-only projection of one Studio snapshot for the native panels."""
import unicodedata


_STAGES = {"plan": "正在规划", "king": "主管分工中", "work": "执行分工中",
           "worker": "执行分工中", "review": "正在复核", "liaison": "整理交付中",
           "wrap": "汇总交付中", "approval": "逐级审批中"}


def _rows(items):
    return [x for x in items if isinstance(x, dict)] if isinstance(items, list) else []


def _key(value):
    return value if isinstance(value, str) and value.strip() else ""


def _number(value, maximum=999):
    return value if type(value) is int and 0 <= value <= maximum else 0


def _name(root):
    # Either host can render fixtures from the other platform. Never show a
    # parent directory or allow controls in the title of a floating window.
    name = _key(root).replace("\\", "/").rstrip("/").rsplit("/", 1)[-1]
    name = "".join(c for c in name if c.isprintable() or c == "\u200d").strip()
    if name in ("", ".", "..") or name.endswith(":"):
        return "选择项目文件夹"
    return unicodedata.normalize("NFC", name[:31] + "…" if len(name) > 32 else name)


def _question(messages, run):
    """Find the latest standalone question. A reply to older mail cannot supersede a new goal."""
    for i in range(len(messages) - 1, -1, -1):
        m = messages[i]
        if m.get("from") != "user" or m.get("passive") or m.get("internal"):
            continue
        if m.get("run") or m.get("to") == "flow":
            if m.get("stage") == "goal" or m.get("to") == "flow":
                break
            continue
        if not _key(m.get("to")) or m.get("to") == "user":
            continue
        # Older goal messages can have rotated out before their run records.
        if run and _number(m.get("at"), 2**53) < _number(run.get("start"), 2**53):
            break
        linked = _key(m.get("id")) and any(
            r.get("replyTo") == m["id"] and r.get("from") == m["to"] and r.get("to") == "user"
            and not (r.get("passive") or r.get("internal") or r.get("run"))
            for r in messages[i+1:])
        return "已回复" if linked else _key(m.get("delivery")) or "已发送"
    return ""


def _board(run):
    board = run.get("approval")
    return board if isinstance(board, dict) else {}


def _approvals(run):
    board = _board(run)
    # Siblings share a single vote. 'checks' includes partial inspections and
    # rejected ballots, and a folder is a destination, never an approver.
    gates = {}
    for edge in _rows(board.get("edges")):
        target = _key(edge.get("target"))
        if target and target != "folder":
            gates[target] = gates.get(target, True) and edge.get("status") == "approved"
    files = board.get("files")
    published = board.get("status") == "published" and board.get("textOnly", False) is False
    count = len({p for p in files if _key(p)}) if published and isinstance(files, list) else 0
    return sum(gates.values()), len(gates), count


def _activity(state, run, messages):
    """Count live actors, not waiting dependencies, proposed reviews or run history."""
    rid = _key(run.get("id"))
    members = run.get("participants")
    members = members if isinstance(members, dict) else {}
    working, waiting, helpers = set(), set(), set()
    watched = set()
    seen = set()
    for b in _rows(state.get("bees")):
        ident = _key(b.get("id"))
        seen.add(ident)
        if not ident or b.get("sourceDisabled"):
            continue
        if run and b.get("flowId", rid) != rid:
            continue
        if members and ident not in members and not b.get("flowId"):
            continue
        local = b.get("status")
        remote = None
        if not run and (b.get("tracking") or b.get("observing")):
            remote = _key(b.get("remoteStatus"))
            watched.add(remote)
        if (local == "running" and (run or not b.get("flowId"))) or remote == "running":
            working.add(ident)
        elif remote == "waiting" or (local == "waiting" and b.get("provider") == "peer"
                                     and _number(b.get("start"), 2**53)):
            waiting.add(ident)
    for ident, p in members.items():
        if ident not in seen and isinstance(p, dict) and p.get("status") == "running":
            working.add(ident)
    for m in messages:
        if m.get("delivery") == "等待外部回复" and _key(m.get("run")) == rid and _key(m.get("to")):
            waiting.add(m["to"])
    # Managed helpers also appear in the live children list. Native IDs are
    # scoped to their owner, so deduplicate by the pair, never by name.
    for child in _rows(run.get("assistants")):
        if child.get("status") == "running" and child.get("run", rid) == rid:
            helpers.add((_key(child.get("owner")), _key(child.get("id"))))
    for child in _rows(state.get("children")):
        owner, ident = _key(child.get("owner")), _key(child.get("id"))
        if child.get("status") != "running" or _key(child.get("run")) != rid:
            continue
        if (run and rid) or (not run and owner in working):
            helpers.add((owner, ident))
    return len(working), len(waiting), sum(1 for owner, ident in helpers if owner and ident), watched


def _batch_stage(run, active, paused):
    status, stage = run.get("status"), _key(run.get("stage"))
    board = _board(run)
    vote = board.get("status")
    if status == "stopped":
        return "已停止", "stopped"
    if vote == "rejected":
        return "审批已驳回", "blocked"
    if vote == "blocked" or run.get("guardError"):
        return "审批受阻", "blocked"
    if run.get("blocker") or run.get("intent") == "blocked":
        return "规划受阻", "blocked"
    if status == "error" or any(s.get("status") == "error" for s in _rows(run.get("steps"))):
        return "执行失败", "blocked"
    if active and (paused or status == "paused"):
        return "已暂停派工", "waiting"
    if board:
        if vote == "published" and board.get("textOnly", False) is False:
            return "已写入项目", "done"
        if vote == "approved":
            return ("文字终审通过", "done") if board.get("textOnly") is True else ("已批准，待写入", "waiting")
        if not active:
            return "审批未完成", "blocked"
        gate = next((e for e in _rows(board.get("edges")) if e.get("status") == "reviewing"), None)
        if gate:
            if gate.get("target") == board.get("supervisor") and _key(board.get("supervisor")):
                return "主管终审中", "active"
            return ("独立复核中" if gate.get("step") == "独立复核" else "逐级审批中"), "active"
    if active:
        if status == "waiting":
            return "等待接手", "waiting"
        return _STAGES.get(stage, "任务进行中"), "active"
    if run.get("verification") == "unverified" or run.get("intent") == "edit":
        return "文件改动待核实", "waiting"
    return ("任务已回复", "done") if status == "done" else ("空闲", "idle")


def project_progress(state):
    """Project counters and fixed labels only. Never forward task text, reasons, or file lists."""
    state = state if isinstance(state, dict) and _key(state.get("root")) else {}
    latest = next(iter(_rows(state.get("runs"))), {})
    live = latest.get("status") in ("running", "paused", "waiting") and not latest.get("end")
    batch = state.get("swarming", live) is True
    run = latest if live and batch else {}
    messages = _rows(state.get("messages"))
    working, external, helpers, watched = _activity(state, run, messages)
    requests = len(_rows(state.get("approvals")))
    waiting = requests + external
    busy = state.get("busy") is True or bool(working or helpers)
    question = "" if batch else _question(messages, latest)
    done = total = 0
    if state.get("stopping"):
        stage, tone = "正在停止", "stopped"
    elif batch:
        stage, tone = _batch_stage(run, True, state.get("paused"))
        if tone == "active" and not working and not helpers and external:
            stage, tone = "等待外部回复", "waiting"
    elif requests:
        stage, tone = "等待确认", "waiting"
    elif external and not (working or helpers):
        stage, tone = "原会话等待中" if "waiting" in watched else "等待外部回复", "waiting"
    elif busy:
        if "running" in watched and not state.get("busy"):
            stage, tone = "原会话工作中", "active"
        elif question in ("处理中", "已排队", "已发送", "本轮补充") and working <= 1:
            stage, tone, total = "问答进行中", "active", 1
        else:
            stage, tone = "正在处理", "active"
    elif "error" in watched:
        stage, tone = "原会话异常", "blocked"
    elif question:
        total = 1
        if question == "已回复":
            stage, tone, done = "上次问答已回复", "done", 1
        elif question in ("异常", "未完成", "未转发"):
            stage, tone = "上次问答失败", "blocked"
        elif question.startswith(("已停止", "中断")):
            stage, tone = "上次问答已停止", "stopped"
        else:
            stage, tone = "问答待回复", "waiting"
    elif latest and not live:
        run = latest
        stage, tone = _batch_stage(run, False, False)
        if tone != "idle":
            stage = "上次" + stage
    else:
        stage, tone = ("空闲" if state else "未打开项目"), "idle"
    if run:
        done, total = _number(run.get("done")), _number(run.get("total"))
        if done > total:
            total = 0
    approved, approvals, files = _approvals(run)
    details = []
    if total or done:
        details.append(f"{done}/{total} 回合" if total else f"已完成 {done} 回合")
    for count, label in ((working, "成员执行"), (helpers, "助手执行"), (waiting, "待处理")):
        if count:
            details.append(f"{label} {count}")
    if approvals:
        details.append(f"审批 {approved}/{approvals}")
    if files:
        details.append(f"已写入 {files} 个文件")
    return dict(name=_name(state.get("root")), stage=stage, tone=tone, done=done, total=total,
                working=working, waiting=waiting, assistants=helpers, approved=approved,
                approvals=approvals, files=files, detail=" · ".join(details))
