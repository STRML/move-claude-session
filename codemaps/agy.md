> Generated: 2026-12-15 | Base commit: 838b229 | Token-lean codemap

# Antigravity mover

## Paths

- Entry point and implementation: `move-agy-session`
- End-to-end fixture: `tests/test_agy_e2e.py`
- Shared fixture utilities: `tests/fixture.py`

## Move flow

```text
main ─▶ accounts + list_rows ─▶ move(id, target)
                              ├─▶ find source DB and artifact_paths
                              ├─▶ one busy check ─▶ artifact list
                              ├─▶ link all files; move brain directory
                              ├─▶ unlink source files in SQLite-safe order
                              ├─▶ update destination caches, then source caches
                              ├─▶ guarded cache/artifact rollback on failure
                              ├─▶ report recreated source conversations/<id>.db* paths
                              └─▶ resume(target, id, cache entry)
```

`JSON_FILES` names conversation metadata and last-conversation caches. `ARTIFACTS` names the database, SQLite sidecars, annotations, implicit data, presence locks, and brain state. `workspace()` reads `WorkspaceURIs` from a metadata summary. `main()` also owns `--list`, dry-run, and interactive selection.

The cache pass snapshots the source entry and matching workspace keys once. Every cache write reads the current file, records pending intent, then atomically replaces it. Rollback is value-guarded and restores only values still owned by this move.

`check_accounts_busy()` runs before artifact discovery; `--force` waives the check. Tests use `AgyMoveE2E.run_cli` and direct mover calls with default and named accounts under a temporary HOME.
