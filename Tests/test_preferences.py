"""Exercise the first-run gate, connection lifecycle, and a whole loopback-led task."""
import asyncio
import json
import tempfile
import unittest
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import AsyncMock

from adapters import local
from common import Store
from studio import Studio
from test_local_inference import FakeServer, raw_reply

KEY = "session-only-value-213100"
DESKTOP = ("codex", "cage", "gravity")


def answer(text):
    data = dict(choices=[dict(message=dict(content=text))],
                usage=dict(prompt_tokens=10, completion_tokens=5, total_tokens=15))
    return raw_reply(200, json.dumps(data).encode())


class TestPreferences(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        tmp = tempfile.TemporaryDirectory(dir="/tmp")
        self.addCleanup(tmp.cleanup)
        self.base = Path(tmp.name).resolve()
        self.project = self.base / "work"
        self.project.mkdir()
        self.store = Store(self.base / "data")
        self.sent = []
        self.mods = {n:SimpleNamespace(discover=AsyncMock(return_value=dict(
            available=True, models=[], sessions=[], actions=[]))) for n in DESKTOP}
        self.app = self.client()

    def client(self):
        def report(p):
            self.sent.append(deepcopy(p))
        app = Studio(report, self.store, self.mods, interactive=True)
        self.addAsyncCleanup(self.shutdown, app)
        return app

    async def shutdown(self, app):
        if not app.closed:
            await app.close()

    async def select(self,*names):
        await self.app.command("setSources", dict(sources=list(names)))
        response = next(p for p in reversed(self.sent) if p["type"]=="sourcesResult")
        self.assertTrue(response["ok"], response)
        return response

    async def save(self, **fields):
        prefs = self.app.public_preferences() | fields
        await self.app.command("savePreferences", dict(preferences=prefs))
        return next(p for p in reversed(self.sent) if p["type"]=="preferencesResult")

    async def key(self, name, key, destination=None):
        destination = destination or self.app.destination(name)
        await self.app.command("updateCredential",dict(provider=name, value=key,destination=destination))
        return next(p for p in reversed(self.sent) if p["type"]=="preferencesResult")

    async def test_no_probe_before_selection_restore_and_restart(self):
        a=self.app
        await a.update_relay()
        await a.command("ready",{})
        await a.open(str(self.project))
        self.assertTrue(a.needs_setup)
        self.assertFalse(a.root or a.bees or a.providers or a.relay.server)
        self.assertFalse(self.store.path(str(self.project)).exists())
        self.assertEqual(a.snapshot()["preferences"]["sources"],[])
        for names in ([], ["unknown"], ["codex","codex"]):
            await a.command("setSources",dict(sources=names))
            self.assertFalse(self.sent[-1]["ok"])
            self.assertTrue(a.needs_setup)
        self.assertFalse(a.preference_file.exists())
        await self.select("local")
        self.assertEqual(a.root,str(self.project))
        self.assertFalse(a.needs_setup or a.relay.server)
        self.assertEqual({b["provider"] for b in a.bees},{"local"})
        self.assertEqual(set(a.providers),{"local"})
        self.assertFalse(a.providers["local"]["available"])
        self.assertTrue((await self.save(accent="mint",compact=True))["ok"])
        for mod in self.mods.values():
            mod.discover.assert_not_called()
        before=deepcopy(a.bees)
        await a.close()
        reopened=self.client()
        self.assertFalse(reopened.needs_setup)
        await reopened.open(str(self.project))
        self.assertEqual(reopened.bees,before)
        self.assertEqual(reopened.preferences["accent"],"mint")
        self.assertTrue(reopened.preferences["compact"] and reopened.supervisor_only)
        self.assertFalse(reopened.preference_file.stat().st_mode & 0o077)

    async def test_unselected_is_quiet_after_wake_and_cannot_be_promoted_or_run(self):
        await self.select("codex","gravity","cage")
        a=self.app
        await a.open(str(self.project))
        await asyncio.gather(*list(a.background))
        before=deepcopy(a.bees)
        current=a.bees[0]
        self.assertTrue(a.relay.server)
        self.assertEqual({b["provider"] for b in before}, set(DESKTOP))
        await self.select("local")
        for mod in self.mods.values():
            mod.discover.reset_mock()
        a.refresh_status(wake=True)
        await a.discover()
        await a.discover("codex")
        await a.refresh_cage()
        a.refresh_quota()
        self.assertFalse(a.relay.server)
        self.assertEqual(a.bees,before)
        self.assertEqual(set(a.providers),{"local"})
        self.assertTrue(all(b["sourceDisabled"] for b in a.snapshot()["bees"]))
        with self.assertRaisesRegex(ValueError, "未接入"):
            await a.submit("no call",current["id"])
        with self.assertRaises(ValueError):
            await a.command("promote",dict(root=a.root,id=before[2]["id"],previous=current["id"]))
        for mod in self.mods.values():
            mod.discover.assert_not_called()
        await self.select("cage")
        await asyncio.gather(*list(a.background))
        self.assertTrue(a.relay.server)
        self.assertEqual(a.bees,before)
        self.assertEqual(set(a.providers),{"cage"})
        self.mods["codex"].discover.assert_not_called()
        self.mods["cage"].discover.assert_called_once()

    async def test_delayed_discovery_cannot_resurrect_a_disabled_source(self):
        a=self.app
        began,finish=asyncio.Event(),asyncio.Event()
        async def probe(root):
            began.set()
            await finish.wait()
            return dict(available=True,models=[],sessions=[],actions=[])
        self.mods["codex"].discover.side_effect=probe
        await self.select("codex")
        await a.open(str(self.project))
        await asyncio.wait_for(began.wait(),2)
        await self.select("local")
        finish.set()
        await asyncio.gather(*list(a.background))
        self.assertNotIn("codex",a.providers)

    async def test_private_transition_and_relay_shutdown(self):
        a=self.app
        await self.select("codex","gravity")
        self.assertTrue(a.relay.server)
        self.assertTrue((await self.save(privateMode=True))["ok"])
        self.assertFalse(a.relay.server)
        self.assertTrue((await self.save(privateMode=False))["ok"])
        self.assertTrue(a.relay.server)

    async def test_promote_checks_previous_and_keeps_one_read_only_supervisor(self):
        await self.select("codex","cage","gravity")
        a=self.app
        await a.open(str(self.project))
        await asyncio.gather(*list(a.background))
        previous=a.bees[0]["id"]
        candidate=a.bees[2]["id"]
        request=dict(root=a.root,id=candidate,previous=previous)
        await a.command("promote",request)
        self.assertEqual(a.member(candidate)["role"],"king")
        self.assertEqual(a.member(candidate)["provider"],"cage")
        self.assertFalse(a.member(candidate)["write"] or a.member(previous)["write"])
        self.assertEqual(a.member(previous)["role"],"worker")
        with self.assertRaisesRegex(ValueError,"刚刚变更"):
            await a.command("promote",request)
        self.assertEqual(len([b for b in a.bees if b["role"]=="king"]),1)

    async def test_settings_are_whitelisted_and_secret_is_destination_bound(self):
        a=self.app
        await self.select("local")
        config=dict(enabled=True,model="offline",baseURL="http://127.0.0.1:11091/v1",apiKey=KEY)
        self.assertTrue((await self.save(local=config,secret=KEY))["ok"])
        self.assertTrue((await self.key("local",KEY))["ok"])
        self.assertFalse((await self.key("local",KEY,"http://localhost:11199/v1"))["ok"])
        self.assertTrue(a.public_preferences()["credentials"]["local"])
        self.assertNotIn(KEY,a.preference_file.read_text()+str(a.snapshot())+str(self.sent))
        saved=a.preference_file.read_bytes()
        for value in ("http://other.test/v1","http://user@127.0.0.1/v1","http://localhost:45/?token=hidden"):
            self.assertFalse((await self.save(local=config|dict(baseURL=value)))["ok"])
            self.assertEqual(a.preference_file.read_bytes(),saved)
        self.assertTrue((await self.save(local=config|dict(baseURL="http://127.0.0.1:11092/v1")))["ok"])
        self.assertNotIn("local",a.keys)
        await self.key("local",KEY)
        await self.select("dsh")
        self.assertNotIn("local",a.keys)
        self.assertFalse(a.providers["dsh"]["available"])
        self.assertNotIn(KEY,str(self.sent))
        self.assertFalse((await self.save(dsh=dict(enabled=True,path="/bin/sh")))["ok"])

    async def test_probe_is_explicit_endpoint_scoped_and_invalidated_after_a_failed_retry(self):
        async with FakeServer(raw_reply(200, b'{"data":[{"id":"one"}]}')) as server:
            await self.select("local")
            cfg=dict(enabled=True,baseURL=server.base,model="one")
            self.assertTrue((await self.save(local=cfg))["ok"])
            self.assertFalse(server.requests)
            provider=lambda:self.app.snapshot()["providers"]["local"]
            self.assertNotIn("probe",provider())
            await self.app.preference_command("testPreferences",dict(provider="local",settings=cfg))
            self.assertEqual(provider()["probe"]["status"], "responded")
            self.assertEqual([r["method"] for r in server.requests], ["GET"])
            await self.key("local", KEY)
            self.assertNotIn("probe",provider())
            await self.key("local", "")
        await self.app.preference_command("testPreferences",dict(provider="local",settings=cfg))
        self.assertEqual(provider()["probe"]["status"], "failed")
        self.assertNotIn(KEY, str(self.sent))
        other=cfg|dict(baseURL="http://localhost:12433/v1")
        self.assertTrue((await self.save(local=other))["ok"])
        self.assertNotIn("probe",provider())
        self.assertNotIn("probe",self.app.preference_file.read_text())

    async def test_local_detection_and_key_split_across_events(self):
        ids=dict(data=[dict(id="modelA"),dict(id=KEY),dict(id="modelA")])
        async with FakeServer(raw_reply(200,json.dumps(ids).encode())) as server:
            await self.select("local")
            cfg=dict(enabled=True,baseURL=server.base,model="modelA",context=4096)
            self.assertTrue((await self.save(local=cfg))["ok"])
            await self.key("local",KEY)
            await self.app.command("testPreferences",dict(provider="local",settings=cfg,token="test-3"))
            await asyncio.gather(*list(self.app.background))
            packet=next(p for p in self.sent if p.get("operation")=="test")
            self.assertEqual((packet["token"], packet["models"]),("test-3",["modelA"]))
            self.assertEqual([r["method"] for r in server.requests],["GET"])
            self.assertEqual(server.requests[0]["headers"]["authorization"],"Bearer "+KEY)
        out=[]
        reader=local._Collector(out.append,KEY)
        for letter in "Echo "+KEY+"!":
            reader.feed(letter)
        self.assertEqual(reader.finish(),"Echo [已隐去]!")
        self.assertNotIn(KEY,str(self.sent)+"".join(x["text"] for x in out))

    async def test_per_member_model_without_a_global_default(self):
        a=self.app
        await self.select("local")
        await a.open(str(self.project))
        self.assertFalse(a.providers["local"]["available"])
        await a.edit(a.bees[1] | dict(model="member-model"))
        self.assertTrue(a.providers["local"]["available"])
        self.assertEqual(a.auto_issue(a.bees[1]), "")
        self.assertIn("模型 ID", a.auto_issue(a.bees[0]))
        self.assertEqual(a.preferences["local"]["model"], "")
        await a.remove(a.bees[1]["id"])
        self.assertFalse(a.providers["local"]["available"])

    async def test_full_loopback_supervisor_worker_wrap(self):
        plan=json.dumps(dict(intent="deliver",summary="give Worker the task",tasks=[
            dict(id="t1",member="Bee1",task="produce artifact",deliverable="draft and proof",after=[])]))
        async with FakeServer(answer(plan),answer("WORKER-PROOF"),answer("FINAL-OK")) as server:
            a=self.app
            await self.select("local")
            config=dict(enabled=True,baseURL=server.base,model="supervising-model",context=8192)
            self.assertTrue((await self.save(local=config,privateMode=True))["ok"])
            await a.open(str(self.project))
            boss,worker=a.bees[:2]
            await a.edit(worker|dict(model="performing-model"))
            with self.assertRaises(ValueError):
                await a.edit(worker | dict(write=True))
            ids=[boss["id"],worker["id"]]
            await a.submit("Supply one short line","flow",delegate=dict(
                leader=ids[0],members=ids,temporary=ids,privateMode=True,supervisorOnly=True,intent="deliver"))
            await asyncio.gather(*list(a.jobs))
            self.assertEqual([r["json"]["model"] for r in server.requests],
                             ["supervising-model","performing-model","supervising-model"])
            self.assertTrue(all(r["path"]=="/v1/chat/completions" and not r["json"].get("tools")
                                for r in server.requests))
            self.assertIn("WORKER-PROOF",str(server.requests[-1]["json"]))
            self.assertNotIn(a.root,str(server.requests))
            self.assertEqual([m["text"] for m in a.state["messages"] if m["to"]=="user"],["FINAL-OK"])
            self.assertFalse(a.temporary or a.adapters or any(b["session"] for b in a.bees))
            self.assertEqual(a.snapshot()["bees"][0]["usage"]["total"],30)
            self.assertEqual(a.snapshot()["bees"][1]["usage"]["total"],15)

