"""No model/network I/O. Push committed status, metering-only updates and invalidation."""
import asyncio
import json
import os
from pathlib import Path
import select
import sqlite3
import tempfile
import time
from types import SimpleNamespace
import unittest
from unittest.mock import patch, AsyncMock
from uuid import uuid4

from adapters import cage, codex, gravity, status_watch
from adapters.counter_samples import codex_sample
from adapters.gravity_events import transcript
from adapters.gravity_sidecar import Paths
from common import Store, stamp
from studio import Studio
from usage import combined, merge


def line(row):
    return json.dumps(row, separators=(",", ":"))+"\n"


def usage_line(total, context):
    return line(dict(timestamp="2026-01-02T01:02:03.000Z",ordinal=4,type="event_msg",
                 payload=dict(type="token_count", info=dict(total_token_usage=dict(total_tokens=total),
                 last_token_usage=dict(total_tokens=context), model_context_window=500))))


class UsageTests(unittest.TestCase):
    def test_context_age_window_model_and_temporary_reset(self):
        b = {}
        merge(b, dict(model="A",total=4000,context=3100,window=4000), "one", sampled=10)
        merge(b, dict(total=4000), "one", sampled=12)
        self.assertEqual(b["usage"]["contextAt"],10)
        merge(b, dict(model="B",context=7000), "two", sampled=14)
        self.assertNotIn("window", b["usage"])
        merge(b, dict(model="B",context=7100,window=8200), "two", sampled=15)
        merge(b, dict(model="C"), "three", sampled=16)
        self.assertTrue({"context","window","contextAt"}.isdisjoint(b["usage"]))
        merge(b, dict(model="C",scope="turn",context=3100,window=4000,total=60), "four", sampled=17)
        merge(b, dict(scope="turn",total=120), "five", sampled=19)
        self.assertTrue({"context","window","contextAt"}.isdisjoint(b["usage"]))
        self.assertEqual(b["usage"]["total"],4180)
        merge(b, dict(scope="turn",total=150,context=300), "five", sampled=20)
        u = combined(dict(at=1,total=70,context=77,window=200),b["usage"])
        self.assertEqual((u["context"],u["contextAt"],u["total"]), (300,20,4280))
        self.assertNotIn("window",u)

    def test_no_context_from_old_sample_foreign_log_symlink_or_total(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            tid = str(uuid4())
            file = root / "sessions" / f"rollout-time-{tid}.jsonl"
            file.parent.mkdir()
            file.write_text(usage_line(75,25))
            row=dict(tokens_used=75,rollout_path=str(file),updated_at_ms=1)
            self.assertEqual(codex_sample(root,tid,row)["context"],25)
            self.assertNotIn("context",codex_sample(root,tid,row|dict(tokens_used=76)))
            self.assertIsNone(codex_sample(root,tid,row|dict(tokens_used=76,updated_at_ms="invalid")))
            self.assertNotIn("context",codex_sample(root,str(uuid4()),row))
            foreign = file.rename(root/file.name)
            self.assertNotIn("context",codex_sample(root,tid,row|dict(rollout_path=str(foreign))))
            file.symlink_to(foreign)
            self.assertEqual(codex_sample(root,tid,row),dict(type="counters",total=75,sampleAt=1))


@unittest.skipUnless(hasattr(select,"kqueue"),"macOS vnode events")
class CounterEvents(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory(dir="/tmp"))).resolve()
        self.project = self.home/"scope"
        self.project.mkdir()
        self.cid=str(uuid4())
        self.queue=asyncio.Queue()
        self.enterContext(patch.dict(os.environ, CODEX_HOME=str(self.home)))
        self.enterContext(patch.object(asyncio,"create_subprocess_exec",side_effect=AssertionError("client started")))

    def database(self,path,sql):
        path.parent.mkdir(parents=True,exist_ok=True)
        db=sqlite3.connect(path,isolation_level=None)
        self.addCleanup(db.close)
        db.execute("PRAGMA journal_mode=WAL").fetchall()
        db.executescript(sql)
        return db

    async def wait(self):
        result=await asyncio.wait_for(self.queue.get(),3)
        self.assertNotIn("PRIVATE",str(result))
        return result

    def start(self,provider):
        task=asyncio.create_task(provider.watch_metrics(str(self.project),self.cid,self.queue.put_nowait))
        async def cleanup():
            task.cancel()
            await asyncio.wait_for(asyncio.gather(task,return_exceptions=True),3)
            self.assertFalse(status_watch._groups)
        self.addAsyncCleanup(cleanup)

    async def test_codex_token_change_during_running_and_revocation(self):
        state=self.database(self.home/"state_5.sqlite",
                      "CREATE TABLE threads(id,cwd,archived,history_mode,tokens_used,rollout_path,updated_at_ms);")
        history=self.database(self.home/"thread_history_1.sqlite",
                              "CREATE TABLE thread_turns(thread_id,status,rollout_ordinal);")
        f=self.home/"sessions"/f"rollout-fixture-{self.cid}.jsonl"
        f.parent.mkdir()
        f.write_text(line({"type":"user_message","payload":"PRIVATE"})+usage_line(120,70))
        state.execute("INSERT INTO threads VALUES(?,?,0,'paginated',120,?,1)",(self.cid,str(self.project),str(f)))
        history.execute("INSERT INTO thread_turns VALUES(?,'inProgress',1)",(self.cid,))
        self.start(codex)
        self.assertEqual(await self.wait(),dict(type="remote",status="running"))
        self.assertEqual((await self.wait())["context"],70)
        with f.open("a") as log:
            log.write(usage_line(230,110))
        state.execute("UPDATE threads SET tokens_used=230")
        self.assertEqual(await self.wait(),dict(type="counters",context=110,window=500,total=230,
                                               sampleAt=1767315723000))
        state.execute("UPDATE threads SET archived=1")
        self.assertEqual(await self.wait(),dict(type="remote",status="unknown"))
        state.execute("UPDATE threads SET tokens_used=995")
        await asyncio.sleep(.14)
        self.assertTrue(self.queue.empty())

    async def test_gravity_late_log_without_index_change_then_workspace_moved(self):
        paths=Paths(self.home)
        self.enterContext(patch.object(gravity,"Paths",return_value=paths))
        db=self.database(paths.db,"CREATE TABLE conversation_summaries(conversation_id,project_id,workspace_uris,"
                                "status,killed,not_fully_idle,step_count,last_modified_time);")
        db.execute("INSERT INTO conversation_summaries VALUES(?,?,?,'RUNNING',0,0,3,?)",
                  (self.cid,str(uuid4()),json.dumps([self.project.as_uri()]),"2026-01-02T01:02:03Z"))
        f=transcript(paths,self.cid)
        f.parent.mkdir(parents=True)
        f.write_text(line(dict(type="USER_INPUT",content="PRIVATE")))
        self.start(gravity)
        self.assertEqual(await self.wait(),dict(type="remote",status="running"))
        for n in (1,2):
            with f.open("a") as log:
                log.write(line(dict(step_index=n,type="PLANNER_RESPONSE",status="DONE",input_tokens=n*10,
                        output_tokens=2,cache_read_tokens=3,max_context_tokens=100,
                        content="PRIVATE",thinking="PRIVATE")))
            event=await self.wait()
            self.assertEqual((event["total"],event["context"],event["window"]),((15,15,100),(40,25,100))[n-1])
        db.execute("UPDATE conversation_summaries SET workspace_uris=?",(json.dumps([self.home.as_uri()]),))
        self.assertEqual(await self.wait(),dict(type="remote",status="unknown"))
        f.write_text(usage_line(999,500))
        await asyncio.sleep(.17)
        self.assertTrue(self.queue.empty())


