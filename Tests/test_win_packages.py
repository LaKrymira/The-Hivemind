"""Synthetic releases, in-memory HTTP replies and a disposable download location only."""
from concurrent.futures import ThreadPoolExecutor
import hashlib
import http.client
import io
import os
from pathlib import Path
import ssl
import stat
import sys
import tempfile
import threading
from types import SimpleNamespace
import unittest
from unittest.mock import Mock, patch
import zipfile

ENGINE = Path(__file__).resolve().parents[1] / "Engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

import packages
from packages import download, PackageError, select_asset, verified
import winpaths


VERSION = "1.6.0"
EDITION = "macos-arm64"
NAME = f"The-Hivemind-{VERSION}-{EDITION}.zip"
MARKER = "synthetic-sensitive-value"
HOST = "release-assets.githubusercontent.com"
BASE = f"/LaKrymira/The-Hivemind/releases/download/v{VERSION}/{NAME}"


def archive(name="The Hivemind.app/Contents/Info.plist", data=b"synthetic package", *, stored=False):
    target = io.BytesIO()
    with zipfile.ZipFile(target, "w", zipfile.ZIP_STORED if stored else zipfile.ZIP_DEFLATED) as z:
        z.writestr(name, data)
    return target.getvalue()


GOOD = archive()


def asset(data=GOOD, name=NAME):
    return dict(name=name, size=len(data), sha256=hashlib.sha256(data).hexdigest())


def release(name=NAME):
    row = dict(name=name, state="uploaded", size=len(GOOD), digest="sha256:" + asset()["sha256"].upper(),
               browser_download_url="https://invalid.example/" + MARKER, url=MARKER)
    return dict(tag_name="v" + VERSION, draft=False, prerelease=False, assets=[row], html_url=MARKER)


def reply(data=GOOD, *, status=200, headers=None, chunked=False, length=True):
    headers = dict(headers or {})
    if chunked:
        headers["Transfer-Encoding"] = "chunked"
        data = ("%x\r\n" % len(data)).encode() + data + b"\r\n0\r\n\r\n"
    elif length:
        headers.setdefault("Content-Length", str(len(data)))
    head = f"HTTP/1.1 {status} Result\r\n" + "".join(f"{k}: {v}\r\n" for k, v in headers.items())
    raw = (head + "\r\n").encode() + data
    response = http.client.HTTPResponse(SimpleNamespace(makefile=lambda *a: io.BytesIO(raw)))
    response.begin()
    return response


class Select(unittest.TestCase):
    def test_exact_platform_and_only_public_asset_fields(self):
        for edition in ("macos-arm64", "win-x64", "win-x64-framework-dependent"):
            name = f"The-Hivemind-{VERSION}-{edition}.zip"
            data = release(name)
            data["assets"].insert(0, {"name": name + ".sha256"})
            self.assertEqual(select_asset(data, VERSION, edition), asset(name=name))
        self.assertIsNone(select_asset(release(), VERSION, "win-x64"))

    def test_rejects_drafts_malformed_or_ambiguous_uploads_and_injection(self):
        good = release()
        for bad in (None, {}, [], good | {"draft": 0}, good | {"prerelease": 0}, good | {"draft": True},
                    good | {"prerelease": True}, good | {"tag_name": VERSION}, good | {"tag_name": "v1.6.1"},
                    good | {"assets": {}}, good | {"assets": good["assets"] * 2}):
            self.assertIsNone(select_asset(bad, VERSION, EDITION))
        for version in ("v1.6.0", "1.6.0\n", "1.6.0-rc", "1.06.0", "a/../../1.0", "1.６.0", None):
            self.assertIsNone(select_asset(good, version, EDITION))
        for edition in ("macos", "../../win-x64", "win-x64.exe", None, []):
            self.assertIsNone(select_asset(good, VERSION, edition))
        for field, values in (("size", [0, -1, 200 * 1024**2 + 1, True, 2.0, "42", None]),
                              ("state", ["pending", "deleted", True, None]),
                              ("name", [NAME + ".exe", "../" + NAME, NAME.upper(), None]),
                              ("digest", ["sha256:" + "0" * 63, "sha256:" + "g" * 64, "sha1:" + "0" * 64,
                                          "sha256:" + "0" * 64 + "\n", None, 12])):
            for value in values:
                record = release()
                record["assets"][0][field] = value
                self.assertIsNone(select_asset(record, VERSION, EDITION), (field, value))
        for size in (1, 200 * 1024**2):
            record = release()
            record["assets"][0]["size"] = size
            self.assertEqual(select_asset(record, VERSION, EDITION)["size"], size)


