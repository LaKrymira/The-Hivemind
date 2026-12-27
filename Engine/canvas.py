"""Per-project canvas geometry and a bounded history of public transfers.

The shared directory is a single location. An arrow is an operation, a dispatch,
or a public result. It is never evidence of a physical file copy.
"""
from collections import OrderedDict
import re
import unicodedata

from adapters.file_events import relative_file
from common import check, stamp, uid

HUB = "folder"
OPERATIONS = {"read", "write", "edit", "create", "move", "delete"}
PHASES = {"request", "done", "failed"}
BOUNDARY = r"""[\s,;：:，。；、！？!?()（）\[\]【】\x60'"“”‘’<>《》]"""


def references(path, answer, excerpt):
    """Check whole paths against the uncut wording as well as the delivered span."""
    return any(match.end() <= len(excerpt) for match in re.finditer(
        r"(?:^|" + BOUNDARY + r")(?:\./)?" + re.escape(path) +
        r"(?=$|" + BOUNDARY + r"|\.(?=\s|$))", answer))


def point(value):
    check(isinstance(value, (tuple, list)) and len(value) == 2
          and all(type(x) in (int, float) and -24000 <= x <= 24000 for x in value),
          "画布位置无效，请重新排列。")
    return [round(x, 2) for x in value]


