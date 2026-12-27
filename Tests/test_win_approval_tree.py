"""Offline approval batches for controlled work, independent of adapters and disk."""
from copy import deepcopy
import unittest

from approval_tree import route


def member(ident, parent="", role="worker", **extra):
    return dict(id=ident, parent=parent, role=role, provider="codex", enabled=True, attached=False) | extra


class ApprovalTree(unittest.TestCase):
    def setUp(self):
        team = [member("boss", role="king"), member("area", "boss", "review"),
                member("lead", "area"), member("a", "lead"), member("b", "lead"),
                member("c", "area"), member("d"), member("audit", role="review")]
        self.rows = {m["id"]: m for m in team}

    def test_branches_merge_once_at_each_direct_superior_and_finish_at_supervisor(self):
        before = deepcopy(self.rows)
        expected = [
            ("lead", ["a", "b"], ["a", "b"]),
            ("area", ["c", "lead"], ["a", "b", "c"]),
            ("boss", ["area", "d"], ["a", "b", "c", "d"]),
        ]
        authors = ["b", "a", "d", "c"]
        self.assertEqual(route(self.rows, "boss", authors), expected)
        reverse = dict(reversed(list(self.rows.items())))
        self.assertEqual(route(reverse, "boss", authors[::-1]), expected)
        self.assertEqual(self.rows, before)
        self.assertEqual(authors, ["b", "a", "d", "c"])

    def test_missing_or_cyclic_parent_does_not_fall_back_to_the_supervisor(self):
        for parent, reason in (("not-selected", "上级"), ("a", "循环"), ("area", "循环")):
            self.rows["area"]["parent"] = parent
            with self.subTest(parent=parent), self.assertRaisesRegex(ValueError, reason):
                route(self.rows, "boss", ["d", "a"])

    def test_enforces_existing_four_configured_parent_links(self):
        self.rows["child"] = member("child", "a")
        self.assertEqual([m for m, _, _ in route(self.rows, "boss", ["child"])],
                         ["a", "lead", "area", "boss"])
        self.rows["leaf"] = member("leaf", "child")
        with self.assertRaisesRegex(ValueError, "四层"):
            route(self.rows, "boss", ["leaf"])
        self.rows["area"]["parent"] = ""
        self.assertEqual([m for m, _, _ in route(self.rows, "boss", ["leaf"])],
                         ["child", "a", "lead", "area", "boss"])

    def test_every_participant_on_the_active_path_must_be_selected_and_available(self):
        for ident in ("a", "lead", "area", "boss"):
            for change in (dict(id="alias"), dict(enabled=False), dict(provider="peer"), dict(attached=True)):
                rows = self.rows | {ident: self.rows[ident] | change}
                with self.subTest(ident=ident, change=change), self.assertRaisesRegex(ValueError, "[一-龥]"):
                    route(rows, "boss", ["a"])
        self.rows["audit"].update(enabled=False, attached=True, provider="peer")
        self.assertEqual(route(self.rows, "boss", ["d"]), [("boss", ["d"], ["d"])])

    def test_only_one_supervisor_can_be_the_root(self):
        for rows, supervisor in (
            (self.rows, "area"),
            (self.rows, "absent"),
            (self.rows | {"boss": member("boss", "a", "king")}, "boss"),
            (self.rows | {"extra": member("extra", role="king")}, "boss"),
        ):
            with self.subTest(supervisor=supervisor), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(rows, supervisor, ["d"])

    def test_only_workers_submit_files_and_authors_cannot_approve_the_batch(self):
        self.rows["draft"] = member("draft", role="liaison")
        for authors in ([], ["boss"], ["audit"], ["draft"], ["unknown"], ["lead", "a"], ["b", "lead"]):
            with self.subTest(authors=authors), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(self.rows, "boss", authors)
        self.rows["lead"]["role"] = "liaison"
        with self.assertRaisesRegex(ValueError, "审批"):
            route(self.rows, "boss", ["a"])

    def test_independent_precheck_preserves_every_direct_handoff(self):
        self.assertEqual(route(self.rows, "boss", ["d", "a", "a"], "audit"), [
            ("audit", [], ["a", "d"]),
            ("lead", ["a"], ["a"]),
            ("area", ["lead"], ["a"]),
            ("boss", ["area", "d"], ["a", "d"]),
        ])
        self.assertEqual(route(self.rows, "boss", ["a", "c"], "area"),
                         [("lead", ["a"], ["a"]), ("area", ["c", "lead"], ["a", "c"]),
                          ("boss", ["area"], ["a", "c"])])
        with self.assertRaisesRegex(ValueError, "部分"):
            route(self.rows, "boss", ["a", "d"], "area")

    def test_precheck_requires_a_selected_independent_reviewer(self):
        for reviewer in ("boss", "lead", "a", "absent"):
            with self.subTest(reviewer=reviewer), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(self.rows, "boss", ["a"], reviewer)
        for change in (dict(enabled=False), dict(provider="peer"), dict(attached=True),
                       dict(parent="audit"), dict(parent="missing")):
            rows = self.rows | {"audit": self.rows["audit"] | change}
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(rows, "boss", ["a"], "audit")

    def test_text_authors_only_approve_descendants_and_report_their_own_work_upward(self):
        self.rows["draft"] = member("draft", "area", "liaison")
        text = ["a", "lead", "area", "draft"]
        self.assertEqual(route(self.rows, "boss", text, text_only=True), [
            ("lead", ["a"], ["a"]),
            ("area", ["draft", "lead"], ["a", "draft", "lead"]),
            ("boss", ["area"], ["a", "area", "draft", "lead"]),
        ])
        for authors, reviewer in ((["boss"], ""), (["area"], "area")):
            with self.subTest(authors=authors), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(self.rows, "boss", authors, reviewer, text_only=True)

    def test_text_only_never_adds_recipients_outside_the_reporting_chain(self):
        self.assertEqual(route(self.rows, "boss", ["lead"], text_only=True),
                         [("area", ["lead"], ["lead"]), ("boss", ["area"], ["lead"])])
        with self.assertRaisesRegex(ValueError, "文字"):
            route(self.rows, "boss", ["lead"], "audit", text_only=True)
        for change in (dict(enabled=False), dict(provider="peer"), dict(attached=True)):
            rows = self.rows | {"area": self.rows["area"] | change}
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(rows, "boss", ["lead"], text_only=True)

    def test_malformed_input_cannot_skip_a_parent_or_switch_out_of_file_approval(self):
        for field, value in (("text_only", "true"), ("text_only", 1), ("authors", "a"),
                             ("authors", [[]]), ("reviewer", False), ("reviewer", []),
                             ("supervisor", []), ("rows", [])):
            args = dict(rows=self.rows, supervisor="boss", authors=["lead", "a"]) | {field: value}
            if field != "text_only":
                args.setdefault("text_only", True)
            with self.subTest(field=field, value=value), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(**args)
        for key, value in (("role", {}), ("provider", []), ("parent", 0), ("parent", []),
                           ("parent", None), ("parent", "  "), ("enabled", 1), ("attached", 0)):
            rows = self.rows | {"lead": self.rows["lead"] | {key: value}}
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "[一-龥]"):
                route(rows, "boss", ["a"])
