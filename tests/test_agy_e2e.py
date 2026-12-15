import contextlib
import io
import json
import importlib.machinery
import importlib.util
import os
import shlex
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

    def test_lsof_pid_refuses_and_exit_one_without_output_allows_move(self):
        lsof = os.path.join(self.env["PATH"].split(os.pathsep)[0], "lsof")
        Path(lsof).write_text("#!/bin/sh\nprintf '%s' \"$FAKE_LSOF_OUT\"\nexit \"$FAKE_LSOF_EXIT\"\n")
        os.chmod(lsof, 0o755)
        self.env["FAKE_LSOF_EXIT"] = "0"
        self.env["FAKE_LSOF_OUT"] = "1234"
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("1234", result.stderr)
        self.assertEqual(before, self.snapshot())
        self.env["FAKE_LSOF_EXIT"] = "1"
        self.env["FAKE_LSOF_OUT"] = "permission denied"
        failed_check = self.run_cli(SID, "sigint")
        self.assertNotEqual(failed_check.returncode, 0)
        self.assertIn("permission denied", failed_check.stderr.lower())
        self.assertEqual(before, self.snapshot())
        self.env["FAKE_LSOF_EXIT"] = "1"
        self.env["FAKE_LSOF_OUT"] = ""
        moved = self.run_cli(SID, "sigint")
        self.assertEqual(moved.returncode, 0, moved.stderr)

    def test_source_and_destination_cache_changes_abort_move(self):
        module = load_mover()
        original = Path(os.path.join(self.default, "cache", "conversation_metadata.json")).read_bytes()
        original_write = module.atomic_json

        def change_source_then_write(path, value, expected=None):
            if str(path).endswith("conversation_metadata.json") and str(path).startswith(self.other):
                Path(os.path.join(self.default, "cache", "conversation_metadata.json")).write_bytes(original + b" ")
            return original_write(path, value)

        before_destination = Path(os.path.join(self.other, "conversations", SID + ".db"))
        with mock.patch.object(module, "atomic_json", side_effect=change_source_then_write):
            with self.assertRaises(SystemExit):
                with mock.patch.dict(os.environ, {"HOME": self.home}):
                    with contextlib.redirect_stderr(io.StringIO()):
                        module.move(SID, "sigint", False, True)
        self.assertFalse(before_destination.exists())
        self.assertTrue(Path(os.path.join(self.default, "conversations", SID + ".db")).exists())
        self.assertEqual(Path(os.path.join(self.default, "cache", "conversation_metadata.json")).read_bytes(),
                         original + b" ")

    def test_cache_mtime_change_aborts_move_even_when_bytes_match(self):
        module = load_mover()
        source_cache = Path(self.default, "cache", "conversation_metadata.json")
        original_write = module.atomic_json

        def touch_source_then_write(path, value, expected=None):
            if str(path).startswith(self.other) and str(path).endswith("conversation_metadata.json"):
                stamp = source_cache.stat()
                os.utime(source_cache, ns=(stamp.st_atime_ns, stamp.st_mtime_ns + 1_000_000))
            return original_write(path, value)

        with mock.patch.object(module, "atomic_json", side_effect=touch_source_then_write):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())
        self.assertTrue(source_cache.exists())

    def test_interrupt_before_cache_commit_removes_installed_copy(self):
        module = load_mover()
        original_write = module.atomic_json
        calls = 0

        def interrupt_on_cache_write(path, value, expected=None):
            nonlocal calls
            calls += 1
            if calls == 1:
                raise KeyboardInterrupt
            return original_write(path, value)

        with mock.patch.object(module, "atomic_json", side_effect=interrupt_on_cache_write):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with self.assertRaises(KeyboardInterrupt):
                    module.move(SID, "sigint", False, True)
        self.assertFalse(Path(os.path.join(self.other, "conversations", SID + ".db")).exists())
        self.assertTrue(Path(os.path.join(self.default, "conversations", SID + ".db")).exists())

    def test_source_delete_failure_keeps_destination_and_reports_leftovers(self):
        module = load_mover()
        original_unlink = Path.unlink
        wal = Path(self.default, "conversations", SID + ".db-wal")

        def fail_on_wal(path, *args, **kwargs):
            if path == wal:
                raise OSError("injected source cleanup failure")
            return original_unlink(path, *args, **kwargs)

        error = io.StringIO()
        with mock.patch.object(Path, "unlink", fail_on_wal):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(error):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertTrue(Path(self.other, "conversations", SID + ".db").exists())
        self.assertTrue(wal.exists())
        self.assertIn(str(wal), error.getvalue())

    def test_cache_rollback_attempts_each_account_and_reports_both(self):
        module = load_mover()
        original_write = module.atomic_json
        restore_calls = []

        def fail_source_restore(root, state):
            restore_calls.append(root)
            if root == Path(self.default):
                raise OSError("source cache restore failed")

        error = io.StringIO()
        with mock.patch.object(module, "restore_json", side_effect=fail_source_restore):
            def fail_source_last_cache(path, value, expected=None):
                if str(path) == os.path.join(self.default, "cache", "last_conversations.json"):
                    raise OSError("cache write failed")
                return original_write(path, value)

            with mock.patch.object(module, "atomic_json", side_effect=fail_source_last_cache):
                with mock.patch.dict(os.environ, {"HOME": self.home}):
                    with contextlib.redirect_stderr(error):
                        with self.assertRaises(SystemExit):
                            module.move(SID, "sigint", False, True)
        self.assertEqual(set(restore_calls), {Path(self.default), Path(self.other)})
        self.assertIn("source cache restore failed", error.getvalue())
        self.assertIn("destination", error.getvalue().lower())

    def test_source_change_after_copy_aborts_and_rolls_back_everything(self):
        module = load_mover()
        original_copy = module.copy_artifacts
        db = Path(self.default, "conversations", SID + ".db")

        def change_after_copy(sources, source_root, stage):
            staged = original_copy(sources, source_root, stage)
            db.write_bytes(b"newer database")
            return staged

        with mock.patch.object(module, "copy_artifacts", side_effect=change_after_copy):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertEqual(db.read_bytes(), b"newer database")
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())
        self.assertIn(SID, json.loads(Path(self.default, "cache/conversation_metadata.json").read_text())["conversations"])

    def test_new_brain_file_after_copy_aborts_and_restores_caches(self):
        module = load_mover()
        original_copy = module.copy_artifacts
        brain = Path(self.default, "brain", SID)

        def add_brain_file_after_copy(sources, source_root, stage):
            staged = original_copy(sources, source_root, stage)
            (brain / "concurrent").write_bytes(b"new brain data")
            return staged

        with mock.patch.object(module, "copy_artifacts", side_effect=add_brain_file_after_copy):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertEqual((brain / "concurrent").read_bytes(), b"new brain data")
        self.assertFalse(Path(self.other, "brain", SID).exists())

    def test_running_check_is_repeated_before_source_deletion(self):
        module = load_mover()
        calls = []

        def running_check(db, force):
            calls.append((db, force))
            if len(calls) == 2:
                raise SystemExit("conversation became running")

        with mock.patch.object(module, "check_running", side_effect=running_check):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, False)
        self.assertEqual(len(calls), 2)
        self.assertTrue(Path(self.default, "conversations", SID + ".db").exists())
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_cache_update_appearing_at_replace_is_not_overwritten(self):
        module = load_mover()
        original_json = module.atomic_json
        cache = Path(self.other, "cache/conversation_metadata.json")
        concurrent = b'{"conversations": {"other": {"title": "concurrent"}}}\n'
        injected = False

        def concurrent_json(path, value, expected=None):
            nonlocal injected
            if Path(path) == cache and not injected:
                cache.write_bytes(concurrent)
                injected = True
            return original_json(path, value, expected)

        with mock.patch.object(module, "atomic_json", side_effect=concurrent_json):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(io.StringIO()):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertTrue(injected)
        self.assertEqual(cache.read_bytes(), concurrent)
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

    def test_rollback_preserves_cache_changed_after_move_write(self):
        module = load_mover()
        original_json = module.atomic_json
        cache = Path(self.other, "cache/conversation_metadata.json")
        concurrent = b'{"conversations": {"other": {"title": "concurrent"}}}\n'
        writes = 0

        def write_then_fail(path, value, expected=None):
            nonlocal writes
            writes += 1
            if path == cache and writes == 1:
                original_json(path, value, expected)
                cache.write_bytes(concurrent)
                return
            if path == Path(self.other, "cache/last_conversations.json"):
                raise OSError("injected cache failure")
            return original_json(path, value, expected)

        error = io.StringIO()
        with mock.patch.object(module, "atomic_json", side_effect=write_then_fail):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(error):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertEqual(cache.read_bytes(), concurrent)
        self.assertIn(f"{cache} changed after the move wrote it; not restored", error.getvalue())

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
        original = cache.read_bytes()
        interrupted = False

        def interrupt_after_replace(source, destination):
            nonlocal interrupted
            original_replace(source, destination)
            if Path(destination) == cache and not interrupted:
                interrupted = True
                raise KeyboardInterrupt

        with mock.patch.object(module.os, "replace", side_effect=interrupt_after_replace):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with self.assertRaises(KeyboardInterrupt):
                    module.move(SID, "sigint", False, True)
        self.assertTrue(interrupted)
        self.assertEqual(cache.read_bytes(), original)
        self.assertFalse(Path(self.other, "conversations", SID + ".db").exists())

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

    def test_stage_cleanup_failure_is_reported(self):
        module = load_mover()
        original_rmtree = module.shutil.rmtree
        error = io.StringIO()

        def fail_stage(path, *args, **kwargs):
            if str(path).startswith(str(Path(self.other) / ".move-agy-session-")):
                raise OSError("injected staging cleanup failure")
            return original_rmtree(path, *args, **kwargs)

        with mock.patch.object(module.shutil, "rmtree", side_effect=fail_stage):
            with mock.patch.dict(os.environ, {"HOME": self.home}):
                with contextlib.redirect_stderr(error):
                    with self.assertRaises(SystemExit):
                        module.move(SID, "sigint", False, True)
        self.assertIn("staging cleanup failed", error.getvalue())

    def test_running_database_refuses_unless_forced(self):
        db = os.path.join(self.default, "conversations", SID + ".db")
        child = subprocess.Popen([sys.executable, "-c", "import sys,time; f=open(sys.argv[1]); time.sleep(30)", db])
        try:
            result = self.run_cli(SID, "sigint")
            self.assertNotEqual(result.returncode, 0)
            self.assertIn("running", result.stderr.lower())
            forced = self.run_cli("--force", SID, "sigint")
            self.assertEqual(forced.returncode, 0, forced.stderr)
        finally:
            child.terminate()
            child.wait(timeout=5)

    def test_missing_lsof_refuses_unless_forced(self):
        self.env["PATH"] = self.env["PATH"].split(os.pathsep)[0]
        before = self.snapshot()
        result = self.run_cli(SID, "sigint")
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("lsof is missing", result.stderr)
        self.assertEqual(before, self.snapshot())
        forced = self.run_cli("--force", SID, "sigint")
        self.assertEqual(forced.returncode, 0, forced.stderr)

    def test_copy_failure_cleans_destination_and_keeps_source(self):
        for rel, content in (("conversation_metadata.json", '{"conversations": {}}'),
                             ("last_conversations.json", "{}")):
            with open(os.path.join(self.other, "cache", rel), "w") as fh:
                fh.write(content)
        os.chmod(os.path.join(self.other, "cache"), 0o555)
        before = self.snapshot()
        try:
            result = self.run_cli("--force", SID, "sigint")
        finally:
            os.chmod(os.path.join(self.other, "cache"), 0o755)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("move failed", result.stderr)
        self.assertEqual(before, self.snapshot())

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
