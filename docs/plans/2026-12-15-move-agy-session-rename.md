# move-agy-session: move by rename, one cache pass, stated residual risk

PR: STRML/move-claude-session#1. Review rounds 1-4 kept finding races between this tool and a concurrently
running agy. Two of the tool's mechanisms create them:

1. **Copy, verify, delete.** Any write to the source after the copy is lost when the source is deleted.
2. **Several read-check-replace passes over agy's two JSON caches**, plus a rollback that rewrites them again.

## Facts measured on this machine (2026-12-15)

- Both account roots are on one filesystem: `stat -f %d` gives 16777229 for `~/.gemini/antigravity-cli/conversations`
  and `~/.agy-sigint/.gemini/antigravity-cli/conversations`. Every account root lives under `$HOME`.
- agy keeps the database of every loaded conversation open (pid 9403 held 77 conversation files).
- `agy conversations list` in a HOME with only `conversations/<id>.db` lists the conversation as "(untitled)":
  agy does not rebuild the title or workspace from the database, so the cache entry must move with it.
- agy takes no lock on its caches (none found in the binary's strings or open files).

## Design

1. **Artifacts move by rename, never copy.** Each file is moved with `os.link(src, dst)` (fails if `dst` exists),
   then `os.unlink(src)`. The brain directory: `os.mkdir(dst)` as an exclusive claim, then `os.rename(src, dst)`.
   The inode is unchanged, so an agy process with the file open keeps writing into the moved file. No byte can be lost
   between "copied" and "deleted", because nothing is copied. Different filesystems (`EXDEV`) refuse with a message.
   This deletes copy_artifacts, the stage directory, size verification and the source re-stat.
2. **Undo of an artifact is the reverse rename**, under the same no-clobber rules. It is recorded after the rename
   returns.
3. **Busy check unchanged**: lsof over both accounts' `conversations/` and `cache/`, before the first rename and again
   before the cache pass. `--force` waives it with the existing warning.
4. **One cache pass, in this order**, each a single read-modify-write immediately before its atomic replace:
   a. Read the source caches once: the entry and the workspaces whose last conversation is this id, at this moment.
   b. Destination metadata: refuse if the id is present; add the entry.
   c. Destination last_conversations: set those workspaces, remembering each one's previous value.
   d. Source metadata: remove the id only if the entry still equals what (a) read.
   e. Source last_conversations: remove only the workspaces from (a) whose value is still this id.
   A file is recorded as written only after its replace returns. On failure, rollback undoes only recorded writes:
   it removes the destination entry if it still equals ours, restores each destination workspace to its previous value
   (or removes it if there was none) only where the value is still this id, and re-adds source keys only where they are
   absent. Then the artifacts are renamed back.
5. **Accepted residual risk (stated in the README).** agy takes no lock, so a process that starts after the busy check
   can write a cache in the window between this tool's read and its replace of that file. No check run by this tool can
   close a window against a process that starts after the check. SIGINT and SIGTERM are deferred until each cache replace
   and journal record, and each artifact link or unlink and its journal record, finish. SIGKILL during a step is outside
   this guarantee and can leave that step without a journal record.
6. **Unchanged**: resume behaviour, `--list`, the picker, `.agy-default` reservation, quoting of the printed command.

## Review changes (fable-review, GO-WITH-CHANGES)

1. **Record intent before every operation**, never after. Artifact undo is guarded by inode: a name is renamed back only
   if the destination still holds the inode this run moved and the source name is free (else reported). Each cache write
   is marked pending before its replace and done after; rollback gives a pending or done write the value-guarded undo.
   This keeps the existing interrupt test (tests/test_agy_e2e.py, "interrupt before cache commit") meaningful and removes
   the interrupt half of the residual risk, so the README no longer says "re-run".
2. **Link all, then unlink all**, so one side always holds the complete db triple: link `-shm`, `-wal`, `.db`, then the
   other artifacts; unlink `.db`, `-wal`, `-shm`, then the rest. Keep `follow_symlinks=False`.
3. **List artifacts after the busy check**, and after the move sweep the source `conversations/` for `{id}.db*`: a new
   SQLite connection on the old path recreates files there. Report any it finds by path (do not delete them).
4. **A workspace that starts pointing at the id in the source after (a)** makes (e) refuse and roll back.
5. **Residual risk wording** also covers rollback's own cache writes and a running agy's stale write-back undoing this
   tool's write.
6. **Cut the second busy check** (renames take microseconds after the first). Keep step (c).
7. **Matrix additions**: interrupt between link and unlink; undo refused because the source name reappeared; a stdlib
   sqlite3 WAL connection held open across the move (writes after the move land in the destination db; the source sweep
   reports recreated files); the dangling-workspace refusal.
8. **Round 6 fixes**: defer SIGINT and SIGTERM around each cache replace plus journal append and each artifact link/unlink
   plus its journal update; append cache records only after `atomic_json` returns and remove pending-intent handling.
   Rollback removes destination database names before WAL and SHM names, matching the forward source unlink order. If a
   source database name reappears, rollback keeps its WAL and SHM with the database in the destination. Placeholder
   cleanup checks the placeholder's own recorded inode before rejecting its identity. New E2E cases cover rollback
   removal failure, a reappeared database, real SIGINT/SIGTERM delivery, and a failed brain-directory rename.

## What goes

copy_artifacts, install_artifacts' copy path, the stage directory, size_of, source_snapshot, the second whole-cache
compare, and the tests that only exercised them.

## Failure matrix (tests)

| Case | Expected |
|---|---|
| agy writes the source db through an open fd after the move | the write is in the destination file (same inode) |
| destination already has any artifact or a cache entry for the id | refused before any rename |
| a rename fails midway (patched os.link raising) | earlier renames reversed; source intact; caches untouched |
| destination metadata replace fails | artifacts renamed back; no cache changed |
| source metadata replace fails | destination entry and workspaces rolled back to their previous values; artifacts back |
| a destination workspace pointed at another conversation before the move, then rollback | it points at that conversation again |
| source entry changed between (a) and (d) | refused; destination rolled back; the new source entry kept |
| a workspace repointed in the source between (a) and (e) | that workspace is left as the other writer set it |
| EXDEV (patched) | refused, nothing changed |
| busy check finds a holder | refused, nothing changed; --force proceeds with the warning |
| real machine: round trip of an unheld conversation default to sigint to default | every file byte-identical |
