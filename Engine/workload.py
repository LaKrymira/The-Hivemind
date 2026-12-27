"""Execution counters for one run. Only integers are added to saved history."""
from collections import Counter
from dataclasses import dataclass, field
from hashlib import sha256
from time import monotonic_ns


@dataclass
class _Turn:
    detail: dict | None
    start: int
    turn: str = ""
    paths: Counter = field(default_factory=Counter)


class Workload:
    def __init__(self, run):
        self._run = run
        self._planned = False
        self._pending = {}
        self._active = {}
        self._earlier = {}
        self._elapsed = Counter()

    def plan(self):
        """Automatic plans can give the same member several sequential steps."""
        if self._planned or not self._run:
            return
        self._planned = True
        people = self._run["participants"]
        if self._run.get("mode") == "auto":
            tasks = ((s["member"], s) for s in self._run["steps"])
        else:
            tasks = ((ident, None) for ident in people)
        for ident, detail in tasks:
            person = people[ident]
            if person["role"] not in ("worker", "review", "liaison"):
                continue
            if "work" not in person:
                person["work"] = dict(assigned=0, started=0, returned=0, failed=0,
                                      skipped=0, elapsedMs=0, edits=0)
            person["work"]["assigned"] += 1
            if detail is not None:
                detail["edits"] = 0
            self._pending[ident, detail["id"] if detail else ""] = detail or person

    def start(self, ident, detail):
        key = (ident, detail["id"] if detail else "")
        if (ident in self._active or key not in self._pending
                or (detail is not None and self._pending[key] is not detail)):
            return
        del self._pending[key]
        self._active[ident] = _Turn(detail, monotonic_ns())
        self._run["participants"][ident]["work"]["started"] += 1

    def receipt(self, ident, info, path, phase, previous):
        """Apply a file tool's phase change while its execution turn is live."""
        active = self._active.get(ident)
        if not active or info.get("flowId") != self._run["id"]:
            return
        turn = info.get("turn")
        step = active.detail["id"] if active.detail else ""
        if not turn or (active.turn and active.turn != turn) or info.get("step", "") != step:
            return
        if previous and (previous["run"] != self._run["id"] or previous["actor"] != ident
                         or previous.get("step", "") != step or previous["turn"] != turn):
            return
        active.turn = turn
        was_done = previous is not None and previous["phase"] == "done"
        if was_done == (phase == "done"):
            return

        # Keep one fixed-size key per distinct successful path, without
        # retaining names that already fell out of the canvas history.
        key = sha256(path.encode("utf-8")).digest()
        paths = active.paths
        before = len(paths)
        paths[key] += -1 if was_done else 1
        if paths[key] <= 0:
            del paths[key]
        if len(paths) == before:
            return  # A second successful operation still covers this path.
        if active.detail is not None:
            active.detail["edits"] = len(paths)
        if key not in self._earlier.get(ident, ()):
            work = self._run["participants"][ident]["work"]
            work["edits"] += len(paths) - before

    def finish(self, ident, detail, status):
        active = self._active.get(ident)
        if not active or active.detail is not detail:
            return
        del self._active[ident]
        work = self._run["participants"][ident]["work"]
        self._elapsed[ident] += max(0, monotonic_ns() - active.start)
        work["elapsedMs"] = self._elapsed[ident] // 1_000_000
        if status == "done":
            work["returned"] += 1
        elif status == "error":
            work["failed"] += 1
        # Only members with another step need cross-step de-duplication.
        if work["started"] == work["assigned"]:
            self._earlier.pop(ident, None)
        elif active.paths:
            self._earlier.setdefault(ident, set()).update(active.paths)

    def close(self):
        """Reconcile pre-dispatch errors and dependency skips, then release the run."""
        for ident, active in tuple(self._active.items()):
            row = active.detail or self._run["participants"][ident]
            self.finish(ident, active.detail, row.get("status"))
        for (ident, _), row in self._pending.items():
            work = self._run["participants"][ident]["work"]
            if row.get("status") == "error":
                work["failed"] += 1
            elif row.get("status") != "stopped":  # Stops are displayed separately.
                work["skipped"] += 1
        self._pending.clear()
        self._earlier.clear()
        self._elapsed.clear()
        self._run = None
