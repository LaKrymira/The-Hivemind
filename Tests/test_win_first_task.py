"""Portable first-launch-to-history exercise. The only server is an isolated loopback fixture."""
import asyncio
import json
import tempfile
import unittest
from pathlib import Path

from common import Store
from studio import Studio
if __package__:
    from .test_local_inference import FakeServer, raw_reply
else:
    from test_local_inference import FakeServer, raw_reply


def answer(text):
    return raw_reply(200, json.dumps(dict(choices=[dict(message=dict(content=text))])).encode())


class FirstTask(unittest.IsolatedAsyncioTestCase):
    async def test_select_local_plan_share_verify_compact_and_reopen(self):
        temp = self.enterContext(tempfile.TemporaryDirectory())
        folder = Path(temp).resolve() / "新工作间"
        folder.mkdir()
        store = Store(folder.parent / "profile")
        sent = []
        app = Studio(sent.append, store, interactive=True)
        self.addAsyncCleanup(app.close)
        await app.command("ready", dict(appVersion="1.6.0", updatesOffline=True))
        self.assertTrue(app.needs_setup and not app.bees and not app.providers)
        self.assertEqual(app.snapshot()["sourceHints"]["local"]["status"], "setup")
        await app.command("setSources", dict(sources=["local"]))
        self.assertTrue(app.preferences["trimInternal"])
        self.assertTrue(app.supervisor_only)
        self.assertEqual(app.selected_sources, ("local",))
        await app.command("supervisorSkill", {})
        self.assertIn("验收", sent[-1]["body"])
        plan = dict(intent="deliver",summary="撰写和独立核对",tasks=[
            dict(id="t1",member="Bee1",task="撰写正文",deliverable="使用说明",after=[]),
            dict(id="t2",member="Reviewer1",task="独立核验",after=["t1"])])
        async with FakeServer(raw_reply(200,b'{"data":[{"id":"fixture-model"}]}'),
                              answer(json.dumps(plan)),answer("LOCAL-WORK"),answer("LOCAL-REVIEW"),
                              answer("交付给用户的使用说明")) as server:
            cfg = dict(enabled=True, baseURL=server.base,model="",context=8192)
            await app.preference_command("testPreferences", dict(provider="local",settings=cfg))
            result = next(p for p in reversed(sent) if p.get("operation")=="test")
            self.assertEqual(result["models"], ["fixture-model"])
            cfg["model"] = result["models"][0]
            await app.command("savePreferences", dict(preferences=app.public_preferences()|dict(local=cfg)))
            await app.command("open", dict(path=str(folder)))
            self.assertEqual(app.providers["local"]["probe"]["status"], "responded")
            self.assertTrue(all(not b["write"] and not b["session"] for b in app.bees))
            self.assertEqual(len(server.requests),1)
            members = [b["id"] for b in app.bees]
            request = dict(leader=members[0],members=members,intent="deliver",teamwork="shared")
            await app.command("send",dict(root=app.root,text="完成并检查说明",target="flow",delegate=request))
            await asyncio.wait_for(asyncio.gather(*list(app.jobs)),12)
            self.assertEqual([r["method"] for r in server.requests], ["GET"]+["POST"]*4)
            self.assertEqual(app.providers["local"]["probe"]["status"], "answered")
            self.assertTrue(all("tools" not in r["json"] for r in server.requests[1:]))
            self.assertIn("Skill: hivemind-supervisor", str(server.requests[1]["json"]))
            self.assertIn("LOCAL-WORK", str(server.requests[3]["json"]))
            self.assertIn("LOCAL-REVIEW", str(server.requests[4]["json"]))
            self.assertNotIn(app.root, str(server.requests))
            self.assertEqual(list(folder.iterdir()), [])
        root = app.root
        await app.close()
        restored = store.load(root)
        self.assertEqual([m["text"] for m in restored["messages"]],["完成并检查说明","交付给用户的使用说明"])
        run = restored["runs"][0]
        self.assertEqual((run["status"],run["retiredMessages"]),("done",2))
        self.assertEqual([run["participants"][m]["work"]["returned"] for m in members[1:3]], [1,1])
        for text in ("LOCAL-WORK","LOCAL-REVIEW"):
            self.assertNotIn(text,str(restored))
