"""Public ZIP checks using a disposable signed app and no installed clients."""
import hashlib
from io import BytesIO
import os
from pathlib import Path
import plistlib
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

ROOT = Path(__file__).resolve().parents[1]
with patch.object(sys, "path", [str(ROOT / "Tools"), *sys.path]):
    import mac_assets
    import package_mac as release


@unittest.skipUnless(sys.platform == "darwin", "macOS signing and extraction")
class MacRelease(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.fixture = Path(tmp.name) / release.APP
        exe = cls.fixture / release.EXE
        exe.parent.mkdir(parents=True)
        subprocess.run(["xcrun", "--sdk", "macosx", "clang", "-arch", "arm64", "-x", "c", "-", "-o", exe],
                       input=b"int main(void) { return 0; }\n", check=True)
        shutil.copyfile(ROOT / "Info.plist", cls.fixture / "Contents/Info.plist")
        mac_assets.build_assets(cls.fixture / "Contents/Resources")
        (cls.fixture / release.PYTHON).write_bytes(b"/opt/homebrew/bin/python3\n")
        subprocess.run(["/usr/bin/codesign", "--force", "--sign", "-", "--timestamp=none", cls.fixture],
                       check=True, stderr=subprocess.PIPE)
        cls.expected = release.source_files()
        cls.files = release.read_bundle(cls.fixture, cls.expected)
        cls.version = plistlib.loads(cls.files["Contents/Info.plist"])["CFBundleShortVersionString"]

    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())) / "发布 测试"
        self.app = shutil.copytree(self.fixture, self.root / release.APP)
        self.target = self.root / f"The-Hivemind-{self.version}-macos-arm64.zip"
        self.check = self.target.with_suffix(".zip.sha256")
        self.enterContext(patch.object(release, "source_files", return_value=self.expected))

    def test_verified_pair_and_unchanged_repeat(self):
        (self.app / release.EXE).chmod(0o700)
        path, digest, status = release.package(self.app)
        self.assertEqual((path, status), (self.target, "Created"))
        data = path.read_bytes()
        self.assertEqual(digest, hashlib.sha256(data).hexdigest())
        self.assertEqual(self.check.read_bytes(), f"{digest}  {path.name}\n".encode("ascii"))
        self.assertLess(len(data), sum(map(len, self.files.values())))
        with zipfile.ZipFile(path) as archive:
            self.assertIsNone(archive.testzip())
            self.assertFalse(archive.comment)
            self.assertEqual(len(archive.namelist()), len(set(archive.namelist())))
            self.assertEqual({e.filename for e in archive.infolist() if not e.is_dir()},
                             {f"{release.APP}/{name}" for name in self.files})
            for entry in archive.infolist():
                self.assertLessEqual(entry.compress_size, entry.file_size)
                self.assertFalse(entry.extra or entry.comment)
                self.assertEqual(data[entry.header_offset + 28:entry.header_offset + 30], b"\0\0")
                self.assertEqual(entry.date_time, (2001, 1, 1, 0, 0, 0))
                if not entry.is_dir():
                    relative = entry.filename.removeprefix(release.APP + "/")
                    self.assertEqual(archive.read(entry), self.files[relative])
                    self.assertEqual(entry.external_attr >> 16,
                                     0o100755 if relative == release.EXE else 0o100644)
        before = [(p.stat().st_ino, p.stat().st_mtime_ns) for p in (path, self.check)]
        os.utime(self.app / release.EXE, (1_000_000_000, 1_000_000_000))
        self.assertEqual(release.package(self.app), (path, digest, "Reused"))
        self.assertEqual(before, [(p.stat().st_ino, p.stat().st_mtime_ns) for p in (path, self.check)])
        self.assertEqual(set(self.root.iterdir()), {self.app, self.target, self.check})
        self.assertEqual(release.read_bundle(self.app, self.expected), self.files)

    def test_incompressible_payload_stays_stored(self):
        data = release.archive_bytes({"small": b"x", "large": b"y" * 8192})
        with zipfile.ZipFile(BytesIO(data)) as archive:
            entry = archive.getinfo(f"{release.APP}/small")
            self.assertEqual(entry.compress_type, zipfile.ZIP_STORED)
            self.assertEqual(archive.read(entry), b"x")

    def test_conflicts_and_partial_pairs_are_never_replaced(self):
        self.target.write_bytes(b"unrelated")
        with self.assertRaises(FileExistsError):
            release.package(self.app)
        self.assertFalse(self.check.exists())
        self.check.write_bytes(b"another checksum")
        with self.assertRaises(FileExistsError):
            release.package(self.app)
        self.assertEqual(self.target.read_bytes(), b"unrelated")
        self.target.unlink()
        self.target.symlink_to(self.root / "missing")
        with self.assertRaises(FileExistsError):
            release.package(self.app)
        self.assertTrue(self.target.is_symlink())
        self.assertEqual(self.check.read_bytes(), b"another checksum")

    def test_racing_sidecar_preserved_and_our_zip_rolled_back(self):
        link = os.link

        def race(src, dst):
            if dst == self.check:
                self.check.write_bytes(b"concurrent")
            link(src, dst)

        with patch.object(os, "link", side_effect=race), self.assertRaises(FileExistsError):
            release.package(self.app)
        self.assertEqual(set(self.root.iterdir()), {self.app, self.check})
        self.assertEqual(self.check.read_bytes(), b"concurrent")

    def test_extracted_signature_failure_leaves_no_release(self):
        run = subprocess.run

        def fail_extracted(args, **kwargs):
            if args[0] == "/usr/bin/codesign" and args[-1] != self.app:
                raise subprocess.CalledProcessError(1, args)
            return run(args, **kwargs)

        with patch.object(subprocess, "run", side_effect=fail_extracted), \
                self.assertRaises(subprocess.CalledProcessError):
            release.package(self.app)
        self.assertEqual(set(self.root.iterdir()), {self.app})

    def test_unrecognized_files_links_and_local_edits_rejected(self):
        engine = self.app / "Contents/Resources/Engine"
        (engine / "main.py").chmod(0o755)
        with self.assertRaisesRegex(ValueError, "Unexpected permissions"):
            release.package(self.app)
        (engine / "main.py").chmod(0o644)
        for name in (".DS_Store", "private.py", "__pycache__", "credentials.pem"):
            extra = engine / name
            extra.touch()
            with self.assertRaisesRegex(ValueError, "Unexpected bundle entry"):
                release.package(self.app)
            extra.unlink()
        source = engine / "main.py"
        source.unlink()
        source.symlink_to(ROOT / "Engine/main.py")
        with self.assertRaisesRegex(ValueError, "Unexpected bundle entry"):
            release.package(self.app)
        source.unlink()
        source.write_bytes(b"modified")
        with self.assertRaisesRegex(ValueError, "Content mismatch"):
            release.package(self.app)
        self.assertEqual(set(self.root.iterdir()), {self.app})

    def test_invalid_identity_architecture_and_private_paths_rejected(self):
        damaged = plistlib.loads(self.files["Contents/Info.plist"])
        damaged["CFBundleShortVersionString"] = "../1.6.0"
        for name, value in (("Contents/Info.plist", plistlib.dumps(damaged)),
                            (release.PYTHON, b"/Users/test/bin/python3\n"),
                            (release.EXE, "/Users/test/secret".encode("utf-16-le")),
                            (release.EXE, b"local /Users/test/secret")):
            with self.assertRaises(ValueError):
                release.release_version(self.app, self.files | {name: value})
        with patch.object(subprocess, "check_output", return_value=b"x86_64"), \
                self.assertRaisesRegex(ValueError, "arm64"):
            release.release_version(self.app, self.files)
