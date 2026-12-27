"""Offline checks for bounded public handoffs. No provider, project or session."""
from copy import deepcopy
import unittest
from unittest.mock import Mock

from automatic import _handoff, prompt_limit
from canvas import Canvas
from workflow import Workflow


def part(index, answer):
    # Exercise the maximum member name and step ID lengths, with shared prefixes.
    owner = dict(id=f"source{index}", name="甲" * 24 + f"{index:02}", write=True,
                 session="私有会话", duty="私有职责", model="私有配置")
    step = dict(id="s" * 30 + f"{index:02}", status="done", task="无关细节" * 300,
                deliverable="交付并验证" * 64, note="私有记录")
    return owner, step, answer


class HandoffBudget(unittest.TestCase):
    def setUp(self):
        self.flow = Workflow()
        self.flow.pipeline = dict(id="run", text="检查本轮结果")
        self.flow.briefs = dict(dest="只读验收", other="私有岗位文件")
        self.dest = dict(id="dest", provider="peer", name="核验员", duty="", role="review", write=False)

    def excerpts(self, parts, context, spans):
        self.assertEqual(len(spans), len(parts))
        end = 0
        result = []
        for (member, step, answer), (owner, start, stop, original) in zip(parts, spans):
            self.assertIs(owner, member)
            self.assertEqual(original, answer)
            self.assertIn(step["id"], context[end:start])
            self.assertTrue(end < start < stop <= len(context))
            excerpt = context[start:stop]
            self.assertTrue(answer.startswith(excerpt))
            if excerpt != answer:
                self.assertTrue(context.startswith("…（节选）", stop))
            result.append(excerpt)
            end = stop
        return result

    def test_sixteen_long_results_fit_real_prompt_without_a_second_cut(self):
        parts = [part(i, f"证据{i:02} " + "核验📁" * 10000) for i in range(16)]
        before = deepcopy(parts)
        for provider, phase in (("peer", "work"), ("gravity", "wrap"), ("codex", "wrap")):
            with self.subTest(provider=provider):
                recipient = dict(self.dest, provider=provider)
                context, spans = self.flow._materials(parts, recipient, "查验", phase)
                included = []
                prompt = self.flow._prompt(recipient, "查验", context, False, included, phase=phase)
                self.assertEqual(included, [context])
                self.assertLessEqual(len(prompt), prompt_limit(recipient))
                self.assertLessEqual(len(context), 14000)
                self.assertIn("本轮只读", prompt)
                self.assertNotIn("私有", prompt)
                self.assertFalse(recipient["write"])
                for owner, _, _ in parts:
                    self.assertIn(owner["name"], context)
                sizes = list(map(len, self.excerpts(parts, context, spans)))
                self.assertGreaterEqual(min(sizes), 35)
                self.assertLessEqual(max(sizes) - min(sizes), 1)
                self.assertEqual(context.count("…（节选）"), 16)
        self.assertEqual(parts, before)

    def test_short_answers_release_space_for_late_evidence_in_any_position(self):
        path = "审查/界面 复核.md"
        long = "核" * 900 + " 详见 " + path + "。" + "余" * 3000
        for position in (0, 7, 15):
            parts = [part(i, long if i == position else "已查验") for i in range(16)]
            context, spans = _handoff(parts, 2200)
            received = self.excerpts(parts, context, spans)
            self.assertEqual(len(context), 2200)
            self.assertIn(path, received[position])
            self.assertEqual(received.count("已查验"), 15)
            self.assertEqual(context.count("…（节选）"), 1)
            self.assertNotIn("交付并验证", context)

    def test_repeated_member_keeps_each_step_and_redistributes_in_multiple_rounds(self):
        owner = part(1, "")[0]
        parts = [(owner, dict(id=f"t{i}", task="核对"), str(i) * size)
                 for i, size in enumerate((3000, 5, 2000, 360, 70, 2500))]
        context, spans = _handoff(parts, 2000)
        received = self.excerpts(parts, context, spans)
        self.assertEqual([len(received[i]) for i in (1, 3, 4)], [5, 360, 70])
        sizes = [len(received[i]) for i in (0, 2, 5)]
        self.assertGreater(min(sizes), 360)
        self.assertLessEqual(max(sizes) - min(sizes), 1)
        self.assertEqual(len(context), 2000)

    def test_descriptions_use_only_spare_room_and_prefer_the_deliverable(self):
        parts = [part(i, "实测通过") for i in range(16)]
        context, spans = _handoff(parts, 1500)
        self.assertEqual(self.excerpts(parts, context, spans), ["实测通过"] * 16)
        self.assertLessEqual(len(context), 1500)
        self.assertIn("交付并验证", context)
        self.assertNotIn("无关细节", context)
        self.assertNotIn("私有", context)
        self.assertNotIn("节选", context)
        self.assertIn("…）", context)

    def test_only_real_delivered_file_paths_are_attributed(self):
        path = "报告/甲 乙.md"
        first = part(1, "参见 " + path + "。")
        # Cutting exactly before .bak must not create an apparent file reference.
        probe, spans = _handoff([first, part(2, "补" * 500)], 350)
        _, start, stop, _ = spans[1]
        prefix = "补" * (stop - start - len(path) - 1) + " " + path
        parts = [first, part(2, prefix + ".bak " + "余" * 500)]
        context, spans = _handoff(parts, len(probe))
        self.assertEqual(self.excerpts(parts, context, spans)[1], prefix)
        canvas = Canvas()
        canvas.pipeline = self.flow.pipeline
        canvas.transfer = Mock()
        canvas.state = dict(transfers=[dict(run="run", actor=m["id"], path=path, phase="done")
                                       for m, _, _ in parts])
        canvas.dispatch(self.dest, context, None, spans, False)
        self.assertEqual([(call.args[1], call.kwargs["path"]) for call in canvas.transfer.call_args_list],
                         [("source1", path), ("source2", "")])

    def test_tight_budget_uses_step_ids_but_does_not_merge_fixed_pipeline_names(self):
        parts = [part(i, "测" * 200) for i in range(16)]
        context, spans = _handoff(parts, 1400)
        self.assertLessEqual(len(context), 1400)
        self.assertTrue(all(len(s) >= 35 for s in self.excerpts(parts, context, spans)))
        for _, step, _ in parts:
            step["id"] = "Worker"
            del step["status"], step["deliverable"]
        with self.assertRaisesRegex(ValueError, "缩短"):
            _handoff(parts, 1150)
        context, spans = _handoff(parts, 1400)
        self.excerpts(parts, context, spans)
        for owner, _, _ in parts:
            self.assertIn(owner["name"], context)

    def test_missing_unfinished_or_invisible_results_are_never_reported_as_complete(self):
        self.assertEqual(_handoff([], 0), ("", []))
        for answer in ("", None, "   \n", " " * 200 + "仅末尾可见"):
            with self.subTest(answer=answer), self.assertRaises(ValueError):
                _handoff([part(0, "可用"), part(1, answer)], 200)
        for status in ("skipped", "error", "running", "partial"):
            incomplete = part(1, "尚未完成")
            incomplete[1]["status"] = status
            with self.subTest(status=status), self.assertRaises(ValueError):
                _handoff([part(0, "可用"), incomplete], 14000)

    def test_context_gate_rejects_silent_omission_but_accepts_a_complete_short_answer(self):
        parts = [(dict(name="甲"), dict(id="t1", task="复核"), "已复核")]
        base = self.flow._prompt(self.dest, "", "", False, phase="work")
        task = "目" * (3500 - len(base) - 60)
        with self.assertRaisesRegex(ValueError, "缩短"):
            self.flow._materials(parts, self.dest, task, "work")
        context, spans = self.flow._materials(parts, self.dest, task[:-1], "work")
        included = []
        self.flow._prompt(self.dest, task[:-1], context, False, included, phase="work")
        self.assertEqual(included, [context])
        self.assertEqual(self.excerpts(parts, context, spans), ["已复核"])
