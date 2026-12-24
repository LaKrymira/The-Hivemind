import itertools
from collections import Counter
from pathlib import Path
import re
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "Engine"))

import common  # noqa: E402
import roster  # noqa: E402


CJK = re.compile(r"[一-鿿]")
NAMES4 = ["Supervisor1", "Bee1", "Reviewer1", "Liaison1"]
ROLES4 = ["king", "worker", "review", "liaison"]
STYLES4 = [2, 1, 3, 4]


def providers(team):
    return [b["provider"] for b in team]


def every_choice():
    for r in range(1, len(roster.SOURCES) + 1):
        for combo in itertools.combinations(roster.SOURCES, r):
            for order in itertools.permutations(combo):
                yield list(order)


def effective(sources, private):
    if private and sources != ["gravity"]:
        return [s for s in sources if s != "gravity"]
    return sources


class NormalizeTest(unittest.TestCase):
    def test_sources_constant(self):
        self.assertEqual(roster.SOURCES, ("codex", "gravity", "cage", "dsh", "local"))

    def test_keeps_user_order_and_copies(self):
        raw = ["local", "codex", "gravity"]
        out = roster.normalize_sources(raw)
        self.assertEqual(out, ["local", "codex", "gravity"])
        self.assertIsNot(out, raw)
        out.append("dsh")
        self.assertEqual(raw, ["local", "codex", "gravity"])

    def test_every_nonempty_subset_accepted(self):
        for choice in every_choice():
            self.assertEqual(roster.normalize_sources(choice), choice)

    def test_invalid(self):
        class S(str):
            pass

        bad = [None, "", "codex", ("codex",), {"codex"}, {"codex": 1}, 1, [],
               ["x"], ["Codex"], [" codex"], ["peer"], ["codex", "codex"],
               ["codex", "cage", "codex"], [1], [True], [None], [b"codex"],
               [["codex"]], [S("codex")], ["codex", 2]]
        for raw in bad:
            with self.subTest(raw=raw):
                with self.assertRaises(ValueError) as ctx:
                    roster.normalize_sources(raw)
                self.assertRegex(str(ctx.exception), CJK)
                with self.assertRaises(ValueError):
                    roster.starter(raw)
                with self.assertRaises(ValueError):
                    roster.starter(raw, private=True)


class StarterTest(unittest.TestCase):
    def check_team(self, sources, private):
        team = roster.starter(list(sources), private=private)
        eff = effective(sources, private)
        got = providers(team)
        size = 5 if len(eff) == 5 else 4
        self.assertEqual(len(team), size)
        self.assertEqual([b["name"] for b in team], NAMES4 + ["Bee2"] * (size == 5))
        self.assertEqual([b["role"] for b in team], ROLES4 + ["worker"] * (size == 5))
        self.assertEqual([b["style"] for b in team], STYLES4 + [1] * (size == 5))
        for b in team:
            self.assertIs(b["autoName"], True)
            self.assertIs(b["write"], False)
            self.assertIs(b["attached"], False)
            self.assertEqual(b["session"], "")
            self.assertIs(b["enabled"], True)
            self.assertEqual(set(b) - {"autoName"}, set(common.bee("x", "worker", 1)))
        self.assertEqual(len({b["id"] for b in team}), len(team))
        # 只用已选来源，且每个都出现；不足按用户列表循环补齐
        self.assertEqual(set(got), set(eff))
        fill = eff + list(itertools.islice(itertools.cycle(eff), size - len(eff)))
        self.assertEqual(Counter(got), Counter(fill) if len(eff) > 1 else Counter({eff[0]: 4}))
        self.assertEqual(got[0], eff[0])
        capable = [s for s in eff if s in roster.FILE_CAPABLE]
        if capable:
            self.assertIn(got[1], roster.FILE_CAPABLE)
        candidates = capable or eff
        if len(eff) > 1 and got[1] == got[0] and any(s != got[0] for s in candidates):
            # 唯一例外：为保留原版 cage 审查 / gravity 起草分工
            self.assertEqual(len(eff), 3)
            self.assertTrue({"cage", "gravity"} <= set(eff))
            self.assertEqual(got[2:], ["cage", "gravity"])
        if private and sources != ["gravity"]:
            self.assertNotIn("gravity", got)
        return got

    def test_all_subsets_all_orders(self):
        for choice in every_choice():
            for private in (False, True):
                with self.subTest(choice=choice, private=private):
                    self.check_team(choice, private)

    def test_single_source_uses_it_everywhere(self):
        for s in roster.SOURCES:
            self.assertEqual(providers(roster.starter([s])), [s] * 4)

    def test_original_default_preserved(self):
        got = providers(roster.starter(["codex", "gravity", "cage"]))
        self.assertEqual(got, ["codex", "codex", "cage", "gravity"])
        self.assertEqual(got, providers(common.preset(True)))
        self.assertEqual(providers(roster.starter(["codex"])), providers(common.preset(False)))

    def test_examples(self):
        self.assertEqual(providers(roster.starter(["codex", "cage"])), ["codex", "cage", "cage", "codex"])
        self.assertEqual(providers(roster.starter(["local", "dsh"])), ["local", "dsh", "local", "dsh"])
        self.assertEqual(providers(roster.starter(["codex", "local"])), ["codex", "codex", "local", "local"])
        self.assertEqual(providers(roster.starter(["local", "codex"])), ["local", "codex", "local", "codex"])
        five = roster.starter(list(roster.SOURCES))
        self.assertEqual(providers(five), ["codex", "gravity", "cage", "dsh", "local"])
        self.assertEqual(five[-1]["name"], "Bee2")

    def test_private(self):
        self.assertEqual(providers(roster.starter(["codex", "gravity", "cage"], private=True)),
                         ["codex", "cage", "cage", "codex"])
        self.assertEqual(providers(roster.starter(["gravity", "local"], private=True)), ["local"] * 4)
        self.assertEqual(providers(roster.starter(list(roster.SOURCES), private=True)),
                         ["codex", "cage", "dsh", "local"])
        # 只剩 gravity 时保留队形，仅供展示
        self.assertEqual(providers(roster.starter(["gravity"], private=True)), ["gravity"] * 4)

    def test_private_is_keyword_only(self):
        with self.assertRaises(TypeError):
            roster.starter(["codex"], True)

    def test_fresh_and_input_untouched(self):
        raw = ["cage", "codex"]
        a, b = roster.starter(raw), roster.starter(raw)
        self.assertEqual(raw, ["cage", "codex"])
        self.assertIsNot(a, b)
        self.assertTrue({x["id"] for x in a}.isdisjoint({x["id"] for x in b}))
        a[0]["name"] = "changed"
        self.assertEqual(b[0]["name"], "Supervisor1")

    def test_deterministic_providers(self):
        for choice in every_choice():
            self.assertEqual(providers(roster.starter(choice)), providers(roster.starter(choice)))


if __name__ == "__main__":
    unittest.main()