class LiveStudio(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        base=Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.root=str(base/"project")
        Path(self.root).mkdir()
        self.modules={n:SimpleNamespace(discover=AsyncMock(return_value=dict(
            available=True,actions=[],sessions=[],models=[]))) for n in ("codex","gravity","cage")}
        self.app=Studio(lambda _:None, Store(base/"state"), self.modules)
        self.app.preferences["supervisorOnly"] = False  # exercise opt-in direct member conversations
        self.addAsyncCleanup(self.app.close)
        self.app.state["path"]=self.root

    async def test_desktop_and_code_are_independent_and_foreground_rechecks(self):
        deliveries=[]
        watcher=SimpleNamespace(refresh=lambda:deliveries.append("refresh"),aclose=AsyncMock())
        self.modules["cage"].watch_presence=lambda emit:deliveries.append(emit) or watcher
        await self.app.discover()
        emit=deliveries[0]
        emit("asleep")
        self.assertEqual(self.app.snapshot()["cageDesktop"],"asleep")
        self.assertTrue(self.app.snapshot()["providers"]["cage"]["available"])
        await self.app.command("activated",dict(root=self.root))
        self.assertEqual(deliveries[1:],["refresh"])
        emit("awake")
        self.assertEqual(self.app.snapshot()["cageDesktop"],"awake")
        emit("unknown")
        self.assertEqual(self.app.snapshot()["cageDesktop"],"unknown")
        self.assertEqual(self.app.state["messages"],[])
        await self.app.close()
        watcher.aclose.assert_awaited_once()

    async def test_only_counters_pass_and_active_context_expires_on_sleep(self):
        b=self.app.bees[0]
        b.update(session="bound")
        started=asyncio.Event()
        emitters=[]
        async def watch(root,sid,emit):
            emitters.append(emit)
            started.set()
            await asyncio.Event().wait()
        self.modules["codex"].watch_metrics=watch
        self.app.track(b)
        await asyncio.wait_for(started.wait(),2)
        emit=emitters[0]
        emit(dict(type="remote",status="running",text="PRIVATE"))
        sample=dict(type="counters",total=120,context=90,window=120,sampleAt=stamp(),text="PRIVATE",
                    input=True,limits=[dict(name="FAKE",percent=90)],model="PRIVATE")
        emit(sample)
        emit(dict(type="incoming",text="PRIVATE"))
        emit(dict(type="counters",total=200,sampleAt=1))
        visible=self.app.snapshot()["bees"][0]
        self.assertTrue(visible["contextLive"])
        self.assertEqual(visible["usage"]["total"],120)
        self.assertNotIn("input",visible["usage"])
        self.assertNotIn("PRIVATE",str(self.app.snapshot()))
        self.assertFalse(self.app.state["reports"] or self.app.state["messages"])
        emit(dict(type="remote",status="idle"))
        self.assertFalse(self.app.snapshot()["bees"][0]["contextLive"])
        await self.app.release(b["id"])
        emit(sample|dict(total=400,sampleAt=stamp()))
        self.assertEqual(b["usage"]["total"],120)

    async def test_temporary_task_keeps_own_context_during_passive_client_activity(self):
        b=self.app.bees[0]
        ident, now=b["id"],stamp()
        self.app.live(ident).update(turn="active",status="running",start=now-30)
        self.app.temporary[ident]=object()
        try:
            self.app.counters(ident,dict(total=40,context=30,sampleAt=now))
            self.assertFalse(self.app.snapshot()["bees"][0]["contextLive"])
            self.app.event(ident,dict(type="usage",context=12,window=80,total=16),temporary=True)
            self.app.counters(ident,dict(total=90,context=70,sampleAt=stamp()+10))
            visible=self.app.snapshot()["bees"][0]
            self.assertTrue(visible["contextLive"])
            self.assertEqual(visible["usage"]["context"],12)
            self.assertEqual(visible["usage"]["total"],106)
        finally:
            self.app.temporary.clear()

    async def test_late_window_enriches_only_exact_sample(self):
        b=self.app.bees[0]
        b["usage"]=dict(context=10,total=20,contextAt=70,at=89)
        for timepoint,ctx in ((69,10),(70,8)):
            self.app.counters(b["id"],dict(context=ctx,window=100,sampleAt=timepoint))
            self.assertNotIn("window",b["usage"])
        self.app.counters(b["id"],dict(context=10,window=100,sampleAt=70))
        self.assertEqual(b["usage"],dict(context=10,total=20,contextAt=70,at=89,window=100))

    async def test_background_cage_check_keeps_models(self):
        m=self.modules["cage"]
        m.discover.return_value.update(models=["selected"],modelNote="available")
        m.check_connection=AsyncMock(return_value=dict(available=True,models=[],bridge="loaded"))
        await self.app.discover("cage")
        await self.app.discover("cage",automatic=True)
        data=self.app.snapshot()["providers"]["cage"]
        self.assertEqual((data["bridge"],data["models"],data["modelNote"]),("loaded",["selected"],"available"))
        m.check_connection.assert_awaited_once_with(self.root)
        m.discover.assert_awaited_once_with(self.root)

    async def test_automatic_quota_is_scoped_off_the_critical_path_and_does_not_loop(self):
        m=self.modules["cage"]
        m.discover.return_value.update(actions=[dict(id="refresh_limits")])
        read=asyncio.Future()
        async def refresh():
            return await read
        m.refresh_usage=AsyncMock(side_effect=refresh)
        await self.app.discover()
        self.assertTrue(self.app.providers["cage"]["quotaLoading"])
        self.app.refresh_cage_quota()
        await self.app.command("activated",dict(root=self.root))
        when=stamp()-4000
        read.set_result(dict(limitAt=when,limits=[dict(name="5h",percent=28)]))
        await self.app.cage_meter
        data=self.app.snapshot()["providers"]["cage"]
        self.assertEqual(data["limitUntil"],when+900_000)
        self.assertFalse(data.get("quotaLoading"))
        self.app.refresh_cage_quota()
        m.refresh_usage.assert_awaited_once()
        self.assertFalse(self.app.jobs or self.app.state["messages"])


class CageQuota(unittest.IsolatedAsyncioTestCase):
    async def test_only_default_meter_no_job_interruption_and_no_account_selection(self):
        now=int(time.time())
        account=dict(id="id",enabled=True,status="ready",quota=dict(
                five_hour=dict(used_percentage=14,observed_at=now-30,resets_at=now+1000)))
        valid=dict(default_account="id",accounts=[account])
        expired=dict(default_account="id",accounts=[account|{"quota":{}}])
        ready=dict(vm_running=True,ready=True,network_open=True)
        with patch.object(cage,"_agent",side_effect=[ready,valid]) as cmd:
            self.assertEqual((await cage.refresh_usage())["limitAt"],(now-30)*1000)
            self.assertEqual(cmd.await_count,2)
        with patch.object(cage,"_agent",side_effect=[ready|dict(job=dict(running=True)),expired]) as cmd:
            with self.assertRaises(cage.CageError):
                await cage.refresh_usage()
            self.assertEqual(cmd.await_count,2)
        with patch.object(cage,"_agent",side_effect=[ready,expired,valid]) as cmd:
            report=await cage.refresh_usage()
            cmd.assert_awaited_with("claude-accounts.change",{"action":"refresh","id":"id"})
            self.assertEqual(report["limits"][0]["percent"],14)
            self.assertNotIn("id",report)

