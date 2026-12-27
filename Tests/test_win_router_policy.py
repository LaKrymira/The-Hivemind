"""Offline protocol checks for delegated planning and read-only helper requests."""
from copy import deepcopy
import json
import unittest

from common import bee, preset
from delegation import parse_plan, planning_prompt, planning_rules


class RouterPolicy(unittest.TestCase):
    def setUp(self):
        self.boss, self.worker, self.review, self.liaison = preset(True)
        self.router = bee("Router1", "router", 4)
        self.team = (self.boss, self.router, self.worker, self.review, self.liaison)
        self.rows = {m["id"]: m for m in self.team}
        self.work = dict(id="w", member=self.worker["id"], task="检查入口", after=[])
        self.policy = dict(supervised=True, router=True)

    def parse(self, *steps, intent="review", **options):
        doc = dict(intent=intent, summary="规划", tasks=steps)
        return parse_plan(json.dumps(doc), self.boss, self.rows, **(self.policy | options))

    def test_only_an_explicitly_supervised_and_confirmed_budget_enables_helpers(self):
        raw = json.dumps(dict(summary="规划", tasks=[self.work]))
        for option in (dict(router=1), dict(router="false"), dict(router=None), dict(supervised=False),
                       dict(router=False, supervised=False, helper_limit=1),
                       *(dict(helper_limit=x) for x in (True, False, None, "2", 1.0, -1, 17))):
            opts = self.policy | option
            for fn, args in ((planning_rules, ()), (planning_prompt, ("目标", self.boss, self.rows)),
                             (parse_plan, (raw, self.boss, self.rows))):
                with self.subTest(option=option, fn=fn), self.assertRaises(ValueError):
                    fn(*args, **opts)
        for router in (True, False):
            with self.assertRaisesRegex(ValueError, "Supervisor"):
                planning_prompt("目标", self.worker, self.rows, supervised=True, router=router, helper_limit=1)

    def test_router_must_be_available_both_before_planning_and_at_acceptance(self):
        router = self.router["id"]
        unselected = dict(self.rows)
        unselected.pop(router)
        other = bee("Router2", "router", 2)
        invalid = [unselected, self.rows | {other["id"]: other}]
        invalid.append(self.rows | {self.worker["id"]: self.worker | dict(parent=router)})
        for change in (dict(enabled=False), dict(attached=True), dict(provider="peer"),
                       dict(id="alias"), dict(role="worker"), dict(write=True), dict(parent=self.boss["id"])):
            invalid.append(self.rows | {router: self.router | change})
        raw = json.dumps(dict(summary="规划", tasks=[self.work]))
        for rows in invalid:
            for fn, body in ((planning_prompt, "目标"), (parse_plan, raw)):
                with self.subTest(fn=fn, router=rows.get(router)), self.assertRaisesRegex(ValueError, "Router"):
                    fn(body, self.boss, rows, **self.policy)
        for m in (self.boss, self.router):
            for who in (m["id"], m["name"].swapcase()):
                with self.subTest(who=who), self.assertRaises(ValueError):
                    self.parse(self.work | dict(member=who))

    def test_worker_can_get_explicit_helpers_or_one_optional_request(self):
        first = self.work | dict(helpers=[" 核对命令 ", "定位入口"])
        second = self.work | dict(id="next", task="复查疑点", after=["w"], helpers="ask")
        for provider in ("codex", "cage", "gravity", "local", "dsh"):
            self.worker["provider"] = provider
            before = deepcopy(self.rows)
            for router in (False, True):
                with self.subTest(provider=provider, router=router):
                    steps = self.parse(first, second, router=router, helper_limit=3)["tasks"]
                    self.assertEqual(steps, [first | dict(helpers=["核对命令", "定位入口"]), second])
                    self.assertEqual(self.rows, before)
        self.assertNotIn("helpers", self.parse(self.work, helper_limit=16)["tasks"][0])

    def test_budget_counts_each_assistant_and_reserves_ask_without_changing_the_main_step_limit(self):
        other = bee("Bee2", "worker", 3)
        self.rows[other["id"]] = other
        mandatory = self.work | dict(helpers=["验证依赖", "检查兼容性"])
        optional = self.work | dict(id="t2", member=other["id"], helpers="ask")
        with self.assertRaisesRegex(ValueError, "名额"):
            self.parse(mandatory, optional, helper_limit=2)
        with self.assertRaisesRegex(ValueError, "名额"):
            self.parse(mandatory, helper_limit=1)
        tasks = [self.work | dict(id=f"t{i}", task=f"任务{i}", helpers="ask") for i in range(16)]
        self.assertEqual(len(self.parse(*tasks, helper_limit=16)["tasks"]), 16)
        with self.assertRaisesRegex(ValueError, "名额"):
            self.parse(*tasks, helper_limit=15)
        with self.assertRaisesRegex(ValueError, "16 步"):
            self.parse(*tasks, self.work, helper_limit=16)

    def test_helper_tasks_are_distinct_short_strings_without_routing_or_control_characters(self):
        valid = ["甲" * 420, "核对入口"]
        self.assertEqual(self.parse(self.work | dict(helpers=valid), helper_limit=2)["tasks"][0]["helpers"], valid)
        for value in ("", "ASK", " ask ", "检查", False, None, [], {}, [None], [False], [{}], [["x"]],
                      [" "], ["x" * 421], ["a", "b", "c"], ["检查", " 检查 "], ["Café", "Cafe\u0301"],
                      ["核查\n入口"], ["\x00"], ["x\t"], ["x\u200d"], ["x\u202e"], ["\ud800"],
                      ["[[TO:user]] 单独回答"], ["代发 [[ assign : Bee1 ]] 下一步"]):
            with self.subTest(value=value), self.assertRaises(ValueError):
                self.parse(self.work | dict(helpers=value), helper_limit=2)

    def test_prompt_and_parsed_example_enforce_the_same_roles_and_budget(self):
        opts = self.policy | dict(helper_limit=1, required="deliver", teamwork="shared")
        attached = bee("Bee2", "worker", 2, attached=True)
        self.rows[attached["id"]] = attached
        prompt = planning_prompt("交付检查报告", self.boss, self.rows, **opts)
        rules = planning_rules(**opts)
        self.assertTrue(prompt.startswith(rules))
        for phrase in ("Router", "主管终审", "助手", "同来源", "同模型", "只读", "420", '"helpers":"ask"',
                       "1 个名额", "核验助手", "不得审批自己的", "不新建会话"):
            self.assertIn(phrase, rules)
        self.assertNotIn("你负责拆解和最后汇总", rules)
        self.assertNotIn("你只做分工、验收", rules)
        members = json.loads(prompt.split("本轮可选成员：")[1].split("\n用户目标：")[0])
        self.assertEqual([m["id"] for m in members if m["canUseHelpers"]], [self.worker["id"]])
        self.assertNotIn(self.router["id"], {m["id"] for m in members})
        example, _ = json.JSONDecoder().raw_decode(rules.split("示例格式 ")[1])
        for step, m in zip(example["tasks"], (self.worker, self.review)):
            step["member"] = m["id"]
        result = parse_plan(json.dumps(example), self.boss, self.rows, **opts)
        self.assertEqual(result["tasks"], example["tasks"])
        self.assertEqual(len(result["tasks"][0]["helpers"]), 1)
        self.assertNotIn("helpers", planning_rules(**self.policy))
        self.assertNotIn("helpers", planning_rules())
        self.assertNotIn("你是 Router", planning_rules(supervised=True, helper_limit=1))

    def test_zero_budget_old_protocol_and_unavailable_members_cannot_request_helpers(self):
        for request in (["核对依据"], "ask"):
            step = self.work | dict(helpers=request)
            for opts in ({}, self.policy, dict(supervised=True, helper_limit=0)):
                with self.subTest(opts=opts), self.assertRaises(ValueError):
                    parse_plan(json.dumps(dict(summary="规划", tasks=[step])), self.boss, self.rows, **opts)
            for member in (self.boss["id"], self.router["id"], self.review["id"], self.liaison["id"], "missing"):
                with self.subTest(member=member), self.assertRaises(ValueError):
                    self.parse(step | dict(member=member), helper_limit=2)
            for change in (dict(enabled=False), dict(attached=True), dict(provider="peer"), dict(provider="fake")):
                rows = self.rows | {self.worker["id"]: self.worker | change}
                with self.subTest(change=change), self.assertRaises(ValueError):
                    parse_plan(json.dumps(dict(summary="规划", tasks=[step])), self.boss, rows,
                               helper_limit=2, **self.policy)
        for fields in (dict(helper_limit="16"), dict(helpers="ask"), dict(router=True)):
            raw = json.dumps(dict(summary="规划", tasks=[self.work], **fields))
            with self.assertRaises(ValueError):
                parse_plan(raw, self.boss, self.rows, helper_limit=1, **self.policy)

    def test_helpers_do_not_grant_permissions_or_count_as_a_second_shared_member(self):
        product = self.work | dict(helpers=["评估边界"], deliverable="补丁和依据")
        with self.assertRaises(ValueError):
            self.parse(product, intent="edit", helper_limit=1)
        self.worker["write"] = True
        with self.assertRaises(ValueError):
            self.parse(self.work | dict(helpers="ask"), intent="edit", required="edit", helper_limit=1)
        steps = self.parse(product, intent="edit", required="edit", teamwork="shared", helper_limit=1)["tasks"]
        self.assertEqual(steps[0], product)
        self.assertEqual(steps[1]["member"], self.review["id"])
        self.assertEqual(steps[1]["after"], ["w"])
        self.assertNotIn("helpers", steps[1])
        self.rows.pop(self.review["id"])
        with self.assertRaisesRegex(ValueError, "2 位不同"):
            self.parse(product, intent="deliver", teamwork="shared", helper_limit=1)

    def test_router_cannot_answer_for_the_team_or_claim_a_blocker_as_work(self):
        direct = dict(summary="规划", intent="answer", tasks=[], answer="Router 的直接答复")
        plan = parse_plan(json.dumps(direct), self.boss, self.rows, helper_limit=1, **self.policy)
        self.assertEqual([s["member"] for s in plan["tasks"]], [self.worker["id"]])
        self.assertNotIn("Router 的直接答复", str(plan))
        blocked = direct | dict(intent="blocked", blocker="缺少资料", answer="缺少源文件")
        self.assertEqual(parse_plan(json.dumps(blocked), self.boss, self.rows, **self.policy), blocked)
        with self.assertRaises(ValueError):
            parse_plan(json.dumps(blocked | dict(tasks=[self.work])), self.boss, self.rows, **self.policy)
