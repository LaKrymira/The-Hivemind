#!/usr/bin/env python3
"""Opt-in macOS release smoke test. Run only with trusted, extracted application bundles.

python3 -I -B Tests/check_release.py --old-app OLD.app --new-app NEW.app --latest 1.6.1
Add --offline to rehearse with a synthetic GitHub response. Live failures never fall back.
"""
import argparse
from contextlib import contextmanager
import http.client
import io
import json
import os
from pathlib import Path
import plistlib
import re
import runpy
import ssl
import sys
import tempfile
import threading
from types import SimpleNamespace


SCRIPT = Path(__file__).resolve()
ENDPOINT = "/repos/LaKrymira/The-Hivemind/releases/latest"


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def version(value):
    part = r"(?:0|[1-9][0-9]{0,5})"
    require(isinstance(value, str) and re.fullmatch(rf"{part}\.{part}\.{part}", value),
            "Expected a stable three-part version")
    return tuple(map(int, value.split(".")))


def bundle(path):
    contents = path.resolve(strict=True) / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    require(info.get("CFBundleIdentifier") == "local.swarmstudio.mac", f"Unexpected app at {path}")
    current = info["CFBundleShortVersionString"]
    version(current)
    entry = contents / "Resources" / "Engine" / "main.py"
    for file in (entry, entry.with_name("updates.py"), entry.with_name("studio.py")):
        require(file.is_file() and file.resolve().is_relative_to(contents), f"Missing bundled file {file}")
    return current, entry


def run_engine(entry, mode):
    """Child only. Keep the bundled parser and version logic, constrain its transport."""
    log = Path.cwd() / "requests"
    permit = threading.local()
    # The current desktop engine may use a credential-free loopback CONNECT
    # tunnel. Validate it independently against the OS setting. Older engines
    # and machines without this setting still have to use direct TLS.
    forwarder = None
    if sys.platform in ("darwin", "win32") and not any(k.lower().endswith("_proxy") for k in os.environ):
        from urllib.parse import urlsplit
        from urllib.request import getproxies, proxy_bypass
        parsed = urlsplit(getproxies().get("https", ""))
        if (parsed.scheme == "http" and parsed.hostname in ("localhost", "127.0.0.1", "::1")
                and parsed.port and parsed.username is None and parsed.password is None
                and parsed.path in ("", "/") and not parsed.query and not parsed.fragment
                and not proxy_bypass("api.github.com")):
            forwarder = parsed.hostname, parsed.port

    def audit(event, args):
        if event in ("subprocess.Popen", "os.system", "socket.bind", "socket.sendto") or (
                event in ("socket.getaddrinfo", "socket.connect") and not getattr(permit, "active", False)):
            with log.open("a", encoding="ascii") as stream:
                stream.write("blocked\n")
            raise PermissionError("Unexpected external activity")

    request = http.client.HTTPSConnection.request
    getresponse = http.client.HTTPSConnection.getresponse

    def checked_request(self, method, url, body=None, headers=None, *, encode_chunked=False):
        # No tokens, cookies, custom hosts, redirects, request bodies or extra requests.
        expected = {"Accept": "application/vnd.github+json", "Connection": "close",
                    "User-Agent": "The-Hivemind-Update-Check", "X-GitHub-Api-Version": "2026-03-10"}
        direct = not self._tunnel_host and (self.host, self.port) == ("api.github.com", 443)
        via_os = ((self.host, self.port) == forwarder and self._tunnel_host == "api.github.com"
                  and self._tunnel_port == 443 and
                  self._tunnel_headers in ({}, {"Host": "api.github.com:443"}))
        allowed = (mode != "blocked" and not log.exists() and (direct or via_os)
                   and method == "GET" and url == ENDPOINT and body is None
                   and headers == expected and not encode_chunked and self._context.check_hostname
                   and self._context.verify_mode == ssl.CERT_REQUIRED)
        with log.open("a", encoding="ascii") as stream:
            stream.write("GET\n" if allowed else "blocked\n")
        require(allowed, "Unexpected update request")
        if mode == "live":
            permit.active = True
            try:
                request(self, method, url, headers=headers)
            finally:
                permit.active = False

    def checked_response(self):
        if mode == "live":
            return getresponse(self)
        # A newer tag alone is insufficient. Every edition must have a matching
        # upload so a previously installed downloader can offer the correct ZIP.
        assets = [dict(name=f"The-Hivemind-{mode}-{edition}.zip", state="uploaded",
                       size=1024 + index, digest="sha256:" + hex(index)[2:] * 64)
                  for index, edition in enumerate(("win-x64", "macos-arm64", "win-x64-framework-dependent"), 1)]
        data = json.dumps(dict(tag_name="v" + mode, draft=False, prerelease=False, assets=assets)).encode()
        raw = (b"HTTP/1.1 200 OK\r\nETag: \"fixture\"\r\nContent-Length: " +
               str(len(data)).encode() + b"\r\n\r\n" + data)
        reply = http.client.HTTPResponse(SimpleNamespace(makefile=lambda *a: io.BytesIO(raw)))
        reply.begin()
        return reply

    sys.addaudithook(audit)
    http.client.HTTPSConnection.request = checked_request
    http.client.HTTPSConnection.getresponse = checked_response
    runpy.run_path(entry, run_name="__main__")


