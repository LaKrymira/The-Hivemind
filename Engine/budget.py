"""Admission for one automatic plan. A call is a dispatched adapter turn, never an API invoice."""
from common import check
from governance import _identity, same_roster

MAX_CALLS = 128


def limit_for(value):
    check(type(value) is int and 0 <= value <= MAX_CALLS, "本轮工作台调用上限须为 0 到 128 的整数。")
    return value or MAX_CALLS


class Calls:
    """Reserve the worst feasible plan up front, then charge at the adapter boundary.

    Only counts go into the run. The roster and dispatch IDs are disposable.
    No second plan, unmanaged extension or replay can consume unused reservations.
    """

    def __init__(self, run, rows, root, limit, hint=0):
        self.run, self.root, self.hint = run, root, hint
        self.members = {i: _identity(row) for i, row in rows.items()}
        self.sent = set()
        self.limit, self.required = limit, 1
        run["budget"] = dict(limit=limit, used=0, remaining=limit, required=1)

    def reserve(self, batch):
        run = self.run
        steps = run["steps"]
        if batch:
            # A scheduled Reviewer seeing the entire file batch may combine
            # its assignment and its gate, exactly once. Partial checks don't count.
            combined = {s["member"] for s in steps if s["id"] in batch.waits}
            gates = len(batch.routes) - len(combined)
        else:
            gates = int(bool(steps or run.get("router")))
        extras = sum(3 if s["helpers"] == "ask" else len(s["helpers"]) + 1
                     for s in steps if s.get("helpers"))
        required = 1 + len(steps) + gates + extras
        self.required = run["budget"]["required"] = required
        check(required <= self.limit,
              f"计入规划、分工、助手和必经审核，需预留 {required} 次工作台调用，超过本轮上限 {self.limit} 次。"
              "只完成了规划，请缩小范围或调整上限后再派工。")

    def verify(self, app):
        check(app.root == self.root and app.pipeline is self.run and same_roster(app, self.members),
              "工作间、成员、角色或权限已变化，请重新派工。")

    def charge(self, turn):
        check(turn and turn not in self.sent, "重复的派工回合已被拦截。")
        check(len(self.sent) < min(self.required, self.limit), "已达到本轮预留的工作台调用上限，未继续派发。")
        self.sent.add(turn)
        self.run["budget"].update(used=len(self.sent), remaining=self.limit - len(self.sent))


def block(run):
    # In-flight siblings may still return receipts, but no queued or future
    # turn can repair a failed protected batch. Do not pay for those turns.
    if run and run.get("protected"):
        run["dispatchBlocked"] = True
