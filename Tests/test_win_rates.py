"""Machine-local prices. No API keys, clients or network are needed."""
import json
from pathlib import Path
import tempfile
import unittest

import common
from preferences import validated
from studio import Studio


RATE = dict(provider="local", model="org/Model:7b", currency="USD",
            input="2.50", cached="", output="10")


class Rates(unittest.IsolatedAsyncioTestCase):
    def test_defaults_and_exact_amounts(self):
        self.assertEqual(validated({})["rates"], [])
        rows = [RATE | dict(model="", provider=source) for source in
                ("local", "dsh", "codex", "gravity", "cage")]
        rows += [RATE, RATE | dict(currency="CNY", model="org/model:7b", input="0",
                                  cached="0.000001", output="1000000.000000"),
                 RATE | dict(currency="EUR", provider="cage", cached="0.25"),
                 RATE | dict(model="asia.qwen-model:v1")]
        self.assertEqual(validated(dict(rates=rows))["rates"], rows)
        rows = [RATE | dict(model=f"model-{i}") for i in range(24)]
        self.assertEqual(validated(dict(rates=rows))["rates"], rows)

    def test_reject_whole_invalid_schedule(self):
        bad = [None, {}, [None], [RATE | dict(apiKey="oops")], [dict(model="")],
               [RATE, RATE | dict(currency="CNY")],
               [RATE | dict(model=""), RATE | dict(model="")],
               [RATE | dict(model=str(n)) for n in range(25)]]
        for key, values in {
            "provider": ("other", ["local"], None),
            "model": (None, 2, " ", "*", "id\n", "a"*201, "sk-fake", "org/sk-proj-abcdef",
                      "Bearer token", "github_pat_123456789", "ghp_example", "API_KEY:abc",
                      "AKIA" + "0"*16, "ASIA" + "A"*16, "AIza" + "b"*35),
            "currency": ("RMB", "usd", None, 1),
            "input": ("", "-0", "-1", 1.5, "0.0000001", "1 ", "1e3", "10\n", "1000001"),
            "cached": (False, None, "nan", "1000000.000001", "sk-secret"),
            "output": ("", {}, "∞", "1,25", "+1", "١", "0.", ".01"),
        }.items():
            bad.extend([[RATE | {key: value}] for value in values])
        for i, rows in enumerate(bad):
            with self.subTest(case=i), self.assertRaises(ValueError):
                validated(dict(rates=rows))

    async def test_local_persistence_legacy_save_and_clear(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        packets = []
        app = Studio(packets.append, common.Store(Path(tmp.name) / "state"))
        self.addAsyncCleanup(app.close)
        app.preferences["sources"] = ["local"]

        async def save(**changes):
            prefs = dict(local=dict(enabled=True, model="model"), **changes)
            await app.command("savePreferences", dict(preferences=prefs))
            return next(p for p in reversed(packets) if p["type"] == "preferencesResult")

        self.assertTrue((await save(rates=[RATE]))["ok"])
        self.assertEqual(app.public_preferences()["rates"], [RATE])
        self.assertTrue((await save(compact=True))["ok"])
        before = app.preference_file.read_text("utf8")
        self.assertEqual(json.loads(before)["rates"], [RATE])
        self.assertNotIn("rates", app.with_settings(dict(provider="local"))["settings"])
        secret = "sk-invalid-example"
        self.assertFalse((await save(rates=[RATE | dict(model=secret)]))["ok"])
        self.assertNotIn(secret, json.dumps(packets))
        self.assertEqual(app.preference_file.read_text("utf8"), before)
        app.load_preferences()
        self.assertEqual(app.preferences["rates"], [RATE])
        self.assertTrue((await save(rates=[]))["ok"])
        self.assertEqual(json.loads(app.preference_file.read_text("utf8"))["rates"], [])
