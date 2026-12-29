"""Run the real connection check with offline providers for desktop_routes.js."""
import asyncio
from copy import deepcopy
import json
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import AsyncMock

from common import Store, preset
from studio import Studio


async def fixtures(directory):
    # Only the clients are simulated. Exercise the same state and connectionResult
    # pair as a real repair so the renderer cannot rely on invented report fields.
    ready = dict(available=True, detail="连接正常", actions=[], sessions=[], models=[dict(id="", label="默认模型")])
    providers = {name: SimpleNamespace(discover=AsyncMock(return_value=deepcopy(ready)))
                 for name in ("codex", "gravity", "cage")}
    providers["cage"].test_connection = AsyncMock(return_value=ready | dict(codeStatus="ready", codeLogin="signed_in"))
    providers["gravity"].probe_readonly = AsyncMock(return_value=dict(
        available=False, reason="isolated_login", detail="隔离环境未识别登录。",
        checks=[dict(label="本机 CLI", status="ok", detail="已登录。"),
                dict(label="隔离环境", status="fail", detail="未识别登录。")]))
    events, cases = [], []
    app = Studio(lambda event: events.append(deepcopy(event)), store=Store(directory), modules=providers)
    try:
        app.preferences.update(sources=list(providers), supervisorOnly=True, privateMode=False, cageDesktopAuto=False)
        app.state.update(path="/dev/null/蜂群工作间", bees=preset(True))
        app.fs_ok = True
        for name, provider in providers.items():
            app.providers[name] = await provider.discover(app.root)
        for name, write, helpers in (("desktop", False, 0), ("proposal", True, 0), ("helpers", False, 8)):
            app.bees[1]["write"] = write
            defaults = dict(mode="auto", intent="", teamwork="balanced", router=True, helperLimit=helpers, callLimit=11)
            app.save_project_dispatch(dict(projectDefault=True, dispatchScope=app.dispatch_scope(),
                                           leader=app.bees[0]["id"], members=[b["id"] for b in app.bees],
                                           dispatchDefaults=defaults))
            original = deepcopy(app.state)
            events.clear()
            await app.command("testConnections", dict(root=app.root, token=name, repair=True))
            await asyncio.wait_for(app.connection_job, 5)
            state, result = events[-2:]
            assert app.state == original and state["type"] == "state"
            assert result["type"] == "connectionResult" and result["done"] and result["token"] == name
            room = state | dict(theme="dark", recent=[], pinned=False, relay=True)
            cases.append(dict(name=name, room=room, result=result))
        return cases[0]["room"] | dict(routeFixtures=cases)
    finally:
        app.state["path"] = ""
        await app.close()


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as directory:
        json.dump(asyncio.run(fixtures(directory)), sys.stdout, ensure_ascii=False)
