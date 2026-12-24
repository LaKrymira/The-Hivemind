"""One explicitly opted-in model call, never run by verify.sh or unittest discovery."""
import argparse
import asyncio
import importlib
import os
from pathlib import Path
import tempfile

from usage import merge

PROMPT = "Do not read files or call tools. Reply with exactly SWARM_PONG_47."


async def check_provider(kind, folder, ephemeral=False):
    workspace = str(Path(folder).resolve(strict=True))
    if not Path(workspace).is_dir() or any(Path(workspace).iterdir()):
        raise SystemExit("Choose a dedicated empty directory.")
    mod = importlib.import_module("adapters." + kind)
    listing = await mod.discover(workspace)
    if not listing["available"]:
        raise SystemExit("Unavailable: " + listing["detail"])
    events = set()
    spec = dict(id="smoke",name="Bee1",model="flash" if kind=="gravity" else "",
                role="review",write=False,session="")
    if ephemeral:
        if kind == "gravity":
            raise SystemExit("This adapter only supports continuing a bound conversation.")
        spec.update(ephemeral=True, attached=False, managed=True, noFork=True)
    def emit(event):
        events.add(event["type"])
        if event["type"] == "usage":
            merge(spec,event,"smoke")
    client=mod.Adapter(workspace, spec, emit)
    try:
        if kind=="cage":
            await mod.refresh(workspace)
        result=await asyncio.wait_for(client.run(PROMPT), timeout=110)
        matched = result.strip()=="SWARM_PONG_47"
        print(kind, "reply matched",matched,"events",sorted(events))
        if spec.get("usage"):
            print({k:spec["usage"].get(k) for k in ("model","input","output","total","context","window")})
        if not matched or ("session" in events) == ephemeral:
            raise SystemExit("Did not receive a matching completed turn.")
        if ephemeral:
            assert not any(Path(workspace).iterdir())
            after = await mod.discover(workspace)
            assert after["available"] and not after.get("sessions") and not listing.get("sessions")
            print(kind, "ephemeral no new sessions, empty workspace")
    finally:
        await client.close()


if __name__ == "__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("kind",choices=("codex","cage","gravity"))
    parser.add_argument("--confirm-paid",action="store_true",required=True)
    parser.add_argument("--ephemeral",action="store_true")
    args=parser.parse_args()
    with tempfile.TemporaryDirectory(prefix="swarm-test-data-") as scratch:
        os.environ["SWARM_STUDIO_HOME"]=scratch
        if args.kind=="gravity":
            exact=os.environ.get("SWARM_TEST_FOLDER")
            if not exact:
                raise SystemExit("Set SWARM_TEST_FOLDER to an empty, already-bound test directory.")
            asyncio.run(check_provider(args.kind,exact,args.ephemeral))
        else:
            parent = os.environ.get("SWARM_TEST_PARENT") or None
            if args.kind=="cage" and not parent:
                raise SystemExit("Set SWARM_TEST_PARENT to an existing shared test folder.")
            with tempfile.TemporaryDirectory(prefix="swarm-handshake-",dir=parent) as tmp:
                asyncio.run(check_provider(args.kind,tmp,args.ephemeral))