@contextmanager
def session(home, entry, mode="blocked"):
    # Reuse the stdio harness's clean HOME, credential-free environment and bounded shutdown.
    engine = runpy.run_path(str(SCRIPT.with_name("test_win_engine.py")))["engine"]
    launcher = home.parent / "launch.py"
    launcher.write_text(f"import runpy\nrunpy.run_path({str(SCRIPT)!r})['run_engine']({str(entry)!r}, {mode!r})\n",
                        encoding="utf8")
    log = home.parent / "profile" / "requests"
    log.unlink(missing_ok=True)
    overrides = {"HIVE_TEST_PYTHON": sys.executable, "HIVE_TEST_ENTRY": str(launcher)}
    previous = {name: os.environ.get(name) for name in overrides}
    try:
        os.environ.update(overrides)
        with engine(home) as client:
            yield client
        actual = log.read_text(encoding="ascii") if log.exists() else ""
        require(actual == ("" if mode == "blocked" else "GET\n"), "Unexpected network activity or request count")
        require(not any((home / "projects").iterdir()), "The test opened a workspace")
    except AssertionError as error:
        if log.exists() and "blocked" in log.read_text(encoding="ascii"):
            raise AssertionError(f"{error} (blocked unexpected transport or process activity)") from error
        raise
    finally:
        for name, value in previous.items():
            if value is None:
                os.environ.pop(name, None)
            else:
                os.environ[name] = value


def check(package, latest, expected, offline):
    current, entry = package
    modern = version(current) >= (1, 6, 0)

    def start(client, *, fresh=False):
        ready = {"appVersion": current}
        if modern:
            ready["updateForeground"] = not fresh
        client.send("ready", **ready)
        state = client.wait("state")
        require(not state["root"] and not state["relay"] and state["preferences"]["needsSetup"] is fresh,
                "Unexpected workspace, relay or setup state")
        if not fresh:
            require(state["preferences"]["sources"] == ["local"], "Isolated source did not persist")
        return state["appUpdate"]

    with tempfile.TemporaryDirectory(prefix="hivemind-release-") as directory:
        home = Path(directory).resolve() / "disposable"
        with session(home, entry, latest if offline else "live") as client:
            require(start(client, fresh=True)["status"] == "idle", "Checked before setup")
            client.send("setSources", sources=["local"])
            require(client.wait("sourcesResult")["ok"], "Could not select the isolated local source")
            if modern:
                client.send("activated", root="", wake=True)
                client.send("ready")  # A state response fences all preceding commands.
                require(client.wait("state")["appUpdate"]["status"] == "idle", "Checked in the background")
                client.send("updateForeground", active=True)
            require(client.wait("appUpdate")["appUpdate"]["status"] == "checking", "Missing automatic check")
            result = client.wait("appUpdate")["appUpdate"]
            print(f"{current}  latest={result['latest']}  {result['status']}  {result['detail']}".rstrip(), flush=True)
            require(result["current"] == current and result["latest"] == latest and result["automatic"]
                    and result["status"] == expected and result["available"] is (expected == "available")
                    and result["checkedAt"] > 0, f"Expected {expected} for {current} against {latest}")
            if modern and expected == "available":
                item = result.get("download", {})
                name = f"The-Hivemind-{latest}-macos-arm64.zip"
                require(item.get("status") == "ready" and item.get("name") == name
                        and item.get("edition") == "macos-arm64" and item.get("automatic") is False
                        and 0 < item.get("size", 0) <= 200 * 1024 * 1024
                        and re.fullmatch("[a-f0-9]{64}", item.get("sha256", "")),
                        "The old Mac engine did not select a verifiable Apple Silicon package")
                if offline:
                    require(item["size"] == 1026 and item["sha256"] == "2" * 64, "Wrong edition metadata")
                print(f"{current}  PASS  matched {name} with SHA-256 and size", flush=True)


        with session(home, entry) as client:
            require(start(client) == result, "Fresh cache did not survive restart")
            client.send("activated", root="", wake=True)
            client.send("ready")
            require(client.wait("state")["appUpdate"] == result, "Unexpected refresh within 24 hours")
            client.send("setAutoUpdate", enabled=False)
            disabled = result | {"automatic": False}
            require(client.wait("appUpdate")["appUpdate"] == disabled, "Could not turn automatic checks off")

        # Age only this disposable cache. A fresh cache alone cannot prove opt-out.
        file = home / "updates.json"
        cache = json.loads(file.read_text(encoding="utf8"))
        require(cache["automatic"] is False, "Automatic setting did not persist")
        disabled["checkedAt"] = result["checkedAt"] - 25 * 60 * 60 * 1000
        cache["checkedAt"] = cache["lastAttempt"] = disabled["checkedAt"]
        file.write_text(json.dumps(cache), encoding="utf8")
        with session(home, entry) as client:
            require(start(client) == disabled, "Disabled setting lost on restart")
            if modern:
                client.send("updateForeground", active=False)
                client.send("updateForeground", active=True)
            client.send("activated", root="", wake=True)
            client.send("ready")
            require(client.wait("state")["appUpdate"] == disabled, "Expired cache bypassed opt-out")
        print(f"{current}  PASS  restart cache, expired opt-out and no additional requests", flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--old-app", type=Path, required=True)
    parser.add_argument("--new-app", type=Path, required=True)
    parser.add_argument("--latest", required=True, help="Expected stable version, e.g. 1.6.1 or v1.6.1")
    parser.add_argument("--offline", action="store_true", help="Simulate GitHub without opening a connection")
    args = parser.parse_args()
    try:
        old, new = bundle(args.old_app), bundle(args.new_app)
        latest = args.latest.removeprefix("v")
        require(version(old[0]) < version(new[0]) == version(latest),
                f"Expected old < new == latest, got {old[0]}, {new[0]}, {latest}")
        print("OFFLINE simulation" if args.offline else f"LIVE anonymous GET https://api.github.com{ENDPOINT}",
              flush=True)
        check(old, latest, "available", args.offline)
        check(new, latest, "current", args.offline)
    except (AssertionError, OSError, ValueError, KeyError, plistlib.InvalidFileException) as error:
        parser.exit(1, f"Release check failed: {error}\n")


if __name__ == "__main__":
    main()
