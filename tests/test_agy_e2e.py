import contextlib
import io
import json
import importlib.machinery
import importlib.util
import os
import shlex
import signal
import sqlite3
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest import mock

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SCRIPT = os.path.join(ROOT, "move-agy-session")
SID = "agy-conversation-001"
INTERNAL = "agy-internal-002"


class AgyMoveE2E(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.mkdtemp()
        self.home = os.path.join(self.tmp, "home")
        os.makedirs(self.home)
        self.default = os.path.join(self.home, ".gemini", "antigravity-cli")
        self.other_home = os.path.join(self.home, ".agy-sigint")
        self.other = os.path.join(self.other_home, ".gemini", "antigravity-cli")
        self.workspace = Path(self.home, "work", "project")
        os.makedirs(self.workspace)
        self.env = dict(os.environ, HOME=self.home)
        self.env["PATH"] = os.path.join(self.tmp, "bin") + os.pathsep + "/usr/bin:/usr/sbin:/bin"
        os.makedirs(self.env["PATH"].split(os.pathsep)[0])
        lsof = Path(self.env["PATH"].split(os.pathsep)[0], "lsof")
        lsof.write_text("#!/bin/sh\nexit 1\n")
        lsof.chmod(0o755)
        for root in (self.default, self.other):
            for subdir in ("conversations", "annotations", "implicit", "presence", "brain", "cache"):
                os.makedirs(os.path.join(root, subdir), exist_ok=True)
        for binary in ("agy", "agy-sigint"):
            launcher = os.path.join(self.env["PATH"].split(os.pathsep)[0], binary)
            self.write_launcher(launcher)
            os.chmod(launcher, 0o755)
        self.write_conversation(self.default)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def write_conversation(self, root):
        db = os.path.join(root, "conversations", SID + ".db")
        with open(db, "wb") as fh:
            fh.write(b"database")
        for suffix, data in (("-wal", b"wal"), ("-shm", b"shm")):
            with open(db + suffix, "wb") as fh:
                fh.write(data)
        for folder, ext, data in (("annotations", ".pbtxt", b"annotation"),
                                  ("implicit", ".pb", b"implicit"),
                                  ("presence", ".lock", b"presence")):
            with open(os.path.join(root, folder, SID + ext), "wb") as fh:
                fh.write(data)
        os.makedirs(os.path.join(root, "brain", SID), exist_ok=True)
        with open(os.path.join(root, "brain", SID, "note"), "wb") as fh:
            fh.write(b"brain")
        metadata = {"conversations": {
            SID: {"summary": {"ID": SID, "Title": "Speed up CI", "Preview": "make CI faster",
                              "WorkspaceURIs": [self.workspace.as_uri()], "AppDataDir": "antigravity-cli"},
                  "is_internal": False},
            INTERNAL: {"is_internal": True},
        }}
        with open(os.path.join(root, "conversations", INTERNAL + ".db"), "wb") as fh:
            fh.write(b"internal")
        with open(os.path.join(root, "cache", "conversation_metadata.json"), "w") as fh:
            json.dump(metadata, fh)
        with open(os.path.join(root, "cache", "last_conversations.json"), "w") as fh:
            json.dump({str(self.workspace): SID, "/elsewhere": "other"}, fh)

    def run_cli(self, *args):
        return subprocess.run([sys.executable, SCRIPT, *args], env=self.env,
                              cwd=self.workspace, capture_output=True, text=True, timeout=15)

    def snapshot(self):
        rows = []
        for base, dirs, files in os.walk(self.home):
            for name in sorted(files):
                path = os.path.join(base, name)
                with open(path, "rb") as fh:
                    rows.append((os.path.relpath(path, self.home), fh.read()))
        return sorted(rows)

    def test_move_carries_all_artifacts_and_json_entries(self):
        result = self.run_cli(SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        for rel in (f"conversations/{SID}.db", f"conversations/{SID}.db-wal",
                    f"conversations/{SID}.db-shm", f"annotations/{SID}.pbtxt",
                    f"implicit/{SID}.pb", f"presence/{SID}.lock", f"brain/{SID}/note"):
            self.assertTrue(os.path.isfile(os.path.join(self.other, rel)), rel)
            self.assertFalse(os.path.exists(os.path.join(self.default, rel)), rel)
        with open(os.path.join(self.other, "cache", "conversation_metadata.json")) as fh:
            self.assertIn(SID, json.load(fh)["conversations"])
        with open(os.path.join(self.default, "cache", "conversation_metadata.json")) as fh:
            self.assertNotIn(SID, json.load(fh)["conversations"])
        with open(os.path.join(self.other, "cache", "last_conversations.json")) as fh:
            self.assertEqual(json.load(fh), {str(self.workspace): SID})
        with open(os.path.join(self.default, "cache", "last_conversations.json")) as fh:
            self.assertEqual(json.load(fh), {"/elsewhere": "other"})

    def test_open_source_file_descriptor_writes_into_moved_inode(self):
        source = Path(self.default, "conversations", SID + ".db")
        source_inode = source.stat().st_ino
        with source.open("ab") as handle:
            result = self.run_cli("--force", SID, "sigint")
            self.assertEqual(result.returncode, 0, result.stderr)
            handle.write(b"written after rename")
        self.assertEqual(Path(self.other, "conversations", SID + ".db").read_bytes(),
                         b"databasewritten after rename")
        self.assertEqual(os.stat(Path(self.other, "conversations", SID + ".db")).st_ino,
                         source_inode)

    def test_dry_run_leaves_fixture_bytes_unchanged(self):
        before = self.snapshot()
        result = self.run_cli("--dry-run", SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(before, self.snapshot())

    def test_unknown_id_refuses_without_changes(self):
        before = self.snapshot()
        result = self.run_cli("unknown", "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("unknown", result.stderr.lower())
        self.assertEqual(before, self.snapshot())

    def test_destination_collision_always_refuses_even_with_force(self):
        db = os.path.join(self.other, "conversations", SID + ".db")
        with open(db, "wb") as fh:
            fh.write(b"old")
        before = self.snapshot()
        refused = self.run_cli(SID, "sigint")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("destination", refused.stderr.lower())
        self.assertEqual(before, self.snapshot())
        moved = self.run_cli("--force", SID, "sigint")
        self.assertNotEqual(moved.returncode, 0)
        self.assertIn("destination", moved.stderr.lower())
        with open(db, "rb") as fh:
            self.assertEqual(fh.read(), b"old")
        self.assertEqual(before, self.snapshot())

    def test_orphan_sidecars_and_metadata_entry_always_refuse(self):
        paths = (
            (os.path.join(self.other, "conversations", SID + ".db-wal"), False),
            (os.path.join(self.other, "conversations", SID + ".db-shm"), False),
            (os.path.join(self.other, "annotations", SID + ".pbtxt"), False),
            (os.path.join(self.other, "implicit", SID + ".pb"), False),
            (os.path.join(self.other, "presence", SID + ".lock"), False),
            (os.path.join(self.other, "brain", SID), True),
        )
        for path, directory in paths:
            with self.subTest(path=path):
                if directory:
                    os.makedirs(path)
                else:
                    Path(path).write_bytes(b"orphan")
                before = self.snapshot()
                result = self.run_cli("--force", SID, "sigint")
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("destination", result.stderr.lower())
                self.assertEqual(before, self.snapshot())
                if directory:
                    shutil.rmtree(path)
                else:
                    os.unlink(path)
        metadata = os.path.join(self.other, "cache", "conversation_metadata.json")
        Path(metadata).write_text(json.dumps({"conversations": {SID: {"Title": "old"}}}))
        before = self.snapshot()
        result = self.run_cli("--force", SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("destination", result.stderr.lower())
        self.assertEqual(before, self.snapshot())
        Path(metadata).write_text(json.dumps({"conversations": {}}))
        last_cache = os.path.join(self.other, "cache", "last_conversations.json")
        Path(last_cache).write_text(json.dumps({str(self.workspace): SID}))
        before = self.snapshot()
        result = self.run_cli("--force", SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("destination", result.stderr.lower())
        self.assertEqual(before, self.snapshot())

    def test_symlinked_roots_refuse_without_modifying_shared_files(self):
        aliases = (("alias", self.default), ("nested", os.path.join(self.default, "conversations")))
        for name, real_root in aliases:
            with self.subTest(name=name):
                alias_home = os.path.join(self.home, ".agy-" + name)
                os.makedirs(os.path.join(alias_home, ".gemini"))
                os.symlink(real_root, os.path.join(alias_home, ".gemini", "antigravity-cli"))
                before = self.snapshot()
                result = self.run_cli("--force", SID, name)
                self.assertNotEqual(result.returncode, 0)
                self.assertIn("overlap", result.stderr.lower())
                self.assertEqual(before, self.snapshot())
                shutil.rmtree(alias_home)

    def test_bad_cache_stops_move_but_listing_omits_title(self):
        cache = os.path.join(self.default, "cache", "conversation_metadata.json")
        Path(cache).write_text('{"conversations": null}')
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cache", result.stderr.lower())
        self.assertEqual(before, self.snapshot())
        listed = self.run_cli("--list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn(SID, listed.stdout)
        self.assertNotIn("Speed up CI", listed.stdout)
        Path(cache).write_text("not JSON")
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cache", result.stderr.lower())
        Path(cache).unlink()
        Path(cache).mkdir()
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cache", result.stderr.lower())
        self.assertEqual(before, self.snapshot())

    def test_destination_bad_cache_stops_before_any_write(self):
        cache = os.path.join(self.other, "cache", "conversation_metadata.json")
        Path(cache).write_text('{"conversations": null}')
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cache", result.stderr.lower())
        self.assertEqual(before, self.snapshot())

    def test_lsof_unknown_results_refuse_unless_forced(self):
        lsof = os.path.join(self.env["PATH"].split(os.pathsep)[0], "lsof")
        Path(lsof).write_text("#!/bin/sh\nprintf '%s' \"$FAKE_LSOF_OUT\"\nexit \"$FAKE_LSOF_EXIT\"\n")
        os.chmod(lsof, 0o755)
        self.env["FAKE_LSOF_EXIT"] = "2"
        self.env["FAKE_LSOF_OUT"] = ""
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lsof", result.stderr.lower())
        self.assertEqual(before, self.snapshot())
        forced = self.run_cli("--force", SID, "sigint")
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_lsof_mount_warnings_do_not_block_the_move(self):
        lsof = Path(self.env["PATH"].split(os.pathsep)[0], "lsof")
        lsof.write_text(
            "#!/bin/sh\n"
            "case \" $* \" in *' -w '*) ;; *) echo 'lsof: WARNING: cannot stat smbfs file system /Volumes/x' >&2 ;; esac\n"
            "exit 1\n"
        )
        lsof.chmod(0o755)
        result = self.run_cli(SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)

    def test_lsof_pid_refuses_and_exit_one_without_output_allows_move(self):
        lsof = os.path.join(self.env["PATH"].split(os.pathsep)[0], "lsof")
        Path(lsof).write_text("#!/bin/sh\nprintf '%s' \"$FAKE_LSOF_OUT\"\nexit \"$FAKE_LSOF_EXIT\"\n")
        os.chmod(lsof, 0o755)
        self.env["FAKE_LSOF_EXIT"] = "1"
        self.env["FAKE_LSOF_OUT"] = "p1234\ncagy\nf32\n"
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("1234", result.stderr)
        self.assertEqual(before, self.snapshot())
        Path(lsof).write_text("#!/bin/sh\necho 'lsof: permission denied' >&2\nexit 1\n")
        failed_check = self.run_cli(SID, "sigint")
        self.assertNotEqual(failed_check.returncode, 0)
        self.assertIn("permission denied", failed_check.stderr.lower())
        self.assertEqual(before, self.snapshot())
        Path(lsof).write_text("#!/bin/sh\nexit 1\n")
        moved = self.run_cli(SID, "sigint")
        self.assertEqual(moved.returncode, 0, moved.stderr)

    def test_busy_process_in_either_account_refuses_and_force_warns_once(self):
        lsof = Path(self.env["PATH"].split(os.pathsep)[0], "lsof")
        lsof.write_text(
            '#!/bin/sh\n'
            'for last; do :; done\n'
            'if [ "$last" = "$BUSY_DIRECTORY" ]; then printf "p2468\\ncagy\\n"; exit 0; fi\n'
            'exit 1\n'
        )
        lsof.chmod(0o755)

        directories = (os.path.join(self.default, "conversations"),
                       os.path.join(self.default, "cache"),
                       os.path.join(self.other, "conversations"),
                       os.path.join(self.other, "cache"))
        for busy_directory in directories:
            self.env["BUSY_DIRECTORY"] = busy_directory
            before = self.snapshot()
            result = self.run_cli(SID, "sigint")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("2468", result.stderr)
            self.assertIn("(agy)", result.stderr)
            self.assertIn("quit agy in both accounts", result.stderr)
            self.assertEqual(before, self.snapshot())

        self.env["BUSY_DIRECTORY"] = os.path.join(self.other, "conversations")
        forced = self.run_cli("--force", SID, "sigint")
        self.assertEqual(forced.returncode, 0, forced.stderr)
        self.assertEqual(forced.stderr.count("--force: agy may be writing to"), 1)

    def test_forward_cache_write_preserves_unrelated_entry_added_after_initial_read(self):
        module = load_mover()
        original_link = module.os.link
        destination_cache = Path(self.other, "cache", "conversation_metadata.json")
        destination_cache.write_text('{"conversations": {}}')
        injected = False

        def add_entry_after_preflight(source, destination, *args, **kwargs):
            nonlocal injected
            if not injected:
                current = json.loads(destination_cache.read_text())
                current["conversations"]["unrelated"] = {"title": "added during move"}
                destination_cache.write_text(json.dumps(current))
                injected = True
            return original_link(source, destination, *args, **kwargs)

        with mock.patch.object(module.os, "link", side_effect=add_entry_after_preflight):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(injected)
        saved = json.loads(destination_cache.read_text())["conversations"]
        self.assertEqual(saved["unrelated"], {"title": "added during move"})
        self.assertIn(SID, saved)

    def test_link_failure_rolls_back_earlier_links_without_changing_caches(self):
        module = load_mover()
        original_link = module.os.link
        before = self.snapshot()
        calls = 0

        def fail_second_link(source, destination, *args, **kwargs):
            nonlocal calls
            calls += 1
            if calls == 2:
                raise OSError("injected link failure")
            return original_link(source, destination, *args, **kwargs)

        with mock.patch.object(module.os, "link", side_effect=fail_second_link):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertEqual(self.snapshot(), before)

    def test_interrupt_between_link_and_unlink_rolls_back_link(self):
        module = load_mover()
        original_link = module.os.link
        original_unlink = module.os.unlink
        source = Path(self.default, "conversations", SID + ".db")
        linked = []
        all_linked_before_unlink = False

        def track_link(src, dst, *args, **kwargs):
            result = original_link(src, dst, *args, **kwargs)
            linked.append(Path(dst))
            return result

        def interrupt_before_unlink(path, *args, **kwargs):
            if Path(path) == source:
                nonlocal all_linked_before_unlink
                all_linked_before_unlink = all(path.exists() for path in linked)
                raise KeyboardInterrupt
            return original_unlink(path, *args, **kwargs)

        with mock.patch.object(module.os, "link", side_effect=track_link), \
                mock.patch.object(module.os, "unlink", side_effect=interrupt_before_unlink):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with self.assertRaises(KeyboardInterrupt):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(source.exists())
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())
        self.assertTrue(all_linked_before_unlink)

    def test_sigint_during_artifact_link_waits_for_its_journal_record(self):
        module = load_mover()
        original_link = module.os.link
        previous_handler = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, lambda *_: None)

        def link_then_signal(source, target, *args, **kwargs):
            result = original_link(source, target, *args, **kwargs)
            os.kill(os.getpid(), signal.SIGINT)
            return result

        try:
            with mock.patch.object(module.os, "link", side_effect=link_then_signal):
                with mock.patch.dict(os.environ, {"HOME": self.home}):
                    with self.assertRaises(KeyboardInterrupt):
                        module.move(SID, "sigint", False, True)
        finally:
            signal.signal(signal.SIGINT, previous_handler)
        self.assertIs(signal.getsignal(signal.SIGINT), previous_handler)
        self.assertTrue(Path(self.default, "conversations", SID + ".db").exists())
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_sigterm_during_artifact_unlink_waits_for_its_journal_record(self):
        module = load_mover()
        source = Path(self.default, "conversations", SID + ".db")
        original_unlink = module.Path.unlink
        received = []
        previous_handler = signal.getsignal(signal.SIGTERM)
        signal.signal(signal.SIGTERM, lambda *_: received.append("old handler"))

        def unlink_then_signal(path, *args, **kwargs):
            result = original_unlink(path, *args, **kwargs)
            if Path(path) == source:
                os.kill(os.getpid(), signal.SIGTERM)
            return result

        try:
            with mock.patch.object(module.Path, "unlink", unlink_then_signal):
                with mock.patch.dict(os.environ, {"HOME": self.home}):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        finally:
            signal.signal(signal.SIGTERM, previous_handler)
        self.assertEqual(received, [])
        self.assertIs(signal.getsignal(signal.SIGTERM), previous_handler)
        self.assertTrue(source.exists())
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_undo_refuses_to_replace_a_source_name_that_reappeared(self):
        module = load_mover()
        original_unlink = module.os.unlink
        source = Path(self.default, "conversations", SID + ".db")
        source_shm = Path(str(source) + "-shm")
        destination = Path(self.other, "conversations", SID + ".db")
        injected = False

        def recreate_then_interrupt(path, *args, **kwargs):
            nonlocal injected
            if Path(path) == source_shm and not injected:
                original_unlink(path, *args, **kwargs)
                source.write_bytes(b"new source connection")
                injected = True
                raise KeyboardInterrupt
            return original_unlink(path, *args, **kwargs)

        error = io.StringIO()
        with mock.patch.object(module.os, "unlink", side_effect=recreate_then_interrupt):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(error), self.assertRaises(KeyboardInterrupt):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(injected)
        self.assertEqual(source.read_bytes(), b"new source connection")
        self.assertTrue(destination.exists())
        self.assertEqual(Path(self.other, "conversations", SID + ".db-wal").read_bytes(), b"wal")
        self.assertEqual(Path(self.other, "conversations", SID + ".db-shm").read_bytes(), b"shm")
        self.assertFalse(Path(self.default, "conversations", SID + ".db-wal").exists())
        self.assertFalse(Path(self.default, "conversations", SID + ".db-shm").exists())
        self.assertIn(str(source), error.getvalue())

    def test_rollback_removes_database_before_sidecars(self):
        module = load_mover()
        destination = Path(self.other, "conversations")
        original_unlink = module.os.unlink
        removed = []

        def fail_database_rollback(path, *args, **kwargs):
            path = Path(path)
            if path.parent == destination and path.name.startswith(SID + ".db"):
                removed.append(path.name)
                if path.name == SID + ".db":
                    raise OSError("injected database rollback failure")
            return original_unlink(path, *args, **kwargs)

        original_replace = module.os.replace

        def fail_cache_replace(source, target):
            if Path(target) == Path(self.other, "cache/conversation_metadata.json"):
                raise OSError("injected cache failure")
            return original_replace(source, target)

        with mock.patch.object(module.os, "replace", side_effect=fail_cache_replace), \
                mock.patch.object(module.os, "unlink", side_effect=fail_database_rollback):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertEqual(removed, [SID + ".db"])
        self.assertTrue(Path(destination, SID + ".db-wal").exists())
        self.assertTrue(Path(destination, SID + ".db-shm").exists())

    def test_rollback_relinks_sidecars_before_the_database(self):
        module = load_mover()
        source = Path(self.default, "conversations")
        original_link = module.os.link
        original_replace = module.os.replace
        relinked = []

        def fail_wal_relink(src, dst, *args, **kwargs):
            if Path(dst).parent == source and Path(dst).name.startswith(SID + ".db"):
                relinked.append(Path(dst).name)
                if Path(dst).name == SID + ".db-wal":
                    raise OSError("injected wal relink failure")
            return original_link(src, dst, *args, **kwargs)

        def fail_cache_replace(src, target):
            if Path(target) == Path(self.other, "cache/conversation_metadata.json"):
                raise OSError("injected cache failure")
            return original_replace(src, target)

        with mock.patch.object(module.os, "replace", side_effect=fail_cache_replace), \
                mock.patch.object(module.os, "link", side_effect=fail_wal_relink):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertEqual(relinked[:2], [SID + ".db-shm", SID + ".db-wal"])
        self.assertFalse(Path(source, SID + ".db").exists(), "a source db must never be back without its WAL")
        for suffix in (".db", ".db-wal", ".db-shm"):
            self.assertTrue(Path(self.other, "conversations", SID + suffix).exists())

    def test_failed_cache_replace_does_not_undo_another_writers_matching_entry(self):
        module = load_mover()
        destination = Path(self.other, "cache/conversation_metadata.json")
        original_replace = module.os.replace
        source_metadata = Path(self.default, "cache/conversation_metadata.json")
        competing_entry = json.loads(source_metadata.read_text())["conversations"][SID]
        failed = False
        error = io.StringIO()

        def add_competing_entry_then_fail(source, target):
            nonlocal failed
            target_path = Path(target)
            if target_path.name == destination.name and not failed:
                self.assertEqual(target_path.parent.parent.name, Path(self.other).name)
                target_path.parent.mkdir(parents=True, exist_ok=True)
                current = json.loads(target_path.read_text()) if target_path.exists() else {"conversations": {}}
                current["conversations"][SID] = competing_entry
                target_path.write_text(json.dumps(current))
                failed = True
                raise OSError("injected cache replace failure")
            return original_replace(source, target)

        with mock.patch.object(module.os, "replace", side_effect=add_competing_entry_then_fail):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(error), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(failed, error.getvalue())
        self.assertEqual(json.loads(destination.read_text())["conversations"][SID], competing_entry)
        self.assertTrue(Path(self.default, "conversations", SID + ".db").exists())
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_missing_source_database_after_artifact_scan_refuses_without_moving(self):
        module = load_mover()
        before = self.snapshot()
        original_scan = module.artifact_paths
        source_db = Path(self.default, "conversations", SID + ".db")

        def remove_database_before_scan(root, session_id):
            source_db.unlink()
            return original_scan(root, session_id)

        with mock.patch.object(module, "artifact_paths", side_effect=remove_database_before_scan):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertFalse(source_db.exists())
        self.assertEqual(self.snapshot(), sorted(row for row in before if row[0] != os.path.relpath(source_db, self.home)))
        self.assertFalse(Path(self.other, "conversations", SID + ".db-wal").exists())
        self.assertFalse(Path(self.other, "annotations", SID + ".pbtxt").exists())

    def test_missing_destination_artifact_directories_are_created(self):
        shutil.rmtree(Path(self.other, "annotations"))
        shutil.rmtree(Path(self.other, "brain"))
        result = self.run_cli(SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(Path(self.other, "annotations", SID + ".pbtxt").read_bytes(), b"annotation")
        self.assertEqual(Path(self.other, "brain", SID, "note").read_bytes(), b"brain")

    def test_symlink_artifact_refuses_before_moving_anything(self):
        Path(self.default, "outside.pbtxt").write_bytes(b"external annotation")
        source_link = Path(self.default, "annotations", SID + ".pbtxt")
        source_link.unlink()
        source_link.symlink_to("../outside.pbtxt")
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("cannot move symlink artifact", result.stderr)
        self.assertIn(str(source_link), result.stderr)
        self.assertEqual(self.snapshot(), before)
        self.assertTrue(source_link.is_symlink())
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_exdev_refuses_without_changing_source_or_caches(self):
        module = load_mover()
        before = self.snapshot()

        def cross_device(*args, **kwargs):
            raise OSError(18, "Invalid cross-device link")

        with mock.patch.object(module.os, "link", side_effect=cross_device):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertEqual(self.snapshot(), before)

    def test_destination_metadata_replace_failure_restores_artifacts(self):
        module = load_mover()
        original_replace = module.os.replace
        before = self.snapshot()
        destination = Path(self.other, "cache/conversation_metadata.json")

        def fail_destination_metadata(source, target):
            if Path(target) == destination:
                raise OSError("injected destination cache failure")
            return original_replace(source, target)

        with mock.patch.object(module.os, "replace", side_effect=fail_destination_metadata):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertEqual(self.snapshot(), before)

    def test_source_metadata_replace_failure_restores_destination_cache_and_files(self):
        module = load_mover()
        original_replace = module.os.replace
        source = Path(self.default, "cache/conversation_metadata.json")
        destination_last = Path(self.other, "cache/last_conversations.json")
        destination_last.write_text("{}")
        previous = json.loads(destination_last.read_text())
        previous[str(self.workspace)] = "older-conversation"
        destination_last.write_text(json.dumps(previous))

        def fail_source_metadata(tmp, target):
            if Path(target) == source:
                raise OSError("injected source cache failure")
            return original_replace(tmp, target)

        with mock.patch.object(module.os, "replace", side_effect=fail_source_metadata):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertEqual(json.loads(destination_last.read_text()), previous)
        self.assertTrue(Path(self.default, "conversations", SID + ".db").exists())
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_source_entry_changed_after_snapshot_refuses_and_preserves_new_value(self):
        module = load_mover()
        original_replace = module.os.replace
        source = Path(self.default, "cache/conversation_metadata.json")
        destination = Path(self.other, "cache/conversation_metadata.json")
        changed = {"summary": {"Title": "renamed while moving"}}
        injected = False

        def change_source_after_destination_write(tmp, target):
            nonlocal injected
            result = original_replace(tmp, target)
            if Path(target) == destination and not injected:
                current = json.loads(source.read_text())
                current["conversations"][SID] = changed
                source.write_text(json.dumps(current))
                injected = True
            return result

        with mock.patch.object(module.os, "replace", side_effect=change_source_after_destination_write):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(injected)
        self.assertEqual(json.loads(source.read_text())["conversations"][SID], changed)
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_source_workspace_repointed_to_id_after_snapshot_refuses_move(self):
        module = load_mover()
        original_replace = module.os.replace
        source_metadata = Path(self.default, "cache/conversation_metadata.json")
        source_last = Path(self.default, "cache/last_conversations.json")
        new_workspace = "/new/workspace"
        injected = False

        def repoint_after_source_metadata(tmp, target):
            nonlocal injected
            result = original_replace(tmp, target)
            if Path(target) == source_metadata and not injected:
                current = json.loads(source_last.read_text())
                current[new_workspace] = SID
                source_last.write_text(json.dumps(current))
                injected = True
            return result

        with mock.patch.object(module.os, "replace", side_effect=repoint_after_source_metadata):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(injected)
        self.assertEqual(json.loads(source_last.read_text())[new_workspace], SID)
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_source_workspace_repointed_after_snapshot_keeps_other_writer_value(self):
        module = load_mover()
        original_replace = module.os.replace
        source_metadata = Path(self.default, "cache/conversation_metadata.json")
        source_last = Path(self.default, "cache/last_conversations.json")
        changed = False

        def repoint_before_source_last_write(tmp, target):
            nonlocal changed
            result = original_replace(tmp, target)
            if Path(target) == source_metadata and not changed:
                current = json.loads(source_last.read_text())
                current[str(self.workspace)] = "newer-conversation"
                source_last.write_text(json.dumps(current))
                changed = True
            return result

        with mock.patch.object(module.os, "replace", side_effect=repoint_before_source_last_write):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(changed)
        self.assertEqual(json.loads(source_last.read_text())[str(self.workspace)], "newer-conversation")

    def test_sqlite_wal_connection_writes_to_moved_database_and_reports_recreated_source_files(self):
        module = load_mover()
        database = Path(self.default, "conversations", SID + ".db")
        database.unlink()
        for suffix in ("-wal", "-shm"):
            Path(str(database) + suffix).unlink()
        connection = sqlite3.connect(database)
        connection.execute("PRAGMA journal_mode=WAL")
        connection.execute("CREATE TABLE entries (value TEXT)")
        connection.commit()
        original_sweep = module.source_database_leftovers
        source_database = Path(self.default, "conversations", SID + ".db")

        def write_from_both_connections(source, session_id):
            connection.execute("INSERT INTO entries VALUES ('after move')")
            connection.commit()
            stale_connection = sqlite3.connect(source_database)
            stale_connection.execute("CREATE TABLE recreated (value TEXT)")
            stale_connection.commit()
            stale_connection.close()
            return original_sweep(source, session_id)

        error = io.StringIO()
        try:
            with mock.patch.object(module, "source_database_leftovers", side_effect=write_from_both_connections):
                with mock.patch.dict(os.environ, {"HOME": self.home}):
                    with contextlib.redirect_stderr(error):
                        module.move(SID, "sigint", False, False)
        finally:
            connection.close()
        moved = sqlite3.connect(Path(self.other, "conversations", SID + ".db"))
        try:
            self.assertEqual(moved.execute("SELECT value FROM entries").fetchall(), [("after move",)])
        finally:
            moved.close()
        self.assertIn(str(source_database), error.getvalue())

    def test_round_trip_preserves_each_artifact_byte_for_byte(self):
        def artifact_bytes(root):
            return {path.relative_to(root).as_posix(): path.read_bytes()
                    for folder in ("conversations", "annotations", "implicit", "presence", "brain")
                    for path in (root / folder).rglob("*") if path.is_file() and SID in path.as_posix()}

        original = artifact_bytes(Path(self.default))
        for target in ("sigint", "default"):
            result = self.run_cli(SID, target)
            self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(artifact_bytes(Path(self.default)), original)

    def test_only_one_busy_check_runs_before_the_first_rename(self):
        module = load_mover()
        calls = []
        original_check = module.check_accounts_busy

        def count_checks(*args):
            calls.append(args)
            return original_check(*args)

        with mock.patch.object(module, "check_accounts_busy", side_effect=count_checks):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    module.move(SID, "sigint", False, False)
        self.assertEqual(len(calls), 1)

    def test_artifact_created_after_collision_check_is_never_overwritten(self):
        module = load_mover()
        original_link = module.os.link
        artifact = Path(self.other, "conversations", SID + ".db")
        concurrent = b"concurrent artifact"
        injected = False

        def create_before_link(source, destination, *args, **kwargs):
            nonlocal injected
            if Path(destination) == artifact and not injected:
                artifact.write_bytes(concurrent)
                injected = True
            return original_link(source, destination, *args, **kwargs)

        with mock.patch.object(module.os, "link", side_effect=create_before_link):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertTrue(injected)
        self.assertEqual(artifact.read_bytes(), concurrent)
        self.assertTrue(Path(self.default, "conversations", SID + ".db").exists())

    def test_brain_directory_claim_refuses_a_concurrent_creator(self):
        module = load_mover()
        original_mkdir = module.os.mkdir
        brain = Path(self.other, "brain", SID)
        injected = False

        def create_before_mkdir(path, *args, **kwargs):
            nonlocal injected
            if Path(path) == brain and not injected:
                injected = True
                original_mkdir(path, *args, **kwargs)
                (brain / "concurrent").write_bytes(b"concurrent brain")
                raise FileExistsError(path)
            return original_mkdir(path, *args, **kwargs)

        with mock.patch.object(module.os, "mkdir", side_effect=create_before_mkdir):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertTrue(injected)
        self.assertEqual((brain / "concurrent").read_bytes(), b"concurrent brain")
        self.assertTrue(Path(self.default, "brain", SID, "note").exists())

    def test_cache_write_interrupt_after_replace_is_rolled_back(self):
        module = load_mover()
        original_replace = module.os.replace
        cache = Path(self.default, "cache/conversation_metadata.json")
        interrupted = False

        def interrupt_after_replace(source, destination):
            nonlocal interrupted
            original_replace(source, destination)
            if Path(destination) == cache and not interrupted:
                interrupted = True
                os.kill(os.getpid(), signal.SIGINT)

        previous_handler = signal.getsignal(signal.SIGINT)
        signal.signal(signal.SIGINT, lambda *_: None)
        try:
            with mock.patch.object(module.os, "replace", side_effect=interrupt_after_replace):
                with mock.patch.dict(os.environ, {"HOME": self.home}):
                    with self.assertRaises(KeyboardInterrupt):
                        module.move(SID, "sigint", False, True)
        finally:
            signal.signal(signal.SIGINT, previous_handler)
        self.assertTrue(interrupted)
        self.assertIn(SID, json.loads(cache.read_text())["conversations"])
        destination_cache = Path(self.other, "cache/conversation_metadata.json")
        self.assertNotIn(SID, json.loads(destination_cache.read_text())["conversations"])
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_failed_brain_rename_removes_its_placeholder(self):
        module = load_mover()
        brain = Path(self.default, "brain", SID)
        destination = Path(self.other, "brain", SID)
        original_rename = module.os.rename

        def fail_brain_rename(source, target):
            if Path(source) == brain:
                raise OSError("injected brain rename failure")
            return original_rename(source, target)

        with mock.patch.object(module.os, "rename", side_effect=fail_brain_rename):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit):
                    module.move(SID, "sigint", False, True)
        self.assertFalse(destination.exists())
        self.assertTrue((brain / "note").exists())

    def test_default_profile_directory_is_ignored_once(self):
        reserved = Path(self.home, ".agy-default", ".gemini", "antigravity-cli")
        (reserved / "conversations").mkdir(parents=True)
        (reserved / "conversations" / f"{SID}.db").write_bytes(b"wrong account")
        result = self.run_cli("--force", SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stderr.count("ignoring ~/.agy-default: 'default' is the ~/.gemini account"), 1)
        self.assertEqual(Path(self.other, "conversations", SID + ".db").read_bytes(), b"database")
        self.assertEqual((reserved / "conversations" / f"{SID}.db").read_bytes(), b"wrong account")

    def test_resume_command_quotes_home_executable_cwd_and_arguments(self):
        spaced_home = Path(self.tmp, "Sam Reed; touch injected")
        spaced_home.mkdir()
        account_root = spaced_home / ".agy-sigint/.gemini/antigravity-cli"
        account_root.mkdir(parents=True)
        module = load_mover()
        printed = io.StringIO()
        env = dict(os.environ, HOME=str(spaced_home))
        cwd = Path(self.tmp, "cwd ; touch injected")
        cwd.mkdir()
        prior_cwd = os.getcwd()
        try:
            os.chdir(cwd)
            with mock.patch.dict(os.environ, env), mock.patch.object(module.shutil, "which", return_value=None):
                with contextlib.redirect_stdout(printed):
                    module.resume("sigint", "id with spaces;touch marker", {}, False)
        finally:
            os.chdir(prior_cwd)
        line = printed.getvalue().strip()
        self.assertIn("HOME=" + shlex.quote(str(spaced_home / ".agy-sigint")), line)
        self.assertIn(shlex.quote("id with spaces;touch marker"), line)
        self.assertIn("cd " + shlex.quote(os.path.realpath(cwd)), line)
        self.assertFalse((cwd / "injected").exists())

    def test_malformed_workspace_uri_does_not_break_listing_or_other_move(self):
        metadata = Path(self.default, "cache/conversation_metadata.json")
        value = json.loads(metadata.read_text())
        value["conversations"][SID]["summary"]["WorkspaceURIs"] = ["file://["]
        metadata.write_text(json.dumps(value))
        listed = self.run_cli("--list")
        self.assertEqual(listed.returncode, 0, listed.stderr)
        self.assertIn(SID, listed.stdout)
        moved = self.run_cli("--force", SID, "sigint")
        self.assertEqual(moved.returncode, 0, moved.stderr)

    def test_missing_lsof_refuses_unless_forced(self):
        lsof = Path(self.env["PATH"].split(os.pathsep)[0], "lsof")
        lsof.unlink()
        self.env["PATH"] = self.env["PATH"].split(os.pathsep)[0]
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lsof is missing", result.stderr)
        self.assertEqual(before, self.snapshot())
        forced = self.run_cli("--force", SID, "sigint")
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_token_and_oauth_files_do_not_move(self):
        for name in ("oauth_creds.json", "tokens.json"):
            with open(os.path.join(self.default, name), "w") as fh:
                fh.write("secret")
        result = self.run_cli(SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(set(os.listdir(self.other)), {"annotations", "brain", "cache", "conversations", "implicit", "presence"})

    def test_list_prints_rows_with_folder_section(self):
        second = "agy-conversation-older"
        db = os.path.join(self.other, "conversations", second + ".db")
        with open(db, "wb") as fh:
            fh.write(b"older")
        metadata = {"conversations": {second: {"summary": {"Preview": "Older   fixture\nwith a second line"}}}}
        with open(os.path.join(self.other, "cache", "conversation_metadata.json"), "w") as fh:
            json.dump(metadata, fh)
        os.utime(db, (1, 1))
        result = self.run_cli("--list")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(SID, result.stdout)
        self.assertIn("in this folder", result.stdout)
        self.assertIn("all conversations", result.stdout)
        self.assertLess(result.stdout.index("in this folder"), result.stdout.index("all conversations"))
        self.assertIn("Speed up CI", result.stdout)
        self.assertIn("Older fixture with a second line", result.stdout)
        self.assertNotIn(INTERNAL, result.stdout)

    def test_resume_uses_workspace_and_named_account_wrapper(self):
        wrapper = os.path.join(self.env["PATH"].split(os.pathsep)[0], "agy-sigint")
        self.write_launcher(wrapper)
        os.chmod(wrapper, 0o755)
        result = self.run_cli(SID, "sigint", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(os.path.join(self.env["PATH"].split(os.pathsep)[0], "agy-sigint"), result.stdout)
        self.assertIn("cd " + str(self.workspace), result.stdout)
        self.assertIn("--resume " + SID, result.stdout)
        self.assert_launch(self.workspace, self.home)

    def test_resume_falls_back_to_named_home_when_wrapper_missing(self):
        os.unlink(os.path.join(self.env["PATH"].split(os.pathsep)[0], "agy-sigint"))
        self.write_launcher(os.path.join(self.env["PATH"].split(os.pathsep)[0], "agy"))
        result = self.run_cli(SID, "sigint", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("HOME=" + self.other_home, result.stdout)
        self.assertIn("--resume " + SID, result.stdout)
        self.assert_launch(self.workspace, self.other_home)

    def test_missing_workspace_warns_and_resumes_from_cwd(self):
        metadata = os.path.join(self.default, "cache", "conversation_metadata.json")
        data = json.loads(Path(metadata).read_text())
        data["conversations"][SID]["summary"]["WorkspaceURIs"] = ["file:///gone/workspace"]
        Path(metadata).write_text(json.dumps(data))
        wrapper = os.path.join(self.env["PATH"].split(os.pathsep)[0], "agy-sigint")
        self.write_launcher(wrapper)
        os.chmod(wrapper, 0o755)
        result = self.run_cli(SID, "sigint", "--resume")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(f"workspace /gone/workspace is gone; resuming from {self.workspace.resolve()}", result.stderr)
        self.assert_launch(self.workspace, self.home)

    def test_id_and_account_print_the_resume_command_without_launching(self):
        wrapper = os.path.join(self.env["PATH"].split(os.pathsep)[0], "agy-sigint")
        self.write_launcher(wrapper)
        os.chmod(wrapper, 0o755)
        result = self.run_cli(SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--resume " + SID, result.stdout)
        self.assertFalse(Path(self.home, "launch").exists())

    def write_launcher(self, path):
        Path(path).write_text(
            f"#!{sys.executable}\n"
            "import json, os, sys\n"
            "with open(os.path.join(os.environ['HOME'], 'launch'), 'w') as f:\n"
            "    json.dump({'argv': sys.argv[1:], 'cwd': os.getcwd(), 'HOME': os.environ['HOME']}, f)\n"
        )

    def assert_launch(self, cwd, home):
        record = json.loads(Path(home, "launch").read_text())
        self.assertEqual(record["argv"], ["--resume", SID])
        self.assertEqual(record["cwd"], str(Path(cwd).resolve()))
        self.assertEqual(record["HOME"], str(home))


def load_mover():
    loader = importlib.machinery.SourceFileLoader("move_agy_session", SCRIPT)
    spec = importlib.util.spec_from_loader(loader.name, loader)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


if __name__ == "__main__":
    unittest.main()
