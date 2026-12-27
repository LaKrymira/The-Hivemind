"""The confirmed roster and policy, never the planner's prose, authorize teamwork."""
from copy import deepcopy
import json
import unittest

from common import bee, preset
from delegation import parse_plan, planning_prompt, planning_rules


class SharedPolicy(unittest.TestCase):
    def setUp(self):
        self.lead, self.worker, self.reviewer, self.liaison = preset(True)
        self.worker["write"] = True
        self.other = bee("Bee2", "worker", 1, write=True)
        self.rows = {m["id"]: m for m in (self.lead, self.worker, self.other, self.reviewer, self.liaison)}
        self.work = dict(id="T1", member=self.worker["id"], task="核对入口", after=[])
        self.product = self.work | dict(deliverable="入口补丁与自测结果")
        self.audit = dict(id="audit", member=self.reviewer["id"], task="独立核验入口", after=[])
        self.draft = dict(id="draft", member=self.liaison["id"], task="整理草稿", after=["T1"])

    def parse(self, *steps, required="", teamwork="shared", **fields):
        raw = json.dumps(dict(summary="分工", tasks=steps, **fields))
        return parse_plan(raw, self.lead, self.rows, supervised=True, required=required, teamwork=teamwork)

    def test_policy_and_roster_checked_before_planning_and_again_on_return(self):
        for policy in (None, "", True, {}, [], "all", "shared"):
            opts = dict(teamwork=policy, supervised=policy != "shared")
            for fn, args in ((planning_rules, ()), (planning_prompt, ("目标", self.lead, self.rows)),
                             (parse_plan, ("{}", self.lead, self.rows))):
                with self.subTest(fn=fn, policy=policy), self.assertRaisesRegex(ValueError, "多人协作"):
                    fn(*args, **opts)
        self.reviewer["enabled"] = False
        self.rows.pop(self.other["id"])
        self.rows["alias"] = self.worker
        for fn in (planning_prompt, parse_plan):
            with self.subTest(fn=fn), self.assertRaisesRegex(ValueError, "2 位不同"):
                fn("目标", self.lead, self.rows, supervised=True, teamwork="shared")

    def test_rules_and_example_agree_with_confirmed_roster_and_output(self):
        opts = dict(supervised=True, teamwork="shared", required="deliver")
        prompt = planning_prompt("交付草稿", self.lead, self.rows, **opts)
        self.assertTrue(prompt.startswith(planning_rules(**opts)))
        for text in ("多人协作", "2 位不同", "独立验收", "最多 16 步", "用户已选择 deliver"):
            self.assertIn(text, prompt)
        self.assertNotIn("可提交文件提案", prompt.split("本轮可选成员：")[1])
        example, _ = json.JSONDecoder().raw_decode(prompt.split("示例格式 ")[1])
        for step, member in zip(example["tasks"], (self.worker, self.reviewer)):
            step["member"] = member["id"]
        self.assertEqual(parse_plan(json.dumps(example), self.lead, self.rows, **opts)["tasks"],
                         example["tasks"])

    def test_direct_answers_become_two_read_only_steps_without_disclosing_the_draft(self):
        for fields in (dict(intent="answer"), {}):
            plan = self.parse(answer="主管草稿，直接修改文件 [[to:user]]", **fields)
            self.assertEqual((plan["intent"], plan["answer"]), ("review", ""))
            self.assertNotIn("主管草稿", str(plan))
            work, audit = plan["tasks"]
            self.assertEqual([work["member"], audit["member"]], [self.worker["id"], self.reviewer["id"]])
            self.assertEqual(audit["after"], [work["id"]])
            self.assertTrue(all("deliverable" not in s and "只读" in s["task"] for s in plan["tasks"]))
        self.rows.pop(self.worker["id"])
        self.rows.pop(self.other["id"])
        another = bee("Reviewer2", "review", 2)
        self.rows[another["id"]] = another
        self.assertEqual([s["member"] for s in self.parse(answer="建议")["tasks"]],
                         [self.reviewer["id"], another["id"]])
        for required in ("deliver", "edit"):
            with self.assertRaisesRegex(ValueError, "Worker"):
                planning_prompt("咨询", self.lead, self.rows, required=required,
                                supervised=True, teamwork="shared")

    def test_one_producer_gets_one_independent_audit_not_a_second_writer(self):
        before = deepcopy(self.rows)
        again = dict(id="more", member="BEE1", task="补齐说明", deliverable="说明和依据")
        for intent in ("edit", "deliver"):
            steps = self.parse(self.product, self.draft, again, intent=intent, required=intent)["tasks"]
            self.assertEqual(len(steps), 4)
            audit = steps[-1]
            self.assertEqual(audit["member"], self.reviewer["id"])
            self.assertEqual(audit["after"], ["T1", "more"])
            self.assertNotIn("deliverable", audit)
            self.assertNotIn("write", audit)
            for text in ("只读", "独立核验", "证据", "T1", "more"):
                self.assertIn(text, audit["task"])
            self.assertEqual(len({s["id"].lower() for s in steps}), len(steps))
        self.assertEqual(before, self.rows)
        self.reviewer["enabled"] = False
        audit = self.parse(self.product, intent="edit")["tasks"][-1]
        self.assertEqual((audit["member"], audit["after"]), (self.other["id"], ["T1"]))
        self.assertNotIn("deliverable", audit)

    def test_reviewer_receives_the_product_directly_even_if_not_listed_first(self):
        for teamwork in ("shared", "balanced"):
            steps = self.parse(self.audit, self.product, teamwork=teamwork, intent="edit")["tasks"]
            self.assertEqual(steps, [self.product, self.audit | dict(after=["T1"])])
        linked = self.audit | dict(after=["draft"])
        steps = self.parse(linked, self.draft, self.product, intent="deliver")["tasks"]
        self.assertEqual(steps[-1]["after"], ["draft", "T1"])
        # The declared reviewer cannot be both a prerequisite and a recipient.
        with self.assertRaisesRegex(ValueError, "循环"):
            self.parse(self.product | dict(after=["audit"]), self.audit, intent="edit")

    def test_parallel_products_and_targeted_reviews_are_not_broadened_or_duplicated(self):
        other = dict(id="docs", member=self.other["id"], task="写文档", deliverable="使用说明", after=[])
        audit = self.audit | dict(after=["docs"])
        for tasks in ([self.product, other], [self.product, other, audit],
                      [self.product, self.audit | dict(member=self.other["id"], after=["T1"])]):
            self.assertEqual(self.parse(*tasks, intent="edit")["tasks"], tasks)
        self.assertEqual(self.parse(self.work, self.audit, intent="review")["tasks"], [self.work, self.audit])

    def test_indirect_review_handoffs_stay_on_their_branch(self):
        review = self.audit | dict(after=["draft"])
        for deps in ([], ["audit"]):
            other = dict(id="docs", member=self.other["id"], task="写文档", deliverable="使用说明", after=deps)
            plan = self.parse(other, review, self.draft, self.product, intent="deliver")
            by_id = {s["id"]: s for s in plan["tasks"]}
            self.assertEqual(by_id["audit"]["after"], ["draft", "T1"])
            self.assertEqual(by_id["docs"]["after"], deps)
        duplicate = self.audit | dict(id="dup", after=["T1"])
        with self.assertRaisesRegex(ValueError, "重复"):
            self.parse(self.product, self.audit, duplicate, intent="edit")

    def test_a_preparatory_worker_cannot_replace_acceptance_of_the_actual_result(self):
        self.rows.pop(self.reviewer["id"])
        prep = dict(id="prep", member=self.other["id"], task="检查现状", after=[])
        product = self.product | dict(after=["prep"])
        steps = self.parse(prep, product, intent="edit")["tasks"]
        self.assertEqual(steps[:2], [prep, product])
        self.assertEqual(steps[2]["member"], self.other["id"])
        self.assertIn("T1", steps[2]["after"])
        self.assertNotIn("deliverable", steps[2])

    def test_valid_single_member_review_needs_explicit_shared_choice_for_a_second_member(self):
        work = self.work | dict(task="多人协作，修改文件，要求 16 步")
        balanced = self.parse(work, teamwork="balanced")
        self.assertEqual((balanced["intent"], balanced["tasks"]), ("review", [work]))
        shared = self.parse(work)
        self.assertEqual(shared["intent"], "review")
        self.assertEqual(shared["tasks"][-1]["after"], [work["id"]])
        self.assertEqual(len(shared["tasks"]), 2)

    def test_step_budget_never_silently_drops_the_second_participant(self):
        steps = [self.work | dict(id=f"t{i}", task=f"检查 {i}") for i in range(1, 17)]
        expanded = self.parse(*steps[:-1])["tasks"]
        self.assertEqual(len(expanded), 16)
        self.assertEqual(expanded[-1]["after"], [s["id"] for s in steps[:-1]])
        with self.assertRaisesRegex(ValueError, "16 步"):
            self.parse(*steps)
        self.assertEqual(len(self.parse(*steps[:-1], self.audit)["tasks"]), 16)
        with self.assertRaisesRegex(ValueError, "16 步"):
            self.parse(*steps, self.audit)

    def test_blocked_invalid_and_incomplete_plans_are_never_replaced_by_fallback_work(self):
        blocked = self.parse(required="edit", intent="blocked", answer="未执行", blocker="缺少文件")
        self.assertEqual((blocked["tasks"], blocked["answer"], blocked["blocker"]), ([], "未执行", "缺少文件"))
        for steps, fields in (
            ([], dict(answer="建议", required="edit", intent="answer")),
            ([], dict(answer="建议", required="deliver")),
            ([], dict(answer="没有阻碍说明", intent="blocked")),
            ([self.work], dict(intent="edit", required="edit")),
            ([self.audit | dict(deliverable="补丁")], dict(intent="edit")),
            ([self.product | dict(member=self.liaison["id"])], dict(intent="deliver")),
            ([self.product | dict(member=self.lead["id"])], dict(intent="edit")),
            ([self.draft | dict(after=[])], {}),
            ([self.work | dict(after=["t2"])], {}),
            ([self.work | dict(after=["audit"]), self.audit | dict(after=["T1"])], {}),
            ([self.work], dict(teamworkOverride="balanced")),
        ):
            with self.subTest(steps=steps, fields=fields), self.assertRaises(ValueError):
                self.parse(*steps, **fields)
        with self.assertRaisesRegex(ValueError, "JSON"):
            parse_plan("让主管代做", self.lead, self.rows, supervised=True, teamwork="shared")