class Transfer(unittest.TestCase):
    def setUp(self):
        self.home = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.folder = self.home / "安装包"
        self.path = self.folder / NAME
        self.cancel = threading.Event()
        self.progress = []
        self.connect = self.enterContext(patch.object(http.client, "HTTPSConnection",
                                                      side_effect=AssertionError("offline only")))
        self.enterContext(patch.object(packages, "verified_context",
                                       return_value=ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)))

    def serve(self, *responses):
        clients = []
        for response in responses:
            self.addCleanup(response.close)
            client = Mock()
            client.getresponse.return_value = response
            clients.append(client)
        self.connect.reset_mock()
        self.connect.side_effect = clients
        return clients

    def fetch(self, item=None, progress=None):
        return download(asset() if item is None else item, self.folder, self.cancel,
                        self.progress.append if progress is None else progress)

    def fails(self, item=None, *, progress=None, kind=None):
        with self.assertRaises(PackageError) as caught:
            self.fetch(item, progress)
        self.assertNotIn(MARKER, str(caught.exception))
        self.assertNotIn(str(self.home), str(caught.exception))
        if kind:
            self.assertEqual(caught.exception.kind, kind)
        self.assertFalse(packages._ACTIVE)
        if self.folder.exists() and not self.folder.is_symlink():
            self.assertEqual(list(self.folder.glob("*.part")), [])

    def test_signed_redirect_exact_hosts_and_no_credentials_or_api_urls(self):
        for host in (HOST, "objects.githubusercontent.com"):
            with self.subTest(host=host):
                resource = "/github-production-release-asset/42/item?sig=" + MARKER + "%2F&se=42"
                clients = self.serve(reply(b"", status=302, headers={"Location": "https://" + host + resource}),
                                     reply(chunked=True))
                with patch.dict(os.environ, {"HTTPS_PROXY": MARKER, "GH_TOKEN": MARKER, "GITHUB_TOKEN": MARKER}):
                    path = self.fetch(select_asset(release(), VERSION, EDITION))
                self.assertEqual(path, self.path)
                self.assertEqual(path.read_bytes(), GOOD)
                self.assertEqual(list(self.folder.iterdir()), [path])
                self.assertEqual(self.connect.call_count, 2)
                for index, (domain, target) in enumerate((("github.com", BASE), (host, resource))):
                    request = self.connect.call_args_list[index]
                    self.assertEqual(request.args, (domain,))
                    self.assertLessEqual(request.kwargs["timeout"], 10)
                    self.assertEqual(request.kwargs["context"].verify_mode, ssl.CERT_REQUIRED)
                    self.assertTrue(request.kwargs["context"].check_hostname)
                    client = clients[index]
                    self.assertEqual(client.request.call_args.args, ("GET", target))
                    headers = client.request.call_args.kwargs["headers"]
                    self.assertEqual(set(headers), {"Accept", "Accept-Encoding", "User-Agent", "Connection"})
                    self.assertNotIn(MARKER, repr(headers))
                    client.close.assert_called_once_with()
                path.unlink()

    def test_fresh_download_then_verified_reuse_no_network_and_tamper_detection(self):
        self.assertFalse(verified(asset(), self.folder))
        self.assertFalse(self.folder.exists())
        data = archive(data=b"q" * 350_000, stored=True)
        item = asset(data)
        self.serve(reply(data))
        path = self.fetch(item)
        self.assertGreater(len(self.progress), 1)
        self.assertEqual(self.progress, sorted(set(self.progress)))
        self.assertEqual(self.progress[-1], len(data))
        self.assertTrue(verified(item, self.folder))
        if os.name != "nt":
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)
            self.assertEqual(stat.S_IMODE(self.folder.stat().st_mode), 0o700)
        self.assertEqual(self.fetch(item), path)
        self.assertEqual(self.connect.call_count, 1)
        path.write_bytes(b"X" + data[1:])
        self.assertFalse(verified(item, self.folder))
        self.fails(item, kind="existing")
        self.assertEqual(path.read_bytes(), b"X" + data[1:])
        self.assertEqual(self.connect.call_count, 1)

    def test_download_revalidates_input_before_creating_any_path(self):
        for bad in ({}, [], asset() | {"url": MARKER}, asset() | {"sha256": "g"*64},
                    asset() | {"size": True}, asset() | {"size": 200 * 1024**2 + 1}):
            self.fails(bad, kind="asset")
            self.assertFalse(verified(bad, self.folder))
        for name in ("../" + NAME, "/x.zip", "C:/a.zip", NAME + ":stream", NAME + "\n", NAME + ".exe",
                     "The-Hivemind-1.6.0-windows.zip", NAME.replace("1.6.0", "1.6.0?url=" + MARKER)):
            self.fails(asset(name=name), kind="asset")
        self.assertFalse(self.folder.exists())
        self.connect.assert_not_called()

    def test_untrusted_redirects_and_redirect_chains_stop_before_next_host(self):
        for location in ("http://" + HOST + "/a", "//" + HOST + "/a", "/a", "https://evil.invalid/a",
                         f"https://{HOST}.evil.invalid/a", f"https://{HOST}@evil.invalid/a",
                         f"https://{MARKER}@{HOST}/a", f"https://{HOST}:443/a", f"https://{HOST}/a#fragment",
                         f"https://{HOST}/../x", f"https://{HOST}//nested", f"https://{HOST}/a\\b",
                         f"https://{HOST}/a b", f"https://{HOST}/" + "x"*8192):
            self.serve(reply(b"", status=302, headers={"Location": location}))
            self.fails(kind="redirect")
            self.assertEqual(self.connect.call_count, 1)
        self.serve(*(reply(b"", status=307, headers={"Location": f"https://{HOST}/download"}) for _ in range(2)))
        self.fails(kind="redirect")
        self.assertEqual(self.connect.call_count, 2)
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_rejects_bad_status_framing_size_and_hash_without_exposing_signatures(self):
        for response in (reply(status=404), reply(status=206), reply(status=503),
                         reply(headers={"Content-Encoding": "gzip"}),
                         reply(headers={"Content-Range": "bytes 0-1/2"}),
                         reply(headers={"Content-Length": "90"}), reply(headers={"Content-Length": "bad"}),
                         reply(headers={"Content-Length": str(len(GOOD))}, chunked=True),
                         reply(GOOD[:-1], length=False), reply(GOOD + b"x", chunked=True),
                         reply(b"z" * len(GOOD))):
            client, = self.serve(response)
            self.fails()
            client.close.assert_called_once_with()
            self.assertFalse(self.path.exists())
        for exc in (ssl.SSLError(MARKER), TimeoutError(MARKER), OSError(MARKER)):
            self.connect.side_effect = exc
            self.fails()
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_timeout_restarts_at_the_exact_missing_suffix_and_rechecks_the_complete_file(self):
        for split in (1, len(GOOD) // 2, len(GOOD) - 1):
            start = reply()
            start.read1 = Mock(side_effect=[GOOD[:split], TimeoutError()])
            part = reply(GOOD[split:], status=206, headers={
                "Content-Range": f"bytes {split}-{len(GOOD)-1}/{len(GOOD)}"})
            _, client = self.serve(start, part)
            self.assertEqual(self.fetch().read_bytes(), GOOD)
            self.assertEqual(client.request.call_args.kwargs["headers"]["Range"], f"bytes={split}-")
            self.assertTrue(verified(asset(), self.folder))
            self.path.unlink()

    def test_stalled_download_never_joins_a_mismatched_range_or_unverified_part(self):
        size = len(GOOD)
        for bad in (reply(GOOD), reply(GOOD[1:], status=206),
                    reply(GOOD[1:], status=206, headers={"Content-Range": f"bytes 0-{size-1}/{size}"}),
                    reply(b"z"*(size-1), status=206, headers={"Content-Range": f"bytes 1-{size-1}/{size}"})):
            first = reply()
            first.read1 = Mock(side_effect=[GOOD[:1], ConnectionResetError()])
            self.serve(first, bad)
            self.fails()
            self.assertEqual(list(self.folder.iterdir()), [])
        self.connect.reset_mock()
        self.connect.side_effect = TimeoutError()
        self.fails(kind="network")
        self.assertEqual(self.connect.call_count, 2)

    def test_even_matching_sha_does_not_admit_a_malformed_or_unsafe_zip(self):
        stored = archive(data=b"content", stored=True)
        # ZipInfo normalises the OS path separator on write. Set the bytes
        # in both headers after writing, so the invalid case survives Windows.
        backslash = archive("dir/f").replace(b"dir/f", b"dir\\f")
        self.assertEqual(backslash.count(b"dir\\f"), 2)
        cases = {"truncated": b"PK\x03\x04bad", "end record": GOOD[:-5],
                 "checksum": stored.replace(b"content", b"corrupt"),
                 "parent": archive("../unsafe"), "absolute": archive("/outside"),
                 "drive": archive("C:/outside"), "backslash": backslash, "empty": archive(data=b"")}
        for case, data in cases.items():
            with self.subTest(case=case):
                self.serve(reply(data))
                self.fails(asset(data), kind="zip")
                self.assertEqual(list(self.folder.iterdir()), [])
        self.assertEqual(list(self.home.iterdir()), [self.folder])

    def test_cancel_before_request_during_stream_and_at_last_progress(self):
        self.cancel.set()
        self.fails(kind="cancelled")
        self.assertFalse(self.folder.exists())
        self.connect.assert_not_called()
        self.cancel.clear()
        response = reply()
        first_read = response.read1

        def cancel_during_connect(size):
            self.assertEqual(list(self.folder.iterdir()), [])
            self.cancel.set()
            return first_read(size)

        response.read1 = cancel_during_connect
        self.serve(response)
        self.fails(kind="cancelled")
        for data in (GOOD, archive(data=b"x" * 300_000, stored=True)):
            self.cancel.clear()
            client, = self.serve(reply(data))
            self.fails(asset(data), progress=lambda amount: self.cancel.set(), kind="cancelled")
            client.close.assert_called_once_with()
            self.assertEqual(list(self.folder.iterdir()), [])

    def test_cache_replaced_during_reuse_does_not_return_an_unverified_path(self):
        self.folder.mkdir()
        self.path.write_bytes(GOOD)

        def replace(amount):
            self.path.rename(self.folder / "moved")
            self.path.write_bytes(b"D" * len(GOOD))

        self.fails(progress=replace, kind="existing")
        self.assertFalse(verified(asset(), self.folder))
        self.assertEqual((self.folder / "moved").read_bytes(), GOOD)
        self.connect.assert_not_called()

    def test_progress_and_disk_failures_do_not_leak_or_leave_parts(self):
        self.serve(reply())
        self.fails(progress=Mock(side_effect=RuntimeError(MARKER)), kind="save")
        self.serve(reply())
        with patch.object(os, "fsync", side_effect=PermissionError(MARKER)):
            self.fails(kind="save")
        self.assertEqual(list(self.folder.iterdir()), [])

    def test_duplicate_worker_refused_and_competing_file_kept(self):
        started, finish = threading.Event(), threading.Event()

        def block(amount):
            started.set()
            self.assertTrue(finish.wait(3))

        self.serve(reply())
        with ThreadPoolExecutor(max_workers=1) as executor:
            future = executor.submit(self.fetch, None, block)
            try:
                self.assertTrue(started.wait(3))
                with self.assertRaises(PackageError) as caught:
                    self.fetch()
                self.assertEqual(caught.exception.kind, "busy")
                self.assertFalse(verified(asset(), self.folder))
                self.path.write_bytes(b"another process")
            finally:
                finish.set()
            with self.assertRaises(PackageError) as caught:
                future.result(timeout=3)
            self.assertEqual(caught.exception.kind, "existing")
        self.assertEqual(self.path.read_bytes(), b"another process")
        self.assertEqual(list(self.folder.iterdir()), [self.path])
        self.assertEqual(self.connect.call_count, 1)
        self.assertFalse(packages._ACTIVE)

    def test_reparse_points_and_linked_files_and_folders_refused(self):
        self.folder.mkdir()
        outside = self.home / "outside"
        outside.mkdir()
        source = outside / "other"
        source.write_bytes(GOOD)
        with patch.object(winpaths, "is_reparse", return_value=True):
            self.fails(kind="directory")
        try:
            os.link(source, self.path)
        except OSError:
            self.skipTest("Hard links unavailable")
        self.fails(kind="existing")
        self.assertFalse(verified(asset(), self.folder))
        self.path.unlink()
        try:
            self.path.symlink_to(source)
        except OSError:
            self.skipTest("Symlinks unavailable")
        self.fails(kind="existing")
        self.assertFalse(verified(asset(), self.folder))
        self.path.unlink()
        self.folder.rmdir()
        self.folder.symlink_to(outside, target_is_directory=True)
        self.fails(kind="directory")
        self.assertFalse(verified(asset(), self.folder))
        self.folder = self.folder / "child"
        self.fails(kind="directory")
        self.assertEqual(list(outside.iterdir()), [source])
        self.assertEqual(source.read_bytes(), GOOD)
        self.connect.assert_not_called()

    @unittest.skipIf(os.name == "nt", "POSIX-only directory and file modes")
    def test_writable_by_others_never_trusted(self):
        self.folder.mkdir()
        self.folder.chmod(0o777)
        self.fails(kind="directory")
        self.folder.chmod(0o700)
        self.path.write_bytes(GOOD)
        self.path.chmod(0o666)
        self.fails(kind="existing")
        self.assertFalse(verified(asset(), self.folder))
        self.connect.assert_not_called()

    def test_windows_helpers_on_all_hosts(self):
        with patch.object(winpaths, "WINDOWS", True), \
                patch.object(os, "getuid", side_effect=AssertionError("POSIX only"), create=True):
            self.serve(reply())
            self.assertEqual(self.fetch(), self.path)
            self.assertTrue(verified(asset(), self.folder))
            self.assertEqual(self.fetch(), self.path)
            self.assertEqual(self.connect.call_count, 1)


if __name__ == "__main__":
    unittest.main()
