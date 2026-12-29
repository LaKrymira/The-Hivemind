"""Cross-platform, synthetic snapshots only. No account, filesystem or model access."""
from copy import deepcopy
import json
import unittest

from progress import project_progress


PRIVATE = "SECRET-MUST-NOT-APPEAR"
ROOT = f"/{PRIVATE}/试验项目"
COUNTS = ("done", "total", "working", "waiting", "assistants", "approved", "approvals", "files")


def message(sender, target, **attrs):
    return {"from": sender, "to": target, "text": PRIVATE, **attrs}


def batch(**values):
    return dict(id="current", status="running", stage="work", start=100, end=0,
                text=PRIVATE, done=2, total=4) | values


def board(status="reviewing"):
    return dict(status=status, supervisor="boss", checks=77, files=[PRIVATE], reason=PRIVATE,
                edges=[dict(source="a", target="parent", status="approved"),
                       dict(source="b", target="parent", status="approved"),
                       dict(source="parent", target="boss", status="reviewing"),
                       dict(source="boss", target="folder", status="pending")])


class TestProgress(unittest.TestCase):
    def project(self, **state):
        packet = {"root": ROOT, **state}
        original = deepcopy(packet)
        p = project_progress(packet)
        self.assertEqual(packet, original)
        self.assertEqual(p, project_progress(packet))
        self.assertEqual(set(p), {"name", "stage", "detail", "tone", *COUNTS})
        self.assertIn(p["tone"], ("idle", "active", "waiting", "blocked", "stopped", "done"))
        for k in COUNTS:
            self.assertIs(type(p[k]), int)
            self.assertGreaterEqual(p[k], 0)
        self.assertTrue(p["stage"])
        self.assertNotIn(PRIVATE, json.dumps(p, ensure_ascii=False, allow_nan=False))
        return p

    def test_no_folder_idle_and_switch(self):
        for missing in (None, [], {}, {"root": "", "busy": True, "runs": [batch()]}):
            p = project_progress(missing)
            self.assertIn("选择", p["name"])
            self.assertEqual(p["tone"], "idle")
            self.assertFalse(any(p[k] for k in COUNTS))
        self.assertEqual(self.project(runs=[batch()])["name"], "试验项目")
        p = self.project(root="D:\\" + PRIVATE + "\\另一个项目\\")
        self.assertEqual((p["name"], p["tone"]), ("另一个项目", "idle"))
        self.assertFalse(any(p[k] for k in COUNTS))
        self.assertEqual(self.project(root=ROOT + "/换\n行\u202e标题")["name"], "换行标题")
        self.assertLessEqual(len(self.project(root=ROOT + "/" + "长"*1000)["name"]), 32)

    def test_working_counts_actual_run_members_without_dependency_queue(self):
        bees = [dict(id="a", status="running", flowId="current", stream=PRIVATE),
                dict(id="b", status="running", flowId="current"),
                dict(id="old", status="running", flowId="earlier"),
                dict(id="c", status="waiting", queued=1),
                dict(id="d", status="idle", remoteStatus="running", tracking=True)]
        p = self.project(swarming=True, busy=True, runs=[batch()], bees=bees,
                         approvals=[dict(id="request", text=PRIVATE)])
        self.assertEqual((p["working"], p["waiting"]), (2, 1))
        self.assertEqual(p["detail"], "2/4 回合 · 成员执行 2 · 待处理 1")
        self.assertEqual(p["tone"], "active")
        self.assertEqual(self.project(runs=[batch(participants={"a": {"status": "running"}})])["working"], 1)

    def test_helpers_counted_once_and_only_while_live(self):
        first = dict(id="helper", owner="a", run="current", managed=True, status="running")
        other = first | dict(owner="b")
        history = first | dict(run="earlier", id="old")
        finished = first | dict(status="done", review="pending", id="finished")
        p = self.project(runs=[batch(assistants=[first, finished])],
                         children=[first, other, finished, history])
        self.assertEqual((p["working"], p["assistants"], p["waiting"]), (0, 2, 0))
        self.assertIn("助手执行 2", p["detail"])
        self.assertEqual(self.project(children=[history])["assistants"], 0)
        del first["run"]
        self.assertEqual(self.project(runs=[batch(assistants=[first])])["assistants"], 1)

    def test_review_votes_grouped_by_node_not_edge_or_counter(self):
        a = board()
        run = batch(stage="approval", approval=a, done=4)
        p = self.project(runs=[run])
        self.assertEqual((p["approved"], p["approvals"], p["files"]), (1, 2, 0))
        self.assertEqual((p["tone"], p["stage"]), ("active", "主管终审中"))
        a["edges"][1]["status"] = "pending"
        self.assertEqual(self.project(runs=[run])["approved"], 0)
        a["edges"][2].update(target="verifier", step="独立复核")
        self.assertEqual(self.project(runs=[run])["stage"], "独立复核中")

    def test_proposal_receipt_and_approval_do_not_prove_publication(self):
        a = board("pending")
        run = batch(approval=a, done=4, intent="edit", changes=[PRIVATE],
                    steps=[dict(id="a", status="done", edits=5)])
        p = self.project(runs=[run], transfers=[dict(kind="write", phase="done", path=PRIVATE)])
        self.assertEqual((p["tone"], p["files"]), ("active", 0))
        a.update(status="approved")
        a["edges"][2]["status"] = "approved"
        p = self.project(runs=[run])
        self.assertEqual((p["tone"], p["files"], p["approved"]), ("waiting", 0, 2))
        a.update(status="published", files=[PRIVATE, PRIVATE, "two.txt"])
        a["edges"][-1]["status"] = "published"
        run.update(end=400, status="done", verification="published")
        p = self.project(runs=[run])
        self.assertEqual((p["tone"], p["files"], p["approved"]), ("done", 2, 2))
        self.assertIn("上次", p["stage"])
        self.assertIn("已写入 2 个文件", p["detail"])

    def test_text_only_legacy_and_incomplete_runs(self):
        final = batch(status="done", done=4, end=200)
        p = self.project(runs=[final | dict(approval=dict(textOnly=True, status="approved", files=[PRIVATE]))])
        self.assertEqual((p["tone"], p["files"]), ("done", 0))
        self.assertIn("文字终审通过", p["stage"])
        self.assertIn("已回复", self.project(runs=[final])["stage"])
        legacy = final | dict(verification="unverified", changes=[PRIVATE])
        self.assertEqual(self.project(runs=[legacy])["tone"], "waiting")
        incomplete = final | dict(approval=board("pending"))
        self.assertEqual(self.project(runs=[incomplete])["tone"], "blocked")

    def test_failures_blockers_pause_stop_and_interrupted_approval(self):
        self.assertEqual(self.project(runs=[batch(status="done", blocker=PRIVATE, end=500)])["stage"], "上次规划受阻")
        self.assertEqual(self.project(runs=[batch(status="error", end=500)])["stage"], "上次执行失败")
        for r in (batch(status="error"), batch(status="done", blocker=PRIVATE),
                  batch(intent="blocked"), batch(steps=[dict(status="error")]),
                  batch(guardError=PRIVATE), batch(approval=board("blocked")),
                  batch(approval=board("rejected"))):
            p = self.project(runs=[r])
            self.assertEqual((p["tone"], p["files"]), ("blocked", 0))
        self.assertIn("驳回", self.project(runs=[batch(approval=board("rejected"))])["stage"])
        self.assertIn("暂停", self.project(paused=True, runs=[batch()])["stage"])
        self.assertEqual(self.project(stopping=True, runs=[batch()])["tone"], "stopped")
        stopped = batch(status="stopped", approval=board("blocked"), end=500)
        self.assertEqual(self.project(runs=[stopped])["tone"], "stopped")

    def test_pending_confirmation_distinct_from_batch_approval(self):
        p = self.project(approvals=[dict(id="1", type="join"), dict(id="2", type="forward")])
        self.assertEqual((p["tone"], p["waiting"], p["approvals"]), ("waiting", 2, 0))
        peer = dict(id="peer", provider="peer", status="waiting", flowId="current", start=140)
        receipt = message("flow", "peer", run="current", delivery="等待外部回复")
        p = self.project(runs=[batch()], bees=[peer], messages=[receipt])
        self.assertEqual((p["tone"], p["waiting"]), ("waiting", 1))
        self.assertIn("外部回复", p["stage"])
        p = self.project(busy=True, bees=[peer | dict(flowId="")])
        self.assertEqual((p["tone"], p["waiting"]), ("waiting", 1))

    def test_single_question_wins_over_older_history_then_yields_to_new_batch(self):
        old = batch(id="old", status="done", start=50, end=90, done=4, approval=board("published"))
        ask = message("user", "worker", id="q", at=110, delivery="处理中")
        p = self.project(busy=True, runs=[old], messages=[ask],
                         bees=[dict(id="worker", status="running", flowId="")])
        self.assertEqual((p["tone"], p["done"], p["total"], p["files"]), ("active", 0, 1, 0))
        answer = message("worker", "user", at=111, replyTo="q")
        p = self.project(runs=[old], messages=[ask, answer])
        self.assertEqual((p["tone"], p["done"], p["total"], p["approvals"]), ("done", 1, 1, 0))
        for delivery, expected in (("已停止等待", "stopped"), ("异常", "blocked"), ("中断，未重发", "stopped")):
            p = self.project(runs=[old], messages=[ask | dict(delivery=delivery)])
            self.assertEqual(p["tone"], expected)
        current = batch(start=120, stage="plan", total=1, done=0)
        p = self.project(runs=[current, old], messages=[ask, answer])
        self.assertEqual((p["tone"], p["stage"], p["done"]), ("active", "正在规划", 0))
        current.update(status="done", end=130, total=8, done=8)
        self.assertEqual(self.project(runs=[current, old], messages=[ask, answer])["total"], 8)

    def test_internal_messages_and_old_replies_cannot_claim_a_new_answer(self):
        earlier = message("user", "worker", id="old", at=90, delivery="已回复")
        current = message("user", "worker", id="new", at=100)
        late = message("worker", "user", at=110, replyTo="old")
        provisional = message("worker", "user", replyTo="new", internal=True)
        history = [earlier, current, late, provisional, provisional | dict(internal=False, passive=True)]
        p = self.project(messages=history)
        self.assertEqual((p["tone"], p["done"]), ("waiting", 0))
        p = self.project(busy=True, messages=[earlier, late], bees=[dict(id="other", status="running")])
        self.assertEqual((p["tone"], p["total"]), ("active", 0))

    def test_remote_signals_require_subscription_and_never_advance_rounds(self):
        b = dict(id="x", status="idle", remoteStatus="running")
        self.assertEqual(self.project(bees=[b])["tone"], "idle")
        p = self.project(bees=[b | dict(observing=True)])
        self.assertEqual((p["working"], p["tone"], p["total"]), (1, "active", 0))
        p = self.project(bees=[b | dict(tracking=True, remoteStatus="waiting")])
        self.assertEqual((p["waiting"], p["tone"]), (1, "waiting"))
        failed = b | dict(tracking=True, remoteStatus="error")
        self.assertEqual(self.project(bees=[failed])["stage"], "原会话异常")
        self.assertEqual(self.project(bees=[failed], runs=[batch()])["tone"], "active")

    def test_missing_invalid_or_extreme_fields_are_not_displayed(self):
        for bad in (None, False, True, -2, 10**1000, float("inf"), "7", [], {}):
            p = self.project(runs=[None, batch(stage=bad, done=bad, total=bad, participants=bad,
                             approval={"edges": [None, {"target": bad}], "files": [bad]})],
                             bees=[None, {"id": bad}], children=[bad], messages=[bad])
            self.assertEqual((p["done"], p["total"], p["files"]), (0, 0, 0))
        self.assertEqual(self.project(runs=[batch(done=7, total=4)])["total"], 0)
        self.assertEqual(self.project(runs=None, bees=None, children=None)["tone"], "idle")
