"""Offline publication checks. All project contents and competing writers are synthetic."""
import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest
from unittest.mock import patch

ENGINE = Path(__file__).resolve().parents[1] / "Engine"
if str(ENGINE) not in sys.path:
    sys.path.insert(0, str(ENGINE))

from change_set import ChangeSet, ChangeSetError
import winpaths


def edit(path, before=None, after="new"):
    return dict(path=path, before=before, after=after)


class Publication(unittest.TestCase):
    def setUp(self):
        tmp = self.enterContext(tempfile.TemporaryDirectory())
        self.home = Path(tmp).resolve()
        self.root = self.home / "示例 项目"
        self.root.mkdir()
        self.path = self.root / "文档.md"
        self.path.write_bytes(b"\xef\xbb\xbffirst\r\nsecond\r\n")
        self.batch = ChangeSet(self.root)

    def unchanged(self, author, changes):
        before = self.batch.paths, self.batch.digest(), self.batch.evidence()
        with self.assertRaises(ChangeSetError):
            self.batch.add(author, changes)
        self.assertEqual(before, (self.batch.paths, self.batch.digest(), self.batch.evidence()))

    def test_empty_search_string_matches_only_empty_files(self):
        self.unchanged("作者", [edit(self.path.name, "", "不可插入")])
        self.path.write_bytes(b"")
        self.batch.add("作者", [edit(self.path.name, "", "填充空文件")])
        self.assertEqual(self.path.read_bytes(), b"")
        self.batch.publish(self.batch.digest())
        self.assertEqual(self.path.read_text(encoding="utf8"), "填充空文件")

    def test_no_writes_before_final_digest_and_ordered_exact_evidence(self):
        original = self.path.read_bytes()
        expected = self.path.stat()
        name = "新目录/子目录/e\u0301crans & 计划 （一）.md"
        first = edit(self.path.name, "first\r\nsecond", "第一行\r\n第二行")
        second = edit(self.path.name, "第二行", "修订行")
        new = edit(name, None, "原样\r\n")
        open_file = os.open

        def readonly(path, flags, *args, **kw):
            self.assertFalse(flags & (os.O_CREAT | os.O_WRONLY | os.O_RDWR | os.O_TRUNC))
            return open_file(path, flags, *args, **kw)

        with patch.object(os, "open", readonly), patch.object(os, "mkdir", side_effect=AssertionError), \
                patch.object(os, "replace", side_effect=AssertionError):
            self.assertEqual(self.batch.add("甲", [first, second]), [self.path.name])
            stale = self.batch.digest()
            self.assertEqual(self.batch.add("乙", [new]), [name])
            self.assertEqual(self.batch.paths, [self.path.name, name])
            self.assertEqual(json.loads(self.batch.evidence()), [dict(author="甲", **first),
                             dict(author="甲", **second), dict(author="乙", **new)])
            self.assertEqual(json.loads(self.batch.evidence({"乙"})), [dict(author="乙", **new)])
            self.assertEqual(self.batch.evidence(set()), "[]")
            approved = self.batch.digest()
            new["after"] = "未经审阅"
            self.batch.paths.clear()
            self.assertEqual(self.batch.digest(), approved)
            for bad in ("", None, stale, "wrong"):
                with self.assertRaises(ChangeSetError):
                    self.batch.publish(bad)
        self.assertEqual(list(self.root.iterdir()), [self.path])
        self.assertEqual(self.path.read_bytes(), original)
        self.assertEqual(self.path.stat().st_mtime_ns, expected.st_mtime_ns)
        self.assertEqual(self.batch.publish(approved), [self.path.name, name])
        self.assertEqual(self.batch.digest(), approved)
        self.assertEqual(self.batch.paths, [self.path.name, name])
        self.assertFalse(self.batch._files)  # No full project-file buffers after successful publication.
        self.assertEqual(self.path.read_bytes(), "\ufeff第一行\r\n修订行\r\n".encode())
        self.assertEqual((self.root / name).read_bytes(), "原样\r\n".encode())
        with self.assertRaises(ChangeSetError):
            self.batch.publish(approved)
        self.unchanged("乙", [edit("other")])

    def test_multiple_submissions_from_one_author_and_file_preserving_removal(self):
        self.batch.add("a", [edit("dir/new.txt", None, "one"), edit("dir/other", None, "")])
        self.batch.add("a", [edit("dir/new.txt", "one", "two")])
        self.batch.add("a", [edit("dir/other", "", "now has text"), edit("dir/new.txt", "two", "")])
        self.batch.publish(self.batch.digest())
        self.assertEqual((self.root / "dir/new.txt").read_bytes(), b"")
        self.assertEqual((self.root / "dir/other").read_bytes(), b"now has text")

    def test_schema_matches_and_atomic_conflict(self):
        self.batch.add("a", [edit("dir/file.txt", None, "aaa")])
        for bad in (edit("dir/file.txt", "aa"), edit("dir/file.txt", "absent"),
                    edit("dir/file.txt", ""), edit("dir/file.txt", "aaa", "aaa"),
                    edit("dir/file.txt"), edit("dir"), edit("dir/file.txt/child"),
                    edit("Dir/other"), edit("dir/FILE.txt"), edit(self.path.name),
                    edit(self.path.name, "first\nsecond"), edit("missing", "hello"), None,
                    edit("a", False), edit("a", None, None), edit("a", None, "\udfff"),
                    edit("a", None, "a\x00b"), edit("x") | {"mode": 0o777}, {"path": "x"}):
            with self.subTest(bad=bad):
                self.unchanged("a", [edit("pending"), bad])
        self.unchanged("b", [edit("pending"), edit("dir/file.txt", "aaa")])
        self.unchanged("", [edit("x")])
        self.unchanged("a", None)
        self.unchanged("a", [edit("é.txt"), edit("e\u0301.txt")])
        self.assertFalse((self.root / "dir").exists())

    def test_rejects_unsafe_paths_and_sensitive_fields_without_echo(self):
        names = ["", ".", "/x", "a/", "dir//f", "../x", "./a", "a/../x", "a/./x", "C:/x", "C:x",
                 r"dir\f", "//server/share", "x:stream", "con.txt", "file.", "foo /bar", "a\u202ex",
                 ".Git/config", ".gıt/config", "a/.ENV.local", ".ssh/id_ed25519", "secret.json", "auth.json",
                 "id.ppk", "x.pem", "GIT~1/config", "node_modules/f", "invalid\x00", None, 42]
        for name in names:
            with self.subTest(name=name):
                self.unchanged("a", [edit(name)])
        for marker in ("[已隐藏]", "password=private_fixture"):
            for field in ("path", "before", "after"):
                with self.assertRaises(ChangeSetError) as caught:
                    self.batch.add("a", [edit("plain") | {field: marker}])
                self.assertNotIn(marker, str(caught.exception))
        with patch.object(os, "lstat", side_effect=PermissionError("private_fixture")), \
                self.assertRaises(ChangeSetError) as caught:
            self.batch.add("a", [edit("plain")])
        self.assertNotIn("private_fixture", str(caught.exception))

    def test_evidence_and_document_limits_are_rejections_not_truncation(self):
        self.unchanged("a", [edit(f"f{i}") for i in range(17)])
        self.unchanged("a", [edit("x")] * 65)
        self.unchanged("a", [edit("x", None, "字" * 18_000)])
        self.unchanged("a", [edit("x", None, "\n" * 9_000)])
        for data in (b"binary\x000", b"0\x01", b"0\xff\xfe", b"0" * ((1 << 20) + 1)):
            self.path.write_bytes(data)
            self.unchanged("a", [edit(self.path.name, "0")])
        self.path.write_bytes(b"a" + b"x" * ((1 << 20) - 1))
        self.unchanged("a", [edit(self.path.name, "a", "字")])
        self.batch.add("a", [edit(self.path.name, "a", "b")])
        self.assertNotIn("xxx", self.batch.evidence())

    def test_digest_binds_project_author_original_and_even_redundant_steps(self):
        def digest(root, author, *edits):
            batch = ChangeSet(root)
            batch.add(author, list(edits))
            return batch.digest()
        change = edit(self.path.name, "first")
        original = digest(self.root, "a", change)
        self.assertEqual(digest(self.root, "a", change), original)
        self.assertNotEqual(digest(self.root, "b", change), original)
        self.assertNotEqual(digest(self.root, "a", edit(self.path.name, "first", "temp"),
                                   edit(self.path.name, "temp")), original)
        self.assertNotEqual(digest(self.root, "a", edit("new")), digest(self.home, "a", edit("new")))
        self.path.write_bytes(b"first\nsecond\n")
        self.assertNotEqual(digest(self.root, "a", change), original)

    def test_preflight_checks_all_files_before_creating_directories(self):
        self.batch.add("a", [edit("d/e/f"), edit(self.path.name, "first")])
        when = self.path.stat()
        data = self.path.read_bytes().replace(b"second", b"SECOND")
        self.path.write_bytes(data)
        os.utime(self.path, ns=(when.st_atime_ns, when.st_mtime_ns))
        with patch.object(os, "mkdir", side_effect=AssertionError), self.assertRaises(ChangeSetError):
            self.batch.publish(self.batch.digest())
        self.assertEqual(self.path.read_bytes(), data)

    def test_parent_and_baseline_replacements_and_reparse_points(self):
        (self.root / "dir").mkdir()
        self.batch.add("a", [edit("dir/new")])
        (self.root / "dir").rename(self.root / "other")
        (self.root / "dir").mkdir()
        with self.assertRaises(ChangeSetError):
            self.batch.publish(self.batch.digest())
        self.assertEqual(list((self.root / "dir").iterdir()), [])
        with patch.object(winpaths, "is_reparse", return_value=True):
            self.unchanged("a", [edit("x")])
        batch = ChangeSet(self.root)
        batch.add("a", [edit(self.path.name, "first")])
        data = self.path.read_bytes()
        self.path.rename(self.root / "other.md")
        self.path.write_bytes(data)
        with self.assertRaises(ChangeSetError):
            batch.publish(batch.digest())

    def test_file_and_directory_links_and_hard_links_refused(self):
        external = self.home / "outside"
        external.mkdir()
        outside = external / "a"
        outside.write_bytes(b"private_fixture")
        try:
            os.link(outside, self.root / "hard")
        except OSError:
            self.skipTest("Hard links unavailable")
        self.unchanged("a", [edit("hard", "private_fixture")])
        try:
            (self.root / "soft").symlink_to(outside)
            (self.root / "linked").symlink_to(external, target_is_directory=True)
            (self.root / "missing").symlink_to(external / "not-a-file")
        except OSError:
            self.skipTest("Symlinks unavailable")
        for row in (edit("soft", "private_fixture"), edit("linked/a", "private_fixture"),
                    edit("linked/new"), edit("missing")):
            self.unchanged("a", [row])
        with self.assertRaises(ChangeSetError):
            ChangeSet(self.root / "linked")
        self.batch.add("a", [edit("later/new")])
        (self.root / "later").symlink_to(external, target_is_directory=True)
        with self.assertRaises(ChangeSetError):
            self.batch.publish(self.batch.digest())
        self.assertEqual(list(external.iterdir()), [outside])
        self.assertEqual(outside.read_bytes(), b"private_fixture")

    @unittest.skipIf(os.name == "nt", "POSIX modes")
    def test_existing_mode_preserved_and_readonly_refused(self):
        folder = self.root / "protected"
        folder.mkdir()
        folder.chmod(0o500)
        self.unchanged("a", [edit("protected/sub/file")])
        folder.chmod(0o700)
        self.path.chmod(0o400)
        self.unchanged("a", [edit(self.path.name, "first")])
        self.path.chmod(0o750)
        self.batch.add("a", [edit(self.path.name, "first")])
        self.batch.publish(self.batch.digest())
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o750)

    def test_safe_rollback_keeps_competing_changes_and_cleans_created_directories(self):
        other = self.root / "last"
        other.write_bytes(b"untouched")
        replace = os.replace
        for competing in (False, True):
            with self.subTest(competing=competing):
                self.path.write_bytes(b"original")
                batch = ChangeSet(self.root)
                batch.add("a", [edit("created/child/entry"), edit(self.path.name, "original"),
                                edit(other.name, "untouched")])

                def fail_last(source, destination, **kw):
                    if Path(destination).name == other.name:
                        self.assertEqual(self.path.read_bytes(), b"new")
                        if competing:
                            self.path.write_bytes(b"concurrent")
                        raise PermissionError("private_fixture")
                    return replace(source, destination, **kw)

                with patch.object(os, "replace", fail_last), self.assertRaises(ChangeSetError) as caught:
                    batch.publish(batch.digest())
                self.assertNotIn("private_fixture", str(caught.exception))
                self.assertEqual("未完全回滚" in str(caught.exception), competing)
                self.assertEqual(self.path.read_bytes(), b"concurrent" if competing else b"original")
                self.assertEqual(other.read_bytes(), b"untouched")
                self.assertEqual(set(self.root.iterdir()), {other, self.path})

    def test_temp_creation_failure_cleans_up(self):
        self.batch.add("a", [edit("d/f")])
        with patch.object(os, "fsync", side_effect=OSError("disk full")), self.assertRaises(ChangeSetError):
            self.batch.publish(self.batch.digest())
        self.assertEqual(list(self.root.iterdir()), [self.path])

    def test_rereads_temp_and_target_after_preflight_before_replacing(self):
        for external in (False, True):
            with self.subTest(external=external):
                self.path.write_bytes(b"old")
                batch = ChangeSet(self.root)
                batch.add("a", [edit(self.path.name, "old")])

                def competing_write(fd):
                    if external:
                        self.path.write_bytes(b"edited by user")
                    else:
                        os.lseek(fd, 0, 0)
                        os.write(fd, b"bad")

                with patch.object(os, "fsync", competing_write), self.assertRaises(ChangeSetError):
                    batch.publish(batch.digest())
                self.assertEqual(self.path.read_bytes(), b"edited by user" if external else b"old")
                self.assertEqual(list(self.root.iterdir()), [self.path])

    @unittest.skipIf(os.name == "nt", "POSIX dir_fd")
    def test_directory_swap_never_redirects_a_write_or_cleanup(self):
        folder = self.root / "folder"
        displaced = self.root / "displaced"
        outside = self.home / "outside"
        folder.mkdir()
        outside.mkdir()
        self.batch.add("a", [edit("folder/entry")])

        def parent_swapped(fd):
            folder.rename(displaced)
            folder.symlink_to(outside, target_is_directory=True)

        with patch.object(os, "fsync", parent_swapped), self.assertRaises(ChangeSetError):
            self.batch.publish(self.batch.digest())
        self.assertEqual(list(displaced.iterdir()), [])
        self.assertEqual(list(outside.iterdir()), [])

    def test_new_file_never_replaces_a_competing_creator(self):
        other = self.root / "racing"
        self.batch.add("a", [edit("racing")])
        action = "rename" if os.name == "nt" else "link"
        original = getattr(os, action)

        def race(*args, **kw):
            other.write_bytes(b"winner")
            return original(*args, **kw)

        with patch.object(os, action, race), self.assertRaises(ChangeSetError):
            self.batch.publish(self.batch.digest())
        self.assertEqual(other.read_bytes(), b"winner")
        self.assertEqual(set(self.root.iterdir()), {other, self.path})

    def test_windows_portable_path_checks_run_on_every_host(self):
        with patch.object(winpaths, "WINDOWS", True), \
                patch.object(os, "getuid", side_effect=AssertionError("POSIX only"), create=True):
            batch = ChangeSet(self.root)
            batch.add("a", [edit(self.path.name, "first"), edit("folder/普通.cmd")])
            self.assertEqual(batch.publish(batch.digest()), batch.paths)
            self.assertEqual((self.root / "folder/普通.cmd").read_bytes(), b"new")
            self.assertIn(b"new\r\n", self.path.read_bytes())


if __name__ == "__main__":
    unittest.main()