class Canvas:
    def reset_canvas(self):
        self.file_refs = OrderedDict()
        self.last_changes = {}
        for c in self.state["children"]:
            c.setdefault("slot", "node-" + uid())
        self.prune_points()

    def canvas_keys(self):
        return ({HUB} | {b["id"] for b in self.bees}
                | {c["slot"] for c in self.state["children"] if c.get("slot")}
                | {c["slot"] for c in (self.pipeline or {}).get("assistants", ())})

    def prune_points(self):
        valid = self.canvas_keys()
        saved = self.state["positions"]
        self.state["positions"] = {k: v for k,v in saved.items() if k in valid}

    def layout(self, params):
        changes = params.get("points", {})
        check(isinstance(changes, dict) and len(changes) <= 133,
              "画布位置数据无效。")
        valid = self.canvas_keys()
        check(all(k in valid for k in changes), "成员有变化，请重新拖动。")
        positions = {} if params.get("reset") else self.state["positions"].copy()
        for ident, value in changes.items():
            if value is None:
                positions.pop(ident, None)
            else:
                positions[ident] = point(value)
        self.state["positions"] = positions
        self.changed()

    def transfer(self, kind, origin, dest, *, path="", phase="done", run="", **meta):
        # Member names are frozen for history, even after a template replacement.
        labels = {HUB: "共享文件夹", "user": "你", "disk": "文件系统", "flow": "流水线"}
        labels.update({b["id"]: b["name"] for b in self.bees})
        labels.update({c["slot"]: c["name"] for c in (self.pipeline or {}).get("assistants", ())})
        row = dict(id=uid(), at=stamp(), kind=kind, source=origin, target=dest,
                   sender=labels.get(origin,"已移除成员"), receiver=labels.get(dest,"已移除成员"),
                   path=path, phase=phase, run=run, **meta)
        history = self.state["transfers"]
        history.append(row)
        if len(history)>180:
            stale = history.pop(0)
            if stale.get("actor"):
                for key in [k for k,v in self.file_refs.items() if v is stale]:
                    self.file_refs.pop(key)
                key = (stale["actor"], stale["path"])
                if self.last_changes.get(key) is stale:
                    self.last_changes.pop(key)
        self.changed()
        return row

    def dispatch(self, b, context, msg, upstream, direct, assigned_by=""):
        ident = b["id"]
        active = self.pipeline if not direct else None
        run = active["id"] if active else ""
        if not active:
            if not msg:
                return
            source = msg["from"]
            self.transfer("dispatch" if source=="user" else "message",source,ident,phase="sent")
            return
        # Only mark earlier results present in the actual (possibly truncated)
        # prompt. Include a file reference only when the public answer mentions
        # a previously reported path. No extra filenames are sent to a model.
        delivered = set()
        for owner, start, end, answer in upstream:
            source = owner["id"]
            if source == ident or source in delivered or start >= len(context):
                continue
            delivered.add(source)
            excerpt = unicodedata.normalize("NFC", context[start:end])
            answer = unicodedata.normalize("NFC", answer)
            source_paths = (r["path"] for r in reversed(self.state["transfers"])
                            if r["run"]==run and r.get("actor")==source and r["path"]
                            and r["phase"]=="done" and r["path"] in excerpt
                            and references(r["path"], answer, excerpt))
            kind = "assign" if assigned_by==source else "handoff"
            self.transfer(kind, source, ident, path=next(source_paths,""), phase="sent",run=run)
        if assigned_by and assigned_by not in delivered:
            self.transfer("assign",assigned_by,ident,phase="sent",run=run)
            delivered.add(assigned_by)
        if not delivered:
            self.transfer("dispatch","user",ident,phase="sent",run=run)

    def file_activity(self, ident, event, fallback=False):
        path = relative_file(self.root, event.get("path"))
        if not path:
            return None
        path = unicodedata.normalize("NFC",path)
        info = self.live(ident)
        when = stamp()
        turn = info.get("turn","")
        op, phase = event.get("op"), event.get("phase")
        if fallback:
            last = self.last_changes.get((ident,path))
            if last and last.get("turn")==turn and when-last.get("updated", last["at"]) < 6000:
                return last
            op,phase = "edit","request"
        if op not in OPERATIONS or phase not in PHASES:
            return None
        ref = event.get("ref")
        key = (ident,turn,self.member(ident).get("session",""),str(ref or "")[:240],op,path)
        row = self.file_refs.get(key) if ref else None
        # Count a tool receipt before updating or evicting its canvas row.
        # Pending requests, passive sessions and disk observations carry no credit.
        workload = getattr(self, "workload", None)
        if workload and ident in self.live_tasks and op != "read" and phase != "request":
            workload.receipt(ident, info, path, phase, row)
        if row:
            if phase in ("done","failed") and row["phase"]!=phase:
                row.update(phase=phase,updated=when)
                if phase=="failed":
                    observed = row.pop("observed",None)
                    if observed:
                        self.transfer("disk","disk",HUB,path=path,run=row["run"],observed=observed)
                self.changed()
            return row
        origin,dest = (HUB,ident) if op=="read" else (ident,HUB)
        run = info.get("flowId","") if ident in self.live_tasks else ""
        row = self.transfer(op,origin,dest,path=path,phase=phase,actor=ident,turn=turn,run=run)
        if run and info.get("step"):
            row["step"] = info["step"]
        if ref:
            self.file_refs[key]=row
            if len(self.file_refs)>256:
                self.file_refs.popitem(last=False)
        if op!="read" and phase!="failed":
            self.last_changes[ident,path]=row
            if len(self.last_changes)>320:
                self.last_changes.pop(next(iter(self.last_changes)))
            # A previous unassigned edit stays unassigned. If more than one
            # writer appears, separate even a tentatively matched FS event.
            for (actor,name), prior in list(self.last_changes.items()):
                if (actor!=ident and name==path and prior["run"]==run and prior.get("observed")
                        and when-prior["observed"]<=5000):
                    observed = prior.pop("observed")
                    self.transfer("disk","disk",HUB,path=path,run=prior["run"],observed=observed)
        return row

    def disk_activity(self, items):
        if not self.root:
            return
        now = stamp()
        run = self.pipeline["id"] if self.pipeline else ""
        # Non-agent edits remain unassigned, even when only one worker is busy.
        # Keep the canvas responsive on large checkouts and branch switches.
        indexed = {}
        for r in self.last_changes.values():
            if r["run"]==run and now-r.get("updated",r["at"])<=5000 and r["phase"]!="failed":
                # Simultaneous edits on one path cannot be disambiguated.
                indexed[r["path"]] = None if r["path"] in indexed else r
        count=0
        for item in items:
            path = unicodedata.normalize("NFC",item.get("path",""))
            current = indexed.get(path)
            if current and current["phase"]!="failed" and not current.get("observed"):
                current.update(observed=now,updated=now)
                self.changed()
            elif count<12 and (self.jobs or self.observers) and relative_file(self.root,path):
                self.transfer("disk","disk",HUB,path=path,run=run,observed=now)
                count+=1

