"""Exercise a trusted old, unpacked client against a candidate ZIP on its own OS.

Run with python -I -B. No accounts, active profiles, network or extraction are used.
The live release test in check_release.py separately exercises real GitHub metadata.
"""
import argparse
import asyncio
import hashlib
import http.client
from io import BytesIO
import json
from pathlib import Path
import sys
import tempfile
from types import SimpleNamespace
from unittest.mock import patch


def require(ok, detail):
    if not ok:
        raise AssertionError(detail)


def response(data):
    raw = json.dumps(data).encode()
    body = b"HTTP/1.1 200 OK\r\nContent-Length: %d\r\n\r\n" % len(raw) + raw
    reply = http.client.HTTPResponse(SimpleNamespace(makefile=lambda *args: BytesIO(body)))
    reply.begin()
    return reply


async def check(engine, current, new, edition, archive):
    require(archive.name == f"The-Hivemind-{new}-{edition}.zip", "Wrong archive for this edition")
    require((engine / "updates.py").is_file(), "Expected a trusted unpacked engine")
    sys.path.insert(0, str(engine))
    import updates
    require(Path(updates.__file__).resolve().parent == engine, "Wrong client in test")
    require(updates.normalized(current) == current and updates.normalized(new) == new
            and updates.compare(current, new) == "available", "Expected two stable versions in ascending order")
    with archive.open("rb") as stream:
        digest = hashlib.file_digest(stream, "sha256").hexdigest()
    size = archive.stat().st_size
    editions = ("macos-arm64", "win-x64", "win-x64-framework-dependent")
    assets = [dict(name=f"The-Hivemind-{new}-{e}.zip", state="uploaded",
                   size=size if e == edition else 64, digest="sha256:" + (digest if e == edition else "a"*64))
              for e in editions]
    data = dict(tag_name="v"+new, draft=False, prerelease=False, assets=assets)
    events = []
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp).resolve()
        with patch.object(http.client.HTTPSConnection, "request") as requests, \
             patch.object(http.client.HTTPSConnection, "getresponse", return_value=response(data)):
            app = updates.ReleaseUpdates(directory, events.append, updates.read_github)
            try:
                require(app.start(current), "Old client did not initialize")
                app.request()
                require(app.task is not None, "No automatic update check")
                await asyncio.wait_for(app.task, 15)
                requests.assert_called_once()
                require(requests.call_args.args[:2] == ("GET", "/repos/LaKrymira/The-Hivemind/releases/latest"),
                        "Unexpected request")
                result = app.public
                require(result["automatic"] and result["available"] and result["latest"] == new and
                        result["status"] == "available" and events[-1] == result, "Missing update notification")
                if tuple(map(int, current.split("."))) >= (1, 6, 0):
                    import packages
                    item = result["download"]
                    require(item["status"] == "ready" and item["edition"] == edition and
                            item["name"] == archive.name and item["size"] == size and item["sha256"] == digest,
                            "Old client did not select the correct asset")
                    require(packages.verified(app.packages.asset, archive.parent),
                            "Old client rejected the new ZIP")
                app.request()
                require(app.task is None and requests.call_count == 1, "Fresh cache did not suppress a repeat check")
            finally:
                await app.close()
    print(f"PASS {current} -> {new}, {edition}, automatic detection, cache" +
          (", ZIP selection and verification" if "download" in result else ", release link only"))


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--engine", type=Path, required=True)
    parser.add_argument("--current", required=True)
    parser.add_argument("--latest", required=True)
    parser.add_argument("--edition", required=True, choices=("macos-arm64","win-x64","win-x64-framework-dependent"))
    parser.add_argument("--archive", type=Path, required=True)
    args = parser.parse_args()
    asyncio.run(check(args.engine.resolve(strict=True), args.current, args.latest,
                      args.edition, args.archive.resolve(strict=True)))
