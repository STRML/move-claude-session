import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest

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
        self.env = dict(os.environ, HOME=self.home, AGY_TEST_NO_EXEC="1")
        self.env["PATH"] = os.path.join(self.tmp, "bin") + os.pathsep + "/usr/bin:/usr/sbin:/bin"
        os.makedirs(self.env["PATH"].split(os.pathsep)[0])
        for root in (self.default, self.other):
            for subdir in ("conversations", "annotations", "implicit", "presence", "brain", "cache"):
                os.makedirs(os.path.join(root, subdir), exist_ok=True)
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

    def test_destination_collision_refuses_and_force_overwrites(self):
        db = os.path.join(self.other, "conversations", SID + ".db")
        with open(db, "wb") as fh:
            fh.write(b"old")
        before = self.snapshot()
        refused = self.run_cli(SID, "sigint")
        self.assertNotEqual(refused.returncode, 0)
        self.assertIn("destination", refused.stderr.lower())
        self.assertEqual(before, self.snapshot())
        moved = self.run_cli("--force", SID, "sigint")
        self.assertEqual(moved.returncode, 0, moved.stderr)
        with open(db, "rb") as fh:
            self.assertEqual(fh.read(), b"database")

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
        with open(wrapper, "w") as fh:
            fh.write("#!/bin/sh\nprintf 'wrapper=%s\\ncwd=%s\\nargv=%s\\n' yes \"$(pwd)\" \"$*\" > \"$HOME/launch\"\n")
        os.chmod(wrapper, 0o755)
        result = self.run_cli(SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(os.path.join(self.env["PATH"].split(os.pathsep)[0], "agy-sigint"), result.stdout)
        self.assertIn("cd " + str(self.workspace), result.stdout)
        self.assertIn("--resume " + SID, result.stdout)

    def test_resume_falls_back_to_named_home_when_wrapper_missing(self):
        result = self.run_cli(SID, "sigint")
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("HOME=" + self.other_home, result.stdout)
        self.assertIn("--resume " + SID, result.stdout)


if __name__ == "__main__":
    unittest.main()
