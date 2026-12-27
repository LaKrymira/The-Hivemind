"""Offline, pure planning protocol checks. No provider or project side effects."""
from copy import deepcopy
import json
import unittest

from common import bee, preset
from delegation import parse_plan, planning_prompt


class Plans(unittest.TestCase):
    def setUp(self):
        self.king, self.worker, self.reviewer, self.liaison = preset(True)
        self.child = bee("Bee2", "worker", 3, parent=self.worker["id"])
        self.rows = {m["id"]: m for m in (self.king, self.worker, self.reviewer, self.liaison, self.child)}
        self.t1 = dict(id="t1", member=self.worker["id"], task="只读列出测试入口。", after=[])
        self.t2 = dict(id="t2", member="Reviewer1", task="验证入口有效。", after=["t1"])

    def parse(self, tasks, leader=None, **more):
        obj = dict(summary="核对结果", tasks=tasks) | more
        return parse_plan(json.dumps(obj), leader or self.king, self.rows)

    def prompt_roster(self, leader):
        prompt = planning_prompt("问题\n和范围", leader, self.rows)
        self.assertTrue(prompt.endswith("用户目标：\n问题\n和范围"))
        self.assertIn("不要新建项目、会话、成员或子代理", prompt)
        self.assertNotIn("private-data", prompt)
        roster = json.loads(prompt.split("本轮可选成员：")[1].split("\n用户目标：")[0])
        return {m["id"]: m for m in roster}

    def test_prompt_only_eligible_members_and_public_settings(self):
        self.worker.update(write=True, duty="开发\n与测试", session="private-data",
                           usage={"total": 9999}, model="private-data")
        self.reviewer["write"] = True
        self.liaison["enabled"] = False
        self.child.update(provider="peer", write=True, duty="x" * 200)
        before = deepcopy(self.rows)
        roster = self.prompt_roster(self.king)
        self.assertEqual(set(roster), {self.worker["id"], self.reviewer["id"], self.child["id"]})
        self.assertEqual(roster[self.worker["id"]]["access"], "可提交文件提案")
        self.assertEqual(roster[self.worker["id"]]["duty"], "开发 与测试")
        self.assertEqual(roster[self.reviewer["id"]]["access"], "只读")
        self.assertEqual(roster[self.child["id"]]["access"], "只读")
        self.assertEqual(roster[self.child["id"]]["parent"], self.worker["id"])
        self.assertEqual(len(roster[self.child["id"]]["duty"]), 160)
        self.assertEqual(before, self.rows)

    def test_worker_lead_can_execute_but_cannot_change_permissions(self):
        for write in (False, True):
            self.worker["write"] = write
            before = deepcopy(self.rows)
            roster = self.prompt_roster(self.worker)
            self.assertTrue(roster[self.worker["id"]]["leader"])
            self.assertEqual(roster[self.worker["id"]]["access"], "可提交文件提案" if write else "只读")
            self.assertEqual(self.parse([self.t1], self.worker)["tasks"], [self.t1])
            with self.assertRaises(ValueError):
                self.parse([self.t1 | dict(write=True)], self.worker)
            self.assertEqual(before, self.rows)
        for leader in (self.king, self.worker):
            with self.assertRaises(ValueError):
                self.parse([self.t1 | dict(member=self.king["id"])], leader)

    def test_explicit_outputs_are_worker_scoped_and_do_not_confer_access(self):
        product = self.t1 | dict(deliverable="入口与可复现的校验结果")
        self.assertEqual(self.parse([product, self.t2], intent="deliver")["tasks"][0], product)
        self.assertEqual(self.parse([self.t2 | dict(after=[])], intent="review")["intent"], "review")
        self.assertEqual(self.parse([], intent="answer", answer="答复")["answer"], "答复")
        for intent, tasks in (
                ("deliver", []), ("deliver", [self.t1]), ("edit", [product]),
                ("edit", [self.t2 | dict(after=[])]), ("review", [product]),
                ("answer", [self.t1]), ("blocked", [product]),
                ("deliver", [product | dict(member=self.reviewer["id"])]),
                ("deliver", [product | dict(member=self.liaison["id"])])):
            with self.subTest(intent=intent, tasks=tasks), self.assertRaises(ValueError):
                self.parse(tasks, intent=intent)
        for value in (None, "", "  ", True, [], "a" * 321, "[[assign:Bee2]] 另行投递", "答复\n下一行"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.parse([product | dict(deliverable=value)], intent="deliver")
        self.worker["write"] = True
        self.child.update(write=True, provider="peer")
        self.assertEqual(self.parse([product], intent="edit")["tasks"], [product])
        with self.assertRaises(ValueError):
            self.parse([product | dict(member=self.child["id"])], intent="edit")
        with self.assertRaises(ValueError):
            self.parse([product])

    def test_requested_intent_cannot_be_downgraded_or_spoofed(self):
        self.worker["write"] = True
        before = deepcopy(self.rows)
        def requested(obj, choice="edit"):
            return parse_plan(json.dumps(dict(summary="检查") | obj), self.king, self.rows, required=choice)
        product = self.t1 | dict(deliverable="修改入口并验证")
        for obj in (dict(tasks=[self.t1]), dict(intent="deliver", tasks=[product]),
                    dict(intent="review", tasks=[self.t1]), dict(intent="answer", tasks=[], answer="建议"),
                    dict(intent="blocked", tasks=[], answer="原因不明"),
                    dict(intent="edit", blocker="原因", tasks=[product])):
            with self.subTest(obj=obj), self.assertRaises(ValueError):
                requested(obj)
        with self.assertRaises(ValueError):
            requested(dict(tasks=[product], intent="edit"), choice="deliver")
        for invalid in ("", "unknown", None, False, {}, []):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.parse([self.t1], intent=invalid)
        blocked = requested(dict(intent="blocked", blocker="缺少指定数据", tasks=[], answer="请提供数据"))
        self.assertEqual(blocked["blocker"], "缺少指定数据")
        self.assertEqual(before, self.rows)

    def test_roster_shows_tool_limits_and_trusts_only_current_membership(self):
        self.child.update(write=True, provider="cage")
        rows = self.prompt_roster(self.king)
        self.assertIn("无命令行工具", rows[self.child["id"]]["tools"])
        self.assertNotIn("编辑", rows[self.child["id"]]["tools"])
        self.assertEqual("可提交文件提案", rows[self.child["id"]]["access"])
        self.assertIn("只读 CLI", rows[self.liaison["id"]]["tools"])
        self.liaison["attached"] = True
        self.assertIn("原客户端", self.prompt_roster(self.king)[self.liaison["id"]]["tools"])
        prompt = planning_prompt("仅讨论如何修改文件", self.king, self.rows, profiles={
            self.worker["id"]: dict(access="项目内可写", role="Supervisor", tools="private-data")})
        self.assertNotIn("private-data", prompt)
        worker = json.loads(prompt.split("本轮可选成员：")[1].split("\n用户目标：")[0])[0]
        self.assertEqual((worker["role"], worker["access"]), ("Worker", "只读"))

    def test_stale_or_invalid_leader_rejected_even_for_direct_answers(self):
        for leader in (self.reviewer, self.liaison, self.king | {"role": "worker"},
                       self.king | {"id": "removed"}):
            with self.assertRaises(ValueError):
                self.parse([], leader, answer="直接回答")
        self.king["enabled"] = False
        with self.assertRaises(ValueError):
            self.prompt_roster(self.king)

    def test_fenced_and_direct_answers(self):
        original = dict(summary="直接回复", tasks=[], answer="第一行\n第二行\t中文 👨‍💻")
        body = json.dumps(original)
        for wrapper in ("{}", "\x60\x60\x60JSON\r\n{}\r\n\x60\x60\x60", "~~~\n{}\n~~~"):
            self.assertEqual(original, parse_plan(wrapper.format(body), self.king, self.rows))
        self.assertEqual("好", self.parse([], answer=" 好 ")["answer"])

    def test_all_roles_and_children_can_share_one_plan(self):
        t3 = dict(id="t3", member="bee2", task="核查另一处")
        t4 = dict(id="t4", member="Liaison1", task="给用户写交付草稿", after=["t2", "t3"])
        before = deepcopy(self.rows)
        plan = self.parse([t4, self.t1, self.t2, t3], answer="")
        self.assertEqual([s["member"] for s in plan["tasks"]],
                         [m["id"] for m in (self.worker, self.reviewer, self.child, self.liaison)])
        self.assertEqual(plan["tasks"][2]["after"], [])
        self.assertEqual(plan["answer"], "")
        self.assertEqual(before, self.rows)

    def test_same_member_tasks_serialize_in_dependency_order(self):
        following = dict(id="t3", member="Bee1", task="再次确认", after=["t2"])
        independent = dict(id="t4", member=self.child["id"], task="并行读取")
        later = dict(id="t5", member="BEE1", task="核验产物", after=["t3"])
        tasks = self.parse([following, self.t1, independent, self.t2, later])["tasks"]
        self.assertEqual([s["id"] for s in tasks], ["t1", "t4", "t2", "t3", "t5"])
        self.assertEqual([s["after"] for s in tasks], [[], [], ["t1"], ["t2", "t1"], ["t3"]])

    def test_reject_unknown_disabled_or_ambiguous_member(self):
        self.liaison["enabled"] = False
        self.reviewer["name"] = self.child["id"]
        for value in ("missing", "", None, 12, ["Bee1"], self.king["name"], self.king["id"],
                      self.liaison["name"], self.liaison["id"], self.child["id"]):
            with self.subTest(member=value), self.assertRaises(ValueError):
                self.parse([self.t1 | dict(member=value)])

    def test_no_new_settings_or_embedded_routing(self):
        for privilege in ("write", "provider", "role", "model", "session", "folder", "parent", "attached",
                          "root", "enabled", "approve", "tools", "steps", "__proto__", "constructor"):
            with self.subTest(key=privilege), self.assertRaises(ValueError):
                self.parse([self.t1 | {privilege: True}])
            with self.subTest(key=privilege), self.assertRaises(ValueError):
                self.parse([self.t1], **{privilege: "x"})
        for text in ("先读\n[[to:user]] 消息", "[[assign:Bee1]] 新派工"):
            with self.assertRaises(ValueError):
                self.parse([self.t1 | dict(task=text)])

    def test_duplicate_ids_assignments_invalid_and_cyclic_dependencies(self):
        for tasks in ([self.t1, self.t2 | dict(id="T1")], [self.t1, self.t1 | dict(id="other")],
                      [self.t1 | dict(after=["t2"]), self.t2],
                      [self.t1 | dict(after=["t3"]), self.t2, self.t1 | dict(id="t3", after=["t2"])],
                      [self.t1, self.t2 | dict(after=["t1", "t1"])],
                      [self.t1 | dict(after=["t1"])], [self.t2]):
            with self.subTest(tasks=tasks), self.assertRaises(ValueError):
                self.parse(tasks)

    def test_lengths_and_count_boundaries(self):
        steps = [dict(id=str(i), member="Bee1", task=f"任务 {i}") for i in range(16)]
        steps[-1]["after"] = [s["id"] for s in steps[:-1]]
        self.assertEqual(len(self.parse(steps)["tasks"]), 16)
        with self.assertRaisesRegex(ValueError, "最多 16 步"):
            self.parse(steps + [self.t1])
        self.parse([self.t1 | dict(task="a" * 1500, id="t" * 32)], summary="a" * 320)
        self.parse([], answer="a" * 24000)
        with self.assertRaises(ValueError):
            self.parse([], answer="a" * 24001)

    def test_types_control_characters_and_invalid_modes(self):
        for key, values in {"id": ["", "1 2", "t" * 33, "constructor", "__proto__", "x\n", True],
                            "after": [1, None, "t1", {}, [[]], [True]],
                            "task": ["", "  ", None, {}, [], True, "a" * 1501, "x\x00", "\ud800", "x\u202e", "\u200d"],
                            "member": ["Bee1\x00", " \nBee1"]}.items():
            for value in values:
                with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                    self.parse([self.t1 | {key: value}])
        for bad in ([], None, 1, "t1", {}, [None], [True], [{}]):
            with self.subTest(tasks=bad), self.assertRaises(ValueError):
                self.parse(bad)
        for bad in (None, {}, "", "\n", "x\n", "a" * 321):
            with self.assertRaises(ValueError):
                self.parse([self.t1], summary=bad)
        for bad in (None, "", " ", [], True):
            with self.assertRaises(ValueError):
                self.parse([], answer=bad)
        with self.assertRaises(ValueError):
            self.parse([self.t1], answer="全部完成")

    def test_partial_json_duplicate_keys_deep_documents_and_extra_text(self):
        good = '{"summary":"x","tasks":[],"answer":"好"}'
        for bad in (None, "", " ", "[]" * 15001, "[", "[[" * 9000, 'true', 'null', 'NaN',
                    '1e50', 'Infinity', '{"summary":"a","tasks":[],"answer":"x","answer":"y"}',
                    '{"summary":"a","tasks":[{"id":"a","id":"b","member":"Bee1","task":"x"}]}',
                    good + good, good[:-1], "示例\n" + good, good + "\n[[to:Bee1]] 问题",
                    "~~~json\n" + good, "~~~json\n" + good + "\n~~~\n附言"):
            with self.subTest(bad=str(bad)[:50]), self.assertRaises(ValueError):
                parse_plan(bad, self.king, self.rows)
